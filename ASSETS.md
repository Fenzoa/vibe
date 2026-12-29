# Assets and licences

Everything bundled with Vibe that isn't its own code.

## Fonts: `vibe/ui/fonts/`

| Font | Use | Licence |
|---|---|---|
| Darumadrop One (Maniackers Design) | display: logo, mood names, headings | SIL Open Font License 1.1, see `OFL-DarumadropOne.txt` |
| Red Hat Mono (Red Hat) | all data and body text | SIL Open Font License 1.1, see `OFL-RedHatMono.txt` |

Both are subset to Latin and Latin Extended as WOFF2 files, so Vibe needs no network to show them.

## Wallpapers: `assets/wallpapers/`

`rainylibrary.jpg`, `oceanhorizon.jpg`, `goldenhour.jpg`, `amberember.jpg` and `movinggalaxy.jpg` are from [Pexels](https://www.pexels.com), under the [Pexels License](https://www.pexels.com/license/): free to use and modify, attribution not required. The individual photographers weren't recorded when the images were added.

## Music and ambient audio: `assets/audio/`

The ten mood tracks (`music/<mood>/`) and two ambient tracks (`ambient/`) were supplied by the project owner, who has confirmed they are free to use in Vibe. Their original sources aren't recorded here.

## Guardian passages: `vibe/data/passages.json`

Public-domain texts, quoted from their [Project Gutenberg](https://www.gutenberg.org) editions and checked word for word by `tools/verify_passages.py`:

- Marcus Aurelius, *Meditations*, tr. George Long
- Epictetus, *The Enchiridion*, tr. Thomas Wentworth Higginson
- Henry David Thoreau, *Walden*
- Ralph Waldo Emerson, *Self-Reliance*
- Benjamin Franklin, *Autobiography*
- Charlotte Brontë, *Jane Eyre*
- Fyodor Dostoevsky, *Crime and Punishment*, tr. Constance Garnett

## Mascots and icon

The ferret logo, the five mood characters (in `vibe/ui/index.html` and `guardian.html`) and `assets/icon.svg` were drawn for Vibe and fall under its MIT License.
