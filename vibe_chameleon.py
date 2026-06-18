from __future__ import annotations

import ctypes
import logging
import subprocess
import time
import winreg
from pathlib import Path
from typing import Any

log = logging.getLogger("vibe.chameleon")

try:
    from PIL import Image          # noqa: F401 (optional future use)
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

# Win32 constants
SPI_SETDESKWALLPAPER = 0x0014
SPIF_UPDATEINIFILE   = 0x0001
SPIF_SENDCHANGE      = 0x0002

REG_PERSONALISE = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
REG_DWM         = r"SOFTWARE\Microsoft\Windows\DWM"
REG_EXPLORER    = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Advanced"

LIVELY_EXE  = Path(r"C:\Program Files\Lively Wallpaper\Lively.exe")
ASSET_DIR   = Path(__file__).parent / "assets"
WP_DIR      = ASSET_DIR / "wallpapers"
LIVELY_DIR  = ASSET_DIR / "lively"

VIBE_CONFIG: dict[str, dict[str, Any]] = {
    "Focus":  {"accent": (167, 139, 250), "dark": True,  "temp": 4200, "wp": "rainylibrary.jpg",  "lively": "focus.html"},
    "Chill":  {"accent": ( 96, 165, 250), "dark": True,  "temp": 5000, "wp": "oceanhorizon.jpg",  "lively": "chill.html"},
    "Happy":  {"accent": (251, 191,  36), "dark": False, "temp": 5800, "wp": "goldenhour.jpg",    "lively": "happy.html"},
    "Stress": {"accent": (248, 113, 113), "dark": True,  "temp": 3200, "wp": "amberember.jpg",    "lively": "stress.html"},
    "Sleep":  {"accent": ( 52, 211, 153), "dark": True,  "temp": 2700, "wp": "movinggalaxy.jpg",  "lively": "sleep.html"},
}
POLL_INTERVAL = 1.0


# ── Colour temperature ─────────────────────────────────────────────────────────
def _kelvin_to_rgb(kelvin: int) -> tuple[float, float, float]:
    t = max(1000, min(40_000, kelvin)) / 100.0
    r = (1.0 if t <= 66
         else max(0.0, min(1.0, 329.698727446 * ((t - 60) ** -0.1332047592) / 255.0)))
    if t <= 66:
        g = max(0.0, min(1.0, (99.4708025861 * (t ** 0.4208067167) - 161.1195681661) / 255.0))
    else:
        g = max(0.0, min(1.0, 288.1221695283 * ((t - 60) ** -0.0755148492) / 255.0))
    b = (1.0 if t >= 66
         else (0.0 if t <= 19
               else max(0.0, min(1.0, (138.5177312231 * ((t - 10) ** 0.3944045083) - 305.0447927307) / 255.0))))
    return r, g, b


def apply_colour_temperature(kelvin: int) -> bool:
    r, g, b = _kelvin_to_rgb(kelvin)
    Ramp256 = ctypes.c_ushort * 256
    rr = Ramp256(*(int(i * 257 * r) for i in range(256)))
    gr = Ramp256(*(int(i * 257 * g) for i in range(256)))
    br = Ramp256(*(int(i * 257 * b) for i in range(256)))

    class GammaRamp(ctypes.Structure):
        _fields_ = [("red", Ramp256), ("green", Ramp256), ("blue", Ramp256)]

    ramp  = GammaRamp(red=rr, green=gr, blue=br)
    user  = ctypes.windll.user32   # type: ignore[attr-defined]
    gdi   = ctypes.windll.gdi32    # type: ignore[attr-defined]
    hdc   = user.GetDC(None)
    if not hdc:
        return False
    ok = gdi.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
    user.ReleaseDC(None, hdc)
    return bool(ok)


def reset_colour_temperature() -> None:
    apply_colour_temperature(6500)


# ── Windows theme / accent ─────────────────────────────────────────────────────
def set_windows_theme(dark: bool) -> None:
    val = 0 if dark else 1
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, REG_PERSONALISE, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.SetValueEx(k, "AppsUseLightTheme",   0, winreg.REG_DWORD, val)
            winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, val)
    except OSError as e:
        log.error("Theme switch failed: %s", e)


def set_accent_colour(r: int, g: int, b: int) -> None:
    abgr = (0xFF << 24) | (b << 16) | (g << 8) | r
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, REG_DWM, 0, winreg.KEY_SET_VALUE
        ) as k:
            for name in ("AccentColor", "ColorizationColor", "AccentColorMenu"):
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, abgr)
        # Notify shell
        ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
            0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 5000, None
        )
    except OSError as e:
        log.error("Accent colour failed: %s", e)


# ── Wallpaper ──────────────────────────────────────────────────────────────────
def set_static_wallpaper(path: Path) -> bool:
    if not path.exists():
        log.warning("Wallpaper not found: %s", path)
        return False
    return bool(
        ctypes.windll.user32.SystemParametersInfoW(  # type: ignore[attr-defined]
            SPI_SETDESKWALLPAPER, 0, str(path.resolve()),
            SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
        )
    )


def set_lively_wallpaper(lf: Path) -> bool:
    if not LIVELY_EXE.exists() or not lf.exists():
        return False
    try:
        subprocess.Popen(
            [str(LIVELY_EXE), "setwp", "--file", str(lf)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception as e:
        log.error("Lively Wallpaper error: %s", e)
        return False


def apply_wallpaper(vibe: str) -> None:
    cfg = VIBE_CONFIG.get(vibe, {})
    lively = LIVELY_DIR / cfg.get("lively", "")
    static = WP_DIR    / cfg.get("wp",     "")
    if not set_lively_wallpaper(lively):
        set_static_wallpaper(static)


# ── Taskbar transparency ───────────────────────────────────────────────────────
def set_taskbar_transparency(enable: bool) -> None:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, REG_EXPLORER, 0, winreg.KEY_SET_VALUE
        ) as k:
            v = 1 if enable else 0
            winreg.SetValueEx(k, "TaskbarAcrylicOpacity",        0, winreg.REG_DWORD, v)
            winreg.SetValueEx(k, "UseOLEDTaskbarTransparency",   0, winreg.REG_DWORD, v)
    except OSError as e:
        log.debug("Taskbar transparency failed: %s", e)


# ── Chameleon Module ───────────────────────────────────────────────────────────
class ChameleonModule:
    def __init__(self, state: Any) -> None:
        self.state      = state
        self.last_vibe: str | None = None
        self.last_temp: int | None = None

    def run(self) -> None:
        log.info("ChameleonModule started.")
        vibe = self._vibe_str()
        self._apply(vibe)
        while self.state.running:
            cv = self._vibe_str()
            ct = self.state.screen_temp_k
            if cv != self.last_vibe:
                self._apply(cv)
            elif ct != self.last_temp:
                apply_colour_temperature(ct)
                self.last_temp = ct
            time.sleep(POLL_INTERVAL)
        reset_colour_temperature()
        log.info("ChameleonModule stopped.")

    def _vibe_str(self) -> str:
        v = self.state.current_vibe
        return v.value if hasattr(v, "value") else str(v)

    def _apply(self, vibe: str) -> None:
        cfg = VIBE_CONFIG.get(vibe)
        if cfg is None:
            log.warning("No config for vibe: %s", vibe)
            return
        set_windows_theme(cfg["dark"])
        with self.state.lock:
            self.state.dark_mode = cfg["dark"]
        if self.state.accent_sync:
            set_accent_colour(*cfg["accent"])
        apply_colour_temperature(cfg["temp"])
        with self.state.lock:
            self.state.screen_temp_k = cfg["temp"]
        self.last_temp = cfg["temp"]
        apply_wallpaper(vibe)
        set_taskbar_transparency(self.state.taskbar_blur)
        self.last_vibe = vibe
        log.info(
            "Chameleon applied — vibe=%s  dark=%s  temp=%dK",
            vibe, cfg["dark"], cfg["temp"],
        )