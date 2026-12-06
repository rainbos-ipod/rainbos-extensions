# Quick Scroll

Spinning the wheel fast in Songs, Artists, Albums, Genres or Composers shows the highlighted row's letter large over
the list, and each step of the wheel then jumps to the first row of the next letter, or back a letter, as on the 5G.
Slowing down or stopping returns to ordinary scrolling on the row reached. Album Artists, from the album-artists
extension, works the same, since it shows its list on Artists' screen. Ticket
[0104](../../../rainbow-ipod-installer/issues/features/0104-quick-scroll-in-the-emulator.md).

[ipod-enhanced](../../../ipod-enhanced/navigation_qol/README.md) (MIT) ships Quick Scroll on the same firmware, and
its notes on Apple's list, wheel accelerator, timers and drawing showed where to look. This is a separate
implementation as a RainbOS extension, with no letter index: it reads letters from the rows on demand.

## How it behaves

- **Starting.** Apple's wheel code accelerates only while the wheel turns faster than about 17 ms a position, and
  doubles its multiplier every 350 ms of that. Letter mode starts at the first doubling, where stock starts to skip
  rows, which takes about half a second of a fast spin. That event moves the list as on stock, and the box shows the
  letter of the row it lands on. Slow scrolling never accelerates, so it never starts letter mode.
- **Steps.** In letter mode each five wheel positions, Apple's own row step, jump a letter: on to the first row of
  the next letter, or back to the first row of this letter, or of the one before when already there. The row goes to
  the top of the list; on the last page Apple keeps the page full, so the last letter's row shows lower down. The
  first step back from anywhere in the first letter lands on the first row.
- **Ending.** An event slower than Apple's acceleration speed ends letter mode and scrolls as on stock, and so does
  600 ms without movement. The box goes and the highlight stays where it is.
- **Lists.** Songs only when it lists the whole library by title (Apple's browse order 4, no artist, album, genre or
  composer chosen); an album's or artist's songs keep their album and track order and scroll as on stock. Artists,
  Albums, Genres and Composers, and Album Artists. Lists of fewer than 32 names, not counting All, scroll as on
  stock. An extension's list that the core shows on the same screens, Up Next for one, scrolls as on stock: Quick
  Scroll only takes lists whose rows come from Apple's own row path.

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
python3 extensions/quick-scroll/test_quick_scroll.py
```

Needs what `core/test_e2e.py` needs. It boots 13 runs in rainbow-emu at once, one to two minutes in all. On a
2,000-track disk whose names `oddnames.py` gives leading punctuation, digits and "The", and 40 genres, it spins each
of the six lists into letter mode, steps back past the top and on past the end, and checks every landing against the
list's own order, which the test extension in `probe/` writes to the disk, and the letter on the screen against the
row. It checks the row goes to the top and the last page stays full, that stopping takes the box away and scrolling
goes on from the row, and that an extension's list on the same screens scrolls as the core shows it. On a 100-track
disk it compares slow scrolling and a short list with Apple's firmware, and the core without Quick Scroll with
Apple's firmware. On 20,000 tracks it times opening Songs and a jump and compares the heap used with the core alone.
