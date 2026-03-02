"""Shared logic for hook scripts — send notifications and poll replies via ntfy.

Uses only Python stdlib (urllib, json, time) so hooks work without a venv.
"""

import json
import time
import urllib.error
import urllib.request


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


def send_notification(server, topic, message, title="Claude Code", priority="default", tags="robot", actions=None):
    """Send a notification to ntfy. Returns the publish timestamp."""
    headers = {
        "Title": title,
        "Priority": priority,
        "Tags": tags,
    }
    if actions:
        headers["Actions"] = actions

    publish_time = int(time.time())
    req = urllib.request.Request(
        f"{server}/{topic}",
        data=message.encode(),
        headers=headers,
        method="POST",
    )
    urllib.request.urlopen(req, timeout=10)
    return publish_time


def poll_for_reply(server, reply_topic, since, timeout=300, interval=2):
    """Poll reply topic for a response. Returns the message body or None on timeout."""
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
                body = msg.get("message", "").strip()
                if body:
                    return body
        except (urllib.error.URLError, json.JSONDecodeError):
            pass
        time.sleep(interval)

    return None
