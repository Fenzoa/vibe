import os
import time

from vibe import config
from vibe.api import VibeAPI
from vibe.services import hooks
from vibe.services.hooks import HooksModule, parse_name
from vibe.state import AppState


def script(folder, name, body, executable=True):
    p = folder / name
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(0o755 if executable else 0o644)
    return p


def make(tmp_path, **kw):
    folder = tmp_path / "hooks"
    folder.mkdir(exist_ok=True)
    state = AppState()
    return state, HooksModule(state, folder=folder, **kw), folder


def test_parse_name():
    assert parse_name("focus-enter") == ("focus", "enter")
    assert parse_name("deep-work-exit.sh") == ("deep-work", "exit")
    assert parse_name("any-enter.py") == ("any", "enter")
    for bad in ("focus-enter.example", "focus-enter.sh.disabled", "README", ".focus-enter",
                "focus-enter~", "focus", "focus-start", "-enter"):
        assert parse_name(bad) is None, bad


def test_first_run_creates_readme_and_disabled_example(tmp_path):
    folder = hooks.ensure_folder(tmp_path / "hooks")
    assert (folder / "README").read_text().startswith("Vibe hooks")
    ex = folder / "focus-enter.example"
    assert ex.exists() and not os.access(ex, os.X_OK)
    (folder / "README").unlink()
    hooks.ensure_folder(folder)                 # an existing folder is left alone
    assert not (folder / "README").exists()


def test_default_folder_follows_config_dir():
    assert hooks.hooks_dir() == config.CONFIG_DIR / "hooks"


def test_change_runs_exit_then_enter_with_env(tmp_path):
    state, mod, folder = make(tmp_path)
    out = tmp_path / "out.txt"
    line = f'echo "$0 $VIBE_EVENT $VIBE_REASON [$VIBE_MOOD] [$VIBE_PREV_MOOD] $VIBE_COLOUR" >> {out}'
    for name in ("focus-exit", "any-exit", "chill-enter.sh", "any-enter", "focus-enter"):
        script(folder, name, line)

    state.current_vibe = "Focus"
    mod.tick()                                    # launch: Focus enter hooks
    state.current_vibe = "Chill"
    mod.tick()
    mod.tick()                                    # no change, nothing runs

    rows = [l.split(" ", 1) for l in out.read_text().splitlines()]
    names = [os.path.basename(r[0]) for r in rows]
    assert names == ["focus-enter", "any-enter", "focus-exit", "any-exit", "chill-enter.sh", "any-enter"]
    focus = state.moods.get("Focus").colour
    chill = state.moods.get("Chill").colour
    assert rows[0][1] == f"enter start [Focus] [] {focus}"
    assert rows[2][1] == f"exit change [Chill] [Focus] {chill}"
    assert rows[4][1] == f"enter change [Chill] [Focus] {chill}"
    assert mod.results["chill-enter.sh"].status == "ok"


def test_quit_runs_exit_hooks_of_the_last_mood(tmp_path):
    state, mod, folder = make(tmp_path)
    out = tmp_path / "out.txt"
    script(folder, "focus-exit", f'echo "$VIBE_REASON [$VIBE_MOOD] [$VIBE_PREV_MOOD]" > {out}')
    state.current_vibe = "Focus"
    mod.tick()
    state.shutdown()
    mod.run()                                     # loop ends at once, then the quit hooks
    assert out.read_text().strip() == "quit [] [Focus]"


def test_non_executable_and_examples_are_skipped(tmp_path, caplog):
    state, mod, folder = make(tmp_path)
    out = tmp_path / "out.txt"
    script(folder, "focus-enter", f"echo ran >> {out}", executable=False)
    script(folder, "any-enter.example", f"echo ran >> {out}")
    state.current_vibe = "Focus"
    with caplog.at_level("WARNING"):
        mod.tick()
    assert not out.exists()
    assert "chmod +x" in caplog.text
    rows = {r["file"]: r for r in mod.describe()}
    assert rows["focus-enter"]["hook"] and not rows["focus-enter"]["executable"]
    assert not rows["any-enter.example"]["hook"]


def test_failure_output_goes_to_log_and_result(tmp_path, caplog):
    state, mod, folder = make(tmp_path)
    script(folder, "any-enter", "echo first; echo 'no such app' >&2; exit 3")
    with caplog.at_level("INFO"):
        mod.tick()
    r = mod.results["any-enter"]
    assert (r.status, r.code, r.output) == ("failed", 3, "no such app")
    assert "any-enter: first" in caplog.text
    assert "exited with 3" in caplog.text


def test_timeout_kills_the_hook_and_its_children(tmp_path):
    state, mod, folder = make(tmp_path, timeout=0.5)
    pidfile = tmp_path / "child.pid"
    script(folder, "any-enter", f"sleep 30 & echo $! > {pidfile}; wait")
    t0 = time.monotonic()
    mod.tick()
    assert time.monotonic() - t0 < 5
    assert mod.results["any-enter"].status == "timeout"
    child = int(pidfile.read_text())
    for _ in range(20):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("child of the timed-out hook still running")


def test_quitting_cuts_a_long_enter_hook_short(tmp_path):
    state, mod, folder = make(tmp_path, timeout=30, quit_budget=0.3)
    script(folder, "any-enter", "sleep 30")
    state.shutdown()                              # quit arrives while it runs
    t0 = time.monotonic()
    mod.tick()
    assert time.monotonic() - t0 < 3
    assert mod.results["any-enter"].status == "timeout"


def test_dry_run_lists_but_does_not_run(tmp_path):
    state, mod, folder = make(tmp_path, dry_run=True)
    out = tmp_path / "out.txt"
    script(folder, "any-enter", f"echo ran > {out}")
    mod.tick()
    assert not out.exists()
    assert mod.results["any-enter"].status == "dry-run"


def test_custom_mood_slug(tmp_path):
    state, mod, folder = make(tmp_path)
    out = tmp_path / "out.txt"
    state.moods.add({"name": "Deep Work", "colour": "#123456"})
    script(folder, "deep-work-enter", f"echo $VIBE_MOOD > {out}")
    state.current_vibe = "Deep Work"
    mod.tick()
    assert out.read_text().strip() == "Deep Work"


def test_api_lists_hooks_without_a_running_service():
    folder = hooks.ensure_folder()
    script(folder, "focus-enter", "true")
    r = VibeAPI(AppState()).list_hooks()
    assert r["ok"] and not r["dryRun"]
    files = {h["file"]: h for h in r["hooks"]}
    assert set(files) == {"focus-enter", "focus-enter.example"}
    assert files["focus-enter"]["executable"] and files["focus-enter"]["last"] is None


def test_enter_hooks_stop_once_their_mood_has_ended(tmp_path):
    import threading

    state, mod, folder = make(tmp_path)
    out = tmp_path / "out.txt"
    state.current_vibe = "Focus"
    mod.tick()
    script(folder, "chill-enter", f"echo chill-enter >> {out}; sleep 1")
    script(folder, "any-enter", f'echo "any-enter $VIBE_MOOD" >> {out}')
    script(folder, "any-exit", f'echo "any-exit $VIBE_PREV_MOOD" >> {out}')
    state.current_vibe = "Chill"
    threading.Timer(0.3, lambda: setattr(state, "current_vibe", "Sleep")).start()
    mod.tick()                                    # Chill: chill-enter runs, any-enter is out of date
    mod.tick()                                    # Chill -> Sleep
    assert out.read_text().splitlines() == [
        "any-exit Focus", "chill-enter", "any-exit Chill", "any-enter Sleep"]
