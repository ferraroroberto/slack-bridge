# Project Instructions

Local Slack → fleet bridge (fleet-config#177): Socket Mode listener → `claude -p` locally → reply via fleet-config's `slack_notify.py`. Read `README.md` first — especially the **security posture** section; every change to `bridge/router.py`'s gate or `config.json`'s allowlists is a change to what a Slack message can execute on this machine with `bypassPermissions`.

## Repo-specific conventions

- **Decisions live in `bridge/router.py` (pure, unit-tested); I/O lives in `bridge/socket_client.py`.** New routing/gating behavior goes in the router with a test, never inline in the socket handler.
- **Never re-implement Slack posting.** Replies go through `bridge/replier.py` → fleet-config's `hooks/slack_notify.py` (invoked by fleet-config's own venv path). If the transport lacks something, extend it in fleet-config.
- **Token exception (documented, deliberate):** `SLACK_BOT_TOKEN` / `SLACK_APP_TOKEN` are read from the env, falling back to `~/.claude/settings.json`'s `env` block (`bridge/config.py`, mirroring `slack_notify._resolve_token`). This repo intentionally has **no `.env`** — the Slack tokens already have exactly one home on this machine, and a second copy would be drift. The ~15-line resolver duplication is sanctioned; don't "fix" it into a cross-venv import.
- **`config.json` is committed** (ids aren't secrets); `state/` is gitignored (session ids, logs).
- **`app/tray/single_instance.py` is vendored verbatim** from project-scaffolding — never edit per-app.
- **`tray.bat` follows the scaffold template** with no owned ports and no version URL (portless bare-process tray). Restart recipe: `.\tray.bat --restart`; there is no webapp, so no build-identity probe — check `state/bridge.log` for the fresh `✅ tray up` line instead.

## Verification

```powershell
& .\.venv\Scripts\python.exe -m py_compile bridge/*.py launcher.py
& .\.venv\Scripts\python.exe -m pytest tests/ -q
```

Both must pass before any commit. The live Slack leg is manual (phone → DM → reply); don't claim it verified without actually driving it.

## Git

Global git discipline applies (never auto-commit/push/stage unasked; conventional commits; no AI attribution trailers).
