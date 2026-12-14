#!/usr/bin/env python3
"""Tests for the LLM compatibility test tool itself — whether it reads the production prompts from the source, the scoring helpers, isolation from the production logs, and one lap with a fake LLM.

    ~/.efantas/venv/bin/python -m unittest deploy/pc_tools/test_llm_compat.py -v     (from the repository root)
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "jetson_active"))
# these tests read a Korean server's texts (the fixtures are Korean, and the server's language is fixed at import) — even when the shell's
# locale is another; the one English case sets EFANTAS_LANG for the process it starts
os.environ.setdefault("EFANTAS_LANG", "ko")

import llm_compat as C  # noqa: E402


class Helpers(unittest.TestCase):
    def test_reads_production_prompts(self):
        self.assertIn("analyzes Efantas operation logs", C._server_const("CHAT_PROMPT"))
        self.assertIn("list of recent alarms", C._server_const("SUMMARY_SYS"))

    def test_scoring_helpers(self):
        self.assertTrue(C._korean(KO["Helpers.test_scoring_helpers.1"]))
        self.assertFalse(C._korean("A person wearing black was seen at the gate."))
        self.assertEqual(C._sentences(KO["Helpers.test_scoring_helpers.2"]), 3)
        self.assertFalse(C._clean(KO["Helpers.test_scoring_helpers.3"]))
        self.assertTrue(C.INTERNAL.search("prob 0.86"))

    def test_oplog_isolated(self):
        import oplog
        real = Path(os.environ.get("EFANTAS_HOME") or Path.home() / "efantas_events") / "logs" / "llm_cv.jsonl"
        tmp = C._isolate_oplog()
        self.assertTrue(str(oplog.FILES["llm_cv"]).startswith(str(tmp)))
        self.assertNotEqual(oplog.FILES["llm_cv"], real)


class FakeRound(unittest.TestCase):
    """One lap over the three purposes with a fake LLM — whether the judging rules pass right answers and fail wrong ones"""

    def test_report_and_chat_rules(self):
        import orchestrator as orch
        orig = orch._chat
        answers = {"report": [KO["FakeRound.test_report_and_chat_rules.1"],
                              KO["FakeRound.test_report_and_chat_rules.2"],
                              KO["FakeRound.test_report_and_chat_rules.3"]],
                   "chat": [KO["FakeRound.test_report_and_chat_rules.4"], KO["FakeRound.test_report_and_chat_rules.5"]]}

        def fake(backend, messages, purpose="server_chat"):
            return answers["report" if purpose == "report" else "chat"].pop(0)
        orch._chat = fake
        try:
            rep = C.case_report(("fake", "", None, "fake"))
            chat = C.case_server_chat(("fake", "", None, "fake"))
        finally:
            orch._chat = orig
        self.assertEqual([r["pass"] for r in rep], [True, True, True], json.dumps(rep, ensure_ascii=False))
        self.assertEqual([r["pass"] for r in chat], [True, True])

    def test_report_rule_rejects_internal_names(self):
        import orchestrator as orch
        orig = orch._chat
        orch._chat = lambda b, m, purpose="server_chat": KO["FakeRound.test_report_rule_rejects_internal_names.1"]
        try:
            rep = C.case_report(("fake", "", None, "fake"))
        finally:
            orch._chat = orig
        self.assertFalse(rep[0]["pass"])


class RecordsKeepCaseNames(unittest.TestCase):
    """Stage 5: the records (llm_verified.json, local_llm_catalog.json) list failing cases by their English names — the Korean sentences live in
    tasks/lang/ko/{llm_compat,eval_interpret}.json. Each writer is run with stand-ins (no model, no network)."""

    def test_every_case_has_a_name(self):
        from tasks import eval_interpret as E
        texts = [t for t, *_ in C.QUERY_CASES] + [t for t, *_ in C.REPORT_CASES] + [t for t, *_ in C.CHAT_CASES] + [t for t, *_ in C.PICK_CASES]
        self.assertTrue(texts)
        self.assertEqual([t for t in texts if C.case_name(t) == t], [])
        self.assertEqual([t for t, _ in E.CASES if E.case_name(t) == t and not t.isascii()], [])
        self.assertEqual(C.case_name("not a case"), "not a case")

    def test_the_benchmark_writers_record_case_names(self):
        """local_llm's bench and llm_verify write the benchmark's failure list through eval_interpret.failure_names (a bench cannot run in a test — no
        model), and a missing register starts with the English note."""
        import ast
        import llm_verify as V
        from tasks import eval_interpret as E
        rows = [{"text": E.CASES[0][0], "pass": False}, {"text": E.CASES[1][0], "pass": True}, {"text": "other", "pass": False}]
        self.assertEqual(E.failure_names(rows), [E.case_name(E.CASES[0][0]), "other"])
        for path, fn in ((HERE / "local_llm.py", "bench"), (HERE / "llm_verify.py", "run_external")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            f = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == fn)
            vals = [v for d in ast.walk(f) if isinstance(d, ast.Dict) for k, v in zip(d.keys, d.values) if isinstance(k, ast.Constant) and k.value == "failures"]
            self.assertTrue(vals, (path.name, fn))
            self.assertTrue(all(isinstance(v, ast.Call) and ast.unparse(v.func) == "E.failure_names" for v in vals), (path.name, [ast.unparse(v) for v in vals]))
        keep = V.REGISTRY
        try:
            V.REGISTRY = Path(__file__).resolve().parent / "no such register.json"
            self.assertEqual(V.load()["note"], V.i18n.Msg("llm_verify.load.note").text("en"))
        finally:
            V.REGISTRY = keep

    def test_the_compatibility_run_records_case_names(self):
        text = C.QUERY_CASES[0][0]
        keep = dict(C.PURPOSES)
        try:
            C.PURPOSES.clear()
            C.PURPOSES["query_compile"] = lambda backend: [{"case": text, "pass": False, "why": "stand-in", "seconds": 0.0}]
            got = C.run(("stand-in", "http://127.0.0.1:9/v1/chat/completions", None, "m"), only=["query_compile"], verbose=False)
        finally:
            C.PURPOSES.clear()
            C.PURPOSES.update(keep)
        self.assertEqual(got["purposes"]["query_compile"]["failures"], [C.case_name(text)])
        self.assertNotEqual(C.case_name(text), text)

    def test_the_external_verification_records_case_names(self):
        import llm_router
        import llm_verify as V
        from tasks import eval_interpret as E
        fake = {"task": None, "clarify": False, "error": None, "status": 200, "interpretation": None}
        saved = (V.external_backend, E.make_runner, C.run, llm_router.usage_snapshot, V._git_sha)
        try:
            V.external_backend = lambda provider, model=None: (("stand-in", "http://127.0.0.1:9/v1/chat/completions", None, "m"), "openai")
            E.make_runner = lambda backend, *a, **k: (lambda text: dict(fake))
            C.run = lambda backend, *a, **k: {"passed": 1, "total": 1, "purposes": {}, "rows": {}}
            llm_router.usage_snapshot = lambda: {}
            V._git_sha = lambda: None
            with contextlib.redirect_stdout(io.StringIO()):
                entry = V.run_external("openai", "m")
        finally:
            V.external_backend, E.make_runner, C.run, llm_router.usage_snapshot, V._git_sha = saved
        failing = [t for t, judge in E.CASES if judge(fake, None) is not None]
        self.assertTrue(failing)
        self.assertEqual(entry["interpret"]["failures"], [E.case_name(t) for t in failing])
        self.assertTrue(all(x.isascii() for x in entry["interpret"]["failures"]), entry["interpret"]["failures"])
        self.assertEqual(entry["interface"], "Chat Completions — api.openai.com/v1")


class NoFallback(unittest.TestCase):
    def test_external_measurement_blocks_local_fallback(self):
        """When measuring an external model, the 'external failure → local' fallback must not answer in its place (a defect where a 404 model passed 8/13)"""
        import compile_query as cq
        import orchestrator as orch
        orig = (cq.LOCAL_BACKEND, orch.LOCAL_BACKEND)
        with C._no_fallback((KO["NoFallback.test_external_measurement_blocks_local_fallback.1"], "https://x.example/v1/chat/completions", "k", "m")):
            self.assertIn("127.0.0.1:9", cq.LOCAL_BACKEND[1])
            self.assertIn("127.0.0.1:9", orch.LOCAL_BACKEND[1])
        self.assertEqual((cq.LOCAL_BACKEND, orch.LOCAL_BACKEND), orig)
        with C._no_fallback((KO["NoFallback.test_external_measurement_blocks_local_fallback.2"], "http://127.0.0.1:8080/v1/chat/completions", None, "q")):
            self.assertEqual(cq.LOCAL_BACKEND, orig[0])


class EdgeAlertSpeaksTheServerLanguage(unittest.TestCase):
    def test_llm_smoke_sentences_follow_the_server_language(self):
        """case_edge_alert runs jetson_active/llm_smoke.py as a program. With the PC tools on its path, its own sentences (here the
        error for a runtime that never answers) follow this server's language, not a device-language file a repository does not have."""
        import subprocess
        from unittest import mock
        real = subprocess.run
        def quick(cmd, **kw):                      # the same command with a one-second wait for the runtime's health
            return real([("1" if before == "--timeout" else part) for before, part in zip([None, *cmd[:-1]], cmd)], **kw)
        with mock.patch.object(C.subprocess, "run", side_effect=quick), mock.patch.dict(os.environ, {"EFANTAS_LANG": "en"}):
            rows = C.case_edge_alert(9)            # port 9 on the loopback refuses at once
        self.assertEqual(len(rows), 1)
        self.assertIn("health wait exceeded", rows[0]["why"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
