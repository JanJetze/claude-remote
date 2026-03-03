#!/usr/bin/env python3
"""Notification hook — notifies claude-remote server when Claude is idle.

Async hook: fires and forgets.
Matcher in settings.json should be "idle_prompt" to avoid duplicates
with the PermissionRequest hook.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from _post_event import check_status, post_event


def main():
    if not check_status():
        sys.exit(0)

    hook_input = json.load(sys.stdin)
    cwd = hook_input.get("cwd", "")

    post_event({
        "type": "notification",
        "session_id": os.path.basename(cwd),
        "notification_type": hook_input.get("notification_type", ""),
        "message": hook_input.get("message", ""),
        "cwd": cwd,
    })


if __name__ == "__main__":
    main()
