#!/usr/bin/env python3
"""Sentences of the local LLM helper · device job fields · command records — the six non-v1 routes that set the request language
(/api/llm/local · /install · /remove · /api/device/job · /api/device/job/cancel · /api/device/command/{id}).

  ~/.efantas/venv/bin/python -B -m unittest deploy/pc_tools/test_local_llm_i18n.py -v     (from the repository root · this file alone in one process)

- Korean (no header · ko) is identical to the original text down to the character — the expected texts below (KO_*) were captured by running the same scenes on the original code.
- The background install job has no request language: fields · lines hold the source (Korean) text, IDs and values sit in hidden fields — they are resolved in the requested language only when read through the designated routes.
  Old routes (/api/device · /api/home …) · streaming · the operation log · the command line (local_llm.py) · runtime.json stay in Korean.
- The shared job fields · cancel · command lookup give the templates with message ids (job end line · cancelled · aborted · record notice · record cleanup · cancel path · missing command) of every kind (deploy · rollback · registration …) in the request language —
  the app client sends the app language (before that there was no header and Qt attached the OS language). Text of each kind left without an ID (deploy lines · rejection reasons · titles) stays in Korean.
- No network · GPU · real downloads · LLM are used: requests.get is a fake in this file, the catalog is small fake files (with matching SHA-256), the apply · interpretation models are fakes.
  The runtime is a tar holding a small shell script (imitating llama-server) — it exercises the real download · resume · hash check · extraction · verdict code of local_llm.
  Runtime candidates are only the helper installation (temp folder) — the ~/llama.cpp of this PC · llama-server on PATH are never picked or run.
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import contextlib
import contextvars
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE))

import local_llm as L  # noqa: E402
from tasks import i18n  # noqa: E402

HANGUL = re.compile(KO["<module>.1"])
LANGS = (None, "ko", "en", "ja")
QT = ("ko-KR,en,*", "en-US,*", "en,*")                                  # the forms Qt attaches by itself to header-less requests (OS language)
QUICK = list(L.QUICK_CASES)
KNOWN_KOREAN = (KO["<module>.2"], KO["<module>.3"])   # places of the lines printed by the PC local apply (fetch_deploy.deploy) — that text has no message ids yet
# (once it has, remove them from this list and compare the real lines). Not data but 'Korean left knowingly'
DATA = sorted(set(QUICK) | set(KNOWN_KOREAN) | {KO["<module>.4"], KO["<module>.5"], KO["<module>.6"], KO["<module>.7"]},
              key=len, reverse=True)   # the measured requests · verdict reasons · results of the fake apply · titles without IDs + text left knowingly
DATA_PATH = re.compile(r"(\.measured\.|\.vision\.measured|\.runtime\.installed\.|\.quick_check\.rows\.\d+\.text$)")   # measurements · measurement sets · runtime.json records (text from install time)

# ── Korean of the original code — captured from the same scenes (Routes below). <ROOT> is the temp folder, (<S>s) the elapsed time ──
KO_FULL_LINES = [
    KO["<module>.8"],
    KO["<module>.9"],
    KO["<module>.10"],
    KO["<module>.11"],
    KO["<module>.12"],
    KO["<module>.13"],
    KO["<module>.14"],
    KO["<module>.15"],
    KO["<module>.16"],
    KO["<module>.17"],
    KO["<module>.18"],
    KO["<module>.19"],
    KO["<module>.20"],
    KO["<module>.21"],
    KO["<module>.22"],
    KO["<module>.23"],
]
KO_AUTO_LINES = [
    KO["<module>.24"],
    KO["<module>.25"],
    KO["<module>.26"],
    KO["<module>.27"],
    KO["<module>.28"],
    KO["<module>.29"],
    KO["<module>.30"],
]
KO_RECEIPT = {          # scene → (receipt state, error, partial.note)
    "too_big": ("rejected", KO["<module>.31"], None),
    "disk": ("rejected", KO["<module>.32"], None),
    "no_fit": ("rejected", KO["<module>.33"], None),
    "gated": ("rejected", KO["<module>.34"], None),
    "platform": ("rejected", KO["<module>.35"], None),
    "network": ("failed", KO["<module>.36"], None),
    "incomplete": ("failed", KO["<module>.37"], None),
    "checksum": ("failed", KO["<module>.38"], None),
    "cancel_mid": ("cancelled", KO["<module>.39"], KO["<module>.40"]),
    "cancel_boundary": ("cancelled", KO["<module>.41"], KO["<module>.42"]),
    "remote_commit": ("cancelled", KO["<module>.43"], KO["<module>.44"]),
}
KO_OVERVIEW = {
    "recommended.why": KO["<module>.45"],
    "runtime.variant_why": KO["<module>.46"],
    "notes": [KO["<module>.47"],
              KO["<module>.48"],
              KO["<module>.49"], KO["<module>.50"]],
    "how.install": KO["<module>.51"],
    "how.vision": KO["<module>.52"],
    "how.cancel": KO["<module>.53"],
    "how.remove": KO["<module>.54"],
    "how.use": KO["<module>.55"],
}
KO_NOTE = (KO["<module>.56"])
EN_NOTE = ("Records are kept in this server process's memory. If the server restarts or a record is pushed out past the retention limit, "
           "the record disappears and whether that command ran is unknown. Do not read a missing record as 'not run'.")
KO_ACCEPTED = KO["<module>.57"] + KO_NOTE
KO_REPLAY = KO["<module>.58"] + KO_NOTE
KO_CANCEL_OK = KO["<module>.59"]
HEAD_JOB_KEYS = ["running", "kind", "title", "started", "finished", "result", "error", "command_id", "cancel_requested", "cancelled", "stage", "progress", "n_lines", "task"]
HEAD_IDLE_KEYS = ["running", "kind", "title", "started", "finished", "result", "error", "command_id", "n_lines", "task"]
HEAD_OVERVIEW_KEYS = {"": ["hardware", "runtime", "models", "recommended", "catalog_version", "paths", "notes", "mode", "external_llm_configured", "install_supported", "how", "server"],
                      "runtime": ["installed", "others", "variant", "variant_why", "download_mb", "tag", "license"],
                      "models.0": ["id", "title", "hf_id", "revision", "file", "quant", "size_mb", "license", "quantized_by", "params_b", "note", "recommend", "measured", "fit",
                                   "installed", "active", "min_build", "vision"],
                      "how": ["install", "vision", "cancel", "remove", "use"], "recommended": ["id", "verdict", "why"]}
HEAD_DONE_RECEIPT_KEYS = ["ok", "kind", "command_id", "result", "saved_revision", "note", "state", "saved", "known", "at", "done_at", "replayed",
                          "server_instance_id", "fingerprint", "request", "retryable"]


def strip_data(s: str) -> str:
    for d in DATA:
        s = s.replace(d, "")
    return s


def leaves(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from leaves(v, f"{p}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from leaves(v, f"{p}.{i}")
    else:
        yield p, o


def korean_left(body) -> list:
    """Korean left in a response in another language (excluding data · data places)"""
    return [(p, v) for p, v in leaves(body) if isinstance(v, str) and HANGUL.search(strip_data(v)) and not DATA_PATH.search(p)]


ENV_KEYS = ("EFANTAS_HOME", "EFANTAS_EXTRA_MODELS", "EFANTAS_NO_ENV_FILES", "HF_HUB_OFFLINE", "EFANTAS_CONFIG_DIR", "EFANTAS_LLM_MODELS", "EFANTAS_LLAMA_DIR",
            "EFANTAS_LLAMA_SERVER")
W = {}                                                                  # temp root · server · fake device · things to restore


class LibrarySentences(unittest.TestCase):
    """local_llm.py: by default (msgs=False) the original text as is — the text that the command line · installer · runtime.json · test_local_llm see. With msgs=True, sentences (ID and values) that resolve to the same source text."""

    def same(self, plain, msg, what):
        self.assertIsInstance(plain, str, what)
        self.assertIsInstance(msg, i18n.Msg, what)
        self.assertEqual(i18n.source_text(msg), plain, what)                       # the source text equals the original text (the text in the code)
        self.assertEqual(i18n.other_side(msg).text("ko"), plain, what)             # the Korean in the language files equals that text too (if the text of an ID changes, this catches it)
        en = msg.text("en")
        self.assertNotEqual(en, plain, what)
        self.assertFalse(HANGUL.search(strip_data(en)), (what, en))

    def hw(self, **kw):
        return {"os": "linux", "arch": "x64", "gpus": [{"vendor": "nvidia", "name": "G", "vram_mb": 24000, "used_mb": 0}], "driver_cuda": "13.2", "vulkan": True,
                "ram_mb": 64000, "disk_free_mb": 500000, **kw}

    def test_default_is_the_old_text_and_msgs_reads_in_other_languages(self):
        cat = L.load_catalog()
        models = {"gpu": ({"id": "m", "size_mb": 100, "needs": {"vram_mb": 200}}, self.hw()),
                  "gpu_shared": ({"id": "m", "size_mb": 9000, "needs": {"vram_mb": 20000}}, self.hw()),
                  "cpu": ({"id": "m", "size_mb": 2000, "needs": {"vram_mb": 30000, "ram_mb": 2500}, "cpu_ok": True}, self.hw(gpus=[])),
                  "too_big": ({"id": "m", "size_mb": 9000, "needs": {"vram_mb": 30000, "ram_mb": 90000}}, self.hw(gpus=[]))}
        for v, (m, hw) in models.items():
            self.assertEqual(L.fit(m, hw)["verdict"], v)
            self.same(L.fit(m, hw)["label"], L.fit(m, hw, msgs=True)["label"], v)
        weak = {"models": [x for x in cat["models"] if x["id"] == "qwen2.5-1.5b"]}
        for name, (c, hw) in {"fits": (cat, self.hw()), "none": (cat, self.hw(gpus=[], ram_mb=1000)), "weak": (weak, self.hw(gpus=[], ram_mb=16000))}.items():
            self.same(L.recommend(c, hw)["why"], L.recommend(c, hw, msgs=True)["why"], name)
        self.assertIn(KO["LibrarySentences.test_default_is_the_old_text_and_msgs_reads_in_other_languages.1"], L.recommend(weak, self.hw(gpus=[], ram_mb=16000))["why"])
        for name, hw in {"cuda": self.hw(), "vulkan": self.hw(gpus=[{"vendor": "amd", "name": "A", "vram_mb": 1, "used_mb": 0}], driver_cuda=None),
                         "vulkan_old_driver": self.hw(driver_cuda="12.4"), "cpu": self.hw(gpus=[])}.items():
            self.same(L.pick_variant(hw, cat)[1], L.pick_variant(hw, cat, msgs=True)[1], name)
        no_cpu = {**cat, "runtime": {**cat["runtime"], "variants": {"vulkan-x64": cat["runtime"]["variants"]["vulkan-x64"]}}}
        for name, args in {"unsupported_platform": (self.hw(arch="riscv64"), cat), "none": (self.hw(vulkan=False), no_cpu)}.items():
            errs = []
            for msgs in (False, True):
                with self.assertRaises(L.LocalLLMError) as cm:
                    L.pick_variant(*args, msgs=msgs)
                errs.append(cm.exception)
            self.assertEqual((errs[0].msg, str(errs[1])), (None, str(errs[0])))     # the text (str(e)) is always the source — the ID only via .msg
            tok = i18n.use("en")
            try:                                                        # even when made in a context whose request language is English (to_thread of the delete route, etc.), the text is the source
                with self.assertRaises(L.LocalLLMError) as cm:
                    L.pick_variant(*args, msgs=True)
            finally:
                i18n.reset(tok)
            self.assertEqual(str(cm.exception), str(errs[0]))
            self.same(str(errs[0]), errs[1].msg, name)
        for msgs in (False, True):
            with self.assertRaises(L.LocalLLMError) as cm:
                L.get_model(cat, 7, msgs=msgs)
            self.assertEqual((cm.exception.code, str(cm.exception)), ("unknown_model", KO["LibrarySentences.test_default_is_the_old_text_and_msgs_reads_in_other_languages.2"]))
        self.same(KO["LibrarySentences.test_default_is_the_old_text_and_msgs_reads_in_other_languages.3"], cm.exception.msg, "unknown_model")
        ov0, ov1 = L.overview(cat, self.hw(), None), L.overview(cat, self.hw(), None, msgs=True)
        for a, b in zip(ov0["notes"], ov1["notes"]):
            self.same(a, b, "notes")
        self.assertEqual(json.dumps(i18n.resolve(ov1, "ko"), ensure_ascii=False), json.dumps(ov0, ensure_ascii=False))   # resolved in Korean, it is identical to the version without IDs (keys · values · order — compared as text)
        ov2 = L.overview(cat, self.hw(arch="riscv64"), None, msgs=True)            # a platform without a build — the build reason is the sentence of the error
        self.same(L.overview(cat, self.hw(arch="riscv64"), None)["runtime"]["variant_why"], ov2["runtime"]["variant_why"], "variant_why riscv")
        self.assertEqual(L.runtime_warning(L.GPU_UNSEEN), L.GPU_UNSEEN)
        self.same(L.GPU_UNSEEN, L.runtime_warning(L.GPU_UNSEEN, msgs=True), "gpu_unseen")
        from tasks import langdata
        old = langdata.load("ko", "legacy")["gpu_unseen_warning"]                 # runtime.json of an install from before the formal style
        m = L.runtime_warning(old, msgs=True)
        self.assertIsInstance(m, i18n.Msg)
        self.assertEqual(i18n.source_text(m), old)                                  # Korean readers keep the stored text
        self.assertEqual(m.text("en"), i18n.t("local_llm.runtime.gpu_unseen", lang="en"))   # other languages read the sentence
        self.assertEqual(L.runtime_warning(KO["LibrarySentences.test_default_is_the_old_text_and_msgs_reads_in_other_languages.4"], msgs=True), KO["LibrarySentences.test_default_is_the_old_text_and_msgs_reads_in_other_languages.5"])             # text this helper does not write stays as is

    def test_the_quick_check_asks_the_benchmark_sentences(self):
        """The quick check's requests are the benchmark's own sentences (one source — tasks/lang/ko/eval_interpret.json), so each has its judge. Compared
        with a fresh copy of the benchmark module: setUpModule replaces E.CASES with stand-in judges built from QUICK_CASES."""
        import importlib.util
        from tasks import langdata
        spec = importlib.util.spec_from_file_location("eval_interpret_fresh", Path(L.__file__).resolve().parent / "tasks" / "eval_interpret.py")
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        self.assertEqual(len(L.QUICK_CASES), 3)
        self.assertLessEqual(set(L.QUICK_CASES), {t for t, _ in fresh.CASES})
        texts = langdata.load("ko", "eval_interpret")["texts"]
        self.assertEqual([fresh.case_name(t) for t in L.QUICK_CASES], [k for k in texts if texts[k] in L.QUICK_CASES and k in
                                                                         ("count the people in this photo", "find the car whose plate contains 7",
                                                                          "find a person in a red hat and a black leather jacket")])

    def test_the_vision_set_and_the_devices_read_as_before(self):
        """The vision set's description (set_key), the docs table's devices and a bench's CPU device: the list keeps English, what is shown is the server's
        language; the overview never changes the list."""
        from tasks import langdata
        ko_set = langdata.load("ko", "local_llm")["texts"]["vision set vg17_680"]
        cat = L.load_catalog()
        keyed = [m for m in cat["models"] if (m.get("vision_measured") or {}).get("set_key")]
        self.assertTrue(keyed)
        for m in keyed:
            shown = L.vision_info(m)["measured"]
            self.assertEqual(shown["set"], ko_set, m["id"])
            self.assertNotIn("set_key", shown)
            self.assertNotRegex(m["vision_measured"]["set"], HANGUL)               # the list keeps English
        server = (Path(L.__file__).resolve().parents[1] / "ops_web" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"measured": LLMH.vision_measured_view(m.get("vision_measured"))', server)   # the server's own vision status shows it the same way
        before = copy.deepcopy(cat)
        L.overview(cat, msgs=True)
        L.overview(cat, msgs=False)
        self.assertEqual(cat, before)                                               # showing does not write into the list
        cpu = L.cpu_device()
        self.assertNotRegex(cpu, HANGUL)
        self.assertEqual(L._device_text(cpu), i18n.Msg("local_llm.main.cpu_device", cpu=str(L._cpu_name()), threads=str(min(8, os.cpu_count() or 4))).text("ko"))
        one = {"runtime": {"tag": "b1"}, "models": [{**cat["models"][0], "measured": {"device": "G", "cpu": {"device": cpu, "tokens_per_s": 1}}}]}
        footer = L.markdown_table(one).splitlines()[-1]
        self.assertIn(L._device_text(cpu), footer)
        self.assertNotIn(cpu, footer)

    def test_measurements_read_as_before_while_the_list_keeps_english(self):
        """Stage 5: the list keeps English case names and devices; what the overview and the tables show is the measured sentence in the server's
        language, for every reader (measurements are data — DATA_PATH), as before."""
        from tasks import langdata
        name, purpose_case = "count the people in this photo", "find a white SUV"
        ko_case, ko_purpose = langdata.load("ko", "eval_interpret")["texts"][name], langdata.load("ko", "llm_compat")["texts"][purpose_case]
        dev = i18n.Msg("local_llm.main.cpu_device", cpu="X CPU", threads="8")
        me = {"rows": [1], "interpret": {"passed": 14, "total": 15, "failures": [name, "no such case"]},
              "compat": {"purposes": {"query_compile": {"passed": 4, "total": 5, "failures": [purpose_case]}}},
              "device": "Some GPU", "cpu": {"device": dev.text("en"), "interpret": {"failures": [name]}}}
        shown = L._measured_view(me)
        self.assertNotIn("rows", shown)
        self.assertEqual(shown["interpret"]["failures"], [ko_case, "no such case"])
        self.assertEqual(shown["compat"]["purposes"]["query_compile"]["failures"], [ko_purpose])
        self.assertEqual((shown["cpu"]["device"], shown["device"], shown["cpu"]["interpret"]["failures"]), (dev.text("ko"), "Some GPU", [ko_case]))
        self.assertEqual(me["interpret"]["failures"][0], name)                    # the list itself is not changed
        cat = L.load_catalog()
        stored = [x for m in cat["models"] for x in ((m.get("measured") or {}).get("interpret") or {}).get("failures") or []]
        self.assertTrue(stored)
        self.assertFalse([x for x in stored if HANGUL.search(x)])                 # the list keeps the English names …
        self.assertFalse([x for m in L.overview(cat, msgs=True)["models"] for x in (m["measured"].get("interpret") or {}).get("failures") or [] if not HANGUL.search(x)])   # … the overview the sentences

    def test_tables_match_the_catalog_and_the_language_files(self):
        ko = i18n.catalog("ko")["messages"]
        self.assertEqual({k: ko.get(f"local_llm.verdict.{k}") for k in L.VERDICTS}, L.VERDICTS)
        self.assertEqual(ko["local_llm.runtime.gpu_unseen"], L.GPU_UNSEEN)
        cat = L.load_catalog()
        texts = [m.get(f) for m in cat["models"] for f in ("note", "quantized_by") if isinstance(m.get(f), str)]
        self.assertFalse([t for t in texts if HANGUL.search(t)])                    # the list holds the source (English)
        prose = [(m.get(f), m.get(f + "_key")) for m in cat["models"] for f in ("note", "quantized_by") if isinstance(m.get(f), str) and m.get(f + "_key")]
        self.assertGreaterEqual(len(prose), 16)
        for text, key in prose:                                                     # every keyed description text of the list …
            self.assertEqual(i18n.t(f"local_llm.catalog.{key}", lang="en"), text)   # … is its sentence's source (English) character for character
            self.assertTrue(HANGUL.search(i18n.t(f"local_llm.catalog.{key}", lang="ko")), key)
            m = L._catalog_text(True, text, key)
            self.assertEqual((i18n.text_of(m, "ko"), i18n.text_of(m, "en")), (i18n.t(f"local_llm.catalog.{key}", lang="ko"), text))   # Korean screens read the Korean sentence, as before
            self.assertEqual(L._catalog_text(False, text, key), i18n.source_text(i18n.Msg(f"local_llm.catalog.{key}")))          # the command line: the server's language
        self.assertEqual(L._catalog_text(True, KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.1"]), KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.2"])
        self.assertEqual(L._catalog_text(True, KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.3"], "qwen_official"), KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.4"])   # a text edited since no longer matches its sentence — it goes out as it is
        self.assertEqual(L._catalog_text(True, KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.5"], "../etc"), KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.6"])      # a key that is not a plain name is not looked up
        self.assertEqual(L._catalog_text(False, KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.7"], "qwen_official"), KO["LibrarySentences.test_tables_match_the_catalog_and_the_language_files.8"])

    def test_downloads_say_the_same_korean_and_carry_ids_only_with_a_message_label(self):
        tmp = Path(tempfile.mkdtemp(prefix="llm_i18n_dl_"))
        data = b"x" * 3000
        sha = hashlib.sha256(data).hexdigest()
        import requests
        real_get, real_sleep, real_retries = requests.get, L._sleep, L.RETRIES
        seq = []

        class R:
            def __init__(self, status, body=b""):
                self.status_code, self.body, self.headers = status, body, {"Content-Length": str(len(body))}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def iter_content(self, n):
                yield self.body

        def get(url, headers=None, **kw):
            act = seq.pop(0) if seq else "ok"
            if act == "drop":
                raise requests.ConnectionError("x")
            return {"401": R(401), "404": R(404), "short": R(200, data[:1000]), "wrong": R(200, bytes(b ^ 1 for b in data))}.get(act) or R(200, data)
        requests.get, L._sleep, L.RETRIES = get, (lambda s: None), 2
        try:
            for case, plan in {"gated": ["401"], "http": ["404"], "dropped": ["drop", "drop"], "short": ["short", "short"], "checksum": ["wrong"]}.items():
                got = []
                for label in (KO["LibrarySentences.test_downloads_say_the_same_korean_and_carry_ids_only_with_a_message_label.1"], i18n.forms(KO["LibrarySentences.test_downloads_say_the_same_korean_and_carry_ids_only_with_a_message_label.2"], i18n.Msg("local_llm.label.model", title="X"))):
                    seq[:] = list(plan)
                    notes = []
                    dest = tmp / f"{case}-{len(got)}.gguf"
                    with self.assertRaises(L.LocalLLMError) as cm:
                        L.download("http://127.0.0.1:9/f", dest, sha, len(data), progress=lambda **kw: notes.append(kw.get("note")), label=label)
                    got.append((cm.exception, [n for n in notes if n]))
                (e0, n0), (e1, n1) = got
                self.assertEqual((e0.code, e0.msg, str(e1)), (e1.code, None, str(e0)), case)
                self.same(str(e0), e1.msg, case)
                self.assertEqual(len(n0), len(n1), case)
                for a, b in zip(n0, n1):
                    self.same(a, b, case + " note")
            for label, shown in ((None, "f-none.gguf"), ("", "f-empty.gguf")):          # without a name, the file name, as in the original code
                seq[:] = ["wrong"]
                with self.assertRaises(L.LocalLLMError) as cm:
                    L.download("http://127.0.0.1:9/f", tmp / shown, sha, len(data), label=label)
                self.assertEqual(str(cm.exception), f"{KO['LibrarySentences.test_downloads_say_the_same_korean_and_carry_ids_only_with_a_message_label.3']}{shown})")
            seq[:] = []
            (tmp / "have.gguf").write_bytes(data)
            notes = []
            L.download("http://127.0.0.1:9/f", tmp / "have.gguf", sha, len(data), progress=lambda **kw: notes.append(kw.get("note")),
                       label=i18n.forms(KO["LibrarySentences.test_downloads_say_the_same_korean_and_carry_ids_only_with_a_message_label.4"], i18n.Msg("local_llm.label.model", title="X")))
            self.same(KO["LibrarySentences.test_downloads_say_the_same_korean_and_carry_ids_only_with_a_message_label.5"], [n for n in notes if n][0], "existing")
        finally:
            requests.get, L._sleep, L.RETRIES = real_get, real_sleep, real_retries
            shutil.rmtree(tmp, ignore_errors=True)

    def test_command_line_runs_in_plain_korean(self):
        """The command line (recommend --short · list · install … without --yes, as called by the installer) runs to the end in plain Korean — no sentences (Msg) leak.
        The measured values of the catalog change when measured again, so that text is compared with the result of the function (same hardware · real catalog)."""
        tmp = Path(tempfile.mkdtemp(prefix="llm_i18n_cli_"))
        keep = {k: os.environ.get(k) for k in ("EFANTAS_LLM_MODELS", "EFANTAS_LLAMA_DIR")}
        saved = (L.load_catalog, L.hardware, L.find_runtimes, sys.argv)
        hw = {**self.hw(), "cpu_threads": 16, "ram_available_mb": 32000}
        os.environ.update(EFANTAS_LLM_MODELS=str(tmp / "models"), EFANTAS_LLAMA_DIR=str(tmp / "llama"))
        L.load_catalog, L.hardware, L.find_runtimes = W.get("real_load_catalog", L.load_catalog), (lambda: dict(hw)), (lambda: [])
        out = {}
        try:
            for argv in (["recommend", "--short"], ["recommend"], ["list"], ["install", "qwen3.5-9b"], ["install", "auto"], ["install", "no-such"], ["runtime"]):
                buf, err = io.StringIO(), io.StringIO()
                sys.argv = ["local_llm.py", *argv]
                code = 0
                try:
                    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                        L.main()
                except SystemExit as e:
                    code = e.code
                out[" ".join(argv)] = (code, buf.getvalue(), err.getvalue())
            cat = L.load_catalog()
            rec = L.overview(cat, hw, None)["recommended"]                 # the same recommendation the command line uses (built with the original f-strings)
            m = next(x for x in cat["models"] if x["id"] == rec["id"])
            self.assertEqual(out["recommend --short"], (0, f"{m['title']} ({m['size_mb'] / 1024:.1f}GB, {m['license']}) — {rec['why']}\n", ""))
            self.assertEqual(json.loads(out["recommend"][1]), rec)
            self.assertEqual((out["install no-such"][0], out["install no-such"][2].splitlines()[0]), (1, KO["LibrarySentences.test_command_line_runs_in_plain_korean.1"]))
            self.assertTrue(out["install qwen3.5-9b"][1].endswith(KO["LibrarySentences.test_command_line_runs_in_plain_korean.2"]) and KO["LibrarySentences.test_command_line_runs_in_plain_korean.3"] in out["install qwen3.5-9b"][1])
            self.assertTrue(out["install auto"][1].startswith(f"{KO['LibrarySentences.test_command_line_runs_in_plain_korean.4']}{rec['id']} — "))
            self.assertIn(f"{KO['LibrarySentences.test_command_line_runs_in_plain_korean.5']}{L.pick_variant(hw, cat)[0]} ({L.pick_variant(hw, cat)[1]})", out["list"][1])
            var, why = L.pick_variant(hw, cat)
            self.assertEqual(out["runtime"][1], f"llama.cpp {cat['runtime']['tag']} {var} ({why}{KO['LibrarySentences.test_command_line_runs_in_plain_korean.6']}{cat['runtime']['variants'][var]['size_mb']}{KO['LibrarySentences.test_command_line_runs_in_plain_korean.7']}")
            for k, (code, so, se) in out.items():
                self.assertFalse(any(x in so + se for x in ("text.forms", "object at 0x", "local_llm.")), k)
                self.assertTrue(HANGUL.search(so + se), k)
        finally:
            L.load_catalog, L.hardware, L.find_runtimes, sys.argv = saved
            for k, v in keep.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
            shutil.rmtree(tmp, ignore_errors=True)


# ───────────────────────────── server routes ─────────────────────────────
def _tar(top: str, script: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        b = script.encode()
        ti = tarfile.TarInfo(f"{top}/llama-server"); ti.size = len(b); ti.mode = 0o755
        tf.addfile(ti, io.BytesIO(b))
    return buf.getvalue()


class _Resp:
    def __init__(self, status, data=b"", gate=None):
        self.status_code, self.data, self.headers, self.gate = status, data, {"Content-Length": str(len(data))}, gate

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, n):
        step = max(1, len(self.data) // 3)
        for i in range(0, len(self.data), step):
            yield self.data[i:i + step]
            if self.gate is not None:                                   # stops after the first chunk (cancel during the download)
                self.gate["reached"].set()
                self.gate["release"].wait(10)
                self.gate = None


def _fake_get(url, headers=None, stream=False, timeout=None, allow_redirects=True):
    import requests
    name = url.rsplit("/", 1)[-1]
    key = next((k for k in W["blobs"] if k.endswith("::" + name) and k.split("::")[0] in url), None)
    data = W["blobs"].get(key or name)
    if data is None:
        return _Resp(404)
    plan = W["behave"].get(name)
    act = plan.pop(0) if plan else "normal"
    if act == "drop":
        raise requests.ConnectionError("fake drop")
    if act in ("401", "403", "500"):
        return _Resp(int(act))
    if act == "short":
        return _Resp(200, data[: len(data) // 2])
    if act == "wrong":
        return _Resp(200, bytes(b ^ 1 for b in data))
    start = int((headers or {}).get("Range", "bytes=0-").split("=")[1].split("-")[0])
    return _Resp(206 if start else 200, data[start:], W["gate"] if act == "gate" else None)


def _fake_apply(m, rt, host="local", cancel_check=None, status=None, verdict=None):
    print(KO["_fake_apply.1"])
    if cancel_check:
        cancel_check("restart")
        cancel_check("commit")
    if W["apply_block"] is not None:
        W["apply_block"]["reached"].set()
        W["apply_block"]["release"].wait(10)
    print(KO["_fake_apply.2"])
    return {"verified": {"tokens_per_s": 50.0, "alert_text": KO["_fake_apply.3"]}, "params": {"ctx_size": 8192}}


def _fake_make_direct(url, name, max_tokens):
    W["thread_langs"].append(i18n.current())                            # the language of the job thread — the prompt of the interpretation check is built in this language
    if W["judge"] == "raise":
        import requests
        raise requests.ConnectionError("fake: 8080 not reachable")
    return lambda t: {"task": {"t": t}, "status": "ok"}


def _own_runtimes():
    """Runtime candidates are only the helper installation (runtime.json in the temp folder) — the ~/llama.cpp of this PC · llama-server on PATH are never picked or run"""
    rec = L.installed_runtime()
    return [{"server": rec["server"], "source": "efantas", "build": rec["build"]}] if rec else []


def setUpModule():
    unittest.addModuleCleanup(_cleanup)                                 # restore even if setup fails midway (tearDownModule is not called then)
    root = Path(tempfile.mkdtemp(prefix="llm_i18n_srv_"))
    W.update(root=root, env={k: os.environ.get(k) for k in ENV_KEYS}, argv=sys.argv, path=list(sys.path))
    (root / "home" / "ops").mkdir(parents=True); (root / "home" / "logs").mkdir(); (root / "config").mkdir()
    os.environ.update(EFANTAS_HOME=str(root / "home"), EFANTAS_EXTRA_MODELS=str(root / "home" / "extra.json"), EFANTAS_NO_ENV_FILES="1", HF_HUB_OFFLINE="1",
                      EFANTAS_CONFIG_DIR=str(root / "config"), EFANTAS_LLM_MODELS=str(root / "models"), EFANTAS_LLAMA_DIR=str(root / "llama"))
    os.environ.pop("EFANTAS_LLAMA_SERVER", None)
    W["restore_llm"] = {k: getattr(L, k) for k in ("load_catalog", "hardware", "_hf_cache_file", "_sleep", "RETRIES", "apply_local", "runtime_for", "find_runtimes",
                                                   "install_model")}
    W["real_load_catalog"] = L.load_catalog
    L.find_runtimes = _own_runtimes
    if "server" in sys.modules:                                         # another test imported the ops server first — skip the server routes (the library tests still run)
        W["skip"] = KO["setUpModule.1"]
        return
    real_run, real_popen = subprocess.run, subprocess.Popen

    def blocked(args):
        cmd = args if isinstance(args, (list, tuple)) else [str(args)]
        if any(str(c).split("/")[-1] in ("ssh", "scp", "curl", "nvidia-smi", "vulkaninfo") for c in cmd[:1]):
            raise AssertionError(f"outside call in a test: {cmd[:3]}")

    class GuardPopen(real_popen):
        def __init__(self, args, *a, **k):
            blocked(args)
            super().__init__(args, *a, **k)
    subprocess.run = lambda args, *a, **k: (blocked(args), real_run(args, *a, **k))[1]
    subprocess.Popen = GuardPopen
    W["restore_subprocess"] = (real_run, real_popen)
    sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
    sys.path.insert(0, str(HERE.parent / "ops_web"))
    import server
    server.build_config(sys.argv[1:])
    if not str(server._cfg_mod().CONFIG_DIR).startswith(str(root)):
        W["skip"] = KO["setUpModule.2"]
        return
    import requests
    from fastapi.testclient import TestClient
    from tasks import eval_interpret as E
    W.update(server=server, client=TestClient(server.app), sid=server.SERVER_INFO["instance_id"], E=E, requests=requests)
    # a small fake catalog (names · sizes · verdict data of the real catalog as is — only file contents · SHA-256 · byte counts are small fakes)
    base = L.load_catalog()
    tag = base["runtime"]["tag"]
    script = f"#!/bin/sh\ncase \"$1\" in --version) echo \"version: {tag.lstrip('b')} (fake)\";; --list-devices) echo 'Available devices:';; esac\n"
    blobs = {}
    for k, v in base["runtime"]["variants"].items():
        name, data = f"llama-{tag}-bin-fake-{k}.tar.gz", _tar(f"llama-{tag}", script)
        blobs[name] = data
        v["files"] = [{"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}]
    for m in base["models"]:
        for p in m["parts"]:
            data = (f"GGUF fake {m['id']} {p['name']} " * 64).encode()
            blobs[p["name"]] = data
            p.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        if isinstance(m.get("mmproj"), dict):
            data = (f"MMPROJ fake {m['id']} " * 64).encode()
            blobs[f"{m['hf_id']}::{m['mmproj']['name']}"] = data
            m["mmproj"].update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    hw = {"os": "linux", "arch": "x64", "cpu_threads": 16, "gpus": [{"vendor": "nvidia", "name": "GPU-24", "vram_mb": 24000, "used_mb": 0}],
          "driver_cuda": "13.2", "vulkan": True, "ram_mb": 64000, "ram_available_mb": 32000, "disk_free_mb": 500000}
    W.update(base=base, blobs=blobs, hw=hw, hw_now=dict(hw), behave={}, gate=None, apply_block=None, judge="mixed", thread_langs=[], sse=[], oplog=[], starts=0, dones=0)
    W["restore_E"] = (E.make_direct, E.CASES)
    W["restore_server"] = (server.CFG.no_edge, server.orch.is_local, server._broadcast, server.oplog.log, server._start_job)
    W["restore_get"] = requests.get
    L.load_catalog = lambda path=None: copy.deepcopy(W["base"])
    L.hardware = lambda: copy.deepcopy(W["hw_now"])
    L._hf_cache_file = lambda m, name: None
    L._sleep = lambda s: None
    L.RETRIES = 3
    L.apply_local = _fake_apply
    requests.get = _fake_get
    E.make_direct = _fake_make_direct
    E.CASES = [(QUICK[0], lambda o, task: None), (QUICK[1], lambda o, task: KO["setUpModule.3"]),
               (QUICK[2], lambda o, task: (_ for _ in ()).throw(KeyError("x")))] + [kv for kv in E.CASES if kv[0] not in QUICK]
    bc, ol = server._broadcast, server.oplog.log

    def broadcast(kind, payload):
        W["sse"].append(json.dumps({"kind": kind, **payload}, ensure_ascii=False))    # without default, like the real one — a sentence (Msg) slipping in blows up here
        if kind == "job" and payload.get("done"):
            W["dones"] += 1                                             # the last thing the job does (after closing the receipt)
        return bc(kind, payload)

    start = server._start_job

    def counted(*a, **k):
        ok = start(*a, **k)
        if ok:
            W["starts"] += 1
        return ok
    server._start_job = counted

    def oplog(stream, event, **kw):
        W["oplog"].append(json.dumps({"stream": stream, "event": event, **kw}, ensure_ascii=False))
        return ol(stream, event, **kw)
    server._broadcast, server.oplog.log = broadcast, oplog
    server.CFG.no_edge = False
    server.orch.is_local = lambda h: True                               # PC local — the apply is the fake apply_local
    server.COMMANDS.clear()


def _cleanup():
    """Restore everything swapped in and delete the temp root — only what was noted before swapping (wherever the setup stopped)."""
    s = W.get("server")
    if s is not None and "restore_server" in W:
        with s._lock:
            running = s.JOB["running"]
        if running:
            for gate in (W.get("gate"), W.get("apply_block")):
                if gate:
                    gate["release"].set()
            _wait()
        s.CFG.no_edge, s.orch.is_local, s._broadcast, s.oplog.log, s._start_job = W["restore_server"]
    if "restore_E" in W:
        W["E"].make_direct, W["E"].CASES = W["restore_E"]
    if "restore_get" in W:
        W["requests"].get = W["restore_get"]
    if "restore_subprocess" in W:
        subprocess.run, subprocess.Popen = W["restore_subprocess"]
    for k, v in W.get("restore_llm", {}).items():
        setattr(L, k, v)
    if "argv" in W:
        sys.argv, sys.path[:] = W["argv"], W["path"]
    for k, v in W.get("env", {}).items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    if "root" in W:
        shutil.rmtree(W["root"], ignore_errors=True)


def _wait(timeout=30):
    """Until all started jobs finish — even after running of the job field turns off, the last line · operation log · receipt closing · end broadcast follow (until that end broadcast)"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if W["dones"] >= W["starts"]:
            return True
        time.sleep(0.02)
    return False


def _norm(s):
    return re.sub(r"\(\d+(?:\.\d+)?s\)", "(<S>s)", s.replace(str(W["root"]), "<ROOT>"))


def _get(path, lang=None):
    r = W["client"].get(path, headers={"Accept-Language": lang} if lang else {})
    return r.status_code, r.json(), r.headers


def _post(path, body, lang=None):
    r = W["client"].post(path, json=body, headers={"Accept-Language": lang} if lang else {})
    return r.status_code, r.json(), r.headers


def _body(**kw):
    return {"expected_server_instance_id": W["sid"], "expected_target": "pc_local", "check": True, **kw}


def _reset(runtime=True, models=True):
    if runtime:
        shutil.rmtree(W["root"] / "llama", ignore_errors=True)
    if models:
        shutil.rmtree(W["root"] / "models", ignore_errors=True)


def _model(mid):
    return next(m for m in W["base"]["models"] if m["id"] == mid)


def _install(body, lang="en"):
    del W["sse"][:]; del W["oplog"][:]
    st, b, h = _post("/api/llm/local/install", body, lang)
    assert st == 202, (st, b)
    assert _wait()
    return b, h


def _deploy_job(cid, target):
    """A job that is not a local LLM job (deploy kind) — together with its command record"""
    s = W["server"]
    s._cmd_begin("deploy", {"command_id": cid, "layer": "detector"})
    assert s._start_job("deploy", KO["_deploy_job.1"], target, cmd_id=cid)


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if W.get("skip"):
            raise unittest.SkipTest(W["skip"])

    def setUp(self):
        W["hw_now"] = dict(W["hw"]); W["behave"].clear(); W["judge"] = "mixed"; W["gate"] = W["apply_block"] = None
        self.assertTrue(_wait())

    def assert_translated(self, ko_body, other_body, what):
        """Body in another language: shape · key order · values without Korean (codes · IDs · paths) equal the Korean body, and no Korean that is not data remains"""
        kl, ol = list(leaves(ko_body)), list(leaves(other_body))
        self.assertEqual([p for p, _ in kl], [p for p, _ in ol], what)
        for (p, v), (_, w) in zip(kl, ol):
            if not (isinstance(v, str) and HANGUL.search(v)) or DATA_PATH.search(p):
                self.assertEqual(w, v, (what, p))
        self.assertEqual(korean_left(other_body), [], what)

    def by_language(self, path, what, method="GET", body=None):
        """One request per language — the Korean side (no header · ko · the Qt form ko-KR) is identical down to the character, and the English side (en · the Qt forms en-US · en) and ja (new IDs fall back to English) are identical to each other.
        The header is the given language. Returns (Korean body, English body)."""
        call = (lambda lg: _get(path, lg)) if method == "GET" else (lambda lg: _post(path, copy.deepcopy(body), lg))
        got = {lg: call(lg) for lg in LANGS + QT}
        ko, en = got[None], got["en"]
        for lg, want_cl in (("ko", "ko"), ("ko-KR,en,*", "ko"), ("en-US,*", "en"), ("en,*", "en"), ("ja", "ja")):
            same = ko if want_cl == "ko" else en
            self.assertEqual((got[lg][0], json.dumps(got[lg][1], ensure_ascii=False), got[lg][2]["content-language"]),
                             (same[0], json.dumps(same[1], ensure_ascii=False), want_cl), (what, lg))
        return ko[1], en[1]

    def test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text(self):
        s = W["server"]
        _reset(runtime=False, models=False)
        _install(_body(model="qwen3-4b", apply=False, command_id="t-tamper"), "en")
        with s._lock:
            s.JOB["lines"][0] = {**s.JOB["lines"][0], "msg": KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.1"]}           # the line text changed — the fingerprint differs, so the stored ID is not used
            s.JOB["_line_msgs"][1] = {"msg": {"id": "no.such.id"}, "src": i18n.text_digest(s.JOB["lines"][1]["msg"])}   # a vanished ID (the fingerprint matches — the ID does not resolve, so the source text)
            s.JOB["_line_msgs"][2] = KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.2"]
            s.JOB["_msgs"] = {**s.JOB["_msgs"], "title": {"msg": {"id": "local_llm.job.title", "params": {"model": "x"}}, "src": "bad"}}
        st, en, _ = _get("/api/device/job", "en")
        self.assertEqual((st, en["lines"][0]["msg"], en["job"]["title"]), (200, KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.3"], KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.4"]))
        ko_lines = [x["msg"] for x in _get("/api/device/job")[1]["lines"]]
        self.assertEqual((en["lines"][1]["msg"], en["lines"][2]["msg"]), (ko_lines[1], ko_lines[2]))
        self.assertEqual(en["lines"][-1]["msg"], "Job finished successfully")
        with s._lock:                                                    # one line was appended without a hidden line — from the next line on, positions are aligned from the end (earlier lines are still translated)
            s.JOB["lines"].append({"t": "00:00:00", "msg": KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.5"]})
        s._job_line(i18n.Msg("local_llm.job.apply"))
        en = _get("/api/device/job", "en")[1]
        self.assertEqual([x["msg"] for x in en["lines"][-3:]], ["Job finished successfully", KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.6"], "③ Apply"])
        self.assertEqual(len(s.JOB["_line_msgs"]), len(s.JOB["lines"]))
        with s._lock:
            s.JOB["result"] = {**(s.JOB["result"] or {}), "odd": {1, 2}}           # a result that cannot be dumped as JSON — the fields stay in the source text (not a 500)
            s.JOB["_msgs"] = {**s.JOB["_msgs"], "result.odd": {"msg": {"id": "local_llm.job.apply"}, "src": "x"}}
        self.assertEqual(_get("/api/device/job", "en")[0], 200)
        with s._lock:
            s.JOB["result"] = None
        s.COMMANDS["t-tamper"]["_msgs"] = {"error": {"msg": {"id": "no.such"}, "src": "x"}, "result.result.model": KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.7"]}
        self.assertEqual(_get("/api/device/command/t-tamper", "en")[1]["state"], "done")
        _post("/api/llm/local/install", {"model": "qwen3-4b", "command_id": "t-tamper-rec", "expected_server_instance_id": "srv_other"}, "en")   # a local record with text
        rec = s.COMMANDS["t-tamper-rec"]
        self.assertEqual(_get("/api/device/command/t-tamper-rec", "en")[1]["error"], "This is not the server the app checked. Check the connection again.")
        rec["_msgs"] = {**rec["_msgs"], "error": {"msg": {"id": "no.such"}, "src": i18n.text_digest(rec["error"])}}   # a vanished ID (the fingerprint matches)
        self.assertEqual(_get("/api/device/command/t-tamper-rec", "en")[1]["error"], KO["Routes.test_a_changed_or_broken_side_entry_falls_back_to_the_stored_text.8"])

    def test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean(self):
        _reset()
        mm = _model("qwen3.5-9b")
        W["behave"][mm["mmproj"]["name"]] = ["401"]                       # no permission for the image input file (the install still finishes)
        W["behave"][mm["parts"][0]["name"]] = ["drop", "normal"]          # cut once, then resumed (notice line)
        del W["thread_langs"][:]
        accepted, h = _install(_body(model="qwen3.5-9b", vision=True, command_id="t-full"), "en")
        self.assertEqual((accepted["job"]["title"], h["content-language"]), ("Local LLM installation qwen3.5-9b", "en"))
        self.assertEqual(accepted["note"], "The download takes long, so the request was only accepted. See the progress in job.progress of GET /api/device/job and the result in "
                                           "GET /api/device/command/t-full. " + EN_NOTE)
        self.assertEqual(W["thread_langs"], ["ko"])                       # even for an install sent in English, the job thread uses the source (Korean) — the prompt of the interpretation check is unchanged
        views = {lg: _get("/api/device/job", lg) for lg in LANGS + QT}
        for lg in (None, "ko", "ko-KR,en,*"):
            st, b, h = views[lg]
            self.assertEqual([_norm(x["msg"]) for x in b["lines"]], KO_FULL_LINES, lg)
            self.assertEqual((b["job"]["title"], b["job"]["task"]["phase"], list(b["job"]), h["content-language"]), (KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.1"], KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.2"], HEAD_JOB_KEYS, "ko"))
            self.assertEqual(b["job"]["result"]["installed"]["mmproj_error"], {"code": "gated", "message": KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.3"]})
            self.assertEqual([r["why"] for r in b["job"]["result"]["quick_check"]["rows"]], [None, KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.4"], KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.5"]])
        en = views["en"][1]
        self.assert_translated(views[None][1], en, "job en")
        for lg in ("ja", "en-US,*", "en,*"):                               # new IDs not in the Japanese file — fall back to English · English headers in the Qt form are English too
            self.assertEqual(json.dumps(views[lg][1], ensure_ascii=False), json.dumps(en, ensure_ascii=False), lg)
        self.assertEqual((views["ja"][2]["content-language"], views["en-US,*"][2]["content-language"]), ("ja", "en"))
        lines = [_norm(x["msg"]) for x in en["lines"]]
        self.assertEqual((lines[0], lines[3], lines[-1], lines[8]), ("Qwen3.5 9B · Qwen3.5-9B-Q4_K_M.gguf 5417MB · license apache-2.0 · Fits on the GPU and can run alongside video analysis · target pc_local",
                                                                       "② Model download and check (pinned revision, SHA-256)", "Job finished successfully", KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.6"]))
        self.assertEqual(lines[13], KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.7"])   # the request sentence stays as the measured data
        self.assertEqual((en["job"]["title"], en["job"]["task"]["title"], en["job"]["task"]["phase"]), ("Local LLM installation qwen3.5-9b",) * 2 + ("Job finished successfully",))
        receipts = {lg: _get("/api/device/command/t-full", lg)[1] for lg in LANGS}
        self.assertEqual(receipts[None], receipts["ko"])
        self.assertEqual((list(receipts[None]), receipts[None]["note"], receipts[None]["state"]), (HEAD_DONE_RECEIPT_KEYS, KO_NOTE, "done"))
        self.assertEqual(receipts[None]["result"]["installed"]["mmproj_error"]["message"], KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.8"])
        self.assert_translated(receipts[None], receipts["en"], "receipt en")
        self.assertEqual((receipts["en"]["note"], receipts["en"]["result"]["installed"]["mmproj_error"]["message"]),
                         (EN_NOTE, "No permission to download (HTTP 401). The repository requires signing in and accepting its terms."))
        st, replay, _ = _post("/api/llm/local/install", _body(model="qwen3.5-9b", vision=True, command_id="t-full"), "ko")   # the record as is — in the language of the resent request
        self.assertEqual((st, replay), (200, receipts["ko"]))
        # streaming · operation log · old routes stay in the source (Korean), and hidden fields do not go out
        sse_lines = [_norm(json.loads(x)["line"]["msg"]) for x in W["sse"] if '"line"' in x]
        self.assertEqual(sse_lines, KO_FULL_LINES)
        self.assertFalse([x for x in W["sse"] if "_msgs" in x or "_line_msgs" in x])
        done = [json.loads(x) for x in W["oplog"] if '"device_job_done"' in x]
        self.assertEqual([(d["title"], d["error"], d["result"]["installed"]["mmproj_error"]["message"]) for d in done],
                         [(KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.9"], None, KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.10"])])
        W["server"].CFG.no_edge = True                                 # old routes are checked in sample mode (so the device is not queried)
        try:
            stamp = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")
            texts = lambda body: [(p, v) for p, v in leaves(body) if (isinstance(v, str) and not stamp.match(v)) or v is None]   # noqa: E731 — shape and text (changing numbers · times excluded)
            for path in ("/api/device", "/api/home", "/api/offline", "/api/tasks", "/api/health"):
                ko = _get(path)
                for lg in ("en",) + QT:
                    got = _get(path, lg)
                    self.assertEqual(([p for p, _ in leaves(got[1])], texts(got[1]), got[2].get("content-language")),
                                     ([p for p, _ in leaves(ko[1])], texts(ko[1]), None), (path, lg))
            self.assertEqual([_norm(x["msg"]) for x in _get("/api/device", "en")[1]["lines"]][-16:], KO_FULL_LINES)
        finally:
            W["server"].CFG.no_edge = False
        # recommended model (auto) · runtime unchanged · not applied · image input file downloaded (sent in Japanese)
        _install(_body(model="auto", vision=True, apply=False, command_id="t-auto"), "ja")
        self.assertEqual([_norm(x["msg"]) for x in _get("/api/device/job")[1]["lines"]], KO_AUTO_LINES)
        self.assertEqual(korean_left(_get("/api/device/job", "en")[1]), [])
        ov = {lg: _get("/api/llm/local", lg)[1] for lg in (None, "en")}
        self.assertEqual((ov[None]["recommended"]["why"], ov[None]["runtime"]["variant_why"], ov[None]["notes"]),
                         (KO_OVERVIEW["recommended.why"], KO_OVERVIEW["runtime.variant_why"], KO_OVERVIEW["notes"]))
        self.assertEqual({k: ov[None]["how"][k] for k in ov[None]["how"]}, {k.split(".")[1]: v for k, v in KO_OVERVIEW.items() if k.startswith("how.")})
        for path, keys in HEAD_OVERVIEW_KEYS.items():                    # key order also as in the original code (dict comparison ignores order)
            node = ov[None]
            for part in [x for x in path.split(".") if x]:
                node = node[int(part)] if part.isdigit() else node[part]
            self.assertEqual(list(node), keys, path)
        self.assert_translated(ov[None], ov["en"], "overview en")
        self.assertEqual(ov["en"]["runtime"]["installed"], ov[None]["runtime"]["installed"])     # the install-time record (runtime.json) — unchanged regardless of language (it goes into the confirmation fingerprint of the app)
        self.assertEqual((ov["en"]["runtime"]["installed"]["why"], ov["en"]["runtime"]["installed"]["warning"]), (KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.11"], L.GPU_UNSEEN))
        rec = json.loads((W["root"] / "llama" / "runtime.json").read_text(encoding="utf-8"))           # the file itself also holds source text (the install was sent in English)
        self.assertEqual((rec["why"], rec["warning"], "_msgs" in rec), (KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.12"], L.GPU_UNSEEN, False))
        self.assertEqual(next(m for m in ov["en"]["models"] if m["id"] == "qwen3-14b")["note"], "Default local LLM on the measured PC (RTX 4090)")
        W["hw_now"] = {**W["hw"], "arch": "riscv64"}                        # a PC without a build — the build reason is the sentence of the error
        riscv = {lg: _get("/api/llm/local", lg)[1] for lg in (None, "en")}
        self.assertEqual((riscv[None]["runtime"]["variant_why"], riscv["en"]["runtime"]["variant_why"]),
                         (KO["Routes.test_a_full_install_reads_in_the_request_language_and_its_records_stay_korean.13"], "The list has no official build for this platform (linux/riscv64)."))
        self.assert_translated(riscv[None], riscv["en"], "overview riscv en")

    def test_cancel_and_busy_answers(self):
        ko, en = self.by_language("/api/device/job/cancel", "cancel without a job", "POST", {"command_id": "x"})     # in the request language even for an ID without a record
        self.assertEqual((ko["error"], en["error"]), (KO["Routes.test_cancel_and_busy_answers.1"], "No device job is in progress."))
        ko, en = self.by_language("/api/device/job/cancel", "body not an object", "POST", [1])
        self.assertEqual((ko["error"], en["error"]), (KO["Routes.test_cancel_and_busy_answers.2"], "The body must be a JSON object."))
        _reset(runtime=False, models=False)
        W["apply_block"] = {"reached": threading.Event(), "release": threading.Event()}
        self.assertEqual(_post("/api/llm/local/install", _body(model="qwen3-4b", check=False, command_id="t-commit"), "en")[0], 202)
        self.assertTrue(W["apply_block"]["reached"].wait(10))
        try:
            other = {lg: _post("/api/device/job/cancel", {"command_id": "someone-else"}, lg)[1]["error"] for lg in (None, "en")}
            self.assertEqual(other, {None: KO["Routes.test_cancel_and_busy_answers.3"],
                                     "en": "The running job's command is t-commit. Cancelling another command is not accepted."})
            W["server"]._cmd_begin("deploy", {"command_id": "t-deploy-rec", "layer": "detector"})     # a cancel the deploy panel sent with its own command ID — that panel also sends the app language
            self.assertEqual({lg: _post("/api/device/job/cancel", {"command_id": "t-deploy-rec"}, lg)[1]["error"] for lg in ("ko-KR,en,*", "en-US,*")},
                             {"ko-KR,en,*": KO["Routes.test_cancel_and_busy_answers.4"],
                              "en-US,*": "The running job's command is t-commit. Cancelling another command is not accepted."})
            commit = {lg: _post("/api/device/job/cancel", {"command_id": "t-commit"}, lg)[1]["error"] for lg in (None, "en")}
            self.assertEqual(commit, {None: KO["Routes.test_cancel_and_busy_answers.5"],
                                      "en": "The job has entered the record stage, so it cannot be cancelled. Wait for it to finish, then roll back with restore_layer."})
            busy = {lg: _post("/api/llm/local/install", _body(model="qwen3-8b", command_id=f"t-busy-{lg}"), lg) for lg in (None, "en")}
            self.assertEqual((busy[None][0], busy[None][1]["error"], busy["en"][1]["error"]),
                             (409, KO["Routes.test_cancel_and_busy_answers.6"], "Another job is running (Local LLM installation qwen3-4b)"))
            self.assertEqual(_get("/api/device/command/t-busy-None", "en")[1]["error"], "Another job is running (Local LLM installation qwen3-4b)")   # the record in the source text · the lookup in that language
            self.assertEqual(_get("/api/device/command/t-busy-en")[1]["error"], KO["Routes.test_cancel_and_busy_answers.7"])
            rm = {lg: _post("/api/llm/local/remove", {"model": "qwen3-4b"}, lg)[1]["error"] for lg in (None, "en")}
            self.assertEqual(rm, {None: KO["Routes.test_cancel_and_busy_answers.8"], "en": "A local LLM installation is in progress. Remove the model after it finishes."})
        finally:
            W["apply_block"]["release"].set()
            self.assertTrue(_wait())
        blk = threading.Event()
        self.assertTrue(W["server"]._start_job("deploy", KO["Routes.test_cancel_and_busy_answers.9"], lambda: blk.wait(10) and {"ok": True}, cmd_id=None))
        try:
            for lg in (None, "en"):                                    # a title without an ID (deploy) — the Korean title is not put into an English template (original text as is)
                self.assertEqual(_post("/api/llm/local/install", _body(model="qwen3-8b", command_id=f"t-dbusy-{lg}"), lg)[1]["error"], KO["Routes.test_cancel_and_busy_answers.10"])
            self.assertEqual(_get("/api/device/job", "en")[1]["job"]["title"], KO["Routes.test_cancel_and_busy_answers.11"])
        finally:
            blk.set()
            self.assertTrue(_wait())

    def test_job_shape_is_the_old_one_and_hidden_boxes_never_leave(self):
        s = W["server"]
        st, idle, _ = _get("/api/device/job")
        self.assertIn(list(idle["job"]), (HEAD_IDLE_KEYS, HEAD_JOB_KEYS))
        self.assertFalse(any(k.startswith("_") for k in s._job_public()))
        self.assertIn("_msgs", s.JOB)
        self.assertIn("_line_msgs", s.JOB)
        for lg in LANGS:
            for path in ("/api/device/job", "/api/llm/local", "/api/device/command/t-full", "/api/tasks", "/api/health"):
                r = W["client"].get(path, headers={"Accept-Language": lg} if lg else {})
                self.assertNotIn("_msgs", r.text, (path, lg))
                self.assertNotIn("_line_msgs", r.text, (path, lg))
        self.assertEqual(len(s.JOB["_line_msgs"]), len(s.JOB["lines"]))

    def test_korean_notes_replays_and_frames_are_the_old_text(self):
        """On the Korean side (no header · ko · the Qt form ko-KR) the 202 notice · resend while processing · cancel accepted · record cleanup · empty abort · cancel at the recording stage on a remote device — the original text as is"""
        s = W["server"]
        for lg, cid in ((None, "t-ko-none"), ("ko", "t-ko-ko"), ("ko-KR,en,*", "t-ko-qt")):
            b, h = _install(_body(model="qwen3-4b", apply=False, check=False, command_id=cid), lg)
            self.assertEqual((b["note"], b["job"]["title"], h["content-language"]),
                             (KO_ACCEPTED.format(result=f"GET /api/device/command/{cid}"), KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.1"], "ko"), lg)
        b, _ = _install(_body(model="qwen3-4b", apply=False, check=False), None)       # an untracked install (no command_id)
        self.assertEqual(b["note"], KO_ACCEPTED.format(result="GET /api/device/job"))
        b, _ = _install(_body(model="qwen3-4b", apply=False, check=False), "en")
        self.assertEqual(b["note"], "The download takes long, so the request was only accepted. See the progress in job.progress of GET /api/device/job and the result in "
                                    "GET /api/device/job. " + EN_NOTE)
        # resending the same command while it is being processed · a header-less cancel (accepted)
        q14 = _model("qwen3-14b")
        _reset(runtime=False, models=True)
        gate = {"reached": threading.Event(), "release": threading.Event()}
        W["gate"], W["behave"][q14["parts"][0]["name"]] = gate, ["gate"]
        self.assertEqual(_post("/api/llm/local/install", _body(model="qwen3-14b", command_id="t-replay"), "en")[0], 202)
        try:
            self.assertTrue(gate["reached"].wait(10))
            again = {lg: _post("/api/llm/local/install", _body(model="qwen3-14b", command_id="t-replay"), lg) for lg in (None, "ko", "en")}
            for lg in (None, "ko"):
                self.assertEqual((again[lg][0], again[lg][1]["state"], again[lg][1]["note"]), (202, "in_progress", KO_REPLAY.format(cid="t-replay")), lg)
            self.assertEqual((again["en"][0], again["en"][1]["note"]),
                             (202, "The same command is in progress. Do not send it again; check the result with GET /api/device/command/t-replay. " + EN_NOTE))
            ok = _post("/api/device/job/cancel", {"command_id": "t-replay"})
            self.assertEqual((ok[0], ok[1]["note"], ok[2]["content-language"]), (200, KO_CANCEL_OK, "ko"))
        finally:
            gate["release"].set(); W["gate"] = None
            self.assertTrue(_wait())
        # record cleanup (aborted before processing finished) — local LLM records in the request language, other kinds stay in Korean
        s._cmd_begin("local_llm_remove", {"command_id": "t-stray-l", "model": "x"}); s._cmd_close_stray("t-stray-l")
        s._cmd_begin("restore_layer", {"command_id": "t-stray-r", "name": "x"}); s._cmd_close_stray("t-stray-r")
        self.assertEqual({lg: _get("/api/device/command/t-stray-l", lg)[1]["error"] for lg in (None, "en")},
                         {None: KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.2"], "en": "Processing stopped before it finished."})
        ko, en = self.by_language("/api/device/command/t-stray-r", "stray restore_layer")                       # the templates with message ids of other kinds of records are in the request language too
        self.assertEqual((ko["error"], ko["note"], en["error"], en["note"]), (KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.3"], KO_NOTE, "Processing stopped before it finished.", EN_NOTE))
        # an empty SystemExit ('aborted' in Korean) of a local LLM job · an error whose sentence differs from its text (that error stays as text)

        class WithMsgDiff(Exception):
            def __init__(self):
                super().__init__(KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.WithMsgDiff.__init__.1"])
                self.msg = i18n.Msg("device_job.aborted")

        class ExitMsgDiff(SystemExit):                                   # the rejection (SystemExit) branch has the same guard
            def __init__(self):
                super().__init__(KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.ExitMsgDiff.__init__.1"])
                self.msg = i18n.Msg("device_job.aborted")
        for cid, exc in (("t-lexit", SystemExit()), ("t-ldiff", WithMsgDiff()), ("t-lexit2", ExitMsgDiff())):
            s._cmd_begin("local_llm_install", {"command_id": cid, "model": "x"})

            def boom(exc=exc):
                raise exc
            self.assertTrue(s._start_job("local_llm", KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.4"], boom, cmd_id=cid))
            self.assertTrue(_wait())
            job = {lg: _get("/api/device/job", lg)[1] for lg in (None, "en")}
            rec = {lg: _get(f"/api/device/command/{cid}", lg)[1] for lg in (None, "en")}
            if cid == "t-lexit":
                self.assertEqual((job[None]["job"]["error"], job[None]["lines"][-1]["msg"], rec[None]["error"], rec[None]["state"]), (KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.5"], KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.6"], KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.7"], "rejected"))
                self.assertEqual((job["en"]["job"]["error"], job["en"]["lines"][-1]["msg"], rec["en"]["error"]), ("Stopped", "Job failed: Stopped", "Stopped"))
            elif cid == "t-ldiff":
                ko = (KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.8"], KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.9"], KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.10"])
                for lg in (None, "en"):
                    self.assertEqual((job[lg]["job"]["error"], job[lg]["lines"][-1]["msg"], rec[lg]["error"]), ko, lg)
            else:
                for lg in (None, "en"):
                    self.assertEqual((job[lg]["job"]["error"], job[lg]["lines"][-1]["msg"], rec[lg]["error"], rec[lg]["state"]),
                                     (KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.11"], KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.12"], KO["Routes.test_korean_notes_replays_and_frames_are_the_old_text.13"], "rejected"), lg)
        # remote device mode — cancel after the model was downloaded (at the recording stage before applying)
        hold = {"reached": threading.Event(), "release": threading.Event()}
        real_im = W["restore_llm"]["install_model"]

        def slow(*a, **k):
            r = real_im(*a, **k)
            hold["reached"].set(); hold["release"].wait(10)
            return r
        s.orch.is_local, L.install_model = (lambda h: False), slow
        try:
            self.assertEqual(_post("/api/llm/local/install", {"model": "qwen3-4b", "command_id": "t-remote", "expected_server_instance_id": W["sid"],
                                                              "expected_target": "remote_device"}, "en")[0], 202)
            self.assertTrue(hold["reached"].wait(10))
            self.assertEqual(_post("/api/device/job/cancel", {"command_id": "t-remote"}, "en")[0], 200)
        finally:
            hold["release"].set()
            self.assertTrue(_wait())
            s.orch.is_local, L.install_model = (lambda h: True), real_im
        r = {lg: _get("/api/device/command/t-remote", lg)[1] for lg in (None, "en")}
        self.assertEqual((r[None]["state"], r[None]["error"], r[None]["partial"]["note"]), KO_RECEIPT["remote_commit"])
        self.assertEqual((r["en"]["error"], r["en"]["partial"]["note"]), ("Cancelled before the record stage", "The model was downloaded and kept; the settings were not changed."))
        self.assert_translated(r[None], r["en"], "remote commit")

    def test_other_kinds_follow_the_request_language_on_the_shared_routes(self):
        """The shared job fields · cancel · command lookup give the templates with message ids in the request language for jobs that are not local LLM jobs (deploy kind) too — the app sends the app language.
        The Korean side keeps the original text; text left without an ID (titles · exception text · notes of the deploy code) is the source text in every language."""
        import fetch_deploy as fd

        def ok():
            print(KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.ok.1"])
            return {"ok": True}

        def cancelled():
            raise fd.DeployCancelled("build", {"note": KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.cancelled.1"]})

        def stopped():
            raise SystemExit()

        def failed():
            raise RuntimeError(KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.failed.1"])
        ko_want = {"g-ok": (None, KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.1"], "done", None), "g-cancel": (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.2"], KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.3"], "cancelled", KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.4"]),
                   "g-exit": (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.5"], KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.6"], "rejected", KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.7"]),
                   "g-fail": (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.8"], KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.9"], "failed", KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.10"])}
        en_want = {"g-ok": (None, "Job finished successfully", "done", None),
                   "g-cancel": ("Cancelled before the build stage", "Job failed: Cancelled before the build stage", "cancelled", "Cancelled before the build stage"),
                   "g-exit": ("Stopped", "Job failed: Stopped", "rejected", "Stopped"),
                   "g-fail": (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.11"], KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.12"], "failed", KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.13"])}   # error text without an ID — the Korean template as is
        for cid, target in (("g-ok", ok), ("g-cancel", cancelled), ("g-exit", stopped), ("g-fail", failed)):
            _deploy_job(cid, target)
            self.assertTrue(_wait())
            jko, jen = self.by_language("/api/device/job", cid)
            rko, ren = self.by_language(f"/api/device/command/{cid}", cid)
            self.assertEqual((jko["job"]["error"], jko["lines"][-1]["msg"], rko["state"], rko.get("error"), rko["note"]), ko_want[cid] + (KO_NOTE,), cid)
            self.assertEqual((jen["job"]["error"], jen["lines"][-1]["msg"], ren["state"], ren.get("error"), ren["note"]), en_want[cid] + (EN_NOTE,), cid)
            self.assertEqual((jko["job"]["title"], jen["job"]["title"]), (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.14"],) * 2)          # a title without an ID — source text
        self.assertEqual(self.by_language("/api/device/command/g-cancel", "partial note")[1]["partial"]["note"], KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.15"])   # a note of the deploy code — source text
        ko, en = self.by_language("/api/device/job/cancel", "cancel without a job (deploy record)", "POST", {"command_id": "g-ok"})
        self.assertEqual((ko["error"], en["error"]), (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.16"], "No device job is in progress."))
        blk = {"reached": threading.Event(), "release": threading.Event()}

        def commit():
            W["server"]._job_cancel_check("commit")
            blk["reached"].set(); blk["release"].wait(10)
            return {"ok": True}
        _deploy_job("g-commit", commit)
        try:
            self.assertTrue(blk["reached"].wait(10))
            ko, en = self.by_language("/api/device/job/cancel", "commit", "POST", {"command_id": "g-commit"})
            self.assertEqual((ko["error"], en["error"]), (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.17"],
                                                          "The job has entered the record stage, so it cannot be cancelled. Wait for it to finish, then roll back with restore_layer."))
            ko, en = self.by_language("/api/device/job/cancel", "other", "POST", {"command_id": "someone"})
            self.assertEqual((ko["error"], en["error"]), (KO["Routes.test_other_kinds_follow_the_request_language_on_the_shared_routes.18"],
                                                          "The running job's command is g-commit. Cancelling another command is not accepted."))
        finally:
            blk["release"].set()
            self.assertTrue(_wait())
        blk = {"reached": threading.Event(), "release": threading.Event()}

        def waits():
            blk["reached"].set(); blk["release"].wait(10)
            return {"ok": True}
        _deploy_job("g-wait", waits)
        try:
            self.assertTrue(blk["reached"].wait(10))
            ko, en = self.by_language("/api/device/job/cancel", "accepted", "POST", {"command_id": "g-wait"})
            self.assertEqual((ko["note"], en["note"]), (KO_CANCEL_OK, "The job is cancelled at the next stage boundary (after the build if a build is running). "
                                                        "GET /api/device/command/{command_id} reports the result as cancelled. Partial outputs (downloaded files and engines) remain."))
        finally:
            blk["release"].set()
            self.assertTrue(_wait())

    def test_rejected_failed_and_cancelled_jobs_answer_in_the_request_language(self):
        _install(_body(model="qwen3-4b", apply=False, command_id="t-rej-prep"))     # put the runtime in place first (the disk requirement differs with or without the runtime — the expected text assumes the runtime is present)
        _reset(runtime=False, models=True)
        q8, mi8, g12 = _model("qwen3-8b"), _model("ministral-3-8b"), _model("gemma-4-12b")
        scenes = {"too_big": ({"gpus": [{"vendor": "nvidia", "name": "GPU-6", "vram_mb": 6000, "used_mb": 0}], "ram_mb": 8000}, {}, "qwen3-14b"),
                  "disk": ({"disk_free_mb": 100}, {}, "qwen3-4b"),
                  "no_fit": ({"gpus": [], "driver_cuda": None, "ram_mb": 2000}, {}, "auto"),
                  "gated": ({}, {q8["parts"][0]["name"]: ["403"]}, "qwen3-8b"),
                  "network": ({}, {q8["parts"][0]["name"]: ["500"] * 3}, "qwen3-8b"),
                  "incomplete": ({}, {mi8["parts"][0]["name"]: ["short"] * 3}, "ministral-3-8b"),
                  "checksum": ({}, {g12["parts"][0]["name"]: ["wrong"]}, "gemma-4-12b")}
        for name, (hw, behave, mid) in scenes.items():
            W["hw_now"] = {**W["hw"], **hw}; W["behave"].clear(); W["behave"].update(copy.deepcopy(behave))
            _install(_body(model=mid, command_id=f"t-{name}"), "en")
            state, err, note = KO_RECEIPT[name]
            r = {lg: _get(f"/api/device/command/t-{name}", lg)[1] for lg in LANGS}
            self.assertEqual((r[None]["state"], r[None]["error"], r[None] == r["ko"]), (state, err, True), name)
            self.assert_translated(r[None], r["en"], name)
            job = {lg: _get("/api/device/job", lg)[1] for lg in (None, "en")}
            self.assertEqual(job[None]["lines"][-1]["msg"], f"{KO['Routes.test_rejected_failed_and_cancelled_jobs_answer_in_the_request_language.1']}{job[None]['job']['error']}", name)
            self.assert_translated(job[None], job["en"], name + " job")
            self.assertEqual(json.loads([x for x in W["oplog"] if '"device_job_done"' in x][0])["error"], job[None]["job"]["error"], name)   # the operation log is in the source text
        self.assertEqual(_get("/api/device/command/t-network", "en")[1]["error"], "_LocalLLMJobFailed: network: Download failed: HTTP 500")
        self.assertEqual(_get("/api/device/command/t-too_big", "en")[1]["error"],
                         "Qwen3 14B: Hard to run on this PC (not enough memory). Needs about 10050MB of GPU memory / about 10889MB of RAM.")
        W["hw_now"] = {**W["hw"], "arch": "riscv64"}; W["behave"].clear()
        _reset(runtime=True, models=False)
        _install(_body(model="qwen3-8b", command_id="t-platform"), "en")
        r = {lg: _get("/api/device/command/t-platform", lg)[1] for lg in (None, "en")}
        self.assertEqual((r[None]["error"], r["en"]["error"]), (KO_RECEIPT["platform"][1], "The list has no official build for this platform (linux/riscv64). (unsupported_platform)"))
        # cancel — during the download (the partial part) · at a stage boundary (nothing)
        W["hw_now"] = dict(W["hw"])
        q14 = _model("qwen3-14b")
        gate = {"reached": threading.Event(), "release": threading.Event()}
        W["gate"], W["behave"][q14["parts"][0]["name"]] = gate, ["gate"]
        self.assertEqual(_post("/api/llm/local/install", _body(model="qwen3-14b", command_id="t-cmid"), "en")[0], 202)
        try:
            self.assertTrue(gate["reached"].wait(10))
            running = {lg: _get("/api/device/job", lg)[1] for lg in (None, "en")}
            self.assertEqual((running[None]["job"]["progress"]["label"], running["en"]["job"]["progress"]["label"]), (KO["Routes.test_rejected_failed_and_cancelled_jobs_answer_in_the_request_language.2"], "Model Qwen3 14B"))
            self.assertEqual(_post("/api/device/job/cancel", {"command_id": "t-cmid"}, "en")[1]["note"],
                             "The job is cancelled at the next stage boundary (after the build if a build is running). GET /api/device/command/{command_id} reports the result as cancelled. "
                             "Partial outputs (downloaded files and engines) remain.")
        finally:
            gate["release"].set(); W["gate"] = None
            self.assertTrue(_wait())
        hold = {"reached": threading.Event(), "release": threading.Event()}
        real_rf = W["restore_llm"]["runtime_for"]

        def slow(cat, m=None):
            hold["reached"].set(); hold["release"].wait(10)
            return real_rf(cat, m)
        L.runtime_for = slow
        try:
            self.assertEqual(_post("/api/llm/local/install", _body(model="qwen3-4b", command_id="t-cbound"), "en")[0], 202)
            self.assertTrue(hold["reached"].wait(10))
            self.assertEqual(_post("/api/device/job/cancel", {"command_id": "t-cbound"}, "ja")[0], 200)
        finally:
            hold["release"].set()
            self.assertTrue(_wait())
            L.runtime_for = real_rf
        for name, cid in (("cancel_mid", "t-cmid"), ("cancel_boundary", "t-cbound")):
            r = {lg: _get(f"/api/device/command/{cid}", lg)[1] for lg in (None, "en")}
            self.assertEqual((r[None]["state"], r[None]["error"], r[None]["partial"]["note"]), KO_RECEIPT[name], name)
            self.assert_translated(r[None], r["en"], name)
            self.assertEqual(r["en"]["error"], "Cancelled before the download stage")
        self.assertEqual(_get("/api/device/command/t-cbound", "en")[1]["partial"]["note"], "Nothing was changed.")
        self.assertEqual(_get("/api/device/job")[1]["job"]["error"], KO["Routes.test_rejected_failed_and_cancelled_jobs_answer_in_the_request_language.3"])
        self.assertEqual(_get("/api/device/job", "en")[1]["job"]["error"], "Cancelled before the download stage")

    def test_remove_and_immediate_answers(self):
        s = W["server"]
        _reset()
        q4 = _model("qwen3-4b")
        _install(_body(model="qwen3-4b", apply=False, command_id="t-rm-prep"), "en")
        cases = {"body": ("/api/llm/local/remove", {"x": 1}, 400, KO["Routes.test_remove_and_immediate_answers.1"], "The body must be {model: <id>}"),
                 "unknown": ("/api/llm/local/remove", {"model": "no-such", "command_id": "t-rm-unknown"}, 404, KO["Routes.test_remove_and_immediate_answers.2"], "Model not in the list: no-such"),
                 "mismatch": ("/api/llm/local/remove", {"model": "qwen3-4b", "expected_server_instance_id": "srv_other"}, 409,
                              KO["Routes.test_remove_and_immediate_answers.3"], "This is not the server the app checked. Check the connection again."),
                 "target": ("/api/llm/local/install", {"model": "qwen3-4b", "expected_target": "remote_device", "command_id": "t-tgt"}, 409,
                            KO["Routes.test_remove_and_immediate_answers.4"],
                            "The target differs from when it was checked (checked remote_device · now pc_local). Read the list again."),
                 "install_body": ("/api/llm/local/install", [1], 400, KO["Routes.test_remove_and_immediate_answers.5"], "The body must be a JSON object."),
                 "install_unknown": ("/api/llm/local/install", {"model": 7}, 400, KO["Routes.test_remove_and_immediate_answers.6"], "Model not in the list: 7")}
        for name, (path, body, status, ko, en) in cases.items():
            got = {}
            for lg in (None, "en"):
                body_lg = {**body, "command_id": f"{body['command_id']}-{lg}"} if isinstance(body, dict) and body.get("command_id") else body
                got[lg] = _post(path, body_lg, lg)
            self.assertEqual((got[None][0], got[None][1]["error"], got["en"][0], got["en"][1]["error"]), (status, ko, status, en), name)
            self.assertEqual((got[None][2]["content-language"], got["en"][2]["content-language"]), ("ko", "en"), name)
        self.assertEqual(_post("/api/llm/local/install", {"model": "no-such"}, "en")[1]["how"], "models[].id in GET /api/llm/local")
        ko, en = self.by_language("/api/device/command/no-such-cmd", "unknown command")
        self.assertEqual((ko["error"], ko["note"], en["error"], en["note"]),
                         (KO["Routes.test_remove_and_immediate_answers.7"], KO_NOTE, "No command record with this id: no-such-cmd", EN_NOTE))
        self.assertEqual(_get("/api/device/command/t-rm-unknown-None", "en")[1]["error"], "Model not in the list: no-such")      # a rejection recorded in Korean — an English lookup gets English
        self.assertEqual(_post("/api/llm/local/remove", {"model": "no-such", "command_id": "t-rm-unknown-en"})[1]["error"], KO["Routes.test_remove_and_immediate_answers.8"])   # resending (Korean)
        act, vis = s._local_llm_active_path, s._vision_active_paths
        try:
            s._local_llm_active_path = lambda: str(L.model_path(q4))
            self.assertEqual({lg: _post("/api/llm/local/remove", {"model": "qwen3-4b"}, lg)[1]["error"] for lg in (None, "en")},
                             {None: KO["Routes.test_remove_and_immediate_answers.9"],
                              "en": "Not removed because the model is in use: Qwen3 4B. Switch to another model first, then remove it."})
            s._local_llm_active_path = act
            s._vision_active_paths = lambda: {str(L.model_path(q4))}
            self.assertEqual({lg: _post("/api/llm/local/remove", {"model": "qwen3-4b"}, lg)[1]["error"] for lg in (None, "en")},
                             {None: KO["Routes.test_remove_and_immediate_answers.10"],
                              "en": "Not removed because image checking (this PC's vision model) is using it: Qwen3 4B. Remove it again after the check finishes."})
        finally:
            s._local_llm_active_path, s._vision_active_paths = act, vis
        (W["root"] / "hf_cache_copy.gguf").unlink(missing_ok=True)
        os.link(L.model_path(q4), W["root"] / "hf_cache_copy.gguf")   # the same file exists elsewhere too — that much space is not freed (notice)
        del W["oplog"][:]
        st, b, _ = _post("/api/llm/local/remove", {"model": "qwen3-4b", "command_id": "t-rm-linked"}, "en")
        self.assertEqual((st, b["note"]), (200, "The same file remains elsewhere (such as the HF cache), so that much disk space was not freed."))
        logged = [json.loads(x) for x in W["oplog"] if '"local_llm_remove"' in x]
        self.assertEqual([x["note"] for x in logged], [KO["Routes.test_remove_and_immediate_answers.11"]])   # the operation log is in the source text
        self.assertEqual(_get("/api/device/command/t-rm-linked")[1]["state"], "done")
        s.CFG.no_edge = True
        try:
            got = {lg: _post("/api/llm/local/install", {"model": "auto"}, lg)[1]["error"] for lg in (None, "en")}
            self.assertEqual(got, {None: KO["Routes.test_remove_and_immediate_answers.12"],
                                   "en": "Installing a local LLM is not supported in sample mode (--no-edge). It changes the real device and registry."})
            self.assertEqual(_post("/api/llm/local/remove", {"model": "qwen3-4b"})[1]["error"],
                             KO["Routes.test_remove_and_immediate_answers.13"])
        finally:
            s.CFG.no_edge = False

    def test_the_job_thread_never_takes_the_request_language(self):
        """The job thread runs in an empty context — even with threads that inherit the context (as in the free-threaded 3.14 build), the prompt of the interpretation check does not switch to the language of an English request"""
        s = W["server"]

        class Inheriting(threading.Thread):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self._ctx = contextvars.copy_context()                  # the context of the creator (a request negotiated to English)

            def run(self):
                self._ctx.run(super().run)
        real = s.threading
        ns = {k: getattr(real, k) for k in dir(real) if not k.startswith("__")}
        ns["Thread"] = Inheriting
        _reset(runtime=False, models=False)
        del W["thread_langs"][:]
        s.threading = types.SimpleNamespace(**ns)
        try:
            _install(_body(model="qwen3-4b", command_id="t-thread"), "en")
        finally:
            s.threading = real
        self.assertEqual(W["thread_langs"], ["ko"])


if __name__ == "__main__":
    unittest.main()
