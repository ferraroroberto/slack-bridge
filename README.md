# slack-bridge

Local Slack → fleet bridge: DM the Slack bot from a phone, and `claude -p` runs **on this Windows machine** in the right `E:\automation` repo, streaming the answer back into the same Slack thread. This is the inbound mechanism the fleet was missing — the native "Claude in Slack" runs in Anthropic's cloud and cannot touch local files, the local LLM hub, or the tray apps (see `fleet-config/docs/slack-workflow.md`, mechanism 4).

Built as a spike for [fleet-config#177](https://github.com/ferraroroberto/fleet-config/issues/177): two interaction modes are wired so both can be tested from a real phone before deciding what to expand.

## How it works

```
Slack DM ──Socket Mode (outbound websocket, no open ports)──▶ bridge
  bridge ──router: DM-only + allowlist gate, mode split──▶ claude -p (local, per-channel session)
  claude ──reply──▶ fleet-config's slack_notify.py ──▶ same Slack thread
```

- **Transport in:** Slack Socket Mode (`slack_sdk`) — an outbound websocket, so no inbound port is opened on this machine.
- **Transport out:** `fleet-config/hooks/slack_notify.py` via its own venv (the fleet's one Slack posting transport — never re-implemented here).
- **Execution:** `claude -p "<text>" --permission-mode bypassPermissions --output-format json`, `cwd` routed per the command allowlist (Mode A) or `default_repo` (Mode B).
- **Memory:** one Claude session per Slack channel — first message mints a `--session-id`, follow-ups `--resume` it (`state/sessions.json`). A different DM/channel = fresh context.

## The two modes (the spike's experiment)

| Prefix | Mode | What happens |
|---|---|---|
| `/…` | **A — structured command** | First token checked against `command_allowlist` in `config.json`; runs in that command's mapped repo. Unlisted commands are rejected even from an allowed user. |
| `!…` | **A — quick capture** | Shorthand mapped to a capture skill (`!note <text>` → `/journal-daily <text>` in life-os). |
| anything else | **B — open conversation** | Full free-form `claude -p` session in `default_repo`, full local access. |

## Security posture — read this before touching `config.json`

Everything past the front gate runs `claude` with `bypassPermissions` on this machine: **a Slack message is local code execution.** The blast radius is bounded by, in order:

1. **User allowlist** — `allowed_users` in `config.json`; any other sender is silently ignored (logged locally, no reply).
2. **DM-only** — only DMs (`channel_type == "im"`) or channels explicitly listed in `allowed_channels` are honored.
3. **Command allowlist (Mode A)** — `/` and `!` messages must match `command_allowlist` exactly on their first token.
4. **Echo-loop guard** — bot-authored and subtyped messages are never processed (also prevents self-triggering).

Mode B deliberately has no command filter — that's the spike's open-chat test — so gates 1–2 are the only thing in front of it. Keep `allowed_users` to exactly one id.

## Setup

### 1. Slack app (one-time, manual)

On the existing fleet Slack app (<https://api.slack.com/apps>):

1. **Socket Mode** → enable. Create an **app-level token** with the `connections:write` scope — this is the `xapp-…` token.
2. **OAuth & Permissions** → bot token scopes must include `chat:write` (already there for `slack_notify`) **and `im:history`** (new — required to receive DM message events).
3. **Event Subscriptions** → enable, and under *Subscribe to bot events* add **`message.im`**. Reinstall the app to the workspace when prompted.
4. Put both tokens in `~/.claude/settings.json`'s `env` block (never committed, never in this repo):

   ```json
   { "env": { "SLACK_BOT_TOKEN": "xoxb-…", "SLACK_APP_TOKEN": "xapp-…" } }
   ```

### 2. This repo

```powershell
git clone https://github.com/ferraroroberto/slack-bridge.git
cd slack-bridge
py -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Requires `fleet-config` installed (its `install.ps1` provides the shared `tray_lifecycle.ps1` and the `slack_notify.py` reply transport).

### 3. Run

```powershell
& .\.venv\Scripts\python.exe launcher.py run    # foreground, console logs (dev)
.\tray.bat                                       # tray icon, always-on (normal use)
.\tray.bat --restart                             # stop + fresh start
```

`tray.bat` is recognized by app-launcher's scan as a `tray`-kind entry, so it gets the **Autostart at boot** toggle there. The tray's watchdog re-connects a dropped socket within ~30s; a killed process is brought back by relaunching `tray.bat` (autostart / Startup folder).

Logs: `state/bridge.log` (rotating; the tray runs under `pythonw`, so there is no console).

## Configuration (`config.json`, committed)

| Key | Meaning |
|---|---|
| `allowed_users` | Slack user ids allowed to drive the bridge (keep to one). |
| `allowed_channels` | Extra non-DM channels honored (normally empty). |
| `command_allowlist` | Mode-A first-token → repo cwd map. Also gates which commands exist at all. |
| `default_repo` | Mode-B (open chat) working directory. |
| `fleet_config_path` | Where `slack_notify.py` + its venv live. |
| `claude_cmd` | Override for the `claude` executable/wrapper to invoke (default `claude`). |
| `claude_timeout_s` | Hard cap per `claude -p` run (default 1800). |
| `reply_chunk_chars` | Slack reply chunk size (default 3900). |

Ids aren't secrets (same posture as fleet-config's committed `projects.toml`); the two tokens are, and they live only in `settings.json`'s `env` block.

## Verification

```powershell
& .\.venv\Scripts\python.exe -m py_compile bridge/*.py launcher.py
& .\.venv\Scripts\python.exe -m pytest tests/ -q
```

The live end-to-end pass (real phone → DM → local run → threaded reply, plus the Mode A vs Mode B verdict) is manual by nature — the checklist lives in fleet-config#177.

## Out of scope (future, per the spike)

Per-channel repo routing beyond one default, content-scheduling flows, `!bg`/`!status`/`!restart` ops commands, hosting on an always-on box (the code is host-agnostic; this desktop being awake is acceptable for the spike).
