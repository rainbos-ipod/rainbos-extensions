# The extensions catalog

The catalog is the list of extensions the installer app offers: one JSON file, `catalog.json`, that names each
extension, says what it does and where to find it on the iPod, and links to its built `.rbx` on a GitHub Release.
Like RepriseOS's catalog, it's a registry of sources and a generated catalog that a workflow publishes.

- [`sources.toml`](sources.toml), the registry: each extension the catalog lists, by id, and its folder. An
  extension is listed once it is here and has a tag.
- [`tools/catalog.py`](../tools/catalog.py) builds, validates and publishes the catalog.
- [`.github/workflows/catalog.yml`](../.github/workflows/catalog.yml) runs those steps on GitHub.

## Where the app reads it

The workflow commits `catalog.json` alone to the repository's `catalog` branch, so the app reads:

```
https://raw.githubusercontent.com/<owner>/rainbos-extensions/catalog/catalog.json
```

`sources.toml` names `https://github.com/rainbos-ipod/rainbos-extensions`; the workflow writes the real repository into each catalog it publishes, from GitHub's
`$GITHUB_SERVER_URL/$GITHUB_REPOSITORY`. Locally, `--repository` or `RAINBOS_CATALOG_REPOSITORY` overrides it. The
app should keep the catalog's base URL in one setting.

## The format

Format 1. A JSON object, UTF-8:

```json
{
  "format": 1,
  "repository": "https://github.com/rainbos-ipod/rainbos-extensions",
  "extensions": [
    {
      "id": "up-next",
      "name": "Up Next",
      "description": "Hold Select on a song, album or artist to play it next or last, and see what plays next.",
      "where": "Music › Up Next",
      "version": "1.1",
      "models": ["ipod-4g-mono"],
      "min_api": "1.8",
      "tag": "up-next/v1.1",
      "url": "https://github.com/rainbos-ipod/rainbos-extensions/releases/download/up-next/v1.1/up-next.rbx",
      "sha256": "…64 lower-case hex digits…",
      "size": 3820,
      "source": "https://github.com/rainbos-ipod/rainbos-extensions/tree/up-next/v1.1/up-next",
      "menu_item": {"menu": "Music", "after": "Audiobooks", "label": "Up Next"}
    }
  ]
}
```

| Field | | Meaning |
|---|---|---|
| `format` | required | `1`. A later format that an app can't read gets a new number; the app refuses a format it doesn't know. |
| `repository` | required | The GitHub repository the links start at, https, no trailing slash. |
| `extensions` | required | One entry per extension, sorted by id. An extension appears once, at its newest tag. |

Each entry:

| Field | | Meaning |
|---|---|---|
| `id` | required | The extension's `name` in `extension.json` and in its `.rbx`: lower-case words joined by hyphens, at most 19 characters. The file on the player is `<id>.rbx`. |
| `name` | required | What the person sees, `display_name` in `extension.json`, such as "Up Next". |
| `description` | required | One plain sentence or two about what it does. |
| `where` | required | Where on the iPod the person finds it, such as "Music › Up Next". |
| `version` | required | `"major.minor"`, each 0 to 65535, compared as numbers (`1.10` is newer than `1.9`). The `.rbx`'s version trailer holds the same. |
| `models` | required | The model ids it is for, from `models` in `extension.json`, such as `["ipod-4g-mono"]`: the ids of the installer's model entries, listed in `MODELS` in `tools/catalog.py`. A tag made before `extension.json` had `models` was built for the 4G mono, so its entry lists `["ipod-4g-mono"]`. |
| `min_api` | required | `"major.minor"`, the RainbOS API the `.rbx` was built against, from its header. The core loads it when the core's API has the same major and a minor at least this one. |
| `tag` | required | `<id>/v<version>`, the git tag it was built from. |
| `url` | required | `<repository>/releases/download/<tag>/<id>.rbx`, the tag's GitHub Release asset. |
| `sha256` | required | SHA-256 of the `.rbx`, lower-case hex. |
| `size` | required | The `.rbx`'s length in bytes. |
| `source` | optional | The extension's folder at the tag, for a "view source" link. |
| `menu_item` | optional | `{"menu", "after", "label"}`: the item it adds to `Music` or `Settings`, after the item labelled `after`, for the installer's preview. |
| `developer` | optional | `true` for an extension only developers want; the app hides it. |
| `conflicts` | optional | Ids of extensions in this catalog it can't run alongside. |

These are the fields the release folder's `extensions/<id>.json` already gives the app, plus where to download the
`.rbx` and how to check it. No other fields appear; a new one needs a validator change, and one the app must
understand needs a new format number. `models` was added within format 1: apps from before it ignore fields they
don't know, and every entry then was for the 4G mono, the only model those apps install, so they offer the same
extensions as before.

### What the app does with it

1. Read `catalog.json`; refuse a `format` it doesn't know.
2. Refuse an entry without `models`, and offer only the entries whose `models` holds the attached player's model
   id and whose `min_api` the firmware being installed supports: same major, minor at most the core's.
   Hide `developer` entries.
3. Download each chosen `url`, and refuse the file unless its length is `size` and its SHA-256 is `sha256`.
4. Compare `version` with the version trailer of the `.rbx` already on the player, as it does now, and
   update only when the catalog's is newer.

## How it is made

`python3 tools/catalog.py build --stock <Firmware-4.3.1.1>` reads the registry and, for each extension, its newest
tag `<id>/vX.Y`. It extracts the extension's folder as it was at that tag, checks that its `extension.json` has the
tag's version and every field the catalog needs, builds it with rainbos-tools' `build_ext.py` against the firmware
repository's `sdk/`, and
writes `build/catalog/catalog.json`, the containers in `build/catalog/assets/<id>/<id>.rbx`, and
`build/catalog/releases.json`, the tags to release. An extension with no tag is left out. A bad tag stops the build
with nothing written, so the published catalog keeps its last good version until the tag is fixed: delete the tag,
fix the folder, tag again.

A tag's release is built once. With `--reuse-releases`, the build downloads the asset of a tag whose GitHub Release
already has one (with `gh`) and lists it as it is, so the `sha256` always describes the file the app downloads, even
if a later compiler would build different bytes.

`python3 tools/catalog.py validate build/catalog/catalog.json --assets build/catalog/assets` checks every rule above
and, with `--assets`, each entry against its `.rbx`: the `RBX1` header, the name, the version trailer, the API, the
size and the hash. It prints each problem and exits non-zero. The build runs the same checks before it writes.

`python3 tools/catalog.py publish` creates each new tag's GitHub Release with `gh`, the asset attached, and then
commits `catalog.json` to the `catalog` branch and pushes it, so the catalog never links to an asset not yet there.
An unchanged catalog makes no commit.

## The workflow

[`catalog.yml`](../.github/workflows/catalog.yml) runs on a pushed `<id>/vX.Y` tag, on a change to `sources.toml` on
`main`, and by hand. Its `check` job, which every pull request runs too, checks the registry and that no extension
writes an Apple address as a number ([CONTRIBUTING.md](../CONTRIBUTING.md#apple-addresses)), and runs
`tools/test_catalog.py`; it needs no firmware. Its `publish` job checks out the firmware repository and
[rainbos-tools](https://github.com/rainbos-ipod/rainbos-tools) beside this one, installs `lld` and the ARM binutils,
fetches Apple's firmware with rainbos-tools' `fetch_stock.py`, and runs `build
--reuse-releases`, `validate` and `publish`.

Building needs Apple's Firmware-4.3.1.1, which never goes in a repository. The workflow downloads it from the
`RAINBOS_STOCK_URL` secret, a link to private storage, with the optional `RAINBOS_STOCK_TOKEN` secret, and
`fetch_stock.py` refuses anything whose SHA-256 is not Apple's. It goes in the runner's temporary folder and is
deleted at the end. The workflow's header lists its secrets and variables.

To run the same steps locally, with `gh` signed in to the repository:

```sh
S=~/ipod-research/4g-mono/stock/Firmware-4.3.1.1
python3 tools/catalog.py check
python3 tools/catalog.py build --stock $S --repository https://github.com/<owner>/rainbos-extensions
python3 tools/catalog.py validate build/catalog/catalog.json --assets build/catalog/assets
python3 tools/catalog.py publish        # creates releases and pushes the catalog branch: only when publishing
python3 tools/test_catalog.py           # the tools' own tests, against a scratch repository under build/
```
