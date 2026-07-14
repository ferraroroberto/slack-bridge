"""Bridge configuration: committed config.json + token resolution.

Non-secret wiring (allowed Slack ids, command allowlist, repo paths) lives in
the committed ``config.json`` — same posture as fleet-config's
``hooks/projects.toml`` committing real channel ids (fleet-config#139): ids
aren't secrets, only the tokens are.

Tokens are resolved like fleet-config's ``slack_notify._resolve_token``:
environment variable first, then a direct read of ``~/.claude/settings.json``'s
``env`` block. That file is the tokens' one home on this machine (see
CLAUDE.md — the sanctioned exception to "secrets live in .env"), and reading it
directly keeps the bridge working under launchers that don't inject the env
block (Task Scheduler, a bare terminal, tray.bat).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_JSON_PATH = REPO_ROOT / "config.json"
SETTINGS_JSON_PATH = Path.home() / ".claude" / "settings.json"
SETTINGS_JSON_PATH_ENV_VAR = "CLAUDE_SETTINGS_JSON_PATH"

BOT_TOKEN_ENV_VAR = "SLACK_BOT_TOKEN"
APP_TOKEN_ENV_VAR = "SLACK_APP_TOKEN"


def _token_from_settings(name: str) -> Optional[str]:
    """Read a token from ``~/.claude/settings.json``'s ``env`` block.

    Never raises: a missing/unreadable/malformed file or a blank value just
    means "no token from this source". ``CLAUDE_SETTINGS_JSON_PATH`` overrides
    the path so tests can point this at a temp file.
    """
    path = Path(os.environ.get(SETTINGS_JSON_PATH_ENV_VAR) or SETTINGS_JSON_PATH)
    try:
        with path.open("r", encoding="utf-8") as fh:
            settings = json.load(fh)
        token = settings.get("env", {}).get(name)
        return token or None
    except (OSError, ValueError, AttributeError):
        return None


def resolve_token(name: str) -> Optional[str]:
    """Resolve a token: environment variable → settings.json ``env`` block."""
    return os.getenv(name) or _token_from_settings(name)


@dataclass
class Config:
    """Parsed, validated view of ``config.json``."""

    allowed_users: List[str]
    allowed_channels: List[str]              # optional extra channels beyond DMs
    command_allowlist: Dict[str, str]        # "/skill" or "!shorthand" → repo cwd
    default_repo: str                        # Mode-B (open chat) cwd
    fleet_config_path: str = "E:/automation/fleet-config"
    claude_cmd: str = "claude"
    claude_timeout_s: int = 1800
    reply_chunk_chars: int = 3900
    log_file: str = field(default="")

    @property
    def slack_notify_script(self) -> str:
        """Absolute path to fleet-config's slack_notify.py (the reply transport)."""
        return str(Path(self.fleet_config_path) / "hooks" / "slack_notify.py")

    @property
    def fleet_python(self) -> str:
        """fleet-config's own venv interpreter, used to run slack_notify.py."""
        return str(Path(self.fleet_config_path) / ".venv" / "Scripts" / "python.exe")


def load_config(path: Optional[Path] = None) -> Config:
    """Load and validate ``config.json``. Raises on a malformed file — the

    bridge must not come up half-configured (an empty allowlist would either
    lock everyone out or, worse, be papered over silently).
    """
    path = path or CONFIG_JSON_PATH
    with path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)

    allowed_users = list(raw.get("allowed_users", []))
    if not allowed_users:
        raise ValueError("config.json: allowed_users must not be empty")
    default_repo = raw.get("default_repo", "")
    if not default_repo:
        raise ValueError("config.json: default_repo is required")

    return Config(
        allowed_users=allowed_users,
        allowed_channels=list(raw.get("allowed_channels", [])),
        command_allowlist=dict(raw.get("command_allowlist", {})),
        default_repo=default_repo,
        fleet_config_path=raw.get("fleet_config_path", "E:/automation/fleet-config"),
        claude_cmd=raw.get("claude_cmd", "claude"),
        claude_timeout_s=int(raw.get("claude_timeout_s", 1800)),
        reply_chunk_chars=int(raw.get("reply_chunk_chars", 3900)),
        log_file=raw.get("log_file", str(REPO_ROOT / "state" / "bridge.log")),
    )
