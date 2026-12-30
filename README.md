# vibe

**A proactive discipline inducer and tracker for your Linux desktop.**

Vibe helps you control distractions and stretch your attention span. Pick a mood and your whole desktop follows it: wallpaper, theme, screen warmth, music and a binaural tone. If you open an app you said you'd stay away from, a Guardian screen steps in and asks you to read a passage from a good book first.

## What it does

- **Colour everywhere:** the Cinnamon panel, window title bars, menu bars, highlights inside apps, VS Code and (after a one-time setup) Brave take the mood's own colour. Windows in the background get a duller shade. Each has a switch in the **Desk** tab and goes back to yours when Vibe quits. In VS Code, Vibe only changes the `workbench.colorCustomizations` entry of your `settings.json`. Flatpak apps get a coloured title bar when Cinnamon draws it, but keep their own look inside.
- **Moods:** Focus, Chill, Happy, Stress and Sleep to start with. Each one has its own wallpaper, Mint-Y theme colour, screen warmth (Night Light), binaural wave and music. In the **Moods** tab you can change any of them or make your own (up to eight): name, colour, mascot, wallpaper (bundled or any image of yours), theme, warmth and tone. Under **Extras** a mood can also switch Mint-Y/Mint-L, icons, cursor, text size, animations, system sounds and dim the screen (a share of your own brightness, through the laptop backlight). Each extra stays on "Keep yours" unless you set it, and Vibe only puts back what it changed: if you change something by hand while Vibe runs, it stays as you left it.
- **Music:** a Spotify playlist per mood (Premium needed), played on the Spotify app, spotatui or another device. If you'd rather not use Spotify, local songs play instead: the bundled ones in `assets/audio/music/<mood>/` and your own in `~/.local/share/vibe/music/<mood>/` (the folder name is the mood's name in lower case, with spaces as dashes, e.g. `deep-work`).
- **Binaural tone and ambient layer**, each with its own volume, mixed under the music.
- **Guardian:** watches for apps on your list (Discord and Steam, for example). When one opens, a full-screen pause appears. Pick one of three modes:
  - **Gentle:** a 10 second pause, then your choice.
  - **Firm:** a 30 second pause before you can unlock.
  - **Oath:** type the passage word for word to unlock.

  It also catches **websites**: add `youtube` or `reddit` and the Guardian steps in when that site is the open tab of a browser window. Vibe recognises it by the window's title, which it never stores. Closing shuts that browser window with every tab in it. Each mood can use the shared watch list or have its own.

  Unlocking allows the app or site for a set number of minutes. Every passage is checked word for word against its Project Gutenberg text.
- **Session timeline:** one bar per minute, like a barcode. A solid bar is a minute in one window, each window switch slices it thinner, and a gap is a minute away. Every Guardian catch is marked on it, and a star marks 25 unbroken minutes.
- **Living characters:** the current mood's character reacts to you. It dances to the music (Vibe listens to the speaker output through `parec`, never the microphone, and stores nothing; switch it off in Sound), hides when an app is caught, yawns late at night, and earns a scarf, headphones and a crown for days in a row with 25 minutes or more. The week's history ranks your moods.
- **Hooks:** your own scripts in `~/.config/vibe/hooks/` run when a mood starts or ends (`focus-enter`, `chill-exit`, `any-enter` …). They get the mood names in environment variables, and their output goes to the log. The folder's README has the details; the Setup tab lists the hooks Vibe found and how each one did last time.
- **Flow tab:**
  - **Pomodoro:** work runs in the mood you're in; each break switches to a break mood (Chill unless you pick another) while the Guardian rests, then brings your mood back. 25/5 minutes with a 15 minute break every 4 rounds, all adjustable. The clock stops while Vibe is paused, and the panel label counts down.
  - **Away:** after 5 minutes without keyboard or mouse (adjustable), or as soon as the screen locks, Vibe pauses, counting from when you left. You resume it yourself. A Pomodoro break doesn't count as away.
  - **Mood rules:** start a mood at a time of day (every day, weekdays or weekends), or when an app has been in front for a few seconds (its one-word name, e.g. `code`; the tab shows the last app in front). A rule never switches back, and rules wait while a Pomodoro runs or Vibe is paused.
  - **Window tidy** per mood: minimise every other window (Vibe's and the one in front stay), or move to an empty workspace (one is added if none is free). The windows come back when the mood ends or Vibe quits; an added workspace is removed, and its windows move to the workspace you came from.
- **Silence other apps** per mood (Moods, Extras): everything but Spotify, calls, system sounds, screen readers and the apps you allow in Sound is muted while the mood is on, and unmuted after. The sound server remembers a mute even after an app closes; if one closes while muted, Vibe unmutes it the next time it plays while Vibe is running.
- **Leaves no trace:** your original desktop settings are saved when Vibe starts and put back when it quits, even after a crash.

## Requirements

- Linux Mint 21 or newer, Cinnamon desktop, X11
- Python 3.11 or newer
- No root rights, except to install the system packages once

## Install

```bash
git clone https://github.com/Fenzoa/vibe.git
cd vibe
./install.sh
```

If system packages are missing, the script prints the `sudo apt install ...` line to run, then you run `./install.sh` again. It sets up a Python environment inside the folder and adds Vibe to your menu. Vibe runs from this folder, so keep it where it is, or run `./install.sh` again after moving it.

- `./install.sh --autostart` also starts Vibe when you log in.
- `./install.sh --brave` lets Vibe colour Brave to match the mood. It asks for your password once to create `/etc/brave/policies/managed/vibe-theme.json`, a file you own. Brave then shows "managed by your organization"; that is this file. Restart Brave and Vibe afterwards.
- `./install.sh --uninstall` removes the menu entry, icon and autostart. Your settings and history stay.

## Run

Open **Vibe** from the menu, or:

```bash
./vibe.sh             # normal run
./vibe.sh --dry-run   # test mode: everything works, but your desktop is left alone
```

The menu entry also offers test mode on right-click.

Other options:

| Option | What it does |
|---|---|
| `--debug` | verbose log and the web inspector |
| `--test-guardian [APP]` | show the Guardian a few seconds after start, for a pretend app |
| `--restore` | put back desktop settings left behind by a crash, then exit |
| `--mood NAME` | switch to that mood (starts Vibe if it isn't running) |
| `--pause` | pause or resume (sound off, timer stopped, the Guardian rests) |
| `--show` | bring the window to the front |
| `--remove-shortcuts` | remove Vibe's global shortcuts from Cinnamon |

When Vibe is already running, starting it again hands these to the running one and exits.

### Control from anywhere

Under **Setup → Control**:

- **Panel icon:** the ferret in the current mood and `Focus 01:23` in the panel (needs Cinnamon's XApp status applet, which Mint has by default). Left click shows or hides the window; right click switches mood, pauses, mutes or quits. While it's on, closing the window only hides it.
- **Shortcuts** (on from the first start): Ctrl+Alt+1…8 switch mood (in the order of the Moods tab), Ctrl+Alt+0 pauses, Ctrl+Alt+V shows Vibe. Super+Alt or Super+Shift are offered too; Setup lists any desktop shortcut they would also set off. They are Cinnamon custom shortcuts, so they work before Vibe starts; turning them off or `./install.sh --uninstall` removes them.
- **Notifications:** for mood changes and pauses made from a shortcut or the command line, and a summary of the day when Vibe quits. While Vibe's Do Not Disturb is on, Cinnamon hides every notification, so these show for a few seconds as the panel icon's label instead.
- **D-Bus:** the running Vibe answers on the session bus as `org.vibe.Vibe` (`SetMood`, `TogglePause`, `Status`, `Show`, `Quit`), e.g.
  `gdbus call --session -d org.vibe.Vibe -o /org/vibe/Vibe -m org.vibe.Vibe.Status`

## Spotify (optional)

1. Create an app at [developer.spotify.com](https://developer.spotify.com/dashboard).
2. Add `http://127.0.0.1:8888/callback` as its redirect URI.
3. In Vibe, open **Setup**, paste the app's Client ID and save.
4. Press **Connect** and approve Vibe in your browser.
5. In **Sound**, pick a playlist for each mood and the device to play on.

Spotify keeps new developer apps in development mode, so each person who uses Vibe brings their own Client ID. It is stored only in `~/.config/vibe/config.json`.

## Where things are kept

| What | Where |
|---|---|
| Settings | `~/.config/vibe/config.json` |
| History (sessions, activity, Guardian events) | `~/.local/share/vibe/analytics.db` |
| Log | `~/.local/state/vibe/vibe.log` |
| Your hook scripts | `~/.config/vibe/hooks/` |
| Your wallpapers (copied in when you pick one) | `~/.local/share/vibe/wallpapers/` |
| Your music per mood | `~/.local/share/vibe/music/<mood>/` |

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/python tools/verify_passages.py   # re-check every passage against Project Gutenberg
```

## Credits

Wallpapers are from [Pexels](https://www.pexels.com). Fonts are Darumadrop One and Red Hat Mono, under the SIL Open Font License. Passages are public-domain texts from Project Gutenberg. Details are in [ASSETS.md](ASSETS.md).

Vibe is released under the [MIT License](LICENSE).
