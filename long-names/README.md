# Long Names

The highlighted row of a music list scrolls its name when the name is too wide for the screen. It holds still at
the start, moves left, holds with the end of the name at the right edge, and goes back to the start. Rows that fit
don't move, and rows that aren't highlighted stay as Apple draws them, with an ellipsis. Ticket
[0102](../../../rainbow-ipod-installer/issues/features/0102-long-names-scroll-in-the-emulator.md).

It covers Songs, Albums, Composers, Artists, Genres, an album's songs and a playlist's songs, and so the core's
extension lists, which use Artists' and Albums' screens: Up Next, its Options and Custom EQ. Apple's own Playlists
list and two more, `0x330a` and `0x330b`, already scroll, and now pause as the others do.

## Credit

[ipod-enhanced](../../../ipod-enhanced/README.md) (MIT) ships this on the same firmware: its `menu_scroll` gives the
same lists a highlighted-row template, and its `navigation_qol` lengthens the pause partway. This extension does
the same at load time, through the core, rather than by rewriting the image; no code is copied.

## How it works

A list `View` such as Albums' `0x3302` is a count and then row templates. Apple's list loader, `0x2f458`, puts a
second template at the list's `+0x94`, and its renderer, `0x5cdc4`, draws the highlighted row with it. Playlists
(`0x3306`), `0x330a` and `0x330b` have one already: a copy of the row whose label is Apple's scrolling text view, class
`0x3180`, in place of the plain one, `0x1580`, which ends a long name with an ellipsis. The scrolling record is the
plain one with four more words: a step every 140 ms, 1.25 s at the start, 8 px a step, and a 25 px gap.

`rainbos_init` reads each of the seven lists and its row with `apple_resource`, checks that the list holds one
template of class `0x1780` and that its label is a plain text record of 88 bytes naming the list's row string, and
builds the list with a second record and the template with that label made scrolling, the timing as Playlists'.
It hands both to the core's `replace_resource` (API 1.5): the templates under IDs `0x6000` to `0x6006`, which
nothing answers, and the lists in place of Apple's. A list that is not as stock is left alone and logged.

Apple's scrolling view runs a name by like a ticker: after each 90% of its width it pauses for 30% of the start
pause, 375 ms, and when the name and the gap have gone by it brings the name round again and pauses at the start.
Two hooks change that for the list rows' views, the ones with a 1.25 s start pause and an 8 px step; Now Playing's
step 4 px after 5 s and stay Apple's.

- `site_marquee_stepped` (`0xc4370`), after a step: when the end of the name reaches the right edge it stops there
  and asks for a pause; after that pause, it goes back to 0, where Apple pauses for the start pause.
- `site_marquee_pause` (`0xd2ad4`), where Apple times a pause as start pause × 3 / 10: 1.25 s with the end showing,
  840 ms partway, ipod-enhanced's figure.

| Stage | Length |
|---|---|
| At the start | 1.25 s (Apple's) |
| Each step | 8 px, 140 ms (Apple's) |
| Partway, after each 90% of the row | 840 ms (ipod-enhanced's; Apple's is 375 ms) |
| With the end showing | 1.25 s |

Nothing runs until a row is highlighted whose name does not fit; then Apple's own timer steps it and the hooks run
at its steps. Moving the highlight starts the new row's view from its start, as Apple's view does for new text.

## What it costs

- **Memory:** a 1,872-byte block (1,668 of code and data, 100 of `.bss`, 104 of hook trampolines) and 2,512 bytes of
  heap for the seven lists and templates, counted in the core's report as `ext.long-names=2512/2512`.
- **CPU, in rainbow-emu at 80 MHz,** over 10 s on Songs: 0.58 M instructions a second with a short title highlighted,
  0.88 M with a long one scrolling, so about 0.3 M a second, 0.4% of the CPU, nearly all Apple's redraw of the row.
  The hooks ran 1,795 instructions in those 10 s.

## Test

```sh
python3 extensions/long-names/test_long_names.py
```

Needs what `core/test_e2e.py` needs, and testlib's `--long-names`, whose first artist, album and two songs have
names too wide for a row. It boots nine runs in rainbow-emu at once, about 90 s in all, and screenshots the list every
70 ms: Songs' long first title through each stage, a move to the next long title while it scrolls and back, a move
to a short title, Artists, Albums and Up Next, and the same on Apple's firmware and on the core without the
extension, which must match stock exactly. A probe extension checks the core's refusal of a stale `stock` and a
replacement on top of Long Names'.
