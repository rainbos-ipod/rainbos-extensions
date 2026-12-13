# Album Art

Shows the playing album's cover beside the song on Now Playing. The installer makes a small grey copy of each
album's cover ahead of time, so the iPod never opens a large picture while a song plays. For albums you sync later,
choose Settings, then Update Album Art on the iPod, or open the installer and click Make album art again. See
[how album art works](https://github.com/rainbos-ipod/rainbos-ipod-installer#album-art) for where covers come from
and what to do when one is missing or wrong.

## Now Playing

Now Playing shows the playing album's art, 48 x 48 pixels at (4, 39), beside the title, artist and album lines,
which move right to x 56 to 158 and are centred there. A song whose album has no art keeps Now Playing's stock
layout. A song whose album arrived after the installer last made the art shows a placeholder in the art's place, so
a person knows to run Update Album Art. It builds on the findings of
[ticket 0050](https://github.com/rainbos-ipod/rainbos-4g/blob/main/docs/research/album-art-on-the-4g-mono.md). Update Album Art in Settings makes the
missing art on the player, with no computer, from iOpenPod's thumbnails and JPEG and PNG covers.

## Where the art comes from

The installer converts it on the computer. `rainbow-installer covers --volume <volume>` reads the pictures
embedded in the music on a mounted player, or a folder shaped like one: ID3v2 `APIC` frames in MP3 and the `covr`
item in MP4. It crops each to a centred square, scales it to 48 x 48, dithers it to the screen's four shades and
writes `RainbOS\art\covers.bin`: a 32-byte header, then 12-byte entries sorted by key, each a 64-bit key and a
picture index, then the 576-byte pictures in the screen's own format. The key is FNV-1a 64 over the album's UTF-16
units, a zero unit and the artist's, each cut to 255 units, so a compilation gets one entry per track artist. The
format is documented in the installer's `album-art` crate. Without the file the extension does nothing.

An album's picture comes from the first of these that one of its songs has, on the computer and on the player alike
(ticket 0157):

1. A thumbnail iOpenPod wrote. For a player without native artwork, as the 4G mono is, iOpenPod keeps each song's
   cover as a 320 x 320 RGB565 thumbnail, format F1060, in `iPod_Control\Artwork\F1060_1.ithmb`, listed in
   `iPod_Control\Artwork\ArtworkDB`. It makes the thumbnail from the song's embedded cover or a folder image such as
   `cover.jpg`, and an edit of the art in iOpenPod changes only the thumbnail, so the thumbnail is what iOpenPod shows
   and the file's cover can be stale; the files it converts hold no cover at all. The first song of the album, in the
   iTunesDB's order, that has one gives the picture. Another RGB565 layout in ArtworkDB is read the same way when a
   song has no F1060.
2. A picture embedded in a song: the front cover, then the others, as the installer and Update Album Art each try
   them. Songs synced by Apple's software have no thumbnails, so they always take this.

Folder images are not on the player; they reach it only through iOpenPod's thumbnails. covers.bin keeps one picture
for each album and artist.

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

Now Playing's hooks, sites in `sdk/apple.ld`:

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
The extension also gives the core's `on_unmount` (API 1.7, ticket 0125) a function. When a computer has set the
player's configuration over USB, 3.1.1 is about to unmount the data volume for disk mode, and `0xbb7fc` retries every
millisecond while any file on the volume is open, so the open `covers.bin` kept the player on "Do not disconnect."
with its no-entry sign and the computer never saw the disk.
The core calls the function there, in the interface task; it closes the file, and Now Playing opens it again at its
next draw, so a `covers.bin` the computer replaced is the one read. `core/test_usb.py` plugs USB in with every
extension loaded. Until 1.1 the extension hooked that moment, `0xbb804`, itself; the core holds it now.

The `event` hook belongs to Update Album Art, below.

## Update Album Art

A Settings item after Contrast. Choosing it opens a screen titled Album Art that shows the progress, "Album 3 of 6",
and then says what happened in sentences, each starting a line: "12 new albums. Added art for 9. 1 has no art. Could
not read 2, which the installer on a Mac reads.", naming only the counts that are not 0, or, when every album already
has an entry, "Every album is already checked. 16 have art. 12 have none.", counting covers.bin's entries, since
albums can share one picture (ticket 0156). Of the albums it could not read, it says how many the installer on a Mac
reads: progressive and CMYK JPEGs, interlaced PNGs, and pictures too large for the player's memory or over 16 million
pixels; the log names each album and why. The screen has six lines, so the formats are named here and in the log. Nothing on it is a row: nothing
is highlighted, and Select and the wheel do nothing. Nothing runs at any other time. Menu stops it and keeps the albums it finished; a USB connection stops it and
keeps none (see below). The work is in [`update.c`](update.c), the decoders in
[`jpeg.c`](jpeg.c) and [`png.c`](png.c).

**In slices.** The work runs from the interface task's event loop, hooked at `site_event`, `0x7cdf0`, the
instruction after the core's own event hook. At the menus the loop gets an event about four times a second. Each
event gets a slice of about 100 ms, then the text is drawn again if it changed, so the screen moves on and Menu is
honoured within a slice. Every step keeps its state in static variables and picks up where the last slice stopped;
the JPEG decoder stops between MCUs, the PNG decoder between rows. In the emulator the slices take about 55 % of the time while a large cover decodes.

**The screen.** It is a copy of Apple's About screen, which is a title over a scroll view of text lines with no rows
to choose. Apple builds every screen at boot from the `View` resources under the screen container, View `0x250d`,
and pushes one by its ID, so `update_init` adds Views through the core's `replace_resource` (API 1.5): `0x6101`,
About's screen `0x2630` with its scroll view `0x2632` swapped for `0x6102`; `0x6102`, that scroll view with its
content `-0xe4` swapped for `0x6103`; `0x6103`, the first part of `-0xe4` alone, About's text `0x2633`, swapped for
`0x6100`; and `0x6100`, six lines of text the width of the screen, each made as About's first line, the iPod's name,
is made (element class `0x1580`, string from commander `0x3300`), but left-aligned (style `0x2576`) as its labels
are. The container gets one more entry, a copy of About's naming `0x6101`. Choosing the item does what About's
action, bytecode `0x76e`, does: it sets the title (`0x1ba10`, `0x1b848`) and an on-enter handler, which pushes the
screen (`0x74a`) and calls the list's member `0x98` (`0x1b9d0`) with the text's View, as About's `0x76f` does with
`0x2633`. It saves Play/Pause, Menu and Select on Settings with `0x1b9e0`, as the core's lists do, binds Menu to a
function that stops the run and goes back (`0x744`), and binds Select to one that does nothing, so Settings' handler
does not run under it. Each line's string is a registered string ID whose text is a buffer the extension rewrites;
the browse object does not know the ID and Apple's resource lookup answers with the line, and telling the browse
object the string changed, its vtable word `+0x48` with `'Str '`, draws the line again. Lines wrap at spaces by an
estimate of each character's width in Apple's font, as measured on the screen, since Apple ends a line that does
not fit with an ellipsis. The screen shows About's scroll bar, drawn as About's is; with the text fitting the screen
the wheel moves nothing. A way out other than Menu, Play/Pause's Now Playing for one, leaves the run going until it
ends. If any of Apple's Views is not as stock, the item is not added and `load.txt` says so.

**Looking.** It reads `iPod_Control\iTunes\iTunesDB` through Apple's file layer and keeps each album and artist pair
whose key covers.bin lacks, with its tracks, up to 128 albums and 768 tracks a batch; an album that arrives once
either is full waits for the next batch. Tracks with no album are left
out, as the installer leaves them. With more albums than a batch holds, it makes the batch, writes it to covers.bin
and looks again from the first track, leaving out the albums it has and the ones it skipped this run, up to 256, so
albums it cannot read never crowd out the ones after them (ticket 0156); only past 256 skipped albums does it say
"Run again for more."

**Making.** For each album it opens a track and tries each of its pictures until one decodes (ticket 0156): in an
ID3v2.2 to 2.4 tag the front covers, then the other pictures in the tag's order, from `APIC` or `PIC`, leaving out
pictures given as a link, `-->`, and reading past a description of any length; in an MP4 file each `data` atom of
`moov/udta/meta/ilst/covr` in turn. So a broken front cover, or a BMP first in `covr`, no longer hides a good picture
after it. A track with none that decodes passes to the album's next track, every track of the album in turn, until
the album has had 8 s of work; songs left untried then, or past the batch's 768 tracks, make the album skipped rather
than "no art". iTunes wrote ID3v2.4 frame
sizes as plain integers rather than syncsafe for years; when syncsafe sizes do not step from one frame ID to the
next, ending at padding or the tag's end, and plain ones do, it reads them plain, as mutagen does (ticket 0155). A track without a picture
passes to the album's next track, as the installer does. A baseline JPEG is decoded by `jpeg.c` and a PNG by
`png.c`, cropped to a centred square, averaged to 48 x 48 and dithered with Floyd-Steinberg to the four shades the
way the installer's converter dithers, and the 576 bytes go to `RainbOS\art\update.tmp`, each at its own place,
so a write that falls short fails its album and shifts no other. An album none of whose
tried tracks has a picture gets "no art", and the next run does not look at it again. A progressive or CMYK JPEG,
an interlaced PNG, a PNG whose window the heap cannot lend, an unsynchronised ID3 tag, a song that would not open and any picture the decoders refuse are skipped and counted under "Could not
read": they get no entry, so a later run, or the installer, can still make them. The log, `RainbOS\load.txt`, says
which album and why, such as "Late Cover 4: skipped, a progressive JPEG". A progressive JPEG needs every
coefficient of the image held until its last scan, hundreds of kilobytes for a large cover, so the player leaves
it to the installer.

**Damaged files.** Nothing a song holds can crash the player, overrun memory or hold a run (ticket 0153). A picture
of more than 16 million pixels, 4,096 x 4,096, is refused before it decodes, so a huge picture never takes minutes.
A JPEG Huffman table with more codes of a length than fit, a deflate block whose code lengths break off, or a
coefficient beyond what 8-bit samples give marks the picture broken, and a picture 1 pixel wide or high decodes as
any other. A tag frame whose size runs past the tag, or wraps past the end of memory, ends the tag.

**iOpenPod's thumbnails** (ticket 0157). Looking keeps each track's link to ArtworkDB as iOpenPod's reader follows
it: the image ID at the `mhit`'s +0x160 when its header reaches that far and it is not 0, else its database ID at
+0x70 (the 4G mono's `mhit` is 0x148 bytes, so the database ID). Before making, it reads ArtworkDB once a batch:
`mhfd`, its `mhsd` of type 1 (u16 at +0x0c), whose `mhli` counts at +8 the `mhii` after it; an `mhii` has its image
ID at +0x10 and its track's database ID at +0x14, and an `mhod` of type 2 for each picture, holding an `mhni` with
the format at +0x10, the offset in the file at +0x14, the length at +0x18 and the height and width at +0x20 and
+0x22, and under it an `mhod` of type 3 naming the file, `:F1060_1.ithmb`, in UTF-16. It takes F1060, else the
largest layout whose length is its height times rows of 2 x width to 2 x width + 64 bytes. An album with a thumbnail
reads it a row at a time into the same 48 x 48 sums, about 0.2 s of work in the emulator, with no decoder; a
thumbnail that will not read gives way to the album's embedded covers. Without ArtworkDB in `iPod_Control\Artwork`
it reads none; with one that will not open, it tries again at the next four events and then stops the run with
"Could not read the thumbnails. Try again later.", rather than make art from covers that may be stale.

**Writing.** At the end, or when Menu stops it, it writes the whole new file once: the header, the old entries and
the new merged in key order, the old pictures, then the new ones, to `RainbOS\art\covers.new`. Then it copies that
over `covers.bin`, empties `covers.new` and `update.tmp`, and opens `covers.bin` again, so Now Playing shows the new
art at once. Until then `covers.bin` is untouched, so a run cut short leaves it whole. A copy cut short leaves
`covers.new` whole, and the next boot finishes the copy before it opens `covers.bin`. Apple's file layer has no
rename or delete, so the two files stay behind, empty. Without `covers.bin` the run writes one from nothing.

**Without `RainbOS\art`** (ticket 0201). Apple's open does not make a missing folder: on FAT32 in rainbow-emu,
version 1.3 could not write `update.tmp` and the run ended with "Could not write the art." So before the run opens
`update.tmp` it lists `RainbOS`, and if `art` is not there it makes it with Apple's mkdir, `0xa2fe0`
(`(vol, path, notify)`, 0, or -22 when the folder is there), and logs "made RainbOS\art". Apple's own routine at
`0x30008` calls it before it writes a file into a folder that may be missing, and takes -22 as success. It passes
notify 1, which posts a message with the volume; its other call, at `0xe73c0`, passes 0, and so does Album Art.
`sdk/apple.ld` does not name it yet, so the extension calls the address. A Mac-formatted player differs from a FAT32
one in two more ways the run meets (both found in rainbow-emu): listing a folder that is not there fails on HFS+
where FAT32 lists it as empty, so a folder that will not list counts as no `covers.bin` when `RainbOS` lists no
`art`; and on HFS+ a seek in an empty file answers 1, which the first picture's seek in the new `update.tmp` meets.
A seek past the end fails on HFS+ (-7), where FAT32 stops at the end; the run never seeks past the end.

**File sizes on HFS+** (ticket 0204). The empty file is one case of a wider rule, measured in rainbow-emu: Apple's
HFS+ seek answers 1, not the position, when the target is the end of a file whose size is a whole number of
allocation blocks, 4,096 bytes on the volumes tested, and the empty file included. It still moves there. Every other
seek answers the position. Version 1.4 before this ticket took sizes from a seek to the end, so iOpenPod's
1,024,000-byte `F1060_1.ithmb` read as 1 byte long and its albums fell back on their songs' covers, and the 65th
picture's seek in `update.tmp`, to 36,864 bytes, nine blocks, failed with every one after it. `file_size()` now
takes a 1 from the seek to the end as 0, 1 or whole blocks: a seek to 0 answers 1 only in an empty file, and a
1-byte file will not read at offset 1. For whole blocks it doubles a count of 512-byte sectors until the seek
answers -7, then halves the gap until it answers 1: at most 25 seeks for a 1 MB file. It does not assume the block
size, only that it is a whole number of sectors. The `.ithmb`, an MP4 song, `covers.bin` and `covers.new` all take
their size from it. `seek_to()`, for the picture's place in `update.tmp`, takes 1 as the position when the target is
a whole number of sectors; on FAT32 a seek answers 1 there only in a file 1 byte long, which Album Art never writes.

**Keeping the art** (ticket 0154). Apple's open fails with -12 for a file that is not there, and with -12, -19 or -1
at times for one that is, so a failed open of `covers.bin` alone does not mean there is none: the run lists
`RainbOS\art` with `apple_opendir` and `apple_readdir`, and writes from nothing only when `covers.bin` is not in it.
Otherwise it tries the open again at each of the next four events, then gives up with "Could not read the art file.
Try again later." and writes nothing. A `covers.bin` of a version it does not know, or not a `covers.bin` at all, it
leaves alone: "The art file is from a newer Album Art. Update RainbOS." Before it writes `covers.new` it takes
FNV-1a 64 of the `covers.bin` it read, as it copies it, and keeps that in `RainbOS\art\covers.base`; a whole
`covers.new` is copied over `covers.bin` only while `covers.bin` still has that print, so one left from a copy cut
short never replaces a file the installer wrote since. One whose `covers.bin` will not read to check stays for the
next open; one made from another file is emptied. A `covers.bin` whose size is not what its header says is one a
copy left partway, so `covers.new` is copied over it whatever its print, and until a copy finishes `covers.bin` is
not opened. The installer deletes `covers.new` and `update.tmp` when it
writes `covers.bin`. Choosing Update Album Art while a run goes on, after leaving its screen another way than Menu,
shows the run's screen and leaves the run as it is. From disk mode's unmount until the next run or Now Playing
draw, nothing opens a file: a write of `covers.new` the unmount cuts into ends there, and the run says "Stopped for
a USB connection."

**A USB connection.** A computer taking the player over USB stops a run where it is. The core calls
the extension through `on_unmount` just before disk mode unmounts the data volume, which waits while any file on it
is open: the run closes the song, the iTunesDB, `update.tmp` and `covers.new`, empties `update.tmp`, keeps none of
the albums it made, and logs "stopped for a USB connection while looking" or "while making art". `covers.bin` stays
as it was, since writing the finished albums would hold the computer for as long as a whole `covers.bin` takes; the
next run makes them again. The unmount comes in the interface task between two of the run's slices, so a write of
`covers.bin`, which takes one slice, finishes before it. Should it come inside a slice, from a wait in Apple's file
layer, every file is closed all the same, and a `covers.new` cut short is either whole, and the next open of
`covers.bin` finishes the copy, or not, and nothing copies it. Album Art closes `covers.bin` at the same moment and
opens it again before the next run, which would otherwise find every album new.

**The decoder.** Baseline JPEG only, 8-bit, greyscale or YCbCr at any sampling, or RGB, with restart markers, in
one scan or one scan a component. A JPEG that runs out of data before its last MCU, or has no end marker after its
scan or as the data's last bytes but for a little padding, is broken, not art, so a cut-off file never makes a
half-grey picture. An RGB JPEG, Adobe's APP14 with transform 0 or, without it and without JFIF, components named R,
G and B, has its three components in one scan at 1 x 1 mixed by Rec. 709 weights as the PNG decoder mixes them;
any other RGB layout is refused. It decodes only the luminance and only as much of it as the picture needs: at 1/2, 1/4 or
1/8 scale, the smallest that keeps the square at least 48 pixels, each 8 x 8 block becomes 4 x 4, 2 x 2 or 1 x 1
pixels from the inverse DCT of its first coefficients, and at 1/8 the DC alone. The chrominance is decoded only to
read past it. The pixels go straight into 48 x 48 sums, so the image is never held; a square over 768 pixels at
the scale, a side over 6,144, is refused. A 300-pixel cover decodes at 1/4, a 1,400-pixel one at 1/8. Its
luminance is JPEG's, Rec. 601, where the installer's converter takes Rec. 709 from the decoded colours, and it
averages where the converter scales with Lanczos, so the pictures differ by a few greys: in the test the means of
8 x 8 blocks differ by about 3 greys of 255 on average and at most 10.

**The PNG decoder.** Colour types 0, 2, 3, 4 and 6, grey, RGB, palette, grey with alpha and RGBA, at 8 bits, and at
16 bits by each sample's high byte; grey and palettes also at 1, 2 and 4 bits a pixel, unpacked from each byte. Transparency, an alpha channel or a palette's `tRNS`, is put on white, as the
installer puts it. It inflates the image data a
byte at a time, stored, fixed-Huffman and dynamic-Huffman blocks across any number of IDAT chunks, the literal code
read through a 9-bit table and longer codes a bit at a time. Each byte undoes its row's filter, none, sub, up,
average or Paeth, in place over the row above, and each finished pixel's grey, Rec. 709 as the converter weighs it,
goes straight into the same 48 x 48 sums the JPEG decoder fills, so the image is never held. A square over 768
pixels adds each pixel at 1/4, 1/16 or 1/64 of its grey to the pixel it falls in at 1/2, 1/4 or 1/8 scale, which
keeps the sums in 16 bits, and carries what the division drops to the next pixel, so a white picture stays white; a side over 6,144 pixels is refused. In the test the means of 8 x 8 blocks differ from
the installer's by 1.2 to 2.1 greys on average and at most 6.5.

Inflate has to keep the last stretch of what it wrote, up to 32 KiB: a match can copy from that far back. The
stream's header declares the window its encoder used, and zlib, which most programs use, declares 32 KiB for any
image larger than that, so skipping PNGs whose window does not fit a small static buffer would skip nearly all of
them. Undoing the filters also needs the row above, up to 49,152 bytes for 6,144 RGBA pixels at 16 bits. So
`png.c` borrows both from Apple's heap through the core's `alloc` (API 1.4), which counts them against Album Art in
the core's report, when a PNG starts and gives them back with `free` when it ends, is refused or Menu stops the run: the window the header declares, or less when the whole
image data is smaller, and one row. A 300-pixel RGB cover borrows 33,668 bytes for about a second; the heap at the
menus has about 2 MB free. A PNG the heap cannot lend that much to is skipped and counted. Its code tables, 2,304
bytes, use the memory of the JPEG decoder's Huffman and quantisation tables, a union in `album_art.h`, since only
one decoder runs at a time.

**Time,** measured in the emulator, which runs one instruction a cycle at 80 MHz, on covers about the size of ticket
0050's photographs:

| Cover | File | Scale | Work | Start to end |
|---|---:|---|---:|---:|
| 300 x 300, 4:2:0 | 40 KB | 1/4 | 106 ms | 106 ms |
| 1,400 x 1,400, 4:2:0, restarts | 453 KB | 1/8 | 1,021 ms | 1,838 ms |
| 500 x 500, 4:4:4, in an MP4 | 65 KB | 1/8 | 162 ms | 162 ms |
| PNG 150 x 200, grey and alpha, Paeth | 3 KB | 1/1 | 106 ms | 106 ms |
| PNG 300 x 300, RGB, grain, five filters | 194 KB | 1/1 | 672 ms | 1,797 ms |
| PNG 200 x 200, grey 16-bit, fixed codes | 18 KB | 1/1 | 145 ms | 145 ms |
| PNG 120 x 120, palette, stored blocks | 15 KB | 1/1 | 53 ms | 53 ms |
| PNG 256 x 256, RGBA 16-bit, in an MP4 | 212 KB | 1/1 | 826 ms | 2,238 ms |
| PNG 780 x 820, grey | 19 KB | 1/2 | 1,270 ms | 3,613 ms |

The 1,400-pixel cover is about 82 million instructions, half of ticket 0050's full decode, almost all of it reading
the Huffman codes, which every coefficient needs. Ticket 0048 puts the player at 1.5 to 3 times the emulator's
time, so about 0.2 to 0.3 s for a 300-pixel cover and 1.5 to 3 s of work, 3 to 6 s on the screen, for a 1,400-pixel
one. A PNG's time goes with its pixels' bytes rather than its file: about 1.6 to 2.5 ms of work for each 1,000 bytes
of image data, every byte inflated and unfiltered, so 0.7 s for a 300-pixel RGB cover, 1 to 2 s on the player. Writing
covers.bin for the test's 20 entries took 17 ms.

## What it costs

Now Playing allocates nothing after boot; Update Album Art borrows a PNG's window and row only while the PNG
decodes. With PNG covers the image is 29,924 bytes, about 5 KB of it Now Playing's part and the
placeholder, 7 KB the JPEG decoder and the shared sums and dither, 5 KB the PNG decoder and 12 KB the rest of Update
Album Art, and the `.bss` 14,580 bytes: the decoders' 48 x 48 sums, 4,608 bytes, which also stage the writes; the
decoders' tables, 4,128, JPEG's Huffman and quantisation tables or PNG's codes, palette greys and literal table; the
list of albums, 3,072; the file window, 1,024; the picture, 576; and the rest, of which the PNG decoder's state is
92. The loader's block for it is 44,712 bytes.

The core's report
shows these figures on every boot. Calling the core's `alloc` instead of Apple's allocator made the image 29,940
bytes and the block 44,728. `heap.txt` gives the image, `.bss`, trampolines and block, and each sample
`ext.album-art=` the heap it holds now and the most it has held. In the update test's run the samples read 0/0 until
Update Album Art is chosen, 33,668/33,668 at 20 s while the 300-pixel RGB PNG decodes, and 0/34,816 from then on:
the 256-pixel RGBA PNG's 32 KiB window and 2,048-byte row were the most it borrowed.

| | Image | `.bss` | Loader block | Free heap at the main menu |
|---|---:|---:|---:|---:|
| JPEG only | 24,420 | 14,476 | 39,104 | 2,067,280 |
| JPEG and PNG | 29,924 | 14,580 | 44,712 | 2,061,684 |
| The screen of text | 33,752 | 22,776 | 56,788 | 2,046,628 |
| 1.3, the audit's fixes | 47,960 | 34,624 | 82,792 | 2,020,460 |

The screen of text adds 8,196 bytes of `.bss`, 6,800 of them the copy of Apple's screen container,
and Apple builds the extra screen at boot. Version 1.3 (tickets 0153 to 0157) adds about 14 KB of code, for trying
every picture and song, batches, RGB JPEGs, low-bit PNGs and thumbnails, and 11,848 bytes of `.bss`: the batch's
track list, 768 tracks of 11 bytes each with their ArtworkDB links, 8,544; the albums' thumbnails, 1 KB more of the
album list; and the albums skipped this run, 2,048. The block still comes out of the read-ahead cache's leftover;
the free heap at the main menu is 26,168 bytes lower than with 1.2's screen of text, and the lowest free heap
through Now Playing stays within ticket 0050's margin. Version 1.4 (ticket 0201) adds 464 bytes of code, an image
of 48,424 bytes and a loader block of 83,116, for making `RainbOS\art` and for HFS+'s answers to a seek in an empty
file. Reading file sizes right on HFS+ (ticket 0204) adds 344 bytes: an image of 48,768 bytes, and a loader block of
83,600 where the same core gave 83,256 before it.

The free heap is on the update test's library with its eleven late albums, after choosing English; without the
extension it is 1,844,824, so Apple's read-ahead cache still gives up the same one block and the extra 5,600 bytes
come out of what that block left over. Apple's copybits reads its source a word at a time, so the picture and the placeholder are word-aligned; from
an address two bytes off, it swaps the halves of each word.

Extensions load before Apple's read-ahead cache takes its 256 KiB blocks, so the block comes out of the cache, not
out of the menus' heap. On the test library a 32,000-byte extension still left the cache its 95 blocks; Album Art's
block takes it to 94, and the free heap at the menus rises from 1,848,628 bytes to 2,071,212. Which libraries lose a
block depends on what the database takes.

**The cache's share** (ticket 0205). Left to chance, the block costs the cache a block only when the free heap
before the cache fills sits less than the block's size past a whole number of cache blocks; otherwise it costs the
heap the cache leaves. On the test's 100-track library FAT32 lost a cache block, 95 to 94, and the lowest free heap
through Now Playing was 174,416 bytes above the run without Album Art. On HFS+, whose driver holds 109,496 bytes more
of the heap by the import, the cache kept its 94 blocks and the lowest free heap was 88,296 bytes below, against the
8 KiB margin. Album Art's open `covers.bin` is not the cause: measured at the import, the handle holds 588 bytes on
FAT32 and 1,364 on HFS+. So `rainbos_init` takes a share of a cache block from Apple's allocator, 256 KiB less
80 KiB, 180,224 bytes, which with the block makes a little more than one cache block. The cache, filling after the
import, then always takes at least one block fewer. At its first event after the free heap drops below 4 MiB, which
it does only once the cache has filled, Album Art gives the share back and logs "gave back its share of a cache
block". On the same library both formats now lose one cache block, 256 KiB of the 24 MB read-ahead, and the lowest
free heap is 1,837,932 bytes on HFS+, 173,440 above the run without Album Art, and 1,703,568 on FAT32, 174,288 above.
The share is Apple's allocator's rather than the core's `alloc`, so the report counts no heap against Album Art for
it. Should the block shrink below 80 KiB, the two would make less than a cache block and the chance would come back
for some libraries; the heap test checks that the cache gives up a block. The share adds 248 bytes of code and 4 of
`.bss`.

The lowest free heap through Now Playing and 24 track changes stays within
the 8 KiB margin ticket 0050 set, and the free heap at the main menu after an Update Album Art run that makes nine
pictures, six from PNGs, is within about 100 bytes of that after one that finds nothing to do. That gap is Apple's:
it is 68 bytes with the PNG memory made static for a trial, so the heap untouched by the extension. An album change costs about a dozen seeks and 12-byte
reads and one 576-byte read; the blit about 20,000 instructions.

Albums synced since the last installer run show the placeholder until the installer writes the file again or the
person runs Update Album Art. A long title scrolls in 103 pixels instead of 157, so more titles scroll.

## Test

```sh
python3 album-art/test_album_art.py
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
extension every screen is stock's; that the lowest free heap, read at every allocation and free, is within
8 KiB of the run without it and above 64 KiB; and, from the core's report, that the read-ahead cache took at least
one block fewer than without Album Art and Album Art gave its share back.

`NoArtFolderInEmulator` (ticket 0201) builds a 20-song library and Late Cover 1, a 300-pixel JPEG, with Album Art
and no `RainbOS/art`, twice: testlib's FAT32 disk, and the same files in an HFS+ volume made by `hdiutil create -fs
HFS+` behind an Apple partition map with 512-byte blocks and the firmware in `Apple_MDFW`, as a Mac lays out a 4G.
Both boot, run Update Album Art and play Late Cover 1's song. The test checks that each logs no `covers.bin` at boot
rather than a failed open, writes a whole `covers.bin` with the one picture and empties `covers.new` and
`update.tmp`, shows that picture on Now Playing pixel for pixel, and that both volumes end with the same file; and
that `fsck_hfs -n` finds the HFS+ volume OK after the run. It reads the HFS+ volume back by attaching it read-only
with `hdiutil`, so it needs macOS and is skipped without it.

Update Album Art has five more runs on a library with the late album and eleven late albums with covers, made by
`testlib jpeg`, `testlib png` and `testlib --late-cover`: PNGs of every colour type, grey with alpha (Late Cover 1),
RGB with grain and the five filters in turn, grey at 16 bits in fixed-Huffman blocks, a palette in stored blocks,
RGBA at 16 bits in MP4 songs' `covr`, and a 780 x 820 grey one decoded at 1/2; a 300-pixel and a 1,400-pixel
baseline JPEG with grain, so their files are about the size of ticket 0050's photographs, and a 500-pixel 4:4:4 JPEG
in MP4 songs; and a progressive JPEG and an interlaced PNG, which it skips. `covers.bin` is the installer's from
before they arrived. Before: Late Cover 1's song shows the placeholder. Update: boots to Settings, runs Update Album
Art with screenshots every 500 ms, then plays Late Cover 1's song, which shows the art made from its PNG pixel for
pixel. Nothing: the same on a disk whose `covers.bin` the installer made with the late
albums. Stop: presses Menu 700 ms in, while the 1,400-pixel cover decodes. Again: the next boot of the update run's
disk runs it once more. The test checks the progress moves on and the result stays; that the result says in
sentences what was added, what has no art and what could not be read, or, with nothing new, that every album is
already checked with covers.bin's counts, as `load.txt` logs what the screen says; that no line of the result is a
black highlight bar and Select and a turn of the wheel leave the screen as it was; that `covers.bin` is whole,
sorted, keeps every old entry and picture, adds nine pictures and the late album's "no art", and skips the
progressive JPEG and the interlaced PNG, logged with why; that every PNG is decoded at its scale; that each new picture's 8 x 8 block means are within 8 greys on
average and 24 at most of the installer's picture of the same file; that Menu keeps the two finished albums and
nothing after; that the next run does not look at the album without art again; that a run with nothing new writes
nothing; and that the free heap at the main menu after the run is within 256 bytes, less than any PNG borrows, of
what it is after the run with nothing to do; and, from the core's report, that the heap Album Art holds changes
while the run borrows, is 0 after it, and at most was a PNG's 32 KiB window and widest row. It prints the time per album for the PNGs and the 300- and
1,400-pixel JPEGs. In the emulator, once a song of this library has
played and paused, every open the extension tried failed, so these runs play only after the update.

`AuditCasesInEmulator` runs Update Album Art once on a 30-song library with a late album for each of the audit's
hard cases, made by [`pictures.py`](pictures.py) from generated pixels and by `testlib jpeg`: fourteen 1,400-pixel
JPEGs, so the run lasts about 22 s; a PNG and a JPEG 1 pixel square; two songs whose ID3v2.4 tag has plain
frame sizes, files made here that the test points the database at; a JPEG cut off, which it skips; a white PNG of
1,600 pixels decoded at 1/4; a half-transparent RGBA PNG; an Adobe RGB JPEG; two songs whose front cover is cut off and whose second picture is
good; two whose picture has a 380-byte description; and an album of four songs whose first three hold no picture,
made by giving a second case's songs its name; and three albums with thumbnails in an ArtworkDB laid out as
iOpenPod writes it, linked by testlib's database IDs: one whose files hold no cover, one whose files hold another,
stale cover, and one whose thumbnail is on its second song. It checks the result's sentence counts the albums.

`ManyNewAlbumsInEmulator` (ticket 0204) runs Update Album Art on a 30-song library with the installer's
`covers.bin` and 70 late albums, each a flat grey 64-pixel PNG, neighbours' greys far apart. 64 pictures fill
`update.tmp` to nine 4,096-byte blocks, so on HFS+ the 65th picture's seek lands on the end of a file a whole number
of blocks long. It checks `covers.bin` is whole and every late album has a picture of its own grey. The load log
stops at 4 KiB, partway through the albums' lines, so the test reads the result from `covers.bin`. The audit cases'
`F1060_1.ithmb` is 1,024,000 bytes, 250 blocks, so on HFS+ they also read a block-sized thumbnail file.

`IOpenPodLibraryInEmulator` runs Update Album Art on a library iOpenPod's own library API writes for a 4G mono,
[`iopenpod_library.py`](iopenpod_library.py): its iTunesDB, ArtworkDB, `F1060_1.ithmb` and songs, four albums whose
art is only in the thumbnails, one with a stale cover in its files. It checks every song's album gets its
thumbnail's picture. It needs an iOpenPod checkout in `IOPENPOD_SRC` and a Python with its dependencies, Pillow and
mutagen, in `IOPENPOD_PYTHON`, and is skipped without them. It checks each picture's 8 x 8 block means
against the source's, within the same tolerance. The disk also holds Hold Menu and a whole `covers.new` made from an
older `covers.bin`: the test checks the installer's file keeps every entry, and that holding Menu mid-run, which
leaves without Menu's handler, then choosing Update Album Art again shows the run at its album and one run's result.

```sh
python3 album-art/test_native.py
```

[`harness.c`](harness.c) builds the player's code natively with clang's address and undefined-behaviour sanitizers,
over files held in memory: `album_art.c` and `update.c` included for their statics, `jpeg.c` and `png.c` linked.
`test_native.py` builds it and feeds it files `pictures.py` makes: each defect the decoders' audit found (a 1-pixel
picture, a Huffman table with too many codes, deflate code lengths that break off after a JPEG left its tables, an
ID3 frame size that wraps, a huge picture); whole runs over a volume in memory, with an open of `covers.bin`
that fails at boot and once more, one that never opens, none at all, a newer version, a stale `covers.new`, a copy
over `covers.bin` cut short and finished at the next boot, and disk mode unmounting inside the write; ticket 0201's
volume without `RainbOS\art`, as FAT32 and as HFS+ (`--hfs`: a missing folder will not list, no file opens for
writing in one, a seek to the end of a file a whole number of 4,096-byte blocks long, the empty file included,
answers 1), and an empty `covers.bin` beside a whole `covers.new` on HFS+; ticket 0204's files a whole number of
blocks long, as FAT32 and as HFS+ (a `covers.bin` beside a stale `covers.new`, a run whose new `covers.bin` comes
out 8,192 bytes, the same `covers.new` copied at the next boot, an MP4 song, 70 new albums, and iOpenPod's
1,024,000-byte `.ithmb`); ticket 0155's
pictures (ID3v2.4 with plain and syncsafe sizes, JPEGs cut off or without an end marker, separate scans, a white
3,200-pixel PNG at 1/8, transparency by alpha at 8 and 16 bits and by `tRNS`, RGB JPEGs, a short write to
`update.tmp`), each compared with the source's block means; ticket 0156's (each picture in a file tried, front
cover first, past a broken one, a link, a BMP or a progressive JPEG; descriptions of 300 to 1,500 bytes; albums
whose first 3 or 19 songs hold no picture; 140 albums it skips before 3 it can make, all in one run; the result's
counts and how they fit the screen; PNGs of 1, 2 and 4 bits); ticket 0157's thumbnails (linked by database ID
and by image ID, over a stale embedded cover, on a second song, an `.ithmb` cut short, another track's `mhii`, a
layout whose size is not RGB565's, and an F1017 layout alone); and a bounded fuzz run of 3,000 mutations of each of nine seed files
through the tag readers and decoders. It takes a few seconds and needs only clang.
