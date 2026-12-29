import time

from vibe.api import VibeAPI
from vibe.platform.dryrun import DryRunDesktop
from vibe.services.activity import ActivityModule
from vibe.services.analytics import AnalyticsDB
from vibe.state import AppState


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def test_each_minute_records_seconds_at_the_keyboard(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    clock = Clock(6000.0)  # start of a minute
    idle = iter([1000, 1000, 90_000, 90_000] + [500] * 20)
    mod = ActivityModule(AppState(current_vibe="Focus"), db=db,
                         idle_reader=lambda: next(idle), clock=clock)
    for _ in range(4):        # 4 samples in minute 6000: 2 active
        mod.sample(); clock.t += 15
    mod.sample()              # first sample of the next minute flushes the last
    assert db.activity_since(0) == [(6000, "Focus", 30, -1)]


def test_unknown_activity_without_an_idle_monitor(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    clock = Clock(120.0)
    mod = ActivityModule(AppState(), db=db, idle_reader=None, clock=clock)
    mod.sample(); mod.flush()
    assert db.activity_since(0)[0][2] == -1


def test_each_minute_counts_its_window_switches(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    state, clock = AppState(current_vibe="Focus"), Clock(6000.0)
    state.window_switches = 5
    mod = ActivityModule(state, db=db, idle_reader=lambda: 0, clock=clock)
    mod.sample(); clock.t += 30
    state.window_switches = 7                 # 2 in the first minute
    mod.sample(); clock.t += 30
    state.window_switches = 8                 # 1 just before the second starts
    mod.sample(); clock.t += 30
    state.paused = True
    state.window_switches = 20                # not counted: Vibe is paused
    mod.sample(); clock.t += 300
    state.paused = False
    mod.sample(); mod.flush()
    assert [(m, n) for m, _v, _a, n in db.activity_since(0)] == [(6000, 2), (6060, 1), (6360, 0)]


def test_timeline_and_history():
    s = AppState(current_vibe="Chill")
    s.session_start = time.time() - 300
    db = AnalyticsDB()
    sid = db.start_session("Chill"); db.add_minutes(sid, 12)
    db.record_activity(int(time.time() // 60 * 60) - 60, "Chill", 45)
    db.log_intercept("Discord", "Chill", "flagged")
    db.log_intercept("Discord", "Chill", "unlocked")
    db.close()
    api = VibeAPI(s)
    tl = api.get_timeline()
    assert tl["ok"] and tl["minutes"][0]["active"] == 45
    assert [e["action"] for e in tl["events"]] == ["flagged", "unlocked"]
    h = api.get_history()
    assert len(h["days"]) == 7 and h["days"][-1]["moods"] == {"Chill": 12.0}
    assert h["ranking"][0] == {"vibe": "Chill", "minutes": 12}
    assert h["counts"] == {"flagged": 1, "unlocked": 1}


def test_bookshelf_lists_verified_books():
    books = VibeAPI(AppState()).get_bookshelf()["books"]
    med = next(b for b in books if b["title"] == "Meditations")
    assert med["author"] == "Marcus Aurelius" and med["passages"] == 3


def test_desktop_changes_compare_original_with_now():
    desk = DryRunDesktop()
    original = desk.snapshot()
    desk.set_dark_mode(not original["dark"])
    rows = VibeAPI(AppState(), desktop=desk, original=original).get_desktop_changes()["rows"]
    dark = next(r for r in rows if r["key"] == "dark")
    assert dark["before"] != dark["now"]
