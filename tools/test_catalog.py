#!/usr/bin/env python3
"""Tests of the extensions catalog: tools/catalog.py's validator, its generator and its publishing step.

    python3 tools/test_catalog.py

The validator and address tests need nothing but Python. The generator and publishing tests make a small git
repository under build/test-catalog with two extensions copied from here, tag one, and build it with the firmware
repository's core/build_ext.py, so they need what that needs: Apple's Firmware-4.3.1.1 (RAINBOW_STOCK), clang, ld.lld
and the arm-none-eabi binutils. Without the firmware they are skipped. Publishing runs against a bare repository standing in
for GitHub and a stand-in for the gh command that records what it was asked to do.
"""

import copy
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import catalog  # noqa: E402

WORK = ROOT / "build" / "test-catalog"
STOCK = Path(os.environ.get("RAINBOW_STOCK", Path.home() / "ipod-research/4g-mono/stock/Firmware-4.3.1.1"))
REPOSITORY = "https://github.com/example/rainbos-extensions"


def container(name, api=(1, 8), version=(1, 0), body=b"\0" * 16):
    """An .rbx with no hooks or relocations, enough for the validator to read its header and trailer."""
    header = b"RBX1" + struct.pack("<HHIIIII20s", *api, len(body), 0, 0, 0, 0, name.encode())
    trailer = b"RBXV" + struct.pack("<HH", *version) if version else b""
    return header + body + trailer


def good_catalog(rbx):
    return {
        "format": 1,
        "repository": REPOSITORY,
        "extensions": [{
            "id": "hold-menu",
            "name": "Hold Menu for Home",
            "description": "Hold Menu on any screen to jump back to the main menu.",
            "where": "Everywhere",
            "version": "1.0",
            "models": ["ipod-4g-mono"],
            "min_api": "1.8",
            "tag": "hold-menu/v1.0",
            "url": f"{REPOSITORY}/releases/download/hold-menu/v1.0/hold-menu.rbx",
            "source": f"{REPOSITORY}/tree/hold-menu/v1.0/hold-menu",
            "sha256": hashlib.sha256(rbx).hexdigest(),
            "size": len(rbx),
        }],
    }


class Validate(unittest.TestCase):
    def setUp(self):
        self.rbx = container("hold-menu")
        self.assets = WORK / "assets"
        shutil.rmtree(self.assets, ignore_errors=True)
        (self.assets / "hold-menu").mkdir(parents=True)
        (self.assets / "hold-menu" / "hold-menu.rbx").write_bytes(self.rbx)

    def assertBad(self, cat, words, assets=None):
        problems = catalog.validate(cat, assets)
        self.assertTrue(problems, "the validator passed a bad catalog")
        self.assertIn(words, "\n".join(problems))

    def entry_with(self, **changes):
        cat = good_catalog(self.rbx)
        for key, value in changes.items():
            if value is None:
                del cat["extensions"][0][key]
            else:
                cat["extensions"][0][key] = value
        return cat

    def test_good_catalog_passes(self):
        self.assertEqual(catalog.validate(good_catalog(self.rbx)), [])
        self.assertEqual(catalog.validate(good_catalog(self.rbx), self.assets), [])

    def test_optional_fields(self):
        cat = self.entry_with(menu_item={"menu": "Settings", "after": "EQ", "label": "Hold"}, developer=False,
                              conflicts=[])
        self.assertEqual(catalog.validate(cat), [])
        self.assertBad(self.entry_with(menu_item={"menu": "Extras", "after": "EQ", "label": "Hold"}), "menu_item")
        self.assertBad(self.entry_with(conflicts="up-next"), "conflicts")
        self.assertBad(self.entry_with(conflicts=["nothing-here"]), "conflicts")

    def test_missing_field(self):
        for key in ("id", "name", "description", "where", "version", "models", "min_api", "tag", "url", "sha256",
                    "size"):
            with self.subTest(key=key):
                self.assertBad(self.entry_with(**{key: None}), key)

    def test_unknown_field(self):
        self.assertBad(self.entry_with(colour="red"), "colour")

    def test_bad_values(self):
        self.assertBad(self.entry_with(version="1.0.0"), "version")
        self.assertBad(self.entry_with(min_api="one"), "min_api")
        self.assertBad(self.entry_with(sha256="abc"), "sha256")
        self.assertBad(self.entry_with(size=0), "size")
        self.assertBad(self.entry_with(name=" "), "name")
        self.assertBad(self.entry_with(id="Hold Menu"), "id")
        self.assertBad(self.entry_with(id="a-name-of-twenty-chars"), "id")
        self.assertBad(self.entry_with(models=[]), "models")
        self.assertBad(self.entry_with(models="ipod-4g-mono"), "models")
        self.assertBad(self.entry_with(models=["ipod-4g-mono", "ipod-video"]), "ipod-video")

    def test_tag_and_url_follow_id_and_version(self):
        self.assertBad(self.entry_with(tag="hold-menu/v1.1"), "tag")
        self.assertBad(self.entry_with(url=f"{REPOSITORY}/releases/download/hold-menu/v1.1/hold-menu.rbx"), "url")
        self.assertBad(self.entry_with(url="http://example.com/hold-menu.rbx"), "url")

    def test_catalog_level(self):
        cat = good_catalog(self.rbx)
        cat["format"] = 2
        self.assertBad(cat, "format")
        cat = good_catalog(self.rbx)
        cat["extensions"].append(copy.deepcopy(cat["extensions"][0]))
        self.assertBad(cat, "twice")
        self.assertBad({"format": 1, "repository": REPOSITORY}, "extensions")

    def test_asset_must_match(self):
        self.assertBad(self.entry_with(sha256="0" * 64), "sha256", self.assets)
        self.assertBad(self.entry_with(size=len(self.rbx) + 1), "size", self.assets)
        cases = {"name": container("up-next"), "version": container("hold-menu", version=(1, 1)),
                 "min_api": container("hold-menu", api=(1, 7)), "RBX1": b"RBX0" + self.rbx[4:]}
        for words, rbx in cases.items():
            with self.subTest(words=words):
                (self.assets / "hold-menu" / "hold-menu.rbx").write_bytes(rbx)
                cat = self.entry_with(sha256=hashlib.sha256(rbx).hexdigest(), size=len(rbx))
                self.assertBad(cat, words, self.assets)
        (self.assets / "hold-menu" / "hold-menu.rbx").unlink()
        self.assertBad(good_catalog(self.rbx), "no asset", self.assets)


class Sources(unittest.TestCase):
    def test_this_repository_registry_checks(self):
        self.assertEqual(catalog.check_sources(ROOT), [])

    def test_bad_registry(self):
        repo = WORK / "sources"
        shutil.rmtree(repo, ignore_errors=True)
        (repo / "catalog").mkdir(parents=True)
        shutil.copytree(ROOT / "hold-menu", repo / "hold-menu")
        (repo / "catalog" / "sources.toml").write_text(
            '[catalog]\nrepository = "https://github.com/example/x"\n\n'
            '[extensions.hold-menu]\npath = "hold-menu"\n\n[extensions.missing]\npath = "missing"\n')
        self.assertIn("missing", "\n".join(catalog.check_sources(repo)))
        (repo / "catalog" / "sources.toml").write_text(
            '[catalog]\nrepository = "https://github.com/example/x"\n\n[extensions.other]\npath = "hold-menu"\n')
        self.assertIn("other", "\n".join(catalog.check_sources(repo)))

    def test_models_checked(self):
        repo = WORK / "models"
        shutil.rmtree(repo, ignore_errors=True)
        (repo / "catalog").mkdir(parents=True)
        shutil.copytree(ROOT / "hold-menu", repo / "hold-menu")
        (repo / "catalog" / "sources.toml").write_text(
            '[catalog]\nrepository = "https://github.com/example/x"\n\n[extensions.hold-menu]\npath = "hold-menu"\n')
        self.assertEqual(catalog.check_sources(repo), [])
        manifest_path = repo / "hold-menu" / "extension.json"
        manifest = json.loads(manifest_path.read_text())
        for models, words in ((None, "models must be"), (["ipod-video"], "ipod-video")):
            with self.subTest(models=models):
                if models is None:
                    manifest.pop("models")
                else:
                    manifest["models"] = models
                manifest_path.write_text(json.dumps(manifest))
                self.assertIn(words, "\n".join(catalog.check_sources(repo)))


class Addresses(unittest.TestCase):
    def test_this_repository_names_apple_addresses(self):
        self.assertEqual(catalog.address_problems(ROOT), [])

    def test_apple_addresses_as_numbers_fail(self):
        repo = WORK / "addresses"
        shutil.rmtree(repo, ignore_errors=True)
        (repo / "catalog").mkdir(parents=True)
        (repo / "x" / "sub").mkdir(parents=True)
        (repo / "catalog" / "sources.toml").write_text('[extensions.x]\npath = "x"\n')
        (repo / "x" / "x.c").write_text(
            "#define SCOPE (*(volatile u32 *)0x1041bab4)\n"   # a data word through the uncached window
            "f = 0xa2fe0u;\n"                                 # code
            "#define MB 0x40000588\n"                         # fast RAM
            "/* Apple's 0xa2fe0 */ s = \"0x1041bab4\"; // 0x29030\n"
            "a = 0x6000d038; b = 0x314f4d52u; c = 0xffffff; d = 0x10ffff; e = 0x10000; g = 0x200000;\n"
            "h = 0x10000000u; i = 0x3320; j = 1000000; k = 0x1580; l = APPLE_LD(apple_mkdir);\n")
        (repo / "x" / "sub" / "probe.h").write_text("#define LIST_VTABLE 0x29030u\n")
        problems = catalog.address_problems(repo)
        self.assertEqual([p.split(" is ")[0] for p in problems],
                         ["x: x/sub/probe.h:1: 0x29030u", "x: x/x.c:1: 0x1041bab4", "x: x/x.c:2: 0xa2fe0u",
                          "x: x/x.c:3: 0x40000588"])

    def test_asm_strings_are_checked(self):
        repo = WORK / "addresses-asm"
        shutil.rmtree(repo, ignore_errors=True)
        (repo / "catalog").mkdir(parents=True)
        (repo / "x").mkdir()
        (repo / "catalog" / "sources.toml").write_text('[extensions.x]\npath = "x"\n')
        (repo / "x" / "x.c").write_text(
            "__asm__(\n"
            "    \"    ldr r0, =0x1041bab4\\n\"\n"               # a data word in a top-level block
            "    \"    bic r2, r2, #0x8000\\n\"\n"               # a mask
            "    \"    mov r6, #0x1800\\n\"); /* 0x29030 */\n"
            "const char *s = \"0xa2fe0\";\n"                     # an ordinary string
            "void f(void) { __asm__ volatile(\"mov %0, sp @ 0x40000588\" : \"=r\"(sp) : \"i\"(0x200000)); }\n"
            "void g(void) { asm(\"b 0x0011640c\"); }\n")
        self.assertEqual([p.split(" is ")[0] for p in catalog.address_problems(repo)],
                         ["x: x/x.c:2: 0x1041bab4", "x: x/x.c:6: 0x40000588", "x: x/x.c:7: 0x0011640c"])


class FetchStock(unittest.TestCase):
    """The workflow's firmware step, with a stand-in file, since the real one must not be copied around."""

    def test_url_and_hash(self):
        import fetch_stock
        folder = WORK / "fetch"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        source = folder / "source.bin"
        source.write_bytes(b"not apple's firmware")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        fetch_stock.fetch(folder / "got", url=source.as_uri(), expect=digest)
        self.assertEqual((folder / "got").read_bytes(), source.read_bytes())
        with self.assertRaises(SystemExit) as raised:
            fetch_stock.fetch(folder / "bad", local=source, expect="0" * 64)
        self.assertIn("SHA-256", str(raised.exception))
        self.assertFalse((folder / "bad").exists())
        with self.assertRaises(SystemExit):
            fetch_stock.fetch(folder / "none")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def bare(repo, *args):
    return subprocess.run(["git", f"--git-dir={repo}", *args], check=True, capture_output=True,
                          text=True).stdout.strip()


@unittest.skipUnless(STOCK.exists(), f"needs Apple's firmware at {STOCK}")
class Generate(unittest.TestCase):
    """A repository with hold-menu tagged at 1.0 and then 1.1, and long-names registered but never tagged."""

    @classmethod
    def setUpClass(cls):
        cls.repo = WORK / "repo"
        shutil.rmtree(cls.repo, ignore_errors=True)
        cls.repo.mkdir(parents=True)
        git(cls.repo, "init", "-q", "-b", "main")
        git(cls.repo, "config", "user.email", "test@example.com")
        git(cls.repo, "config", "user.name", "Test")
        (cls.repo / "catalog").mkdir()
        (cls.repo / "catalog" / "sources.toml").write_text(
            f'[catalog]\nrepository = "{REPOSITORY}"\n\n[extensions.hold-menu]\npath = "hold-menu"\n\n'
            '[extensions.long-names]\npath = "long-names"\n')
        for name in ("hold-menu", "long-names"):
            shutil.copytree(ROOT / name, cls.repo / name, ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        # hold-menu's tags come from before extension.json had models, as the published tags do.
        cls.set_models(cls.repo / "hold-menu", None)
        git(cls.repo, "add", ".")
        git(cls.repo, "commit", "-q", "-m", "hold-menu 1.0")
        git(cls.repo, "tag", "hold-menu/v1.0")
        cls.set_version(cls.repo / "hold-menu", "1.1")
        with open(cls.repo / "hold-menu" / "hold_menu.c", "a") as f:
            f.write("\n/* 1.1 */\n")
        git(cls.repo, "commit", "-q", "-am", "hold-menu 1.1")
        git(cls.repo, "tag", "hold-menu/v1.1")
        # A later commit that the catalog must not see: it is not tagged.
        cls.set_version(cls.repo / "hold-menu", "1.2")
        git(cls.repo, "commit", "-q", "-am", "hold-menu 1.2, untagged")
        cls.out = WORK / "out"
        catalog.build(cls.repo, STOCK, cls.out, repository=REPOSITORY)
        cls.cat = json.loads((cls.out / "catalog.json").read_text())

    @staticmethod
    def set_version(folder, version):
        manifest = json.loads((folder / "extension.json").read_text())
        manifest["version"] = version
        (folder / "extension.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    @staticmethod
    def set_models(folder, models):
        manifest = json.loads((folder / "extension.json").read_text())
        if models is None:
            manifest.pop("models", None)
        else:
            manifest["models"] = models
        (folder / "extension.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    def test_newest_tag_only(self):
        self.assertEqual([e["id"] for e in self.cat["extensions"]], ["hold-menu"])
        entry = self.cat["extensions"][0]
        self.assertEqual((entry["version"], entry["tag"]), ("1.1", "hold-menu/v1.1"))
        self.assertEqual(entry["url"], f"{REPOSITORY}/releases/download/hold-menu/v1.1/hold-menu.rbx")
        self.assertEqual((entry["name"], entry["where"]), ("Hold Menu for Home", "Everywhere"))
        self.assertEqual(entry["models"], ["ipod-4g-mono"])
        rbx = (self.out / "assets" / "hold-menu" / "hold-menu.rbx").read_bytes()
        self.assertEqual(entry["min_api"], "%d.%d" % struct.unpack_from("<HH", rbx, 4))

    def test_output_validates_against_its_assets(self):
        self.assertEqual(catalog.validate(self.cat, self.out / "assets"), [])
        rbx = (self.out / "assets" / "hold-menu" / "hold-menu.rbx").read_bytes()
        self.assertEqual(rbx[-8:], b"RBXV" + struct.pack("<HH", 1, 1))

    def test_releases_list_what_to_publish(self):
        releases = json.loads((self.out / "releases.json").read_text())
        self.assertEqual(releases, [{"tag": "hold-menu/v1.1", "asset": "assets/hold-menu/hold-menu.rbx",
                                     "title": "Hold Menu for Home 1.1", "published": False}])

    def test_tag_whose_version_disagrees_fails(self):
        repo = WORK / "repo-bad"
        shutil.rmtree(repo, ignore_errors=True)
        shutil.copytree(self.repo, repo)
        git(repo, "tag", "hold-menu/v1.3")
        shutil.rmtree(WORK / "out-bad", ignore_errors=True)
        with self.assertRaises(SystemExit) as raised:
            catalog.build(repo, STOCK, WORK / "out-bad", repository=REPOSITORY)
        self.assertIn("hold-menu/v1.3", str(raised.exception))
        self.assertFalse((WORK / "out-bad" / "catalog.json").exists())

    def test_tag_with_an_unknown_model_fails(self):
        repo = WORK / "repo-model"
        shutil.rmtree(repo, ignore_errors=True)
        shutil.copytree(self.repo, repo)
        self.set_version(repo / "hold-menu", "1.3")
        self.set_models(repo / "hold-menu", ["ipod-video"])
        git(repo, "commit", "-q", "-am", "hold-menu 1.3 for another model")
        git(repo, "tag", "hold-menu/v1.3")
        shutil.rmtree(WORK / "out-model", ignore_errors=True)
        with self.assertRaises(SystemExit) as raised:
            catalog.build(repo, STOCK, WORK / "out-model", repository=REPOSITORY)
        self.assertIn("ipod-video", str(raised.exception))
        self.assertFalse((WORK / "out-model" / "catalog.json").exists())

    def test_reuses_a_published_asset(self):
        published = WORK / "published"
        shutil.rmtree(published, ignore_errors=True)
        (published / "hold-menu").mkdir(parents=True)
        old = (self.out / "assets" / "hold-menu" / "hold-menu.rbx").read_bytes()
        # As if a different compiler built the release: the same header and trailer, a different image byte.
        changed = bytearray(old)
        changed[-9] ^= 0xFF
        (published / "hold-menu" / "hold-menu.rbx").write_bytes(changed)
        gh = FakeGh(WORK / "gh-reuse", {"hold-menu/v1.1": published / "hold-menu" / "hold-menu.rbx"})
        out = WORK / "out-reuse"
        catalog.build(self.repo, STOCK, out, repository=REPOSITORY, gh=gh.command)
        cat = json.loads((out / "catalog.json").read_text())
        self.assertEqual(cat["extensions"][0]["sha256"], hashlib.sha256(changed).hexdigest())
        self.assertEqual(catalog.validate(cat, out / "assets"), [])
        self.assertTrue(json.loads((out / "releases.json").read_text())[0]["published"])

    def test_publish(self):
        remote = WORK / "remote.git"
        shutil.rmtree(remote, ignore_errors=True)
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        if "origin" in git(self.repo, "remote").split():
            git(self.repo, "remote", "remove", "origin")
        git(self.repo, "remote", "add", "origin", str(remote))
        gh = FakeGh(WORK / "gh-publish", {})
        catalog.publish(self.repo, self.out, remote="origin", gh=gh.command)
        self.assertEqual(gh.calls()[-1][:3], ["release", "create", "hold-menu/v1.1"])
        self.assertIn(str(self.out / "assets" / "hold-menu" / "hold-menu.rbx"), gh.calls()[-1])
        published = json.loads(bare(remote, "show", "catalog:catalog.json"))
        self.assertEqual(published, self.cat)
        first = bare(remote, "rev-parse", "catalog")
        # Publishing the same catalog again makes no new commit.
        catalog.publish(self.repo, self.out, remote="origin", gh=gh.command)
        self.assertEqual(bare(remote, "rev-parse", "catalog"), first)


class FakeGh:
    """A stand-in for the gh command: it logs each call, says a release exists for the tags it holds, and downloads
    their assets."""

    def __init__(self, folder, releases):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        self.log = folder / "calls.jsonl"
        (folder / "releases.json").write_text(json.dumps({t: str(p) for t, p in releases.items()}))
        script = folder / "gh"
        script.write_text(f"""#!{sys.executable}
import json, shutil, sys
from pathlib import Path
args = sys.argv[1:]
with open({str(self.log)!r}, "a") as f:
    f.write(json.dumps(args) + "\\n")
releases = json.loads(Path({str(folder / "releases.json")!r}).read_text())
if args[:2] == ["release", "view"]:
    sys.exit(0 if args[2] in releases else 1)
if args[:2] == ["release", "download"]:
    if args[2] not in releases:
        sys.exit(1)
    shutil.copy(releases[args[2]], Path(args[args.index("--dir") + 1]) / Path(releases[args[2]]).name)
""")
        script.chmod(0o755)
        self.command = str(script)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []


if __name__ == "__main__":
    unittest.main()
