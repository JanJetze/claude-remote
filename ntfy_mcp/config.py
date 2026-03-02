"""Config loading/saving for ntfy-mcp."""

import json
import os
import pathlib
import secrets
import stat

CONFIG_DIR = pathlib.Path.home() / ".config" / "ntfy-mcp"
CONFIG_PATH = CONFIG_DIR / "config.json"

DEFAULT_SERVER = "https://ntfy.sh"


def _generate_topic():
    """Generate a random topic name."""
    suffix = secrets.token_hex(5)
    return f"claude-{suffix}"


def load_config():
    """Load config from file with env var overrides. Returns None if no config exists."""
    if not CONFIG_PATH.exists():
        return None
    with open(CONFIG_PATH) as f:
        config = json.load(f)
    # Env vars override file values
    config["server"] = os.environ.get("NTFY_SERVER", config.get("server", DEFAULT_SERVER))
    config["topic"] = os.environ.get("NTFY_TOPIC", config.get("topic"))
    config["reply_topic"] = os.environ.get("NTFY_REPLY_TOPIC", config.get("reply_topic"))
    config.setdefault("enabled", True)
    return config


def create_default_config():
    """Create config with random topics. Returns the new config dict."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    config = {
        "server": DEFAULT_SERVER,
        "topic": _generate_topic(),
        "reply_topic": _generate_topic(),
        "enabled": True,
    }
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)
    # User-only read/write
    CONFIG_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return config


def save_config(config):
    """Save config to file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)
    CONFIG_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)
