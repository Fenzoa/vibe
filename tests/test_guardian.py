import json
import time

import pytest

from vibe import config
from vibe.services import guardian as g
from vibe.services.analytics import AnalyticsDB
from vibe.state import AppState


class FakeOverlay:
    def __init__(self):
        self.opened, self.closed = [], 0

    def open(self, session):
        self.opened.append(session)

    def close(self):
        self.closed += 1


@pytest.fixture
def setup(tmp_path):
    state = AppState()
    overlay = FakeOverlay()
    closed = []
    mod = g.GuardianModule(state, overlay, AnalyticsDB(tmp_path / "a.db"),
                           closer=lambda app: closed.append(app) or 3)
    return state, overlay, mod, closed


def age(session, seconds):
    session.opened -= seconds


# ── passages ────────────────────────────────────────────────────────────────

def test_passages_file_is_complete():
    data = json.loads(g.PASSAGES_FILE.read_text())
    assert len(data) >= 8
    for p in data:
        assert {"book", "author", "where", "gutenberg", "text"} <= set(p)
        assert len(p["text"]) > 20


def test_pick_entry_respects_selection_and_falls_back():
    ps = g.load_passages()
    assert g.pick_entry(["Walden"], ps)["book"] == "Walden"
    assert g.pick_entry(["East of Eden"], ps) in ps  # unknown book -> any passage


def test_oath_accepts_plain_punctuation():
    target = "Timshel — thou mayest. “It’s yours.”"
    typed = 'Timshel - thou mayest. "It\'s yours."'
    assert g.oath_complete(typed, target)
    assert all(ok for _c, ok in g.oath_diff(typed, target))
    assert not g.oath_complete("Timshel", target)


# ── flow ────────────────────────────────────────────────────────────────────

def test_close_is_allowed_immediately(setup):
    state, overlay, mod, closed = setup
    s = mod.on_intercept("Discord")
    assert overlay.opened == [s]
    assert mod.resolve(s.id, "close")["ok"]
    assert closed == ["Discord"]
    assert overlay.closed == 1 and mod.active is None


def test_unlock_waits_for_the_pause(setup):
    state, overlay, mod, closed = setup
    state.guardian_mode = "firm"
    s = mod.on_intercept("Discord")
    assert not mod.resolve(s.id, "unlock")["ok"]
    age(s, 30)
    assert mod.resolve(s.id, "unlock")["ok"]
    assert state.is_unlocked("discord")
    assert state.unlock_count == 1
    assert closed == []


def test_unlocked_app_is_not_intercepted_again(setup):
    state, overlay, mod, _ = setup
    s = mod.on_intercept("Discord")
    age(s, 10)
    mod.resolve(s.id, "unlock")
    assert mod.on_intercept("Discord") is None


def test_unlock_expires(setup):
    state, *_ = setup
    state.grant_unlock("Discord", minutes=1)
    assert state.is_unlocked("Discord")
    assert not state.is_unlocked("Discord", now=time.time() + 61)


def test_oath_needs_the_exact_passage(setup):
    state, overlay, mod, _ = setup
    state.guardian_mode = "oath"
    s = mod.on_intercept("steam")
    assert not mod.resolve(s.id, "unlock", "close enough")["ok"]
    assert mod.resolve(s.id, "unlock", s.entry["text"])["ok"]
    assert state.oath_count == 1


def test_oath_can_always_close_instead(setup):
    state, overlay, mod, closed = setup
    state.guardian_mode = "oath"
    s = mod.on_intercept("steam")
    assert mod.resolve(s.id, "close")["ok"]
    assert closed == ["steam"]


def test_one_overlay_at_a_time_and_stale_ids_rejected(setup):
    state, overlay, mod, _ = setup
    s = mod.on_intercept("Discord")
    assert mod.on_intercept("steam") is None
    assert not mod.resolve("not-the-id", "close")["ok"]
    assert not mod.resolve(s.id, "dismiss")["ok"]  # dismiss is for reminders only


def test_disabled_guardian_does_nothing(setup):
    state, overlay, mod, _ = setup
    state.guardian_enabled = False
    assert mod.on_intercept("Discord") is None
    assert overlay.opened == []


def test_ambient_reminder_timing_and_toggle(setup):
    state, overlay, mod, _ = setup
    state.ambient_reminder_min = 45
    now = time.time()
    assert mod.check_ambient(now + 60) is None
    state.ambient_reminders = False
    assert mod.check_ambient(now + 46 * 60) is None
    state.ambient_reminders = True
    s = mod.check_ambient(now + 46 * 60)
    assert s.kind == "ambient" and s.app is None
    assert not mod.resolve(s.id, "dismiss")["ok"]
    age(s, 10)
    assert mod.resolve(s.id, "dismiss")["ok"]


def test_outcomes_are_recorded(setup, tmp_path):
    state, overlay, mod, _ = setup
    s = mod.on_intercept("Discord")
    mod.resolve(s.id, "close")
    rows = mod.db._conn.execute("SELECT process, action FROM intercepts").fetchall()
    assert rows == [("Discord", "closed")]


def test_overlay_failure_does_not_wedge_guardian(setup):
    state, overlay, mod, _ = setup

    def boom(session):
        raise RuntimeError("no display")

    overlay.open = boom
    assert mod.on_intercept("Discord") is None
    assert mod.active is None


def test_session_payload_for_js(setup):
    state, overlay, mod, _ = setup
    s = mod.on_intercept("Discord")
    js = s.to_js()
    assert js["app"] == "Discord" and js["waitSeconds"] == 10
    assert js["text"] == s.entry["text"]
