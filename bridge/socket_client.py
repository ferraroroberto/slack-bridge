"""Socket Mode I/O shell: connect, receive, route, run, reply.

All decisions live in ``router`` (pure, unit-tested); this module is the thin
imperative layer. Design points, each anchored to a failure mode:

* **Ack the envelope immediately**, before any work — Slack redelivers
  unacked envelopes after ~3s, which would double-run prompts.
* **Dedupe on the event's ``client_msg_id``/ts** — reconnects can replay
  recently delivered events even after an ack.
* **Serialize per channel** — ``claude -p`` runs for minutes; a follow-up DM
  must queue behind the running turn (same session id — two concurrent
  ``--resume`` of one session is undefined), while a different channel runs
  in parallel. One worker thread per message, gated by a per-channel lock.
* **⏳ ack message in-thread** so a phone user knows the machine took the job
  and doesn't re-send (which would queue a duplicate run).
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Dict, Optional

from slack_sdk.socket_mode import SocketModeClient
from slack_sdk.socket_mode.request import SocketModeRequest
from slack_sdk.socket_mode.response import SocketModeResponse
from slack_sdk.web import WebClient

from . import claude_runner, replier, router
from .config import APP_TOKEN_ENV_VAR, BOT_TOKEN_ENV_VAR, Config, resolve_token
from .session_store import SessionStore

logger = logging.getLogger("bridge.socket_client")

_DEDUPE_MAX = 512


class Bridge:
    """The long-running bridge service (one instance per process)."""

    def __init__(self, config: Config, session_store: SessionStore) -> None:
        self.config = config
        self.sessions = session_store
        self._channel_locks: Dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._seen: "OrderedDict[str, None]" = OrderedDict()
        self._client: Optional[SocketModeClient] = None

    # -- connection ---------------------------------------------------------

    def connect(self) -> SocketModeClient:
        app_token = resolve_token(APP_TOKEN_ENV_VAR)
        bot_token = resolve_token(BOT_TOKEN_ENV_VAR)
        if not app_token:
            raise RuntimeError(
                f"{APP_TOKEN_ENV_VAR} not set (env or ~/.claude/settings.json env block). "
                "Create an app-level token with connections:write and enable Socket Mode."
            )
        if not bot_token:
            raise RuntimeError(f"{BOT_TOKEN_ENV_VAR} not set (env or settings.json env block).")

        client = SocketModeClient(
            app_token=app_token,
            web_client=WebClient(token=bot_token),
        )
        client.socket_mode_request_listeners.append(self._on_request)
        client.connect()
        self._client = client
        logger.info("✅ Socket Mode connected")
        return client

    def is_connected(self) -> bool:
        try:
            return bool(self._client and self._client.is_connected())
        except Exception:
            return False

    def close(self) -> None:
        if self._client:
            try:
                self._client.close()
            except Exception:
                pass

    # -- event handling ------------------------------------------------------

    def _on_request(self, client: SocketModeClient, req: SocketModeRequest) -> None:
        # Ack first, always — work happens after, on our own thread.
        client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
        if req.type != "events_api":
            return
        event = (req.payload or {}).get("event", {})
        if not router.is_processable_event(event):
            return
        if self._already_seen(event):
            return
        threading.Thread(
            target=self._handle_message, args=(event,), daemon=True,
            name=f"bridge-run-{event.get('ts', '?')}",
        ).start()

    def _already_seen(self, event: dict) -> bool:
        key = event.get("client_msg_id") or f"{event.get('channel')}:{event.get('ts')}"
        with self._locks_guard:
            if key in self._seen:
                return True
            self._seen[key] = None
            while len(self._seen) > _DEDUPE_MAX:
                self._seen.popitem(last=False)
        return False

    def _lock_for(self, channel: str) -> threading.Lock:
        with self._locks_guard:
            return self._channel_locks.setdefault(channel, threading.Lock())

    def _handle_message(self, event: dict) -> None:
        decision = router.route(event, self.config)
        if isinstance(decision, router.Rejection):
            # Log-only: a refused sender gets silence, not an oracle.
            logger.warning("🚫 rejected message: %s", decision.reason)
            return

        spec: router.RunSpec = decision
        lock = self._lock_for(spec.channel)
        queued = not lock.acquire(blocking=False)
        if queued:
            replier.post(self.config, spec.channel, spec.thread_ts,
                         "⏳ Queued behind the previous message…")
            lock.acquire()
        try:
            if not queued:
                replier.post(self.config, spec.channel, spec.thread_ts,
                             f"⏳ On it ({spec.mode}, in `{spec.cwd}`)…")
            self._run_and_reply(spec)
        finally:
            lock.release()

    def _run_and_reply(self, spec: router.RunSpec) -> None:
        session_id, is_new = self.sessions.get_or_create(spec.channel)
        result = claude_runner.run_claude(
            self.config.claude_cmd, spec.prompt, spec.cwd,
            session_id, is_new, self.config.claude_timeout_s,
        )
        if not result.ok and result.session_not_found and not is_new:
            # Stale persisted id (local session cleaned up) — one retry, fresh.
            logger.info("🔁 stale session for %s; retrying fresh", spec.channel)
            session_id = self.sessions.reset(spec.channel)
            result = claude_runner.run_claude(
                self.config.claude_cmd, spec.prompt, spec.cwd,
                session_id, True, self.config.claude_timeout_s,
            )
        text = result.text if result.ok else f"❌ {result.text}"
        replier.post_chunked(self.config, spec.channel, spec.thread_ts, text)
