"""Stage 4: pause, D-Bus requests, shortcuts, panel icon, notifications."""
import ast
import time

from vibe import config
from vibe.api import VibeAPI
from vibe.platform import DryRunDesktop
from vibe.services import blocker, notify, shortcuts, tray
from vibe.services.activity import ActivityModule
from vibe.services.analytics import AnalyticsDB
from vibe.services.guardian import GuardianModule
from vibe.state import AppState


# ── pause ─────────────────────────────────────────────────────────────────────

def test_pause_stops_the_session_clock():
    s = AppState()
    s.session_start = 1000.0
    assert s.elapsed_s(1100) == 100
    assert s.set_paused(True, now=1100)
    assert not s.set_paused(True, now=1150)          # already paused
    assert s.elapsed_s(1400) == 100 and s.silent
    s.set_paused(False, now=1400)
    assert s.elapsed_s(1460) == 160 and not s.silent


def test_paused_blocker_rests_and_counts_no_minutes(monkeypatch, tmp_path):
    scans = []
    monkeypatch.setattr(blocker, "scan_processes", lambda names, kill=False: scans.append(names) or [("Discord", 1)])
    state = AppState()
    db = AnalyticsDB(tmp_path / "a.db")
    mod = blocker.BlockerModule(state, DryRunDesktop(), db)
    state.set_paused(True)
    mod.vibe_start -= 600                             # ten minutes before the pause
    mod._tick()
    assert scans == [] and state.intercept_count == 0
    mod.vibe_start -= 600                             # ten paused minutes
    mod._tick()
    state.set_paused(False)
    mod._tick()
    mod._flush_vibe_time()
    minutes = sum(r["minutes"] for r in db.daily_minutes(0))
    assert 9.9 < minutes < 10.5
    assert scans and state.intercept_count == 1


def test_paused_guardian_ignores_intercepts_and_reminders(tmp_path):
    class Overlay:
        def __init__(self):
            self.opened = []

        def open(self, s):
            self.opened.append(s)

        def close(self):
            pass

    state = AppState()
    ov = Overlay()
    g = GuardianModule(state, ov, AnalyticsDB(tmp_path / "a.db"), closer=lambda app: 0)
    state.set_paused(True)
    assert g.on_intercept("Discord") is None
    assert g.check_ambient(time.time() + 10_000) is None
    state.set_paused(False)
    assert g.on_intercept("Discord") is not None


def test_paused_minutes_leave_a_gap(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    state = AppState(current_vibe="Focus")
    mod = ActivityModule(state, db=db, idle_reader=lambda: 100, clock=lambda: 6000.0)
    state.set_paused(True)
    mod.sample()
    mod.flush()
    assert db.activity_since(0) == []


# ── API requests from outside ────────────────────────────────────────────────

class Notes:
    def __init__(self):
        self.sent = []

    def send(self, kind, title, body=""):
        self.sent.append((kind, title))


def test_outside_mood_change_matches_case_and_notifies():
    api = VibeAPI(AppState())
    api._notifier = Notes()
    r = api.set_vibe("chill", source="outside")
    assert r["ok"] and r["vibe"] == "Chill" and api._state.mood_source == "outside"
    api.set_vibe("Focus")                             # from the window: no notice
    assert api._notifier.sent == [("mood", "Chill")]
    assert not api.set_vibe("nope", source="outside")["ok"]


def test_pause_from_outside_notifies_and_status_reports_it():
    api = VibeAPI(AppState())
    api._notifier = Notes()
    assert api.toggle_pause(source="outside")["paused"]
    assert api.status()["paused"] and api._notifier.sent == [("pause", "Vibe paused")]
    api.toggle_pause()                                # the window's own button
    assert len(api._notifier.sent) == 1


def test_app_flags():
    from vibe.app import parse_args

    a = parse_args(["--mood", "Chill", "--pause", "--show"])
    assert (a.mood, a.pause, a.show) == ("Chill", True, True)
    assert parse_args(["--remove-shortcuts"]).remove_shortcuts


# ── shortcuts ─────────────────────────────────────────────────────────────────

class FakeGS:
    """Just enough gsettings for the keybinding schemas."""

    def __init__(self):
        p = "org.cinnamon.desktop.keybindings.custom-keybinding:/org/cinnamon/desktop/keybindings/custom-keybindings/{}/"
        self.p = p
        self.v = {
            ("org.cinnamon.desktop.keybindings", "custom-list"): "['custom0', 'custom3']",
            (p.format("custom0"), "name"): "'screenshot'",
            (p.format("custom0"), "binding"): "['Print']",
            (p.format("custom3"), "name"): "'streamdeck stop'",
            (p.format("custom3"), "binding"): "['<Super>Alt_L', '<Alt>Super_L']",
        }
        self.lists = {
            "org.cinnamon.desktop.keybindings": "org.cinnamon.desktop.keybindings custom-list ['custom0', 'custom3']\n"
                                                "org.cinnamon.desktop.keybindings magnifier-zoom-reset ['<Alt><Super>0']",
            "org.cinnamon.desktop.keybindings.wm": "org.cinnamon.desktop.keybindings.wm show-desktop ['<Super>d']",
        }

    def __call__(self, args):
        if args[0] == "get":
            return self.v.get((args[1], args[2]), "@as []")
        if args[0] == "set":
            self.v[(args[1], args[2])] = args[3]
            return ""
        if args[0] == "reset":
            self.v.pop((args[1], args[2]), None)
            return ""
        if args[0] == "list-recursively":
            if args[1] not in self.lists:
                raise RuntimeError("No such schema")
            return self.lists[args[1]]
        raise AssertionError(args)


def test_install_keeps_the_users_own_and_replaces_ours():
    gs = FakeGS()
    sc = shortcuts.Shortcuts(gs)
    sc.install(shortcuts.wanted(["Focus", "Chill", "Deep Work"], "ctrl-alt", launcher="/opt/vibe/vibe.sh"))
    ids = shortcuts.parse_list(gs.v[("org.cinnamon.desktop.keybindings", "custom-list")])
    assert ids[:2] == ["custom0", "custom3"]
    assert ids[2:] == ["vibe-mood-1", "vibe-mood-2", "vibe-mood-3", "vibe-pause", "vibe-show"]
    m3 = gs.p.format("vibe-mood-3")
    assert ast.literal_eval(gs.v[(m3, "command")]) == "/opt/vibe/vibe.sh --mood 'Deep Work'"
    assert gs.v[(m3, "binding")] == "['<Control><Alt>3']"
    # one mood fewer: its entry goes, the others stay
    sc.install(shortcuts.wanted(["Focus", "Chill"], "ctrl-alt"))
    assert "vibe-mood-3" not in gs.v[("org.cinnamon.desktop.keybindings", "custom-list")]
    assert (m3, "binding") not in gs.v
    assert sc.remove() == 4
    assert shortcuts.parse_list(gs.v[("org.cinnamon.desktop.keybindings", "custom-list")]) == ["custom0", "custom3"]


def test_conflicts_include_modifier_only_bindings():
    sc = shortcuts.Shortcuts(FakeGS())
    assert sc.conflicts(shortcuts.wanted(["Focus"], "ctrl-alt")) == []
    found = {(c["label"], c["theirs"]) for c in sc.conflicts(shortcuts.wanted(["Focus"], "super-alt"))}
    assert ("Super+Alt+1", "streamdeck stop") in found
    assert ("Super+Alt+0", "magnifier-zoom-reset") in found
    assert not any(t == "screenshot" for _, t in found)


def test_clash_rules():
    assert shortcuts.clashes("<Control><Alt>1", "<Primary><Alt>1")
    assert shortcuts.clashes("<Super><Alt>v", "<Super>Alt_L")
    assert not shortcuts.clashes("<Control><Alt>v", "<Super>Alt_L")
    assert not shortcuts.clashes("<Control><Alt>1", "<Control><Alt>2")


def test_api_set_shortcuts_saves_and_syncs():
    gs = FakeGS()
    api = VibeAPI(AppState(), shortcuts=shortcuts.Shortcuts(gs))
    r = api.set_shortcuts(True, "super-shift")
    assert r["ok"] and r["enabled"] and r["keys"][0]["label"] == "Super+Shift+1"
    assert config.load()["shortcuts_prefix"] == "super-shift"
    assert "vibe-show" in gs.v[("org.cinnamon.desktop.keybindings", "custom-list")]
    assert api.set_shortcuts(False)["ok"]
    assert "vibe-" not in gs.v[("org.cinnamon.desktop.keybindings", "custom-list")]


# ── panel icon ────────────────────────────────────────────────────────────────

def test_icon_uses_the_mascot_from_the_page(tmp_path):
    symbols = tray.mascot_symbols()
    assert set(symbols) >= {"focus", "chill", "happy", "stress", "sleep"}
    assert all("<animate" not in b and "<text" not in b for b in symbols.values())
    state = AppState()
    p = tray.icon_file(state.current_mood(), False, symbols, folder=tmp_path)
    svg = p.read_text()
    assert svg.startswith("<svg") and state.current_mood().colour.lower() in svg.lower() and "var(" not in svg
    grey = tray.icon_file(state.current_mood(), True, symbols, folder=tmp_path)
    assert grey != p and tray.PAUSED_LOOK["c"] in grey.read_text()


def test_icons_go_to_the_cache_dir():
    assert tray.icons_dir() == config.CACHE_DIR / "icons"


def test_panel_label():
    s = AppState()
    s.session_start = 1000.0
    assert tray.label_for(s, now=1000 + 83 * 60) == "Focus 01:23"
    s.set_paused(True, now=1000 + 83 * 60)
    assert tray.label_for(s, now=99_999) == "Focus paused 01:23"


# ── notifications ─────────────────────────────────────────────────────────────

class FakeNotify:
    shown = []
    hints = {}

    class Notification:
        @staticmethod
        def new(title, body, icon):
            n = FakeNotify.N(title, body, icon)
            return n

    class N:
        def __init__(self, *a):
            self.a = a

        def set_app_name(self, _):
            pass

        def set_timeout(self, _):
            pass

        def set_hint(self, key, value):
            FakeNotify.hints[key] = value.unpack()

        def show(self):
            FakeNotify.shown.append(self.a)


def test_notifier_kinds_dnd_and_panel_fallback():
    FakeNotify.shown = []
    state = AppState(dnd_enabled=False)
    flashes = []
    n = notify.Notifier(state, flash=lambda t: flashes.append(t) or True, icon_for=lambda: "/i.svg", backend=FakeNotify)
    assert n.send("mood", "Chill", "x") == "sent"
    assert FakeNotify.shown == [("Chill", "x", "/i.svg")]
    assert FakeNotify.hints == {"desktop-entry": "vibe"}   # else GLib warns on every one
    state.notify_kinds = ["summary"]
    assert n.send("mood", "Chill") == "off"
    assert n.send("mood", "Try", force=True) == "sent"
    state.dnd_enabled = True
    assert n.send("summary", "Vibe: today") == "panel" and flashes == ["Vibe: today"]
    assert n.send("summary", "Vibe: today", dnd=False) == "sent"
    no_panel = notify.Notifier(state, flash=lambda t: False, backend=FakeNotify)
    assert no_panel.send("summary", "x") == "off"


def test_summary_text():
    h = {"days": [{"moods": {"Focus": 80.4, "Chill": 30, "Sleep": 0.2}}], "today": [1, 2, 3]}
    assert notify.summary_text(h) == "Focus 1 h 20 min · Chill 30 min · 3 catches"
    assert notify.summary_text({"days": [{"moods": {}}]}) is None
