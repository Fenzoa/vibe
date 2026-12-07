# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

(A pywebview window on Linux, rendered by WebKit2GTK. Window 1080×720 by default, minimum 900×620. The Guardian overlay is a second, full-screen window.)

## Users

The owner, a developer using Linux Mint (Cinnamon, X11), during their own work sessions. Built for them first; later other people may install it, so the interface must make sense on a fresh install (Spotify not connected, no playlists set, empty history).

## Product Purpose

Vibe is a focus instrument. You pick a mood (Focus, Chill, Happy, Stress, Sleep) and Vibe shapes the session around it: desktop wallpaper, theme and screen warmth; a Spotify playlist with a binaural tone and an ambient layer on top; and a blocker that interrupts distracting apps with a Guardian screen of real literary passages. Success is time spent focused, with distractions caught and the desktop always returned to how it was.

## Positioning

It combines the desktop, sound and app-blocking into one session tied to a mood, and the interruption is a pause with a real, sourced passage (or a typed oath), not a hard lock. Everything it changes on the desktop is restored on exit, even after a crash.

## Operating Context

- The window is sometimes kept visible beside work as a glanceable unit (mood, timer, now playing, intercepts), and sometimes hidden after setup and reopened to change something. It must work both ways.
- Music plays in spotatui (a terminal Spotify client) or the Spotify app; local mood folders are a fallback and can be switched off.
- Interruptions happen in a separate full-screen Guardian window.

## Capabilities and Constraints

- Moods drive: wallpaper, light/dark, Mint-Y accent, Night Light temperature, Spotify playlist, binaural wave, ambient track.
- Mixer: music (Spotify volume), tone (binaural), ambient; mute; skip; local music and ambient switches.
- Blocker: block list, kill-on-detect, Do Not Disturb, panel auto-hide; unlock grants of N minutes.
- Guardian: gentle (10 s) / firm (30 s) / oath (type the passage); ambient reminders every N minutes; books chosen from verified passages only.
- Spotify: client ID setup, browser login, device choice, playlist per mood, shuffle.
- Stats: session timer, intercepts, oaths, unlocks; weekly minutes per mood; log viewer.
- Everything runs locally; the JS↔Python bridge is window.pywebview.api; state is pushed to window.vibeStateUpdate.
- No network fonts: assets must be bundled (the app must work offline).

## Brand Commitments

- Name: Vibe.
- Visual direction: open. On 2026-12-07 the user rejected the earlier "instrument panel" direction and asked for a redesign that does not follow the old prerequisites and is explicitly not minimalistic: expressive, funky, graphic, but never generic AI-looking.

## Evidence on Hand

- Wallpapers: assets/wallpapers/*.jpg (Pexels).
- Verified passages: vibe/data/passages.json (Project Gutenberg, checked by tools/verify_passages.py).
- No testimonials, users or metrics exist; none may be invented.

## Product Principles

1. Focus first: every screen serves getting into and staying in a session.
2. Honest controls: every control does something real; nothing decorative pretends to work.
3. Leave no trace: the desktop always comes back as it was.
4. Interrupt with respect: pause and reflect, never trap.
5. Works on a fresh install: clear states when Spotify, playlists or history are missing.

## Accessibility & Inclusion

Keyboard-operable controls, visible focus, readable contrast, and respect for reduced motion.
