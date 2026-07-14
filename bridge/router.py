"""Pure routing logic: which events run, and what they run.

Everything here is side-effect-free so the security gate and mode split are
unit-testable without a live Slack connection. ``socket_client`` is the thin
I/O shell around these decisions.

Security posture (issue fleet-config#177, decided up front): **DM-only +
allowlist**. Anything past :func:`gate` runs ``claude -p`` with
``--permission-mode bypassPermissions`` on this machine — the gate is the one
hard boundary, so it rejects by default and every rejection is logged by the
caller, never silently swallowed into a code path that might still execute.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Union

from .config import Config

# Mode names (the spike's two interaction models, plus the capture shorthand).
MODE_COMMAND = "command"    # Mode A: "/skill ..." — structured, allowlisted
MODE_CAPTURE = "capture"    # Mode A: "!shorthand ..." — quick capture
MODE_CHAT = "chat"          # Mode B: free-form open conversation


@dataclass
class RunSpec:
    """A permitted message, resolved to a concrete ``claude -p`` invocation."""

    mode: str
    prompt: str
    cwd: str
    channel: str
    thread_ts: str


@dataclass
class Rejection:
    """A refused message. ``reason`` is for the local log only — a rejected

    sender gets no reply at all (acceptance criterion: "a message from
    anywhere else is ignored", not bounced with an oracle of the gate rules).
    """

    reason: str


def is_processable_event(event: dict) -> bool:
    """True only for a plain, human-authored, non-empty message event.

    The critical rejection is our own bot's replies: the bridge posts into the
    very DM it listens to, so without the ``bot_id``/``subtype`` skip the first
    reply would re-trigger the bridge forever (the classic Socket Mode echo
    loop). Edits, deletions, joins etc. arrive as subtyped messages and are
    equally not work orders.
    """
    if event.get("type") != "message":
        return False
    if event.get("subtype"):            # edits, bot_message, channel_join, …
        return False
    if event.get("bot_id"):             # any bot — including ourselves
        return False
    if not event.get("user"):
        return False
    if not (event.get("text") or "").strip():
        return False
    return True


def gate(event: dict, config: Config) -> Optional[str]:
    """The front security gate. Returns a rejection reason, or None if allowed.

    DM-only + allowlist: the sender must be in ``allowed_users`` AND the
    conversation must be a DM (``channel_type == "im"``) or one of the
    explicitly allowed channels.
    """
    user = event.get("user", "")
    channel = event.get("channel", "")
    if user not in config.allowed_users:
        return f"user {user!r} not in allowed_users"
    if event.get("channel_type") != "im" and channel not in config.allowed_channels:
        return f"channel {channel!r} is neither a DM nor an allowed channel"
    return None


def classify(text: str) -> str:
    """Mode split on the message text: ``/`` → command, ``!`` → capture, else chat."""
    stripped = text.strip()
    if stripped.startswith("/"):
        return MODE_COMMAND
    if stripped.startswith("!"):
        return MODE_CAPTURE
    return MODE_CHAT


def route(event: dict, config: Config) -> Union[RunSpec, Rejection]:
    """Full decision for one already-validated event: gate, mode split, cwd.

    Mode A (``/`` and ``!``) checks the first token against
    ``command_allowlist`` — an unlisted command is rejected even from an
    allowed user (second, narrower gate). The allowlist maps the command to
    the repo it must run in (fleet-only skills load only in fleet-config;
    ``!note`` runs in life-os). Mode B runs the raw text in ``default_repo``
    with no command filter — full local access is the point of the spike's
    open-conversation test, gated solely by the user allowlist.
    """
    reason = gate(event, config)
    if reason:
        return Rejection(reason)

    text = (event.get("text") or "").strip()
    channel = event["channel"]
    # Replies thread off the triggering message so one DM exchange stays one
    # thread; a message already inside a thread keeps that thread.
    thread_ts = event.get("thread_ts") or event["ts"]
    mode = classify(text)

    if mode == MODE_CHAT:
        return RunSpec(MODE_CHAT, text, config.default_repo, channel, thread_ts)

    first_token = text.split(None, 1)[0]
    cwd = config.command_allowlist.get(first_token)
    if cwd is None:
        return Rejection(f"command {first_token!r} not in command_allowlist")

    if mode == MODE_CAPTURE:
        # "!note buy milk" → "/journal-daily buy milk": the shorthand maps to
        # the target repo's own capture skill; the rest of the text rides along.
        skill = _CAPTURE_SKILLS.get(first_token)
        rest = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
        prompt = f"{skill} {rest}".strip() if skill else text
        return RunSpec(MODE_CAPTURE, prompt, cwd, channel, thread_ts)

    return RunSpec(MODE_COMMAND, text, cwd, channel, thread_ts)


# Capture shorthands → the skill they invoke in their target repo. The repo
# itself comes from command_allowlist (config.json), keeping paths out of code.
_CAPTURE_SKILLS = {
    "!note": "/journal-daily",
}


def chunk_text(text: str, limit: int) -> List[str]:
    """Split a reply into ≤``limit``-char chunks for Slack, preferring newlines.

    Slack rejects messages past ~40k chars and truncates display around 3k;
    consecutive thread messages read better than one wall. Splits on the last
    newline inside the window when there is one, else hard-splits.
    """
    text = text.strip()
    if not text:
        return []
    chunks: List[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    if text:
        chunks.append(text)
    return chunks
