"""Per-channel Claude session ids — the bridge's conversation memory.

One Slack channel (DM) ⇄ one long-running ``claude`` session: the first
message in a channel mints a uuid used with ``--session-id``, every later
message passes ``--resume <uuid>`` so the conversation continues. A different
channel gets its own uuid → fresh context (acceptance criterion in
fleet-config#177).

State lives in ``state/sessions.json`` (gitignored). Writes are atomic
(tmp + replace) so a crash mid-write can't corrupt the store.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Dict, Tuple


class SessionStore:
    """Thread-safe channel → session-id map persisted as JSON."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._sessions: Dict[str, str] = self._load()

    def _load(self) -> Dict[str, str]:
        try:
            with self._path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            return {str(k): str(v) for k, v in data.items()}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(self._sessions, fh, indent=2)
        os.replace(tmp, self._path)

    def get_or_create(self, channel: str) -> Tuple[str, bool]:
        """Return ``(session_id, is_new)`` for a channel, minting on first use."""
        with self._lock:
            existing = self._sessions.get(channel)
            if existing:
                return existing, False
            session_id = str(uuid.uuid4())
            self._sessions[channel] = session_id
            self._save()
            return session_id, True

    def reset(self, channel: str) -> str:
        """Mint a fresh session id for a channel (e.g. after a failed resume)."""
        with self._lock:
            session_id = str(uuid.uuid4())
            self._sessions[channel] = session_id
            self._save()
            return session_id
