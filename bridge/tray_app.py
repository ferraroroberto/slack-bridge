"""Windows tray icon owning the bridge lifecycle (pystray).

Same shape as the sister fleet trays (voice-transcriber, app-launcher): a
``pythonw`` tray process guarded by the vendored ``single_instance`` named
mutex, launched by ``tray.bat`` → the shared machine-local
``tray_lifecycle.ps1``. There is no webapp/port here, so the watchdog is a
thread-liveness + socket-connectedness check, not an HTTP probe: every 30s it
verifies the Socket Mode client is still connected and reconnects it if not —
that's what makes a killed bridge "come back within seconds" (issue #177's
acceptance criterion) without any bespoke restart machinery.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import Config, load_config
from .session_store import SessionStore
from .socket_client import Bridge

logger = logging.getLogger("bridge.tray")

WATCHDOG_INTERVAL_S = 30
MUTEX_NAME = "Global\\slack-bridge-tray"


def _setup_logging(config: Config) -> None:
    """File logging — the tray runs under pythonw, so there is no console."""
    handler = RotatingFileHandler(
        config.log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def _make_icon_image():
    """A simple generated icon (blue square, white 'S⇄') — no asset file needed."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (64, 64), (74, 21, 75))  # Slack aubergine
    draw = ImageDraw.Draw(img)
    draw.rectangle([8, 28, 56, 36], fill=(255, 255, 255))
    draw.rectangle([28, 8, 36, 56], fill=(255, 255, 255))
    return img


def _watchdog(bridge: Bridge, stop: threading.Event) -> None:
    """Reconnect loop: if the socket drops and slack_sdk's own auto-reconnect

    didn't recover it, rebuild the connection. Errors are logged and retried
    on the next tick — the watchdog itself must never die.
    """
    while not stop.wait(WATCHDOG_INTERVAL_S):
        try:
            if not bridge.is_connected():
                logger.warning("⚠️ socket disconnected — reconnecting")
                bridge.close()
                bridge.connect()
        except Exception as exc:
            logger.error("❌ watchdog reconnect failed (will retry): %s", exc)


def run_tray() -> int:
    """Entry point for ``launcher.py tray``."""
    repo_root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(repo_root))
    from app.tray.single_instance import SingleInstance

    config = load_config()
    Path(config.log_file).parent.mkdir(parents=True, exist_ok=True)
    _setup_logging(config)

    guard = SingleInstance(MUTEX_NAME)
    if not guard.acquired:
        logger.info("ℹ️ another slack-bridge tray is already running — exiting")
        return 0

    bridge = Bridge(config, SessionStore(repo_root / "state" / "sessions.json"))
    try:
        bridge.connect()
    except Exception as exc:
        # Missing xapp token etc. — log loudly and exit nonzero so tray.bat's
        # start window shows the failure instead of a silent dead icon.
        logger.error("❌ bridge failed to start: %s", exc)
        return 1

    stop = threading.Event()
    threading.Thread(target=_watchdog, args=(bridge, stop),
                     daemon=True, name="bridge-watchdog").start()

    import pystray

    def on_quit(icon: "pystray.Icon", _item) -> None:
        stop.set()
        bridge.close()
        icon.stop()

    icon = pystray.Icon(
        "slack-bridge",
        _make_icon_image(),
        "Slack Bridge — local fleet",
        menu=pystray.Menu(
            pystray.MenuItem(
                lambda _i: f"{'🟢 connected' if bridge.is_connected() else '🔴 disconnected'}",
                None, enabled=False),
            pystray.MenuItem("Quit", on_quit),
        ),
    )
    logger.info("✅ tray up")
    icon.run()  # blocks until Quit
    guard.release()
    return 0


def run_foreground() -> int:
    """Entry point for ``launcher.py run`` — dev mode, console logging, no tray."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    repo_root = Path(__file__).resolve().parent.parent
    config = load_config()
    bridge = Bridge(config, SessionStore(repo_root / "state" / "sessions.json"))
    bridge.connect()
    print("✅ slack-bridge connected — Ctrl+C to stop")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        bridge.close()
    return 0
