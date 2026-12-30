# Vibe — Rework Plan

Status: draft, 2026-12-06 · Branch: `linux-port`

## 1. Goal

Turn Vibe into a Linux app for Linux Mint (Cinnamon, X11) that:

- changes the desktop for each mood and **always puts it back** when it stops
- plays music from **your Spotify playlists**, one playlist per mood, with binaural tones and ambient sound on top
- blocks distracting apps and interrupts you with a Guardian screen you can actually get through
- records honest stats about your time
- has a redesigned "instrument panel" interface where every control does something real

Windows support is dropped.

## 2. Where the project stands

About 2,700 lines of Python plus one 2,300-line HTML dashboard. The overall structure is good: one shared state object, one thread per module, and a JS↔Python API. The problems are individual bugs, a Windows-only system layer, and a dashboard that promises things the code doesn't do.

| File | What it does | Verdict |
|---|---|---|
| `main.py` | Starts the threads, opens the window, single-instance check | **Keep, adjust.** Clean shutdown, Linux lock file, saved settings |
| `vibe_api.py` | JS↔Python bridge | **Keep, fix.** Broken update call, new endpoints |
| `vibe_sonic.py` | Local music, binaural tones, ambient sound | **Split.** Keep the binaural and ambient engine, add a Spotify source, stream local files |
| `vibe_chameleon.py` | Wallpaper, theme, accent colour, screen colour temperature (all Windows) | **Rewrite** as a Cinnamon backend with save and restore |
| `vibe_sentinel.py` | Process watchdog, analytics database, Do Not Disturb / taskbar (Windows) | **Split.** Keep the watchdog and database (fixed), move the OS calls to the Linux backend |
| `vibe_guardian.py` | Tkinter full-screen overlay, oath typing | **Rework.** Unlock flow, real quotes, move the overlay into the web UI |
| `dashboard/index.html` | Everything in the UI, in one file | **Redesign** and split into HTML, CSS and JS |

Checked on this machine: Linux Mint 22.3, Cinnamon, X11, one 1920×1080 screen. WebKit2GTK 4.1, `python3-gi` and `python3-dbus` are installed. **`python3-tk` is not installed.** Spotify is installed as a Flatpak (`com.spotify.Client`). All the Cinnamon settings this plan relies on exist and can be read (see §5.2).

## 3. Problems the rework must fix

The full review is in the conversation log. Short version, grouped by where each fix happens:

**Breaks the app today**
- The dashboard never updates after it loads: Python calls `window.vibeStateUpdate`, but the page defines `__vibeStateUpdate` (`vibe_api.py:59`, `index.html:1765`)
- The ambient files the code expects (`rain.wav` and the rest) don't exist. The repo ships `ambient_song1/2.mp3`
- `pywebview` is missing from the install command

**Leaves the system changed**
- Closing the window kills the module threads before they clean up
- The wallpaper, theme and accent colour are overwritten and never restored
- Settings aren't saved anywhere: the block list, books and volumes reset on every start

**Wrong behaviour**
- Analytics adds minutes to every unfinished session with the same mood, so a crashed run doubles the count (confirmed: 10 minutes recorded as 20)
- An unlocked app is flagged again 30 s later, forever
- Two oath passages contain "—", so they can't be typed. Oath mode has no exit
- Oath passages add invented sentences to real quotes and attribute them to the author
- The binaural loop fades to about 5% every 30 s (an audible pulse), and its volume is applied twice
- Each song is decoded entirely into memory before playing (about 100 MB for a long track)

**UI that promises too much**
- These controls have no effect: dark mode, accent colour, taskbar blur, Do Not Disturb and hide-taskbar toggles, the "Apply vibe" button, the ambient-reminder toggle, the "unlocks" stat
- The wallpaper card claims "Lively · 4K Dynamic" files that don't exist
- The red "blocked process" banner is always visible
- The fonts load from a CDN, so they're missing offline

**Housekeeping**
- The log file, database and settings are written into the code folder
- The music files have no source or licence listed (only the wallpapers are credited). Check before publishing the repo

## 4. Target architecture

```
vibe/
  app.py                 entry point: lock file, load config, start services, open window
  state.py               AppState (unchanged idea) + typed config load/save
  config.py              paths: ~/.config/vibe, ~/.local/share/vibe, ~/.local/state/vibe
  platform/
    base.py              Desktop interface: snapshot(), apply(mood), restore()
    cinnamon.py          gsettings-based implementation
    dryrun.py            logs what it would do, touches nothing (dev + tests)
  services/
    theme.py             (was Chameleon) calls platform on mood change / control change
    audio.py             binaural + ambient engine (pygame), local fallback music via mixer.music
    spotify/
      mpris.py           D-Bus control of the desktop app: play/pause/next, now playing, OpenUri
      webapi.py          PKCE login, list playlists, start playlist, volume, shuffle
    blocker.py           (was Sentinel watchdog) psutil scan, unlock grants, kill/flag
    guardian.py          decides when to intervene; overlay is a pywebview window
    analytics.py         SQLite, per-session accounting, daily/weekly queries
  api.py                 JS bridge; one method per real action
  ui/
    index.html, guardian.html
    css/, js/, fonts/    local fonts, no CDN
tests/
```

Key decisions:

1. **Save and restore are built in, and survive crashes.** Before changing anything, the app writes the user's current desktop settings to `~/.local/state/vibe/restore.json`. A clean exit restores them and deletes the file. If the file is still there at the next start, the app restores from it first, which covers crashes and `kill -9`. A small `vibe --restore` command does the same by hand.
2. **Dry-run backend.** `vibe --dry-run` runs everything except the desktop changes. Development and tests use it so your real desktop isn't touched until we choose.
3. **Guardian overlay moves from Tkinter to a second pywebview window** (full-screen, always on top). That removes the `python3-tk` dependency and lets the overlay share the new design. Nothing is lost: Tk's `grab_set` only grabbed input inside the app, never system-wide.
4. **Settings saved** as JSON in `~/.config/vibe/config.json`, rewritten on each change.
5. **Clean shutdown.** Services get a shared stop event, and `app.py` waits for them (with a timeout) before exiting.
6. **Python environment:** a venv created with `--system-site-packages` so it can use the system `gi` (GTK/WebKit) and `dbus`. Extra pip packages: `pywebview`, `pygame`, `numpy`, `psutil`, `requests`.

## 5. Feature specs

### 5.1 Moods

Focus, Chill, Happy, Stress, Sleep stay. Each mood sets: wallpaper, light/dark, Mint-Y accent variant, night-light temperature, Spotify playlist, binaural wave, ambient track, and Guardian strictness (optional override).

### 5.2 Desktop changes (Cinnamon)

All of these were checked on this machine:

| Feature | Setting | Notes |
|---|---|---|
| Wallpaper | `org.cinnamon.desktop.background picture-uri` | file URI |
| Dark/light | `org.x.apps.portal color-scheme` + theme name | `prefer-dark` / `prefer-light` |
| Accent colour | `org.cinnamon.desktop.interface gtk-theme`, `org.cinnamon.theme name` | Mint-Y variants: Purple, Blue, Sand, Red, Teal, … (dark and light) |
| Colour temperature | `org.cinnamon.settings-daemon.plugins.color night-light-*` | Fallback `xrandr --gamma` (X11 only) if Night Light can't be forced on. Test both |
| Do Not Disturb | `org.cinnamon.desktop.notifications display-notifications` | `false` = DND |
| Hide panel | `org.cinnamon panels-autohide` | e.g. `['1:true','2:true']`; keep your panel IDs |
| Taskbar blur | none | **Remove** the control |

Accent per mood: Focus → Purple, Chill → Blue, Happy → Sand, Stress → Red, Sleep → Teal.

### 5.3 Music and Spotify (Premium)

- **Login (one time):** you create a free app on the Spotify developer dashboard and paste its client ID into Vibe. Login uses the PKCE flow (no client secret) with redirect `http://127.0.0.1:8888/callback`. Scopes: `playlist-read-private`, `playlist-read-collaborative`, `user-read-playback-state`, `user-modify-playback-state`. The refresh token is stored in the system keyring if available, otherwise in a `0600` file.
- **Mood ↔ playlist:** the dashboard lists your playlists, and you assign one to each mood. Switching mood starts that playlist (shuffle optional) on the desktop app.
- **Playback:** the Web API starts the playlist, sets volume and selects the device. MPRIS over D-Bus provides instant now-playing info and handles play/pause/next even when the Web API is offline. If Spotify isn't running, Vibe can start it (`flatpak run com.spotify.Client`) and wait for it to appear on D-Bus.
- **Mixer:** the Music fader controls Spotify's volume. Binaural and Ambient stay local (pygame), layered on top.
- **Guardian link (optional):** lower the music while an overlay is showing.
- **Local fallback:** if Spotify isn't connected, play the local mood folders, streamed with `mixer.music`.
- Remove Spotify from the default block list.
- Spotify no longer gives new apps its audio-features and recommendations APIs, so "pick songs by energy" isn't possible. The user chooses playlists.

### 5.4 Binaural and ambient sound

- Generate the tone without the fade (whole cycles in 30 s make a seamless loop), at a fixed safe level. The channel volume is the only volume control.
- Ambient: per-mood file if `assets/audio/ambient/<mood>.*` exists, otherwise a shared track. Ship sensible defaults.
- Describe binaural beats neutrally in the UI ("tone layer"), without claiming effects on the brain.

### 5.5 Blocker

- Linux process matching by name, executable path and Flatpak ID. Example defaults: `Discord`, `steam`, `com.discordapp.Discord`, Epic via Heroic/Lutris.
- **Unlock grants:** passing the Guardian allows that app for N minutes (default 15). The blocker skips it until the grant expires. Stats record grants as "unlocks".
- Kill mode: SIGTERM, then SIGKILL after 3 s. No root needed for your own processes.
- Optional schedule: blocking active only during Focus/Stress, or always.

### 5.6 Guardian

- Modes: **Gentle** (pause 10 s, then continue), **Firm** (30 s pause), **Oath** (type a passage to unlock). The UI states what each one does.
- Oath can always be ended with "Close the app instead": the blocked app is closed and the overlay goes away. Typing ignores dash and curly-quote differences.
- **Quotes:** only verified, real text. Oath passages come from public-domain translations checked against Project Gutenberg (Meditations, Jane Eyre, Crime and Punishment, Thoreau, Seneca, …). Copyrighted books get short quotes only. You can add your own passages. Every entry gets the correct book and chapter.
- The ambient reminder toggle is wired to the backend.

### 5.7 Analytics

- Minutes are added per session ID. Unfinished sessions are closed at startup.
- Views: today / this week, time per mood, intercepts and unlocks per app, Guardian outcomes (stayed / unlocked / closed).

## 6. UI redesign: data field × character catalogue

The first direction ("instrument panel": audio hardware, amber signal colour) was mocked up and rejected. The approved direction, built in phase 5:

- **Two worlds fused:** a black-and-white data field in the spirit of Ryoji Ikeda's datamatics (barcodes, mono figures, hairlines) and a Japanese character-goods catalogue (one mascot per mood, numbered and ranked).
- **Colour rule:** black and white carry the data. Only the current mood's character is in colour; the others are dithered. Yellow belongs to the Guardian alone (Happy is pink for that reason).
- **Session tab:** a timeline with one bar per minute, sized by time at the keyboard (Cinnamon idle monitor), Guardian catches marked on it, and the mood mascot riding the binaural wave into the time still ahead. Below it, the five mascots ranked by minutes this week.
- **Other tabs:** Sound, Guard, Desk, Log and Setup. Each opens with a strip that repeats the mood, the timeline and the timer.
- **Guardian popup:** the caught app printed on a yellow ticket with a barcode made from its name, the passage in mono so the oath can be followed letter by letter, and a draining barcode for the pause. Reminders wear the mood's colour.
- **Type:** Darumadrop One for display, Red Hat Mono for everything else. Both are bundled (OFL).
- **Motion:** per-mascot idle loops, the scan line, the scrolling wave, and blinking new catches. All of it stops under reduced motion.
- **Files:** `vibe/ui/index.html`, `vibe.css`, `vibe.js`, `guardian.html`, `fonts.css`. The concept mock is `.impeccable/mocks/concept/sections.html`.

## 7. Phases

Each phase ends in a runnable state and a commit on `linux-port`.

| # | Phase | Contents | Done when | Status |
|---|---|---|---|---|
| 0 | Setup | venv, `requirements.txt`, `--dry-run`, logging/config paths, pytest scaffold | `python -m vibe --dry-run` opens the old dashboard on Linux | done |
| 1 | Core fixes | Push-update fix, analytics accounting, clean shutdown, saved settings, binaural fade/volume, ambient lookup | Tests pass; the dashboard shows the timer ticking live | done |
| 2 | Linux desktop layer | `platform/cinnamon.py` with save/restore + crash recovery, theme service, DND and panel autohide | Switching mood changes the desktop; quit **and** `kill -9` both end with your original desktop back | done |
| 3 | Blocker + Guardian | Linux process matching, unlock grants, kill mode, overlay as pywebview window, oath exit, verified quotes | Launching a blocked app shows the overlay once; unlocking allows the app for N min | done |
| 4 | Spotify | PKCE login, playlist list, playlist per mood, Web API playback + MPRIS now-playing, local fallback | Switching mood starts the right playlist; the music fader moves Spotify's volume | done (spotatui as the player) |
| 5 | UI redesign | New UI per §6, split files, local fonts, every control real | Approved mockup matched; no dead controls | done (data field × catalogue, §6) |
| 6 | Packaging + docs | `install.sh`, `.desktop` file, optional autostart, README rewrite, asset licences | A fresh install on Mint works from the README alone | done; fresh-machine check pending |

Rough effort: phases 0–1 in one session, 2–4 one to two sessions each, phase 5 two to three sessions with review rounds, phase 6 one session.

### Phase 7: use the Linux desktop to the fullest

| Stage | Contents | Status |
|---|---|---|
| 0 | DESIGN.md | done |
| 1 | Moods as data: `vibe/moods.py` registry, custom moods (up to 8), Moods editor tab, user music and wallpaper folders | done |
| 2 | More theming per mood (icon/cursor theme, text size, animations, sounds, Mint-L) + screen dim | done; live checks passed 2026-12-07 |
| 3 | Hook scripts on mood change (`services/hooks.py`, Setup tab list) | done |
| 4 | Pause, D-Bus service, global shortcuts, panel icon, notifications | done; live checks passed 2026-12-08 (start-by-shortcut not seen in the log) |
| 5 | Flow tab: Pomodoro, away detection, automatic mood rules, window tidy | built; live checks passed 2026-12-29 except the away / screen-lock pause |
| 6 | Guardian: sites by window title, silence other audio, per-mood watch lists | done; live checks passed 2026-12-29 |

Stage 1 notes:
- The mood record already holds the fields later stages use (icon/cursor theme, brightness, tidy, silence, watch lists). They stay `None` ("don't touch") and the editor shows them only once they do something.
- `watch_apps` is `None` for every mood, meaning "the shared watch list". Stage 6 fills it per mood; nothing is copied before then.
- Spotify playlists stay in `mood_playlists` (keyed by mood name). Renaming or deleting a mood moves or drops its entry, and renaming also moves its history in `analytics.db`.

Stage 3 notes:
- Hooks live in `~/.config/vibe/hooks/` (VIBE_HOME-aware) and run in their own service thread, one after the other: on Focus → Chill that is `focus-exit`, `any-exit`, `chill-enter`, `any-enter`. The starting mood's enter hooks run at launch, its exit hooks at quit.
- Variables: `VIBE_EVENT` (enter|exit), `VIBE_REASON` (start|change|quit), `VIBE_MOOD` (now; empty at quit), `VIBE_PREV_MOOD` (before; empty at launch), `VIBE_COLOUR`. The plan named the first three; the other two were added so one script can serve every case.
- A hook gets 30 s, then its process group is stopped (SIGTERM, then SIGKILL), so the children it started stop too. At quit the exit hooks share 5 s, and a running enter hook is cut to 5 s, so quitting stays within the 8 s shutdown wait.
- An extension (`.sh`, `.py`) is allowed in the name; `.example`/`.disabled` files and non-executables are never run (the latter get one warning with the `chmod +x` line).
- In `--dry-run` hooks are found and listed but not run.
- Hooks run one after another, so a slow hook delays the ones after it. Moods passed through while a hook runs get no hooks, and once a mood has ended its remaining enter hooks are skipped. The live check on 2026-12-07 found Chill's `any-enter` running 30 s late, after the mood had moved on to Sleep; fixed.
- Live check 2026-12-07: hook order, variables, the 30 s stop (with the hook's child process) and exit hooks at quit all as expected; all 16 desktop settings and the backlight back to the backup afterwards.
- Vibe can't know what a hook changed, so it doesn't restore anything for hooks; the README asks for a matching exit hook.

Stage 4 notes:
- **Pause** (new; the plan named TogglePause without defining it). While paused: music, tone and ambient are silent and Spotify pauses (as with mute), the session timer and mood minutes stop, the activity timeline gets no samples, and the Guardian rests (no catches, no reminders), as chosen by the user on 2026-12-07. Runtime only, not saved.
- **D-Bus:** `org.vibe.Vibe` on a private session-bus connection driven by the GTK main loop, so the blocking calls other services make on the shared bus never meet it. Single instance stays the lock file; a second start forwards `--mood`/`--pause`/`--show` (plain start = Show). With a second VIBE_HOME the name is taken and that instance runs without D-Bus.
- **Shortcuts:** default prefix **Ctrl+Alt**, not the planned Super+Alt: on this machine the user's own "streamdeck stop" is bound to Super+Alt itself (`<Super>Alt_L` and `<Alt>Super_L`), which would fire on every Super+Alt key, and Super+Alt+0 is Cinnamon's magnifier zoom reset. The clash check reads every keybinding schema plus custom entries and also flags modifier-only bindings. Shortcuts follow the Moods tab order (not the catalogue ranking, which changes).
- **Panel icon:** the mascot is cut from `index.html`'s `<symbol>` (animations and the web-font "z" removed) into `~/.cache/vibe/icons/`. Closing the window hides it while the icon is on; pywebview's `closing` handler returning False cancels the close, and a real quit is told apart because `state.running` is already False.
- **Notifications under DND:** Cinnamon's message tray drops every notification, critical included, while `display-notifications` is false (`messageTray.js` `_updateState`). So the plan's fallback is used: notices flash as the panel label. The quit summary is sent after the desktop is restored.
- Shortcuts are **on by default** (user's choice, 2026-12-08), written at every start, so a new mood gets its key straight away.
- Live check 2026-12-08: Ctrl+Alt+2/3 switched mood from outside, Ctrl+Alt+0 paused, Ctrl+Alt+V showed the hidden window, notifications appeared with DND off, panel icon left click, menu and close-to-hide worked; desktop restored exactly. Pressing Ctrl+Alt+1 with Vibe closed left no trace in the log at first; rechecked later on 2026-12-08: it started Vibe in Focus on the Cinnamon backend, and quitting restored the desktop. Two fixes came out of it: Spotify's refused pause (nothing playing) was retried every 30 s, and the first mood change re-wrote every shortcut.
- Found in the dry-run: pywebview's `evaluate_js` wrapper declares `var value` and `var keys` globally, so a top-level `let keys` in `vibe.js` made every state push fail. A test now reads those names from pywebview and checks `vibe.js` against them.

Stage 5 notes (choices made by the user on 2026-12-08):
- **Pomodoro:** a break switches to the break mood (default Chill) and the Guardian rests (`AppState.resting`: paused or on a break; mood minutes still count). When the break ends the work mood comes back. 25/5/15 min, long break every 4 rounds, all adjustable. The clock stops while paused and doesn't count a suspend (steps over 5 s are dropped). A mood you pick during work becomes the work mood; one you pick during a break ends the break. Stop during a break goes back to the work mood. Runtime only; the lengths are saved. The panel label counts down instead of the session time.
- **Away:** idle past `away_min` (default 5) or the screen locked (`org.cinnamon.ScreenSaver.GetActive`) pauses Vibe, backdated to when you left, and the Pomodoro gets that time back. **Resume is by hand** (user's choice). A break doesn't count, and the count restarts after a resume or a break, so a stale idle reading can't pause again at once. Notification kind "pause".
- **Rules** (`vibe/rules.py`, `mood_rules` in config, at most 16): by time of day (every day, weekdays, weekends) or by the app in front (window class, instance or process name, exact, lower case; 5 s in front first). Edge-triggered: a time rule fires when its minute comes (not because Vibe started in it), an app rule once per stretch of that app in front, and Vibe's own window doesn't break a stretch. No switching back. Rules wait while a Pomodoro runs or Vibe is paused; a time rule that comes during the wait is skipped, an app rule fires once the wait ends if the app is still in front. Renaming a mood moves its rules and the break mood; deleting a mood drops its rules.
- **Window tidy** (`vibe/platform/windows.py`): libwnck as a pager client, called on the GTK thread (directly from the main thread at quit, after the loop has ended). "minimise" leaves Vibe's windows, the one in front and other workspaces alone; "workspace" uses the first empty workspace or adds one through `org.cinnamon.desktop.wm.preferences num-workspaces`, a snapshotted key, so a crash restore removes it too. Undo on mood change and at quit, before the desktop restore: minimised windows are raised bottom to top and the one in front goes back on top; windows on the tidy workspace move to the one you came from. Two moods with the same tidy mode keep the tidy in place. Minimised windows are not put back after a crash (Vibe can't know which they were then).
- `--dry-run` and non-Cinnamon sessions use fake windows (logged, nothing moves). `install.sh` now asks for `gir1.2-wnck-3.0`.
- Live check 2026-12-29: minimise/raise, workspace add/remove, an app rule and the full restore at quit all work. Not seen live yet: the pause on screen lock and on idle (someone was using the computer during the check), and the Pomodoro on the real desktop. Found and fixed: GLib warnings on every notification (no `desktop-entry` hint).

## 8. Testing

- **Unit tests** (pytest): analytics accounting, unlock grants, oath matching, process matching, config load/save, restore-file logic, binaural seam.
- **Dry-run integration:** full app with the dry-run desktop and a fake Spotify.
- **Manual checks on this machine** for phases 2–4, each with a written checklist. Phase 2 restore is tested with a normal quit, a crash, and `kill -9`.
- **UI:** headless screenshots per section, before and after.

## 9. Risks and open questions

- **Night Light may not apply on demand** (it follows its schedule). Fallback: `xrandr --gamma`. Decide after a test in phase 2.
- **Spotify developer apps** are limited to allow-listed users in development mode. Fine for personal use; sharing Vibe would mean each user brings their own client ID.
- **Wayland:** the full-screen overlay and gamma fallback rely on X11. If Mint moves Cinnamon to Wayland later, the overlay becomes easier to dismiss.
- **Repo ownership:** settled: `Fenzoa/vibe` is yours.
- **Music licences:** settled: you supplied the bundled MP3s and they are free to use (recorded in ASSETS.md).

Stage 6 notes:
- A mood uses the shared watch list (apps and sites) while `watch_apps` is `None`; its own list replaces both. An own list starts as a copy.
- Sites are matched only in browser windows that aren't minimised, by whole word, with a few hints for sites whose titles lack their name (Reddit's `r/…`, X, Hacker News). "Close on sight" never applies to sites, because closing takes the whole window.
- Silence records what it muted in `silence.json` before muting. PipeWire remembers a mute per app after the stream ends, so an app that closed while muted is owed an unmute, given when it next plays while Vibe runs. `--restore` unmutes what is playing.
- Live checks 2026-12-29 (temp VIBE_HOME, a separate Chromium with a local page titled "… - YouTube"): site caught and its window closed, sound muted and given back on a mood change, on quit and with `--restore` after `kill -9`. Not tried: Brave or Firefox, and a real call.

Stage 2 notes:
- Screen dim uses the laptop backlight through Cinnamon's power service (`org.cinnamon.SettingsDaemon.Power.Screen.SetPercentage`, no root), not `xrandr --brightness`. xrandr and Night Light both write the gamma ramp and would undo each other; the backlight doesn't touch it. A mood's brightness is a share of the user's own level, never below 5%. Computers with no backlight get no dimming (the editor says so).
- Restore now puts back only keys Vibe wrote in this run (after a crash, everything in the restore file). The backlight is put back only if it still has the value Vibe set, so a change by hand wins.
- `theme_family` is optional (None keeps the user's Mint-Y/Mint-L). The Cinnamon panel theme is only switched when the theme has a `cinnamon` part (Mint-L-Darker has none).
- Live checks 2026-12-07 (temp VIBE_HOME, real desktop): apply + normal quit, hand change to the backlight during a run, `kill -9` + `--restore`, Night Light tint with dimming. All passed after one fix: the backlight moves in coarse steps (asked 19%, got 18%, read back 17%), so Vibe now records the level it really got and treats ±1% as unchanged.
- Fixed 2026-12-07: Quit (and the Guardian's Close/Unlock) left the process running after "Vibe exited". pywebview answers a JS call with `evaluate_js` on the calling window after the method returns, from a non-daemon thread; those methods destroyed that window first, so the answer waited forever and Python could not exit. Windows are now destroyed 0.3 s later (`api.destroy_soon`), and `app.exit_now()` ends the process after the desktop is restored, logging any thread still alive.
- Fixed 2026-12-07: state pushes failed on every tick ("Can't find variable: pyw") whenever the payload held multi-byte text (kana, accents). pywebview's GTK backend passes WebKit the script length in characters, not bytes, so the script was cut short. Pushes are now ASCII-escaped JSON.
