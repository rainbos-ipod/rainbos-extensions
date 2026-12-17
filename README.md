# RainbOS extensions

The features you can add to [RainbOS](https://github.com/rainbos-ipod/rainbos-4g) on an iPod 4th generation with a
black-and-white screen (the 4G mono). Each one is a file on the iPod, so you can add or remove it at any time without
rewriting the iPod's software.

## Use them

You don't need anything from this repository. Install RainbOS with the
[RainbOS iPod Installer](https://github.com/rainbos-ipod/rainbos-ipod-installer#install-rainbos) and tick the features
you want. To change them later, open the installer again.

| Feature | What it does |
|---|---|
| Album Art | Shows the album's cover beside the song on Now Playing. The installer makes small grey copies of your covers ahead of time, so songs start as quickly as before. See [how album art works](https://github.com/rainbos-ipod/rainbos-ipod-installer#album-art). |
| Album Artists | Browse by album artist, so compilations and guest spots stop cluttering Artists. |
| Album Mix | With Shuffle set to Albums, plays the albums in a random order and shuffles each album's songs. |
| Chapters | Hold Select on a podcast episode or audiobook to list its chapters and play from one. Now Playing shows the chapter, such as Ch 3 of 12. |
| Crossfeed | Mixes a little of each channel into the other, so hard-panned stereo sounds natural on headphones. |
| Custom EQ | Set five EQ bands yourself. |
| Gapless Playback | Live albums and mixes play from one track into the next with no pause. |
| Hold Menu for Home | Hold Menu on any screen to jump back to the main menu. |
| Long Names | A name too long for the screen scrolls when you highlight it. |
| Lyrics | Shows a song's lyrics on Now Playing, one Select after the rating. |
| Mono Audio | Plays both channels in each ear, for hearing in one ear or sharing earbuds. |
| Quick Scroll | Spin fast through a long list and a big letter shows where you are. |
| Up Next | Hold Select on a song, album or artist to play it next or last, and see what plays next. |
| Volume Limit | Caps how loud the headphones can go, whatever the track or EQ, at a level you choose in Settings. |

# For developers

Each folder is one extension: its C source, its `extension.json`, a README and an end-to-end test in rainbow-emu.
The core and the SDK live in the firmware repository, [rainbos-4g](https://github.com/rainbos-ipod/rainbos-4g), and
the shared build and test tools, `build_ext.py`, testlib, `regress.py` and `fetch_stock.py`, in
[rainbos-tools](https://github.com/rainbos-ipod/rainbos-tools). Start a new extension from `extensions/hello` in
rainbos-4g, and
see [CONTRIBUTING.md](CONTRIBUTING.md) to add one by pull request.

A built `.rbx` holds the Apple instruction each hook displaces, so `build/` is a build product. Never commit it, and
never commit Apple's firmware.

## The folders

| Folder | What it does |
|---|---|
| [`album-art`](album-art/) | Shows the playing album's art on Now Playing from small pictures the installer makes ahead of time, and makes pictures for albums synced since with Update Album Art in Settings. |
| [`album-artists`](album-artists/) | Adds Album Artists to the Music menu, which lists the library by the album artist tag. |
| [`album-mix`](album-mix/) | Adds Album Mix to Settings, which with Shuffle set to Albums plays each album together with its songs shuffled. |
| [`chapters`](chapters/) | Adds Chapters to a hold of Select on an episode, book or song with chapters, and shows the playing chapter in Now Playing's counter, "Ch 3 of 12". |
| [`crossfeed`](crossfeed/) | Mixes some of each channel into the other for headphones, switched in Settings. |
| [`custom-eq`](custom-eq/) | Adds a Custom preset to Settings > EQ, whose five bands a person sets on a Custom EQ list in Settings. |
| [`gapless`](gapless/) | Plays an album from one track into the next with no silence and no fade, switched in Settings. |
| [`hold-menu`](hold-menu/) | Makes holding Menu return to the main menu. |
| [`long-names`](long-names/) | Scrolls the highlighted row of a music list when its name is too wide. |
| [`lyrics`](lyrics/) | Gives a song whose file holds lyrics one more step on Now Playing: the Select after the rating shows them. |
| [`mono-audio`](mono-audio/) | Plays both channels mixed together in each ear, switched in Settings. |
| [`quick-scroll`](quick-scroll/) | Shows a large letter when the wheel spins fast in the music lists, and each step of the wheel then jumps a letter. |
| [`up-next`](up-next/) | Adds Play Next and Play Last to a hold of Select on a song, album or artist, and an Up Next list to Music. |
| [`volume-limit`](volume-limit/) | Caps the codec's headphone gain at a limit chosen in Settings, from 95% of the volume bar down to 50%, and lowers Apple's volume ceiling to match. |

`hello`, the smallest example, stays in the firmware repository beside the core, whose tests build it. Its
`extensions/hello` is the place to start when writing a new extension.

## Finding the firmware repository and the tools

The extensions build against the firmware repository's `sdk/` with rainbos-tools' `build_ext.py`, and their tests
use rainbos-tools' testlib and the firmware's core test helpers (`core/paths.py`, `core/test_e2e.py`).
[`firmware.py`](firmware.py) finds both, each through a variable or else a checkout beside this repository, puts
rainbos-tools and the firmware's `core/` on the import path for the tests, and passes rainbos-tools on to the
firmware's `core/build.py`. The firmware repository finds this one the same way, through `RAINBOS_EXTENSIONS`, by
default `rainbos-extensions` beside it, for rainbos-tools' `release.py` and for the core tests that boot these
extensions.

| Finds | Variable | Default |
|---|---|---|
| the firmware repository, for `sdk/`, `core/build.py` and the core's test helpers | `RAINBOS_FIRMWARE` | `../rainbos-4g` |
| the shared tools, for `build_ext.py`, testlib, `regress.py` and `fetch_stock.py` | `RAINBOS_TOOLS` | `../rainbos-tools` |

```sh
cd ~/code
git clone https://github.com/rainbos-ipod/rainbos-4g          # the firmware repository
git clone https://github.com/rainbos-ipod/rainbos-tools       # the shared tools
git clone https://github.com/rainbos-ipod/rainbos-extensions  # this repository
```

`build_ext.py --model` picks the model an extension is built for, by the installer's model id; the tests build for
`ipod-4g-mono`, the one model so far. In the extensions' READMEs and tests, `core/`, `sdk/` and `research/` mean the
firmware repository's, and `testlib` rainbos-tools'.

## Build and test

```sh
S=~/ipod-research/4g-mono/stock/Firmware-4.3.1.1
python3 ../rainbos-tools/build_ext.py --stock $S --out build/ext gapless   # one extension, to build/ext/gapless.rbx
python3 gapless/test_gapless.py                                             # one extension's test
python3 regress.py -j 2                                                     # every test, two at a time
```

Each test needs what the firmware's `core/test_e2e.py` needs: Apple's Firmware-4.3.1.1 (`RAINBOW_STOCK`), a built
rainbow-emu (`RAINBOW_EMU`), the installer's command line (`RAINBOW_INSTALLER`) and rainbos-tools' built testlib
(`cd testlib && cargo build --release` there). Some need a research probe built in the firmware repository as well;
each test's docstring says which. Everything a test writes goes under `build/` here.
`regress.py` runs every test through rainbos-tools' `regress.py`, with each test's output in
`build/regress/`. `RAINBOW_DISK_FORMAT=hfs python3 regress.py` runs them on Mac-formatted disks, an Apple partition
map and HFS+, in place of FAT32.
Gapless, Custom EQ and Volume Limit need a rainbos-tools whose `build_ext.py` names the model to the code
(`RAINBOS_MODEL_<ID>`); without it they stop with an `#error`.

## Writing files from an extension

The player's power can fail at any moment: an old battery, its protector circuit, a fault. A power loss must
leave at most one file damaged. It must never leave a reader trusting a file that a loss cut short. Apple's
file layer gives no rename and no delete, and opening mode 2 truncates: the moment you open an existing file to
write it, its old content is gone. These rules follow from that.

1. Write new content to a new file. Never overwrite in place a file another reader needs. The `covers.new`
   then `covers.bin` pattern in album art is the model: the old file stays whole while the new one is built.
2. Verify before adopting, and keep the old file until the new one passes. Read the new file back and check its
   recorded length and a checksum of its body. Only then copy it over the target, and record what the copy was
   made from, so a loss during the copy is noticed at the next boot and redone.
3. For records that grow, such as logs, use fixed-size blocks in one existing file: each block holds a serial,
   a count and a CRC, and the last block is rewritten whole in place until it is full. A reader takes every
   block whose CRC holds and drops serials it has seen. A torn write spoils one block at most.
4. A file the player cannot read must fail as absent or old, never as empty. A power loss truncates files; a
   reader that treats a truncated file as "no content" will then destroy good data with the empty result.
   Refuse the short file and keep the last one that verified.
5. Write only under `RainbOS\`. Never open a music file or anything in `iPod_Control\` for writing.
6. Respect the disk's power. Do not write while Apple has the disk off during playback, or while the player
   runs on external power; flush at the moments the core defines, such as playback stopped with the disk on,
   and the unmount call of API 1.7. Records waiting in RAM are lost by a power loss, which is acceptable;
   a file damaged by one is not.

## Releases and versions

rainbos-tools' `release.py` builds a release from both repositories: the core, hello and every extension here. When you change an extension's code, raise its `version` in its `extension.json` in the same commit,
as the firmware README's [Extension versions](https://github.com/rainbos-ipod/rainbos-4g/blob/main/README.md#extension-versions) describes; the release
tool refuses a changed `.rbx` whose version did not change.

## The catalog

The installer app finds the extensions through a catalog: `catalog.json`, on this repository's `catalog` branch,
which lists each extension at its newest `<id>/vX.Y` tag with a link to its `.rbx` on that tag's GitHub Release.
[`catalog/sources.toml`](catalog/sources.toml) registers the extensions, [`tools/catalog.py`](tools/catalog.py)
builds, validates and publishes the catalog, and the workflow in `.github/workflows/catalog.yml` runs it on each
tag. [catalog/README.md](catalog/README.md) documents the format for the app and how it is made.
[CONTRIBUTING.md](CONTRIBUTING.md) says how to add an extension by pull request.

## Thanks

RainbOS is inspired by [RepriseOS](https://github.com/RepriseOS), which brings patched firmware and extensions to the
iPod Classic 6th generation. We wanted the same for the 4th generation mono. Thanks to the RepriseOS developers.

## Licence

GPL-3.0. See [LICENSE](LICENSE).
