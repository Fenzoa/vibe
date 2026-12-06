from vibe.services.analytics import AnalyticsDB


def test_minutes_go_to_one_session_only(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    db.start_session("Focus")  # left open by a crashed run
    current = db.start_session("Focus")
    db.add_minutes(current, 10)
    assert db.weekly_summary() == [{"vibe": "Focus", "minutes": 10.0}]


def test_close_orphans_ends_open_sessions(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    sid = db.start_session("Chill")
    db.add_minutes(sid, 3)
    assert db.close_orphans() == 1
    assert db.close_orphans() == 0
    assert db.weekly_summary() == [{"vibe": "Chill", "minutes": 3.0}]
