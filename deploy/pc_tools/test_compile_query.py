#!/usr/bin/env python3
"""Tests for the query-compile omission check — if the LLM drops a condition that is in the request (domain request_keywords), it asks back once,
and if it is still missing, it does not fail but records it in coverage_warnings.

  ~/.efantas/venv/bin/python -m unittest deploy/pc_tools/test_compile_query.py -v     (from the repository root)

The LLM is not called (fake responses). The ops log is redirected to a temp folder.
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ["EFANTAS_HOME"] = tempfile.mkdtemp(prefix="cq_test_")    # do not write the ops log to the real root (oplog reads this at import)
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "jetson_active"))

import compile_query as cq  # noqa: E402

BACKEND = (KO["<module>.1"], "http://127.0.0.1:9/v1/chat/completions", None, "fake")


def spec(tt, groups, ref=None):
    return json.dumps({"query_id": "q_test", "description": KO["spec.1"], "target_type": tt, "groups": [{"name": n, "target": t} for n, t in groups],
                       "reference_only": ref or [], "note": ""}, ensure_ascii=False)


class Coverage(unittest.TestCase):
    def setUp(self):
        self.answers, self.calls = [], []
        self._orig = cq._call

        def fake(backend, messages, *a, **k):
            self.calls.append(messages)
            return self.answers.pop(0)
        cq._call = fake

    def tearDown(self):
        cq._call = self._orig

    def test_gap_found_only_for_target_groups(self):
        s = json.loads(spec("person", [("eyewear", "wearing glasses")]))
        self.assertEqual(cq.coverage_gaps(KO["Coverage.test_gap_found_only_for_target_groups.1"], s), [{"keyword": KO["Coverage.test_gap_found_only_for_target_groups.2"], "group": "gender"}])
        self.assertEqual(cq.coverage_gaps(KO["Coverage.test_gap_found_only_for_target_groups.3"], s), [])        # truck belongs to the vehicle group — not checked in a person query
        s2 = json.loads(spec("person", [("eyewear", "wearing glasses")], ref=[KO["Coverage.test_gap_found_only_for_target_groups.4"]]))
        self.assertEqual(cq.coverage_gaps(KO["Coverage.test_gap_found_only_for_target_groups.5"], s2), [])          # if acknowledged as not judgeable (reference_only), it is not an omission

    def test_one_retry_then_fixed(self):
        self.answers = [spec("person", [("eyewear", "wearing glasses")]), spec("person", [("eyewear", "wearing glasses"), ("gender", "woman")])]
        full = cq.compile_request(KO["Coverage.test_one_retry_then_fixed.1"], verbose=False, backend=BACKEND)
        self.assertEqual(len(self.calls), 2)
        self.assertIn(KO["Coverage.test_one_retry_then_fixed.2"], self.calls[1][-1]["content"])
        self.assertNotIn("coverage_warnings", full)
        self.assertEqual({g["name"]: g["target"] for g in full["groups"] if g.get("target")}["gender"], "woman")

    def test_persistent_gap_is_a_warning_not_a_failure(self):
        self.answers = [spec("vehicle", []), spec("vehicle", [])]
        full = cq.compile_request(KO["Coverage.test_persistent_gap_is_a_warning_not_a_failure.1"], verbose=False, backend=BACKEND)
        self.assertEqual(len(self.calls), 2)                                     # asks back only once
        self.assertEqual(full["coverage_warnings"], [{"keyword": KO["Coverage.test_persistent_gap_is_a_warning_not_a_failure.2"], "group": "taxi"}])

    def test_no_keywords_no_retry(self):
        self.answers = [spec("person", [("top_color", "black")])]
        full = cq.compile_request(KO["Coverage.test_no_keywords_no_retry.1"], verbose=False, backend=BACKEND)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("coverage_warnings", full)

    def test_logs_stay_out_of_real_root(self):
        import oplog
        self.assertTrue(str(oplog.LOG_DIR).startswith(os.environ["EFANTAS_HOME"]))


class UnreachableLlmHasACode(unittest.TestCase):
    """When the LLM cannot be reached, the command line ends with that message as before, and the server (old interpretation path /api/search/preview) also emits the stable code llm_unreachable
    — so the app does not match the Korean sentence 'cannot connect to the LLM backend'. The connection is made to fail artificially (nothing goes out)."""

    def test_the_failure_is_still_a_system_exit_with_the_same_message_and_carries_the_code(self):
        import requests
        orig = cq._call

        def down(*a, **k):
            raise requests.ConnectionError("refused")
        cq._call = down
        try:
            with self.assertRaises(SystemExit) as cm:
                cq.compile_request(KO["UnreachableLlmHasACode.test_the_failure_is_still_a_system_exit_with_the_same_message_and_carries_the_code.1"], verbose=False, backend=BACKEND)
        finally:
            cq._call = orig
        self.assertIsInstance(cm.exception, cq.LlmUnreachable)
        self.assertEqual(cm.exception.reason_code, "llm_unreachable")
        self.assertTrue(str(cm.exception).startswith(KO["UnreachableLlmHasACode.test_the_failure_is_still_a_system_exit_with_the_same_message_and_carries_the_code.2"]), str(cm.exception))
        self.assertIsInstance(cm.exception.code, str)                                       # the command line's final message (in the exit code slot) is the same as before


if __name__ == "__main__":
    unittest.main(verbosity=2)
