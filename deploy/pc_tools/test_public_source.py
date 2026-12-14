#!/usr/bin/env python3
"""Tests for the public source checking tool (public_source.py) — manifest comparison · updated manifests · path escape · snapshots

  python3 -m unittest deploy/pc_tools/test_public_source.py -v     (from the repository root)

Uses only the standard library. Builds a small source tree in a temp folder for the tests.
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE))

import public_source as S  # noqa: E402


class PublicSource(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pubsrc_"))
        (self.root / "deploy").mkdir()
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        (self.root / "deploy" / "run.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(self.root / "deploy" / "run.sh", 0o755)
        (self.root / "deploy" / "a.py").write_text("A = 1\n", encoding="utf-8")
        files = S.describe(self.root, ["README.md", "deploy/run.sh", "deploy/a.py"])
        self.man = S.manifest(files, "a" * 40, "2026-10-10T00:00:00Z", {"tool": "t", "strict": True, "blocked": 0, "review_pending": 0})
        self._write(self.man)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, man):
        (self.root / S.NAME).write_text(json.dumps(man), encoding="utf-8")

    def test_same_tree_passes_and_reports_what_was_checked(self):
        v = S.verify(self.root, exact=True)
        self.assertTrue(v["ok"])
        self.assertEqual((v["file_count"], v["source_commit"], v["checked"]["blocked"]), (3, "a" * 40, 0))
        self.assertEqual([e["mode"] for e in self.man["files"]], ["644", "644", "755"])      # in path order: README.md, deploy/a.py, deploy/run.sh
        self.assertEqual(S.main(["verify", "--root", str(self.root), "--exact"]), 0)

    def test_changed_missing_and_extra_files(self):
        (self.root / "deploy" / "a.py").write_text("A = 2\n", encoding="utf-8")
        (self.root / "README.md").unlink()
        (self.root / "notes.txt").write_text("mine\n", encoding="utf-8")
        (self.root / ".env").write_text("KEY=x\n", encoding="utf-8")                           # secrets and caches are not counted as 'extra files'
        (self.root / "__pycache__").mkdir()
        (self.root / "__pycache__" / "a.cpython-312.pyc").write_bytes(b"\0")
        v = S.verify(self.root)
        self.assertFalse(v["ok"])
        self.assertEqual((v["changed"], v["missing"], v["extra"]), (["deploy/a.py"], ["README.md"], ["notes.txt"]))
        for strict, label in ((True, KO["PublicSource.test_changed_missing_and_extra_files.1"]), (False, KO["PublicSource.test_changed_missing_and_extra_files.2"])):
            with self.subTest(strict=strict):
                self.man["checked"]["strict"] = strict
                self._write(self.man)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(S.main(["verify", "--root", str(self.root), "--exact"]), 1)
                text = output.getvalue()
                self.assertIn(KO["PublicSource.test_changed_missing_and_extra_files.3"] + label, text)
                self.assertIn(KO["PublicSource.test_changed_missing_and_extra_files.4"], text)
                self.assertIn(KO["PublicSource.test_changed_missing_and_extra_files.5"], text)
                self.assertIn(KO["PublicSource.test_changed_missing_and_extra_files.6"], text)

    def test_extra_file_fails_only_when_exact(self):
        (self.root / "notes.txt").write_text("mine\n", encoding="utf-8")
        self.assertTrue(S.verify(self.root)["ok"])
        self.assertFalse(S.verify(self.root, exact=True)["ok"])

    def test_edited_list_is_noticed(self):
        (self.root / "deploy" / "a.py").write_text("A = 2\n", encoding="utf-8")
        man = json.loads(json.dumps(self.man))
        next(e for e in man["files"] if e["path"] == "deploy/a.py")["sha256"] = S.sha256_file(self.root / "deploy" / "a.py")   # only the manifest was updated to match the file
        self._write(man)
        v = S.verify(self.root)
        self.assertFalse(v["ok"])
        self.assertFalse(v["manifest_consistent"])
        self.assertEqual(v["changed"], [])
        with self.assertRaises(ValueError):
            S.snapshot(self.root, self.root.parent / (self.root.name + "_out"), allow_modified=True)

    def test_refuses_paths_outside_the_tree_and_unknown_formats(self):
        for bad in ("../outside.txt", "/etc/passwd", "a\\b.txt", ""):
            man = json.loads(json.dumps(self.man))
            man["files"].append({"path": bad, "sha256": "0" * 64})
            self._write(man)
            with self.assertRaises(ValueError, msg=bad):
                S.load(self.root)
        self._write({**self.man, "schema": 99})
        with self.assertRaises(ValueError):
            S.load(self.root)
        self.assertEqual(S.main(["verify", "--root", str(self.root)]), 2)

    def test_no_list_means_not_a_public_tree(self):
        (self.root / S.NAME).unlink()
        v = S.verify(self.root)
        self.assertEqual((v["ok"], v["manifest"]), (False, False))
        self.assertEqual(S.main(["verify", "--root", str(self.root)]), 2)

    def test_link_in_place_of_a_listed_file_is_not_accepted(self):
        (self.root / "deploy" / "a.py").unlink()
        os.symlink(self.root / "README.md", self.root / "deploy" / "a.py")
        self.assertEqual(S.verify(self.root)["missing"], ["deploy/a.py"])

    def test_snapshot_copies_only_listed_files(self):
        (self.root / "build").mkdir()
        (self.root / "build" / "junk.bin").write_bytes(b"x" * 10)
        out = self.root.parent / (self.root.name + "_out")
        try:
            with self.assertRaises(ValueError):                                            # with extra files present, it is not created as is
                S.snapshot(self.root, out)
            (self.root / "build" / "junk.bin").unlink()
            (self.root / ".env").write_text("KEY=x\n", encoding="utf-8")
            rec = S.snapshot(self.root, out)
            got = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            self.assertEqual(got, sorted(["README.md", "deploy/a.py", "deploy/run.sh", S.NAME]))
            self.assertTrue(rec["official"])
            self.assertEqual(sorted(e["path"] for e in rec["files"]), got)
            self.assertTrue(os.access(out / "deploy" / "run.sh", os.X_OK))
            self.assertTrue(S.verify(out, exact=True)["ok"])                               # the copy also verifies against the same manifest
            with self.assertRaises(ValueError):                                            # not created in a non-empty folder
                S.snapshot(self.root, out)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_modified_tree_can_be_built_only_when_allowed_and_is_marked(self):
        (self.root / "deploy" / "a.py").write_text("A = 2\n", encoding="utf-8")
        (self.root / "deploy" / "new.py").write_text("N = 1\n", encoding="utf-8")
        out = self.root.parent / (self.root.name + "_out")
        try:
            with self.assertRaises(ValueError):
                S.snapshot(self.root, out)
            rec = S.snapshot(self.root, out, allow_modified=True)
            self.assertFalse(rec["official"])
            self.assertEqual((rec["modified"]["changed"], rec["modified"]["added"]), (["deploy/a.py"], ["deploy/new.py"]))
            self.assertEqual((out / "deploy" / "a.py").read_text(encoding="utf-8"), "A = 2\n")
            self.assertTrue((out / "deploy" / "new.py").is_file())
            self.assertEqual(rec["source_commit"], "a" * 40)
        finally:
            shutil.rmtree(out, ignore_errors=True)


class ReceivedTreeWithBrokenSentences(unittest.TestCase):
    """The tool checks a received tree with that tree's own sentence machinery (tasks/i18n.py) and language files. A damaged or changed machinery must
    not stop the check that reports it: a tree is built as the public build guide receives it and checked with `verify --exact`."""
    FILES = ("deploy/pc_tools/public_source.py", "deploy/pc_tools/tasks/i18n.py", "deploy/pc_tools/i18n/ko.json", "deploy/pc_tools/i18n/en.json")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pubsrc_tree_"))
        for rel in self.FILES:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE.parent.parent / rel, self.root / rel)
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        files = S.describe(self.root, [*self.FILES, "README.md"])
        man = S.manifest(files, "a" * 40, "2026-11-20T00:00:00Z", {"tool": "t", "strict": True, "blocked": 0, "review_pending": 0})
        (self.root / S.NAME).write_text(json.dumps(man), encoding="utf-8")
        self.ko = json.loads((HERE / "i18n" / "ko.json").read_text(encoding="utf-8"))["messages"]

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def verify(self):
        import subprocess
        r = subprocess.run([sys.executable, "-B", "deploy/pc_tools/public_source.py", "verify", "--exact"], cwd=self.root, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def line(self, msg_id, **values):
        return S._PLACE.sub(lambda m: str(values.get(m.group(1), m.group(0))), self.ko[msg_id])

    def test_intact_tree_reports_in_the_servers_language(self):
        rc, out, err = self.verify()
        self.assertEqual((rc, err), (0, ""))
        self.assertIn(self.line("public_source.main.result", verdict=self.ko["public_source.main.same"]), out)

    def test_a_truncated_machinery_is_reported_not_run(self):
        mod = self.root / "deploy/pc_tools/tasks/i18n.py"
        mod.write_text(mod.read_text(encoding="utf-8")[:4000], encoding="utf-8")       # cut in the middle: it would not compile
        rc, out, err = self.verify()
        self.assertEqual((rc, err), (1, ""))
        self.assertIn(self.line("public_source.show.changed", count="1", names="deploy/pc_tools/tasks/i18n.py"), out)
        self.assertIn(self.line("public_source.main.result", verdict=self.ko["public_source.main.different"]), out)

    def test_a_changed_machinery_is_not_run(self):
        marker = self.root / "ran.txt"
        mod = self.root / "deploy/pc_tools/tasks/i18n.py"
        mod.write_text(mod.read_text(encoding="utf-8") + f"\nopen({str(marker)!r}, 'w').write('ran')\n", encoding="utf-8")
        rc, out, err = self.verify()
        self.assertEqual((rc, err, marker.exists()), (1, "", False))
        self.assertIn(self.line("public_source.show.changed", count="1", names="deploy/pc_tools/tasks/i18n.py"), out)

    def test_a_pipe_in_place_of_the_list_or_a_language_file_does_not_hang(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no named pipes here")
        ko = self.root / "deploy/pc_tools/i18n/ko.json"
        ko.unlink()
        os.mkfifo(ko)
        rc, out, err = self.verify()
        self.assertEqual(rc, 1)
        self.assertIn("deploy/pc_tools/i18n/ko.json", out)
        (self.root / S.NAME).unlink()
        os.mkfifo(self.root / S.NAME)
        rc, out, err = self.verify()
        self.assertEqual(rc, 2)

    def test_without_language_files_the_report_shows_ids_and_values(self):
        for lang in ("ko", "en"):
            (self.root / f"deploy/pc_tools/i18n/{lang}.json").unlink()
        rc, out, err = self.verify()
        self.assertEqual((rc, err), (1, ""))
        self.assertIn("public_source.show.missing count=2 names=deploy/pc_tools/i18n/en.json, deploy/pc_tools/i18n/ko.json", out)


if __name__ == "__main__":
    unittest.main()
