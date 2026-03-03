#!/usr/bin/env python3
"""Stop hook — notifies claude-remote server when Claude finishes responding.

Fires immediately when Claude stops and waits for user input: questions,
plan approval, task completion, etc. Covers cases that idle_prompt misses
(idle_prompt only fires after 60s of inactivity).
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
        "type": "stop",
        "session_id": os.path.basename(cwd),
        "cwd": cwd,
    })


if __name__ == "__main__":
    main()
