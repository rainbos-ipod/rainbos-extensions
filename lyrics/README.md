# Lyrics

A song whose file holds lyrics gets one more step on Now Playing.

## What a person does

1. **Play a song and press Select**, as on stock: the scrubber, then the rating.
2. **Press Select at the rating**: when the song's file holds lyrics, Apple's show notes screen opens, the one a
   podcast's second Select shows, with the song's title, its length and the lyrics, one line of the file to a line or
   more, scrolling with the wheel. It stays until Select or Menu; a podcast's show notes go back after ten idle
   seconds, the lyrics don't.
3. **Press Select again**: Now Playing's time bar, as stock shows after the rating. Menu goes back to the list Now
   Playing came from, as it does from a podcast's show notes.

A song without lyrics steps time bar, scrubber, rating, time bar, as stock. Podcasts keep their chapter title and show
notes steps.

## How it works

Now Playing's steps are bytecode ([the script engine](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/tcmd-bytecode.md)),
read for this ticket with a trace of the scripts each Select runs:

| Script | Does |
| --- | --- |
| `0x7ed` | Select at the time bar: the scrubber, `0x7f5` |
| `0x7f0` | Select at the scrubber: for a podcast (the browse object's member `0x139`, `0x9f240`, its `+0x1999`) the show notes, `0x853`; otherwise the rating, `0x7fa` |
| `0x7fb` | Select at the rating: the time bar, `0x7ee(true)`, unless the browse object's `+0x1998` is set, when a fourth step, `0x800`, opens (not traced; no test song sets it) |
| `0x853` | opens the show notes: screen `0x854`, View `0x3309`, with Select bound to `0x855`, Menu to `0x857` and an idle timer of 10 s, `0x856`, that runs `0x855` |
| `0x855` | Select at the show notes: for a podcast, back to Now Playing (`0x744`), which builds it again at the time bar; otherwise `0x7fa`, which does nothing off Now Playing, so stock never shows the show notes for a song |

The extension rewrites three operands in RAM from `rainbos_init`, as Hold Menu does, after checking every word:

| Where | Stock | With Lyrics |
| --- | --- | --- |
| `0x7fb` + `0x39`, the word at `0x1b9818` | `3b 07 ee`, push `0x7ee` | push `rating_done`: reads the playing song's lyrics; with some, runs `0x853`, else `0x7ee` with the same argument |
| `0x855` + `0x10`, the words at `0x1bb5d4` and `0x1bb5d8` | `3b 09 ad 35 01 39`, the podcast test | `3b id 06 00 03`, push `notes_test` and a jump to the next instruction: true for a podcast, as stock, and for a song's lyrics, so Select takes the podcast's way back |
| `0x856` + `0x18`, the words at `0x1bb63c` and `0x1bb640` | `3b 08 55`, the idle timer's script | push `notes_timer`: nothing while lyrics show, else `0x855` |

**The show notes' lines.** View `0x3309` holds a text view per line, each asking the provider `0x750fc`, the browse
object's `+0x19b4`, for `'Str '` `0x5001` (title, getter `0x723b4`), `0x5002` (length, `0x72218`), `0x5003` (release
date, `0x72368`) and `0x5004` (description, `0x722c0`). Each getter answers only while a podcast plays and ends by
passing a string object, a word holding a UTF-8 pointer, to `0xc3504`. Three hooks, at `site_notes_title` (`0x72400`),
`site_notes_length` (`0x722b0`) and `site_notes_text` (`0x72358`), point the getter at the extension's own string
objects instead while lyrics are loaded and no podcast plays. A line's view measures its text only when the provider
says the string changed, through its vtable `+0x48`, as `0xa0ae8` does at each track start, and a line measured
empty draws nothing; so `rating_done` says the title, length and text changed before it opens the screen. The release
date line stays empty, as a podcast's does with no date. The title is the browse object's `+0x28` (a count of
UTF-16 units and the units), the length the track's `+0x5c`, in ms.

**Reading the lyrics.** Only when the step opens, through Apple's file layer and a 512-byte window, as Chapters reads
files. The playing track is the audio object's playing node's track, and its path below `iPod_Control\Music` its
`+0xb0`, as Chapters has it. By the extension:

- `.mp3`: an ID3v2.3 or v2.4 tag at the start, frame by frame: the first `USLT` that is not compressed or encrypted,
  after its encoding, language and descriptor, in Latin-1, UTF-16 with a byte order mark, UTF-16BE or UTF-8. Whole-tag
  unsynchronisation (v2.3, where frame sizes count the bytes after it) and frame unsynchronisation and data length
  indicators (v2.4) are undone as it reads. An extended header is skipped. ID3v2.2 and tags at the end of the file are
  not read.
- `.m4a`, `.m4b`, `.mp4`, `.m4p`: `moov/udta/meta/ilst/©lyr/data` of type 1, UTF-8, with `meta` as a full box or not.

Line ends, CR LF, CR or LF, become LF, which the show notes break on; other control characters become spaces; a
byte that neither starts nor continues a UTF-8 character is taken as Latin-1.

**The cap: 8,192 bytes of UTF-8**, cut at a whole character. The longest podcast description on the development
player is 8,648 bytes. In rainbow-emu the show notes ask for the text 0.12 s after the press that opens them, and with
the whole 8,192 bytes Apple has measured and drawn them 0.35 s after it.

**Memory.** The text takes one 8,193-byte block from the core's `alloc` while the step shows. The hook at
`site_music_tick` (`0xd1c58`, in the browse object's tick `0xd1c3c`, about twice a second while something plays, on
any screen) frees it once the screen controller's level has not been the show notes' (`+0x104`, on-enter handler
`0x854` at `+8`) for 500 ms, since Apple asks the lines for their text once more as the screen goes, and says the
lines changed so they measure empty again. If music stops first, the block waits for the next play, the next lyrics
or nothing else. The extension keeps no file open, so it needs no `on_unmount`. Its own image and `.bss` are about
8 KB.

It needs API 1.4, for `alloc`. No hook site is shared: Album Art holds `0x7492c`, Chapters `0x74f0c` and `0x74e74`,
Long Names the marquee's.

## Test

```sh
python3 lyrics/test_lyrics.py
```

On the iPod mini 2G, `RAINBOS_MODEL=ipod-mini-2g` runs it against rainbos-mini, with 1.4.1's script words and IDs from
its `sdk/apple.ld`. The mini's show notes screen shows the title, the length and about two lines of lyrics at a time;
the mini has no Album Art, so the combined runs load Chapters and Long Names only.

It needs what `core/test_e2e.py` needs and takes about three minutes; it runs rainbow-emu as `RAINBOW_EMU` names it,
all its runs at once unless that is a wrapper that queues them. Its disks are testlib's `--podcasts --lyrics`
libraries of 300-second songs, whose Rainbow Test playlist starts with six songs: Short Lyrics, Long Lyrics, UTF-16
Lyrics, UTF-16BE Lyrics, AAC Lyrics and No Lyrics ([testlib's README](https://github.com/rainbos-ipod/rainbos-tools/blob/main/testlib/README.md)). It checks:

- Short Lyrics steps time bar, scrubber, rating, lyrics, time bar;
- each kind of tag shows its lyrics, screens checked by eye;
- Long Lyrics scrolls to its end, cut by the cap, stays past ten idle seconds, and Menu goes back to Rainbow Test;
- No Lyrics, and Short Lyrics with the extension removed, step as stock;
- a podcast's Now Playing, chapter title, show notes and the Select back show as without the extension;
- free heap at the time bar is the same after the second and third visits to the lyrics, within 16 bytes of after the
  first, and the report's tick after the end has `ext.lyrics=0/8193`;
- with Album Art, Chapters and Long Names loaded too, all four load, a long name scrolls in Songs and Now Playing
  shows its art as without Lyrics, the podcast's counter, chapter title and show notes show as without Lyrics, and
  AAC Lyrics, whose album has art, steps to its lyrics and back.

The first visit keeps 172 bytes more than stock's first rating keeps, and a podcast's first show notes 32 bytes more
with Lyrics loaded than without; later visits keep nothing. `LYRICS_WORK` moves the test's output from
`build/lyrics-test`; `LYRICS_RUNS` limits it to some runs.

On the 4G Color (ticket 0237), `test_lyrics_color.py` builds rainbos-color's core and Lyrics for `ipod-4g-color` and
runs the same runs but those with Album Art and Long Names: short, long, utf16, utf16be, aac, none, removed, podcast
and podcast-removed. On 1.2.1 the script words and IDs come from rainbos-color's `sdk/apple.ld`, and the code differs
in four places, behind `RAINBOS_MODEL_IPOD_4G_COLOR`, which rainbos-tools' `build_ext.py` defines: a string object
holds its text at `+4`, so each getter gets a stand-in 4 bytes earlier; the browse object keeps the podcast flag at
`+0x19e0` and the show notes' provider at `+0x19dc`; the music tick has the browse object in r5; and the length
getter holds the provider's string object, provider `+0x50`, in r5 where 3.1.1 holds the provider in r4. The show
notes leave out an empty release date line, so the lyrics start a line higher than on the 4G.

```sh
python3 lyrics/test_lyrics_color.py
```
