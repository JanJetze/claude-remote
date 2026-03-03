"""claude-remote server: QR code page, push notifications, session management."""

import io
import json
import logging
import os
import pathlib
import socket
import subprocess
import time

import aiohttp
from aiohttp import web
import qrcode
import qrcode.image.svg

log = logging.getLogger(__name__)

CONFIG_DIR = pathlib.Path.home() / ".config" / "claude-remote"
CONFIG_FILE = CONFIG_DIR / "config.json"
STATIC_DIR = pathlib.Path(__file__).parent / "static"

# In-memory state
push_subscriptions: list[dict] = []
paused = False
pending_attention: dict[str, dict] = {}   # session_id -> event info
last_ack: dict[str, float] = {}           # session_id -> timestamp
last_heartbeat: float = 0.0              # last terminal page heartbeat


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        raise RuntimeError(f"Config not found at {CONFIG_FILE}. Run setup.sh first.")
    with open(CONFIG_FILE) as f:
        return json.load(f)


def get_lan_ip() -> str:
    """Get the LAN IP address of this machine."""
    # Prefer explicit env var (needed when running inside Docker)
    env_ip = os.environ.get("LAN_IP")
    if env_ip:
        return env_ip
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "localhost"


def make_qr_svg(url: str) -> str:
    """Generate a QR code as an SVG string."""
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()


def get_ttyd_url(config: dict) -> str:
    """Build the ttyd URL from config."""
    lan_ip = get_lan_ip()
    port = config.get("ttyd_port", 7779)
    scheme = "https" if config.get("tls_cert") else "http"
    return f"{scheme}://{lan_ip}:{port}"


def get_landing_url(config: dict) -> str:
    """Build the landing page URL with auth token."""
    lan_ip = get_lan_ip()
    port = config.get("server_port", 7778)
    scheme = "https" if config.get("tls_cert") else "http"
    token = config.get("auth_token", "")
    return f"{scheme}://{lan_ip}:{port}?token={token}"


def require_auth(handler):
    """Decorator to require auth token on API routes."""
    async def wrapper(request):
        config = request.app["config"]
        token = request.query.get("token", "")
        if token != config["auth_token"]:
            raise web.HTTPUnauthorized(text="Invalid or missing token")
        return await handler(request)
    return wrapper


async def handle_index(request):
    """Serve the landing page."""
    return web.FileResponse(STATIC_DIR / "index.html")


async def handle_sw(request):
    """Serve service worker from root scope (required for push notifications)."""
    return web.FileResponse(STATIC_DIR / "sw.js")



async def handle_qr(request):
    """Return a QR code SVG for the given URL."""
    url = request.query.get("url", "")
    if not url:
        url = get_landing_url(request.app["config"])
    svg = make_qr_svg(url)
    return web.Response(text=svg, content_type="image/svg+xml")


async def handle_config_public(request):
    """Return public config needed by the frontend (no secrets)."""
    config = request.app["config"]
    lan_ip = get_lan_ip()
    ntfy_port = config.get("ntfy_port", 2586)
    return web.json_response({
        "ttyd_url": get_ttyd_url(config),
        "landing_url": get_landing_url(config),
        "vapid_public_key": config.get("vapid_public_key", ""),
        "server_port": config.get("server_port", 7778),
        "ttyd_port": config.get("ttyd_port", 7779),
        "ntfy_port": ntfy_port,
        "ntfy_topic": "claude-remote",
        "lan_ip": lan_ip,
    })


@require_auth
async def handle_sessions(request):
    """List active tmux sessions.

    When running in Docker, reads from a marker file written by the host
    claude_remote script (since Unix sockets can't cross the Docker VM
    boundary on macOS). Falls back to running tmux directly when the
    server runs on the host.
    """
    global last_heartbeat
    if request.query.get("heartbeat") == "1":
        last_heartbeat = time.time()
        # Auto-clear pending for the session the user is currently viewing
        active = request.query.get("active", "")
        if active and active in pending_attention:
            if time.time() - pending_attention[active]["time"] > 10:
                pending_attention.pop(active, None)
                last_ack[active] = time.time()

    # Clean up stale pending entries (5 min TTL)
    now = time.time()
    expired = [sid for sid, info in pending_attention.items() if now - info["time"] > 300]
    for sid in expired:
        pending_attention.pop(sid, None)

    sessions = []

    # Check for session marker file (written by bin/claude_remote on the host)
    session_file = CONFIG_DIR / "active_sessions"
    if session_file.exists():
        for name in session_file.read_text().strip().splitlines():
            name = name.strip()
            if name:
                sessions.append({"name": name, "windows": 1, "attached": True})
    else:
        # Fallback: try tmux directly (works when server runs on the host)
        try:
            result = subprocess.run(
                ["tmux", "list-sessions", "-F", "#{session_name}:#{session_windows}:#{session_attached}"],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                for line in result.stdout.strip().split("\n"):
                    if not line:
                        continue
                    parts = line.split(":")
                    sessions.append({
                        "name": parts[0],
                        "windows": int(parts[1]) if len(parts) > 1 else 1,
                        "attached": int(parts[2]) > 0 if len(parts) > 2 else False,
                    })
        except Exception as e:
            log.debug("tmux list-sessions failed: %s", e)

    # Annotate sessions with pending attention state
    for s in sessions:
        s["pending"] = s["name"] in pending_attention

    return web.json_response({"sessions": sessions})


async def send_ntfy(config: dict, title: str, body: str):
    """Send notification via ntfy server. Best-effort."""
    ntfy_port = config.get("ntfy_port", 2586)
    # Inside Docker (LAN_IP env set), use Docker service name; otherwise localhost
    if os.environ.get("LAN_IP"):
        ntfy_url = "http://ntfy:80/claude-remote"
    else:
        ntfy_url = f"http://localhost:{ntfy_port}/claude-remote"

    lan_ip = get_lan_ip()
    ttyd_port = config.get("ttyd_port", 7779)
    server_port = config.get("server_port", 7778)
    scheme = "https" if config.get("tls_cert") else "http"
    token = config.get("auth_token", "")
    click_url = f"{scheme}://{lan_ip}:{ttyd_port}?server_port={server_port}&token={token}"

    try:
        async with aiohttp.ClientSession() as session:
            await session.post(
                ntfy_url,
                data=body.encode(),
                headers={
                    "Title": title,
                    "Priority": "high",
                    "Tags": "robot",
                    "Click": click_url,
                },
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception as e:
        log.debug("ntfy send failed: %s", e)


@require_auth
async def handle_events(request):
    """Receive events from hooks and send push notifications."""
    global paused
    if paused:
        return web.json_response({"status": "paused", "pushed": False})

    event = await request.json()
    event_type = event.get("type", "unknown")
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input", {})
    session_id = event.get("session_id", "")

    # Track pending attention for this session
    if session_id:
        pending_attention[session_id] = {"type": event_type, "time": time.time()}

    # Build notification text
    if event_type == "permission_request":
        title = f"Permission: {tool_name}"
        if tool_name == "Bash":
            cmd = tool_input.get("command", "")
            body = cmd[:200] if cmd else "Run command"
        elif tool_name in ("Edit", "Write"):
            body = tool_input.get("file_path", "")[:200]
        else:
            body = f"{tool_name}"
    elif event_type == "stop":
        title = "Claude Code"
        body = "Waiting for your input"
    elif event_type == "notification":
        ntype = event.get("notification_type", "")
        title = "Claude Code"
        body = "Needs your attention" if ntype == "idle_prompt" else ntype.replace("_", " ").title()
    else:
        title = "Claude Code"
        body = event_type

    # Suppress push if user recently acknowledged this session (within 15s)
    if session_id and last_ack.get(session_id, 0) > time.time() - 15:
        return web.json_response({"status": "ok", "pushed": 0, "suppressed": True})

    pushed = await send_push_to_all(request.app["config"], title, body, session_id)

    # Send ntfy only if terminal page is NOT active (no heartbeat in last 15s)
    terminal_active = (time.time() - last_heartbeat) < 15
    if not terminal_active:
        await send_ntfy(request.app["config"], title, body)

    return web.json_response({"status": "ok", "pushed": pushed, "ntfy": not terminal_active})


@require_auth
async def handle_status_get(request):
    """Return pause state."""
    return web.json_response({"paused": paused})


@require_auth
async def handle_status_post(request):
    """Toggle or set pause state."""
    global paused
    data = await request.json()
    if "paused" in data:
        paused = data["paused"]
    else:
        paused = not paused
    return web.json_response({"paused": paused})


@require_auth
async def handle_ack(request):
    """Acknowledge attention for a session, clearing pending state."""
    data = await request.json()
    session_id = data.get("session_id", "")
    if session_id:
        pending_attention.pop(session_id, None)
        last_ack[session_id] = time.time()
    return web.json_response({"status": "ok"})


async def handle_push_subscribe(request):
    """Register a Web Push subscription."""
    sub = await request.json()
    # Avoid duplicates by endpoint
    endpoint = sub.get("endpoint", "")
    for existing in push_subscriptions:
        if existing.get("endpoint") == endpoint:
            push_subscriptions.remove(existing)
            break
    push_subscriptions.append(sub)
    log.info("Push subscription registered: %s...", endpoint[:60])
    return web.json_response({"status": "subscribed"})


async def send_push_to_all(config: dict, title: str, body: str, session_id: str = "") -> int:
    """Send Web Push notification to all subscriptions. Returns count of successful pushes."""
    if not push_subscriptions:
        return 0

    private_key = config.get("vapid_private_key")
    vapid_email = config.get("vapid_email", "mailto:user@example.com")
    if not private_key:
        log.warning("No VAPID private key configured, cannot send push")
        return 0

    from pywebpush import webpush, WebPushException

    ttyd_url = get_ttyd_url(config)
    payload = json.dumps({
        "title": title,
        "body": body,
        "url": ttyd_url,
        "session_id": session_id,
    })

    vapid_claims = {
        "sub": vapid_email,
    }

    count = 0
    failed = []
    for sub in push_subscriptions:
        try:
            webpush(
                subscription_info=sub,
                data=payload,
                vapid_private_key=private_key,
                vapid_claims=vapid_claims,
            )
            count += 1
        except WebPushException as e:
            log.warning("Push failed for %s: %s", sub.get("endpoint", "")[:60], e)
            if "410" in str(e) or "404" in str(e):
                failed.append(sub)
        except Exception as e:
            log.warning("Push error: %s", e)

    # Clean up expired subscriptions
    for sub in failed:
        if sub in push_subscriptions:
            push_subscriptions.remove(sub)

    return count


@web.middleware
async def cors_middleware(request, handler):
    """Allow cross-origin requests from the ttyd custom page."""
    if request.method == "OPTIONS":
        response = web.Response()
    else:
        response = await handler(request)
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


def create_app(config: dict | None = None) -> web.Application:
    if config is None:
        config = load_config()

    app = web.Application(middlewares=[cors_middleware])
    app["config"] = config

    app.router.add_get("/", handle_index)
    app.router.add_get("/sw.js", handle_sw)

    app.router.add_get("/api/qr", handle_qr)
    app.router.add_get("/api/config", handle_config_public)
    app.router.add_get("/api/sessions", handle_sessions)
    app.router.add_post("/api/events", handle_events)
    app.router.add_post("/api/ack", handle_ack)
    app.router.add_get("/api/status", handle_status_get)
    app.router.add_post("/api/status", handle_status_post)
    app.router.add_post("/api/push-subscribe", handle_push_subscribe)
    app.router.add_static("/static/", STATIC_DIR)

    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config()
    host = config.get("host", "0.0.0.0")
    port = config.get("server_port", 7778)

    ssl_ctx = None
    if config.get("tls_cert") and config.get("tls_key"):
        import ssl
        cert_path = pathlib.Path(config["tls_cert"])
        key_path = pathlib.Path(config["tls_key"])
        # Resolve relative paths against CONFIG_DIR
        if not cert_path.is_absolute():
            cert_path = CONFIG_DIR / cert_path
        if not key_path.is_absolute():
            key_path = CONFIG_DIR / key_path
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(str(cert_path), str(key_path))

    app = create_app(config)

    lan_ip = get_lan_ip()
    scheme = "https" if ssl_ctx else "http"
    log.info("Starting claude-remote server on %s:%d", host, port)
    log.info("Landing page: %s://%s:%d", scheme, lan_ip, port)
    log.info("ttyd URL: %s", get_ttyd_url(config))

    web.run_app(app, host=host, port=port, ssl_context=ssl_ctx)


if __name__ == "__main__":
    main()
