# ntfy-mcp

Approve Claude Code permission requests from your phone.

When Claude Code needs permission to run a command, edit a file, etc., you get a push notification with **Allow** and **Deny** buttons — so Claude can keep working while you're away from your desk.

Built on [ntfy.sh](https://ntfy.sh), a free open-source push notification service.

## How it works

```
Permission dialog appears in Claude Code
       │
       ▼
PermissionRequest hook fires
       │
       ▼
Sends notification to phone ──► ntfy.sh ──push──► Phone
  (tool name, command, etc.)                        │
       │                                            │ tap [Allow] or [Deny]
       │   ┌────────────────────────────────────────┘
       │   ▼
Hook polls for reply ◄── Phone POSTs "allow" or "deny"
       │
       ▼
Returns decision to Claude Code
```

### What the notification looks like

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

## Components

| Component | Description |
|---|---|
| **PermissionRequest hook** | Sends permission prompts to your phone with Allow/Deny buttons. Waits for your response and relays it back to Claude Code. |
| **Notification hook** | One-way alerts for other events (Claude is idle, waiting for input). |
| **MCP server** *(optional)* | Tools Claude can use to proactively send you messages or ask questions (`notify()`, `ask()`). |

## Setup

### Prerequisites

- Docker
- Python 3 (system Python is fine — hooks use only stdlib)
- [ntfy app](https://ntfy.sh) on your phone ([iOS](https://apps.apple.com/app/ntfy/id1625396347) / [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy))

### Install

```bash
git clone https://github.com/JanJetze/ntfy-mcp.git
cd ntfy-mcp
./setup.sh
```

The setup script will:
1. Build the Docker image for the MCP server
2. Generate a config with random topic names at `~/.config/ntfy-mcp/config.json`
3. Print step-by-step instructions for the remaining setup

### Configure Claude Code

Add the hooks to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PermissionRequest": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "python3 /path/to/ntfy-mcp/hooks/permission_handler.py",
            "timeout": 310
          }
        ]
      }
    ],
    "Notification": [
      {
        "matcher": "idle_prompt|elicitation_dialog",
        "hooks": [
          {
            "type": "command",
            "command": "python3 /path/to/ntfy-mcp/hooks/notify.py",
            "async": true
          }
        ]
      }
    ]
  }
}
```

Replace `/path/to/ntfy-mcp` with the actual path where you cloned the repo.

### Subscribe on your phone

Open the ntfy app and subscribe to the two topics printed by `setup.sh`. These are randomly generated and stored in `~/.config/ntfy-mcp/config.json`.

### Optional: MCP server

If you want Claude to proactively send you notifications or ask questions:

```bash
claude mcp add ntfy-mcp -- docker run --rm -i -v ~/.config/ntfy-mcp:/root/.config/ntfy-mcp:ro ntfy-mcp
```

This gives Claude access to:
- `notify(message)` — send a push notification
- `ask(question, options?)` — ask a question and wait for your reply
- `get_config()` — show current config
- `set_enabled(enabled)` — toggle notifications on/off

### Restart Claude Code

Hooks are captured at startup, so restart Claude Code after configuring.

## Configuration

Stored at `~/.config/ntfy-mcp/config.json`:

```json
{
  "server": "https://ntfy.sh",
  "topic": "claude-<random>",
  "reply_topic": "claude-<random>",
  "enabled": true
}
```

- **`enabled`** — master toggle. Set to `false` to disable everything without removing hooks.
- **Environment overrides** — `NTFY_SERVER`, `NTFY_TOPIC`, `NTFY_REPLY_TOPIC` override config file values.

## How it handles timeouts

If you don't respond to a permission request within 5 minutes, the hook exits silently and Claude Code falls through to the normal terminal prompt. So if you happen to be at your desk, you can just approve there instead.

## Security

- Topic names are randomly generated — the name is effectively the password
- Config file is set to `600` (user-only read/write)
- For extra security, self-host ntfy or use ntfy.sh with access tokens
- Hook scripts use only Python stdlib (no dependencies)

## License

MIT
