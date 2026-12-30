# Vibe — working notes for Claude

Mood-based focus app for Linux Mint (Cinnamon, X11): Python services + a pywebview dashboard.
Branch `linux-port`; push as gh account **Fenzoa** (`fenilb25` gets 403).

## Commands
- Tests: `.venv/bin/python -m pytest -q` (all must pass before a commit)
- Run: `./vibe.sh` · test mode that changes nothing on the desktop: `./vibe.sh --dry-run`
- Control a running Vibe: `./vibe.sh --mood NAME | --pause | --show` (`--mood` starts Vibe if it's closed)
- Quit cleanly: `gdbus call --session --dest org.vibe.Vibe --object-path /org/vibe/Vibe --method org.vibe.Vibe.Quit`
- After a crash: `./vibe.sh --restore` puts the desktop settings back; `--remove-shortcuts` removes the global shortcuts

## Files
- Log: `~/.local/state/vibe/vibe.log`. grep it for what you need, don't tail big chunks.
- Config: `~/.config/vibe/config.json`, hook scripts in `~/.config/vibe/hooks/`
- `VIBE_HOME=/some/dir` moves Vibe's own folders for trial runs. **Never** override `XDG_CONFIG_HOME`: dconf would write defaults to the real desktop.
- `vibe/app.py` entry and CLI · `vibe/api.py` JS bridge · `vibe/state.py` · `vibe/moods.py`
- `vibe/services/`: theme, audio, beat (speaker output → dancing), blocker, sites (browser window titles), silence (mutes other apps), guardian, activity, analytics, hooks, bus (D-Bus), shortcuts, tray, notify, spotify/ (mpris, webapi)
- `vibe/platform/`: `cinnamon.py` (gsettings/D-Bus), `tint.py` (coloured panel theme, Brave policy file), `dryrun.py`, `restore.py` (snapshot + restore)
- `vibe/ui/`: index.html, vibe.css, vibe.js, faces.js + emotion.js + emotion.css (living characters), guardian.html
- Plans: `REWORK_PLAN.md` (§7 Phase 7 = status table); the design system is in `DESIGN.md`

## Rules
- Ask before any live check on the user's desktop. Never take screenshots of their screen: verify the UI with Playwright and a fake bridge, and verify the real app through the log.
- Anything that changes desktop settings must go into the snapshot/restore in `vibe/platform/restore.py`.
- Check that a Cinnamon gsettings key exists on this machine before relying on it.
- Commands launched by keybindings inherit Cinnamon's environment (`XDG_CURRENT_DESKTOP=X-Cinnamon`). Without it Vibe falls back to dry-run.
- Keep output small: `pytest -q`, targeted greps, read only the parts of files you need.
