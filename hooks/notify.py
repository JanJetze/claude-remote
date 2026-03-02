#!/usr/bin/env python3
"""Notification hook — one-way alerts for idle, elicitation, etc."""

import json
import os
import pathlib
import sys
import urllib.request


def is_enabled_for_project():
    """Check if ntfy is enabled for the current project (.claude/ntfy-enabled)."""
    flag = pathlib.Path.cwd() / ".claude" / "ntfy-enabled"
    return flag.exists()


def main():
    if not is_enabled_for_project():
        sys.exit(0)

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
