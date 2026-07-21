"""Outbound replies — shells out to fleet-config's slack_notify.py, never

re-implements Slack posting (issue #177's explicit non-regression: the fleet
already has ONE Slack transport; the bridge reuses it by its absolute
fleet-venv path, same as every other cross-repo caller). Text is piped via
stdin — slack_notify reads piped stdin as UTF-8 bytes, which sidesteps both
Windows argv length limits and cp1252 emoji mangling.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from typing import List

from .config import Config
from .router import chunk_text

logger = logging.getLogger("bridge.replier")


def post(config: Config, channel: str, thread_ts: str, text: str) -> bool:
    """Post one message into a thread as the bot. Never raises."""
    cmd = [
        config.fleet_python,
        config.slack_notify_script,
        "--channel", channel,
        "--thread-ts", thread_ts,
        "--no-mention",
    ]
    try:
        proc = subprocess.run(
            cmd,
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.error("❌ slack_notify launch failed: %s", exc)
        return False
    if proc.returncode != 0:
        logger.error("❌ slack_notify exit %s: %s", proc.returncode,
                     proc.stderr.decode("utf-8", errors="replace").strip()[:300])
        return False
    return True


def post_chunked(config: Config, channel: str, thread_ts: str, text: str) -> int:
    """Post a long reply as consecutive ≤chunk-size thread messages.

    Returns the number of chunks actually delivered.
    """
    chunks: List[str] = chunk_text(text, config.reply_chunk_chars)
    delivered = 0
    for i, chunk in enumerate(chunks):
        prefix = f"(…{i + 1}/{len(chunks)}) " if len(chunks) > 1 and i > 0 else ""
        if post(config, channel, thread_ts, prefix + chunk):
            delivered += 1
        else:
            logger.error("❌ chunk %d/%d failed; stopping", i + 1, len(chunks))
            break
    return delivered
