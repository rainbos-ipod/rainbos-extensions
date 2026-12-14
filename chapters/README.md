# Chapters

A Chapters list for podcast episodes and audiobooks, on
[ticket 0135's findings](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/podcasts-on-3-1-1.md#the-database-chapter-object-ticket-0135),
and the chapter in Now Playing's counter.

## What a person does

1. **Hold Select on an episode, a book or a song with chapters**, in any of Apple's music lists, playing or not:
   Options opens with a Chapters row, after Up Next's rows when they apply. An item without chapters shows no
   Chapters row, and when no option applies the hold is Apple's add to On-The-Go.
2. **Select Chapters**: a list titled Chapters, one row a chapter, "15:00 The Middle", or "1:02:30 Name" from an
   hour on. A name too wide for the row is cut short as Apple's lists cut it. Every chapter lists, past the 127th
   that Apple's own tables stopped at, up to 1,024 for a file's chapter track.
3. **Select a chapter**: the item plays from the chapter's start and Now Playing opens. If it was not playing, it
   starts alone, "1 of 1", as Select on an episode starts it. Menu from Now Playing goes back to the list the hold
   was on.
4. **Play anything with chapters**: Now Playing's counter at the top left, which reads "1 of 1" for an episode played
   alone, reads the playing chapter instead, "Ch 3 of 12". It changes as playback crosses into the next chapter, and
   after Next, Previous or a choice from Chapters. Anything without chapters keeps Apple's counter. The title, the
   show and Apple's own chapter title above the bar and show notes stay as they are.

Next and Previous on Now Playing move by chapter for both kinds already on stock 3.1.1, for a database list that
iTunes wrote: ticket 0135 found that 0051's test library, not 3.1.1, kept them from moving on an MP3. This
extension adds nothing there.

## How it works

| Piece | Does |
| --- | --- |
| The option | Registered with the core's `add_option` at `RAINBOS_OPTION_CHAPTERS` ([Options](https://github.com/rainbos-ipod/rainbos-4g/blob/main/core/README.md#options)). Its text is "Chapters" when the held row's track has any |
| The held row's track | The row-th node the browse list keeps, walked as Apple's add of a row walks it: `0x6e400(list, order, filter, i)` and `apple_browse_keep`, the database held around it; the track at node `+0x20` |
| A database list | Kind 17, the object at track `+0xa8`: the count from `0x3d67c`, each start from `0x3d638(object, n)`, and each name from `0x3d198(object, start, 'name', ...)`, as UTF-16 units |
| A chapter track | For a track whose path, at track `+0xb0` below `iPod_Control\Music`, ends in `.m4a`, `.m4b`, `.mp4` or `.m4p`: the file's `moov`, the audio `trak`'s `tref`/`chap`, and the `trak` it names. Its `stts` and `mdhd` timescale give each start, `start units * 1000 / timescale` in 64 bits as the core's chapter reader has it, and `stsz`, `stsc` and `stco` where each title lies. The table is read at the hold, through a 512-byte window, and kept until a hold on another track; each title is read as its row draws: a 16-bit length and UTF-8, or UTF-16BE after a byte order mark |
| The counter | Apple's Now Playing string provider, `0x7492c`, answers `'Str ' 0x3326` by formatting the item's place in its queue into the provider's `+0x1480` (`0x74ed0` to `0x74f08`). The hook at `site_np_counter` (`0x74f0c`) writes "Ch 3 of 12" over it when the audio object's `0xa80ac` gives a count and `0xa81a8` the playing chapter; for a chapter track Apple's count is one more than the chapters, so it takes one off (the audio object's `+0x2ac` bit 29 is set for a database list). Apple asks for the counter only as Now Playing builds or redraws it, so the hook at `site_np_elapsed` (`0x74e74`), on each elapsed-time lookup, about six a second, compares the chapter with the one shown and redraws the counter's view, `0x9107c`, when it differs; the view is the one that asked, at `sp + 0x428` inside the provider, checked by its string ID |
| Choosing | Seeks with Apple's own chapter seek, `0xa9c14(audio, start)`, when the item plays. Otherwise it first starts the row as Select on an episode does, `0xa781c(manager, row)`. Then it closes Chapters and Options and runs the main menu's Now Playing item, `0x7dc` |

Album Art hooks the provider's first instruction, `site_np_string`, and Chapters two instructions inside it, so both
load. The core gives nothing new for the counter, and it needs API 1.8 as the list does.

The extension opens a file only within a hold or a row's draw and closes it before returning, so it needs no
`on_unmount`. The table costs 12 bytes a chapter while it is kept, from the core's `alloc`.

## Test

```sh
python3 chapters/test_chapters.py
```

On the iPod mini 2G, `RAINBOS_MODEL=ipod-mini-2g` runs it against rainbos-mini, without Album Art. The counter past
127 chapters, Ch 200 of 200, needs the core's audiobook fixes, which come to the mini with ticket 0229.

It needs what `core/test_e2e.py` needs. It takes about two minutes, nine runs of rainbow-emu at once, on a testlib
disk that [`chapter_disk.py`](chapter_disk.py) gives a podcast playlist: "Chapter track", an AAC book of an hour
with six named chapters, one of them UTF-16 and one too long for a row; "Database chapters", a 600 s MP3 with a
kind 17 list of five; "Many chapters", a book with 200; and "No chapters". Each episode is marked as iTunes marks
one, with the podcast flag, a release date and a short description, so Now Playing is Apple's podcast Now Playing. A probe after Apple's seek logs each
position it moves to. It checks:

- a hold on an item with chapters and nothing playing opens Options with Chapters alone;
- both kinds list their chapters with the file's times and names;
- choosing a chapter seeks to its start to the ms, playing or not, and Now Playing then shows that time;
- Next from a chosen chapter of the AAC book seeks where Apple's Next goes;
- on the MP3, Next and Previous seek to the database chapters' starts;
- "Many chapters" lists all 200 and plays the 200th;
- an item without chapters shows Up Next's Options unchanged;
- with the extension removed, a hold is Apple's;
- Now Playing's counter reads the chosen chapter, then the one Next and Previous go to, for both kinds and the 200th,
  and changes at the crossing at 2:00;
- "No chapters" and a song show Apple's counter;
- with Album Art loaded too, the counter, Apple's chapter title screen and its show notes show.

`CHAPTERS_WORK` moves the test's output from `build/chapters-test`.

On the 4G Color (ticket 0237), `test_chapters_color.py` builds rainbos-color's core, Chapters and Up Next for
`ipod-4g-color` and runs the same runs but art (the Color's art is Apple's): track, database, many, none, removed,
crossing, plain and song, with 1.2.1's seek probe at `0xc3798` and the audio object at its address on a FAT32 disk.
Now Playing's counter is the Color's `0x332a`. "Many chapters" lists and plays its 200 chapters, but Now Playing
counts them only once the Color's core has the long audiobook fixes (ticket 0235); until then it shows Apple's
"1 of 1" there, and the test checks for that.

```sh
python3 chapters/test_chapters_color.py
```
