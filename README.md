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
| Balance | iPod mini 2G only: turns the left or right headphone down by 1 to 12 dB, in Settings. |
| Chapters | Hold Select on a podcast episode or audiobook to list its chapters and play from one. Now Playing shows the chapter, such as Ch 3 of 12. |
| Crossfeed | Mixes a little of each channel into the other, so hard-panned stereo sounds natural on headphones. |
| Custom EQ | Set five EQ bands yourself. |
| Gapless Playback | Live albums and mixes play from one track into the next with no pause. |
| Hold Menu for Home | Hold Menu on any screen to jump back to the main menu. |
| Long Names | A name too long for the screen scrolls when you highlight it. |
| Lyrics | Shows a song's lyrics on Now Playing, one Select after the rating. |
| Mono Audio | Plays both channels in each ear, for hearing in one ear or sharing earbuds. |
| Quick Scroll | Spin fast through a long list and a big letter shows where you are. |
| Search | On an iPod Video 5G, turns on Apple's own Search in Music, which Apple's software shows only on the 5.5G. |
| Up Next | Hold Select on a song, album or artist to play it next or last, and see what plays next. |
| Volume Limit | Caps how loud the headphones can go, whatever the track or EQ, at a level you choose in Settings. |

# For developers

Each folder is one extension: its C source, its `extension.json`, a README and an end-to-end test in rainbow-emu.
The core and the SDK live in the firmware repository, [rainbos-4g](https://github.com/rainbos-ipod/rainbos-4g), and
the build and test tools every model shares, `build_ext.py`, testlib, `regress.py` and `fetch_stock.py`, in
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
| [`search`](search/) | For the Video 5G: changes 1.3's Search gate so that the 5G answers as the 5.5G does, and Music shows Apple's Search. Built against rainbos-video. |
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
`RAINBOS_MODEL=ipod-4g-color python3 regress.py crossfeed custom-eq gapless mono-audio volume-limit` runs the suites
of the extensions that list the 4G Color on its RetailOS 1.2.1, against rainbos-color beside this repository (or
`RAINBOS_COLOR_FIRMWARE`), with `RAINBOW_STOCK` naming its Firmware-11.4.2.1; the Color needs no installer, since
rainbos-color's `core/area.py` builds its area. Custom EQ and Volume Limit need the Color core's lists (ticket
0237). Gapless, Custom EQ and Volume Limit need a rainbos-tools whose `build_ext.py` names the model to the code
(`RAINBOS_MODEL_<ID>`); without it they stop with an `#error`.

`RAINBOS_MODEL=ipod-mini-2g python3 regress.py` runs the suites against the iPod mini 2G's firmware repository,
rainbos-mini, beside this one or named by `RAINBOS_MINI_FIRMWARE`, with Apple's Firmware-7.2.6.1 as `RAINBOW_STOCK`.
`emu_model.py` holds what differs between the models' runs. Only the suites of extensions that list the mini are
meant to pass there.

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
