"""MCP server with tools for sending notifications and asking questions via ntfy."""

import json
import time

import httpx
from mcp.server.fastmcp import FastMCP

from ntfy_mcp.config import load_config, save_config

mcp = FastMCP("ntfy-mcp")


def _get_config():
    """Load config, raising an error if not set up."""
    config = load_config()
    if not config:
        raise RuntimeError("ntfy-mcp not configured. Run setup.sh first.")
    return config


@mcp.tool()
def notify(message: str, title: str = "Claude Code", priority: str = "default") -> str:
    """Send a one-way push notification to the user's phone via ntfy.

    Args:
        message: Notification body text
        title: Notification title
        priority: "low", "default", or "high"
    """
    config = _get_config()
    if not config.get("enabled", True):
        return "Notifications are disabled."

    server = config["server"]
    topic = config["topic"]

    resp = httpx.post(
        f"{server}/{topic}",
        content=message.encode(),
        headers={"Title": title, "Priority": priority, "Tags": "robot"},
        timeout=10,
    )
    resp.raise_for_status()
    return "Notification sent."


@mcp.tool()
def ask(question: str, options: list[str] | None = None) -> str:
    """Send a question to the user's phone and wait for a reply.

    Args:
        question: The question to ask
        options: Optional list of predefined answer choices (max 3)
    """
    config = _get_config()
    if not config.get("enabled", True):
        return "Notifications are disabled."

    server = config["server"]
    topic = config["topic"]
    reply_topic = config["reply_topic"]

    headers = {
        "Title": "Claude Code asks:",
        "Priority": "high",
        "Tags": "question",
    }

    body = question
    if options:
        options = options[:3]  # ntfy limit
        action_parts = []
        for opt in options:
            action_parts.append(
                f"http, {opt}, {server}/{reply_topic}, body={opt}, method=POST, clear=true"
            )
        headers["Actions"] = "; ".join(action_parts)
        body += "\n\n(Or reply in the ntfy app for a free-text response)"

    publish_time = int(time.time())
    resp = httpx.post(
        f"{server}/{topic}",
        content=body.encode(),
        headers=headers,
        timeout=10,
    )
    resp.raise_for_status()

    # Poll for reply
    deadline = time.time() + 300  # 5 min timeout
    while time.time() < deadline:
        try:
            url = f"{server}/{reply_topic}/json?poll=1&since={publish_time}"
            poll_resp = httpx.get(url, timeout=10)
            for line in poll_resp.text.strip().split("\n"):
                if not line:
                    continue
                msg = json.loads(line)
                if msg.get("event") != "message":
                    continue
                reply_body = msg.get("message", "").strip()
                if reply_body:
                    return reply_body
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(2)

    return "(No reply received within 5 minutes)"


@mcp.tool()
def get_config() -> dict:
    """Show current ntfy-mcp configuration and status. Useful for debugging setup."""
    config = _get_config()
    return {
        "server": config["server"],
        "topic": config["topic"],
        "reply_topic": config["reply_topic"],
        "enabled": config.get("enabled", True),
    }


@mcp.tool()
def set_enabled(enabled: bool) -> str:
    """Enable or disable ntfy-mcp notifications.

    Args:
        enabled: True to enable, False to disable
    """
    config = _get_config()
    config["enabled"] = enabled
    save_config(config)
    state = "enabled" if enabled else "disabled"
    return f"Notifications {state}."


if __name__ == "__main__":
    mcp.run()
