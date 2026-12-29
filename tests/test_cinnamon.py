from pathlib import Path

import pytest

from vibe.platform import restore
from vibe.platform.cinnamon import BACKLIGHT, KEYS, CinnamonDesktop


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
            "org.cinnamon.desktop.interface icon-theme": "'Mint-Y-Yaru'",
            "org.cinnamon.desktop.interface cursor-theme": "'Bibata-Modern-Classic'",
            "org.cinnamon.desktop.interface text-scaling-factor": "1.0",
            "org.cinnamon.desktop.interface enable-animations": "true",
            "org.cinnamon desktop-effects": "true",
            "org.cinnamon.desktop.sound event-sounds": "false",
            "org.cinnamon.desktop.wm.preferences num-workspaces": "4",
        }
        self.original = dict(self.store)
        self.backlight = 30
        self.coarse = False
        self.writes = []

    def bus(self, args):
        """Stand-in for gdbus calls to Cinnamon's power service."""
        method = args[args.index("--method") + 1]
        if method.endswith("GetPercentage"):
            return f"(uint32 {self.backlight},)"
        want = int(args[-1])
        # like the real hardware: coarse steps, so 19 can come back as 18
        self.backlight = want - (want % 2 if self.coarse else 0)
        return f"(uint32 {self.backlight},)"

    def __call__(self, args):
        op, schema, key, *rest = args
        k = f"{schema} {key}"
        if op == "get":
            return self.store[k]
        self.writes.append(k)
        self.store[k] = rest[0]
        return ""


@pytest.fixture
def gs():
    return FakeGSettings()


def make(gs, **kw):
    kw.setdefault("theme_check", lambda name: True)
    return CinnamonDesktop(run=gs, bus=gs.bus, **kw)


@pytest.fixture
def desk(gs):
    return make(gs)


def test_snapshot_covers_every_key(desk):
    assert set(desk.snapshot()) == {f"{s} {k}" for s, k in KEYS} | {BACKLIGHT}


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
    desk = make(gs, theme_check=lambda name: False)
    desk.snapshot()
    desk.set_accent("Purple")
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Dark-Orange'"


def test_neutral_temperature_turns_night_light_off(desk, gs):
    desk.set_temperature(3000)
    desk.set_temperature(6500)
    assert gs.store["org.cinnamon.settings-daemon.plugins.color night-light-enabled"] == "false"


def test_crash_then_next_start_recovers_original(gs):
    first = make(gs)
    restore.begin(first)
    first.set_wallpaper(Path("/tmp/vibe.jpg"))
    first.set_dnd(True)
    # ...killed here: end() never runs...
    assert restore.restore_file().exists()

    second = make(gs)
    snap = restore.begin(second)
    assert {k: v for k, v in snap.items() if k != BACKLIGHT} == gs.original  # the real original
    second.set_accent("Teal")
    restore.end(second, snap)
    assert gs.store == gs.original
    assert not restore.restore_file().exists()


def test_failed_restore_keeps_file(gs):
    desk = make(gs)
    snap = restore.begin(desk)
    desk.set_dnd(True)

    def broken(args):
        raise RuntimeError("dbus gone")

    desk._run = broken
    with pytest.raises(RuntimeError):
        restore.end(desk, snap)
    assert restore.restore_file().exists()


# ── stage 2: more theming per mood ───────────────────────────────────────────

def test_extras_apply_and_restore(desk, gs):
    snap = desk.snapshot()
    desk.set_icon_theme("Papirus")
    desk.set_cursor_theme("DMZ-White")
    desk.set_text_scale(1.25)
    desk.set_animations(False)
    desk.set_event_sounds(True)
    assert gs.store["org.cinnamon.desktop.interface icon-theme"] == "'Papirus'"
    assert gs.store["org.cinnamon.desktop.interface text-scaling-factor"] == "1.25"
    assert gs.store["org.cinnamon desktop-effects"] == "false"
    assert gs.store["org.cinnamon.desktop.interface enable-animations"] == "false"
    assert gs.store["org.cinnamon.desktop.sound event-sounds"] == "true"
    desk.restore(snap)
    assert gs.store == gs.original


def test_yours_puts_back_only_what_vibe_changed(desk, gs):
    desk.snapshot()
    desk.set_icon_theme(None)            # never changed: nothing written
    assert gs.writes == []
    desk.set_icon_theme("Papirus")
    desk.set_icon_theme(None)            # next mood keeps yours
    assert gs.store["org.cinnamon.desktop.interface icon-theme"] == "'Mint-Y-Yaru'"


def test_restore_leaves_keys_vibe_never_touched(desk, gs):
    snap = desk.snapshot()
    desk.set_dnd(True)
    gs.store["org.cinnamon.desktop.interface cursor-theme"] = "'Changed-By-Hand'"
    desk.restore(snap)
    assert gs.store["org.cinnamon.desktop.interface cursor-theme"] == "'Changed-By-Hand'"
    assert gs.store["org.cinnamon.desktop.notifications display-notifications"] == "true"


def test_mint_l_family_and_shell_theme(gs):
    gs.store["org.cinnamon.desktop.interface gtk-theme"] = "'Mint-Y-Dark-Orange'"
    desk = make(gs, shell_check=lambda name: "Darker" not in name)
    snap = desk.snapshot()
    desk.set_theme_family("Mint-L")
    desk.set_accent("Brown")
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-L-Dark-Brown'"
    assert gs.store["org.cinnamon.theme name"] == "'Mint-L-Dark-Brown'"
    desk.set_theme_family(None)          # back to the user's own family
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Dark-Brown'"
    desk.restore(snap)
    assert gs.store == gs.original


def test_users_mint_l_theme_is_recognised(gs):
    gs.store["org.cinnamon.desktop.interface gtk-theme"] = "'Mint-L-Darker-Teal'"
    gs.store["org.cinnamon.theme name"] = "'Mint-L-Dark-Teal'"
    desk = make(gs, shell_check=lambda name: "Darker" not in name)
    desk.snapshot()
    desk.set_accent("Red")
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-L-Dark-Red'"


def test_brightness_dims_relative_and_restores(desk, gs):
    snap = desk.snapshot()
    desk.set_brightness(0.6)
    assert gs.backlight == 18
    desk.set_brightness(0.5)
    assert gs.backlight == 15
    desk.set_brightness(None)
    assert gs.backlight == 30
    desk.set_brightness(0.5)
    desk.restore(snap)
    assert gs.backlight == 30


def test_brightness_never_goes_dark(gs):
    gs.backlight = 6
    desk = make(gs)
    desk.snapshot()
    desk.set_brightness(0.5)
    assert gs.backlight == 5


def test_hand_change_wins_over_restore(desk, gs):
    snap = desk.snapshot()
    desk.set_brightness(0.5)
    gs.backlight = 80                    # user turned it up
    desk.restore(snap)
    assert gs.backlight == 80
    desk.set_brightness(0.5)
    gs.backlight = 60
    desk.set_brightness(0.5)             # next dim starts from the new level
    assert gs.backlight == 30


def test_untouched_brightness_is_not_restored(desk, gs):
    snap = desk.snapshot()
    gs.backlight = 70
    desk.restore(snap)
    assert gs.backlight == 70


def test_crash_recovery_restores_brightness(gs):
    first = make(gs)
    restore.begin(first)
    first.set_brightness(0.5)
    assert gs.backlight == 15
    second = make(gs)
    restore.begin(second)
    assert gs.backlight == 30


def test_no_backlight_means_no_dimming(gs):
    def no_power(args):
        raise RuntimeError("no such interface")
    desk = CinnamonDesktop(run=gs, theme_check=lambda n: True, bus=no_power)
    snap = desk.snapshot()
    assert BACKLIGHT not in snap
    desk.set_brightness(0.5)             # logs, no error


def test_coarse_backlight_steps_still_restore(gs):
    """Live test 2026-12-07: asked 19%, got 18%, and quit left it at 18%."""
    gs.backlight, gs.coarse = 31, True
    desk = make(gs)
    snap = desk.snapshot()
    desk.set_brightness(0.6)
    assert gs.backlight == 18
    desk.restore(snap)
    assert gs.backlight == 30            # 31 itself is not a step here
    gs.backlight = 40
    desk.set_brightness(0.6)
    gs.backlight = 26                    # a real hand change is still respected
    desk.restore(snap)
    assert gs.backlight == 26


def test_added_workspace_is_restored(desk, gs):
    snap = desk.snapshot()
    desk.set_workspace_count(5)
    assert gs.store["org.cinnamon.desktop.wm.preferences num-workspaces"] == "5"
    desk.set_workspace_count(None)
    assert gs.store["org.cinnamon.desktop.wm.preferences num-workspaces"] == "4"
    desk.set_workspace_count(5)
    desk.restore(snap)
    assert gs.store == gs.original


def test_batch_writes_the_theme_once(desk, gs):
    desk.snapshot()
    desk.set_dark_mode(True)
    gs.writes.clear()
    with desk.batch():
        desk.set_dark_mode(False)
        desk.set_accent("Sand")
    assert gs.writes.count("org.cinnamon.desktop.interface gtk-theme") == 1
    assert gs.store["org.cinnamon.desktop.interface gtk-theme"] == "'Mint-Y-Sand'"
    gs.writes.clear()
    desk.set_accent("Sand")  # same theme again: no reload
    assert "org.cinnamon.desktop.interface gtk-theme" not in gs.writes
