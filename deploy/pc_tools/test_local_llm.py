#!/usr/bin/env python3
"""Local LLM helper tests — list integrity · build selection · fit verdicts · recommendation · download (resume · hash · cancel) · extraction.

  ~/.efantas/venv/bin/python -m unittest deploy/pc_tools/test_local_llm.py -v     (from the repository root)

Uses no network — downloads are tested against a small HTTP server inside this process (with Range support).
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import hashlib
import http.server
import io
import os
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE))

import local_llm as L  # noqa: E402

CAT = L.load_catalog()
_SANDBOX = {}


def setUpModule():
    """Gathers the temp folders this module creates in one place — anything left at the end is deleted and the run fails."""
    _SANDBOX["old"] = tempfile.tempdir
    _SANDBOX["dir"] = tempfile.mkdtemp(prefix="efantas_llm_suite_")
    tempfile.tempdir = _SANDBOX["dir"]


def tearDownModule():
    tempfile.tempdir = _SANDBOX["old"]
    left = sorted(os.listdir(_SANDBOX["dir"]))
    shutil.rmtree(_SANDBOX["dir"], ignore_errors=True)
    if left:
        raise AssertionError(f"left {len(left)} temporary folders: {left[:5]}")


def _tmp(tc) -> Path:
    """Temp folder for one test — deleted at the end"""
    d = Path(tempfile.mkdtemp(prefix="efantas_llm_test_"))
    tc.addCleanup(shutil.rmtree, d, True)
    return d


def _put_env(key, value):
    """Restores an environment variable to its previous value (deletes it if it did not exist)"""
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value


def hw(vram=None, vendor="nvidia", cuda="13.2", ram=64000, disk=500000, arch="x64", vulkan=True):
    return {"os": "linux", "arch": arch, "cpu_threads": 16, "gpus": [{"vendor": vendor, "name": "GPU", "vram_mb": vram, "used_mb": 0}] if vram else [],
            "driver_cuda": cuda if (vram and vendor == "nvidia") else None, "vulkan": vulkan, "ram_mb": ram, "ram_available_mb": ram // 2,
            "disk_free_mb": disk}


class Catalog(unittest.TestCase):
    def test_every_model_is_pinned_and_licensed(self):
        ids = set()
        for m in CAT["models"]:
            self.assertNotIn(m["id"], ids)
            ids.add(m["id"])
            self.assertRegex(m["revision"], r"^[0-9a-f]{40}$", m["id"])
            self.assertTrue(m["parts"] and m["parts"][0]["name"] == m["file"], m["id"])
            for p in m["parts"]:
                self.assertRegex(p["sha256"], r"^[0-9a-f]{64}$", p["name"])
                self.assertGreater(p["size"], 1 << 20)
            self.assertIn(m["license"], ("apache-2.0", "mit"), f"{m['id']}: only permissive licenses that allow commercial use are in the list")
            self.assertEqual(m["size_mb"], round(sum(p["size"] for p in m["parts"]) / 2**20))

    def test_measured_models_have_needs(self):
        for m in CAT["models"]:
            it = (m.get("measured") or {}).get("interpret")
            if it:
                self.assertEqual(it["total"], 15, m["id"])
                self.assertTrue((m.get("needs") or {}).get("vram_mb"), f"{m['id']}: when measured, GPU memory is recorded too")

    def test_runtime_variants_pinned(self):
        rt = CAT["runtime"]
        self.assertRegex(rt["tag"], r"^b\d+$")
        for k, v in rt["variants"].items():
            self.assertIn(v["backend"], ("cpu", "vulkan", "cuda"))
            for f in v["files"]:
                self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
                self.assertIn(rt["tag"], f["name"])
            if v["backend"] == "cuda":
                self.assertTrue(any(f["name"].startswith("cudart-") for f in v["files"]), f"{k}: a CUDA build downloads the runtime libraries too")


class Variant(unittest.TestCase):
    def test_nvidia_driver_picks_highest_supported_cuda(self):
        self.assertEqual(L.pick_variant(hw(24000, cuda="13.2"), CAT)[0], "cuda-12.8-x64")
        self.assertEqual(L.pick_variant(hw(24000, cuda="13.4"), CAT)[0], "cuda-13.4-x64")
        self.assertEqual(L.pick_variant(hw(24000, cuda="12.4"), CAT)[0], "vulkan-x64")      # Vulkan if the driver is too old

    def test_other_gpus_and_cpu(self):
        self.assertEqual(L.pick_variant(hw(16000, vendor="amd"), CAT)[0], "vulkan-x64")
        self.assertEqual(L.pick_variant(hw(None), CAT)[0], "cpu-x64")
        self.assertEqual(L.pick_variant(hw(16000, vendor="amd", vulkan=False), CAT)[0], "cpu-x64")
        self.assertEqual(L.pick_variant(hw(None, arch="arm64"), CAT)[0], "cpu-arm64")
        with self.assertRaises(L.LocalLLMError):
            L.pick_variant(hw(None, arch="riscv64"), CAT)


class FitAndRecommend(unittest.TestCase):
    def model(self, size_mb, vram, cpu_ok=False, passed=15, recommend=True, mid="m"):
        return {"id": mid, "title": mid, "size_mb": size_mb, "needs": {"vram_mb": vram, "ram_mb": size_mb + 1500}, "cpu_ok": cpu_ok,
                "recommend": recommend, "measured": {"interpret": {"passed": passed, "total": 15}}}

    def test_verdicts(self):
        m = self.model(9000, 10500)
        self.assertEqual(L.fit(m, hw(24000))["verdict"], "gpu")
        self.assertEqual(L.fit(m, hw(12000))["verdict"], "gpu_shared")          # cannot leave the video analysis share (4GB)
        self.assertEqual(L.fit(m, hw(8000))["verdict"], "too_big")              # a big model is not recommended on CPU
        small = self.model(2500, 3500, cpu_ok=True)
        self.assertEqual(L.fit(small, hw(None, ram=16000))["verdict"], "cpu")
        self.assertEqual(L.fit(small, hw(None, ram=4000))["verdict"], "too_big")
        self.assertFalse(L.fit(m, hw(24000, disk=5000))["disk_ok"])

    def test_recommend_prefers_gpu_fit_then_score_then_size(self):
        cat = {"models": [self.model(9000, 10500, passed=15, mid="big"), self.model(5000, 6500, passed=15, mid="mid"),
                          self.model(5000, 6500, passed=12, mid="weak"), self.model(18000, 20000, passed=15, mid="huge"),
                          self.model(2500, 3000, cpu_ok=True, passed=11, mid="tiny"), self.model(1000, 2000, cpu_ok=True, passed=5, recommend=False, mid="toy")]}
        self.assertEqual(L.recommend(cat, hw(24000))["id"], "mid")              # on equal scores, the smaller one
        self.assertEqual(L.recommend(cat, hw(8000))["id"], "tiny")              # 8GB: the one that leaves the video analysis share (4GB) comes before mid, which would have to share
        self.assertEqual(L.recommend(cat, hw(7000))["id"], "tiny")              # toy, with its low score, is not chosen even though it fits the GPU better
        self.assertEqual(L.recommend(cat, hw(None, ram=16000))["id"], "tiny")   # no GPU → by score among those that can run on CPU
        r = L.recommend({"models": [cat["models"][-1]]}, hw(None, ram=16000))
        self.assertEqual(r["id"], "toy")
        self.assertIn(KO["FitAndRecommend.test_recommend_prefers_gpu_fit_then_score_then_size.1"], r["why"])                                  # when there is no other choice, it says so
        self.assertIsNone(L.recommend(cat, hw(None, ram=2000))["id"])

    def test_real_catalog_recommends_on_common_pcs(self):
        for v in (24000, 16000, 12000, 8000, 6000):
            r = L.recommend(CAT, hw(v))
            self.assertIsNotNone(r["id"], f"{v}MB GPU")
        self.assertIsNotNone(L.recommend(CAT, hw(None, ram=16000))["id"], "16GB PC without a GPU")


class _Range(http.server.BaseHTTPRequestHandler):
    data = b""
    fail_after = None            # drop the connection at this byte (once)
    ignore_range = False

    def log_message(self, *a):
        pass

    def do_GET(self):
        start = 0
        m = re.match(r"bytes=(\d+)-", self.headers.get("Range") or "")
        if m and not self.ignore_range:
            start = int(m.group(1))
            if start >= len(self.data):
                self.send_response(416); self.end_headers(); return
            self.send_response(206)
        else:
            self.send_response(200)
        body = self.data[start:]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        cut = type(self).fail_after
        if cut is not None and start < cut:
            type(self).fail_after = None
            self.wfile.write(body[:cut - start])
            self.wfile.flush()
            self.connection.shutdown(2)
            return
        self.wfile.write(body)


class Download(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = os.urandom(3 * (1 << 20) + 12345)
        cls.sha = hashlib.sha256(cls.data).hexdigest()
        _Range.data = cls.data
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Range)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/f.gguf"
        L.STALL_S, L.RETRIES = 5, 3

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.tmp = _tmp(self)
        _Range.fail_after, _Range.ignore_range = None, False
        L._sleep = lambda s: None                                      # no retry wait

    def test_full_then_cached(self):
        p = L.download(self.url, self.tmp / "f.gguf", self.sha, len(self.data))
        self.assertEqual(p.read_bytes(), self.data)
        self.assertTrue(L.is_verified(p, self.sha))
        _Range.data = b"changed"                                       # with the marker present, it is not downloaded again
        try:
            L.download(self.url, self.tmp / "f.gguf", self.sha, len(self.data))
        finally:
            _Range.data = self.data

    def test_resume_after_cut_and_existing_part(self):
        _Range.fail_after = 1 << 20                                    # cut at 1MB → resumes within the same call
        notes = []
        p = L.download(self.url, self.tmp / "f.gguf", self.sha, len(self.data), progress=lambda **kw: notes.append(kw.get("note")))
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), self.sha)
        self.assertTrue(any(n and KO["Download.test_resume_after_cut_and_existing_part.1"] in n for n in notes))
        q = self.tmp / "g.gguf"                                        # resume from a .part left by a previous run
        (self.tmp / "g.gguf.part").write_bytes(self.data[:777777])
        L.download(self.url, q, self.sha, len(self.data))
        self.assertEqual(q.read_bytes(), self.data)

    def test_server_without_range_restarts(self):
        _Range.ignore_range = True
        (self.tmp / "h.gguf.part").write_bytes(b"x" * 1000)            # a wrong beginning — on 200 it must download from the start
        p = L.download(self.url, self.tmp / "h.gguf", self.sha, len(self.data))
        self.assertEqual(p.read_bytes(), self.data)

    def test_checksum_mismatch_removes_part(self):
        with self.assertRaises(L.LocalLLMError) as cm:
            L.download(self.url, self.tmp / "bad.gguf", "0" * 64, len(self.data))
        self.assertEqual(cm.exception.code, "checksum")
        self.assertFalse((self.tmp / "bad.gguf").exists())
        self.assertFalse((self.tmp / "bad.gguf.part").exists())

    def test_cancel_keeps_part(self):
        n = {"i": 0}

        def cancel():
            n["i"] += 1
            return n["i"] > 1
        with self.assertRaises(L.Cancelled):
            L.download(self.url, self.tmp / "c.gguf", self.sha, len(self.data), cancel=cancel)
        self.assertTrue((self.tmp / "c.gguf.part").exists())           # resumed on the next attempt
        self.assertFalse((self.tmp / "c.gguf").exists())

    def test_same_file_twice_is_busy(self):
        import fcntl
        dest = self.tmp / "b.gguf"
        with open(self.tmp / "b.gguf.lock", "w") as lk:                # another place (CLI, ops server) is downloading
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(L.LocalLLMError) as cm:
                L.download(self.url, dest, self.sha, len(self.data))
        self.assertEqual(cm.exception.code, "busy")
        self.assertEqual(L.download(self.url, dest, self.sha, len(self.data)).read_bytes(), self.data)   # downloads once released

    def test_adopt_existing_file(self):
        (self.tmp / "blobs").mkdir()
        (self.tmp / "blobs" / "abc").write_bytes(self.data)
        (self.tmp / "snap").mkdir()
        src = self.tmp / "snap" / "f.gguf"                             # a relative symlink like in the HF cache — duplicating the link itself breaks at the new location
        src.symlink_to("../blobs/abc")
        _Range.data = b""                                              # make it fail if it goes to the server — it must use the existing file without downloading
        try:
            p = L.download(self.url, self.tmp / "a" / "f.gguf", self.sha, len(self.data), adopt=src)
        finally:
            _Range.data = self.data
        self.assertFalse(p.is_symlink())
        self.assertEqual(p.read_bytes(), self.data)
        self.assertEqual(os.stat(p).st_ino, os.stat(src).st_ino)       # a hard link (the real file) — disk space is not used twice


class Extract(unittest.TestCase):
    def _tar(self, members: dict, links: dict | None = None) -> Path:
        p = _tmp(self) / "r.tar.gz"
        with tarfile.open(p, "w:gz") as tf:
            for name, data in members.items():
                ti = tarfile.TarInfo(name); ti.size = len(data); ti.mode = 0o755
                tf.addfile(ti, io.BytesIO(data))
            for name, target in (links or {}).items():
                ti = tarfile.TarInfo(name); ti.type = tarfile.SYMTYPE; ti.linkname = target
                tf.addfile(ti)
        return p

    def test_flatten_and_symlink(self):
        t = self._tar({"llama-b1/llama-server": b"#!/bin/sh\n", "llama-b1/libggml.so.0.1": b"lib"}, {"llama-b1/libggml.so": "libggml.so.0.1"})
        d = _tmp(self)
        L._flatten_extract(t, d)
        self.assertTrue((d / "llama-server").is_file())
        self.assertEqual((d / "libggml.so").read_bytes(), b"lib")

    def test_traversal_rejected(self):
        t = self._tar({"llama-b1/../../escape": b"x"})
        d = _tmp(self) / "out"
        d.mkdir()
        with self.assertRaises(tarfile.FilterError):
            L._flatten_extract(t, d)
        self.assertFalse((d.parent.parent / "escape").exists())


class Remove(unittest.TestCase):
    def test_projector_is_optional_counted_and_kept_while_in_use(self):
        """Image input file (projector): even if it cannot be downloaded, the text model's install completes (only the reason is kept) · a cancel propagates as is · on deletion it counts toward the freed space, and it is not deleted while in use"""
        tmp = _tmp(self)
        old_models = os.environ.get("EFANTAS_LLM_MODELS")
        os.environ["EFANTAS_LLM_MODELS"] = str(tmp / "models")
        old = L.download
        try:
            m = next(x for x in CAT["models"] if x.get("mmproj"))
            self.assertGreater(L.mmproj_need_mb(m), 0)
            self.assertEqual(L.mmproj_need_mb(next(x for x in CAT["models"] if not x.get("mmproj"))), 0)
            def fake(url, dest, sha256, size, progress=None, cancel=None, label="", adopt=None):
                if "mmproj" in Path(dest).name:
                    raise fail[0]
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                Path(dest).write_bytes(b"gguf")
                L._marker(Path(dest)).write_text(sha256)
                return Path(dest)
            L.download = fake
            fail = [L.LocalLLMError("network", KO["Remove.test_projector_is_optional_counted_and_kept_while_in_use.1"])]
            res = L.install_model(CAT, m["id"])
            self.assertEqual((res["mmproj_error"]["code"], "mmproj" in res, Path(res["path"]).is_file()), ("network", False, True))
            self.assertTrue(L.is_installed(m))
            self.assertFalse(L.mmproj_installed(m))
            self.assertNotIn("mmproj_error", L.install_model(CAT, m["id"], vision=False))
            fail[0] = L.Cancelled("download")
            with self.assertRaises(L.Cancelled):
                L.install_model(CAT, m["id"])
            mp = L.mmproj_path(m)
            mp.write_bytes(b"x" * (3 << 20))
            L._marker(mp).write_text(m["mmproj"]["sha256"])
            self.assertEqual((L.mmproj_installed(m), L.mmproj_need_mb(m), [x["id"] for x in L.vision_models(CAT)]), (True, 0, [m["id"]]))
            with self.assertRaises(L.LocalLLMError) as cm:
                L.remove_model(CAT, m["id"], {str(mp)}, [])                    # the image runtime is using this projector
            self.assertEqual(cm.exception.code, "in_use")
            out = L.remove_model(CAT, m["id"], {None}, [])
            self.assertEqual((out["freed_mb"], mp.exists()), (3, False))
        finally:
            L.download = old
            _put_env("EFANTAS_LLM_MODELS", old_models)

    def test_in_use_is_kept_and_links_removed(self):
        tmp = _tmp(self)
        old_models = os.environ.get("EFANTAS_LLM_MODELS")
        os.environ["EFANTAS_LLM_MODELS"] = str(tmp / "models")
        try:
            m = CAT["models"][0]
            d = tmp / "models" / m["id"]
            d.mkdir(parents=True)
            f = d / m["file"]
            f.write_bytes(b"gguf")
            run = tmp / "runtime_llm"
            run.mkdir()
            os.link(f, run / m["file"])
            with self.assertRaises(L.LocalLLMError) as cm:
                L.remove_model(CAT, m["id"], {str(run / m["file"])}, [run])    # the same file even when in use via the runtime-side path
            self.assertEqual(cm.exception.code, "in_use")
            cache = tmp / "hf_cache_blob"
            os.link(f, cache)                                                  # the HF cache has the same file too
            out = L.remove_model(CAT, m["id"], {None}, [run])
            self.assertEqual(out["links_removed"], [m["file"]])
            self.assertFalse(d.exists())
            self.assertFalse((run / m["file"]).exists())
            self.assertEqual((out["freed_mb"], out["still_linked_mb"]), (0, 0))   # 4 bytes — the disk stays the same because of the cache-side link
            self.assertIn("note", out)
            self.assertTrue(cache.exists())
        finally:
            _put_env("EFANTAS_LLM_MODELS", old_models)


if __name__ == "__main__":
    unittest.main(verbosity=2)
