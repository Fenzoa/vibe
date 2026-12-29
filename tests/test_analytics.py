import sqlite3
import time
from datetime import date, timedelta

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


def test_an_old_database_gets_the_switches_column(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE activity (minute INTEGER PRIMARY KEY, vibe TEXT NOT NULL, active INTEGER NOT NULL)")
    old.execute("INSERT INTO activity VALUES (60, 'Focus', 50)")
    old.commit(); old.close()
    db = AnalyticsDB(path)
    db.record_activity(120, "Focus", 60, 3)
    assert db.activity_since(0) == [(60, "Focus", 50, -1), (120, "Focus", 60, 3)]
    AnalyticsDB(path).close()      # opening it again changes nothing


def test_day_streak(tmp_path):
    db = AnalyticsDB(tmp_path / "a.db")
    today = date(2026, 12, 29)

    def day(back, minutes):
        d = today - timedelta(days=back)
        ts = time.mktime((d.year, d.month, d.day, 12, 0, 0, 0, 0, -1))
        db._conn.execute("INSERT INTO vibe_sessions(vibe, started, minutes) VALUES('Focus', ?, ?)", (ts, minutes))

    assert db.day_streak(today) == 0
    day(1, 30); day(2, 15); day(2, 15); day(3, 25); day(4, 10); day(5, 60)
    assert db.day_streak(today) == 3       # today hasn't got there yet
    day(0, 25)
    assert db.day_streak(today) == 4
