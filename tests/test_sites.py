import sqlite3
import threading

import pytest

from vibe.platform import DryRunDesktop
from vibe.platform.windows import FakeWindows, Win
from vibe.services import blocker
from vibe.services import guardian as g
from vibe.services.analytics import AnalyticsDB
from vibe.services.sites import clean_site, find_sites, match_title
from vibe.state import AppState


def win(xid, title, app="brave-browser", minimised=False):
    return Win(xid=xid, pid=1, workspace=0, minimised=minimised, app=app, instance=app, title=title)


@pytest.mark.parametrize("typed,entry", [
    ("https://www.youtube.com/feed", "youtube"), ("youtube.com", "youtube"), ("bbc.co.uk", "bbc"),
    ("old.reddit.com/r/all", "reddit"), ("x.com", "x"), ("  Hacker   News ", "Hacker News"),
    ("YouTube", "YouTube"), ("", ""), ("co.uk", "co"),
])
def test_clean_site(typed, entry):
    assert clean_site(typed) == entry


@pytest.mark.parametrize("title,site,hit", [
    ("Some video - YouTube - Brave", "youtube", True),
    ("youtubers are strange - Blog", "youtube", False),
    ("What's new : r/linux - Brave", "reddit", True),
    ("Reddit - The heart of the internet", "Reddit", True),
    ("Home / X - Brave", "x", True),
    ("Mac OS X tips - Brave", "x", False),
    ("Mac OS / x86 - Brave", "x", False),
    ("Show HN | Hacker News", "ycombinator", True),
    ("C++ (forum) - Brave", "c++", True),
])
def test_match_title(title, site, hit):
    assert (match_title(title, [site]) == site) is hit


def test_only_browser_windows_in_view_count():
    wins = [win(1, "reddit.py - Code", app="code"), win(2, "Reddit", minimised=True),
            win(3, "Reddit", app="firefox"), win(4, "Reddit", app="webapp-reddit1234"),
            win(5, "Reddit", app="zenity")]
    assert find_sites(wins, ["reddit"]) == [("reddit", 3), ("reddit", 4)]


@pytest.fixture
def watch(tmp_path):
    state = AppState(blocked_processes=[], blocked_sites=["youtube"])
    db = AnalyticsDB(tmp_path / "a.db")
    wins = FakeWindows([win(7, "Cat - YouTube - Brave"), win(8, "Docs - Brave")])
    return state, wins, blocker.BlockerModule(state, DryRunDesktop(), db, windows=wins), db


def test_a_site_is_caught_logged_as_a_site_and_never_closed_on_sight(watch):
    state, wins, mod, db = watch
    state.kill_on_detect = True
    mod._tick()
    mod._tick()
    assert state.intercept_count == 1 and state.sentinel_intercept_event.is_set()
    assert (state.last_intercepted, state.last_intercept_source) == ("youtube", "site")
    assert [(e["process"], e["action"], e["source"]) for e in db.intercepts_since(0)] == [("youtube", "flagged", "site")]
    assert wins.calls == []


def test_unlocked_sites_and_rest_are_left_alone(watch):
    state, _wins, mod, _db = watch
    state.grant_unlock("YouTube", 5)
    mod._tick()
    state.unlocked_until.clear()
    state.set_paused(True)
    mod._tick()
    assert state.intercept_count == 0


def test_the_blocker_follows_the_moods_own_list(watch):
    state, _wins, mod, _db = watch
    state.moods.update("Focus", {"watch_apps": [], "watch_sites": []})
    mod._tick()
    assert state.intercept_count == 0
    state.current_vibe = "Chill"
    mod._tick()
    assert state.intercept_count == 1


def test_titles_wait_for_the_gui_and_survive_errors(watch, tmp_path):
    state, wins, _mod, db = watch
    ready = threading.Event()
    mod = blocker.BlockerModule(state, DryRunDesktop(), db, windows=wins, ready=ready)
    mod._tick()
    assert state.intercept_count == 0
    ready.set()
    wins.list = lambda: (_ for _ in ()).throw(TimeoutError("no answer"))
    mod._tick()
    assert state.intercept_count == 0


class Overlay:
    def open(self, session): ...
    def close(self): ...


def test_close_shuts_only_the_window_showing_the_site(watch, tmp_path):
    state, wins, _mod, db = watch
    closed = []
    guard = g.GuardianModule(state, Overlay(), db, closer=closed.append, windows=wins)
    s = guard.on_intercept("youtube", "site")
    assert s.to_js()["source"] == "site"
    assert guard.resolve(s.id, "close")["ok"]
    assert wins.calls == [("close", 7)] and closed == []
    assert db.intercepts_since(0)[-1]["source"] == "site"


def test_old_databases_gain_the_source_column(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE intercepts (id INTEGER PRIMARY KEY, process TEXT NOT NULL, vibe TEXT NOT NULL,"
                " action TEXT NOT NULL, ts REAL NOT NULL)")
    con.execute("INSERT INTO intercepts(process, vibe, action, ts) VALUES('steam', 'Focus', 'flagged', 5)")
    con.commit()
    con.close()
    assert AnalyticsDB(path).intercepts_since(0)[0]["source"] == "app"
