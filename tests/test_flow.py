import time

import pytest

from vibe import config, rules
from vibe.api import VibeAPI
from vibe.platform.dryrun import DryRunDesktop
from vibe.platform.windows import FakeWindows, Win
from vibe.services.flow import APP_DWELL_S, FlowModule, Tidy
from vibe.state import AppState

OWN = 999


def win(xid, pid=100, ws=0, minimised=False, app="code"):
    return Win(xid=xid, pid=pid, workspace=ws, minimised=minimised, app=app, instance=app)


class Clock:
    def __init__(self, t=None):
        # a Monday, 09:59:30 local time
        self.t = t if t is not None else time.mktime((2026, 12, 7, 9, 59, 30, 0, 0, -1))

    def __call__(self):
        return self.t


def make(windows=None, idle=None, locked=None, api=True):
    state = AppState()
    state.current_vibe = "Focus"
    clock = Clock()
    flow = FlowModule(state, DryRunDesktop(), windows=windows or FakeWindows(),
                      idle_reader=(lambda: idle["ms"]) if idle is not None else None,
                      lock_reader=(lambda: locked["on"]) if locked is not None else None,
                      clock=clock, own_pid=OWN)
    if api:
        a = VibeAPI(state)
        a._flow, flow.api = flow, a
        sent = []
        a._notice = lambda kind, title, body="": sent.append((kind, title, body))
        flow.sent = sent
    return state, flow, clock


def run_for(flow, clock, seconds, step=1.0):
    end = clock.t + seconds
    while clock.t < end:
        clock.t += step
        flow.tick()


# ── rules ────────────────────────────────────────────────────────────────────

def test_rule_cleaning():
    assert rules.clean_rule({"kind": "time", "at": "7:05", "mood": "Focus"}) == \
        {"kind": "time", "at": "07:05", "days": "all", "mood": "Focus"}
    assert rules.clean_rule({"kind": "app", "app": " Code ", "mood": "Focus"})["app"] == "code"
    for bad in [{"kind": "time", "at": "25:00", "mood": "Focus"},
                {"kind": "app", "app": "two words", "mood": "Focus"},
                {"kind": "time", "at": "10:00", "days": "fridays", "mood": "Focus"},
                {"kind": "weather", "mood": "Focus"},
                {"kind": "app", "app": "code", "mood": "Nope"}]:
        with pytest.raises(rules.RuleError):
            rules.clean_rule(bad, ["Focus"])
    kept = rules.clean_rules([{"kind": "app", "app": "x", "mood": "Focus"}, "junk"])
    assert kept == [{"kind": "app", "app": "x", "mood": "Focus"}]


def test_time_rule_days():
    monday = time.localtime(time.mktime((2026, 12, 7, 23, 0, 0, 0, 0, -1)))
    sunday = time.localtime(time.mktime((2026, 12, 13, 23, 0, 0, 0, 0, -1)))
    r = {"kind": "time", "at": "23:00", "days": "weekdays", "mood": "Sleep"}
    assert rules.time_matches(r, monday) and not rules.time_matches(r, sunday)
    assert rules.time_matches({**r, "days": "weekends"}, sunday)
    assert rules.time_matches({**r, "days": "all"}, sunday)


def test_saved_rules_are_cleaned_on_load():
    state = AppState()
    state.apply_settings({"mood_rules": [{"kind": "time", "at": "9:00", "mood": "Focus"}, {"kind": "?"}]})
    assert state.mood_rules == [{"kind": "time", "at": "09:00", "days": "all", "mood": "Focus"}]


def test_time_rule_fires_when_its_minute_comes():
    state, flow, clock = make()
    state.mood_rules = [{"kind": "time", "at": "10:00", "days": "weekdays", "mood": "Sleep"}]
    flow.tick()
    assert state.current_vibe == "Focus"
    run_for(flow, clock, 40)
    assert state.current_vibe == "Sleep" and state.mood_source == "rule"
    assert ("mood", "Sleep", "Rule: 10:00 on weekdays") in flow.sent
    # you change it back within the same minute: the rule doesn't fight you
    flow.api.set_vibe("Focus")
    run_for(flow, clock, 10)
    assert state.current_vibe == "Focus"


def test_time_rule_not_at_start_and_held_by_pomodoro():
    state, flow, clock = make()
    clock.t += 40  # start inside 10:00
    state.mood_rules = [{"kind": "time", "at": "10:00", "days": "all", "mood": "Sleep"}]
    run_for(flow, clock, 5)
    assert state.current_vibe == "Focus"

    state, flow, clock = make()
    state.mood_rules = [{"kind": "time", "at": "10:00", "days": "all", "mood": "Sleep"}]
    flow.tick()
    flow.pomodoro.start()
    run_for(flow, clock, 60)
    assert state.current_vibe == "Focus"


def test_app_rule_after_dwell_once_per_app_and_not_for_vibe():
    w = FakeWindows([win(1, app="code"), win(2, app="firefox"), win(3, pid=OWN, app="vibe")], active=2)
    state, flow, clock = make(windows=w)
    state.mood_rules = [{"kind": "app", "app": "code", "mood": "Chill"}]
    state.current_vibe = "Happy"
    w.active_xid = 1
    run_for(flow, clock, 2)
    assert state.current_vibe == "Happy"         # not long enough yet
    run_for(flow, clock, APP_DWELL_S + 2)
    assert state.current_vibe == "Chill" and state.front_app == "code"
    flow.api.set_vibe("Happy")
    w.active_xid = 3                              # Vibe's own window
    run_for(flow, clock, 4)
    w.active_xid = 1
    run_for(flow, clock, APP_DWELL_S + 4)
    assert state.current_vibe == "Happy"          # same app episode: no second switch
    w.active_xid = 2
    run_for(flow, clock, 4)
    w.active_xid = 1
    run_for(flow, clock, APP_DWELL_S + 4)
    assert state.current_vibe == "Chill"


# ── Pomodoro ─────────────────────────────────────────────────────────────────

def test_pomodoro_cycle():
    state, flow, clock = make()
    state.pomo_work_min, state.pomo_break_min, state.pomo_long_min, state.pomo_rounds = 5, 1, 5, 2
    flow.tick()
    flow.api.pomodoro("start")
    assert state.pomo_phase == "work" and state.pomo_work_mood == "Focus"
    run_for(flow, clock, 5 * 60)
    assert state.pomo_phase == "break" and state.current_vibe == "Chill"
    assert state.resting and not state.paused
    run_for(flow, clock, 60)
    assert state.pomo_phase == "work" and state.current_vibe == "Focus" and state.pomo_round == 2
    run_for(flow, clock, 5 * 60)
    assert state.pomo_phase == "long"
    titles = [t for _, t, _ in flow.sent]
    assert titles == ["Break · 1 min", "Back to Focus", "Long break · 5 min"]


def test_pomodoro_clock_stops_while_paused():
    state, flow, clock = make()
    flow.api.pomodoro("start")
    left = state.pomo_left_s
    state.set_paused(True)
    run_for(flow, clock, 120)
    assert state.pomo_left_s == left
    state.set_paused(False)
    run_for(flow, clock, 10)
    assert state.pomo_left_s == left - 10


def test_pomodoro_follows_your_mood_picks():
    state, flow, clock = make()
    state.pomo_work_min, state.pomo_break_min = 5, 1
    flow.tick()
    flow.api.pomodoro("start")
    flow.api.set_vibe("Happy")
    run_for(flow, clock, 5 * 60)
    assert state.current_vibe == "Chill"
    run_for(flow, clock, 60)
    assert state.current_vibe == "Happy"          # the mood you picked during work
    flow.api.pomodoro("skip")
    assert state.on_break
    flow.api.set_vibe("Focus")                    # picking a mood ends the break
    run_for(flow, clock, 2)
    assert state.pomo_phase == "work" and state.pomo_work_mood == "Focus"


def test_pomodoro_stop_during_break_goes_back():
    state, flow, clock = make()
    flow.tick()
    flow.api.pomodoro("start")
    flow.api.pomodoro("skip")
    assert state.current_vibe == "Chill"
    flow.api.pomodoro("stop")
    assert state.pomo_phase == "off" and state.current_vibe == "Focus" and not state.resting


def test_break_mood_follows_rename():
    state, flow, clock = make()
    data = {**state.moods.get("Chill").to_dict(), "name": "Calm"}
    state.mood_rules = [{"kind": "app", "app": "x", "mood": "Chill"}]
    assert flow.api.save_mood(data, "Chill")["ok"]
    assert state.pomo_break_mood == "Calm" and state.mood_rules[0]["mood"] == "Calm"
    flow.api.delete_mood("Calm")
    assert state.mood_rules == []
    assert flow.pomodoro.break_mood() in state.moods.names()


# ── away ─────────────────────────────────────────────────────────────────────

def test_away_pauses_from_when_you_left_and_waits_for_you():
    idle = {"ms": 0}
    state, flow, clock = make(idle=idle)
    state.away_min = 5
    flow.tick()
    run_for(flow, clock, 6 * 60)
    idle["ms"] = 4 * 60 * 1000
    run_for(flow, clock, 30)
    assert not state.paused
    idle["ms"] = 5 * 60 * 1000 + 5000
    run_for(flow, clock, 6)
    assert state.paused and state.pause_reason == "away"
    assert abs(state.paused_since - (clock.t - 305)) < 10
    assert flow.sent[-1][1] == "Vibe paused: you're away"
    idle["ms"] = 0
    run_for(flow, clock, 30)
    assert state.paused                           # you resume it yourself
    flow.api.set_paused(False)
    assert state.pause_reason == ""
    idle["ms"] = 10 * 60 * 1000                    # a stale idle reading doesn't re-pause at once
    run_for(flow, clock, 30)
    assert not state.paused


def test_locked_screen_is_away_but_a_break_is_not():
    idle, locked = {"ms": 0}, {"on": False}
    state, flow, clock = make(idle=idle, locked=locked)
    flow.tick()
    flow.api.pomodoro("start")
    flow.api.pomodoro("skip")
    locked["on"] = True
    run_for(flow, clock, 20)
    assert not state.paused
    flow.api.pomodoro("skip")
    run_for(flow, clock, 6)
    assert state.paused


def test_away_off():
    state, flow, clock = make(idle={"ms": 10 ** 9})
    state.away_enabled = False
    run_for(flow, clock, 30)
    assert not state.paused


# ── tidy ─────────────────────────────────────────────────────────────────────

def test_tidy_minimise_and_back():
    w = FakeWindows([win(1), win(2), win(3, ws=1), win(4, minimised=True), win(5, pid=OWN), win(6, ws=-1)],
                    active=2)
    t = Tidy(w, DryRunDesktop(), own_pid=OWN)
    t.apply("minimise")
    assert [c for c in w.calls if c[0] == "minimise"] == [("minimise", 1), ("minimise", 6)]
    w.calls.clear()
    t.apply("off")
    # back bottom to top, then the window you were using goes on top again
    assert w.calls == [("activate", 1), ("activate", 6), ("activate", 2)]


def test_tidy_workspace_uses_an_empty_one():
    w = FakeWindows([win(1, ws=0), win(2, ws=1)], workspaces=4)
    desk = DryRunDesktop()
    t = Tidy(w, desk, own_pid=OWN)
    t.apply("workspace")
    assert w.current == 2 and desk.current["workspace_count"] is None
    w.wins.append(win(7, ws=2))   # opened during the mood
    t.apply("off")
    assert w.current == 0 and ("move", 7, 0) in w.calls


def test_tidy_workspace_adds_one_and_removes_it():
    w = FakeWindows([win(1, ws=0), win(2, ws=1)], workspaces=2)
    desk = DryRunDesktop()
    orig = desk.set_workspace_count

    def grow(n):
        orig(n)
        w.count = n if n is not None else 2
    desk.set_workspace_count = grow
    t = Tidy(w, desk, own_pid=OWN)
    t.apply("workspace")
    assert w.current == 2 and w.count == 3
    t.undo()
    assert w.current == 0 and w.count == 2 and desk.current["workspace_count"] is None


def test_mood_tidy_follows_the_mood():
    w = FakeWindows([win(1), win(2)], active=2)
    state, flow, clock = make(windows=w)
    assert flow.api.save_mood({**state.moods.get("Focus").to_dict(), "tidy": "minimise"}, "Focus")["ok"]
    flow.tick()
    assert w.wins[0].minimised
    flow.api.set_vibe("Chill")
    flow.tick()
    assert not w.wins[0].minimised
    flow.api.set_vibe("Focus")
    flow.tick()
    flow.release()
    assert not w.wins[0].minimised


# ── API ──────────────────────────────────────────────────────────────────────

def test_save_rules_and_flow_settings_persist():
    state, flow, clock = make()
    api = flow.api
    bad = api.save_rules([{"kind": "time", "at": "99:00", "mood": "Focus"}])
    assert not bad["ok"] and "23:00" in bad["error"]
    assert api.save_rules([{"kind": "app", "app": "code", "mood": "Focus"}])["ok"]
    assert api.set_flow("pomo_work_min", 500)["pomo_work_min"] == 90
    assert not api.set_flow("pomo_break_mood", "Nope")["ok"]
    assert not api.set_flow("running", True)["ok"]
    saved = config.load()
    assert saved["mood_rules"] == [{"kind": "app", "app": "code", "mood": "Focus"}]
    assert saved["pomo_work_min"] == 90
    flow_js = api.get_state()["flow"]
    assert flow_js["rules"] == saved["mood_rules"] and flow_js["phase"] == "off"


def test_changing_the_running_phase_length_keeps_time_spent():
    state, flow, clock = make()
    flow.tick()
    flow.api.pomodoro("start")
    run_for(flow, clock, 60)
    flow.api.set_flow("pomo_work_min", 30)
    assert state.pomo_left_s == 29 * 60


def test_tray_label_shows_the_countdown():
    from vibe.services.tray import label_for

    state, flow, clock = make()
    flow.api.pomodoro("start")
    state.pomo_left_s = 754
    assert label_for(state) == "Focus work 12:34"
    state.set_paused(True)
    state.pause_reason = "away"
    assert label_for(state) == "Focus away work 12:34"


def test_poke_wakes_wait_change():
    import threading, time
    from vibe.state import AppState
    st = AppState()
    threading.Timer(0.05, st.poke).start()
    t = time.monotonic()
    assert st.wait_change(5) is False
    assert time.monotonic() - t < 1


def test_window_switches_are_counted_without_vibes_own_window():
    w = FakeWindows([win(1), win(2, app="firefox"), win(3, pid=OWN)], active=1)
    state, flow, clock = make(w)
    assert state.window_switches == -1
    run_for(flow, clock, 4)
    assert state.window_switches == 0
    for xid in (2, 3, 2, 1):               # a look at Vibe in between isn't a switch
        w.active_xid = xid
        run_for(flow, clock, 4)
    assert state.window_switches == 2
