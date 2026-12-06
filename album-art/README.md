# Album Art

Now Playing shows the playing album's art, 48 x 48 pixels at (4, 39), beside the title, artist and album lines,
which move right to x 56 to 158 and are centred there. A song whose album has no art keeps Now Playing's stock
layout. A song whose album arrived after the installer last made the art shows a placeholder in the art's place, so
a person knows to run Update Album Art. Ticket
[0079](../../../rainbow-ipod-installer/issues/features/0079-album-artwork-in-the-emulator.md), on the findings of
[ticket 0050](../../../rainbow-ipod-installer/docs/research/album-art-on-the-4g-mono.md); the placeholder is ticket
[0088](../../../rainbow-ipod-installer/issues/features/0088-a-placeholder-for-albums-not-yet-scanned.md).
Update Album Art in Settings makes the missing art on the player, with no computer: ticket
[0089](../../../rainbow-ipod-installer/issues/features/0089-update-album-art-on-the-player.md).

## Where the art comes from

The installer converts it on the computer. `rainbow-installer covers --volume <volume>` reads the pictures
embedded in the music on a mounted player, or a folder shaped like one: ID3v2 `APIC` frames in MP3 and the `covr`
item in MP4. It crops each to a centred square, scales it to 48 x 48, dithers it to the screen's four shades and
writes `RainbOS\art\covers.bin`: a 32-byte header, then 12-byte entries sorted by key, each a 64-bit key and a
picture index, then the 576-byte pictures in the screen's own format. The key is FNV-1a 64 over the album's UTF-16
units, a zero unit and the artist's, each cut to 255 units, so a compilation gets one entry per track artist. The
format is documented in the installer's `album-art` crate. Without the file the extension does nothing.

Version 2 of the file gives every album and artist pair the installer scanned an entry: an album without art gets
picture index `0xffffffff`, "no art". So Now Playing has three cases:

| Entry for the playing album | Now Playing shows |
|---|---|
| A picture index | the picture, lines beside it |
| `0xffffffff`, no art | the stock layout |
| None: the album arrived after the file was made | the placeholder, lines beside it |

A version 1 file has no "no art" entries, so the extension shows the stock layout for every album without an entry
until the installer writes the file again.

## The placeholder

48 x 48, as static data in the extension, drawn like a picture. A dashed dark grey frame around a light grey tile
reads as an empty slot, a black eighth note says what belongs there, and a black refresh arrow, a ring open at the
top right with its head pointing up, says it is still to be made. The light grey tile sets it apart from real
covers, which the converter dithers across all four shades, and from the white screen around it. In the rows
below `.` is white, `:` light grey, `x` dark grey and `#` black; the test compares the screen with these rows.

```text
xx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xx
xx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xx
::::::::::::::::::::::::::::::::::::::::::::::::
::::::::::::::::::::::::::::::::::::::::::::::::
xx::::::::::::::::::::::::::::::::::::::::::::xx
xx::::::::::::::::::::::::::::::::::::::::::::xx
xx::::::::::::::::::::::::::::::::::::::::::::xx
xx::::::::::::::::::::::::::::::::::::::::::::xx
::::::::::::::::::::::::::::::::::::::::::::::::
:::::::::::::::::::###::::::::::::::::::::::::::
xx:::::::::::::::::####:::::::::::::::::::::::xx
xx:::::::::::::::::#####::::::::::::::::::::::xx
xx:::::::::::::::::######:::::::::::::::::::::xx
xx:::::::::::::::::##:::##::::::::::::::::::::xx
:::::::::::::::::::##::::##:::::::::::::::::::::
:::::::::::::::::::##::::##:::::::::::::::::::::
xx:::::::::::::::::##::::##:::::::::::::::::::xx
xx:::::::::::::::::##::::##:::::::::::::::::::xx
xx:::::::::::::::::##:::##::::::::::::::::::::xx
xx:::::::::::::::::##:::##::::::::::::::::::::xx
:::::::::::::::::::##::##:::::::::::::::::::::::
:::::::::::::::::::##:##::::::::::::::::::::::::
xx:::::::::::::::::##:::::::::::::::::::::::::xx
xx:::::::::::::::::##:::::::::::::::::::::::::xx
xx:::::::::::::::::##:::::::::::::::::::::::::xx
xx:::::::::::::::::##:::::::::::::::::::::::::xx
::::::::::::::#######:::::::::::::::::::::::::::
::::::::::::#########:::::::::######::::::::::::
xx:::::::::##########::::::::######:::::::::::xx
xx::::::::###########:::::::###:::::::::#:::::xx
xx::::::::##########:::::::###:::::::::###::::xx
xx::::::::#########::::::::##:::::::::#####:::xx
::::::::::########:::::::::##::::::::#######::::
:::::::::::#####:::::::::::##:::::::#########:::
xx:::::::::::::::::::::::::##::::::::::##:::::xx
xx:::::::::::::::::::::::::##::::::::::##:::::xx
xx:::::::::::::::::::::::::##::::::::::##:::::xx
xx:::::::::::::::::::::::::###::::::::###:::::xx
::::::::::::::::::::::::::::###::::::###::::::::
:::::::::::::::::::::::::::::##########:::::::::
xx::::::::::::::::::::::::::::########::::::::xx
xx::::::::::::::::::::::::::::::::::::::::::::xx
xx::::::::::::::::::::::::::::::::::::::::::::xx
xx::::::::::::::::::::::::::::::::::::::::::::xx
::::::::::::::::::::::::::::::::::::::::::::::::
::::::::::::::::::::::::::::::::::::::::::::::::
xx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xx
xx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xxxx::xx
```

## How it works

At boot `rainbos_init` opens `covers.bin`, checks its header and that seeking in it works, and keeps it open. It
logs `album-art: Now Playing shows art from covers.bin` to `RainbOS/load.txt`, or why it shows none.

Three hooks, sites in `sdk/apple.ld`:

- `np_string`, `0x7492c`: Now Playing's string provider answering a lookup for the title, artist or album. The
  extension keeps the provider, which holds the playing track's artist at `+0x428` and album at `+0x628`, each a
  count of UTF-16 units and the units, as the database stores them.
- `view_draw`, `0x5cd58`: any view about to draw, before Apple clips it to its frame. For the three lines (string
  IDs `0x3320` to `0x3322` at view `+0x1c`, frame right edge 158) it computes the key, finds it by binary search in
  the file when the album has changed, reads the picture, and sets the line's frame left edge at view `+0x5c` to 56
  if the album has art or shows the placeholder and 2 if not. Apple centres, truncates and clips the text in the frame. The frame stays
  where it is put, so that a long title's scrolling, which redraws the title's frame alone, never erases the
  picture. When the track changes, Apple redraws the lines' whole container, so the stock layout comes back whole.
- `text_drawn`, `0x5bac0`: a text view has drawn its text. After each line, the extension draws the picture or the
  placeholder with Apple's copybits, `0xd6f6c`, into the bitmap the line drew into, at its graphics context's origin, which pushes
  it to the LCD inside Apple's own draw pass.

## Update Album Art

A Settings item after Contrast. Choosing it opens a list titled Album Art whose first row shows the progress,
"Album 3 of 6", and then the end, "Done", and whose other rows count the albums added, without art and skipped.
Nothing runs at any other time. Menu stops it and keeps the albums it finished. The work is in
[`update.c`](update.c), the decoder in [`jpeg.c`](jpeg.c).

**In slices.** The work runs from the interface task's event loop, hooked at `site_event`, `0x7cdf0`, the
instruction after the core's own event hook. At the menus the loop gets an event about four times a second. Each
event gets a slice of about 100 ms, then the rows it changed are redrawn, so the screen moves on and Menu is
honoured within a slice. Every step keeps its state in static variables and picks up where the last slice stopped;
the decoder stops between MCUs. In the emulator the slices take about 55 % of the time while a large cover decodes.

**Looking.** It reads `iPod_Control\iTunes\iTunesDB` through Apple's file layer and keeps each album and artist pair
whose key covers.bin lacks, with the first three of its tracks, up to 128 albums a run; past that it says "Done; run
again". Tracks with no album are left out, as the installer leaves them.

**Making.** For each album it opens a track and finds its picture: in an ID3v2.2 to 2.4 tag the front cover, else
the first picture, from `APIC` or `PIC`; in an MP4 file `moov/udta/meta/ilst/covr/data`. A track without a picture
passes to the album's next track, as the installer does. A baseline JPEG is decoded by `jpeg.c`, cropped to a
centred square, averaged to 48 x 48 and dithered with Floyd-Steinberg to the four shades the way the installer's
converter dithers, and the 576 bytes go to `RainbOS\art\update.tmp`. An album none of whose tried tracks has a
picture gets "no art", and the next run does not look at it again. A PNG, a progressive JPEG, an unsynchronised ID3
tag, a song that would not open and any JPEG the decoder refuses are skipped and counted: they get no entry, so a
later run, or the installer, can still make them. The log, `RainbOS\load.txt`, says which and why.

**Writing.** At the end, or when Menu stops it, it writes the whole new file once: the header, the old entries and
the new merged in key order, the old pictures, then the new ones, to `RainbOS\art\covers.new`. Then it copies that
over `covers.bin`, empties `covers.new` and `update.tmp`, and opens `covers.bin` again, so Now Playing shows the new
art at once. Until then `covers.bin` is untouched, so a run cut short leaves it whole. A copy cut short leaves
`covers.new` whole, and the next boot finishes the copy before it opens `covers.bin`. Apple's file layer has no
rename or delete, so the two files stay behind, empty. Without `covers.bin` the run writes one from nothing, if
`RainbOS\art` is there.

**The decoder.** Baseline JPEG only, 8-bit, greyscale or YCbCr at any sampling, with restart markers, in one scan
or one scan a component. It decodes only the luminance and only as much of it as the picture needs: at 1/2, 1/4 or
1/8 scale, the smallest that keeps the square at least 48 pixels, each 8 x 8 block becomes 4 x 4, 2 x 2 or 1 x 1
pixels from the inverse DCT of its first coefficients, and at 1/8 the DC alone. The chrominance is decoded only to
read past it. The pixels go straight into 48 x 48 sums, so the image is never held; a square over 768 pixels at
the scale, a side over 6,144, is refused. A 300-pixel cover decodes at 1/4, a 1,400-pixel one at 1/8. Its
luminance is JPEG's, Rec. 601, where the installer's converter takes Rec. 709 from the decoded colours, and it
averages where the converter scales with Lanczos, so the pictures differ by a few greys: in the test the means of
8 x 8 blocks differ by about 3 greys of 255 on average and at most 10.

**Time,** measured in the emulator, which runs one instruction a cycle at 80 MHz, on covers about the size of ticket
0050's photographs:

| Cover | File | Scale | Work | Start to end |
|---|---:|---|---:|---:|
| 300 x 300, 4:2:0 | 40 KB | 1/4 | 106 ms | 106 ms |
| 1,400 x 1,400, 4:2:0, restarts | 453 KB | 1/8 | 1,021 ms | 1,838 ms |
| 500 x 500, 4:4:4, in an MP4 | 65 KB | 1/8 | 162 ms | 162 ms |

The 1,400-pixel cover is about 82 million instructions, half of ticket 0050's full decode, almost all of it reading
the Huffman codes, which every coefficient needs. Ticket 0048 puts the player at 1.5 to 3 times the emulator's
time, so about 0.2 to 0.3 s for a 300-pixel cover and 1.5 to 3 s of work, 3 to 6 s on the screen, for a 1,400-pixel
one. Writing covers.bin for the test's 20 entries took 17 ms.

## What it costs

It allocates nothing after boot. With Update Album Art the image is 24,420 bytes, about 5 KB of it Now Playing's
part and the placeholder, 7 KB the decoder and 12 KB the rest of Update Album Art, and the `.bss` 14,476 bytes: the
decoder's 48 x 48 sums, 4,608 bytes, which also stage the writes; its Huffman tables, 3,616; the list of albums, 3,072;
the file window, 1,024; quantisation tables, 512; the picture, 576; and the rest. The loader's block for it is 39,104
bytes. Apple's copybits reads its source a word at a time, so the picture and the placeholder are word-aligned; from
an address two bytes off, it swaps the halves of each word.

Extensions load before Apple's read-ahead cache takes its 256 KiB blocks, so the block comes out of the cache, not
out of the menus' heap. On the test library a 32,000-byte extension still left the cache its 95 blocks; Album Art's
block takes it to 94, and the free heap at the menus rises from 1,848,628 bytes to 2,071,212. Which libraries lose a
block depends on what the database takes. The lowest free heap through Now Playing and 24 track changes stays within
the 8 KiB margin ticket 0050 set, and the free heap at the main menu is the same after an Update Album Art run that
makes three pictures as after one that finds nothing to do. An album change costs about a dozen seeks and 12-byte
reads and one 576-byte read; the blit about 20,000 instructions.

Albums synced since the last installer run show the placeholder until the installer writes the file again or the
person runs Update Album Art. A long title scrolls in 103 pixels instead of 157, so more titles scroll.

## Test

```sh
python3 extensions/album-art/test_album_art.py
```

Needs what `core/test_e2e.py` needs and a release build of `rainbow-installer` with the `covers` command. It builds
a 100-track library with `testlib --covers`, exports its volume with `testlib export` and writes `covers.bin` with
the installer. Then it builds the disks from the same library with `testlib --late-album`, two songs of an album
the installer never saw at the end of the Rainbow Test playlist, and boots four runs at once, about 30 s: the core
with Album Art, the same with `covers.bin` rewritten as version 1, the core without Album Art, and Apple's
firmware. Each plays the Rainbow Test playlist paused and presses Next through its 27 songs, which cross albums
with art, without art and added since. For each song the test reads which album plays from the iTunesDB and what
it should show from `covers.bin`, and checks the picture pixel for pixel and the lines moved; that a song whose
album has no art shows the screen stock shows; that the late album shows the placeholder above pixel for pixel,
lines moved; that with the version 1 file every album without a picture shows stock's screen; that without the
extension every screen is stock's; and that the lowest free heap, read at every allocation and free, is within
8 KiB of the run without it and above 64 KiB.

Update Album Art has five more runs on a library with the late album and five late albums with covers, made by
`testlib jpeg` and `testlib --late-cover`: a 300-pixel and a 1,400-pixel baseline JPEG with grain, so their files are
about the size of ticket 0050's photographs, a 500-pixel 4:4:4 JPEG in MP4 songs' `covr`, a progressive JPEG and a
PNG. `covers.bin` is the installer's from before they arrived. Before: Late Cover 1's song shows the placeholder.
Update: boots to Settings, runs Update Album Art with screenshots every 250 ms, then plays Late Cover 1's song, which
shows its new art pixel for pixel. Nothing: the same on a disk whose `covers.bin` the installer made with the late
albums. Stop: presses Menu 700 ms in, while the 1,400-pixel cover decodes. Again: the next boot of the update run's
disk runs it once more. The test checks the progress rows move on and the result stays; that `covers.bin` is whole,
sorted, keeps every old entry and picture, adds three pictures and the late album's "no art", and skips the
progressive JPEG and the PNG, logged with why; that each new picture's 8 x 8 block means are within 8 greys on
average and 24 at most of the installer's picture of the same file; that Menu keeps the two finished albums and
nothing after; that the next run does not look at the album without art again; that a run with nothing new writes
nothing; and that the free heap at the main menu after the run is what it is after the run with nothing to do. It
prints the time per album for the 300- and 1,400-pixel covers. In the emulator, once a song of this library has
played and paused, every open the extension tried failed, so these runs play only after the update.
