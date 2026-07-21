"""Subprocess wrapper around ``claude -p`` — the bridge's execution engine.

Runs one prompt to completion in the target repo and returns the reply text.
``--output-format json`` gives a machine-parseable result (``result`` text +
``is_error``) instead of scraping stdout. ``--permission-mode
bypassPermissions`` is load-bearing and dangerous — the ONLY thing standing in
front of it is router.gate's DM-only + allowlist (see router.py); nothing in
this module may be reachable without passing that gate first.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Optional

logger = logging.getLogger("bridge.claude_runner")


def resolve_claude(claude_cmd: str) -> str:
    """Resolve ``claude`` to a full executable path once, at startup.

    A bare name would need ``shell=True`` on Windows when it's a ``.cmd``
    shim — and cmd.exe treats newlines in a quoted argument as command
    separators, silently truncating a multi-line phone message. Resolving to
    the real path lets every run use ``shell=False`` with intact argv strings.
    (CreateProcess runs a resolved ``.cmd`` path fine via subprocess's
    list2cmdline; it's only bare-name PATH lookup that breaks without a shell.)
    """
    return shutil.which(claude_cmd) or claude_cmd


@dataclass
class ClaudeResult:
    text: str
    ok: bool
    session_not_found: bool = False


def build_command(
    claude_cmd: str,
    prompt: str,
    session_id: str,
    is_new_session: bool,
) -> List[str]:
    """Assemble the ``claude -p`` argv. Pure — unit-tested without a subprocess.

    First turn in a channel: ``--session-id <uuid>`` (mint the session under
    our chosen id). Later turns: ``--resume <uuid>`` (continue it). No model is
    hardcoded — the session inherits the machine's default (issue #177's
    "don't hardcode model names in the bot").
    """
    cmd = [
        claude_cmd,
        "-p", prompt,
        "--permission-mode", "bypassPermissions",
        "--output-format", "json",
    ]
    if is_new_session:
        cmd += ["--session-id", session_id]
    else:
        cmd += ["--resume", session_id]
    return cmd


def run_claude(
    claude_cmd: str,
    prompt: str,
    cwd: str,
    session_id: str,
    is_new_session: bool,
    timeout_s: int,
    env: Optional[dict] = None,
) -> ClaudeResult:
    """Run one prompt to completion; never raises.

    ``session_not_found`` flags the one recoverable failure worth special
    handling upstream: a stale persisted session id (Claude's local session
    was cleaned up while ``state/sessions.json`` survived). The caller resets
    the channel's session and retries once with a fresh id.
    """
    cmd = build_command(resolve_claude(claude_cmd), prompt, session_id, is_new_session)
    logger.info("▶️ claude -p (%s, session %s%s) in %s",
                f"{len(prompt)} chars", session_id[:8],
                " NEW" if is_new_session else " resume", cwd)
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            timeout=timeout_s,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except subprocess.TimeoutExpired:
        logger.error("❌ claude timed out after %ss", timeout_s)
        return ClaudeResult(f"⏱️ Timed out after {timeout_s}s.", ok=False)
    except OSError as exc:
        logger.error("❌ failed to launch claude: %s", exc)
        return ClaudeResult(f"❌ Could not launch claude: {exc}", ok=False)

    stdout = proc.stdout.decode("utf-8", errors="replace").strip()
    stderr = proc.stderr.decode("utf-8", errors="replace").strip()

    payload = _parse_json_result(stdout)
    if payload is not None:
        text = str(payload.get("result") or "").strip() or "(empty reply)"
        is_error = bool(payload.get("is_error"))
        return ClaudeResult(text, ok=not is_error and proc.returncode == 0)

    # No parseable JSON — surface what we have, flagging the resume-miss case.
    combined = stdout or stderr or f"(no output, exit {proc.returncode})"
    lowered = combined.lower()
    not_found = (
        "no conversation found" in lowered
        or ("session" in lowered and "not found" in lowered)
    )
    if proc.returncode != 0:
        logger.error("❌ claude exit %s: %s", proc.returncode, combined[:500])
        return ClaudeResult(combined, ok=False, session_not_found=not_found)
    return ClaudeResult(combined, ok=True)


def _parse_json_result(stdout: str) -> Optional[dict]:
    """Parse ``--output-format json`` stdout; None when it isn't valid JSON."""
    if not stdout:
        return None
    try:
        data = json.loads(stdout)
        return data if isinstance(data, dict) else None
    except ValueError:
        return None
