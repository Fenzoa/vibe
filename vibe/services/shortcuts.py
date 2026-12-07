"""Global shortcuts as Cinnamon custom keybindings.

With shortcuts on, Vibe adds entries named vibe-mood-1 … vibe-mood-8,
vibe-pause and vibe-show to org.cinnamon.desktop.keybindings custom-list.
Each runs `vibe.sh --mood NAME` (or --pause / --show), which starts Vibe
or hands the request to the running one over D-Bus.

They stay after Vibe quits on purpose: they also start it. The Setup
toggle and `install.sh --uninstall` remove them. The user's own entries
(custom0, custom1 …) are never changed.
"""
from __future__ import annotations

import ast
import logging
import re
import shlex
import subprocess
from typing import Any, Callable, Optional

from .. import config

log = logging.getLogger("vibe.shortcuts")

KEYBINDINGS = "org.cinnamon.desktop.keybindings"
CUSTOM = "org.cinnamon.desktop.keybindings.custom-keybinding"
CUSTOM_PATH = "/org/cinnamon/desktop/keybindings/custom-keybindings/{}/"
# Schemas whose keys are all keybindings, searched for clashes.
BINDING_SCHEMAS = [
    KEYBINDINGS,          # magnifier, looking glass … (custom-list is skipped)
    "org.cinnamon.desktop.keybindings.wm",
    "org.cinnamon.desktop.keybindings.media-keys",
    "org.cinnamon.muffin.keybindings",
]
OURS = "vibe-"
MAX_MOODS = 8

PREFIXES: dict[str, tuple[str, str]] = {
    # id: (accelerator modifiers, label)
    "ctrl-alt": ("<Control><Alt>", "Ctrl+Alt"),
    "super-alt": ("<Super><Alt>", "Super+Alt"),
    "super-shift": ("<Super><Shift>", "Super+Shift"),
}
DEFAULT_PREFIX = "ctrl-alt"

Runner = Callable[[list[str]], str]


def run_gsettings(args: list[str]) -> str:
    res = subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=5)
    if res.returncode != 0:
        raise RuntimeError(f"gsettings {' '.join(args)}: {res.stderr.strip()}")
    return res.stdout.strip()


def dry_runner(args: list[str]) -> str:
    """Reads the real settings, only logs writes (for --dry-run)."""
    if args and args[0] in ("set", "reset"):
        log.info("[dry-run] gsettings %s", " ".join(args))
        return ""
    return run_gsettings(args)


def parse_list(text: str) -> list[str]:
    text = text.strip()
    if text.startswith("@as"):
        text = text[3:].strip()
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return []
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else []


def gv_list(items: list[str]) -> str:
    return "[" + ", ".join("'" + i.replace("\\", "\\\\").replace("'", "\\'") + "'" for i in items) + "]"


# ── accelerators ──────────────────────────────────────────────────────────────

MOD_ALIASES = {"primary": "control", "ctrl": "control", "control": "control", "alt": "alt",
               "mod1": "alt", "super": "super", "mod4": "super", "shift": "shift", "meta": "super"}
# A bare modifier key used as the key of a binding ("<Super>Alt_L").
MOD_KEYS = {"alt_l": "alt", "alt_r": "alt", "super_l": "super", "super_r": "super",
            "control_l": "control", "control_r": "control", "shift_l": "shift", "shift_r": "shift"}


def parse_accel(accel: str) -> tuple[frozenset[str], str]:
    mods = frozenset(MOD_ALIASES.get(m.lower(), m.lower()) for m in re.findall(r"<([^>]+)>", accel))
    key = re.sub(r"<[^>]+>", "", accel).strip().lower()
    return mods, key


def clashes(ours: str, theirs: str) -> bool:
    """True if pressing `ours` would also trigger `theirs`."""
    om, ok = parse_accel(ours)
    tm, tk = parse_accel(theirs)
    if not tk:
        return False
    if (om, ok) == (tm, tk):
        return True
    # "<Super>Alt_L" fires as soon as Super and Alt are both down, before our key.
    if tk in MOD_KEYS:
        return tm | {MOD_KEYS[tk]} <= om
    return False


# ── the shortcuts Vibe wants ─────────────────────────────────────────────────

def wanted(mood_names: list[str], prefix: str = DEFAULT_PREFIX,
           launcher: Optional[str] = None) -> list[dict[str, str]]:
    mods, label = PREFIXES.get(prefix, PREFIXES[DEFAULT_PREFIX])
    launcher = launcher or str(config.REPO_DIR / "vibe.sh")
    run = shlex.quote(launcher)
    out = []
    for i, name in enumerate(mood_names[:MAX_MOODS], start=1):
        out.append({"id": f"vibe-mood-{i}", "name": f"Vibe: {name}",
                    "command": f"{run} --mood {shlex.quote(name)}",
                    "binding": f"{mods}{i}", "label": f"{label}+{i}", "what": name})
    out.append({"id": "vibe-pause", "name": "Vibe: pause or resume", "command": f"{run} --pause",
                "binding": f"{mods}0", "label": f"{label}+0", "what": "Pause / resume"})
    out.append({"id": "vibe-show", "name": "Vibe: show window", "command": f"{run} --show",
                "binding": f"{mods}v", "label": f"{label}+V", "what": "Show Vibe"})
    return out


class Shortcuts:
    def __init__(self, runner: Runner = run_gsettings) -> None:
        self.run = runner

    def _custom(self, cid: str) -> str:
        return f"{CUSTOM}:{CUSTOM_PATH.format(cid)}"

    def custom_list(self) -> list[str]:
        return parse_list(self.run(["get", KEYBINDINGS, "custom-list"]))

    def installed(self) -> list[str]:
        return [c for c in self.custom_list() if c.startswith(OURS)]

    def existing_bindings(self) -> list[dict[str, str]]:
        """Every keybinding on the desktop that isn't Vibe's: {name, accel}."""
        found: list[dict[str, str]] = []
        for schema in BINDING_SCHEMAS:
            try:
                text = self.run(["list-recursively", schema])
            except RuntimeError:
                continue
            for line in text.splitlines():
                parts = line.split(" ", 2)
                if len(parts) == 3 and parts[1] != "custom-list":
                    for accel in parse_list(parts[2]):
                        found.append({"name": parts[1], "accel": accel})
        for cid in self.custom_list():
            if cid.startswith(OURS):
                continue
            try:
                name = parse_list("[" + self.run(["get", self._custom(cid), "name"]) + "]")
                for accel in parse_list(self.run(["get", self._custom(cid), "binding"])):
                    found.append({"name": (name[0] if name else cid), "accel": accel})
            except RuntimeError:
                continue
        return found

    def conflicts(self, want: list[dict[str, str]]) -> list[dict[str, str]]:
        existing = self.existing_bindings()
        out, seen = [], set()
        for w in want:
            for e in existing:
                if clashes(w["binding"], e["accel"]) and (w["label"], e["name"]) not in seen:
                    seen.add((w["label"], e["name"]))
                    out.append({"label": w["label"], "what": w["what"], "theirs": e["name"], "accel": e["accel"]})
        return out

    def install(self, want: list[dict[str, str]]) -> None:
        """Write Vibe's entries, replacing older ones, keeping everything else."""
        current = self.custom_list()
        keep = [c for c in current if not c.startswith(OURS)]
        new_ids = [w["id"] for w in want]
        for old in current:
            if old.startswith(OURS) and old not in new_ids:
                self._reset(old)
        # entries first, then the list, so Cinnamon never sees a half-made one
        for w in want:
            path = self._custom(w["id"])
            self.run(["set", path, "name", gv_list([w["name"]])[1:-1]])
            self.run(["set", path, "command", gv_list([w["command"]])[1:-1]])
            self.run(["set", path, "binding", gv_list([w["binding"]])])
        self.run(["set", KEYBINDINGS, "custom-list", gv_list(keep + new_ids)])
        log.info("Shortcuts on: %s", ", ".join(f"{w['label']} {w['what']}" for w in want))

    def remove(self) -> int:
        current = self.custom_list()
        ours = [c for c in current if c.startswith(OURS)]
        if not ours:
            return 0
        self.run(["set", KEYBINDINGS, "custom-list", gv_list([c for c in current if not c.startswith(OURS)])])
        for cid in ours:
            self._reset(cid)
        log.info("Shortcuts removed (%d).", len(ours))
        return len(ours)

    def _reset(self, cid: str) -> None:
        for key in ("name", "command", "binding"):
            try:
                self.run(["reset", self._custom(cid), key])
            except RuntimeError:
                pass


def sync(state: Any, shortcuts: Shortcuts) -> dict[str, Any]:
    """Make the desktop match the setting, then describe it."""
    want = wanted(state.moods.names(), state.shortcuts_prefix)
    try:
        if state.shortcuts_enabled:
            shortcuts.install(want)
        else:
            shortcuts.remove()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        log.warning("Shortcuts: %s", e)
        return {"ok": False, "error": str(e)}
    return describe(state, shortcuts)


def describe(state: Any, shortcuts: Shortcuts) -> dict[str, Any]:
    """What the Setup tab shows: the keys, and anything they clash with."""
    want = wanted(state.moods.names(), state.shortcuts_prefix)
    try:
        conflicts = shortcuts.conflicts(want)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        log.warning("Shortcuts: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True, "enabled": state.shortcuts_enabled, "prefix": state.shortcuts_prefix,
            "prefixes": [{"id": k, "label": v[1]} for k, v in PREFIXES.items()],
            "keys": [{"label": w["label"], "what": w["what"]} for w in want],
            "conflicts": conflicts}
