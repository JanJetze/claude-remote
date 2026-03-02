# ntfy-mcp: Phone Notifications for Claude Code

## Problem

When Claude Code runs for a long time and occasionally needs input (permission prompts, questions), there's no way to know from across the room. You have to keep watching the terminal.

## Solution

An MCP server that sends push notifications to your phone via [ntfy.sh](https://ntfy.sh), and can receive replies back — so you can interact with Claude Code from your phone.

Two components:
1. **MCP server** — tools Claude can use to send questions and receive answers via ntfy
2. **Claude Code hook** — automatically notifies your phone when Claude needs attention (permission prompts, idle)

---

## How ntfy.sh Works

- Free, open-source push notification service
- No account needed — topics are created on the fly
- Topic name is effectively the password (use something unguessable)
- Mobile app for iOS and Android with instant delivery
- Publish: `POST https://ntfy.sh/<topic>` with message body
- Subscribe: `GET https://ntfy.sh/<topic>/json` (streaming newline-delimited JSON)
- Action buttons: notifications can include tappable buttons that send HTTP requests
- Two-way: button taps can POST to a reply topic, which the MCP subscribes to

---

## Architecture

```
Claude Code ──► MCP Server ──POST──► ntfy.sh/<topic> ──push──► Phone (ntfy app)
                                                                    │
                                                                    │ tap button / type reply
                                                                    ▼
Claude Code ◄── MCP Server ◄──SSE─── ntfy.sh/<topic>-reply ◄──POST── Phone
```

For permission prompts (automatic, no MCP tool call needed):
```
Claude Code ──► Notification Hook ──POST──► ntfy.sh/<topic> ──push──► Phone
```

---

## Configuration

Stored in `~/.config/ntfy-mcp/config.json`:

```json
{
  "server": "https://ntfy.sh",
  "topic": "claude-<random-suffix>",
  "reply_topic": "claude-<random-suffix>-reply"
}
```

- Topics auto-generated with random suffix on first run for security
- Optionally configurable via environment variables: `NTFY_SERVER`, `NTFY_TOPIC`, `NTFY_REPLY_TOPIC`
- Environment variables override config file values

---

## Project Structure

```
ntfy-mcp/
├── ntfy_mcp/
│   ├── __init__.py
│   ├── server.py          # MCP server with tools
│   └── config.py          # Config loading/saving
├── hooks/
│   └── notify.sh          # Hook script for Notification events
├── setup.sh               # Setup venv + install deps
├── PLAN.md                # This file
└── .gitignore
```

---

## MCP Tools

### 1. `notify(message, title?, priority?)`

Send a one-way push notification to the phone. No reply expected.

- `message` (str, required): Notification body text
- `title` (str, optional): Notification title (default: "Claude Code")
- `priority` (str, optional): "low", "default", "high" (default: "default")

Implementation:
- POST to `{server}/{topic}` with headers for title, priority
- Returns confirmation string

Use cases:
- "Build finished"
- "Tests passed"
- "Long task completed, come check the results"

### 2. `ask(question, options?)`

Send a question to the phone and wait for a reply. This is the key two-way tool.

- `question` (str, required): The question to ask
- `options` (list[str], optional): Predefined answer choices (max 3, ntfy limit)

Implementation:
- If `options` provided: publish notification with HTTP action buttons. Each button POSTs its label to `{server}/{reply_topic}`
- Always: include a note "Reply in ntfy app for free-text response"
- Subscribe to `{reply_topic}/json?poll=1&since=<publish_time>` in a polling loop
- Wait up to 5 minutes (configurable), checking every 2-3 seconds
- Return the reply message text
- If timeout: return timeout message so Claude can proceed or ask in terminal

Example with options:
```
Claude calls: ask("Should I refactor the auth module or just fix the bug?", ["Refactor", "Just fix bug"])
```
Phone receives notification:
```
┌─────────────────────────────────────┐
│ Claude Code                         │
│ Should I refactor the auth module   │
│ or just fix the bug?                │
│                                     │
│ [Refactor]  [Just fix bug]          │
└─────────────────────────────────────┘
```
User taps "Just fix bug" → MCP receives "Just fix bug" → returns to Claude.

Example without options (free-text):
```
Claude calls: ask("What should the API endpoint path be?")
```
Phone receives notification, user opens ntfy app, types "/api/v2/users" in the reply topic.

### 3. `get_config()`

Show current configuration (server, topics). Useful for debugging setup.

---

## Claude Code Notification Hook

A shell script that fires on the `Notification` hook event, sending a push notification automatically when Claude Code needs attention.

### `hooks/notify.sh`

```bash
#!/bin/bash
# Reads JSON from stdin, sends ntfy notification
# Triggered by Claude Code's Notification hook event

CONFIG_FILE="$HOME/.config/ntfy-mcp/config.json"

if [ ! -f "$CONFIG_FILE" ]; then
  exit 0
fi

SERVER=$(python3 -c "import json; c=json.load(open('$CONFIG_FILE')); print(c.get('server', 'https://ntfy.sh'))")
TOPIC=$(python3 -c "import json; c=json.load(open('$CONFIG_FILE')); print(c['topic'])")

# Read hook input from stdin
INPUT=$(cat)
NOTIFICATION_TYPE=$(echo "$INPUT" | python3 -c "import sys,json; print(json.load(sys.stdin).get('notification_type',''))")

case "$NOTIFICATION_TYPE" in
  permission_prompt)
    TITLE="Claude Code: Permission needed"
    MESSAGE="Claude is waiting for you to approve an action."
    PRIORITY="high"
    ;;
  idle_prompt)
    TITLE="Claude Code: Ready for input"
    MESSAGE="Claude has finished and is waiting for your next instruction."
    PRIORITY="default"
    ;;
  *)
    TITLE="Claude Code: Attention needed"
    MESSAGE="Claude Code needs your input."
    PRIORITY="default"
    ;;
esac

curl -s \
  -H "Title: $TITLE" \
  -H "Priority: $PRIORITY" \
  -H "Tags: robot" \
  -d "$MESSAGE" \
  "$SERVER/$TOPIC" > /dev/null 2>&1
```

### Hook installation

Add to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "Notification": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "/path/to/ntfy-mcp/hooks/notify.sh",
            "async": true
          }
        ]
      }
    ]
  }
}
```

The `async: true` ensures the hook doesn't block Claude Code.

---

## Setup Flow

### `setup.sh`

1. Create Python 3.13 venv
2. Install dependencies: `mcp`, `httpx` (for async HTTP requests to ntfy)
3. Generate random topic names
4. Create config file at `~/.config/ntfy-mcp/config.json`
5. Print instructions for:
   - Installing ntfy app on phone
   - Subscribing to the generated topics
   - Adding the MCP server to Claude Code
   - Adding the notification hook to Claude Code settings

### User setup steps (after running setup.sh)

1. Install ntfy app on phone (App Store / Play Store)
2. Subscribe to the two topics shown by setup.sh
3. Run the `claude mcp add` command shown by setup.sh
4. Copy the hook configuration shown by setup.sh into settings

---

## Implementation Notes

### Polling vs SSE for replies

For the `ask()` tool, we use polling (`?poll=1&since=<timestamp>`) rather than SSE because:
- MCP tools are synchronous — they need to return a value
- Polling with `since=<timestamp>` ensures we only get messages after the question was sent
- 2-3 second poll interval is a good balance between responsiveness and load
- 5 minute timeout prevents hanging forever

### Topic security

- Auto-generated topics use a random suffix (e.g., `claude-a8f2k9x3z7`)
- Anyone who knows the topic name can read/write — the name IS the auth
- For extra security, users can self-host ntfy or use ntfy.sh with access tokens
- Config file permissions should be 600 (user-only read/write)

### Dependencies

- `mcp` — FastMCP framework (same as serve-mcp)
- `httpx` — Modern async HTTP client for publishing and subscribing to ntfy

### Action button limitations

- ntfy supports max 3 action buttons per notification
- If `options` has more than 3 items, truncate and add note to reply via app
- HTTP action buttons work on both iOS and Android
- Action buttons POST to the reply topic — no extra server needed

---

## Future Enhancements (not in initial build)

- **Rich formatting**: Use ntfy's markdown support for code blocks in notifications
- **Bidirectional chat**: Continuous conversation mode (not just single question/answer)
- **Image attachments**: Send screenshots via ntfy's attachment feature
- **Self-hosted ntfy**: Docker compose setup for fully private notifications
- **Rate limiting**: Avoid spamming the phone during rapid tool permission requests
