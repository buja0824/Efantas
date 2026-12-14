#!/usr/bin/env python3
"""Tests for the default model card list (catalog/cards) and registration (seed_defaults)

  python3 -m unittest deploy/pc_tools/test_model_catalog.py -v     (from the repository root)

Uses no network. The registration test uses a temporary folder as the registry (the real registry is not touched).
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import model_registry as R  # noqa: E402

CARDS = R.default_cards()


class DefaultCatalog(unittest.TestCase):
    def test_cards_state_source_license_and_checked_revision(self):
        self.assertGreaterEqual(len(CARDS), 8)
        for c in CARDS:
            cid = c["card_id"]
            self.assertEqual((c["source"], cid), ("hf", f"hf:{c['hf_id']}"), cid)
            self.assertEqual(R.classify_license(c["license"]), "production", cid)          # the grade is checked again against the current table (the value written on the card is not trusted)
            self.assertEqual(c["license_tier"], "production", cid)
            prov = c["provenance"]
            self.assertRegex(prov["revision"], r"^[0-9a-f]{40}$", cid)
            self.assertEqual(prov["catalog"]["revision"], prov["revision"], cid)            # before deployment, the 'verified revision' is the card's revision
            self.assertRegex(prov["catalog"]["checked_at"], r"^\d{4}-\d{2}-\d{2}$", cid)
            self.assertTrue(prov["license_source"].startswith("https://"), cid)
            if prov["catalog"]["license_tag_at_revision"] is None:                          # models with no license tag in the original repository must have a separate evidence URL
                self.assertIn(c["hf_id"], R.LICENSE_OVERRIDES, cid)
            else:
                self.assertEqual(prov["catalog"]["license_tag_at_revision"], c["license"], cid)
            self.assertTrue(c["family"] == "gguf" or c["adapter"], cid)                     # detection·attribute cards must have an execution adapter
            if c["family"] == "gguf":
                self.assertTrue((c.get("artifacts") or {}).get("gguf"), cid)

    def test_cards_carry_no_device_records(self):
        for c in CARDS:
            self.assertEqual((c["engines"], c["verified"]), ({}, {}), c["card_id"])        # per-device values are filled in when deploying on that device
            for gone in ("compat", "registered_at", "promotion", "approved_by"):
                self.assertNotIn(gone, c, c["card_id"])
            text = json.dumps(c, ensure_ascii=False)
            self.assertIsNone(re.search(r"/home/|/Users/|[A-Za-z]:\\\\|\b\d{1,3}(?:\.\d{1,3}){3}\b", text), c["card_id"])

    def test_file_name_matches_how_cards_are_looked_up(self):
        from tasks import device
        names = {p.name for p in R.CATALOG_DIR.glob("*.json")}
        for c in CARDS:
            slug = R._slug(c["card_id"]) + ".json"
            self.assertIn(slug, names)
            self.assertEqual(c["card_id"].replace(":", "__", 1).replace("/", "__") + ".json", slug)   # the same as the name the common task API (device.card) looks for
        self.assertEqual(device.CARDS_DIR, R.CARDS_DIR)


class SeedDefaults(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="seed_"))
        self.old = (R.REG_DIR, R.CARDS_DIR)
        R.REG_DIR, R.CARDS_DIR = self.tmp, self.tmp / "cards"

    def tearDown(self):
        R.REG_DIR, R.CARDS_DIR = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_registry_gets_every_default_once(self):
        self.assertEqual(R.list_cards(), [])
        added = R.seed_defaults()
        self.assertEqual(sorted(added), sorted(c["card_id"] for c in CARDS))
        got = {c["card_id"]: c for c in R.list_cards()}
        self.assertEqual(set(got), set(added))
        self.assertTrue(all(c.get("registered_at") for c in got.values()))
        self.assertEqual(R.seed_defaults(), [])                                             # the second time writes nothing
        self.assertEqual(R.gate(got[added[0]], "deploy"), "production")

    def test_sentences_on_cards_are_registered_in_the_servers_language(self):
        """The shipped cards hold the source (English) text of the server's sentences; seeding writes them in the server's language, so a
        Korean server's cards read in Korean — and nothing else on the card changes."""
        mid = "model_registry.hf_card.detr_output"
        en, ko = (R.i18n.catalog(lg)["messages"][mid] for lg in ("en", "ko"))
        shipped = {c["card_id"]: c for c in CARDS if (c.get("io_contract") or {}).get("output")}
        self.assertTrue(shipped)
        self.assertTrue(all(c["io_contract"]["output"] == en for c in shipped.values()))
        for p in R.CATALOG_DIR.glob("*.json"):
            self.assertIsNone(re.search("[\uac00-\ud7a3]", p.read_text(encoding="utf-8")), p.name)
        keep = R.i18n.DEFAULT
        try:
            for lang, want in (("ko", ko), ("en", en)):
                shutil.rmtree(self.tmp / "cards", ignore_errors=True)
                R.i18n.DEFAULT = lang
                R.seed_defaults()
                for cid, c in shipped.items():
                    got = R.load(cid)
                    self.assertEqual(got["io_contract"]["output"], want, (lang, cid))
                    self.assertEqual({k: v for k, v in got.items() if k not in ("io_contract", "registered_at")}, {k: v for k, v in c.items() if k != "io_contract"})
                    self.assertEqual({k: v for k, v in got["io_contract"].items() if k != "output"}, {k: v for k, v in c["io_contract"].items() if k != "output"})
        finally:
            R.i18n.DEFAULT = keep
        self.assertEqual(R.same_sentence("not a sentence", "en", "ko"), "not a sentence")
        others = [t for k, t in R.i18n.catalog("en")["messages"].items() if not k.startswith("model_registry.") and t.isalpha() and t.islower()]
        self.assertTrue(others)
        self.assertEqual(R.same_sentence(others[0], "en", "ko"), others[0])     # only the sentences the registry writes on cards are looked up
        self.assertEqual(R.same_sentence({"a": [en]}, "en", "ko"), {"a": [ko]})

    def test_existing_card_is_left_alone(self):
        first = CARDS[0]
        mine = {**first, "engines": {"pc-local/trt/fp16": "mine.engine"}, "verified": {"pc-local": {"latency_ms": 1.0}}, "note": KO["SeedDefaults.test_existing_card_is_left_alone.1"]}
        R.save(mine)
        added = R.seed_defaults()
        self.assertNotIn(first["card_id"], added)
        self.assertEqual(len(added), len(CARDS) - 1)
        self.assertEqual(R.load(first["card_id"])["engines"], {"pc-local/trt/fp16": "mine.engine"})
        self.assertEqual(R.load(first["card_id"])["note"], KO["SeedDefaults.test_existing_card_is_left_alone.2"])


if __name__ == "__main__":
    unittest.main()
