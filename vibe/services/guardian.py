import queue
import random
import logging
import threading
import time
from typing import Optional, List, Tuple

import tkinter as tk

log = logging.getLogger("vibe.guardian")

try:
    from PIL import Image, ImageFilter, ImageTk  # noqa: F401
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

# ── Literary Corpus ───────────────────────────────────────────────────────────

LITERARY_CORPUS = [
    {
        "book": "East of Eden",
        "author": "John Steinbeck",
        "short_quote": "And now that you don't have to be perfect, you can be good.",
        "attribution": "Chapter 24, on the nature of timshel",
        "oath_passage": (
            "And now that you don't have to be perfect, you can be good. "
            "The choice is yours, and it always has been. Timshel — thou mayest. "
            "This is the greatest gift, the weight and the responsibility of freedom."
        ),
    },
    {
        "book": "Jane Eyre",
        "author": "Charlotte Bronte",
        "short_quote": "I am no bird and no net ensnares me — I am a free human being with an independent will.",
        "attribution": "Jane to Mr. Rochester, Chapter 23",
        "oath_passage": (
            "I am no bird and no net ensnares me. I am a free human being with an "
            "independent will, which I now exert to leave you. My soul is more important "
            "than this moment of distraction or fleeting pleasure."
        ),
    },
    {
        "book": "Crime and Punishment",
        "author": "Fyodor Dostoevsky",
        "short_quote": "Pain and suffering are always inevitable for a large intelligence and a deep heart.",
        "attribution": "Raskolnikov, Part II",
        "oath_passage": (
            "Pain and suffering are always inevitable for a large intelligence and a deep "
            "heart. This moment of discomfort — of choosing focus over fleeting pleasure — "
            "is the very fire that forges character and will."
        ),
    },
    {
        "book": "Meditations",
        "author": "Marcus Aurelius",
        "short_quote": "You have power over your mind, not outside events. Realize this, and you will find strength.",
        "attribution": "Book VI, on discipline",
        "oath_passage": (
            "You have power over your mind, not outside events. Realize this, and you will "
            "find strength. Waste no more time arguing about what a good person should be. "
            "Be one. Begin now, with this single choice."
        ),
    },
    {
        "book": "Man's Search for Meaning",
        "author": "Viktor Frankl",
        "short_quote": "Between stimulus and response there is a space. In that space is our power to choose.",
        "attribution": "Part One: Experiences in a Concentration Camp",
        "oath_passage": (
            "Between stimulus and response there is a space. In that space is our power to "
            "choose our response. In our response lies our growth and our freedom. This "
            "moment, right now, is that space. Choose with intention."
        ),
    },
    {
        "book": "Atomic Habits",
        "author": "James Clear",
        "short_quote": "You do not rise to the level of your goals. You fall to the level of your systems.",
        "attribution": "Chapter 3: How to Build Better Habits",
        "oath_passage": (
            "You do not rise to the level of your goals. You fall to the level of your systems. "
            "Every action you take is a vote for the type of person you wish to become. "
            "This moment is a vote. Cast it wisely and with full awareness."
        ),
    },
]

OVERLAY_BG      = "#09090d"
OVERLAY_FG      = "#e8e6f0"
OVERLAY_MUTED   = "#6b6880"
OVERLAY_ACCENT  = "#c4a96e"
OVERLAY_DANGER  = "#f87171"
OVERLAY_SUCCESS = "#4ade80"

GENTLE_DISMISS_S = 10
FIRM_LOCKOUT_S   = 30

# ── Small helpers ─────────────────────────────────────────────────────────────

def pick_entry(selected_books: List[str]) -> dict:
    pool = [
        e for e in LITERARY_CORPUS
        if any(b.lower() in e["book"].lower() for b in selected_books)
    ]
    return random.choice(pool if pool else LITERARY_CORPUS)


# Typographic characters a keyboard can't easily produce, mapped one-to-one
# to what people actually type. One-to-one keeps character positions aligned.
_TYPE_EQUIV = str.maketrans({
    "\u2014": "-",  # em dash
    "\u2013": "-",  # en dash
    "\u2018": "'", "\u2019": "'",
    "\u201c": '"', "\u201d": '"',
    "\u2026": ".",  # ellipsis
})


def _norm(s: str) -> str:
    return s.translate(_TYPE_EQUIV)


def oath_diff(typed: str, target: str) -> List[Tuple[str, bool]]:
    t_typed, t_target = _norm(typed), _norm(target)
    result: List[Tuple[str, bool]] = []
    for i, ch in enumerate(typed):
        ok = i < len(t_target) and t_typed[i] == t_target[i]
        result.append((ch, ok))
    return result


def oath_complete(typed: str, target: str) -> bool:
    return _norm(typed) == _norm(target)


# ── Overlay Window ────────────────────────────────────────────────────────────

class OverlayWindow:
    def __init__(self, root: tk.Tk, entry: dict, app_name: str,
                 mode: str, on_dismiss, state) -> None:
        self.root       = root
        self.entry      = entry
        self.app_name   = app_name
        self.mode       = mode
        self.on_dismiss = on_dismiss
        self.state      = state

        self.dismissed = False

        self.typed_var     = tk.StringVar()
        self.countdown_var = tk.StringVar()
        self.words_var     = tk.StringVar(value="0 / 50 words")
        self.status_var    = tk.StringVar(value="")
        self.unlock_btn: Optional[tk.Button] = None

        self.canvas: Optional[tk.Canvas]  = None
        self.progress_rect: Optional[int] = None

        self._build()

    def _build(self) -> None:
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-topmost", True)
        self.win.overrideredirect(True)
        self.win.configure(bg=OVERLAY_BG)

        if self.mode in ("firm", "oath"):
            self.win.protocol("WM_DELETE_WINDOW", lambda: None)

        self._build_header()
        self._build_quote()

        if self.mode == "oath":
            self._build_oath()

        self._build_footer()

        self.win.deiconify()
        self.win.focus_force()
        self.win.grab_set()

        if self.mode == "gentle":
            self.win.after(GENTLE_DISMISS_S * 1000, self._enable_dismiss)
        elif self.mode == "firm":
            self._start_firm_countdown()

    def _build_header(self) -> None:
        frame = tk.Frame(self.win, bg=OVERLAY_BG, pady=40)
        frame.pack(fill=tk.X)

        tk.Label(
            frame,
            text="VIBE",
            bg=OVERLAY_BG,
            fg=OVERLAY_ACCENT,
            font=("Segoe UI", 11, "bold"),
        ).pack(side=tk.LEFT, padx=48)

        badge = tk.Frame(
            frame,
            bg="#1a0808",
            highlightbackground=OVERLAY_DANGER,
            highlightthickness=1,
        )
        badge.place(relx=0.5, rely=0.5, anchor=tk.CENTER)

        tk.Label(
            badge,
            text=self.app_name,
            bg="#1a0808",
            fg=OVERLAY_DANGER,
            font=("Consolas", 11),
            padx=14,
            pady=6,
        ).pack()

        tk.Label(
            self.win,
            text="You were about to open a distraction.",
            bg=OVERLAY_BG,
            fg=OVERLAY_MUTED,
            font=("Segoe UI", 10),
        ).pack(pady=(0, 6))

    def _build_quote(self) -> None:
        frame = tk.Frame(self.win, bg=OVERLAY_BG)
        frame.pack(expand=True, fill=tk.BOTH, padx=200)

        tk.Label(
            frame,
            text=f"{self.entry['book'].upper()} — {self.entry['author'].upper()}",
            bg=OVERLAY_BG,
            fg=OVERLAY_ACCENT,
            font=("Consolas", 10),
        ).pack(anchor=tk.W)

        tk.Frame(frame, bg=OVERLAY_ACCENT, height=1).pack(fill=tk.X, pady=(6, 18))

        tk.Label(
            frame,
            text=f'"{self.entry["short_quote"]}"',
            bg=OVERLAY_BG,
            fg=OVERLAY_FG,
            font=("Georgia", 16, "italic"),
            wraplength=820,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 14))

        tk.Label(
            frame,
            text=f"— {self.entry['attribution']}",
            bg=OVERLAY_BG,
            fg=OVERLAY_MUTED,
            font=("Segoe UI", 10),
        ).pack(anchor=tk.W)

    def _build_oath(self) -> None:
        frame = tk.Frame(self.win, bg="#111118", pady=22)
        frame.pack(fill=tk.X, padx=200)

        tk.Label(
            frame,
            text="THE OATH — type this passage to unlock",
            bg="#111118",
            fg=OVERLAY_MUTED,
            font=("Consolas", 9),
        ).pack(anchor=tk.W, padx=20, pady=(0, 10))

        self.oath_text_widget = tk.Text(
            frame,
            height=4,
            wrap=tk.WORD,
            bg="#0d0e12",
            fg=OVERLAY_MUTED,
            font=("Georgia", 12, "italic"),
            relief=tk.FLAT,
            bd=0,
            padx=16,
            pady=12,
            state=tk.DISABLED,
            cursor="arrow",
            highlightthickness=1,
            highlightbackground="#2a2a38",
        )
        self.oath_text_widget.pack(fill=tk.X, padx=20)
        self._render_oath_target("")

        self.typed_var.trace_add("write", self._on_oath_type)

        entry_widget = tk.Entry(
            frame,
            textvariable=self.typed_var,
            bg="#18181f",
            fg=OVERLAY_FG,
            font=("Consolas", 11),
            relief=tk.FLAT,
            bd=0,
            insertbackground=OVERLAY_ACCENT,
            highlightthickness=1,
            highlightbackground="#2a2a38",
        )
        entry_widget.pack(fill=tk.X, padx=20, pady=(10, 0), ipady=10, ipadx=10)
        entry_widget.focus_set()

        progress_frame = tk.Frame(frame, bg="#111118")
        progress_frame.pack(fill=tk.X, padx=20, pady=(8, 0))

        self.canvas = tk.Canvas(
            progress_frame, height=4, bg="#1c1e27", highlightthickness=0
        )
        self.canvas.pack(fill=tk.X)
        self.progress_rect = self.canvas.create_rectangle(
            0, 0, 0, 4, fill=OVERLAY_ACCENT, outline=""
        )

        meta = tk.Frame(frame, bg="#111118")
        meta.pack(fill=tk.X, padx=20, pady=(4, 0))

        tk.Label(
            meta,
            textvariable=self.words_var,
            bg="#111118",
            fg=OVERLAY_MUTED,
            font=("Segoe UI", 10),
        ).pack(side=tk.LEFT)

        tk.Label(
            meta,
            textvariable=self.status_var,
            bg="#111118",
            fg=OVERLAY_MUTED,
            font=("Segoe UI", 10),
        ).pack(side=tk.RIGHT)

        self.unlock_btn = tk.Button(
            frame,
            text="Type the full passage to unlock",
            bg="#111118",
            fg=OVERLAY_MUTED,
            font=("Segoe UI", 11),
            relief=tk.FLAT,
            bd=0,
            padx=20,
            pady=10,
            state=tk.DISABLED,
            cursor="arrow",
            command=self._do_unlock,
        )
        self.unlock_btn.pack(pady=(12, 4), padx=20, fill=tk.X)

    def _build_footer(self) -> None:
        frame = tk.Frame(self.win, bg=OVERLAY_BG, pady=28)
        frame.pack(fill=tk.X, side=tk.BOTTOM)

        if self.mode == "gentle":
            self.countdown_var.set(f"Reflect for {GENTLE_DISMISS_S} seconds...")
        elif self.mode == "firm":
            self.countdown_var.set(f"Mandatory pause: {FIRM_LOCKOUT_S}s")
        else:
            self.countdown_var.set("Complete the oath, or close the distraction.")

        self.dismiss_label = tk.Label(
            frame,
            textvariable=self.countdown_var,
            bg=OVERLAY_BG,
            fg=OVERLAY_MUTED,
            font=("Segoe UI", 10),
            cursor="arrow",
        )
        self.dismiss_label.pack(side=tk.LEFT, padx=56)

        tk.Label(
            frame,
            text="vibe — literary guardian",
            bg=OVERLAY_BG,
            fg="#3a3850",
            font=("Consolas", 9),
        ).pack(side=tk.RIGHT, padx=56)

    def _render_oath_target(self, typed: str) -> None:
        target = self.entry["oath_passage"]
        w = self.oath_text_widget
        w.configure(state=tk.NORMAL)
        w.delete("1.0", tk.END)

        w.tag_configure("correct",   foreground=OVERLAY_FG)
        w.tag_configure("incorrect", foreground=OVERLAY_DANGER, underline=True)
        w.tag_configure("pending",   foreground=OVERLAY_MUTED)

        for ch, ok in oath_diff(typed, target):
            w.insert(tk.END, ch, "correct" if ok else "incorrect")

        w.insert(tk.END, target[len(typed):], "pending")
        w.configure(state=tk.DISABLED)

    def _on_oath_type(self, *_args) -> None:
        typed  = self.typed_var.get()
        target = self.entry["oath_passage"]

        self._render_oath_target(typed)

        correct = sum(1 for _ch, ok in oath_diff(typed, target) if ok)
        pct = int(correct / max(len(target), 1) * 100)

        if self.canvas is not None and self.progress_rect is not None:
            self.canvas.update_idletasks()
            bar_w  = self.canvas.winfo_width()
            fill_w = int(bar_w * pct / 100)
            self.canvas.coords(self.progress_rect, 0, 0, fill_w, 4)

        words = len(typed.split()) if typed.strip() else 0
        self.words_var.set(f"{min(words, 50)} / 50 words")
        self.status_var.set(f"{pct}% matched")

        if oath_complete(typed, target):
            if self.unlock_btn is not None:
                self.unlock_btn.configure(
                    state=tk.NORMAL,
                    text="Passage complete — unlock app",
                    bg=OVERLAY_SUCCESS,
                    fg="#09090d",
                    cursor="hand2",
                )
        else:
            if self.unlock_btn is not None:
                self.unlock_btn.configure(
                    state=tk.DISABLED,
                    text="Type the full passage to unlock",
                    bg="#111118",
                    fg=OVERLAY_MUTED,
                    cursor="arrow",
                )

    def _do_unlock(self) -> None:
        with self.state.lock:
            self.state.oath_count += 1

        if self.unlock_btn is not None:
            self.unlock_btn.configure(
                text=f"Unlocking {self.app_name}...",
                bg=OVERLAY_ACCENT,
                fg="#09090d",
            )

        self.win.after(1500, lambda: self._close(unlocked=True))

    def _enable_dismiss(self) -> None:
        if self.dismissed:
            return
        self.countdown_var.set("I'll stay focused")
        self.dismiss_label.configure(fg=OVERLAY_MUTED, cursor="hand2")
        self.dismiss_label.bind("<Button-1>", lambda _e: self._close(unlocked=False))

    def _start_firm_countdown(self) -> None:
        self._firm_remaining = FIRM_LOCKOUT_S
        self._firm_tick()

    def _firm_tick(self) -> None:
        if self.dismissed:
            return
        if self._firm_remaining > 0:
            self.countdown_var.set(
                f"Reflect for {self._firm_remaining}s before deciding..."
            )
            self._firm_remaining -= 1
            self.win.after(1000, self._firm_tick)
        else:
            self.countdown_var.set("I'll stay focused")
            self.dismiss_label.configure(fg=OVERLAY_MUTED, cursor="hand2")
            self.dismiss_label.bind(
                "<Button-1>", lambda _e: self._close(unlocked=False)
            )

    def _close(self, unlocked: bool) -> None:
        if self.dismissed:
            return
        self.dismissed = True
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
        self.on_dismiss(unlocked)


# ── Guardian Module ───────────────────────────────────────────────────────────

class GuardianModule:
    def __init__(self, state) -> None:
        self.state = state

        self.active_overlay: Optional[OverlayWindow] = None
        self.last_ambient = time.time()
        self.root: Optional[tk.Tk] = None

        # Thread-safe queue: watcher pushes (proc_name, source) tuples;
        # the Guardian thread's main loop pops and calls _show_overlay().
        # This avoids any cross-thread Tcl calls (root.after / createcommand)
        # which are not safe when Tk lives on a non-main thread.
        self._overlay_queue: queue.Queue = queue.Queue()

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        log.info("GuardianModule started.")
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Vibe Guardian Host")
        self.root.configure(bg=OVERLAY_BG)

        watcher = threading.Thread(
            target=self._watcher_loop,
            name="GuardianWatcher",
            daemon=True,
        )
        watcher.start()

        try:
            while self.state.running:
                # Drain overlay requests queued by the watcher thread.
                # _show_overlay() is always called here — on the Guardian thread
                # that owns the Tk interpreter — so all Tk operations are safe.
                try:
                    while True:
                        proc_name, source = self._overlay_queue.get_nowait()
                        self._show_overlay(proc_name, source)
                except queue.Empty:
                    pass

                self.root.update()
                time.sleep(0.02)

        except tk.TclError as e:
            log.warning("Guardian Tk loop exited with TclError: %s", e)
        finally:
            self._shutdown()

    # ── Watcher (background thread) ───────────────────────────────────────────

    def _watcher_loop(self) -> None:
        log.info("Guardian watcher thread started.")
        while self.state.running:
            # Read the event from state dynamically on every iteration.
            # register_sentinel_bridge() replaces state.sentinel_intercept_event
            # AFTER GuardianModule.__init__ runs, so caching it in __init__
            # would give a stale placeholder that Sentinel never fires.
            evt = self.state.sentinel_intercept_event
            fired = evt.wait(timeout=1.0)

            if fired:
                evt.clear()
                if (
                    self.state.guardian_enabled
                    and self.active_overlay is None
                ):
                    proc = (
                        getattr(self.state, "last_intercepted", None)
                        or "Unknown.exe"
                    )
                    log.info(
                        "Guardian watcher: intercept event fired for '%s'", proc
                    )
                    # Put the request on the queue; the Guardian thread will
                    # consume it and create the Tk overlay on its own thread.
                    self._overlay_queue.put((proc, "intercept"))

            # Ambient reminder
            now      = time.time()
            interval = max(5, int(self.state.ambient_reminder_min)) * 60
            if (
                now - self.last_ambient >= interval
                and self.state.guardian_enabled
                and getattr(self.state, "ambient_reminders", True)
                and self.active_overlay is None
            ):
                self.last_ambient = now
                log.info("Guardian watcher: ambient reminder fired.")
                self._overlay_queue.put(("Ambient Reminder", "ambient"))

    # ── Overlay (Guardian thread only) ────────────────────────────────────────

    def _show_overlay(self, proc_name: str, source: str) -> None:
        """Must only be called from the Guardian thread (Tk owner)."""
        if self.root is None:
            log.warning("Guardian: _show_overlay called with root=None")
            return
        if self.active_overlay is not None:
            log.info("Guardian: overlay already active, skipping '%s'.", proc_name)
            return

        entry = pick_entry(self.state.selected_books)
        mode  = "gentle" if source == "ambient" else self.state.guardian_mode
        log.info(
            "Guardian: creating overlay. app=%s  source=%s  mode=%s",
            proc_name, source, mode,
        )

        def on_dismiss(unlocked: bool) -> None:
            log.info(
                "Guardian overlay dismissed. app=%s  source=%s  unlocked=%s",
                proc_name, source, unlocked,
            )
            self.active_overlay = None

        self.active_overlay = OverlayWindow(
            root=self.root,
            entry=entry,
            app_name=proc_name,
            mode=mode,
            on_dismiss=on_dismiss,
            state=self.state,
        )

    def _shutdown(self) -> None:
        log.info("GuardianModule shutting down.")
        if self.active_overlay is not None:
            try:
                self.active_overlay.win.destroy()
            except Exception:
                pass
            self.active_overlay = None

        if self.root is not None:
            try:
                self.root.destroy()
            except Exception:
                pass
            self.root = None


# ── Bridge registration ───────────────────────────────────────────────────────

def register_sentinel_bridge(state, sentinel) -> None:
    """
    Wire Sentinel's threading.Event into AppState so GuardianModule
    can listen for intercepts.

    After this call, state.sentinel_intercept_event IS sentinel.intercept_event
    (same object). GuardianModule._watcher_loop reads state.sentinel_intercept_event
    dynamically each iteration so it automatically targets the correct event.
    """
    state.sentinel_intercept_event = sentinel.intercept_event
    log.info("Sentinel->Guardian bridge registered on AppState.")


# ── Standalone Test Runner ────────────────────────────────────────────────────

class _DummyState:
    """Minimal fake state for running Guardian without the full app."""
    def __init__(self) -> None:
        self.running               = True
        self.guardian_enabled      = True
        self.guardian_mode         = "oath"  # change to "gentle"/"firm" to test
        self.selected_books        = [e["book"] for e in LITERARY_CORPUS]
        self.ambient_reminder_min  = 60
        self.sentinel_intercept_event = threading.Event()
        self.last_intercepted      = "Discord.exe"
        self.oath_count            = 0
        self.intercept_count       = 0
        self.lock                  = threading.Lock()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    )

    state    = _DummyState()
    guardian = GuardianModule(state)

    def _fire_after_delay() -> None:
        time.sleep(1.5)
        log.info("Test: firing intercept event for '%s'", state.last_intercepted)
        state.sentinel_intercept_event.set()

    threading.Thread(target=_fire_after_delay, daemon=True).start()

    guardian.run()  # blocks until state.running is False or Tk closes