# Podcast Descriptions

Gives back the heap 3.1.1 spends on podcast descriptions
([ticket 0133](../../../rainbow-ipod-installer/issues/features/0133-podcast-descriptions-off-the-heap-in-the-emulator.md)), as
[ticket 0051's findings](../../../rainbow-ipod-installer/docs/research/podcasts-on-3-1-1.md) propose.

## What it does

At every import 3.1.1 reads each episode's description into the heap, and no screen shows it. With the extension it
keeps only where each description is in `iTunesDB`, 12 bytes an episode, and the heap the text took is free.
Podcasts, the shows, the episode lists, playback and Now Playing are stock's.

## How it works

| Piece | Where | Does |
| --- | --- | --- |
| `on_import_tracks` | `site_import_tracks`, `0xb6748`, the track importer's first instruction | Frees the table, at every import: its track records go with the old database |
| `on_import_kind` | `site_import_kind`, `0xb6c14`, `cmp r0, #17`, the importer's switch on an `mhod`'s kind | For kind 14, the description, records the track record `r4`, the file offset of the `mhod`'s body from `0x39d90` on the stream's file, and the body's length, in a table of 12 bytes an entry that doubles from 32; then turns the kind into 0, which seeks past the body as for every kind 3.1.1 skips |

A database whose bytes are swapped, `stream + 0x40083` set, keeps its descriptions as stock does.

**Why an extension.** Nothing on the screens reads a description, but 3.1.1 has code that does: an accessor at
`0x78720` and `0x78738`, a record comparator at `0x41a28` that compares by it, and `0x6ea54`, which reads the
playing queue's track's description and is called from `0x7230c` and `0x77d00` on, most likely for accessories on
the dock connector. With the extension an episode answers those as a song with no description does. That is a change
in behaviour some could see, so it is not a core fix.

## What it costs and gives back

Measured in the core's report, heap used after the import, with and without the extension:

| Library | Descriptions | Used without | Used with | Given back |
| --- | --- | --- | --- | --- |
| testlib `--podcasts`, 20 songs | 7, 40,836 bytes in the database | 1,361,204 | 1,321,588 | 39,616 |
| The development player's database | 40, 87,854 bytes | 3,676,728 | 3,592,000 | 84,728 |

The extension's own block (its image, `.bss` and two hooks' trampolines) and its table are in "used with": 572 and
768 bytes on the development player's database, whose 40 descriptions took 86,068 bytes of heap on stock.

## Test

```sh
python3 extensions/descriptions/test_descriptions.py
```

It needs what `core/test_e2e.py` needs and takes under a minute, five runs of rainbow-emu at once on testlib disks
with `--podcasts`, and on the development player's database copy with `--itunesdb` when
`~/ipod-research/4g-mono/0037/db/iTunesDB` (or `$RAINBOW_PODCAST_DB`) is there; those checks skip otherwise. It
checks the heap given back after the import, on both libraries, and that the table stays small; and that Podcasts,
a show's episodes, Now Playing for an episode and a hold on an episode are stock's.

`DESCRIPTIONS_WORK` moves the test's output from `build/descriptions-test`.
