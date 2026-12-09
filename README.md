# RainbOS extensions

The project's extensions for RainbOS 4G, the patched-stock firmware for the iPod 4th-generation mono. Each folder
is one extension: its C source, its `extension.json`, a README and an end-to-end test in rainbow-emu. The core, the
SDK and the build tools live in the firmware repository, [rainbos-4g](https://github.com/rainbos-ipod/rainbos-4g).

RainbOS is four repositories, each GPL-3.0: [rainbos-4g](https://github.com/rainbos-ipod/rainbos-4g), the firmware, with the research notes,
specs and developer docs; this one, the extensions and their catalog; [rainbow-ipod-installer](https://github.com/rainbos-ipod/rainbow-ipod-installer),
the Mac app that downloads a firmware release and the extensions from this repository's catalog and installs them;
and [rainbow-emu](https://github.com/rainbos-ipod/rainbow-emu), the emulator the tests run in.

RainbOS follows [RepriseOS](https://github.com/RepriseOS), which patches Apple's firmware on the iPod Classic (6G,
6.5G and 7G) and keeps its extensions in their own repository with a catalog. RainbOS does the same for the 4G mono
on Apple's RetailOS 3.1.1; the two share no code, since the iPods and Apple's firmware differ.

To use an extension, install it with the installer app, which offers every extension in the catalog.

**No Apple firmware, ever, in this repository.** A built `.rbx` holds the Apple instruction each hook displaces, so
`build/` is a build product: never commit it.

## The extensions

| Folder | What it does |
|---|---|
| [`album-art`](album-art/) | Shows the playing album's art on Now Playing from a file the installer converts, and makes the art for albums synced since on the player with Update Album Art in Settings. |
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

`hello`, the smallest example, stays in the firmware repository beside the core, whose tests build it. Its
`extensions/hello` is the place to start when writing a new extension.

## Finding the firmware repository

The extensions build against the firmware repository's `sdk/` with its `core/build_ext.py`, and their tests use its
testlib and its core test helpers (`core/paths.py`, `core/test_e2e.py`). Nothing is copied here.
[`firmware.py`](firmware.py) finds the firmware repository through `RAINBOS_FIRMWARE`, by default `rainbos-4g`
beside this repository, and puts its `core/` on the import path for the tests. The firmware repository finds this one
the same way, through `RAINBOS_EXTENSIONS`, by default `rainbos-extensions` beside it, for `tools/release.py` and
for the core tests that boot these extensions.

```sh
~/code/rainbos-4g            # the firmware repository
~/code/rainbos-extensions    # this repository
```

In the extensions' READMEs and tests, `core/`, `sdk/`, `research/` and `tools/` mean the firmware repository's.

## Build and test

```sh
S=~/ipod-research/4g-mono/stock/Firmware-4.3.1.1
python3 ../rainbos-4g/core/build_ext.py --stock $S --out build/ext gapless   # one extension, to build/ext/gapless.rbx
python3 gapless/test_gapless.py                                                # one extension's test
python3 regress.py -j 2                                                        # every test, two at a time
```

Each test needs what the firmware's `core/test_e2e.py` needs: Apple's Firmware-4.3.1.1 (`RAINBOW_STOCK`), a built
rainbow-emu (`RAINBOW_EMU`), the installer's command line (`RAINBOW_INSTALLER`) and the firmware repository's built
testlib (`cd tools/testlib && cargo build --release` there). Some need a research probe built in the firmware
repository as well; each test's docstring says which. Everything a test writes goes under `build/` here.
`regress.py` runs every test through the firmware repository's `tools/regress.py`, with each test's output in
`build/regress/`.

## Releases and versions

The firmware repository's `tools/release.py` builds a release from both repositories: the core, hello and every
extension here. When you change an extension's code, raise its `version` in its `extension.json` in the same commit,
as the firmware README's [Extension versions](https://github.com/rainbos-ipod/rainbos-4g/blob/main/README.md#extension-versions) describes; the release
tool refuses a changed `.rbx` whose version did not change.

## The catalog

The installer app finds the extensions through a catalog: `catalog.json`, on this repository's `catalog` branch,
which lists each extension at its newest `<id>/vX.Y` tag with a link to its `.rbx` on that tag's GitHub Release.
[`catalog/sources.toml`](catalog/sources.toml) registers the extensions, [`tools/catalog.py`](tools/catalog.py)
builds, validates and publishes the catalog, and the workflow in `.github/workflows/catalog.yml` runs it on each
tag. [catalog/README.md](catalog/README.md) documents the format for the app and how it is made.
[CONTRIBUTING.md](CONTRIBUTING.md) says how to add an extension by pull request.

## Licence

The extensions are free software under the GNU General Public License, version 3 only; see [LICENSE](LICENSE).
