from pathlib import Path

import pytest

from vibe.platform import restore
from vibe.platform.cinnamon import KEYS, CinnamonDesktop


class FakeGSettings:
    """In-memory gsettings using the values read from the real machine."""

    def __init__(self):
        self.store = {
            "org.cinnamon.desktop.background picture-uri": "'file:///home/u/Pictures/mine.jpg'",
            "org.cinnamon.desktop.background picture-options": "'zoom'",
            "org.cinnamon.desktop.interface gtk-theme": "'Mint-Y-Dark-Orange'",
            "org.cinnamon.theme name": "'Mint-Y-Dark-Orange'",
            "org.x.apps.portal color-scheme": "'prefer-dark'",
            "org.cinnamon.desktop.notifications display-notifications": "true",
            "org.cinnamon panels-autohide": "['1:false', '2:false']",
            "org.cinnamon.settings-daemon.plugins.color night-light-enabled": "false",
            "org.cinnamon.settings-daemon.plugins.color night-light-schedule-mode": "'auto'",
            "org.cinnamon.settings-daemon.plugins.color night-light-temperature": "uint32 2700",
        }
        self.original = dict(self.store)

    def __call__(self, args):
        op, schema, key, *rest = args
        k = f"{schema} {key}"
        if op == "get":
            return self.store[k]
        self.store[k] = rest[0]
        return ""


@pytest.fixture
def gs():
    return FakeGSettings()


@pytest.fixture
def desk(gs):
    return CinnamonDesktop(run=gs, theme_check=lambda name: True)


def test_snapshot_covers_every_key(desk):
    assert set(desk.snapshot()) == {f"{s} {k}" for s, k in KEYS}


def test_mood_changes_then_restore_is_exact(desk, gs):
    snap = desk.snapshot()
    desk.set_wallpaper(Path("/tmp/it's here.jpg"))
    desk.set_dark_mode(False)
    desk.set_accent("Sand")
    desk.set_temperature(3200)
    desk.set_dnd(True)
    desk.set_panel_autohide(True)
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Sand'"
    assert gs.store["org.cinnamon.theme name"] == "'Mint-Y-Sand'"
    assert gs.store["org.x.apps.portal color-scheme"] == "'prefer-light'"
    assert gs.store["org.cinnamon.desktop.notifications display-notifications"] == "false"
    assert gs.store["org.cinnamon panels-autohide"] == "['1:true', '2:true']"
    assert gs.store["org.cinnamon.settings-daemon.plugins.color night-light-temperature"] == "uint32 3200"
    assert gs.store["org.cinnamon.settings-daemon.plugins.color night-light-enabled"] == "true"
    assert gs.store["org.cinnamon.desktop.background picture-uri"] == "'file:///tmp/it%27s%20here.jpg'"

    desk.restore(snap)
    assert gs.store == gs.original


def test_accent_sync_off_keeps_users_accent(desk, gs):
    desk.snapshot()
    desk.set_dark_mode(False)
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Orange'"


def test_missing_theme_is_left_alone(gs):
    desk = CinnamonDesktop(run=gs, theme_check=lambda name: False)
    desk.snapshot()
    desk.set_accent("Purple")
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Dark-Orange'"


def test_neutral_temperature_turns_night_light_off(desk, gs):
    desk.set_temperature(3000)
    desk.set_temperature(6500)
    assert gs.store["org.cinnamon.settings-daemon.plugins.color night-light-enabled"] == "false"


def test_crash_then_next_start_recovers_original(gs):
    first = CinnamonDesktop(run=gs, theme_check=lambda n: True)
    restore.begin(first)
    first.set_wallpaper(Path("/tmp/vibe.jpg"))
    first.set_dnd(True)
    # ...killed here: end() never runs...
    assert restore.restore_file().exists()

    second = CinnamonDesktop(run=gs, theme_check=lambda n: True)
    snap = restore.begin(second)
    assert snap == gs.original  # the new snapshot is the real original
    second.set_accent("Teal")
    restore.end(second, snap)
    assert gs.store == gs.original
    assert not restore.restore_file().exists()


def test_failed_restore_keeps_file(gs):
    desk = CinnamonDesktop(run=gs, theme_check=lambda n: True)
    snap = restore.begin(desk)

    def broken(args):
        raise RuntimeError("dbus gone")

    desk._run = broken
    with pytest.raises(RuntimeError):
        restore.end(desk, snap)
    assert restore.restore_file().exists()
