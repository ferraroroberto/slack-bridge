"""Thin launcher — the only entrypoint meant to be invoked by humans / .bat files.

Usage:
    python launcher.py            # same as `tray` — day-to-day default
    python launcher.py tray       # pystray icon + Socket Mode listener
    python launcher.py run        # foreground, console logging (dev)

Puts its own folder on ``sys.path`` so the top-level packages (``bridge``,
``app``) resolve without any outer namespace — clone the folder, create the
``.venv``, run the launcher.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="slack-bridge launcher")
    parser.add_argument("mode", nargs="?", default="tray", choices=["tray", "run"])
    args = parser.parse_args(argv)

    from bridge.tray_app import run_foreground, run_tray

    return run_tray() if args.mode == "tray" else run_foreground()


if __name__ == "__main__":
    sys.exit(main())
