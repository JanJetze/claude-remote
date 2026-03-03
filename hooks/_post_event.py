"""Shared helper: POST events to claude-remote server (stdlib only)."""

import json
import os
import pathlib
import ssl
import urllib.request

_config_file = pathlib.Path.home() / ".config" / "claude-remote" / "config.json"
try:
    with open(_config_file) as _f:
        _config = json.load(_f)
except Exception:
    _config = {}

_port = _config.get("server_port", 7778)
_scheme = "https" if _config.get("tls_cert") else "http"
SERVER_URL = f"{_scheme}://localhost:{_port}"
AUTH_TOKEN = _config.get("auth_token", "")

# Allow self-signed certs (server uses auto-generated TLS cert)
_ssl_ctx = ssl.create_default_context()
_ssl_ctx.check_hostname = False
_ssl_ctx.verify_mode = ssl.CERT_NONE


def post_event(event):
    """POST event to server to track pending state. Best-effort."""
    url = f"{SERVER_URL}/api/events?token={AUTH_TOKEN}"
    req = urllib.request.Request(
        url,
        data=json.dumps(event).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=5, context=_ssl_ctx)
    except Exception:
        pass


def check_status():
    """Check if this is a claude-remote session and server is not paused."""
    if not os.environ.get("CLAUDE_REMOTE"):
        return False
    url = f"{SERVER_URL}/api/status?token={AUTH_TOKEN}"
    req = urllib.request.Request(url, method="GET")
    try:
        resp = urllib.request.urlopen(req, timeout=3, context=_ssl_ctx)
        data = json.loads(resp.read().decode())
        return not data.get("paused", False)
    except Exception:
        return False
