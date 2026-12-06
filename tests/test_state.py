from vibe import config
from vibe.state import AppState, Vibe


def test_settings_round_trip():
    s = AppState()
    s.current_vibe = Vibe.SLEEP
    s.music_volume = 0.3
    s.blocked_processes = ["Discord"]
    s.guardian_mode = "oath"
    s.save()

    t = AppState()
    t.apply_settings(config.load())
    assert t.current_vibe is Vibe.SLEEP
    assert t.music_volume == 0.3
    assert t.blocked_processes == ["Discord"]
    assert t.guardian_mode == "oath"


def test_bad_values_are_ignored():
    s = AppState()
    s.apply_settings({
        "current_vibe": "Party",
        "music_volume": "loud",
        "guardian_mode": "nuclear",
        "blocked_processes": "Discord",
        "intercept_count": 99,  # not a persisted field
        "muted": True,
    })
    assert s.current_vibe is Vibe.FOCUS
    assert s.music_volume == 0.65
    assert s.guardian_mode == "gentle"
    assert s.blocked_processes == ["Discord", "steam", "heroic", "lutris"]
    assert s.intercept_count == 0
    assert s.muted is True


def test_corrupt_config_file_loads_as_empty():
    config.CONFIG_FILE.write_text("{not json")
    assert config.load() == {}


def test_shutdown_wakes_waiters():
    s = AppState()
    s.shutdown()
    assert s.running is False
    assert s.wait(5) is True
