# Quick Scroll

Spinning the wheel fast in Songs, Artists, Albums, Genres or Composers shows the highlighted row's letter large over
the list, and each step of the wheel then jumps to the first row of the next letter, or back a letter, as on the 5G.
Slowing down or stopping returns to ordinary scrolling on the row reached. Album Artists, from the album-artists
extension, works the same, since it shows its list on Artists' screen.

[ipod-enhanced](https://github.com/sd-zhang/ipod-enhanced/tree/main/navigation_qol) (MIT) ships Quick Scroll on the same firmware, and
its notes on Apple's list, wheel accelerator, timers and drawing showed where to look. This is a separate
implementation as a RainbOS extension, with no letter index: it reads letters from the rows on demand.

## How it behaves

- **Starting.** Letter mode starts when Apple's multiplier has reached 8, the wheel turns faster than Apple
  accelerates, and a wheel event takes the highlight to another letter. The multiplier starts at 1 and doubles after
  about half a second of fast turning and every 350 ms after that, up to 32, so letter mode takes about 1.2 s of a
  fast spin, within the 1 to 1.6 s the 5.5G takes. In the emulator it came on 1.2 to 1.3 s into a spin of one
  position every 10 ms, and 1.25 to 1.34 s into a spin of four positions every 16 ms. A short flick never starts it.
  That event moves the list as on stock, and the box shows the letter of the row it lands on. Slow scrolling never
  accelerates, so it never starts letter mode. A spin that reaches the end of a short list before then does not start
  it either, since no event there reaches another letter.
- **Steps.** In letter mode every four wheel positions jump a letter, at most one letter a wheel event: an event of 8
  or 16 positions still moves one letter, so a turn of the wheel, 96 positions, moves 24 letters when the events are
  small. Positions short of four carry over to the next event. A jump goes on to the first row of the next letter, or
  back to the first row of this letter, or of the one before when already there. The row goes to the top of the
  list; on the last page Apple keeps the page full, so the last letter's row shows lower down. The first step back
  from anywhere in the first letter lands on the first row.
- **Ending.** An event slower than Apple's acceleration speed ends letter mode and scrolls as on stock, and so does
  600 ms without movement. The box goes and the highlight stays where it is. The 5.5G ends letter mode when the finger
  leaves the wheel; the 4G's wheel may not report that, so the 600 ms stays.
- **Lists.** Songs only when it lists the whole library by title (Apple's browse order 4, no artist, album, genre or
  composer chosen); an album's or artist's songs keep their album and track order and scroll as on stock. Artists,
  Albums, Genres and Composers, and Album Artists. Lists of fewer than 32 names, not counting All, scroll as on
  stock. An extension's list that the core shows on the same screens, Up Next for one, scrolls as on stock: Quick
  Scroll only takes lists whose rows come from Apple's own row path.

## Timing

Quick Scroll 1.1 follows Apple's own Quick Scroll on the 5.5G, firmware 1.3, from its disassembly and from
measurements in a test harness. Version 1.0 started letter mode at the 4G accelerator's first doubling, after half a
second, and moved a letter every five positions, several in one event if it was big enough; that went through the
letters too quickly.

The 5.5G's test counts positions in an event, and how many positions the 4G's wheel reports in one event during a
fast spin is not known: the emulator reports one. At one position an event the 5.5G's test never passes, since the
multiplier stops at 32. So Quick Scroll starts on time instead, at the multiplier's third doubling, which comes after
about 1.2 s however many positions each event carries, as the 5.5G's start does in practice.

| 5.5G | What it does | Here |
|---|---|---|
| `0x23a514`, the test to start | an event's positions times the multiplier, divided by 4, reach 16; the wheel turns faster than the cadence limit; the selection moves into another letter | the multiplier at `accel + 0xc` has reached 8; Apple's speed test at `accel + 0x28`; the target row's letter differs from the highlighted row's |
| the accelerator | multiplier 1 to 32, doubled at most every 350 ms, back to 1 after 200 ms without movement or a reversal | Apple's 4G accelerator `0x3c17c` does the same: `accel + 0xc` the multiplier, `+ 0x1c` its limit, 32 |
| the letter quantizer | acceleration off; the positions divided by 4 with the remainder kept; any non-zero result one letter | the positions are `accel + 0x10` with the multiplier undone; the remainder carries over in C's signed division, and any whole four moves one letter |
| ending | the finger leaves the wheel | 600 ms without movement, or an event slower than Apple accelerates |

## Letters

The letter of a row comes from its text, by the rules Apple's own sort follows in each list, measured in the emulator
on names with leading punctuation, digits, accents and "The":

- the first letter, without case or accent: É files under E, Ñ under N and Ç under C, as measured, and the other
  letters of Latin-1 and Latin Extended-A by the same rule (ß under S, Ø under O);
- names that start with a digit, punctuation or anything else sort before A and show `#`, as does All;
- Artists, and Album Artists, pass over a leading "The ": "The Anmor" files under A. Songs, Albums and Composers keep
  it: "The Renmi" files under T. Genres are taken to keep it too; the test library has no such genre.

So in Apple's lists every letter is one run, in order. Album Artists sorts its own list and puts names that start
with an accented letter after Z; they show their letter there, after Z.

## What it changes

| Where | What |
|---|---|
| `0x86700`, in the list wheel handler `0x86670`, hook site `site_list_wheel` | sees each wheel event after Apple's acceleration: `r4` the list, `r5` the rows, `r6` the speed; in letter mode sets `r5` to 0 and makes the step itself |
| `0x29054`, the list vtable `0x29030`'s `+0x24`, event method `0x8150c` | takes the timer that ends letter mode, and passes every other event to Apple's |
| `0x29090`, the list vtable's `+0x60`, draw method `0x5cdc4` | draws the box after Apple has drawn the list |

A step selects the row through the list's vtable `+0x120`, scrolls it to the top with `0xab52c`, clicks with
`0x625f4` and redraws the list with `0x9107c`. The row text comes from the list's commander, `list + 0x14`, through
its vtable `+0x68` with the rows' string ID: `0x3367` for Songs, `0x336a` Albums, `0x336b` Composers, `0x336c`
Artists, `0x336d` Genres, chosen by the list's count ID at `list + 0x1c`. Apple's answers are UTF-8 in the
commander's `+0x1520`; an extension list's are not, and that is how it tells them apart. `sdk/apple.ld` names every
function and the site.

## What it costs

- **Memory.** No memory per row: there is no index, and nothing is built when a list opens. The extension is 4.3 KB of
  code and 380 bytes of static memory, which holds a timer for each list that has used letter mode, up to eight.
- **Opening a list.** Nothing added. Songs on 20,000 tracks opens in 3.010 s in the emulator with Quick Scroll and
  3.010 s with the core alone, on the same volume layout.
- **A jump.** A doubling search then a binary search over the row texts: about 30 row lookups at most in 20,000
  songs. The longest wheel event in letter mode on 20,000 songs took 0.63 ms of emulated time.
- **No background work.** Nothing runs unless the wheel turns in a list, apart from the one timer that ends letter
  mode.

## Test

```sh
python3 quick-scroll/test_quick_scroll.py
```

On the iPod mini 2G, `RAINBOS_MODEL=ipod-mini-2g` runs it against rainbos-mini, with 1.4.1's addresses for the probe
and five rows on screen.

Needs what `core/test_e2e.py` needs, and a rainbow-emu whose `turn` takes the positions to a wheel event, as in
`turn 96 4`; `RAINBOW_EMU` names it. It boots 14 runs in rainbow-emu at once, one to two minutes in all. On a
2,000-track disk whose names `oddnames.py` gives leading punctuation, digits and "The", and 40 genres, it spins each
of the six lists into letter mode, steps back past the top and on past the end, and checks every landing against the
list's own order, which the test extension in `probe/` writes to the disk, and the letter on the screen against the
row. In Genres it checks that a half-second flick leaves letter mode off, that a fast spin starts it after 1 to 1.6 s,
in events of one position and of four, that a turn of one-position events in letter mode moves 24 letters and never
more than one an event, and that an event of 16 positions moves one letter. It checks the row goes to the top and the last page stays full, that stopping takes the box away and scrolling
goes on from the row, and that an extension's list on the same screens scrolls as the core shows it. On a 100-track
disk it compares slow scrolling and a short list with Apple's firmware, and the core without Quick Scroll with
Apple's firmware. On 20,000 tracks it times opening Songs and a jump and compares the heap used with the core alone.

On the 4G Color (ticket 0237), `test_quick_scroll_color.py` builds rainbos-color's core and Quick Scroll for
`ipod-4g-color` and runs a 600-song disk three times with the same inputs, with Quick Scroll, on the core alone and on
Apple's firmware: a slow turn, a fast spin into letter mode, a step, a pause past its end, and a fast spin of
Artists, too short for letters. Behind `RAINBOS_MODEL_IPOD_4G_COLOR`, which rainbos-tools' `build_ext.py` defines,
the code takes 1.2.1's list view fields, a word later from `+0x78` on, and its row strings, 3.1.1's plus 8, and names
its timer through SDRAM's window at `0x10000000`: on 1.2.1 a timer named by its address in the alias at 0, where the
extension is linked, never fires, and the letter would stay up until the wheel moved again.

```sh
python3 quick-scroll/test_quick_scroll_color.py
```
