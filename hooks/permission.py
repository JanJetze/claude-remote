#!/usr/bin/env python3
"""PermissionRequest hook — notifies claude-remote server.

Async hook: fires and forgets. Does NOT block or return a decision.
The user approves via the ttyd terminal.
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
    tool_name = hook_input.get("tool_name", "Unknown")
    tool_input = hook_input.get("tool_input", {})

    post_event({
        "type": "permission_request",
        "session_id": os.path.basename(cwd),
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": cwd,
    })


if __name__ == "__main__":
    main()
