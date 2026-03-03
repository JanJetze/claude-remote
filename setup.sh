#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_DIR="$HOME/.config/claude-remote"
CONFIG_FILE="$CONFIG_DIR/config.json"

echo "=== claude-remote setup ==="
echo

# 1. Check dependencies
echo "Checking dependencies..."

if ! command -v tmux &>/dev/null; then
    echo "ERROR: tmux is not installed."
    echo "  macOS: brew install tmux"
    echo "  Linux: sudo apt install tmux"
    exit 1
fi
echo "  tmux: $(tmux -V)"

if ! command -v ttyd &>/dev/null; then
    echo "ERROR: ttyd is not installed."
    echo "  macOS: brew install ttyd"
    echo "  Linux: sudo apt install ttyd"
    exit 1
fi
echo "  ttyd: $(ttyd --version 2>&1 | head -1)"

if ! command -v docker &>/dev/null; then
    echo "ERROR: Docker is not installed."
    exit 1
fi
echo "  docker: $(docker --version | head -1)"

# 2. Build Docker image first (needed for VAPID key generation)
echo
echo "Building Docker image..."
docker build -t claude-remote "$SCRIPT_DIR"

# Detect LAN IP (used for TLS cert SAN and landing page URLs)
LAN_IP=$(python3 -c "
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.connect(('8.8.8.8', 80))
print(s.getsockname()[0])
s.close()
" 2>/dev/null || echo "localhost")

# 3. Generate config if needed
if [ -f "$CONFIG_FILE" ]; then
    echo
    echo "Config already exists at $CONFIG_FILE"
    echo "(Delete it and re-run setup to regenerate)"
else
    echo
    echo "Generating config..."
    mkdir -p "$CONFIG_DIR"

    AUTH_TOKEN=$(python3 -c "import secrets; print(secrets.token_hex(16))")

    # Generate VAPID keys using the Docker image (has py-vapid installed)
    echo "Generating VAPID keys for Web Push..."
    VAPID_KEYS=$(docker run --rm --entrypoint python3 claude-remote -c "
from py_vapid import Vapid
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import base64, json
v = Vapid()
v.generate_keys()
priv_pem = v.private_pem().decode()
pub_bytes = v.private_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
pub_b64 = base64.urlsafe_b64encode(pub_bytes).rstrip(b'=').decode()
print(json.dumps({'private': priv_pem, 'public': pub_b64}))
")

    VAPID_PRIVATE=$(echo "$VAPID_KEYS" | python3 -c "import sys,json; print(json.load(sys.stdin)['private'])")
    VAPID_PUBLIC=$(echo "$VAPID_KEYS" | python3 -c "import sys,json; print(json.load(sys.stdin)['public'])")

    # Write config using python3 to handle the multiline PEM key properly
    python3 -c "
import json
config = {
    'server_port': 7778,
    'ttyd_port': 7779,
    'ntfy_port': 2586,
    'auth_token': '$AUTH_TOKEN',
    'host': '0.0.0.0',
    'tls_cert': 'tls/cert.pem',
    'tls_key': 'tls/key.pem',
    'vapid_private_key': '''$VAPID_PRIVATE'''.strip(),
    'vapid_public_key': '$VAPID_PUBLIC',
    'vapid_email': 'mailto:user@example.com'
}
with open('$CONFIG_FILE', 'w') as f:
    json.dump(config, f, indent=2)
"
    chmod 600 "$CONFIG_FILE"
    echo "Config created at $CONFIG_FILE"
fi

# 4. Generate TLS certificate if needed (runs even on re-runs)
TLS_DIR="$CONFIG_DIR/tls"
if [ ! -f "$TLS_DIR/cert.pem" ]; then
    echo
    echo "Generating self-signed TLS certificate..."
    mkdir -p "$TLS_DIR"
    # Generate cert inside Docker (macOS LibreSSL lacks -addext support)
    docker run --rm --entrypoint python3 -v "$TLS_DIR:/tls" claude-remote -c "
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import ipaddress, datetime as dt

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'claude-remote')])
now = dt.datetime.now(dt.UTC)
cert = (x509.CertificateBuilder()
    .subject_name(name)
    .issuer_name(name)
    .public_key(key.public_key())
    .serial_number(x509.random_serial_number())
    .not_valid_before(now)
    .not_valid_after(now + dt.timedelta(days=3650))
    .add_extension(x509.SubjectAlternativeName([
        x509.IPAddress(ipaddress.ip_address('$LAN_IP')),
        x509.IPAddress(ipaddress.ip_address('127.0.0.1')),
        x509.DNSName('localhost'),
    ]), critical=False)
    .sign(key, hashes.SHA256()))

open('/tls/key.pem','wb').write(key.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.TraditionalOpenSSL,
    serialization.NoEncryption()))
open('/tls/cert.pem','wb').write(cert.public_bytes(serialization.Encoding.PEM))
print('OK')
"
    chmod 600 "$TLS_DIR/key.pem"
    echo "  TLS cert generated (SAN: $LAN_IP, 127.0.0.1, localhost)"
else
    echo "  TLS cert: OK ($TLS_DIR/)"
fi

# Ensure config has TLS paths and ntfy_port (patch existing configs)
python3 -c "
import json
with open('$CONFIG_FILE') as f:
    config = json.load(f)
changed = False
if not config.get('tls_cert') or not config.get('tls_key'):
    config['tls_cert'] = 'tls/cert.pem'
    config['tls_key'] = 'tls/key.pem'
    changed = True
if 'ntfy_port' not in config:
    config['ntfy_port'] = 2586
    changed = True
if changed:
    with open('$CONFIG_FILE', 'w') as f:
        json.dump(config, f, indent=2)
    print('  Config updated')
"

# Read config values
AUTH_TOKEN=$(python3 -c "import json; print(json.load(open('$CONFIG_FILE'))['auth_token'])")

# 5. Check Claude hooks and install
chmod +x "$SCRIPT_DIR/bin/claude_remote"

REMAINING_STEPS=()

check_claude_hooks() {
    local settings_file="$HOME/.claude/settings.json"
    local expected_permission="python3 $SCRIPT_DIR/hooks/permission.py"
    local expected_notification="python3 $SCRIPT_DIR/hooks/notification.py"
    local expected_stop="python3 $SCRIPT_DIR/hooks/stop.py"

    local hooks_ok=true
    if [ ! -f "$settings_file" ]; then
        hooks_ok=false
    else
        if ! grep -q "$expected_permission" "$settings_file" 2>/dev/null; then
            hooks_ok=false
        fi
        if ! grep -q "$expected_notification" "$settings_file" 2>/dev/null; then
            hooks_ok=false
        fi
        if ! grep -q "$expected_stop" "$settings_file" 2>/dev/null; then
            hooks_ok=false
        fi
    fi

    if [ "$hooks_ok" = false ]; then
        REMAINING_STEPS+=("$(cat <<STEP
Add hooks to ~/.claude/settings.json (merge into existing "hooks" key):

{
  "hooks": {
    "PermissionRequest": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "python3 $SCRIPT_DIR/hooks/permission.py",
            "async": true
          }
        ]
      }
    ],
    "Notification": [
      {
        "matcher": "idle_prompt",
        "hooks": [
          {
            "type": "command",
            "command": "python3 $SCRIPT_DIR/hooks/notification.py",
            "async": true
          }
        ]
      }
    ],
    "Stop": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "python3 $SCRIPT_DIR/hooks/stop.py",
            "async": true
          }
        ]
      }
    ]
  }
}
STEP
)")
    else
        echo "  Claude hooks: OK (found in $settings_file)"
    fi
}

echo
echo "Checking configuration..."
check_claude_hooks

echo
if [ ${#REMAINING_STEPS[@]} -eq 0 ]; then
    REMOTE_SCRIPT="$SCRIPT_DIR/bin/claude_remote"
    if [ -d "$HOME/.local/bin" ]; then
        ln -sf "$REMOTE_SCRIPT" "$HOME/.local/bin/claude_remote"
        echo "  claude_remote: installed to ~/.local/bin/"
    else
        mkdir -p "$HOME/.local/bin"
        ln -sf "$REMOTE_SCRIPT" "$HOME/.local/bin/claude_remote"
        echo "  claude_remote: installed to ~/.local/bin/ (created directory)"
        echo "  Make sure ~/.local/bin is in your PATH"
    fi
    echo
    echo "=== All set! ==="
    echo
    echo "Use claude_remote instead of claude:"
    echo "   cd myproject && claude_remote"
    echo
    SCHEME="http"
    [ -f "$TLS_DIR/cert.pem" ] && SCHEME="https"
    echo "Landing page:"
    echo "   $SCHEME://$LAN_IP:7778?token=$AUTH_TOKEN"
    echo "   $SCHEME://localhost:7778?token=$AUTH_TOKEN"
else
    echo "=== Almost done! Complete these remaining steps: ==="
    STEP_NUM=1
    for step in "${REMAINING_STEPS[@]}"; do
        echo
        echo "$STEP_NUM. $step"
        STEP_NUM=$((STEP_NUM + 1))
    done
    echo
    echo "Then re-run ./setup.sh to verify and install claude_remote."
fi
echo
