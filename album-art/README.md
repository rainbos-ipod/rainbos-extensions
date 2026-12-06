# Album Art

Now Playing shows the playing album's art, 48 x 48 pixels at (4, 39), beside the title, artist and album lines,
which move right to x 56 to 158 and are centred there. A song whose album has no art keeps Now Playing's stock
layout. Ticket [0079](../../../rainbow-ipod-installer/issues/features/0079-album-artwork-in-the-emulator.md), on the
findings of [ticket 0050](../../../rainbow-ipod-installer/docs/research/album-art-on-the-4g-mono.md).

## Where the art comes from

The installer converts it on the computer. `rainbow-installer covers --volume <volume>` reads the pictures
embedded in the music on a mounted player, or a folder shaped like one: ID3v2 `APIC` frames in MP3 and the `covr`
item in MP4. It crops each to a centred square, scales it to 48 x 48, dithers it to the screen's four shades and
writes `RainbOS\art\covers.bin`: a 32-byte header, then 12-byte entries sorted by key, each a 64-bit key and a
picture index, then the 576-byte pictures in the screen's own format. The key is FNV-1a 64 over the album's UTF-16
units, a zero unit and the artist's, each cut to 255 units, so a compilation gets one entry per track artist. The
format is documented in the installer's `album-art` crate. Without the file the extension does nothing.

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
  if the album has art and 2 if not. Apple centres, truncates and clips the text in the frame. The frame stays
  where it is put, so that a long title's scrolling, which redraws the title's frame alone, never erases the
  picture. When the track changes, Apple redraws the lines' whole container, so the stock layout comes back whole.
- `text_drawn`, `0x5bac0`: a text view has drawn its text. After each line, the extension draws the picture with
  Apple's copybits, `0xd6f6c`, into the bitmap the line drew into, at its graphics context's origin, which pushes
  it to the LCD inside Apple's own draw pass.

## What it costs

It allocates nothing after boot: the 576-byte picture, the bitmap structure and the state are `.bss`, 648 bytes,
and the image is about 2.5 KB. In the test the lowest free heap through Now Playing and 24 track changes is
4,648 bytes below the core's alone, inside the 8 KiB margin ticket 0050 set. An album change costs about a dozen
seeks and 12-byte reads and one 576-byte read; the blit about 20,000 instructions.

The art is as current as the last installer run: albums synced since show the stock layout until the installer
writes the file again. A long title scrolls in 103 pixels instead of 157, so more titles scroll.

## Test

```sh
python3 extensions/album-art/test_album_art.py
```

Needs what `core/test_e2e.py` needs and a release build of `rainbow-installer` with the `covers` command. It builds
a 100-track library with `testlib --covers`, exports its volume with `testlib export`, writes `covers.bin` with the
installer, and boots three runs at once, about 30 s: the core with Album Art, the core without it, and Apple's
firmware. Each plays the Rainbow Test playlist paused and presses Next through its 25 songs, which cross albums
with and without art. For each song the test reads which album plays from the iTunesDB and the picture it should
show from `covers.bin`, and checks the picture pixel for pixel and the lines moved; that a song with no art shows
the screen stock shows; that without the extension every screen is stock's; and that the lowest free heap, read
at every allocation and free, is within 8 KiB of the run without it and above 64 KiB.
