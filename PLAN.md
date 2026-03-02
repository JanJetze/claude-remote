# ntfy-mcp: Approve Claude Code Permissions from Your Phone

## Problem

When Claude Code runs for a long time and needs permission to proceed (run a command, edit a file, etc.), you have to be sitting at your terminal to approve it. If you're away from your desk, Claude just sits there waiting.

## Solution

A hook + MCP server system that sends permission requests to your phone via [ntfy.sh](https://ntfy.sh) and lets you approve or deny them right from the notification — so Claude Code can keep working without you being at your desk.

Three components:
1. **PermissionRequest hook** — the core feature. Sends permission prompts to your phone with Allow/Deny buttons. Your response is relayed back to Claude Code.
2. **Notification hook** — one-way alerts for other events (Claude is idle, finished, etc.) so you know when to come back.
3. **MCP server** — tools Claude can use to proactively send you messages or ask questions.

---

## How ntfy.sh Works

- Free, open-source push notification service
- No account needed — topics are created on the fly
- Topic name is effectively the password (use something unguessable)
- Mobile app for iOS and Android with instant delivery
- Publish: `POST https://ntfy.sh/<topic>` with message body
- Subscribe: `GET https://ntfy.sh/<topic>/json` (streaming newline-delimited JSON)
- Action buttons: notifications can include tappable buttons that send HTTP requests
- Two-way: button taps can POST to a reply topic, which we poll for responses

---

## Architecture

### Permission approval flow (the main feature)

```
Permission dialog appears in Claude Code
       │
       ▼
PermissionRequest hook fires
       │
       ▼
Hook script sends permission details ──POST──► ntfy.sh/<topic> ──push──► Phone
  (tool name, command, etc.)                                              │
       │                                                                  │ tap [Allow] or [Deny]
       │   ┌──────────────────────────────────────────────────────────────┘
       │   ▼
Hook script polls ntfy.sh/<reply-topic> ◄── Phone POSTs "allow" or "deny"
       │
       ▼
Hook script returns decision JSON to Claude Code
       │
       ▼
Claude Code proceeds (or blocks the action)
```

The hook is **synchronous** — it blocks the permission dialog while waiting for your response (up to 5 minutes). This is fine because Claude Code is already blocked waiting for the permission decision.

### One-way notifications (secondary)

```
Claude Code event (idle, etc.) ──► Notification hook ──POST──► ntfy.sh/<topic> ──push──► Phone
```

These are fire-and-forget alerts. No reply mechanism — just "come check your terminal."

### MCP tools (Claude-initiated)

```
Claude calls ask() ──► MCP Server ──POST──► ntfy.sh/<topic> ──push──► Phone
                                                                         │
                                                                         │ reply
                                                                         ▼
Claude gets answer ◄── MCP Server ◄──poll─── ntfy.sh/<reply-topic>
```

---

## Configuration

Stored in `~/.config/ntfy-mcp/config.json`:

```json
{
  "server": "https://ntfy.sh",
  "topic": "claude-<random-suffix>",
  "reply_topic": "claude-<random-suffix>-reply",
  "enabled": true
}
```

- `enabled` — master toggle. Set to `false` to disable all notifications and permission forwarding without removing any config. Both hooks and MCP tools check this flag and silently no-op when disabled.
- Topics auto-generated with random suffix on first run for security
- Optionally configurable via environment variables: `NTFY_SERVER`, `NTFY_TOPIC`, `NTFY_REPLY_TOPIC`
- Environment variables override config file values

---

## Project Structure

```
ntfy-mcp/
├── ntfy_mcp/
│   ├── __init__.py
│   ├── server.py              # MCP server with tools
│   ├── config.py              # Config loading/saving
│   └── hook_handler.py        # Shared logic for hook scripts (send notification, poll reply)
├── hooks/
│   ├── permission_handler.py  # PermissionRequest hook — sends to phone, waits for reply, returns decision
│   └── notify.py              # Notification hook — one-way alerts (idle, etc.)
├── setup.sh                   # Setup venv + install deps + generate config
├── PLAN.md                    # This file
└── .gitignore
```

---

## Hook 1: PermissionRequest (two-way, the core feature)

This is the killer feature. When Claude Code needs permission, instead of waiting at the terminal, you get a notification on your phone with the details and can tap Allow or Deny.

### How it works

1. `PermissionRequest` hook fires when a permission dialog appears
2. Hook script reads JSON from stdin (contains `tool_name`, `tool_input`, `permission_suggestions`)
3. Sends notification to ntfy with:
   - Title: "Permission: {tool_name}"
   - Body: human-readable summary of what Claude wants to do (e.g., the bash command)
   - Action buttons: `[Allow]` and `[Deny]` that POST to the reply topic
4. Polls `{reply_topic}` for response (every 2s, up to 5 min timeout)
5. Returns decision JSON to Claude Code:
   - Allow: `{ "hookSpecificOutput": { "hookEventName": "PermissionRequest", "decision": { "behavior": "allow" } } }`
   - Deny: `{ "hookSpecificOutput": { "hookEventName": "PermissionRequest", "decision": { "behavior": "deny", "message": "Denied from phone" } } }`
6. On timeout: exits 0 with no output (falls through to normal terminal prompt)

### `hooks/permission_handler.py`

```python
#!/usr/bin/env python3
"""PermissionRequest hook — sends permission prompts to phone via ntfy, waits for reply."""

import json
import sys
import time
import urllib.request
import urllib.error

def load_config():
    import os, pathlib
    config_path = pathlib.Path.home() / ".config" / "ntfy-mcp" / "config.json"
    if not config_path.exists():
        return None
    with open(config_path) as f:
        config = json.load(f)
    # Env vars override
    config["server"] = os.environ.get("NTFY_SERVER", config.get("server", "https://ntfy.sh"))
    config["topic"] = os.environ.get("NTFY_TOPIC", config.get("topic"))
    config["reply_topic"] = os.environ.get("NTFY_REPLY_TOPIC", config.get("reply_topic"))
    return config

def format_permission_message(hook_input):
    """Create a human-readable summary of what Claude wants to do."""
    tool = hook_input.get("tool_name", "Unknown tool")
    tool_input = hook_input.get("tool_input", {})

    if tool == "Bash":
        command = tool_input.get("command", "")
        return f"Run command:\n{command}"
    elif tool in ("Edit", "Write"):
        file_path = tool_input.get("file_path", "unknown file")
        return f"{tool}: {file_path}"
    else:
        return f"{tool}: {json.dumps(tool_input, indent=2)[:500]}"

def send_permission_request(config, hook_input):
    """Send notification with Allow/Deny action buttons. Returns publish timestamp."""
    server = config["server"]
    topic = config["topic"]
    reply_topic = config["reply_topic"]
    tool = hook_input.get("tool_name", "Unknown")
    message = format_permission_message(hook_input)

    headers = {
        "Title": f"Permission: {tool}",
        "Priority": "urgent",
        "Tags": "warning",
        "Actions": (
            f"http, Allow, {server}/{reply_topic}, body=allow, method=POST, clear=true; "
            f"http, Deny, {server}/{reply_topic}, body=deny, method=POST, clear=true"
        ),
    }

    publish_time = int(time.time())
    req = urllib.request.Request(
        f"{server}/{topic}",
        data=message.encode(),
        headers=headers,
        method="POST",
    )
    urllib.request.urlopen(req, timeout=10)
    return publish_time

def poll_for_reply(config, since, timeout=300, interval=2):
    """Poll reply topic for response. Returns 'allow', 'deny', or None on timeout."""
    server = config["server"]
    reply_topic = config["reply_topic"]
    deadline = time.time() + timeout

    while time.time() < deadline:
        try:
            url = f"{server}/{reply_topic}/json?poll=1&since={since}"
            req = urllib.request.Request(url, method="GET")
            resp = urllib.request.urlopen(req, timeout=10)
            for line in resp.read().decode().strip().split("\n"):
                if not line:
                    continue
                msg = json.loads(line)
                if msg.get("event") != "message":
                    continue
                body = msg.get("message", "").strip().lower()
                if body in ("allow", "deny"):
                    return body
        except (urllib.error.URLError, json.JSONDecodeError):
            pass
        time.sleep(interval)

    return None  # timeout

def main():
    config = load_config()
    if not config or not config.get("enabled", True):
        sys.exit(0)  # disabled or no config — fall through to terminal prompt

    hook_input = json.load(sys.stdin)
    publish_time = send_permission_request(config, hook_input)
    reply = poll_for_reply(config, publish_time)

    if reply == "allow":
        json.dump({
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {"behavior": "allow"}
            }
        }, sys.stdout)
    elif reply == "deny":
        json.dump({
            "hookSpecificOutput": {
                "hookEventName": "PermissionRequest",
                "decision": {
                    "behavior": "deny",
                    "message": "Permission denied from phone"
                }
            }
        }, sys.stdout)
    else:
        # Timeout — exit 0 with no output, falls through to normal terminal prompt
        pass

if __name__ == "__main__":
    main()
```

### Hook installation

Add to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PermissionRequest": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "/path/to/ntfy-mcp/hooks/permission_handler.py",
            "timeout": 310
          }
        ]
      }
    ]
  }
}
```

Note: **not** `async: true` — this hook must block and return a decision. The `timeout: 310` gives slightly more than the 5-minute poll timeout so the script can clean up.

### What the phone notification looks like

```
┌──────────────────────────────────────┐
│ ⚠ Permission: Bash                  │
│                                      │
│ Run command:                         │
│ npm install && npm run build         │
│                                      │
│ [Allow]              [Deny]          │
└──────────────────────────────────────┘
```

Tap Allow → Claude Code proceeds. Tap Deny → Claude Code stops that action.
If you don't respond within 5 minutes, falls through to the normal terminal prompt.

---

## Hook 2: Notification (one-way alerts)

For non-permission events — Claude is idle, finished, waiting for input. These are one-way "come check your terminal" alerts.

### `hooks/notify.py`

```python
#!/usr/bin/env python3
"""Notification hook — one-way alerts for idle, elicitation, etc."""

import json
import sys
import urllib.request

def main():
    # Load config (same as permission_handler)
    import os, pathlib
    config_path = pathlib.Path.home() / ".config" / "ntfy-mcp" / "config.json"
    if not config_path.exists():
        sys.exit(0)
    with open(config_path) as f:
        config = json.load(f)
    if not config.get("enabled", True):
        sys.exit(0)

    server = os.environ.get("NTFY_SERVER", config.get("server", "https://ntfy.sh"))
    topic = os.environ.get("NTFY_TOPIC", config.get("topic"))

    hook_input = json.load(sys.stdin)
    # Use the actual message/title from the hook payload
    message = hook_input.get("message", "Claude Code needs your attention")
    title = hook_input.get("title", "Claude Code")
    notification_type = hook_input.get("notification_type", "")

    priority = "high" if notification_type == "elicitation_dialog" else "default"

    req = urllib.request.Request(
        f"{server}/{topic}",
        data=message.encode(),
        headers={"Title": title, "Priority": priority, "Tags": "robot"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass  # best-effort, don't block Claude Code

if __name__ == "__main__":
    main()
```

### Hook installation

Add to `~/.claude/settings.json` alongside the PermissionRequest hook:

```json
{
  "hooks": {
    "PermissionRequest": [
      "... (see above)"
    ],
    "Notification": [
      {
        "matcher": "idle_prompt|elicitation_dialog",
        "hooks": [
          {
            "type": "command",
            "command": "/path/to/ntfy-mcp/hooks/notify.py",
            "async": true
          }
        ]
      }
    ]
  }
}
```

Note: matcher excludes `permission_prompt` — the PermissionRequest hook already handles that with two-way interaction. We don't want duplicate notifications. `async: true` since this is fire-and-forget.

---

## MCP Tools

### 1. `notify(message, title?, priority?)`

Send a one-way push notification to the phone. No reply expected.

- `message` (str, required): Notification body text
- `title` (str, optional): Notification title (default: "Claude Code")
- `priority` (str, optional): "low", "default", "high" (default: "default")

Implementation:
- Checks `enabled` flag first, returns "notifications disabled" if off
- POST to `{server}/{topic}` with headers for title, priority
- Returns confirmation string

Use cases:
- "Build finished"
- "Tests passed"
- "Long task completed, come check the results"

### 2. `ask(question, options?)`

Send a question to the phone and wait for a reply. This is for Claude-initiated questions (not permission prompts — those are handled by the hook).

- `question` (str, required): The question to ask
- `options` (list[str], optional): Predefined answer choices (max 3, ntfy limit)

Implementation:
- If `options` provided: publish notification with HTTP action buttons. Each button POSTs its label to `{server}/{reply_topic}`
- Always: include a note "Reply in ntfy app for free-text response"
- Poll `{reply_topic}/json?poll=1&since=<publish_time>` every 2-3 seconds
- Wait up to 5 minutes, return the reply text
- If timeout: return timeout message so Claude can proceed or ask in terminal

### 3. `get_config()`

Show current configuration and enabled status. Useful for debugging setup.

---

## Enabling and Disabling

The `enabled` flag in `~/.config/ntfy-mcp/config.json` is a master toggle:

- **`"enabled": true`** (default) — everything works: permission forwarding, notifications, MCP tools
- **`"enabled": false`** — everything silently no-ops:
  - PermissionRequest hook exits 0 with no output → falls through to normal terminal prompt
  - Notification hook exits 0 immediately
  - MCP tools return "notifications disabled" messages

This means you can turn off phone notifications without touching Claude Code's settings — just flip one flag. No need to remove hooks or the MCP server.

The MCP server also exposes a `set_enabled(enabled: bool)` tool so Claude itself can toggle notifications on/off when asked (e.g., "turn off phone notifications").

---

## Setup Flow

### `setup.sh`

1. Create Python venv (3.10+)
2. Install dependencies: `mcp`, `httpx`
3. Generate random topic names
4. Create config file at `~/.config/ntfy-mcp/config.json` with `"enabled": true`
5. Set config file permissions to 600
6. Print instructions for:
   - Installing ntfy app on phone
   - Subscribing to the generated topics
   - Adding the MCP server to Claude Code (`claude mcp add` command)
   - Adding hooks to `~/.claude/settings.json` (with correct paths filled in)

### User setup steps (after running setup.sh)

1. Install ntfy app on phone (App Store / Play Store)
2. Subscribe to the two topics shown by setup.sh
3. Run the `claude mcp add` command shown by setup.sh
4. Copy the hook configuration shown by setup.sh into `~/.claude/settings.json`
5. Restart Claude Code (hooks are captured at startup)

---

## Implementation Notes

### Why PermissionRequest hook and not Notification hook?

The `Notification` hook fires when Claude Code sends a system notification, but it **cannot control behavior** — it's fire-and-forget. The `PermissionRequest` hook fires when a permission dialog appears and **can return allow/deny decisions** via `hookSpecificOutput`. This is what enables approving from your phone.

### Timeout behavior

When the PermissionRequest hook times out (no phone response in 5 min), it exits 0 with no JSON output. Claude Code treats this as "no decision from hook" and falls through to the normal terminal permission prompt. So if you happen to be at your desk, you can just approve there instead.

### No duplicate notifications

The Notification hook matcher is `idle_prompt|elicitation_dialog` — it deliberately excludes `permission_prompt` since the PermissionRequest hook already sends a notification for those. Without this exclusion you'd get two notifications for every permission prompt.

### Hook scripts use only stdlib

The hook scripts (`permission_handler.py`, `notify.py`) use only Python stdlib (`urllib.request`, `json`, `time`) — no `httpx` or other dependencies. This is important because hooks run in the system Python, not the project's venv. The MCP server can use `httpx` since it runs in its own venv.

### Polling vs SSE for replies

For both the PermissionRequest hook and the `ask()` MCP tool, we use polling (`?poll=1&since=<timestamp>`) rather than SSE because:
- Hook scripts and MCP tools are synchronous — they need to return a value
- Polling with `since=<timestamp>` ensures we only get messages after the question was sent
- 2-second poll interval is a good balance between responsiveness and load

### Topic security

- Auto-generated topics use a random suffix (e.g., `claude-a8f2k9x3z7`)
- Anyone who knows the topic name can read/write — the name IS the auth
- For extra security, users can self-host ntfy or use ntfy.sh with access tokens
- Config file permissions should be 600 (user-only read/write)

### Dependencies

- `mcp` — FastMCP framework for the MCP server
- `httpx` — async HTTP client for the MCP server (hooks use stdlib only)

### Action button limitations

- ntfy supports max 3 action buttons per notification
- Permission notifications use exactly 2: Allow and Deny
- The `ask()` MCP tool supports up to 3 options (ntfy limit)
- HTTP action buttons work on both iOS and Android

---

## Future Enhancements (not in initial build)

- **"Always allow" from phone**: Include `updatedPermissions` in the allow decision, using `permission_suggestions` from the hook input. This would let you tap "Always allow Bash" from your phone.
- **Rich formatting**: Use ntfy's markdown support for code blocks in notifications
- **Rate limiting**: Avoid spamming the phone during rapid permission requests (e.g., debounce within 5s)
- **Self-hosted ntfy**: Docker compose setup for fully private notifications
- **Image attachments**: Send screenshots via ntfy's attachment feature
