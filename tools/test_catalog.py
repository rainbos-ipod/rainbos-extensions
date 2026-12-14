#!/usr/bin/env python3
"""Tests of the extensions catalog: tools/catalog.py's validator, its generator and its publishing step.

    python3 tools/test_catalog.py

The validator and address tests need nothing but Python. The generator and publishing tests make a small git
repository under build/test-catalog with two extensions copied from here, tag one, and build it with rainbos-tools'
build_ext.py against the firmware repository, so they need what that needs: Apple's Firmware-4.3.1.1 (RAINBOW_STOCK),
clang, ld.lld and the arm-none-eabi binutils. Without the firmware they are skipped. The tests of a second model build
for a made-up one, made-up-ipod, whose firmware repository is a copy of the 4G's sdk/ with API 1.99 and whose
rainbos-tools is a copy with the model added to models.py, all under build/test-catalog. Publishing runs against a bare
repository standing in for GitHub and a stand-in for the gh command that records what it was asked to do. fetch_stock.py,
the workflow's firmware step, is rainbos-tools' and tested there.
"""

import copy
import hashlib
import json
import os
import re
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
    url = f"{REPOSITORY}/releases/download/hold-menu/v1.0/hold-menu.rbx"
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
            "url": url,
            "source": f"{REPOSITORY}/tree/hold-menu/v1.0/hold-menu",
            "sha256": hashlib.sha256(rbx).hexdigest(),
            "size": len(rbx),
            "files": {"ipod-4g-mono": {"min_api": "1.8", "url": url, "sha256": hashlib.sha256(rbx).hexdigest(),
                                       "size": len(rbx)}},
        }],
    }


def made_up_file(rbx, ext_id="hold-menu", version="1.0"):
    return {"min_api": "%d.%d" % struct.unpack_from("<HH", rbx, 4),
            "url": f"{REPOSITORY}/releases/download/{ext_id}/v{version}/{ext_id}-made-up-ipod.rbx",
            "sha256": hashlib.sha256(rbx).hexdigest(), "size": len(rbx)}


class MadeUpModel:
    """catalog.MODELS with made-up-ipod, while the test runs."""

    def __enter__(self):
        self.models = catalog.MODELS
        catalog.MODELS = (*catalog.MODELS, "made-up-ipod")

    def __exit__(self, *_):
        catalog.MODELS = self.models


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
            if key in catalog.FILE_FIELDS and value is not None:
                cat["extensions"][0]["files"]["ipod-4g-mono"][key] = value
        return cat

    def two_models(self):
        """hold-menu for the 4G mono and made-up-ipod, its made-up container 1.99 and in the assets."""
        made_up = container("hold-menu", api=(1, 99))
        (self.assets / "hold-menu" / "hold-menu-made-up-ipod.rbx").write_bytes(made_up)
        cat = good_catalog(self.rbx)
        cat["extensions"][0]["models"].append("made-up-ipod")
        cat["extensions"][0]["files"]["made-up-ipod"] = made_up_file(made_up)
        return cat

    def made_up_only(self):
        """long-names, for made-up-ipod only, in other_extensions."""
        rbx = container("long-names", api=(1, 99))
        (self.assets / "long-names").mkdir(exist_ok=True)
        (self.assets / "long-names" / "long-names-made-up-ipod.rbx").write_bytes(rbx)
        cat = good_catalog(self.rbx)
        entry = dict(cat["extensions"][0], id="long-names", name="Long Names", models=["made-up-ipod"],
                     tag="long-names/v1.0", files={"made-up-ipod": made_up_file(rbx, "long-names")})
        for key in catalog.FILE_FIELDS:
            del entry[key]
        cat["other_extensions"] = [entry]
        return cat

    def test_each_models_file(self):
        with MadeUpModel():
            self.assertEqual(catalog.validate(self.two_models(), self.assets), [])
            cat = self.two_models()
            del cat["extensions"][0]["files"]["made-up-ipod"]
            self.assertBad(cat, "not the models")
            cat = self.two_models()
            cat["extensions"][0]["files"]["made-up-ipod"]["url"] = cat["extensions"][0]["url"]
            self.assertBad(cat, "hold-menu-made-up-ipod.rbx")
            cat = self.two_models()
            del cat["extensions"][0]["files"]["made-up-ipod"]["min_api"]
            self.assertBad(cat, "must have exactly")
            cat = self.two_models()
            cat["extensions"][0]["files"]["made-up-ipod"]["min_api"] = "1.8"
            self.assertBad(cat, "files' made-up-ipod: the container was built for API 1.99", self.assets)
            cat = self.two_models()
            cat["extensions"][0]["files"]["made-up-ipod"]["sha256"] = "0" * 64
            self.assertBad(cat, "files' made-up-ipod: sha256 does not match", self.assets)
            cat = self.two_models()
            (self.assets / "hold-menu" / "hold-menu-made-up-ipod.rbx").unlink()
            self.assertBad(cat, "files' made-up-ipod: no asset", self.assets)

    def test_the_4g_monos_file_is_the_entrys_own(self):
        cat = good_catalog(self.rbx)
        cat["extensions"][0]["files"]["ipod-4g-mono"]["min_api"] = "1.7"
        self.assertBad(cat, "differs from the entry's own")
        self.assertBad(self.entry_with(files=None), "missing files")
        self.assertBad(self.entry_with(files=[]), "files must be an object")

    def test_other_extensions_hold_entries_not_for_the_4g_mono(self):
        with MadeUpModel():
            self.assertEqual(catalog.validate(self.made_up_only(), self.assets), [])
            cat = self.made_up_only()
            cat["other_extensions"][0]["url"] = cat["extensions"][0]["url"]
            self.assertBad(cat, "only an entry for ipod-4g-mono has")
            cat = self.made_up_only()
            cat["other_extensions"][0]["models"] = ["ipod-4g-mono", "made-up-ipod"]
            self.assertBad(cat, "belongs in extensions")
            cat = self.made_up_only()
            cat["extensions"].append(cat.pop("other_extensions")[0])
            self.assertBad(cat, "belongs in other_extensions")
            cat = self.made_up_only()
            cat["other_extensions"][0]["id"] = "hold-menu"
            self.assertBad(cat, "twice")
            cat = self.made_up_only()
            cat["extensions"][0]["conflicts"] = ["long-names"]
            self.assertEqual(catalog.validate(cat), [])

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
                    "size", "files"):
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

    def test_rainbos_model_does_not_move_the_4g_monos_build(self):
        """RAINBOS_MODEL picks the model the extensions' tests run on. The catalog builds the 4G mono's entry against
        rainbos-4g whatever it names, and a value that is no model doesn't stop it. hold-menu names an Apple address
        only rainbos-4g's apple.ld has, so built against another model's repository it would not compile."""
        built = (self.out / "assets" / "hold-menu" / "hold-menu.rbx").read_bytes()
        saved = os.environ.get("RAINBOS_MODEL")
        try:
            for model in ("ipod-video-5g", "no-such-ipod"):
                with self.subTest(model=model):
                    os.environ["RAINBOS_MODEL"] = model
                    # Were the catalog to import firmware.py again, it would read RAINBOS_MODEL afresh.
                    sys.modules.pop("firmware", None)
                    out = WORK / f"out-rainbos-model-{model}"
                    catalog.build(self.repo, STOCK, out, repository=REPOSITORY)
                    self.assertEqual((out / "assets" / "hold-menu" / "hold-menu.rbx").read_bytes(), built)
                    self.assertEqual(json.loads((out / "catalog.json").read_text()), self.cat)
        finally:
            if saved is None:
                os.environ.pop("RAINBOS_MODEL", None)
            else:
                os.environ["RAINBOS_MODEL"] = saved
            sys.modules.pop("firmware", None)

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


MADE_UP_MODEL = """
MODELS["made-up-ipod"] = Model(
    id="made-up-ipod", firmware="rainbos-made-up", variable="RAINBOS_MADE_UP_FIRMWARE", retailos="3.1.1",
    stock="Firmware-4.3.1.1", stock_sha256=MODELS["ipod-4g-mono"].stock_sha256,
    image_at=MODELS["ipod-4g-mono"].image_at, image_len=MODELS["ipod-4g-mono"].image_len, core_card={})
"""


@unittest.skipUnless(STOCK.exists(), f"needs Apple's firmware at {STOCK}")
class SecondModel(unittest.TestCase):
    """A repository with hold-menu tagged for the 4G mono and made-up-ipod, and mono-audio for made-up-ipod only.
    made-up-ipod is a fixture: rainbos-tools with it in models.py, and its firmware repository, an sdk/ whose
    rainbos.h gives API 1.99. Its Apple firmware is the 4G mono's, so the hook sites check."""

    @classmethod
    def setUpClass(cls):
        tools = catalog.tools_repository()
        four_g = catalog.four_g_firmware(tools)
        cls.tools = WORK / "made-up-tools"
        shutil.rmtree(cls.tools, ignore_errors=True)
        cls.tools.mkdir(parents=True)
        for name in ("build_ext.py", "toolchain.py"):
            shutil.copy(tools / name, cls.tools / name)
        (cls.tools / "models.py").write_text((tools / "models.py").read_text() + MADE_UP_MODEL)
        made_up = WORK / "rainbos-made-up"
        shutil.rmtree(made_up, ignore_errors=True)
        (made_up / "sdk").mkdir(parents=True)
        shutil.copy(four_g / "sdk" / "apple.ld", made_up / "sdk" / "apple.ld")
        header = (four_g / "sdk" / "rainbos.h").read_text()
        (made_up / "sdk" / "rainbos.h").write_text(
            re.sub(r"#define RAINBOS_API_MINOR \d+", "#define RAINBOS_API_MINOR 99", header))
        cls.environ = os.environ.get("RAINBOS_MADE_UP_FIRMWARE")
        os.environ["RAINBOS_MADE_UP_FIRMWARE"] = str(made_up)
        cls.models = MadeUpModel()
        cls.models.__enter__()

        cls.repo = WORK / "repo-models"
        shutil.rmtree(cls.repo, ignore_errors=True)
        cls.repo.mkdir(parents=True)
        git(cls.repo, "init", "-q", "-b", "main")
        git(cls.repo, "config", "user.email", "test@example.com")
        git(cls.repo, "config", "user.name", "Test")
        (cls.repo / "catalog").mkdir()
        (cls.repo / "catalog" / "sources.toml").write_text(
            f'[catalog]\nrepository = "{REPOSITORY}"\n\n[extensions.hold-menu]\npath = "hold-menu"\n\n'
            '[extensions.mono-audio]\npath = "mono-audio"\n')
        for name, models in (("hold-menu", ["ipod-4g-mono", "made-up-ipod"]), ("mono-audio", ["made-up-ipod"])):
            shutil.copytree(ROOT / name, cls.repo / name, ignore=shutil.ignore_patterns("test_*", "__pycache__"))
            Generate.set_models(cls.repo / name, models)
        git(cls.repo, "add", ".")
        git(cls.repo, "commit", "-q", "-m", "two models")
        for name in ("hold-menu", "mono-audio"):
            version = json.loads((cls.repo / name / "extension.json").read_text())["version"]
            git(cls.repo, "tag", f"{name}/v{version}")
        cls.stocks = {"ipod-4g-mono": STOCK, "made-up-ipod": STOCK}
        cls.out = WORK / "out-models"
        catalog.build(cls.repo, cls.stocks, cls.out, repository=REPOSITORY, tools=cls.tools)
        cls.cat = json.loads((cls.out / "catalog.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.models.__exit__()
        if cls.environ is None:
            os.environ.pop("RAINBOS_MADE_UP_FIRMWARE", None)
        else:
            os.environ["RAINBOS_MADE_UP_FIRMWARE"] = cls.environ

    def test_a_container_for_each_model(self):
        assets = self.out / "assets"
        self.assertEqual(sorted(str(p.relative_to(assets)) for p in assets.rglob("*.rbx")),
                         ["hold-menu/hold-menu-made-up-ipod.rbx", "hold-menu/hold-menu.rbx",
                          "mono-audio/mono-audio-made-up-ipod.rbx"])
        four_g, made_up = (assets / "hold-menu" / n for n in ("hold-menu.rbx", "hold-menu-made-up-ipod.rbx"))
        self.assertEqual(struct.unpack_from("<HH", four_g.read_bytes(), 4), catalog.parse_version(
            self.cat["extensions"][0]["min_api"]))
        self.assertEqual(struct.unpack_from("<HH", made_up.read_bytes(), 4), (1, 99))
        self.assertEqual(catalog.read_rbx(made_up.read_bytes())[0]["name"], "hold-menu")

    def test_the_catalog_lists_each_models_file(self):
        self.assertEqual(catalog.validate(self.cat, self.out / "assets"), [])
        (entry,), (other,) = self.cat["extensions"], self.cat["other_extensions"]
        self.assertEqual(list(entry["files"]), ["ipod-4g-mono", "made-up-ipod"])
        self.assertEqual(entry["url"], f"{REPOSITORY}/releases/download/{entry['tag']}/hold-menu.rbx")
        self.assertEqual(entry["files"]["ipod-4g-mono"], {k: entry[k] for k in catalog.FILE_FIELDS})
        self.assertEqual(entry["files"]["made-up-ipod"]["url"],
                         f"{REPOSITORY}/releases/download/{entry['tag']}/hold-menu-made-up-ipod.rbx")
        self.assertEqual(entry["files"]["made-up-ipod"]["min_api"], "1.99")
        self.assertEqual(other["id"], "mono-audio")
        self.assertEqual(list(other["files"]), ["made-up-ipod"])
        self.assertFalse(set(catalog.FILE_FIELDS) & set(other))

    def test_releases_list_each_asset(self):
        releases = json.loads((self.out / "releases.json").read_text())
        self.assertEqual([(r["tag"].split("/")[0], r["asset"]) for r in releases],
                         [("hold-menu", "assets/hold-menu/hold-menu.rbx"),
                          ("hold-menu", "assets/hold-menu/hold-menu-made-up-ipod.rbx"),
                          ("mono-audio", "assets/mono-audio/mono-audio-made-up-ipod.rbx")])

    def test_a_model_without_its_firmware_fails(self):
        out = WORK / "out-models-no-stock"
        with self.assertRaises(SystemExit) as raised:
            catalog.build(self.repo, STOCK, out, repository=REPOSITORY, tools=self.tools)
        self.assertIn("--stock made-up-ipod=FILE", str(raised.exception))
        self.assertFalse((out / "catalog.json").exists())

    def test_stock_arguments(self):
        self.assertEqual(catalog.stocks_of([str(STOCK), "made-up-ipod=/x/y"]),
                         {"ipod-4g-mono": STOCK, "made-up-ipod": Path("/x/y")})
        with self.assertRaises(SystemExit):
            catalog.stocks_of([str(STOCK), "ipod-4g-mono=/x/y"])

    def test_reuses_each_published_asset(self):
        tag = self.cat["extensions"][0]["tag"]
        # Only the 4G mono's asset is on the release; the made-up model's is built.
        gh = FakeGh(WORK / "gh-models", {tag: self.out / "assets" / "hold-menu" / "hold-menu.rbx"})
        out = WORK / "out-models-reuse"
        catalog.build(self.repo, self.stocks, out, repository=REPOSITORY, gh=gh.command, tools=self.tools)
        self.assertEqual(json.loads((out / "catalog.json").read_text()), self.cat)
        self.assertEqual([r["published"] for r in json.loads((out / "releases.json").read_text())],
                         [True, False, False])

    def test_publish_uploads_each_asset(self):
        remote = WORK / "remote-models.git"
        shutil.rmtree(remote, ignore_errors=True)
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        if "origin" in git(self.repo, "remote").split():
            git(self.repo, "remote", "remove", "origin")
        git(self.repo, "remote", "add", "origin", str(remote))
        tag = self.cat["extensions"][0]["tag"]
        # The 4G mono's asset is uploaded to a release that already exists, then the made-up model's.
        gh = FakeGh(WORK / "gh-models-publish", {tag: []})
        catalog.publish(self.repo, self.out, remote="origin", gh=gh.command)
        sent = [c for c in gh.calls() if c[1] in ("create", "upload")]
        self.assertEqual([(c[1], c[2], Path(c[3]).name) for c in sent],
                         [("upload", tag, "hold-menu.rbx"), ("upload", tag, "hold-menu-made-up-ipod.rbx"),
                          ("create", self.cat["other_extensions"][0]["tag"], "mono-audio-made-up-ipod.rbx")])
        self.assertEqual(json.loads(bare(remote, "show", "catalog:catalog.json")), self.cat)


class FakeGh:
    """A stand-in for the gh command: it logs each call, says a release exists for the tags it holds, and downloads
    their assets, a path or a list of paths for each tag."""

    def __init__(self, folder, releases):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        self.log = folder / "calls.jsonl"
        (folder / "releases.json").write_text(json.dumps(
            {t: [str(p) for p in (ps if isinstance(ps, list) else [ps])] for t, ps in releases.items()}))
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
    pattern = args[args.index("--pattern") + 1]
    found = [p for p in releases.get(args[2], []) if Path(p).name == pattern]
    if not found:
        sys.exit(1)
    shutil.copy(found[0], Path(args[args.index("--dir") + 1]) / pattern)
""")
        script.chmod(0o755)
        self.command = str(script)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []


if __name__ == "__main__":
    unittest.main()
