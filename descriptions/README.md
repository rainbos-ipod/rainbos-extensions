# Podcast Descriptions

Gives back the heap 3.1.1 spends on podcast descriptions, and shows an episode's description when asked
([ticket 0133](../../../rainbow-ipod-installer/issues/features/0133-podcast-descriptions-off-the-heap-in-the-emulator.md),
[ticket 0134](../../../rainbow-ipod-installer/issues/features/0134-podcast-description-list-in-the-emulator.md)), as
[ticket 0051's findings](../../../rainbow-ipod-installer/docs/research/podcasts-on-3-1-1.md) propose.

## What a person does

1. **Hold Select on an episode** in Music > Podcasts > a show. Options opens with Description, after Up Next's rows
   when Up Next is loaded and something plays. An episode with no description has no Description row, and when no
   other option applies either, the hold is Apple's add to On-The-Go, as on stock.
2. **Select Description.** A list titled Description shows the description wrapped into rows, in order. Scroll it
   with the wheel; Select does nothing.
3. **Menu** goes back to Options, and Menu again to the episodes.

Nothing else changes: Podcasts, the shows, the episode lists, playback and Now Playing are stock's.

## How it works

| Piece | Where | Does |
| --- | --- | --- |
| `on_import_tracks` | `site_import_tracks`, `0xb6748`, the track importer's first instruction | Frees the table, at every import: its track records go with the old database |
| `on_import_kind` | `site_import_kind`, `0xb6c14`, `cmp r0, #17`, the importer's switch on an `mhod`'s kind | For kind 14, the description, records the track record `r4`, the file offset of the `mhod`'s body from `0x39d90` on the stream's file, and the body's length, in a table of 12 bytes an entry that doubles from 32; then turns the kind into 0, which seeks past the body as for every kind 3.1.1 skips |
| `option` | the core's [Options](../../core/README.md#options), API 1.8, at `RAINBOS_OPTION_DESCRIPTION` | Applies when the held row's track is in the table. The track is found as Apple's add of a row, `0x472f0`, finds it: the row-th node of the browse list in its play order (`0x6e400`) that the browse filter keeps (`0x4e028`), its record at node `+0x20` |
| `load` | choosing Description | Opens `iPod_Control\iTunes\iTunesDB`, seeks to the offset, reads the string header (encoding 1, UTF-16LE, or 2, UTF-8, and the length) and the text, up to 32 KB, closes the file, cleans the text into UTF-8 and wraps it, then frees the raw text. The cleaned text and the rows' starts are freed when the list closes |

A database whose bytes are swapped, `stream + 0x40083` set, keeps its descriptions as stock does.

**Cleaning.** A tag is `<` followed by a letter, `/` or `!`, up to `>`; it shows nothing. `<br>`, `<p>`, `</p>`,
`<div>`, `</div>` and `<li>` end a paragraph, and so do line breaks in the text. `&amp;`, `&lt;`, `&gt;`, `&quot;`,
`&apos;`, `&nbsp;` and numeric entities such as `&#39;` become their character; any other `&` stays. Runs of spaces
become one, and empty paragraphs go. A paragraph starts a new row.

**Wrapping.** A row takes whole words while they fit in 120 pixels, measured with Apple's text width, `0xd82a4`, in
the font Apple's list rows are measured in, `{0x271614, 0x27147c}`. Text starts 7 pixels in and the arrow at 139,
and Apple cuts a row's text at about 131, so 120 leaves a margin. A word wider than a row, such as a web address, is
cut where it stops fitting.

**Why an extension.** Nothing on the screens reads a description, but 3.1.1 has code that does: an accessor at
`0x78720` and `0x78738`, a record comparator at `0x41a28` that compares by it, and `0x6ea54`, which reads the
playing queue's track's description and is called from `0x7230c` and `0x77d00` on, most likely for accessories on
the dock connector. With the extension an episode answers those as a song with no description does. That is a change
in behaviour some could see, so it is not a core fix.

## What it costs and gives back

Measured in the core's report, heap used after the import, with and without version 2.0:

| Library | Descriptions | Used without | Used with | Given back |
| --- | --- | --- | --- | --- |
| testlib `--podcasts`, 20 songs | 7, 40,836 bytes in the database | 1,361,204 | 1,326,264 | 34,940 |
| The development player's database | 40, 87,854 bytes | 3,676,728 | 3,596,652 | 80,076 |

The extension's own block (its image, `.bss` and two hooks' trampolines) and its table are in "used with": 5,236
and 768 bytes on the development player's database, whose 40 descriptions took 86,080 bytes of heap on stock.
Version 1.0, without the list, gave back 84,728 bytes there, its block 572 bytes. While a description shows, its cleaned text and the rows'
starts are allocated, 8.3 KB for testlib's longest; they go when the list closes.

## Test

```sh
python3 extensions/descriptions/test_descriptions.py
```

It needs what `core/test_e2e.py` needs and takes under a minute, seven runs of rainbow-emu at once on testlib disks
with `--podcasts`, and on the development player's database copy with `--itunesdb` when
`~/ipod-research/4g-mono/0037/db/iTunesDB` (or `$RAINBOW_PODCAST_DB`) is there; those checks skip otherwise. It
checks:

- the heap given back after the import, on both libraries, and that the table stays small;
- Podcasts, a show's episodes and Now Playing for an episode are stock's, and without the extension a hold on an
  episode is Apple's;
- Options with Description, the long description's first, third and last pages, and the short one, each against a
  screen checked by eye: tags gone, `&amp;` and `&lt;live&gt;` shown as characters, words whole, and the address cut;
- the pages differ as the wheel moves, and Menu goes back to Options, then to the episodes;
- an episode with no description: a hold changes nothing on screen;
- free heap in Options is the same after the list closes each time after the first, and the core's report shows
  what the extension held go up while a list was open; the first open from an Options leaves 152 bytes taken on the
  long description and 20 on the short, none counted to the extension;
- with Up Next loaded and a song playing, Options has Play Next, Play Last, Add to On-The-Go and Description;
- on the development player's database, NPR Music's first episode's description, first and last page.

`DESCRIPTIONS_WORK` moves the test's output from `build/descriptions-test`.
