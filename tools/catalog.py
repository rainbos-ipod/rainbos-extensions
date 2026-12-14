#!/usr/bin/env python3
"""Builds, checks and publishes the extensions catalog, the list of extensions the installer app reads.

    python3 tools/catalog.py check                      # the registry, every registered extension.json, and
                                                        # no Apple address written as a number in their sources
    python3 tools/catalog.py build --stock Firmware-4.3.1.1 [--out build/catalog] [--repository URL]
                                   [--reuse-releases]
    python3 tools/catalog.py validate build/catalog/catalog.json [--assets build/catalog/assets]
    python3 tools/catalog.py publish [--out build/catalog] [--remote origin] [--branch catalog]

The registry, catalog/sources.toml, names each extension the catalog lists and its folder. `build` finds each
registered extension's newest tag, `<id>/vX.Y`, builds the extension as it was at that tag with rainbos-tools'
build_ext.py against the firmware repository's sdk/ (firmware.py finds both), and writes into --out:

    catalog.json                 the catalog, in the format catalog/README.md describes
    assets/<id>/<id>.rbx         each extension's container, the asset of its tag's GitHub Release
    releases.json                each tag, its asset and whether its release already has the asset

An extension with no tag is left out. A tag whose extension.json disagrees with it, or that fails to build, stops
the build with nothing written, so the published catalog stays as it was. With --reuse-releases, a tag whose GitHub
Release already has its asset uses that asset, downloaded with gh, rather than a new build, so the catalog's
SHA-256 always matches what the app downloads. `publish` creates the missing releases with gh and commits
catalog.json to the catalog branch. `validate` checks a catalog, and with --assets each entry against its .rbx.

The download links start at the repository named by --repository, else RAINBOS_CATALOG_REPOSITORY, else
sources.toml's [catalog] repository. The containers hold one Apple instruction per hook: never commit --out.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tomllib
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORMAT = 1
MENUS = ("Music", "Settings")
# The model ids the installer's model entries use (its models/<id>.toml). An extension lists the ones it is for.
MODELS = ("ipod-4g-mono",)
# A tag made before extension.json had `models` was built for the 4G mono only.
MODELS_BEFORE_THE_FIELD = ["ipod-4g-mono"]
ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# The container's name field is 20 bytes with a NUL, so an id is at most 19.
ID_BYTES = 19
SHA256 = re.compile(r"[0-9a-f]{64}")
REQUIRED = ("id", "name", "description", "where", "version", "models", "min_api", "tag", "url", "sha256", "size")
OPTIONAL = ("source", "menu_item", "developer", "conflicts")
RBX_HEADER = 0x30
RBX_HOOK = 36
# Apple's 3.1.1 memory: osos's code and statics through the code alias at 0, the same through the uncached window at
# 0x10000000, and fast RAM. A hex literal in an extension's code that falls here is an Apple address, which belongs in
# the firmware repository's sdk/apple.ld under a name. Below 0x10000 are IDs, offsets and keys; a value whose low
# half-word is 0 or 0xffff is a size, a base or a mask (0x10000, 0x200000, 0x10ffff); decimal is never an address.
APPLE_MEMORY = ((0x10000, 0x52F014), (0x10000000, 0x1052F014), (0x40000000, 0x40018000))
SOURCE_SUFFIXES = (".c", ".h", ".s", ".S")
# Comments and characters, which the check skips; strings, which it reads only inside an asm statement; hex
# literals; the asm keyword and parentheses, which bound an asm statement.
C_TOKEN = re.compile(r"//[^\n]*|/\*.*?\*/|(\"(?:\\.|[^\"\\\n])*\")|'(?:\\.|[^'\\\n])*'"
                     r"|\b0[xX]([0-9a-fA-F]+)[uUlL]*\b|\b(__asm__|__asm|asm)\b|([()])", re.S)
ASM_HEX = re.compile(r"(?<![\w$.])0[xX]([0-9a-fA-F]+)")


def parse_version(text):
    """"major.minor" as two numbers, each up to 65535, or None."""
    m = re.fullmatch(r"(\d+)\.(\d+)", text) if isinstance(text, str) else None
    if not m or int(m.group(1)) > 0xFFFF or int(m.group(2)) > 0xFFFF:
        return None
    return int(m.group(1)), int(m.group(2))


def tag_of(ext_id, version):
    return f"{ext_id}/v{version}"


def url_of(repository, ext_id, version):
    return f"{repository}/releases/download/{tag_of(ext_id, version)}/{ext_id}.rbx"


def card(manifest):
    """What the catalog says about an extension, from its extension.json, before it is built."""
    entry = {"id": manifest.get("name"), "name": manifest.get("display_name"),
             "description": manifest.get("description"), "where": manifest.get("where"),
             "version": manifest.get("version")}
    if "models" in manifest:
        entry["models"] = manifest["models"]
    for key in ("menu_item", "developer", "conflicts"):
        if key in manifest:
            entry[key] = manifest[key]
    return entry


def card_problems(entry, label):
    """Why the fields an entry shares with extension.json are wrong."""
    problems = []
    ext_id = entry.get("id")
    if not isinstance(ext_id, str) or not ID.fullmatch(ext_id) or len(ext_id) > ID_BYTES:
        problems.append(f"{label}: id is {ext_id!r}, not lower-case words joined by hyphens, at most {ID_BYTES} "
                        "characters")
    for key in ("name", "description", "where"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            problems.append(f"{label}: {key} must be a non-empty string")
    if parse_version(entry.get("version")) is None:
        problems.append(f"{label}: version is {entry.get('version')!r}, not \"major.minor\" such as \"1.0\"")
    models = entry.get("models")
    if not isinstance(models, list) or not models or not all(isinstance(m, str) for m in models):
        problems.append(f"{label}: models must be a non-empty list of model ids, such as [\"ipod-4g-mono\"]")
    else:
        unknown = [m for m in models if m not in MODELS]
        if unknown:
            problems.append(f"{label}: models names {', '.join(unknown)}, not a model id ({', '.join(MODELS)})")
        if len(set(models)) != len(models):
            problems.append(f"{label}: models lists a model twice")
    if "menu_item" in entry:
        item = entry["menu_item"]
        if not isinstance(item, dict) or set(item) != {"menu", "after", "label"} or not all(
                isinstance(v, str) and v for v in item.values()):
            problems.append(f"{label}: menu_item needs exactly menu, after and label, each a non-empty string")
        elif item["menu"] not in MENUS:
            problems.append(f"{label}: menu_item's menu is {item['menu']!r}, not one of {', '.join(MENUS)}")
    if not isinstance(entry.get("developer", False), bool):
        problems.append(f"{label}: developer must be true or false")
    conflicts = entry.get("conflicts", [])
    if not isinstance(conflicts, list) or not all(isinstance(c, str) for c in conflicts):
        problems.append(f"{label}: conflicts must be a list of extension ids")
    return problems


def read_rbx(data):
    """An .rbx's name, API and version, or a reason it isn't one. The layout is core/build_ext.py's."""
    if len(data) < RBX_HEADER or data[:4] != b"RBX1":
        return None, "it does not start with RBX1"
    api = struct.unpack_from("<HH", data, 4)
    image, hooks, relocs = struct.unpack_from("<I", data, 8)[0], *struct.unpack_from("<II", data, 0x14)
    name = data[0x1c:0x30].split(b"\0")[0].decode(errors="replace")
    end = RBX_HEADER + hooks * RBX_HOOK + relocs * 4 + image
    if len(data) == end + 8 and data[end:end + 4] == b"RBXV":
        version = struct.unpack_from("<HH", data, end + 4)
    elif len(data) == end:
        version = None
    else:
        return None, f"it is {len(data)} bytes where its header counts {end} and a version trailer"
    return {"name": name, "api": api, "version": version}, None


def asset_problems(entry, assets, label):
    path = Path(assets) / str(entry.get("id")) / f"{entry.get('id')}.rbx"
    if not path.is_file():
        return [f"{label}: no asset at {path}"]
    data = path.read_bytes()
    problems = []
    if entry.get("sha256") != hashlib.sha256(data).hexdigest():
        problems.append(f"{label}: sha256 does not match {path}")
    if entry.get("size") != len(data):
        problems.append(f"{label}: size is {entry.get('size')}, but {path} is {len(data)} bytes")
    rbx, why = read_rbx(data)
    if rbx is None:
        return problems + [f"{label}: {path} is not an extension container: {why}"]
    if rbx["name"] != entry.get("id"):
        problems.append(f"{label}: the container's name is {rbx['name']!r}")
    if rbx["version"] != parse_version(entry.get("version")):
        problems.append(f"{label}: the container's version is {rbx['version']}, not {entry.get('version')}")
    if rbx["api"] != parse_version(entry.get("min_api")):
        problems.append(f"{label}: the container was built for API {rbx['api'][0]}.{rbx['api'][1]}, but min_api "
                        f"is {entry.get('min_api')}")
    return problems


def validate(cat, assets=None):
    """Every reason the catalog is wrong; an empty list when it is right. With assets, the folder of containers as
    build writes them, it checks each entry against its container too."""
    if not isinstance(cat, dict):
        return ["the catalog is not a JSON object"]
    problems = []
    if cat.get("format") != FORMAT:
        problems.append(f"format is {cat.get('format')!r}; this validator reads format {FORMAT}")
    repository = cat.get("repository")
    if not isinstance(repository, str) or not repository.startswith("https://") or repository.endswith("/"):
        problems.append(f"repository is {repository!r}, not an https URL without a trailing slash")
    unknown = set(cat) - {"format", "repository", "extensions"}
    if unknown:
        problems.append(f"the catalog has unknown fields: {', '.join(sorted(unknown))}")
    entries = cat.get("extensions")
    if not isinstance(entries, list):
        return problems + ["extensions must be a list"]
    ids = [e.get("id") for e in entries if isinstance(e, dict)]
    for n, entry in enumerate(entries):
        if not isinstance(entry, dict):
            problems.append(f"extensions[{n}] is not an object")
            continue
        label = entry.get("id") if isinstance(entry.get("id"), str) else f"extensions[{n}]"
        missing = [k for k in REQUIRED if k not in entry]
        if missing:
            problems.append(f"{label}: missing {', '.join(missing)}")
        unknown = set(entry) - set(REQUIRED) - set(OPTIONAL)
        if unknown:
            problems.append(f"{label}: unknown fields {', '.join(sorted(unknown))}")
        problems += card_problems(entry, label)
        if ids.count(entry.get("id")) > 1 and ids.index(entry.get("id")) == n:
            problems.append(f"{label}: listed twice")
        if parse_version(entry.get("min_api")) is None:
            problems.append(f"{label}: min_api is {entry.get('min_api')!r}, not \"major.minor\"")
        version = entry.get("version")
        if entry.get("tag") != tag_of(label, version):
            problems.append(f"{label}: tag is {entry.get('tag')!r}, not {tag_of(label, version)!r}")
        if isinstance(repository, str) and entry.get("url") != url_of(repository, label, version):
            problems.append(f"{label}: url is {entry.get('url')!r}, not {url_of(repository, label, version)!r}")
        if not isinstance(entry.get("sha256"), str) or not SHA256.fullmatch(entry["sha256"]):
            problems.append(f"{label}: sha256 must be 64 lower-case hex digits")
        if not isinstance(entry.get("size"), int) or isinstance(entry.get("size"), bool) or entry["size"] <= 0:
            problems.append(f"{label}: size must be a positive number of bytes")
        if "source" in entry and not (isinstance(entry["source"], str) and entry["source"].startswith("https://")):
            problems.append(f"{label}: source must be an https URL")
        conflicts = entry.get("conflicts", [])
        unknown_conflicts = [c for c in conflicts if c not in ids] if isinstance(conflicts, list) else []
        if unknown_conflicts:
            problems.append(f"{label}: conflicts names {', '.join(map(str, unknown_conflicts))}, not in the catalog")
        if assets is not None and not missing:
            problems += asset_problems(entry, assets, label)
    return problems


def load_sources(root):
    """The registry: the repository the download links start at, and each extension's id and folder."""
    data = tomllib.loads((Path(root) / "catalog" / "sources.toml").read_text())
    repository = data.get("catalog", {}).get("repository")
    return repository, {ext_id: entry.get("path", ext_id) for ext_id, entry in data.get("extensions", {}).items()}


def check_sources(root):
    """Why the registry or a registered extension.json in the working tree can't make a catalog entry."""
    root = Path(root)
    repository, sources = load_sources(root)
    problems = []
    if not isinstance(repository, str) or not repository.startswith("https://"):
        problems.append(f"sources.toml: [catalog] repository is {repository!r}, not an https URL")
    for ext_id, path in sources.items():
        manifest_path = root / path / "extension.json"
        if not manifest_path.is_file():
            problems.append(f"{ext_id}: no extension.json at {path}/")
            continue
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("name") != ext_id:
            problems.append(f"{ext_id}: {path}/extension.json names {manifest.get('name')!r}; the registry's id "
                            "and the name must be the same")
        problems += card_problems(card(manifest), ext_id)
        conflicts = manifest.get("conflicts", [])
        unknown = [c for c in conflicts if c not in sources] if isinstance(conflicts, list) else []
        if unknown:
            problems.append(f"{ext_id}: conflicts names {', '.join(map(str, unknown))}, not in the registry")
    registered = {Path(p) for p in sources.values()}
    for manifest_path in sorted(root.glob("*/extension.json")):
        if manifest_path.parent.relative_to(root) not in registered:
            problems.append(f"{manifest_path.parent.name}/ has an extension.json but is not in catalog/sources.toml")
    return problems


def apple_address(value):
    return value & 0xFFFF not in (0, 0xFFFF) and any(lo <= value < hi for lo, hi in APPLE_MEMORY)


def source_addresses(text):
    """Each Apple address written as a hex number in C or assembly source, with its offset: in the code, and in the
    strings of an asm statement, `asm`, `__asm` or `__asm__` and its parentheses; never in comments or other strings."""
    pending, depth = False, 0
    for m in C_TOKEN.finditer(text):
        string, digits, asm, paren = m.groups()
        if asm:
            pending = True
        elif paren == "(":
            if pending or depth:
                depth += 1
            pending = False
        elif paren == ")":
            depth = max(depth - 1, 0)
        elif digits:
            if apple_address(int(digits, 16)):
                yield m.start(), m.group(0)
        elif string and depth:
            for h in ASM_HEX.finditer(string):
                if apple_address(int(h.group(1), 16)):
                    yield m.start() + h.start(), h.group(0)


def address_problems(root):
    """Every Apple address written as a number in a registered extension's C or assembly, outside comments and
    strings other than asm statements'. Extensions name Apple's addresses in sdk/apple.ld and use the name: a symbol,
    or APPLE_LD(name)."""
    root = Path(root)
    problems = []
    for ext_id, path in load_sources(root)[1].items():
        folder = root / path
        for source in sorted(f for f in folder.rglob("*") if f.suffix in SOURCE_SUFFIXES and f.is_file()):
            text = source.read_text(errors="replace")
            for at, literal in source_addresses(text):
                line = text.count("\n", 0, at) + 1
                problems.append(f"{ext_id}: {source.relative_to(root)}:{line}: {literal} is an Apple address; "
                                "name it in sdk/apple.ld and use APPLE_LD(name) or the symbol")
    return problems


def git(root, *args, **kw):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, **kw).stdout


def newest_tag(root, ext_id):
    """The extension's newest `<id>/vX.Y` tag and its version, or None."""
    tags = git(root, "tag", "--list", f"{ext_id}/v*", text=True).split()
    versions = [(parse_version(t[len(ext_id) + 2:]), t) for t in tags]
    versions = [v for v in versions if v[0] is not None]
    return max(versions) if versions else None


def extract(root, tag, path, dest):
    """The folder as it was at the tag, under dest."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=BytesIO(git(root, "archive", "--format=tar", tag, "--", path))) as tar:
        tar.extractall(dest, filter="data")
    return dest / path


def download_release_asset(gh, root, tag, name, dest):
    """Fetch the asset from the tag's GitHub Release into dest; whether it was there."""
    dest.mkdir(parents=True, exist_ok=True)
    done = subprocess.run([gh, "release", "download", tag, "--pattern", name, "--dir", str(dest), "--clobber"],
                          cwd=root, capture_output=True)
    return done.returncode == 0 and (dest / name).is_file()


def build(root, stock, out, repository=None, gh=None, firmware=None):
    """Write the catalog, its assets and the release list into out, or exit naming what is wrong."""
    root, out = Path(root), Path(out)
    sys.path.insert(0, str(ROOT))
    import firmware as located  # finds the firmware repository and rainbos-tools, or exits naming them
    builder = (located.TOOLS / "build_ext.py", "--model", located.MODEL, "--firmware", firmware or located.FIRMWARE)
    registry_repository, sources = load_sources(root)
    repository = repository or os.environ.get("RAINBOS_CATALOG_REPOSITORY") or registry_repository
    if out.exists():
        shutil.rmtree(out)
    work = out / "work"
    entries, releases = [], []
    for ext_id, path in sorted(sources.items()):
        found = newest_tag(root, ext_id)
        if found is None:
            print(f"{ext_id}: no {ext_id}/vX.Y tag yet; left out")
            continue
        version, tag = found
        version_text = f"{version[0]}.{version[1]}"
        try:
            folder = extract(root, tag, path, work / "src" / ext_id)
        except subprocess.CalledProcessError:
            sys.exit(f"{tag}: no {path}/ at the tag")
        manifest = json.loads((folder / "extension.json").read_text())
        entry = card(manifest)
        entry.setdefault("models", MODELS_BEFORE_THE_FIELD)
        problems = card_problems(entry, tag)
        if entry["id"] != ext_id:
            problems.append(f"{tag}: extension.json names {entry['id']!r}, not {ext_id!r}")
        if parse_version(entry["version"]) != version:
            problems.append(f"{tag}: extension.json's version is {entry['version']!r}, not the tag's {version_text}")
        if problems:
            sys.exit("No catalog made:\n  " + "\n  ".join(problems))
        entry["version"] = version_text
        assets = out / "assets" / ext_id
        asset = assets / f"{ext_id}.rbx"
        published = bool(gh) and download_release_asset(gh, root, tag, asset.name, assets)
        if published:
            print(f"{tag}: using the asset already on its release")
        else:
            built = subprocess.run([sys.executable, *builder, "--stock", stock, "--out", work / "ext" / ext_id, folder])
            if built.returncode:
                sys.exit(f"{tag}: the build failed; no catalog made")
            assets.mkdir(parents=True, exist_ok=True)
            shutil.copy(work / "ext" / ext_id / f"{ext_id}.rbx", asset)
        data = asset.read_bytes()
        rbx, why = read_rbx(data)
        if rbx is None:
            sys.exit(f"{tag}: {asset} is not an extension container: {why}")
        entry.update({"min_api": "%d.%d" % rbx["api"], "tag": tag, "url": url_of(repository, ext_id, version_text),
                      "source": f"{repository}/tree/{tag}/{path}", "sha256": hashlib.sha256(data).hexdigest(),
                      "size": len(data)})
        entries.append({k: entry[k] for k in (*REQUIRED, *OPTIONAL) if k in entry})
        releases.append({"tag": tag, "asset": str(asset.relative_to(out)),
                         "title": f"{entry['name']} {version_text}", "published": published})
    cat = {"format": FORMAT, "repository": repository, "extensions": entries}
    problems = validate(cat, out / "assets")
    if problems:
        sys.exit("No catalog made:\n  " + "\n  ".join(problems))
    shutil.rmtree(work)
    (out / "releases.json").write_text(json.dumps(releases, indent=2) + "\n")
    (out / "catalog.json").write_text(json.dumps(cat, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(entries)} extensions in {out / 'catalog.json'}")
    return cat


def commit_identity(root):
    """Environment that gives git an author and committer when none is configured, as on a CI runner."""
    env = dict(os.environ)
    if subprocess.run(["git", "-C", str(root), "config", "user.name"], capture_output=True).returncode:
        for role in ("AUTHOR", "COMMITTER"):
            env.setdefault(f"GIT_{role}_NAME", "RainbOS catalog")
            env.setdefault(f"GIT_{role}_EMAIL", "catalog@users.noreply.github.com")
    return env


def publish(root, out, remote="origin", branch="catalog", gh="gh"):
    """Create each tag's GitHub Release that is missing, with its asset, then commit catalog.json to the branch on
    the remote. Releases go first, so the catalog never links to an asset that isn't there yet."""
    root, out = Path(root), Path(out)
    cat = json.loads((out / "catalog.json").read_text())
    problems = validate(cat, out / "assets")
    if problems:
        sys.exit("Not publishing an invalid catalog:\n  " + "\n  ".join(problems))
    notes = {e["tag"]: e["description"] for e in cat["extensions"]}
    for release in json.loads((out / "releases.json").read_text()):
        if release["published"]:
            continue
        tag, asset = release["tag"], str(out / release["asset"])
        if subprocess.run([gh, "release", "view", tag], cwd=root, capture_output=True).returncode == 0:
            # A release made by hand without the asset. Never --clobber: an asset already there is what apps
            # have downloaded, and build reuses it.
            subprocess.run([gh, "release", "upload", tag, asset], cwd=root, check=True)
        else:
            subprocess.run([gh, "release", "create", tag, asset, "--verify-tag", "--title", release["title"],
                            "--notes", notes[tag]], cwd=root, check=True)
        print(f"{tag}: released {release['asset']}")

    blob = git(root, "hash-object", "-w", str(out / "catalog.json"), text=True).strip()
    tree = subprocess.run(["git", "-C", str(root), "mktree"], input=f"100644 blob {blob}\tcatalog.json\n",
                          check=True, capture_output=True, text=True).stdout.strip()
    parent = git(root, "ls-remote", remote, f"refs/heads/{branch}", text=True).split()
    args = []
    if parent:
        git(root, "fetch", "-q", remote, f"refs/heads/{branch}")
        if git(root, "rev-parse", f"{parent[0]}^{{tree}}", text=True).strip() == tree:
            print(f"{branch}: the catalog is unchanged")
            return
        args = ["-p", parent[0]]
    message = "Catalog: " + ", ".join(f"{e['id']} {e['version']}" for e in cat["extensions"])
    commit = subprocess.run(["git", "-C", str(root), "commit-tree", tree, *args, "-m", message], check=True,
                            capture_output=True, text=True, env=commit_identity(root)).stdout.strip()
    git(root, "push", "-q", remote, f"{commit}:refs/heads/{branch}")
    print(f"{branch}: published {commit[:12]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check the registry and every registered extension.json")
    b = sub.add_parser("build", help="build each tagged extension and write the catalog")
    b.add_argument("--stock", type=Path, required=True, help="Apple's Firmware-4.3.1.1, for the hook sites")
    b.add_argument("--out", type=Path, default=ROOT / "build" / "catalog")
    b.add_argument("--repository", help="the GitHub repository URL the download links start at")
    b.add_argument("--reuse-releases", action="store_true", help="use assets already on GitHub Releases, with gh")
    v = sub.add_parser("validate", help="check a catalog file, and with --assets its containers")
    v.add_argument("catalog", type=Path)
    v.add_argument("--assets", type=Path)
    p = sub.add_parser("publish", help="create missing releases and push catalog.json to the catalog branch")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "catalog")
    p.add_argument("--remote", default="origin")
    p.add_argument("--branch", default="catalog")
    a = ap.parse_args()
    gh = os.environ.get("GH", "gh")
    if a.command == "check":
        problems = check_sources(ROOT) + address_problems(ROOT)
        if problems:
            sys.exit("\n".join(problems))
        print(f"{len(load_sources(ROOT)[1])} extensions registered; each extension.json can make an entry, and no "
              "source writes an Apple address as a number")
    elif a.command == "build":
        build(ROOT, a.stock, a.out, repository=a.repository, gh=gh if a.reuse_releases else None)
    elif a.command == "validate":
        problems = validate(json.loads(a.catalog.read_text()), a.assets)
        if problems:
            sys.exit("\n".join(problems))
        print(f"{a.catalog}: valid")
    else:
        publish(ROOT, a.out, remote=a.remote, branch=a.branch, gh=gh)


if __name__ == "__main__":
    main()
