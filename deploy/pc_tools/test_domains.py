#!/usr/bin/env python3
"""Tests for the domain packs and their language overlays

  python3 -m unittest test_domains -v     (from deploy/pc_tools)

Uses no network. Edits happen in temporary copies of scenarios/ and of the language data (the real files are not touched).
"""
from __future__ import annotations
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import os  # noqa: E402
os.environ["EFANTAS_LANG"] = "ko"   # these tests read a Korean server's texts (the server's language is fixed at import) — even when the shell names another; EveryServerLanguage starts both servers itself

import compile_query as cq  # noqa: E402
import domains as D  # noqa: E402


class SelfTest(unittest.TestCase):
    def test_self_test_passes(self):
        """It passes and leaves nothing in the temporary folder (it used to leave two folders on every run)."""
        out = io.StringIO()
        scratch = tempfile.mkdtemp(prefix="domains_self_test_tmp_")
        keep, tempfile.tempdir = tempfile.tempdir, scratch
        try:
            with contextlib.redirect_stdout(out):
                rc = D.self_test()
        finally:
            tempfile.tempdir = keep
            left = sorted(p.name for p in Path(scratch).iterdir())
            shutil.rmtree(scratch, ignore_errors=True)
        self.assertEqual(rc, 0, "\n".join(line for line in out.getvalue().splitlines() if not line.startswith("  ok")))
        self.assertEqual(left, [])


class EditedCopies(unittest.TestCase):
    """A maintainer's edits to a shipped pack or its overlay, in copies that serve as the built-in folder and the language data."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="domains_test_"))
        self.keep = (D.DOMAIN_DIR, D.langdata.LANG_DIR, D.USER_DOMAIN_DIR)
        shutil.copytree(D.DOMAIN_DIR, self.tmp / "scenarios")
        shutil.copytree(D.langdata.LANG_DIR, self.tmp / "lang")
        D.DOMAIN_DIR, D.langdata.LANG_DIR = self.tmp / "scenarios", self.tmp / "lang"
        D.USER_DOMAIN_DIR = self.tmp / "no_user_folder"                   # the data root's own packs are not part of these checks
        self.pack = self.tmp / "scenarios" / "urban_street.json"
        self.over = self.tmp / "lang" / D.i18n.DEFAULT / D.OVERLAY_FOLDER / "urban_street.json"

    def tearDown(self):
        D.DOMAIN_DIR, D.langdata.LANG_DIR, D.USER_DOMAIN_DIR = self.keep
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, path, change):
        d = json.loads(path.read_text(encoding="utf-8"))
        change(d)
        path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    def listed(self):
        good, bad = D.list_domains()
        return [g["domain"] for g in good], [b["file"] for b in bad]

    def test_removing_a_group_or_relation_from_the_pack_alone_keeps_it_valid(self):
        """The overlay's words for a removed group or relation are left out (they used to come back as a broken fragment)."""
        self.edit(self.pack, lambda d: (d["targets"]["person"]["groups"].pop("headwear_style"), d["relations"].pop("exit")))
        got = D.load("urban_street")
        self.assertNotIn("headwear_style", got["targets"]["person"]["groups"])
        self.assertNotIn("exit", got["relations"])
        self.assertEqual(self.listed(), (["license_plate", "urban_street", "vehicle_plate", "warehouse_demo"], []))
        drift = D.overlay_drift(json.loads(self.pack.read_text(encoding="utf-8")), json.loads(self.over.read_text(encoding="utf-8")))
        self.assertEqual(drift, ["targets.person.groups.headwear_style: not in the pack (left out)", "relations.exit: not in the pack (left out)"])

    def test_english_words_added_to_or_removed_from_the_pack_count(self):
        before = D.load("urban_street")["targets"]["vehicle"]["groups"]["body_type"]["request_keywords"]
        self.assertEqual(before[0], "SUV")                                              # the pack's word keeps its place (the marker is first)

        def change(d):
            d["targets"]["person"]["aliases"].append("pedestrian")
            d["targets"]["person"]["groups"]["hair"]["request_keywords"].append("blonde")
            d["targets"]["vehicle"]["groups"]["body_type"]["request_keywords"].remove("SUV")
        self.edit(self.pack, change)
        got = D.load("urban_street")
        self.assertEqual(got["targets"]["person"]["aliases"][-2:], ["person", "pedestrian"])
        self.assertEqual(got["targets"]["vehicle"]["groups"]["body_type"]["request_keywords"], before[1:])
        self.assertEqual(cq.coverage_gaps("find a blonde man", {"target_type": "person", "groups": []}, got), [{"keyword": "blonde", "group": "hair"}])

    def test_overlay_edits_count_without_a_restart(self):
        D.load("urban_street")
        self.edit(self.over, lambda o: o["targets"]["person"]["aliases"].insert(0, "wayfarer"))
        self.assertEqual(D.load("urban_street")["targets"]["person"]["aliases"][0], "wayfarer")

    def test_a_broken_overlay_leaves_only_its_pack_out(self):
        broken = self.tmp / "lang" / D.i18n.DEFAULT / D.OVERLAY_FOLDER / "warehouse_demo.json"
        broken.write_text(broken.read_text(encoding="utf-8").rstrip().rstrip("}"), encoding="utf-8")
        with self.assertRaises(D.DomainError) as e:
            D.load("warehouse_demo")
        self.assertIn("warehouse_demo.json", str(e.exception))
        self.assertEqual(self.listed(), (["license_plate", "urban_street", "vehicle_plate"], ["warehouse_demo.json"]))

    def test_a_user_pack_of_a_built_in_name_has_no_overlay(self):
        """A user's pack in the user folder, named like a shipped pack whose file is gone, is read as written."""
        user = self.tmp / "user"
        user.mkdir()
        self.pack.replace(user / "urban_street.json")
        keep_user, D.USER_DOMAIN_DIR = D.USER_DOMAIN_DIR, user
        try:
            self.assertIsNone(D.overlay_file(user / "urban_street.json"))
            self.assertIsNone(D.overlay_of(user / "urban_street.json"))
            self.assertEqual(D.origin("urban_street"), "user")
            self.assertEqual(D.load("urban_street")["targets"]["person"]["aliases"], ["person"])
        finally:
            D.USER_DOMAIN_DIR = keep_user

    def test_the_list_entry_carries_a_built_in_packs_own_words(self):
        """For an app in another language than the server's: each shipped pack's own (English) descriptions come next to its overlay's
       . The summary itself is unchanged; the overlay's words differ from the pack's own in every shipped pack."""
        import re
        hangul = re.compile("[\uac00-\ud7a3]")
        good, bad = D.list_domains()
        self.assertEqual(([g["domain"] for g in good], bad), (["license_plate", "urban_street", "vehicle_plate", "warehouse_demo"], []))
        for d in good:
            with self.subTest(pack=d["domain"]):
                base = json.loads(D._domain_file(d["domain"], D.DOMAIN_DIR).read_text(encoding="utf-8"))   # a flat file or a pack folder
                entry = D.list_entry(d)
                summary = D.summary(d)
                self.assertEqual({k: v for k, v in entry.items() if k not in ("origin", "source")}, summary)
                self.assertEqual(entry["origin"], "builtin")
                self.assertEqual(entry["source"], {
                    "language": "en", "description": base.get("description", ""),
                    "relations": {r: v.get("description", "") for r, v in (base.get("relations") or {}).items()},
                    "aux_groups": {a: v.get("description", "") for a, v in (base.get("aux_groups") or {}).items()}})
                self.assertNotEqual(entry["description"], entry["source"]["description"])
                self.assertIsNone(hangul.search(json.dumps(entry["source"], ensure_ascii=False)))
                self.assertIsNotNone(hangul.search(entry["description"]))      # the overlay (the server's language, Korean) is what the list shows
                self.assertTrue(entry["source"]["description"].strip())       # English words to show (an empty one would show the Korean)
                for key in ("relations", "aux_groups"):
                    shown = {i: v["description"] for i, v in entry[key].items() if (v.get("description") or "").strip()}
                    self.assertEqual({i: bool(entry["source"][key].get(i, "").strip()) for i in shown}, {i: True for i in shown}, key)

    def test_no_own_words_without_an_overlay_or_a_readable_pack(self):
        """A pack without an overlay (its listed words are its own), a user pack, a missing name, or a pack or overlay that cannot be read:
        no source, and never an error from source_words (load() reports the broken ones)."""
        self.over.unlink()
        self.assertIsNone(D.source_words("urban_street"))
        self.assertNotIn("source", D.list_entry(D.load("urban_street")))
        self.assertIsNotNone(D.source_words("warehouse_demo"))                  # the other packs keep theirs
        self.assertIsNone(D.source_words("no_such_pack"))
        broken = self.tmp / "lang" / D.i18n.DEFAULT / D.OVERLAY_FOLDER / "warehouse_demo.json"
        broken.write_text("{", encoding="utf-8")
        self.assertIsNone(D.source_words("warehouse_demo"))
        plate = self.tmp / "scenarios" / "license_plate.json"
        kinds = {"[1, 2]": "array", "null": "null", "3": "number", "1.5": "number", '"text"': "string", "true": "boolean", "false": "boolean"}
        for text in ("{", "\ud800", *kinds):
            plate.write_text(text, encoding="utf-8", errors="surrogatepass")
            self.assertIsNone(D.source_words("license_plate"), text)
            names, bad = self.listed()                                  # load() leaves it out with the reason; the list itself never fails
            self.assertEqual(("license_plate" in names, "license_plate.json" in bad, "vehicle_plate" in names), (False, True, True), text)
            with self.assertRaises(D.DomainError, msg=text) as raised:   # what every caller of load() catches (a search, request/prepare …)
                D.load("license_plate")
            if text in kinds:
                self.assertIn(f"the file holds a JSON {kinds[text]}, not an object", str(raised.exception))
        user = self.tmp / "user"
        user.mkdir()
        (self.tmp / "scenarios" / "vehicle_plate.json").replace(user / "vehicle_plate.json")
        keep_user, D.USER_DOMAIN_DIR = D.USER_DOMAIN_DIR, user
        try:
            self.assertEqual(D.origin("vehicle_plate"), "user")
            self.assertIsNone(D.source_words("vehicle_plate"))
            self.assertNotIn("source", D.list_entry(D.load("vehicle_plate")))
        finally:
            D.USER_DOMAIN_DIR = keep_user

    def test_own_words_of_odd_but_valid_packs(self):
        """A valid built-in pack without relations or auxiliary groups, with a description that is not text, or whose file goes away
        between the list and its words: source_words answers ({} · '' · None) and the list entry never fails."""
        from unittest import mock
        plate = self.tmp / "scenarios" / "license_plate.json"
        self.edit(plate, lambda d: [d.pop("relations"), d.pop("aux_groups")])
        self.edit(self.tmp / "scenarios" / "warehouse_demo.json", lambda d: d.update(description=None))
        names, bad = self.listed()
        self.assertEqual((names, bad), (["license_plate", "urban_street", "vehicle_plate", "warehouse_demo"], []))
        words = D.list_entry(D.load("license_plate"))["source"]
        self.assertEqual((words["relations"], words["aux_groups"], bool(words["description"].strip())), ({}, {}, True))
        self.assertEqual(D.list_entry(D.load("warehouse_demo"))["source"]["description"], "")
        real = Path.read_text
        def gone(path, *args, **kwargs):                                # the pack is replaced or removed after load() read it
            if path.name == "vehicle_plate.json" and path.parent == D.DOMAIN_DIR:
                raise OSError("gone")
            return real(path, *args, **kwargs)
        listed = D.load("vehicle_plate")
        with mock.patch.object(Path, "read_text", gone):
            self.assertIsNone(D.source_words("vehicle_plate"))
            self.assertNotIn("source", D.list_entry(listed))
        def replaced(path, *args, **kwargs):                            # … replaced by a pack whose parts are not what load() validated
            if path.name == "vehicle_plate.json" and path.parent == D.DOMAIN_DIR:
                return '{"description": 7, "relations": {"inside": 3, "near": {"description": ["x"]}}, "aux_groups": []}'
            return real(path, *args, **kwargs)
        with mock.patch.object(Path, "read_text", replaced):
            self.assertEqual(D.list_entry(listed)["source"], {"language": "en", "description": "", "relations": {"near": ""}, "aux_groups": {}})
        def odd(path, *args, **kwargs):                                 # … or by one whose words load() would not list: a lone surrogate, a long text
            if path.name == "vehicle_plate.json" and path.parent == D.DOMAIN_DIR:
                return json.dumps({"description": "a" + "\ud800" + "b", "relations": {"n" + "\udc80": {"description": "x" * (D.TEXT_MAX + 5)}}, "aux_groups": {}})
            return real(path, *args, **kwargs)
        with mock.patch.object(Path, "read_text", odd):
            words = D.list_entry(listed)["source"]
        json.dumps(words, ensure_ascii=False).encode("utf-8")                         # sendable
        self.assertEqual((words["description"], list(words["relations"]), len(words["relations"]["n%80"])), ("a\ufffdb", ["n%80"], D.TEXT_MAX))

    def test_the_self_test_says_which_shipped_pack_lacks_english_words_or_has_another_id(self):
        """The self-test's checks of the shipped packs name what is wrong: English words missing where the overlay
        has a description in a place the pack has, an id unlike the file name (in the pack or set by its overlay). A place only the
        overlay has (at any level), or an overlay that is not an object, is named by the overlay check — not as missing English words;
        a pack file that is valid JSON but not an object is named by the shipped-pack checks (for a pack the self-test does not load by
        name earlier; for urban_street and warehouse_demo that load stops it, naming the pack). None of these cases is a crash."""
        urban, ware, plate = self.pack, self.tmp / "scenarios" / "warehouse_demo.json", self.tmp / "scenarios" / "license_plate.json"
        overlays = self.tmp / "lang" / D.i18n.DEFAULT / D.OVERLAY_FOLDER
        def swap_ids(_):
            self.edit(plate, lambda d: d.update(domain="vehicle_plate"))
            self.edit(self.tmp / "scenarios" / "vehicle_plate.json", lambda d: d.update(domain="license_plate"))
        cases = [
            ("a blank English relation description", lambda _: self.edit(urban, lambda d: d["relations"]["near"].update(description="")),
             ["English words of their own", "'urban_street': ['relations.near']"], []),
            ("a whitespace auxiliary-group description", lambda _: self.edit(urban, lambda d: d["aux_groups"]["riding"].update(description="  ")),
             ["'urban_street': ['aux_groups.riding']"], []),
            ("a pack description that is not text", lambda _: self.edit(ware, lambda d: d.update(description=None)),
             ["'warehouse_demo': ['description']"], []),
            ("two shipped ids swapped", swap_ids, ["each id is its file or folder name"], []),
            ("an overlay that sets the id", lambda _: self.edit(overlays / "warehouse_demo.json", lambda d: d.update(domain="warehouse_x")),
             ["each id is its file or folder name"], []),
            ("an overlay entry the pack does not have", lambda _: self.edit(self.over, lambda d: d["relations"].update(gone={"description": "K"})),
             ["relations.gone: not in the pack (left out)"], ["English words of their own"]),
            ("an overlay that is not an object", lambda _: (overlays / "license_plate.json").write_text('["x"]', encoding="utf-8"),
             ["every shipped overlay fits its pack", "'license_plate.json'"], ["English words of their own"]),
            ("a pack without its own description key", lambda _: self.edit(ware, lambda d: d.pop("description")),
             ["description: not in the pack (left out)"], ["English words of their own"]),
            ("a relation without its own description key", lambda _: self.edit(self.tmp / "scenarios" / "vehicle_plate.json",
                                                                              lambda d: d["relations"]["inside"].pop("description")),
             ["relations.inside.description: not in the pack (left out)"], ["English words of their own"]),
            ("a pack id the overlay sets back to the file name", lambda _: [self.edit(ware, lambda d: d.update(domain="warehouse_y")),
                                                                            self.edit(overlays / "warehouse_demo.json", lambda d: d.update(domain="warehouse_demo"))],
             ["each id is its file or folder name"], []),
            ("a pack file that is not an object", lambda _: plate.write_text("[1, 2]", encoding="utf-8"),
             ["English files that validate alone", "each id is its file or folder name"], []),
            ("a relation named display_name without its own description (merge() keeps the overlay's words there)", lambda _: [
                self.edit(urban, lambda d: d["relations"].update(display_name={k: v for k, v in d["relations"]["near"].items() if k != "description"})),
                self.edit(self.over, lambda d: d["relations"].update(display_name={"description": "K"}))],
             ["'urban_street': ['relations.display_name']"], []),
        ]
        files = [p for p in (self.tmp / "scenarios").glob("*.json")] + [p for p in overlays.glob("*.json")]
        saved = {p: p.read_text(encoding="utf-8") for p in files}
        for label, spoil, named, unnamed in cases:
            with self.subTest(label):
                try:
                    spoil(None)
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        rc = D.self_test()
                    failed = "\n".join(line for line in out.getvalue().splitlines() if line.startswith("  FAIL"))
                    self.assertEqual(rc, 1, failed)
                    for text in named:
                        self.assertIn(text, failed)
                    for text in unnamed:
                        self.assertNotIn(text, failed)
                finally:
                    for p, text in saved.items():
                        p.write_text(text, encoding="utf-8")

    def test_a_name_that_is_not_a_plain_file_name_is_not_found(self):
        """A domain name from a request body cannot reach a JSON file outside the domain folders."""
        shutil.copy(self.pack, self.tmp / "outside.json")                     # a valid pack next to the built-in folder
        for name in ("../outside", "../scenarios/urban_street", "urban_street/../urban_street", ".", "..", "a\\b", "x\x00y"):
            with self.subTest(name=name):
                with self.assertRaises(D.DomainError):
                    D.load(name)
                self.assertIsNone(D.origin(name))
        self.assertEqual(D.load("urban_street")["domain"], "urban_street")

    def test_where_the_file_is_decides_its_overlay_not_where_a_link_points(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        shipped = self.tmp / "scenarios" / "license_plate.json"
        shipped.replace(elsewhere / "license_plate.json")
        shipped.symlink_to(elsewhere / "license_plate.json")                    # a shipped pack file that is a link keeps its overlay
        self.assertIn("ko", D.load("license_plate")["display_name"])
        user = self.tmp / "user"
        user.mkdir()
        (user / "linked.json").symlink_to(self.tmp / "scenarios" / "warehouse_demo.json")
        self.assertIsNone(D.overlay_file(user / "linked.json"))                 # a link in the user folder that points into the built-in folder gets none
        via = self.tmp / "via"
        via.symlink_to(self.tmp / "scenarios", target_is_directory=True)
        self.assertEqual(D.overlay_file(via / "urban_street.json"), self.over)  # the built-in folder reached through a linked folder still counts

    def test_removed_texts_and_broken_packs(self):
        """A text removed from the pack goes away (its Korean is left out); a pack file that is not UTF-8 leaves only itself out; a user-folder link
        into the built-in folder is a user pack for origin() as for the overlay; a hidden file name is still a name."""
        self.edit(self.tmp / "scenarios" / "vehicle_plate.json", lambda d: d["relations"]["inside"].pop("description"))
        self.assertNotIn("description", D.load("vehicle_plate")["relations"]["inside"])
        (self.tmp / "scenarios" / "license_plate.json").write_bytes(b'{"domain": "\xff"}')
        self.assertEqual(self.listed(), (["urban_street", "vehicle_plate", "warehouse_demo"], ["license_plate.json"]))
        user = self.tmp / "user"
        user.mkdir()
        (user / "linked.json").symlink_to(self.tmp / "scenarios" / "warehouse_demo.json")
        shutil.copy(self.tmp / "scenarios" / "urban_street.json", self.tmp / "scenarios" / ".draft.json")
        keep_user, D.USER_DOMAIN_DIR = D.USER_DOMAIN_DIR, user
        try:
            self.assertEqual(D.origin("linked"), "user")
            self.assertEqual(D.load(".draft")["domain"], "urban_street")
        finally:
            D.USER_DOMAIN_DIR = keep_user

    def test_every_shipped_overlay_fits_its_pack(self):
        root = D.langdata.LANG_DIR / D.i18n.DEFAULT / D.OVERLAY_FOLDER
        files = sorted(root.rglob("*.json"))
        self.assertGreaterEqual(len(files), 4)
        for f in files:
            rel = f.relative_to(root)
            self.assertEqual(D.overlay_drift(json.loads((D.DOMAIN_DIR / rel).read_text(encoding="utf-8")), json.loads(f.read_text(encoding="utf-8"))), [], rel)


class EveryServerLanguage(unittest.TestCase):
    """The server language's overlay is merged whole and every other shipped language gives its words only (domains.with_overlay) —
    so a Korean request is understood on an English server, the merged words and the attribute configuration hash are the same on both servers
    (an approved plan stays valid), and only the prose follows the server's language. Each server runs in a fresh process (its language is fixed
    at import) with an empty home and data root."""
    PACKS = ("urban_street", "license_plate", "vehicle_plate", "warehouse_demo")
    CODE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
import domains as D, fetch_deploy as F
from tasks import attributes as A
out = {}
for name in json.loads(sys.argv[3]):
    d = D.load(name)
    t = d.get("targets") or {}
    out[name] = {"aliases": {k: v.get("aliases") for k, v in t.items()},
                 "keywords": {k: {g: (gv or {}).get("request_keywords") for g, gv in (v.get("groups") or {}).items()} for k, v in t.items()},
                 "hash": {k: A.config_sha256(k, v.get("groups") or {}, sorted(v.get("groups") or {}), v.get("regions")) for k, v in t.items()},
                 "names": {"ko": D.display_name(d, "ko"), "own": D.display_name(d), "targets_ko": {k: D.display_name(v, "ko") for k, v in t.items()}},
                 "description": d.get("description"), "source": D.list_entry(d).get("source")}
out["plate_request"] = sorted(F.required_targets_for_request(sys.argv[2]))
print(json.dumps(out, ensure_ascii=False))
'''

    def _server(self, lang: str) -> dict:
        import subprocess
        plate = json.loads((D.langdata.LANG_DIR / "ko" / D.OVERLAY_FOLDER / "license_plate.json").read_text(encoding="utf-8"))["targets"]["plate"]["aliases"][0]
        with tempfile.TemporaryDirectory() as home:
            env = {"PATH": "/usr/bin:/bin", "HOME": home, "EFANTAS_HOME": str(Path(home) / "data"), "LANG": "C.UTF-8", "EFANTAS_LANG": lang,
                   "EFANTAS_NO_ENV_FILES": "1", "HF_HUB_OFFLINE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
            r = subprocess.run([sys.executable, "-B", "-c", self.CODE, str(HERE), plate, json.dumps(self.PACKS)], capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_request_words_and_hashes_are_the_same_on_a_korean_and_an_english_server(self):
        ko, en = self._server("ko"), self._server("en")
        hangul = lambda words: any(isinstance(w, str) and any("\uac00" <= c <= "\ud7a3" for c in w) for w in (words or []))   # noqa: E731
        for name in self.PACKS:
            with self.subTest(pack=name):
                self.assertEqual((en[name]["aliases"], en[name]["keywords"], en[name]["hash"]), (ko[name]["aliases"], ko[name]["keywords"], ko[name]["hash"]))
                self.assertEqual((en[name]["names"]["ko"], en[name]["names"]["targets_ko"]), (ko[name]["names"]["ko"], ko[name]["names"]["targets_ko"]))
                raw = json.loads((D.DOMAIN_DIR / f"{name}.json").read_text(encoding="utf-8"))
                self.assertEqual(en[name]["description"], raw.get("description"))                     # the prose follows the server's language: the pack's English
                self.assertEqual(en[name]["names"]["own"], (raw.get("display_name") or {}).get("en"))   # and so does a name asked for without a language
                self.assertEqual(ko[name]["names"]["own"], ko[name]["names"]["ko"])
        self.assertNotEqual(ko["urban_street"]["description"], en["urban_street"]["description"])
        for name in self.PACKS:                                                                          # the other language's descriptions, both ways
            with self.subTest(pack=name, words="source"):
                raw = json.loads((D.DOMAIN_DIR / f"{name}.json").read_text(encoding="utf-8"))
                self.assertEqual((ko[name]["source"]["language"], ko[name]["source"]["description"]), ("en", raw.get("description") or ""))
                self.assertEqual((en[name]["source"]["language"], en[name]["source"]["description"]), ("ko", ko[name]["description"] or ""))
        self.assertTrue(hangul(en["urban_street"]["aliases"]["person"]))                                 # the Korean words are there on the English server
        self.assertTrue(any(hangul(kw) for kw in en["urban_street"]["keywords"]["person"].values()))
        self.assertEqual((en["plate_request"], ko["plate_request"]), (["plate"], ["plate"]))             # a request naming the plate in Korean finds it on either server

    def test_a_second_overlay_language_merges_the_same_on_every_server(self):
        """With two shipped overlay languages the languages go in name order on every server: the word lists and the
        attribute hash are the same on a Korean and an English server, and a language's overlay gives only its own names."""
        import unittest.mock as mock
        from tasks import attributes as A
        with tempfile.TemporaryDirectory() as tmp:
            lang_dir = Path(tmp) / "lang"
            shutil.copytree(D.langdata.LANG_DIR / "ko" / D.OVERLAY_FOLDER, lang_dir / "ko" / D.OVERLAY_FOLDER)
            (lang_dir / "ja" / D.OVERLAY_FOLDER).mkdir(parents=True)
            (lang_dir / "ja" / D.OVERLAY_FOLDER / "urban_street.json").write_text(json.dumps({
                "display_name": {"ja": "J-street", "ko": "J-overwrites-ko"}, "description": "J-prose",
                "targets": {"person": {"aliases": ["J-person", D.PACK_ENTRIES], "groups": {"gender": {"request_keywords": ["J-woman", D.PACK_ENTRIES]}}}}}), encoding="utf-8")
            seen = {}
            for server in ("ko", "en"):
                with mock.patch.object(D.langdata, "LANG_DIR", lang_dir), mock.patch.object(D.i18n, "DEFAULT", server):
                    d = D.load("urban_street")
                p = d["targets"]["person"]
                seen[server] = (p["aliases"], p["groups"]["gender"].get("request_keywords"), A.config_sha256("person", p["groups"], sorted(p["groups"]), p.get("regions")),
                                d["display_name"].get("ja"), d["display_name"].get("ko"))
            self.assertEqual(seen["ko"], seen["en"])
            self.assertEqual(seen["ko"][3], "J-street")                         # the other language's own name is there
            self.assertNotEqual(seen["ko"][4], "J-overwrites-ko")               # and it cannot replace the Korean name
            ko_words = [w for w in json.loads((lang_dir / "ko" / D.OVERLAY_FOLDER / "urban_street.json").read_text(encoding="utf-8"))["targets"]["person"]["aliases"]
                        if w != D.PACK_ENTRIES]
            self.assertEqual(seen["ko"][0][:len(ko_words) + 1], ko_words + ["J-person"])   # name order (ja, then ko): each merge puts its words in front of the earlier ones

    def test_words_only_keeps_names_and_request_words_at_their_places(self):
        over = {"display_name": {"ko": "K", "n": 3}, "description": "D", "requests": ["R"], "report": {"scene": "S"},
                "targets": {"a": {"aliases": ["K-a", D.PACK_ENTRIES], "note": "N", "display_name": {"ko": "KA"},
                                  "groups": {"g": {"request_keywords": ["K-g", D.PACK_ENTRIES], "description": "G"}, "h": {"note": "N"}}}},
                "relations": {"near": {"description": "R"}}}
        self.assertEqual(D.words_only(over), {"display_name": {"ko": "K"}, "targets": {"a": {"aliases": ["K-a", D.PACK_ENTRIES], "display_name": {"ko": "KA"},
                                                                                             "groups": {"g": {"request_keywords": ["K-g", D.PACK_ENTRIES]}}}}})
        for nothing in ({"description": "D"}, {}, [], "text", None, {"targets": {"a": {"aliases": "not a list"}}}):
            self.assertIsNone(D.words_only(nothing), nothing)


class OddlyTypedPacks(unittest.TestCase):
    """A pack whose names, regions, templates or exclude_aux hold the wrong kind of value must not make validate() raise TypeError (load()
    would let it through and the whole domain list would fail with it), and a description or display name that is not text must not pass
    validation (the app would refuse the whole list). Each is refused alone, its place named."""
    SPOIL = {
        "relation_subject_list": lambda d: d.setdefault("relations", {}).update({"r": {"subject": ["x"], "object": "y", "impl": "spatial.near"}}),
        "aux_subject_list": lambda d: d.setdefault("aux_groups", {}).update({"a": {"subject": ["x"], "impl": "relations.riding"}}),
        "template_number": lambda d: OddlyTypedPacks.group(d).update({"template": 7}),
        "region_list": lambda d: OddlyTypedPacks.group(d).update({"region": ["full"]}),
        "kind_list": lambda d: OddlyTypedPacks.target(d).update({"kind": ["object"]}),
        "impl_object": lambda d: d.setdefault("relations", {}).update({"r": {"subject": "person", "object": "forklift", "impl": {"x": 1}}}),
        "exclude_aux_number": lambda d: d.setdefault("relations", {}).update({"r": {"subject": "person", "object": "forklift", "impl": "spatial.near", "exclude_aux": 5}}),
        "exclude_aux_entry_list": lambda d: d.setdefault("relations", {}).update({"r": {"subject": "person", "object": "forklift", "impl": "spatial.near", "exclude_aux": [["a"]]}}),
        "description_number": lambda d: d.update({"description": 7}),
        "display_name_value_number": lambda d: d.update({"display_name": {"en": 5}}),
        "label_ko_list": lambda d: d.update({"label_ko": ["x"]}),
        "target_display_name_value_list": lambda d: OddlyTypedPacks.target(d).update({"display_name": {"en": ["x"]}}),
        "target_label_ko_number": lambda d: OddlyTypedPacks.target(d).update({"label_ko": 3}),
        "relation_description_list": lambda d: d.setdefault("relations", {}).update({"r": {"subject": "person", "object": "forklift", "impl": "spatial.near", "description": ["x"]}}),
        "aux_description_number": lambda d: d.setdefault("aux_groups", {}).update({"a": {"subject": "person", "impl": "relations.riding", "description": 1}}),
    }

    @staticmethod
    def check_failed(name):
        """The start of the 'could not be checked' refusal, as the server words it."""
        return D.i18n.source_text(D.i18n.Msg("domains.load.check_failed", name=name, error="")).rstrip(" \u2014")

    @staticmethod
    def target(d):
        return d["targets"]["person"]

    @staticmethod
    def group(d):
        return next(iter(d["targets"]["person"]["groups"].values()))

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="domains_typed_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        keep = D.USER_DOMAIN_DIR                                         # never the data root's user folder
        D.USER_DOMAIN_DIR = self.tmp / "no_user_folder"
        self.addCleanup(setattr, D, "USER_DOMAIN_DIR", keep)
        self.base = json.loads((D.DOMAIN_DIR / "warehouse_demo.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(self.base["targets"]), ["forklift", "person"])

    def test_each_is_refused_alone_with_its_place_named(self):
        for name, spoil in self.SPOIL.items():
            d = json.loads(json.dumps(self.base))
            d["domain"] = name
            spoil(d)
            (self.tmp / f"{name}.json").write_text(json.dumps(d), encoding="utf-8")
            with self.subTest(pack=name):
                self.assertTrue(D.validate(json.loads(json.dumps(d))))          # validate() names it, never raises
                with self.assertRaises(D.DomainError) as e:
                    D.load(name, self.tmp)
                self.assertNotIn(self.check_failed(name), str(e.exception))
        good = json.loads(json.dumps(self.base))
        good.update({"domain": "fine_nulls", "description": None, "label_ko": None})
        good["targets"]["person"]["label_ko"] = None
        (self.tmp / "fine_nulls.json").write_text(json.dumps(good), encoding="utf-8")
        ok, bad = D.list_domains(self.tmp)
        self.assertEqual(([d["domain"] for d in ok], sorted(b["file"] for b in bad)), (["fine_nulls"], sorted(f"{n}.json" for n in self.SPOIL)))

    def test_ids_and_versions_the_app_takes_as_names(self):
        """The pack id, the target/relation/aux ids and the version must be names the app accepts — text, not blank once a
        byte-order mark counts as space, at most 200 characters — and the list holds each pack id once (the app refuses a list with two)."""
        cases = {"id_number": lambda d: d.update({"domain": 7}), "id_blank": lambda d: d.update({"domain": "  "}), "id_bom": lambda d: d.update({"domain": "\ufeff"}),
                 "id_long": lambda d: d.update({"domain": "x" * 201}), "version_bom": lambda d: d.update({"version": "\ufeff"}),
                 "target_blank": lambda d: d["targets"].update({" ": d["targets"]["person"]}),
                 "relation_blank": lambda d: d.setdefault("relations", {}).update({"": {"subject": "person", "object": "forklift", "impl": "spatial.near"}}),
                 "aux_bom": lambda d: d.setdefault("aux_groups", {}).update({"\ufeff": {"subject": "person", "impl": "relations.riding"}})}
        for name, spoil in cases.items():
            d = json.loads(json.dumps(self.base)); d["domain"] = name; spoil(d)
            with self.subTest(case=name):
                self.assertTrue(D.validate(d))
        (self.tmp / "warehouse_demo.json").write_text(json.dumps(self.base), encoding="utf-8")   # a copy that keeps another pack's id: listed once
        (self.tmp / "my_copy.json").write_text(json.dumps(self.base), encoding="utf-8")
        ok, bad = D.list_domains(self.tmp)
        self.assertEqual(([x["domain"] for x in ok], [b["file"] for b in bad]), (["warehouse_demo"], ["my_copy.json"]))   # the pack named after its id stays
        self.assertIn(D.i18n.source_text(D.i18n.Msg("domains.load.duplicate_id", name="my_copy", id=repr("warehouse_demo"))), bad[0]["error"])
        (self.tmp / "warehouse_demo.json").unlink()
        (self.tmp / "z_copy.json").write_text(json.dumps(self.base), encoding="utf-8")                  # no pack named after the id: the first stays
        ok, bad = D.list_domains(self.tmp)
        self.assertEqual(([x["domain"] for x in ok], [b["file"] for b in bad]), (["warehouse_demo"], ["z_copy.json"]))

    def test_what_the_list_cannot_send_leaves_only_that_pack_out(self):
        """A lone surrogate in a listed text, a JSON nested too deep for the parser, a number too large for a float and an overlong text
        are refused alone; the reason is cut to 20 lines; an exclude_aux object (the device reads its keys) is accepted."""
        def write(name, d=None, raw=None):
            (self.tmp / f"{name}.json").write_text(raw if raw is not None else json.dumps({**d, "domain": name}), encoding="utf-8")
        write("surrogate", raw=json.dumps({**self.base, "domain": "surrogate", "description": "x"}).replace('"x"', '"\\ud800"'))
        write("deep", raw="[" * 100000)
        huge = json.loads(json.dumps(self.base)); huge["targets"]["person"]["min_h"] = 10 ** 400; write("huge", huge)
        long_text = json.loads(json.dumps(self.base)); long_text["description"] = "x" * 4001; write("long_text", long_text)
        many = json.loads(json.dumps(self.base)); many["display_name"] = {f"l{i}": i for i in range(60)}; write("many", many)
        keys = json.loads(json.dumps(self.base))
        keys.setdefault("aux_groups", {})["riding"] = {"subject": "person", "impl": "relations.riding"}
        keys.setdefault("relations", {})["near"] = {"subject": "person", "object": "forklift", "impl": "spatial.near", "exclude_aux": {"riding": True}}
        write("aux_keys", keys)
        ok, bad = D.list_domains(self.tmp)
        self.assertEqual([x["domain"] for x in ok], ["aux_keys"])
        why = {b["file"]: b["error"] for b in bad}
        self.assertEqual(sorted(why), ["deep.json", "huge.json", "long_text.json", "many.json", "surrogate.json"])
        self.assertIn("\u2026 +40", why["many.json"])
        self.assertLessEqual(why["many.json"].count("\n  - "), 21)

    def test_the_named_places(self):
        d = json.loads(json.dumps(self.base))
        d.update({"description": 7, "display_name": {"en": 5}})
        d["targets"]["person"]["label_ko"] = 3
        d.setdefault("relations", {})["r"] = {"subject": "person", "object": "forklift", "impl": "spatial.near", "description": ["x"], "exclude_aux": "a"}
        d.setdefault("aux_groups", {})["a"] = {"subject": "person", "impl": "relations.riding", "description": 1}
        errs = "\n".join(D.validate(d))
        for place in ("description", "display_name.en", "targets.person.label_ko", "relations.r.description", "aux_groups.a.description"):
            self.assertIn(D.i18n.source_text(D.i18n.Msg("domains.validate.text_value", where=place, value="")).split(":")[0], errs)
        self.assertIn(D.i18n.source_text(D.i18n.Msg("domains.validate.exclude_aux_list", relation="r", value=repr("a"))), errs)

    def test_a_check_that_fails_leaves_only_that_pack_out(self):
        (self.tmp / "one.json").write_text(json.dumps({**self.base, "domain": "one"}), encoding="utf-8")
        (self.tmp / "two.json").write_text(json.dumps({**self.base, "domain": "two"}), encoding="utf-8")
        real = D.validate
        def picky(d):
            if d.get("domain") == "one":
                raise RuntimeError("a check that cannot read this")
            return real(d)
        with unittest.mock.patch.object(D, "validate", picky):
            ok, bad = D.list_domains(self.tmp)
            with self.assertRaises(D.DomainError) as e:
                D.save_user({**self.base, "domain": "one"}, directory=self.tmp)
        self.assertIn(self.check_failed("one"), str(e.exception))
        self.assertEqual([d["domain"] for d in ok], ["two"])
        self.assertEqual(len(bad), 1)
        self.assertIn("RuntimeError: a check that cannot read this", bad[0]["error"])

    def _sent(self):
        """The list as the endpoint sends it: every entry must encode as UTF-8 JSON"""
        ok, bad = D.list_domains(self.tmp)
        json.dumps({"domains": [D.summary(d) for d in ok], "invalid": bad}, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return ok, bad

    def test_every_excluded_entry_can_be_sent(self):
        """A copy under a file name that is not UTF-8 (a CP949 name from a Windows archive) that keeps another pack's id,
        an invalid pack under such a name, and a refusal quoting a lone surrogate (a JSON escape) would make /api/domains answer 500 for every reader —
        UTF-8 cannot encode them. They are sent as backslash escapes; ordinary names and refusals are unchanged."""
        (self.tmp / "warehouse_demo.json").write_text(json.dumps(self.base), encoding="utf-8")
        cp949 = bytes.fromhex("c3a2b0ed")                                                     # a two-letter Korean name in CP949 (the last two bytes are not UTF-8)
        with open(os.fsencode(self.tmp) + b"/" + cp949 + b".json", "wb") as fh:            # a valid copy that keeps warehouse_demo's id
            fh.write(json.dumps(self.base).encode())
        with open(os.fsencode(self.tmp) + b"/" + cp949 + b"2.json", "wb") as fh:           # an invalid pack under such a name
            fh.write(b"[]")
        surrogate = self.base | {"domain": "lone", "relations": {"r": {"subject": "\ud83d", "object": "x", "impl": "spatial.near"}}}
        (self.tmp / "lone.json").write_text(json.dumps(surrogate).replace("\\\\ud83d", "\\ud83d"), encoding="utf-8")
        self.assertIn("\\ud83d", (self.tmp / "lone.json").read_text(encoding="utf-8"))
        ok, bad = self._sent()
        self.assertEqual([d["domain"] for d in ok], ["warehouse_demo"])
        self.assertEqual(len(bad), 3, bad)
        for entry in bad:
            self.assertEqual(entry["file"].encode("utf-8").decode("utf-8"), entry["file"])
        errors = " ".join(e["error"] for e in bad)
        self.assertIn("\u00e2%B0%ED", " ".join(e["file"] for e in bad))                        # the CP949 bytes that are not UTF-8, as %XX
        self.assertIn("\ufffd", errors)                                                       # the surrogate quoted in the refusal, replaced
        self.assertNotIn("\\", " ".join(e["file"] for e in bad))                              # no backslash: the app cuts names at one
        self.assertEqual(str(D.DomainError("a\ud83db")), "a\ufffdb")                          # every refusal is sendable where it is made
        self.assertNotEqual(D._sendable(os.fsdecode(bytes.fromhex("b0a1"))), D._sendable(os.fsdecode(bytes.fromhex("b3aa"))))   # two names keep apart
        plain = "Domain x: an ordinary reason, caf\u00e9"                                       # ordinary text
        self.assertEqual(D._sendable(plain), plain)
        self.assertEqual(len(D._sendable("x" * 20000)), D.REASON_MAX)

    def test_a_pack_too_deep_or_too_large_for_the_list_is_left_out_alone(self):
        """An exclude_aux object's values are free and go into the list as they are — nested deeper than the server's
        response encoder recurses, they would fail the whole list (RecursionError); and one pack could push the list past the app's 2 MiB read limit.
        Such a pack is refused alone (domains.load.check_failed); the others stay."""
        street = json.loads((D.DOMAIN_DIR / "urban_street.json").read_text(encoding="utf-8"))
        deep = {}
        for _ in range(D.DEPTH_MAX + 5):
            deep = {"k": deep}
        street["relations"]["near"]["exclude_aux"] = {"riding": deep}
        (self.tmp / "urban_street.json").write_text(json.dumps(street), encoding="utf-8")
        large = self.base | {"domain": "large"}
        large["targets"] = {**large["targets"]}
        first = next(iter(large["targets"]))
        large["targets"][first] = large["targets"][first] | {"aliases": ["a" * 1000] * 1100}
        (self.tmp / "large.json").write_text(json.dumps(large), encoding="utf-8")
        (self.tmp / "fine.json").write_text(json.dumps(self.base | {"domain": "fine"}), encoding="utf-8")
        ok, bad = self._sent()
        self.assertEqual([d["domain"] for d in ok], ["fine"])
        why = {e["file"]: e["error"] for e in bad}
        size = str(len(json.dumps(D.summary(large), ensure_ascii=False, allow_nan=False).encode("utf-8")))
        deep_why = D.i18n.source_text(D.i18n.Msg("domains.load.too_deep", name="urban_street", n=str(D.DEPTH_MAX)))
        large_why = D.i18n.source_text(D.i18n.Msg("domains.load.too_large", name="large", size=size, n=str(D.SUMMARY_MAX)))
        self.assertEqual((why["urban_street.json"], why["large.json"]), (deep_why, large_why))
        deep_copy, large_copy = {**street, "domain": "deep_copy"}, {**large, "domain": "large_copy"}   # (a listed pack's name is refused first)
        said_deep = D.i18n.source_text(D.i18n.Msg("domains.load.too_deep", name="deep_copy", n=str(D.DEPTH_MAX)))
        said_large = D.i18n.source_text(D.i18n.Msg("domains.load.too_large", name="large_copy", n=str(D.SUMMARY_MAX),
                                                   size=str(len(json.dumps(D.summary(large_copy), ensure_ascii=False, allow_nan=False).encode("utf-8")))))
        for pack, said in ((deep_copy, said_deep), (large_copy, said_large)):                  # registering refuses them the same way, writing nothing
            with self.subTest(pack=pack["domain"]), self.assertRaises(D.DomainError) as e:
                D.save_user(pack, directory=self.tmp)
            self.assertEqual(str(e.exception), said)
            self.assertFalse((D.USER_DOMAIN_DIR / f"{pack['domain']}.json").exists())
        street["relations"]["near"]["exclude_aux"] = {"riding": {"k": {"k": 1}}}               # a shallow object stays fine
        (self.tmp / "urban_street.json").write_text(json.dumps(street), encoding="utf-8")
        self.assertIn("urban_street", [d["domain"] for d in self._sent()[0]])

    def test_the_whole_list_stays_within_what_the_app_reads(self):
        """Each pack fits, yet many could pass the app's 2 MiB read and it would read no list at all. A list that fits is sent unchanged —
        the shipped packs, and a list of 1.6 MB with user packs named before them. Otherwise the default and the current pack, then the
        built-in packs, then the user's are kept while they fit, in list order; the packs left out are named among the excluded with the
        reason, ahead of the excluded files, which are bounded too, with one last entry counting the rest. Sizes are counted as the server
        sends them (Starlette's JSONResponse), so the whole response stays within what the app reads."""
        from starlette.responses import JSONResponse
        sent = lambda value: len(JSONResponse(value).body)                                  # noqa: E731 — the bytes the server sends
        self.assertEqual([D.sent_size(v) for v in ({"a": [1, "b"]}, ["\u20ac", None])], [sent({"a": [1, "b"]}) + 1, sent(["\u20ac", None]) + 1])
        room = D.APP_READ_MAX - 4096
        entries = [{"domain": f"p{i}", "description": "x" * 1000} for i in range(10)]
        bad = [{"file": f"b{i}.json", "error": "y" * 500} for i in range(10)]
        self.assertEqual(D.fit_list(entries, bad, room), (entries, bad))
        many_bad = [{"file": f"b{i}.json", "error": "y" * 10000} for i in range(30)]          # more than INVALID_MAX of error text, but all of it fits
        self.assertEqual(D.fit_list(entries, many_bad, room), (entries, many_bad))
        shipped = [D.list_entry(d) for d in D.list_domains()[0]]
        self.assertEqual(D.fit_list(shipped, [], room), (shipped, []))
        self.assertIn(D.DEFAULT_DOMAIN, [e["domain"] for e in shipped])
        user = lambda size: [{"domain": f"a{i:03d}", "origin": "user", "description": "x" * size} for i in range(4)]   # noqa: E731
        listed = user(400000) + shipped                                                     # 1.6 MB: more than the old 1.5 MiB, less than the app reads
        self.assertEqual(D.fit_list(listed, bad, room), (listed, bad))
        listed = user(900000) + shipped                                                     # 3.6 MB: two of the user packs fit
        left = lambda name: {"file": f"{name}.json", "error": D.i18n.source_text(D.i18n.Msg("domains.list.left_out", name=name, n=str(D.APP_READ_MAX)))}   # noqa: E731
        kept, shown = D.fit_list(listed, bad, room)
        self.assertEqual([e["domain"] for e in kept], ["a000", "a001"] + [e["domain"] for e in shipped])
        self.assertEqual(shown, [left("a002"), left("a003")] + bad)
        kept, shown = D.fit_list(listed, bad, room, first=(D.DEFAULT_DOMAIN, "a003", None))   # the current pack stays ahead of the others
        self.assertEqual([e["domain"] for e in kept], ["a000", "a003"] + [e["domain"] for e in shipped])
        self.assertEqual(shown, [left("a001"), left("a002")] + bad)
        self.assertLessEqual(sent({"domains": kept, "invalid": shown}), room)
        big_default = [dict(e, description="z" * 900000) if e["domain"] == D.DEFAULT_DOMAIN else e for e in shipped]
        kept, shown = D.fit_list(user(900000) + big_default, [], room)                      # a large default pack is kept before the user's
        self.assertEqual([e["domain"] for e in kept], ["a000"] + [e["domain"] for e in shipped])
        count = lambda n: {"file": "\u2026", "error": D.i18n.source_text(D.i18n.Msg("domains.list.more_left_out", count=str(n)))}   # noqa: E731
        bad_max = D.sent_size(left("a002")) + D.sent_size(count(99))                        # room for one note and the count line
        kept, shown = D.fit_list(user(900000) + shipped, bad, room, bad_max=bad_max)
        self.assertEqual(shown, [left("a002"), count(11)])
        # a pack that would leave no room to name the one before it is not kept: every pack left out is named (no bare count)
        sized = lambda name, n: {"domain": name, "origin": "user", "description": "x" * (n - D.sent_size({"domain": name, "origin": "user", "description": ""}))}   # noqa: E731
        a, c = sized("a_pack", 1000000), sized("c_pack", 300000)
        b = sized("b_pack", room - 1000000 - 100)                                           # would leave 100 bytes
        kept, shown = D.fit_list([a, b, c], [], room)
        self.assertEqual(([e["domain"] for e in kept], shown), (["a_pack", "c_pack"], [left("b_pack")]))
        # error text of invalid files never pushes out a pack that fits: they get what the packs leave
        packs = shipped + user(640000)[:3]
        self.assertLess(sum(map(D.sent_size, packs)), room)
        broken = [{"file": f"broken{i}.json", "error": "e" * 8000} for i in range(30)]
        kept, shown = D.fit_list(packs, broken, room)
        self.assertEqual(kept, packs)
        self.assertEqual(shown[:-1], broken[:len(shown) - 1])
        self.assertEqual(shown[-1], count(30 - (len(shown) - 1)))

        many = [{"domain": f"q{i}", "origin": "user", "description": "z" * 60000} for i in range(60)]   # about 3.6 MB, each well under SUMMARY_MAX
        kept, shown = D.fit_list(many, bad, room)
        self.assertLessEqual(sent({"domains": kept, "invalid": shown}), room)
        self.assertEqual(len(kept) + len(shown) - len(bad), len(many))
        self.assertEqual([e["domain"] for e in kept], [f"q{i}" for i in range(len(kept))])

    def test_a_cut_list_fills_what_the_app_reads_without_passing_it(self):
        """Thousands of small packs, with and without invalid files, and a large envelope: the response built as api_domains builds it
        (the rest of the response measured, then fit_list, then JSONResponse) stays within what the app reads; the packs kept are the
        first in list order, each pack left out is named, and the invalid files only take what the packs and those notes leave."""
        from starlette.responses import JSONResponse
        def respond(listed, bad, current=None, version=None):
            body = {"default_domain": D.DEFAULT_DOMAIN, "domains": [], "invalid": [], "user_dir": "/srv/efantas/efantas_events/domains",
                    "register": {"method": "POST", "path": "/api/domains/register", "body": {"draft": "d", "draft_token": "t", "command_id": "\u2026", "on_exists": "reject|replace"}},
                    "current": {"query_id": "q1" if current else None, "domain": current, "domain_version": version}, "note": "n"}
            body["domains"], body["invalid"] = D.fit_list(listed, bad, room=D.APP_READ_MAX - D.sent_size(body), first=(D.DEFAULT_DOMAIN, current))
            return body, len(JSONResponse(body).body)
        small = [{"domain": f"t{i:04d}", "origin": "user", "description": "x" * 560} for i in range(3500)]    # about 2.1 MB in all
        left = lambda e: {"file": f"{e['domain']}.json", "error": D.i18n.source_text(D.i18n.Msg("domains.list.left_out", name=e["domain"], n=str(D.APP_READ_MAX)))}   # noqa: E731
        body, size = respond(small, [])
        k = len(body["domains"])
        self.assertLessEqual(size, D.APP_READ_MAX)
        self.assertGreater(size, D.APP_READ_MAX - 1000)                                       # filled: less than one pack and its note is left
        self.assertEqual((body["domains"], body["invalid"]), (small[:k], [left(e) for e in small[k:]]))
        broken = [{"file": f"broken{i}.json", "error": "\u00e9" * 4000} for i in range(30)]   # 8 KB of error text each
        body, size = respond(small, broken)
        self.assertLessEqual(size, D.APP_READ_MAX)
        self.assertEqual(body["domains"], small[:k])                                          # the same packs: the invalid files only get the rest
        shown = body["invalid"]
        named = [left(e) for e in small[k:]]
        self.assertEqual(shown[:len(named)], named)
        more = shown[len(named):-1]
        self.assertEqual(more, broken[:len(more)])
        self.assertEqual(shown[-1]["error"], D.i18n.source_text(D.i18n.Msg("domains.list.more_left_out", count=str(30 - len(more)))))
        tiny = [{"file": f"x{i}.json", "error": "e" * 50} for i in range(5000)]               # small entries: the excluded part is filled to the byte
        body, size = respond(small, tiny)
        self.assertLessEqual(size, D.APP_READ_MAX)
        self.assertEqual(body["domains"], small[:k])
        body, size = respond(small, broken, current="t3499", version="v" * 300000)          # a large envelope, and the current pack last in the list
        self.assertLessEqual(size, D.APP_READ_MAX)
        self.assertIn("t3499", [e["domain"] for e in body["domains"]])

    def test_words_only_reads_ids_by_position(self):
        """Inside targets, relations, aux_groups and groups every key is an id — a target named groups or a group named
        targets keeps its words and name (they decide the Korean words and the attribute hash on an English server)."""
        over = {"targets": {"groups": {"aliases": ["K-g"], "display_name": {"ko": "KG"}, "description": "D",
                                       "groups": {"targets": {"request_keywords": ["K-t"], "note": "N"}}}},
                "relations": {"display_name": {"display_name": {"ko": "KR"}}}}
        self.assertEqual(D.words_only(over), {"targets": {"groups": {"aliases": ["K-g"], "display_name": {"ko": "KG"},
                                                                     "groups": {"targets": {"request_keywords": ["K-t"]}}}},
                                              "relations": {"display_name": {"display_name": {"ko": "KR"}}}})
        self.assertEqual(D.words_only(over, "en"), {"targets": {"groups": {"aliases": ["K-g"], "groups": {"targets": {"request_keywords": ["K-t"]}}}}})

if __name__ == "__main__":
    unittest.main()
