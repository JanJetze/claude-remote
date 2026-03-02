#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_DIR="$HOME/.config/ntfy-mcp"
CONFIG_FILE="$CONFIG_DIR/config.json"
IMAGE_NAME="ntfy-mcp"

echo "=== ntfy-mcp setup ==="
echo

# 1. Build Docker image
echo "Building Docker image..."
docker build -t "$IMAGE_NAME" "$SCRIPT_DIR"

# 2. Generate config if needed
if [ -f "$CONFIG_FILE" ]; then
    echo "Config already exists at $CONFIG_FILE"
else
    echo "Generating config..."
    mkdir -p "$CONFIG_DIR"
    TOPIC="claude-$(python3 -c "import secrets; print(secrets.token_hex(5))")"
    REPLY_TOPIC="claude-$(python3 -c "import secrets; print(secrets.token_hex(5))")"
    cat > "$CONFIG_FILE" <<EOF
{
  "server": "https://ntfy.sh",
  "topic": "$TOPIC",
  "reply_topic": "$REPLY_TOPIC",
  "enabled": true
}
EOF
    chmod 600 "$CONFIG_FILE"
    echo "Config created at $CONFIG_FILE"
fi

# Read config values for instructions
SERVER=$(python3 -c "import json; c=json.load(open('$CONFIG_FILE')); print(c['server'])")
TOPIC=$(python3 -c "import json; c=json.load(open('$CONFIG_FILE')); print(c['topic'])")
REPLY_TOPIC=$(python3 -c "import json; c=json.load(open('$CONFIG_FILE')); print(c['reply_topic'])")

echo
echo "=== Setup complete! ==="
echo
echo "--- Next steps ---"
echo
echo "1. Install the ntfy app on your phone:"
echo "   iOS:     https://apps.apple.com/app/ntfy/id1625396347"
echo "   Android: https://play.google.com/store/apps/details?id=io.heckel.ntfy"
echo
echo "2. Subscribe to these topics in the ntfy app:"
echo "   - $TOPIC"
echo "   - $REPLY_TOPIC"
echo
echo "3. Add the MCP server to Claude Code:"
echo "   claude mcp add ntfy-mcp -- docker run --rm -i -v $HOME/.config/ntfy-mcp:/root/.config/ntfy-mcp:ro $IMAGE_NAME"
echo
echo "4. Add hooks to ~/.claude/settings.json:"
cat <<EOF

{
  "hooks": {
    "PermissionRequest": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "python3 $SCRIPT_DIR/hooks/permission_handler.py",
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
            "command": "python3 $SCRIPT_DIR/hooks/notify.py",
            "async": true
          }
        ]
      }
    ]
  }
}

EOF
echo "5. Restart Claude Code (hooks are captured at startup)."
echo
echo "You're all set! Try sending a test notification:"
echo "   curl -d 'Hello from ntfy-mcp!' $SERVER/$TOPIC"
