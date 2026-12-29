---
name: Vibe
description: A focus instrument for the Linux desktop. A data field above a catalogue of mood characters.
colors:
  ink-black: "#000000"
  paper-white: "#ffffff"
  readout-grey: "#8a8a8a"
  faint-grey: "#4a4a4a"
  rule-line: "#262626"
  hairline: "#1a1a1a"
  guardian-yellow: "#ffd23f"
  guardian-ink: "#3d2f00"
  alarm-orange: "#ff6a3d"
  focus-blue: "#5f8bff"
  focus-pale: "#d9e3ff"
  focus-ink: "#141a33"
  chill-green: "#33c29a"
  chill-pale: "#d3f3e8"
  chill-ink: "#0b3326"
  happy-pink: "#ff7eb6"
  happy-pale: "#ffdcea"
  happy-ink: "#3a0f22"
  stress-orange: "#ff6a3d"
  stress-pale: "#ffdccf"
  stress-ink: "#3a1000"
  sleep-violet: "#9a7bff"
  sleep-pale: "#e6defd"
  sleep-ink: "#1f1440"
typography:
  display:
    fontFamily: "Darumadrop One, Noto Sans CJK JP, sans-serif"
    fontSize: "19px"
    fontWeight: 400
    lineHeight: 1.3
  ticket:
    fontFamily: "Darumadrop One, sans-serif"
    fontSize: "clamp(54px, 7vw, 96px)"
    fontWeight: 400
    lineHeight: 1.05
  readout:
    fontFamily: "Red Hat Mono, Noto Sans Mono, monospace"
    fontSize: "clamp(30px, 6vh, 46px)"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "-0.04em"
  passage:
    fontFamily: "Red Hat Mono, monospace"
    fontSize: "clamp(22px, 2.3vw, 38px)"
    fontWeight: 400
    lineHeight: 1.5
  body:
    fontFamily: "Red Hat Mono, Noto Sans Mono, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "tnum"
  label:
    fontFamily: "Red Hat Mono, monospace"
    fontSize: "12px"
    fontWeight: 400
    letterSpacing: "0.1em"
rounded:
  none: "0px"
  badge: "9px"
spacing:
  hair: "3px"
  tight: "6px"
  row: "8px"
  pane-y: "14px"
  pane-x: "16px"
  ticket: "48px"
components:
  button-primary:
    backgroundColor: "{colors.paper-white}"
    textColor: "{colors.ink-black}"
    rounded: "{rounded.none}"
    padding: "7px 12px"
  button-primary-hover:
    backgroundColor: "{colors.focus-pale}"
  button-ghost:
    backgroundColor: "{colors.ink-black}"
    textColor: "{colors.paper-white}"
    rounded: "{rounded.none}"
    padding: "7px 12px"
  button-danger:
    backgroundColor: "{colors.alarm-orange}"
    textColor: "{colors.ink-black}"
    rounded: "{rounded.none}"
  timer:
    backgroundColor: "{colors.paper-white}"
    textColor: "{colors.ink-black}"
    typography: "{typography.readout}"
    padding: "8px 14px"
  catalogue-card-current:
    backgroundColor: "{colors.focus-pale}"
    textColor: "{colors.focus-ink}"
    padding: "10px 14px"
  guardian-ticket:
    backgroundColor: "{colors.guardian-yellow}"
    textColor: "{colors.ink-black}"
    typography: "{typography.ticket}"
    padding: "22px 48px"
  mode-selected:
    backgroundColor: "{colors.guardian-yellow}"
    textColor: "{colors.ink-black}"
  now-badge:
    backgroundColor: "{colors.focus-blue}"
    textColor: "{colors.paper-white}"
    rounded: "{rounded.badge}"
    padding: "3px 10px"
---

# Design System: Vibe

## Overview

**Creative North Star: "The Data Field Catalogue"**

Two worlds meet here. The first is the data installation, after Ryoji Ikeda's datamatics: black and white only, barcodes, mono figures, hairlines, and a scan line moving across a field of measurements. It holds everything that is information, such as the session timeline, timers, logs and settings. The second is the Japanese character-goods catalogue: five mood characters, numbered and ranked like collectible goods, each with a name plate, a kana reading and a one-line note. It holds identity and choice.

They don't blend. Data stays monochrome so the characters have room to stand out, and only the character you're living in right now gets colour. The rest of the catalogue is printed in a dot screen, like a page waiting to be picked. The interface is dense and alive: the wave scrolls at the binaural frequency, the mascot rides it, and new catches blink. When the system asks for reduced motion, all of that holds still.

This look replaced an "instrument panel" (audio hardware, amber signal) that was rejected for being too safe. Minimalism isn't the aim here. Restraint shows up in the colour rule, not in how much is on screen.

**Key Characteristics:**

- Black field, white data, hairline rules, no shadows, square corners.
- One colour at a time: the current mood's. Yellow belongs to the Guardian alone.
- Two typefaces with strict jobs: a soft brush display face for names, mono for everything measured.
- Ranked, numbered catalogue cards ("No.1") with dithered mascots for moods that aren't active.
- Motion that reports something real: the wave's speed is the tone's frequency, and blinking means unseen.

## Colors

The palette is black and white, plus one live mood colour and one reserved alarm.

### Neutral

- **Ink Black** (#000000): every background. There are no tinted surfaces and no panels in grey.
- **Paper White** (#ffffff): data, rules between major regions, filled controls (the selected toggle half, primary buttons, the timer box).
- **Readout Grey** (#8a8a8a): labels, secondary text and axis ticks. At 12px on black it clears WCAG AA.
- **Faint Grey** (#4a4a4a), **Rule Line** (#262626), **Hairline** (#1a1a1a): untyped passage text, column rules and row separators, from strongest to weakest.

### Mood

Each mood has four values: **strong** (the mascot, wave and NOW badge), **pale** (the background of the current card and row), **ink** (text on pale) and **sub** (secondary text on pale).

| Mood | Strong | Pale | Ink |
|---|---|---|---|
| Focus | Focus Blue #5f8bff | #d9e3ff | #141a33 |
| Chill | Chill Green #33c29a | #d3f3e8 | #0b3326 |
| Happy | Happy Pink #ff7eb6 | #ffdcea | #3a0f22 |
| Stress | Stress Orange #ff6a3d | #ffdccf | #3a1000 |
| Sleep | Sleep Violet #9a7bff | #e6defd | #1f1440 |

JavaScript writes the current mood into `--mood`, `--mood-p`, `--mood-ink` and `--mood-sub`. CSS never names a mood colour directly.

Moods the user makes pick a strong colour (a swatch or any hex) and get pale, ink and sub derived from its hue (`moods.derive_palette`, mirrored in `vibe.js` for the live preview): lightness 0.92, 0.13 and 0.36. The built-ins keep their hand-tuned values until their colour is changed. A colour that reads as yellow (hue 42 to 68°, saturated) is refused, in the editor and in Python.

### Reserved

- **Guardian Yellow** (#ffd23f, ink #3d2f00): catches, the Guardian ticket, the selected Guardian mode, the lamp on a watched app, warning log rows and the tab dot. Happy is pink, not yellow, so that yellow never means anything else.
- **Alarm Orange** (#ff6a3d): errors, mistyped letters in the oath, and the Quit button.

### Named Rules

**The One Colour Rule.** At any moment the screen shows one mood colour, the current one. Moods that aren't active are white outlines filled with the dot pattern (`url(#dot)`), never a dimmed version of their own colour.

**The Yellow Is Guardian Rule.** Use yellow only for something the Guardian did or is doing. A Guardian reminder (no catch) wears the mood's pale colour instead.

## Typography

**Display Font:** Darumadrop One, falling back to Noto Sans CJK JP. Always with `font-size-adjust: .58`, because it draws small for its size.
**Data Font:** Red Hat Mono (variable, weights 400 to 700), falling back to Noto Sans Mono.

Both fonts are bundled as WOFF2 files under the OFL in `vibe/ui/fonts/` and loaded by `fonts.css`. The app works offline, so it never loads fonts from the web.

**Character:** a soft, hand-brushed display face for anything with a name, set against a precise mono for anything measured. The display face plays the goods-catalogue part and the mono plays the instrument part.

### Hierarchy

- **Ticket** (Darumadrop, up to 96px): the caught app's name on the Guardian ticket. Used only there.
- **Readout** (Red Hat Mono 700, 30 to 46px, -0.04em): the session timer and the Guardian countdown. Mini timers are 22px.
- **Passage** (Red Hat Mono 400, 22 to 38px, 1.5): the Guardian quote. It is mono so the oath can be followed letter by letter.
- **Display** (Darumadrop 13 to 26px): mood names, track titles, book titles, "No.n" ranks and the logo.
- **Body** (Red Hat Mono 400, 12px, 1.45, tabular figures): everything else.
- **Label** (Red Hat Mono 12px, uppercase, 0.06 to 0.1em tracking, Readout Grey): section heads (`.h`), toggle text and table headers.

### Named Rules

**The Names vs Numbers Rule.** Darumadrop is for names (moods, apps, books, tracks). Numbers, times, units and controls always use mono. Never set a figure in the display face.

## Layout

- Desktop window: 1080×720 by default, 900×620 at minimum, and it fills whatever size it's given. No page ever scrolls; panes scroll inside themselves.
- Top bar: 34px with a white rule under it.
- **Session tab:** field (timeline) `clamp(150px, 31vh, 250px)` / catalogue `clamp(180px, 34vh, 290px)` / readouts in the rest. At 680px of height or less, the catalogue notes hide.
- **Other tabs:** a 58px mini band (mood, mini timeline, timer), then two or three panes split by 1px `#262626` rules.
- Pane padding is 14px × 16px. Rows are 6 to 8px tall with hairline separators. The density is deliberate.
- The Guardian takes the full screen: bar / ticket band / content grid (`1fr 340px`, max 1560px, centred) / footer.

## Elevation & Depth

Everything is flat. There are no shadows, blurs or glows anywhere. Depth comes from inversion (white fill, black text) and from 1px rules. White rules split major regions; `#262626` rules split columns.

## Shapes

- Square corners everywhere (`border-radius: 0`), including inputs and selects.
- The one round shape is the **NOW badge** (9px radius, 2px white border). It's a sticker stuck onto the catalogue card.
- Mascots are the only organic shapes: thick white outlines (5 to 6px) with a strong fill when live, or the dot pattern when not.
- Texture comes only from **barcodes** (`repeating-linear-gradient` of 1px bars) and the **dot screen** (4px radial dots).

## Components

- **Toggle (`.tg`):** two labelled cells in a white frame, with the chosen cell inverted. It uses `aria-pressed`. It always shows both states, such as ON/OFF or DARK/LIGHT.
- **Segmented (`.seg`):** the binaural wave picker. Each segment draws its own sine wave, and the selected one scrolls.
- **Stepper (`.step`):** −/+ around a mono value with its unit (`15 min`, `3 s`).
- **Barcode range (`input.bc`):** a native range input whose track is the Code 128 barcode of its own value ("40%"), printed again and again along the strip, white up to the value and grey after it. The value is also printed in black on the white 46×18px handle.
- **Warmth range (`input.kel`):** a framed range with tick marks and a tall white thumb.
- **Buttons:** primary is white with black text (hover: mood pale). Ghost is black with a white frame. Danger is Alarm Orange.
- **Icon button (`.ib`):** a 36×30 square holding an SVG from the sprite (`#i-prev`, `#i-play`, `#i-pause`, `#i-next`, `#i-plus`, `#i-x`).
- **Catalogue card (`.c`):** rank "No.n" and minutes this week, the mascot, a name plate with kana and wave letter, and a note. The current card is mood pale with the NOW badge. The grid has one column per mood (`--n`, up to 8). From six moods on (`body.many`) the note and the NOW badge are dropped and minutes shorten to `870m`; the pale card alone marks the current mood.
- **Mascot shapes:** five drawings, `#m-focus` (round, glasses), `#m-chill` (puddle), `#m-happy` (star), `#m-stress` (kettle) and `#m-sleep` (moon), each with its own idle loop (`.mz-<shape>`). A mood names its shape; two moods may share one.
- **Logo (`#f-<shape>`):** a ferret wearing headphones, beside the wordmark at 28px. One animal always; its fur takes the mood colour (`--mf`) and its face the mood's shape. While paused it sleeps in grey. The panel icon and notifications use the same symbols. The app menu icon (`assets/icon.svg`) stays brown with pink ear cups and never changes.
- **Living characters (`faces.js`, `emotion.js`, `emotion.css`):** from 60px up a mascot is drawn by `faceSvg()`, with moods of its own (calm, joy, startled, dizzy, yawn…). It watches the pointer and can be petted, thrown, or held to breathe together. Each shape moves its own way; no shared up-and-down bob. The `<symbol>`s stay for small sizes.
- **Earned items:** days in a row with 25 minutes or more: scarf at 2, headphones at 4, crown at 7. Always white with ink stripes, because yellow belongs to the Guardian.
- **Motion budget:** weather and wave run at 30 frames a second, weather only while Session shows. A card breathes as one picture, never with moving parts inside its SVG.
- **Mood editor (Moods tab):** a list of `.mrow` rows (No., mascot, name, NOW tag) beside a two-pane form and an action bar (`.mact`). The form opens with a **specimen card** (`.spec`): the mood being edited, in its own colours, laid out like its catalogue card. This is the one place a mood other than the current one shows colour, because it is a preview. Below it: labelled fields (`.fld`), the shape picker (`.shp`, a segmented row of mascots), colour swatches (`.sw`, 26px squares, the chosen one ringed white), wallpaper thumbnails (`.mwp`, dithered until chosen, like the Desk cards) and the same toggle, select, warmth range and wave segments used elsewhere. An **Extras** block lists optional desktop settings as `.set` rows with a select whose first option is "Keep yours"; a set row gets a small white dot after its label, and unset selects are grey. Unsaved edits lock the list (rows go to 35% opacity) rather than asking in a dialog. Delete asks for a second click within 3 s.
- **Rows:** `.row` (time / app / action), `.wrow` (watch list with lamp, count, state, remove; a site has a grey "site" after its name; no remove button when a mood only shows the shared list), `.drow` (setting / before / now; `.drow.hk` is the hook list: file / runs when / last run, with problems in white and everything else grey), `.prow` (mood / playlist / source), `.ll` (log line). New or warning rows fill with yellow; errors with orange.
- **Paused timer:** while paused the timer and mini timers turn to a black box with a grey 1px outline and grey figures, and hold; the PAUSE key reads RESUME and is filled white.
- **Shortcut key list (`.keylist`):** under the Shortcuts row, four columns of `1 Focus`: the key in white, its action grey (all grey while shortcuts are off). The prefix is the select's value, not repeated. Clashes follow as full-width white lines: "Also runs streamdeck stop: 1 2 3 0 V".
- **Mini band (`[data-mini]`):** mascot, mood name and wave, a mini timeline, catches and the timer. It repeats at the top of every tab except Session.
- **Session field:** one full-height white bar per minute, sliced by window switches: solid for none, two lines for 1–2, three for 3–5, four thin ones for 6 or more. A minute away is a gap with a grey foot. Hovering a bar says what it holds; a star marks every 25 unbroken minutes (no gap, no catch, under 6 switches). Catches are white markers with "HH:MM APP" labels, and the newest unseen catch is yellow and blinking. Under the bars runs a line in each minute's mood colour. The live mascot rides the binaural wave into the future.
- **Guardian ticket:** a full-width yellow band with the app name in the ticket face, the facts in mono, and a barcode made from a hash of the app name.
- **Watch list owner:** chips (Shared, then each mood) pick whose list is shown, with one line under them saying who uses it and a button to give a mood its own list or put it back.
- **Pinned action row (`.tr.pin`):** Setup's Quit row sticks to the bottom of its pane, with a hairline above, so it stays in view when the hook list makes the pane scroll.
- **Flow tab:** three panes. Pomodoro: a countdown box like the session timer (white while working, mood pale on a break, black with a grey outline when off or paused), one 10px square per round (done white, current in the mood colour), Start/Stop and Skip, then steppers and the break-mood select. Away: a toggle and a stepper, then **Window tidy** as `.trow` rows (mascot, name, select). Mood rules: the add form (`.radd`: AT/APP chips, time + days or app name, mood select, add button) and `.rrow` rows (when in mono caps, mood in the display face, remove).
- **Toast:** a white bar at the bottom (Alarm Orange for errors), hidden when empty.

### Motion

| Motion | Meaning |
|---|---|
| Wave scroll | the binaural tone; its speed is the beat frequency |
| Mascot dance steps | the real beat of the music, heard on the speaker output |
| Hiding behind the bars | the Guardian caught an app |
| Yawn | it is between 23:00 and 05:00 |
| Old mood waving | the mood change |
| Scan line sweep | the session field being read |
| Mascot idle (nod, melt, hop, shake, drift) | the character's temperament |
| NOW badge pop | which mood is current |
| Blinking yellow | a catch you haven't seen |
| Row wipe-in, tab blur-in | something new arrived |
| Timer flash at each minute | time passing |

Under `prefers-reduced-motion: reduce`, every animation and transition stops and the scan line is hidden.

## Do's and Don'ts

- **Do** keep data black and white. Show state by inverting, not by colouring.
- **Do** give every control a real effect. If the back end can't do something, leave the control out.
- **Do** draw icons as SVG in the sprite, with mascots as `<symbol>` elements coloured through `--mf`/`--me`/`--mg`.
- **Do** theme the browser parts too: selection, scrollbars (barcode thumb), focus rings (2px, mood colour; yellow on the Guardian).
- **Don't** use emoji or unicode symbols as icons, bullets or tick marks.
- **Don't** add shadows, gradients used as decoration, glassmorphism or rounded cards.
- **Don't** colour a mood that isn't current, and don't use yellow for anything except the Guardian.
- **Don't** add eyebrow or kicker labels above headings. Section heads are the `.h` row and nothing more.
- **Don't** set numbers in Darumadrop.
