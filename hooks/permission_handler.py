#!/usr/bin/env python3
"""PermissionRequest hook — sends permission prompts to phone via ntfy, waits for reply."""

import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request


def load_config():
    config_path = pathlib.Path.home() / ".config" / "ntfy-mcp" / "config.json"
    if not config_path.exists():
        return None
    with open(config_path) as f:
        config = json.load(f)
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

    return None


def is_enabled_for_project():
    """Check if ntfy is enabled for the current project (.claude/ntfy-enabled)."""
    flag = pathlib.Path.cwd() / ".claude" / "ntfy-enabled"
    return flag.exists()


def main():
    if not is_enabled_for_project():
        sys.exit(0)

    config = load_config()
    if not config or not config.get("enabled", True):
        sys.exit(0)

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
    # Timeout: exit 0 with no output — falls through to normal terminal prompt


if __name__ == "__main__":
    main()
