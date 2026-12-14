# Contributing an extension

Extensions come to the catalog by pull request to this repository. Once merged and tagged, the workflow builds the
extension, publishes it on a GitHub Release and lists it in the catalog the installer app reads
([catalog/README.md](catalog/README.md)). Extensions here are GPL-3.0, and so is one you contribute.

Start from `extensions/hello` in the firmware repository, [rainbos-4g](https://github.com/rainbos-ipod/rainbos-4g), the smallest extension. The
SDK is that repository's `sdk/rainbos.h`, and the hook sites are in its `sdk/apple.ld`; its README explains both.
The extensions here are fuller examples. The builder, `build_ext.py`, and the test disks' testlib are in
[rainbos-tools](https://github.com/rainbos-ipod/rainbos-tools): check out rainbos-4g and rainbos-tools beside this
repository, as the [README](README.md#finding-the-firmware-repository-and-the-tools) shows.

**Never add Apple's firmware, a dump, a screenshot or a built `.rbx` to a commit.** `build/` is ignored for that
reason.

## Layout

One folder at the top of the repository, named as the extension's id:

```
my-extension/
  extension.json          the manifest
  my_extension.c          the sources extension.json lists
  README.md               what it does, how it works, the Apple addresses it relies on and how they were found
  test_my_extension.py    its end-to-end test in rainbow-emu
```

The id is lower-case words joined by hyphens, at most 19 characters. `extension.json`:

```json
{
  "name": "my-extension",
  "version": "1.0",
  "models": ["ipod-4g-mono"],
  "display_name": "My Extension",
  "description": "One plain sentence about what it does for the person.",
  "where": "Settings › My Extension",
  "menu_item": {"menu": "Settings", "after": "Sound Check", "label": "My Extension"},
  "sources": ["my_extension.c"],
  "hooks": [{"site": "np_string", "handler": "on_np_string"}]
}
```

`name`, `version`, `models`, `display_name`, `description`, `where` and `sources` are required; `menu_item`, `hooks`,
`developer` and `conflicts` are optional. `models` lists the model ids the extension is for; the installer offers it
only for those players, and the firmware never reads it. The catalog builds the extension once for each model it
lists, against that model's firmware repository's `sdk/`. The ids so far are `ipod-4g-mono`, `ipod-mini-2g` and
`ipod-4g-color`; a test runs on the mini with `RAINBOS_MODEL=ipod-mini-2g`. rainbos-tools' `release.py` describes each field. A new
hook site goes in the firmware repository's `sdk/apple.ld` by a pull request there first.

## Apple addresses

Every Apple address an extension uses, a function, a data word, a vtable, a script's bytecode, has a name in the
firmware repository's `sdk/apple.ld`, so that a port to another model changes the symbol file and not the
extension. Declare a function or word `extern` by its name, or write `APPLE_LD(name)` where the code needs the
number itself; rainbos-tools' `build_ext.py` defines `APPLE_LD` for every name in `apple.ld`. A new address goes in
`apple.ld` by a pull request there first, as a hook site does. Comments may cite Apple's addresses.

`python3 tools/catalog.py check` enforces it. It reads each registered extension's `.c`, `.h`, `.s` and `.S` files,
its probes and harnesses too. It skips comments and strings, but reads the strings of an asm statement (`asm`,
`__asm` or `__asm__` and its parentheses, top-level blocks included) as code, and refuses a hexadecimal literal that
lies in Apple's 3.1.1 memory: `0x10000` to `0x52f014` (osos's code and statics), `0x10000000` to `0x1052f014` (the same through the
uncached window) and `0x40000000` to `0x40018000` (fast RAM). So that constants are not taken for addresses, it
ignores numbers below `0x10000` (IDs, offsets, keys), numbers whose low 16 bits are `0x0000` or `0xffff` (sizes,
bases and masks such as `0x10000`, `0x200000`, `0x10ffff`, `0xffffff`), and decimal numbers. Magic words such as
`0x314c4752` ("RGL1"), colours above `0x52f014` and the PortalPlayer's registers (`0x6000d038`) lie outside those
ranges. A number in a range that is not an address, a colour such as `0x123456` say, can be written in decimal.

An offset inside one of Apple's objects, or a register at a hook site, that differs on another model is not an
address: give each model's value in the extension, selected by the model's macro, which `build_ext.py` defines as
`RAINBOS_MODEL_<ID>`, such as `RAINBOS_MODEL_IPOD_4G_MONO` or `RAINBOS_MODEL_IPOD_4G_COLOR`, one `#if defined(...)`
or `#elif` for each model the extension lists and an `#error` after them, so that a model with no values, or a
build without the macro, stops rather than taking another model's (see Gapless, Custom EQ and Volume Limit).

Register it in [`catalog/sources.toml`](catalog/sources.toml):

```toml
[extensions.my-extension]
path = "my-extension"
```

## Test

Write `test_my_extension.py` the way the others are written: build the core and the extension, boot them in
rainbow-emu on a testlib disk, drive the screens, and assert on screenshots and the loader's log. Then:

```sh
S=~/ipod-research/4g-mono/stock/Firmware-4.3.1.1
python3 ../rainbos-tools/build_ext.py --stock $S --out build/ext my-extension
python3 my-extension/test_my_extension.py
python3 tools/catalog.py check          # the registry, every extension.json and no Apple address as a number
python3 regress.py -j 2                 # every extension's test, to show yours breaks none of them
```

An extension that lists another model passes its test there too: `RAINBOS_MODEL=ipod-4g-color` runs a test on the
4G Color, against rainbos-color beside this repository (or `RAINBOS_COLOR_FIRMWARE`), and `emu_model.py` holds what
differs between the models' emulator runs.

The [README](README.md#build-and-test) lists what the tests need. In the pull request, say what the extension
does, which Apple functions and addresses it relies on, and paste the test's result; the reviewer runs the same
tests, since the workflow can't boot the emulator.

## Version bump

A new extension starts at `"1.0"`. Every later change to an extension's code raises its `version` in the same
pull request: the minor for a fix (`1.0` to `1.1`), the major for a change a person would notice. The installer
updates an installed extension only when the catalog's version is newer, so a change without a bump never reaches
anyone. A change to only its README or test needs no bump.

## Tag

After the pull request is merged, a maintainer tags the merge commit with the extension's id and new version and
pushes the tag:

```sh
git tag my-extension/v1.0
git push origin my-extension/v1.0
```

The tag's version must be the one in `extension.json` at that commit; the workflow refuses it otherwise and the
catalog stays as it was. The workflow then builds the extension as it is at the tag for each model in `models`,
creates the `my-extension/v1.0` release with `my-extension.rbx` for the 4G mono and `my-extension-<model>.rbx` for
any other model, and commits the refreshed `catalog.json` to the `catalog` branch. A tag is
permanent: to fix a release, bump the version and tag again.
