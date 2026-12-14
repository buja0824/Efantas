#!/usr/bin/env python3
"""Tests for the tasks package — contract loading, three-valued logic, planning, readiness, service lifecycle.

  ~/.efantas/venv/bin/python -m unittest deploy/pc_tools/tasks/test_tasks.py -v     (from the repository root)

Tests that need a real detector run only when this PC's local runtime engine is present (otherwise they are skipped and the reason is recorded).
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE.parent))

import numpy as np  # noqa: E402

from tasks import blocks, contract, device, i18n, logic, planner  # noqa: E402
from tasks.service import ServiceError, TaskService  # noqa: E402

EXAMPLES = contract.CONTRACTS / "examples"
REF_IMG = HERE.parent / "assets" / "ref_street.jpg"
DET = device.detector()
HAS_ENGINE = bool(DET and DET["engine_exists"])


def people_task(task_id, input_id, concept="person"):
    return {"spec_version": "efantas.task/v0", "task_id": task_id, "request": KO["people_task.1"], "action": "count",
            "inputs": [{"input_id": input_id, "kind": "image"}], "roles": [{"role_id": "person", "concept": concept}], "conditions": [],
            "aggregate": {"kind": "count", "of": "person", "scope": "frame"},
            "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}, "constraints": {"execution": "local"}}


def plate_task(task_id, input_id, value, action="find"):
    t = {"spec_version": "efantas.task/v0", "task_id": task_id, "request": f"{KO['plate_task.1']}{value}{KO['plate_task.2']}", "action": action,
         "inputs": [{"input_id": input_id, "kind": "image"}],
         "roles": [{"role_id": "car", "concept": "vehicle"}, {"role_id": "plate", "concept": "license plate", "parent_role_id": "car"}],
         "conditions": [{"condition_id": "plate_has", "role_id": "plate", "kind": "text", "operator": "contains", "value": value}],
         "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "plate_has"}},
         "output": {"kind": "answer", "evidence": ["crop", "text"], "role_id": "car"}}
    if action == "count":
        t["aggregate"] = {"kind": "count", "of": "car", "scope": "frame"}
    return t


def wait_terminal(svc, run_id, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = svc.get_run(run_id)
        if r["state"] in ("succeeded", "failed", "cancelled", "interrupted"):
            return r
        time.sleep(0.2)
    raise AssertionError(f"run did not finish: {run_id}")


class ContractAndBlocks(unittest.TestCase):
    def test_registry_blocks_follow_contract(self):
        blocks.check_registry()
        self.assertEqual(set(blocks.BLOCKS), {"source.image", "detect", "objects.deduplicate", "aggregate.count", "output.answer",
                                              "detect.within", "ocr.text", "predicate.text", "match.parent", "objects.filter", "output.matches",
                                              "attribute.clip", "detect.open", "source.video", "track.video", "attribute.color", "select.track", "source.session", "detect.hf", "detect.example", "attribute.example", "identity.face",
                                              "source.session_frame", "detect.text", "attribute.phrase"})

    def test_contract_examples_validate(self):
        idx = json.loads((EXAMPLES / "index.json").read_text(encoding="utf-8"))
        for f in idx["fixtures"]:
            with self.subTest(f=f["path"]):
                contract.validate(f["schema"], json.loads((EXAMPLES / f["path"]).read_text(encoding="utf-8")))

    def test_snapshot_bytes_encoding_is_pinned_for_clients(self):
        """task_sha256 · plan_sha256 are hashes of the stored snapshot bytes — the app (photo_tasks._task_response_sha256) recomputes them with the same rule to check the task fingerprint in the hint.
        Changing the rule (keys in their order · two-space indent · ', ' and ': ' · Hangul as is · trailing newline) fails here — change the app with it."""
        obj = {"b": KO["ContractAndBlocks.test_snapshot_bytes_encoding_is_pinned_for_clients.1"], "a": [1, 2.5, {"z": None}], "k": True}
        self.assertEqual(contract.snapshot_bytes(obj),
                         KO["ContractAndBlocks.test_snapshot_bytes_encoding_is_pinned_for_clients.2"].encode("utf-8"))

    def test_date_time_format_is_checked(self):
        self.assertTrue(contract.format_checks()["date_time"], "without rfc3339-validator the date-time format check is off")
        r = json.loads((EXAMPLES / "people.run.json").read_text(encoding="utf-8"))
        r["created_at"] = "2026-99-45T24:90:00Z"
        self.assertFalse(contract.is_valid("run", r))

    def test_example_plan_graph_passes_semantic_check(self):
        plan = json.loads((EXAMPLES / "people.plan.json").read_text(encoding="utf-8"))
        self.assertEqual(planner.graph_issues(plan), [])


class ThreeValued(unittest.TestCase):
    T, F, U = logic.TRUE, logic.FALSE, logic.UNKNOWN

    def test_tables(self):
        T, F, U = self.T, self.F, self.U
        self.assertEqual(logic.t_all([T, T]), T); self.assertEqual(logic.t_all([T, U]), U); self.assertEqual(logic.t_all([U, F]), F)
        self.assertEqual(logic.t_any([F, F]), F); self.assertEqual(logic.t_any([F, U]), U); self.assertEqual(logic.t_any([U, T]), T)
        self.assertEqual(logic.t_not(U), U); self.assertEqual(logic.t_not(T), F)
        self.assertEqual(logic.t_at_least(2, [T, T, F]), T)
        self.assertEqual(logic.t_at_least(2, [T, U, F]), U)
        self.assertEqual(logic.t_at_least(2, [T, F, F]), F)

    def test_expression_and_legacy(self):
        expr = {"op": "all", "args": [{"op": "condition", "condition_id": "hat"},
                                      {"op": "not", "arg": {"op": "condition", "condition_id": "red"}}]}
        self.assertEqual(logic.evaluate(expr, {"hat": "true", "red": "false"}), "true")
        self.assertEqual(logic.evaluate(expr, {"hat": "true", "red": "unknown"}), "unknown")
        with self.assertRaises(logic.LogicError):
            logic.evaluate(expr, {"hat": "true"})                         # a missing condition is not silently left as unknown
        legacy = {"semantics": "legacy_min_groups", "condition_ids": ["a", "b", "c", "d"], "min_true": 3}
        self.assertEqual(logic.evaluate_match(legacy, {"a": "true", "b": "true", "c": "true", "d": "false"}), "true")
        self.assertEqual(logic.evaluate_match(legacy, {"a": "true", "b": "true", "c": "unknown", "d": "false"}), "unknown")

    def test_expression_issues(self):
        bad = {"op": "at_least", "k": 3, "args": [{"op": "condition", "condition_id": "a"}, {"op": "condition", "condition_id": "zz"}]}
        issues = logic.expr_issues(bad, {"a"})
        self.assertTrue(any("k=3" in i for i in issues) and any("zz" in i for i in issues))


class PlannerChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="tasks_test_"))
        self.svc = TaskService(root=self.root, server_instance_id="srv_test")
        img = np.full((48, 64, 3), 127, np.uint8)
        import cv2
        p = self.root / "gray.png"
        cv2.imwrite(str(p), img)
        self.inp = self.svc.register_path(str(p))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_task_semantic_issues(self):
        t = people_task("t_bad", "in_missing")
        t["output"]["role_id"] = "nobody"
        codes = {i["code"] for i in planner.task_issues(t, self.svc.store.get_input)}
        self.assertTrue({"unknown_input", "unknown_role", "output_role_mismatch"} <= codes)
        with self.assertRaises(ServiceError) as cm:
            self.svc.put_task(t)
        self.assertEqual(cm.exception.code, "task_semantic_invalid")

    def test_request_parts_the_plan_cannot_read_are_refused_not_dropped(self):
        """Do not drop fields the plan template does not read and still make it ready — same rule for photo and video"""
        import cv2
        vp = self.root / "clip_unread.mp4"
        vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
        for _ in range(12):
            vw.write(np.full((48, 64, 3), 90, np.uint8))
        vw.release()
        vin = self.svc.register_path(str(vp))
        seq = iter(range(1000))

        def plan_of(inp, kind, **change):
            t = people_task(f"t_unread_{next(seq)}", inp["input_id"])
            t["inputs"] = [{"input_id": inp["input_id"], "kind": kind}]
            if kind == "video":
                t["aggregate"]["scope"] = "unique_tracks"
            t.update(change)
            self.svc.put_task(t)
            out = self.svc.make_plan(t["task_id"])
            return out["plan"], out["readiness"]["state"], [r["code"] for r in out["readiness"]["reasons"]]

        for kind, inp in (("image", self.inp), ("video", vin)):
            # a spec that writes "a dog on the sofa" (in Korean) as parent–child — do not drop the relation and turn it into 'count dogs'
            rel = [{"role_id": "sofa", "concept": "couch"}, {"role_id": "person", "concept": "dog", "parent_role_id": "sofa"}]
            plan, state, codes = plan_of(inp, kind, roles=rel)
            self.assertEqual((plan, state), (None, "unsupported"), kind)
            self.assertIn("relation_not_supported", codes, kind)
            for cons, code in (({"execution": "remote"}, "execution_not_supported"), ({"max_memory_mb": 1}, "constraint_not_supported"),
                               ({"max_latency_ms": 1}, "constraint_not_supported")):
                plan, state, codes = plan_of(inp, kind, constraints=cons)
                self.assertEqual((plan, state), (None, "unsupported"), (kind, cons))
                self.assertIn(code, codes, (kind, cons))
            # a text condition with no letters to compare (symbols only) — the empty string is in every reading, so everything would be 'true'
            sym = plate_task(f"t_unread_{next(seq)}", inp["input_id"], "-·-")
            sym["inputs"] = [{"input_id": inp["input_id"], "kind": kind}]
            self.svc.put_task(sym)
            out = self.svc.make_plan(sym["task_id"])
            self.assertEqual(out["plan"], None, kind)
            self.assertIn("value_not_supported", [r["code"] for r in out["readiness"]["reasons"]], kind)
            # 'read the plate text' (the plate is the output target) — a photo gets a reading plan, a video is refused with exactly one reason (no list of side reasons)
            read = plate_task(f"t_unread_{next(seq)}", inp["input_id"], "7")
            read.update(inputs=[{"input_id": inp["input_id"], "kind": kind}], conditions=[], output={"kind": "answer", "evidence": ["text"], "role_id": "plate"})
            read.pop("match")
            self.svc.put_task(read)
            out = self.svc.make_plan(read["task_id"])
            if kind == "video":
                self.assertEqual((out["plan"], [r["code"] for r in out["readiness"]["reasons"]]), (None, ["text_output_not_supported"]), kind)
            else:
                self.assertEqual([n["block"] for n in out["plan"]["nodes"]],
                                 ["source.image", "detect", "objects.deduplicate", "detect.within", "ocr.text", "aggregate.count", "output.answer"])
            alone = dict(read, task_id=f"t_unread_{next(seq)}", roles=[{"role_id": "plate", "concept": "license plate"}])   # a plate with no vehicle — nowhere to look for it
            self.svc.put_task(alone)
            out = self.svc.make_plan(alone["task_id"])
            self.assertEqual((out["plan"], [r["code"] for r in out["readiness"]["reasons"]]), (None, ["text_output_not_supported"]), kind)
            # an unknown target name (the Korean word for player) with a person attribute — do not add the 'object'-based attribute reason ("top.color is not in the vocabulary")
            if DET is not None:
                who = {"conditions": [{"condition_id": "c", "role_id": "person", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "red"}],
                       "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}, "roles": [{"role_id": "person", "concept": KO["PlannerChecks.test_request_parts_the_plan_cannot_read_are_refused_not_dropped.1"]}]}
                plan, state, codes = plan_of(inp, kind, **who)
                self.assertEqual((plan, codes), (None, ["concept_not_detectable"]), kind)
        # a local run always keeps the external cost cap (there are no external calls) — not refused
        _, _, codes = plan_of(self.inp, "image", constraints={"max_external_cost_usd": 0})
        self.assertNotIn("constraint_not_supported", codes)

    def test_reading_plans_compose_text_blocks_for_scene_object_and_plate(self):
        """Plans that read text: text in the scene · text written on a target · the plate of a vehicle chosen by attribute — they combine the same blocks"""
        seq = iter(range(1000))

        def plan(roles, out_role, conds=(), match=None, action="find"):
            t = {"spec_version": "efantas.task/v0", "task_id": f"t_read_{next(seq)}", "request": KO["PlannerChecks.test_reading_plans_compose_text_blocks_for_scene_object_and_plate.plan.1"], "action": action,
                 "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}], "roles": roles, "conditions": list(conds),
                 "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": out_role}, **({"match": match} if match else {}),
                 **({"aggregate": {"kind": "count", "of": out_role, "scope": "frame"}} if action == "count" else {})}
            self.svc.put_task(t)
            out = self.svc.make_plan(t["task_id"])
            return out["plan"], [r["code"] for r in out["readiness"]["reasons"]]
        cond = lambda cid, role, kind, **kw: {"condition_id": cid, "role_id": role, "kind": kind, **kw}
        one = lambda cid: {"semantics": "strict", "expr": {"op": "condition", "condition_id": cid}}
        blocks_of = lambda p: [n["block"] for n in p["nodes"]]
        TEXT = [{"role_id": "text", "concept": KO["PlannerChecks.test_reading_plans_compose_text_blocks_for_scene_object_and_plate.1"]}]
        p, _ = plan(TEXT, "text")                                              # all text in the scene
        self.assertEqual(blocks_of(p), ["source.image", "detect.text", "ocr.text", "aggregate.count", "output.answer"])
        self.assertEqual((p["quality"]["basis"], KO["PlannerChecks.test_reading_plans_compose_text_blocks_for_scene_object_and_plate.2"] in p["quality"]["scope"], KO["PlannerChecks.test_reading_plans_compose_text_blocks_for_scene_object_and_plate.3"] in p["quality"]["scope"]), ("none", True, True))
        self.assertEqual(next(n for n in p["nodes"] if n["block"] == "ocr.text")["params"]["min_chars"], 1)
        p, _ = plan(TEXT, "text", [cond("c", "text", "text", operator="contains", value="EXIT")], one("c"), action="count")   # number of text lines containing 'EXIT'
        self.assertEqual(blocks_of(p), ["source.image", "detect.text", "ocr.text", "predicate.text", "match.parent", "objects.filter", "aggregate.count", "output.matches"])
        self.assertEqual(next(n for n in p["nodes"] if n["node_id"] == "match")["params"]["self_text_conditions"], ["c"])
        if DET is None:
            return
        SIGN = [{"role_id": "sign", "concept": "sign"}, {"role_id": "text", "concept": "text", "parent_role_id": "sign"}]
        p, _ = plan(SIGN, "text")                                              # text written on a sign — the parent via open vocabulary, the text inside it
        self.assertEqual(blocks_of(p), ["source.image", "detect.open", "objects.deduplicate", "detect.text", "ocr.text", "aggregate.count", "output.answer"])
        self.assertEqual(next(n for n in p["nodes"] if n["block"] == "detect.text")["params"]["parent_role_id"], "sign")
        p, _ = plan(SIGN, "sign", [cond("c", "text", "text", operator="contains", value="EXIT")], one("c"))    # signs with 'EXIT' written on them (the output is the parent) — same template as plates
        self.assertEqual(blocks_of(p), ["source.image", "detect.open", "objects.deduplicate", "detect.text", "ocr.text", "predicate.text", "match.parent", "output.matches"])
        self.assertEqual(next(n for n in p["nodes"] if n["node_id"] == "match")["params"]["child_kind"], "text")
        CAR = [{"role_id": "car", "concept": "car"}, {"role_id": "plate", "concept": KO["PlannerChecks.test_reading_plans_compose_text_blocks_for_scene_object_and_plate.4"], "parent_role_id": "car"}]
        if device.matcher() is not None:                                       # plate of the black car: pick the car by attribute first, then read inside it
            p, _ = plan(CAR, "plate", [cond("blk", "car", "attribute", attribute="color", operator="equals", value="black")], one("blk"))
            self.assertEqual(blocks_of(p), ["source.image", "detect", "objects.deduplicate", "attribute.clip", "match.parent", "objects.filter",
                                            "detect.within", "ocr.text", "aggregate.count", "output.answer"])
            either = {"semantics": "strict", "expr": {"op": "any", "args": [{"op": "condition", "condition_id": "blk"}, {"op": "condition", "condition_id": "c"}]}}
            p, codes = plan(CAR, "plate", [cond("blk", "car", "attribute", attribute="color", operator="equals", value="black"),
                                           cond("c", "plate", "text", operator="contains", value="7")], either)     # two-stage conditions joined by 'or' are refused
            self.assertEqual((p, codes), (None, ["condition_not_supported"]))
        p, codes = plan(TEXT, "text", [cond("a", "text", "attribute", attribute="color", operator="equals", value="red")], one("a"))   # text has no attribute conditions
        self.assertEqual((p, codes), (None, ["condition_not_supported"]))

    def test_reading_plans_carry_the_parent_verdicts_and_refuse_edits_they_cannot_apply(self):
        """A plan that picks the text-bearing target by attribute: all targets before the pick, with their verdicts, reach the output (unknowns are not silently dropped).
        A plan edit that a reading plan cannot apply is refused instead of pretending to apply it. Reserved conditions (person identification etc.) are refused with the right reason."""
        seq = iter(range(1000))

        def plan(roles, out_role, conds=(), match=None, overrides=None):
            t = {"spec_version": "efantas.task/v0", "task_id": f"t_read2_{next(seq)}", "request": KO["PlannerChecks.test_reading_plans_carry_the_parent_verdicts_and_refuse_edits_they_cannot_apply.plan.1"], "action": "find",
                 "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}], "roles": roles, "conditions": list(conds),
                 "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": out_role}, **({"match": match} if match else {})}
            self.svc.put_task(t)
            out = self.svc.make_plan(t["task_id"])
            if overrides and out["plan"]:
                out = self.svc.make_plan(t["task_id"], out["plan"]["plan_id"], overrides=overrides, expected_base_revision=1)
            return out["plan"], [r["code"] for r in out["readiness"]["reasons"]]
        cond = lambda cid, role, kind, **kw: {"condition_id": cid, "role_id": role, "kind": kind, **kw}
        one = lambda cid: {"semantics": "strict", "expr": {"op": "condition", "condition_id": cid}}
        into = lambda p, node: sorted((e["from"]["node_id"], e["from"]["port"], e["to"]["port"]) for e in p["edges"] if e["to"]["node_id"] == node)
        TEXT = [{"role_id": "text", "concept": "text"}]
        for ov in ({"detector": "open"}, {"score_min": 0.2}):                  # scene text has no target detection — nothing to edit
            p, codes = plan(TEXT, "text", overrides=ov)
            self.assertEqual((p, codes), (None, ["edit_not_possible"]), ov)
        CAR = [{"role_id": "car", "concept": "car"}, {"role_id": "plate", "concept": KO["PlannerChecks.test_reading_plans_carry_the_parent_verdicts_and_refuse_edits_they_cannot_apply.1"], "parent_role_id": "car"}]
        p, codes = plan(CAR, "plate", [cond("who", "car", "attribute", attribute="identity", operator="equals", value="person_0123456789ab")], one("who"))
        self.assertEqual((p, codes), (None, ["condition_not_supported"]))       # not 'attribute not in the vocabulary' but 'condition this plan does not use'
        if DET is None:
            return
        p, _ = plan(CAR, "plate", overrides={"score_min": 0.3})               # the target detection threshold changes (the plate detection threshold stays)
        self.assertEqual((next(n for n in p["nodes"] if n["node_id"] == "det")["params"]["score_min"],
                          next(n for n in p["nodes"] if n["node_id"] == "txt")["params"]["score_min"]), (0.3, planner.PLATE_SCORE_MIN))
        SIGN = [{"role_id": "sign", "concept": "sign"}, {"role_id": "text", "concept": "text", "parent_role_id": "sign"}]
        p, codes = plan(SIGN, "text", overrides={"detector": "coco"})         # the registered detector has no sign — same refusal as the photo template
        self.assertEqual((p, codes), (None, ["edit_not_possible"]))
        p, _ = plan(SIGN, "sign", [cond("c", "text", "text", operator="contains", value="OPEN 24")], one("c"))   # a phrase spanning several lines on one object is matched too
        self.assertTrue(next(n for n in p["nodes"] if n["node_id"] == "ptxt")["params"]["join_by_parent"])
        self.assertIn(("plate", "objects", "objects"), into(p, "ptxt"))
        if device.matcher() is None:
            return
        black = [cond("blk", "car", "attribute", attribute="color", operator="equals", value="black")]
        p, _ = plan(CAR, "plate", black, one("blk"))                          # plate of the black car: all cars and their color verdicts reach the output
        self.assertEqual([x for x in into(p, "out") if x[2] in ("parents", "predicates", "attributes")],
                         [("attr", "attributes", "attributes"), ("dedup", "objects", "parents"), ("pmatch", "predicates", "predicates")])
        both = {"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "blk"}, {"op": "condition", "condition_id": "c"}]}}
        p, _ = plan(CAR, "plate", black + [cond("c", "plate", "text", operator="contains", value="7")], both)
        self.assertEqual([x for x in into(p, "out") if x[2] in ("parents", "parent_predicates", "attributes")],
                         [("attr", "attributes", "attributes"), ("dedup", "objects", "parents"), ("pmatch", "predicates", "parent_predicates")])

    def test_text_comparison_keeps_letters_of_any_script(self):
        """If text-comparison normalization kept only Hangul, Latin letters and digits, kana, Cyrillic and Arabic values would become empty strings — keep letters of any script"""
        from tasks.worker import norm_text
        self.assertIs(norm_text, planner.norm_text)                         # plan checking and execution use the same function
        self.assertEqual(norm_text("品川 300 あ 12-34"), "品川300あ1234")
        self.assertEqual(norm_text("а 123 вс"), "А123ВС")                    # Cyrillic (upper-cased)
        self.assertEqual(norm_text("أ ب 1234"), "أب1234")
        self.assertEqual(norm_text(KO["PlannerChecks.test_text_comparison_keeps_letters_of_any_script.1"]), KO["PlannerChecks.test_text_comparison_keeps_letters_of_any_script.2"])              # full-width digits become half-width
        self.assertEqual(norm_text(" -·_ "), "")

    def test_capabilities_say_what_cannot_be_expressed(self):
        caps = self.svc.capabilities()
        self.assertGreaterEqual(len(caps["not_expressible"]["kinds"]), 8)
        self.assertIn(KO["PlannerChecks.test_capabilities_say_what_cannot_be_expressed.1"], caps["inputs"]["video"]["note"])          # fixed the note that called video text conditions 'not yet'
        self.assertNotIn(KO["PlannerChecks.test_capabilities_say_what_cannot_be_expressed.2"], caps["inputs"]["video"]["note"])
        self.assertEqual(caps["actions"]["track"]["condition_kinds"], ["text", "attribute"])

    def test_people_are_relinked_with_the_person_reid_model_when_it_is_ready(self):
        """Video plan that counts people: when the person re-identification model is ready, fragments are linked with that model (the file hash, license and measurement basis go into the plan). Non-person targets are unchanged"""
        import cv2
        from unittest import mock
        vp = self.root / "clip_reid.mp4"
        vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
        for _ in range(12):
            vw.write(np.full((48, 64, 3), 90, np.uint8))
        vw.release()
        vin = self.svc.register_path(str(vp))
        items = {i["id"]: i for i in self.svc.setup_status()["items"]}
        self.assertEqual((items["person_reid"]["required"], items["person_reid"]["model"]["license"]), (False, "apache-2.0"))
        self.assertIn(items["person_reid"]["state"], ("ready", "incomplete", "missing"))
        if DET is None:
            return

        def trk(tid, concept, ready):
            t = people_task(tid, vin["input_id"], concept)
            t["inputs"] = [{"input_id": vin["input_id"], "kind": "video"}]
            t["aggregate"]["scope"] = "unique_tracks"
            self.svc.put_task(t)
            fake = {**device.reid_model(), "ready": ready, "sha256_ok": ready, "present": ready, "package": True}
            with mock.patch.object(device, "reid_model", return_value=fake):
                plan = self.svc.make_plan(tid)["plan"]
            return next(n for n in plan["nodes"] if n["block"] == "track.video")["params"], plan
        P, plan = trk("t_reid_on", "person", True)
        self.assertEqual((P["link"], P["link_by"], P["link_reid_cos"], P["link_reid_min_h"], P["link_model"]["artifact_sha256"]),
                         ("appearance", "person_reid", planner.REID_LINK["link_reid_cos"], planner.REID_LINK["link_reid_min_h"], device.REID["sha256"]))
        self.assertNotIn("link_long_color", P)                              # color/CLIP thresholds are not included (unused values)
        self.assertIn(device.REID["card_id"], [l["card_id"] for l in plan["licenses"]])
        self.assertIn(KO["PlannerChecks.test_people_are_relinked_with_the_person_reid_model_when_it_is_ready.1"], plan["quality"]["scope"])                # state the measured linking result as it is, not only the good side
        P, plan = trk("t_reid_off", "person", False)                         # without the model, as before: color/CLIP (when a matcher exists) or no linking
        self.assertIn(P.get("link_by"), ("color_clip", None))
        self.assertNotIn(device.REID["card_id"], [l["card_id"] for l in plan["licenses"]])
        if P.get("link_by") == "color_clip":                                # do not hide the measurement that color/CLIP linking is weak for people
            self.assertIn(KO["PlannerChecks.test_people_are_relinked_with_the_person_reid_model_when_it_is_ready.2"], plan["quality"]["scope"])
        P, plan = trk("t_reid_dog", "dog", True)                             # not used for non-person targets
        self.assertNotEqual(P.get("link_by"), "person_reid")

    def test_link_rule_for_person_reid_features(self):
        """Linking by person re-ID features: only fragments whose cosine is at or above the threshold, to the most similar target when there are several candidates. Color is not looked at"""
        from tasks.worker import _link_fragments
        unit = lambda v: (np.asarray(v, np.float32) / np.linalg.norm(v))
        a, b = unit([1, 0, 0]), unit([0, 1, 0])
        box = [0, 0, 10, 20]
        frag = lambda t0, t1, emb: {"t0": t0, "t1": t1, "box0": box, "box1": box, "emb": emb, "col": None}
        frags = [frag(0, 1, a), frag(0, 1, b),                               # two people seen together
                 frag(5, 6, unit([0.9, 0.1, 0])),                            # 0.99 with the first person — linked
                 frag(8, 9, unit([0.3, 0.3, 0.9])),                          # below 0.45 with everyone — a new person
                 frag(50, 51, a)]                                            # same person but the gap is too long (outside link_max_gap_s)
        P = {"link_by": "person_reid", "link_reid_cos": 0.45, "link_short_gap_s": 3.0, "link_max_gap_s": 30.0}
        self.assertEqual(sorted(sorted(g) for g in _link_fragments(frags, P)), [[0, 2], [1], [3], [4]])
        both = [frag(0, 1, a), frag(0, 1, unit([0.8, 0.6, 0])), frag(5, 6, unit([0.95, 0.3, 0]))]   # both above the threshold — to the more similar one (the first person)
        self.assertEqual(sorted(sorted(g) for g in _link_fragments(both, P)), [[0, 2], [1]])
        self.assertEqual(sorted(sorted(g) for g in _link_fragments(frags[:3], {**P, "link_by": "color_clip"})), [[0], [1], [2]])   # the color/CLIP rule does not link without colors
        tiny = [dict(frag(0, 1, a), emb_h=200), dict(frag(5, 6, a), emb_h=60), dict(frag(9, 10, a), emb_h=200)]   # small fragments are neither linked nor used as evidence for a link
        self.assertEqual(sorted(sorted(g) for g in _link_fragments(tiny, {**P, "link_reid_min_h": 80})), [[0, 2], [1]])
        self.assertEqual(sorted(sorted(g) for g in _link_fragments(tiny, P)), [[0, 1, 2]])

    def test_person_reid_model_embeds_crops_when_installed(self):
        from tasks.worker import _ReidRunner
        rd = device.reid_model()
        if not rd["ready"]:
            self.skipTest("the person re-identification model is not on this PC")
        rng = np.random.default_rng(0)
        crops = [rng.integers(0, 255, (120, 50, 3), np.uint8), rng.integers(0, 255, (300, 140, 3), np.uint8), rng.integers(0, 255, (64, 30, 3), np.uint8)]
        e = _ReidRunner(rd["path"], device.REID["input_hw"]).embed(crops)
        self.assertEqual(e.shape, (3, device.REID["dim"]))
        self.assertTrue(np.isfinite(e).all())

    def test_single_file_download_refuses_plain_http_and_setup_lists_the_item(self):
        from tasks import downloads, setup
        with self.assertRaises(downloads.DownloadError):
            downloads.url_file("http://example.invalid/x.onnx", self.root / "x.onnx", "0" * 64)
        with self.assertRaises(setup.SetupError) as cm:
            setup.prepare("no_such_item")
        self.assertIn("person_reid", cm.exception.details["downloadable"])

    def test_run_labels_make_the_run_list_readable_without_changing_runs(self):
        """Labels for the run list: the request sentence, action and input kind are carried outside the run object. Person identification requests do not carry the sentence."""
        self.svc.put_task(people_task("t_lbl", self.inp["input_id"]))
        who = people_task("t_who", self.inp["input_id"])
        who["request"] = KO["PlannerChecks.test_run_labels_make_the_run_list_readable_without_changing_runs.1"]
        who.update(conditions=[{"condition_id": "who", "role_id": "person", "kind": "attribute", "attribute": "identity", "operator": "equals", "value": "p_x"}],
                   match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "who"}})
        self.svc.store.put_task(who)                                        # straight into the store — only the label is checked here
        runs = [{"run_id": "run_a", "task_id": "t_lbl", "input_ids": [self.inp["input_id"]]},
                {"run_id": "run_b", "task_id": "t_who", "input_ids": [self.inp["input_id"]]},
                {"run_id": "run_c", "task_id": "t_gone", "input_ids": ["in_gone"]}]
        before = json.dumps(runs, sort_keys=True)
        lb = self.svc.run_labels(runs)
        self.assertEqual(json.dumps(runs, sort_keys=True), before)          # run objects are unchanged (the contract accepts no extra fields)
        self.assertEqual((lb["run_a"]["request"], lb["run_a"]["action"], lb["run_a"]["private"]), (KO["PlannerChecks.test_run_labels_make_the_run_list_readable_without_changing_runs.2"], "count", False))
        self.assertEqual((lb["run_a"]["inputs"][0]["kind"], lb["run_a"]["inputs"][0]["input_id"]), ("image", self.inp["input_id"]))
        self.assertEqual((lb["run_b"]["request"], lb["run_b"]["private"]), (None, True))
        self.assertEqual((lb["run_c"]["request"], lb["run_c"]["inputs"][0]["kind"]), (None, None))    # does not break even when the task/input was deleted

    def test_gendered_target_names_become_a_gender_condition(self):
        """A small local model outputs the target of “a woman in a black top” (in Korean) as 'woman' — the target becomes person and the gender moves into a condition (same meaning, a note is recorded)"""
        from tasks import interpret
        ans = {"task": {"action": "find", "roles": [{"role_id": "person", "concept": KO["PlannerChecks.test_gendered_target_names_become_a_gender_condition.1"]}],
                        "conditions": [{"condition_id": "top_black", "role_id": "person", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "black"}],
                        "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "top_black"}},
                        "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}}
        task, notes = interpret.assemble(ans, "t_g1", KO["PlannerChecks.test_gendered_target_names_become_a_gender_condition.2"], self.inp)
        self.assertEqual(task["roles"][0]["concept"], "person")
        self.assertEqual([(c["attribute"], c["value"]) for c in task["conditions"]], [("top.color", "black"), ("gender", "woman")])
        self.assertEqual(task["match"]["expr"], {"op": "all", "args": [{"op": "condition", "condition_id": "top_black"}, {"op": "condition", "condition_id": "person_gender"}]})
        self.assertTrue(any(KO["PlannerChecks.test_gendered_target_names_become_a_gender_condition.3"] in i18n.source_text(n) for n in notes))
        self.assertEqual(interpret.check(task, self.svc.store.get_input), [])
        # a request that had no condition ("how many men?" in Korean) · one that already has a gender condition · a target that is not a gender word
        t2, _ = interpret.gender_roles({"action": "count", "roles": [{"role_id": "p", "concept": "Man"}], "aggregate": {"kind": "count", "of": "p", "scope": "frame"}})
        self.assertEqual((t2["roles"][0]["concept"], t2["conditions"][0]["value"], t2["match"]["expr"]), ("person", "man", {"op": "condition", "condition_id": "p_gender"}))
        t3, n3 = interpret.gender_roles({"roles": [{"role_id": "p", "concept": "女性"}], "conditions": [{"condition_id": "g", "role_id": "p", "kind": "attribute", "attribute": "gender", "operator": "equals", "value": "woman"}],
                                         "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "g"}}})
        self.assertEqual((t3["roles"][0]["concept"], len(t3["conditions"]), t3["match"]["expr"]["op"]), ("person", 1, "condition"))
        t4, n4 = interpret.gender_roles({"roles": [{"role_id": "v", "concept": KO["PlannerChecks.test_gendered_target_names_become_a_gender_condition.4"]}]})
        self.assertEqual((t4["roles"][0]["concept"], n4, "conditions" in t4), (KO["PlannerChecks.test_gendered_target_names_become_a_gender_condition.5"], [], False))

    def test_task_id_is_immutable(self):
        t = people_task("t_same", self.inp["input_id"])
        self.assertTrue(self.svc.put_task(t)["created"])
        self.assertFalse(self.svc.put_task(t)["created"])                 # resending the same content leaves it as is
        t2 = dict(t, request=KO["PlannerChecks.test_task_id_is_immutable.1"])
        with self.assertRaises(ServiceError) as cm:
            self.svc.put_task(t2)
        self.assertEqual(cm.exception.code, "task_id_conflict")

    def test_unsupported_requests_do_not_become_ready(self):
        plate = json.loads((EXAMPLES / "plate.task.json").read_text(encoding="utf-8"))
        plate["inputs"] = [{"input_id": self.inp["input_id"], "kind": "image"}]
        self.svc.put_task(plate)                                          # output events (video timeline) not yet
        out = self.svc.make_plan(plate["task_id"])
        self.assertIsNone(out["plan"])
        self.assertEqual(out["readiness"]["state"], "unsupported")
        self.assertIn("output_kind_not_supported", {r["code"] for r in out["readiness"]["reasons"]})
        outfit = json.loads((EXAMPLES / "outfit.task.json").read_text(encoding="utf-8"))
        outfit["inputs"] = [{"input_id": self.inp["input_id"], "kind": "image"}]
        outfit["output"]["kind"] = "answer"
        self.svc.put_task(outfit)
        out = self.svc.make_plan(outfit["task_id"])
        if DET is not None and device.matcher() is not None:          # beanie/leather are judged by dedicated groups — not turned into generic 'hat'/'jacket'
            attr = next(n for n in out["plan"]["nodes"] if n["block"] == "attribute.clip")
            groups = {pt["group"] for c in attr["params"]["conditions"] for pt in c["parts"]}
            self.assertTrue({"headwear_style", "outerwear_material"} <= groups, groups)
        odd = json.loads((EXAMPLES / "outfit.task.json").read_text(encoding="utf-8"))
        odd.update(task_id="task_outfit_odd", inputs=[{"input_id": self.inp["input_id"], "kind": "image"}])
        odd["output"]["kind"] = "answer"
        for c in odd["conditions"]:                                    # out-of-vocabulary values (fedora, wool) are not widened — they become free text about a person, and that switch is off by default, so refused
            if c.get("attribute") == "headwear.type":
                c["value"] = "fedora"
            if c.get("attribute") == "outerwear.material":
                c["attribute"], c["value"] = "bottom.material", "wool"
        self.svc.put_task(odd)
        out = self.svc.make_plan("task_outfit_odd")
        self.assertIsNone(out["plan"])
        codes = {r["code"] for r in out["readiness"]["reasons"]}
        self.assertIn("policy_person_phrase_disabled", codes, codes)
        self.assertFalse(codes & {"value_not_supported", "attribute_not_supported"}, codes)   # it neither says it will judge with another in-vocabulary value nor only says it cannot

    def test_plate_find_plan_shape(self):
        if DET is None:
            self.skipTest("no local runtime manifest")
        self.svc.put_task(plate_task("t_plate_shape", self.inp["input_id"], "7"))
        out = self.svc.make_plan("t_plate_shape")
        blocks_used = [n["block"] for n in out["plan"]["nodes"]]
        self.assertEqual(blocks_used, ["source.image", "detect", "objects.deduplicate", "detect.within", "ocr.text", "predicate.text",
                                       "match.parent", "output.matches"])
        self.assertEqual(out["plan"]["quality"]["basis"], "probe")       # A-2 trial basis (probe) — not confirmed
        self.assertFalse(out["plan"]["quality"]["confirmed"])
        self.assertEqual({l["card_id"] for l in out["plan"]["licenses"]} >= {"hf:Garon16/rtdetr_r50vd_russia_plate_detector"}, True)
        self.svc.put_task(plate_task("t_plate_count", self.inp["input_id"], "7", action="count"))
        blocks_used = [n["block"] for n in self.svc.make_plan("t_plate_count")["plan"]["nodes"]]
        self.assertIn("objects.filter", blocks_used)                     # counting takes only the true ones — unknowns are removed from the denominator


    def test_no_detector_yet_gives_a_setup_reason_not_a_crash_for_text_on_a_korean_named_target(self):
        """A PC whose detector is not prepared yet: 'text written on a sign' (in Korean) + a color condition on the sign — answer with a reason saying setup is needed.
        The Korean target name must not go verbatim into the name of the attribute sentence template, or the plan self-check crashes (500)."""
        old = device.detector
        device.detector = lambda: None
        try:
            for concept in (KO["PlannerChecks.test_no_detector_yet_gives_a_setup_reason_not_a_crash_for_text_on_a_korean_named_target.1"], "sign", KO["PlannerChecks.test_no_detector_yet_gives_a_setup_reason_not_a_crash_for_text_on_a_korean_named_target.2"]):
                t = {"spec_version": "efantas.task/v0", "task_id": "t_no_det", "request": "r", "action": "find", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                     "roles": [{"role_id": "s", "concept": concept}, {"role_id": "o", "concept": "text", "parent_role_id": "s"}],
                     "conditions": [{"condition_id": "a1", "role_id": "s", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "red"}],
                     "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "a1"}},
                     "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "o"}, "constraints": {}}
                plan, rd = planner.build(t, "0" * 64, self.inp, "plan_no_det", 1)
                self.assertEqual(rd["state"], "needs_setup", concept)
                self.assertTrue({"detector_not_deployed", "device_runtime_missing"} & {r["code"] for r in rd["reasons"]}, concept)
                self.assertIsNotNone(plan, concept)
        finally:
            device.detector = old

    def test_unknown_concept_is_unsupported_with_alternatives(self):
        if DET is None:
            self.skipTest("no local runtime manifest")
        self.svc.put_task(people_task("t_unicorn", self.inp["input_id"], concept=KO["PlannerChecks.test_unknown_concept_is_unsupported_with_alternatives.2"]))   # outside the list + not an English name → refused without translating
        out = self.svc.make_plan("t_unicorn")
        self.assertIsNone(out["plan"])
        self.assertEqual(out["readiness"]["reasons"][0]["code"], "concept_not_detectable")
        self.assertTrue(any(KO["PlannerChecks.test_unknown_concept_is_unsupported_with_alternatives.3"] in a for a in out["readiness"]["alternatives"]))

    def test_open_vocabulary_plan(self):
        """D: an English name outside the list → OWLv2 open-vocabulary detection, object color → target object"""
        if DET is None:
            self.skipTest("no local runtime manifest")
        self.svc.put_task(people_task("t_tumbler", self.inp["input_id"], concept="Tumbler"))
        out = self.svc.make_plan("t_tumbler")
        det = next(n for n in out["plan"]["nodes"] if n["node_id"] == "det")
        self.assertEqual((det["block"], det["params"]["queries"]), ("detect.open", ["tumbler"]))
        self.assertEqual([l["card_id"] for l in out["plan"]["licenses"]], ["hf:google/owlv2-base-patch16-ensemble"])
        self.assertIn(KO["PlannerChecks.test_open_vocabulary_plan.2"], out["plan"]["quality"]["scope"])
        t = people_task("t_pink", self.inp["input_id"], concept="tumbler")      # object color uses the pixel rule (attribute.color) — works without the CLIP matcher
        t.update(action="find", conditions=[{"condition_id": "pink", "role_id": "person", "kind": "attribute", "attribute": "color", "operator": "equals", "value": KO["PlannerChecks.test_open_vocabulary_plan.3"]}],
                 match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "pink"}})
        t.pop("aggregate")
        self.svc.put_task(t)
        plan = self.svc.make_plan("t_pink")["plan"]
        attr = next(n for n in plan["nodes"] if n["block"] == "attribute.color")
        self.assertEqual((attr["params"]["target_type"], attr["params"]["object_noun"], attr["model"]["card_id"]), ("object", "tumbler", "builtin:pixel-color"))
        self.assertEqual(attr["params"]["conditions"][0]["parts"], [{"group": "color", "label": "pink", "negate": False}])
        self.assertNotIn("hf:", " ".join(l["card_id"] for l in plan["licenses"] if "clip" in l["card_id"].lower()))   # no CLIP matcher license is included
        t3 = dict(t, task_id="t_cup_red", roles=[{"role_id": "person", "concept": "cup"}])  # COCO objects also get color as object
        self.svc.put_task(t3)
        attr = next(n for n in self.svc.make_plan("t_cup_red")["plan"]["nodes"] if n["block"] == "attribute.color")
        self.assertEqual((attr["params"]["target_type"], attr["params"]["object_noun"]), ("object", "cup"))

    def test_korean_concept_maps_to_detector_class(self):
        if DET is None:
            self.skipTest("no local runtime manifest")
        self.svc.put_task(people_task("t_ko", self.inp["input_id"], concept=KO["PlannerChecks.test_korean_concept_maps_to_detector_class.2"]))
        out = self.svc.make_plan("t_ko")
        det = next(n for n in out["plan"]["nodes"] if n["node_id"] == "det")
        self.assertEqual(det["params"]["classes"], ["person"])

    def test_needs_setup_when_engine_missing(self):
        rt = self.root / "runtime"
        rt.mkdir()
        m = {"device": "pc-local", "layers": {"detector": {"card_id": "hf:PekingU/rtdetr_r18vd_coco_o365", "hf_id": "PekingU/rtdetr_r18vd_coco_o365",
                                                          "engine": "missing_u8_fp16.engine", "classes": ["person"], "targets": {}, "input_hw": [640, 640]}}}
        (rt / "deploy_manifest.json").write_text(json.dumps(m))
        old = os.environ.get("EFANTAS_RUNTIME_DIR")
        os.environ["EFANTAS_RUNTIME_DIR"] = str(rt)
        try:
            self.svc.put_task(people_task("t_setup", self.inp["input_id"]))
            out = self.svc.make_plan("t_setup")
        finally:
            os.environ.pop("EFANTAS_RUNTIME_DIR") if old is None else os.environ.__setitem__("EFANTAS_RUNTIME_DIR", old)
        self.assertEqual(out["readiness"]["state"], "needs_setup")
        self.assertEqual(out["readiness"]["reasons"][0]["code"], "model_artifact_missing")
        with self.assertRaises(ServiceError) as cm:
            self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_setup")
        self.assertEqual(cm.exception.code, "plan_not_ready")

    def test_attribute_plan_shape_and_refusals(self):
        if DET is None or device.matcher() is None:
            self.skipTest("no local runtime manifest or attribute matcher")
        C = lambda cid, attr, val: {"condition_id": cid, "role_id": "person", "kind": "attribute", "attribute": attr, "operator": "equals", "value": val}
        t = people_task("t_attr", self.inp["input_id"])
        t.update(action="find", conditions=[C("hat", "headwear.type", "none"), C("blk", "top.color", "black")],
                 match={"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "hat"}, {"op": "condition", "condition_id": "blk"}]}})
        t.pop("aggregate")
        self.svc.put_task(t)
        plan = self.svc.make_plan("t_attr")["plan"]
        self.assertEqual([n["block"] for n in plan["nodes"]], ["source.image", "detect", "objects.deduplicate", "attribute.clip", "match.parent", "output.matches"])
        attr = next(n for n in plan["nodes"] if n["block"] == "attribute.clip")
        if device.verifier()["cached"]:
            self.assertEqual(attr["params"]["verifier"]["groups"], ["headwear"])          # only headwear uses ViT-L — top color uses B/16 (same policy as the search chain)
            self.assertIn("hf:openai/clip-vit-large-patch14", {l["card_id"] for l in plan["licenses"]})
        self.assertEqual(next(n for n in plan["nodes"] if n["block"] == "match.parent")["params"]["self_conditions"], ["hat", "blk"])
        t2 = dict(t, task_id="t_attr_bad", conditions=[C("lth", "bottom.material", "wool")],
                  match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "lth"}})
        self.svc.put_task(t2)
        out = self.svc.make_plan("t_attr_bad")
        self.assertIsNone(out["plan"])                                   # out-of-vocabulary attribute (bottom material) = free text about a person — off by default
        self.assertEqual(out["readiness"]["reasons"][0]["code"], "policy_person_phrase_disabled")
        self.assertTrue(any("top.color" in a for a in out["readiness"]["alternatives"]))      # also tells what is in the vocabulary and usable now
        self.assertTrue(any(KO["PlannerChecks.test_attribute_plan_shape_and_refusals.2"] in a for a in out["readiness"]["alternatives"]))

    def test_a_form_task_plans_the_same_whatever_language_its_request_sentence_is_in(self):
        """The app's explicit forms send a TaskSpec with roles · conditions · aggregate and a request sentence. The server stores the sentence
        and shows it in the run history, but a submitted spec is planned only from its structured fields — the omission and text-grounding checks of interpret.py run on LLM
        interpretations only. So the same form task with a Korean, an English and a meaningless sentence must give the same plan: blocks · parameters · models · edges ·
        readiness · licenses. Covers the photo count, plate text, one person's combined conditions and the two video count scopes (with or without prepared models)."""
        import copy
        import cv2
        vp = self.root / "form_clip.mp4"
        vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
        for _ in range(12):
            vw.write(np.full((48, 64, 3), 90, np.uint8))
        vw.release()
        vin = self.svc.register_path(str(vp))
        C = lambda cid, attr, val: {"condition_id": cid, "role_id": "person", "kind": "attribute", "attribute": attr, "operator": "equals", "value": val}  # noqa: E731

        def video(scope):
            t = people_task("t", vin["input_id"])
            t["inputs"] = [{"input_id": vin["input_id"], "kind": "video"}]
            t["aggregate"]["scope"] = scope
            return t
        person = people_task("t", self.inp["input_id"])
        person.update(action="find", conditions=[C("hat", "headwear.type", "none"), C("blk", "top.color", "black")],
                      match={"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "hat"}, {"op": "condition", "condition_id": "blk"}]}})
        person.pop("aggregate")
        forms = {"people": (people_task("t", self.inp["input_id"]), KO["PlannerChecks.test_a_form_task_plans_the_same_whatever_language_its_request_sentence_is_in.1"], "How many people are in this photo?"),
                 "plate": (plate_task("t", self.inp["input_id"], "7"), KO["PlannerChecks.test_a_form_task_plans_the_same_whatever_language_its_request_sentence_is_in.2"], "Find cars whose plate contains 7"),
                 "person": (person, KO["PlannerChecks.test_a_form_task_plans_the_same_whatever_language_its_request_sentence_is_in.3"], "A person with no hat and a black top"),
                 "video_tracks": (video("unique_tracks"), KO["PlannerChecks.test_a_form_task_plans_the_same_whatever_language_its_request_sentence_is_in.4"], "Number of distinct people in this video"),
                 "video_appearances": (video("appearances"), KO["PlannerChecks.test_a_form_task_plans_the_same_whatever_language_its_request_sentence_is_in.5"], "Times people appear in this video")}

        def shape(out):
            plan, rd = out.get("plan") or {}, out.get("readiness") or {}
            return {"nodes": [(n["node_id"], n["block"], json.dumps(n.get("params"), sort_keys=True), json.dumps(n.get("model"), sort_keys=True)) for n in plan.get("nodes") or []],
                    "edges": plan.get("edges"), "device": plan.get("device"), "licenses": sorted(x["card_id"] for x in plan.get("licenses") or []),
                    "quality": (plan.get("quality") or {}).get("basis"), "readiness": (rd.get("state"), sorted(r.get("code") for r in rd.get("reasons") or []))}
        for name, (task, ko, en) in forms.items():
            got = []
            for i, sentence in enumerate((ko, en, "r")):
                t = copy.deepcopy(task)
                t.update(task_id=f"t_form_{name}_{i}", request=sentence)
                self.svc.put_task(t)
                got.append(shape(self.svc.make_plan(t["task_id"])))
            self.assertEqual(got[0], got[1], name)
            self.assertEqual(got[0], got[2], name)

    def test_plan_edits_make_new_revision(self):
        """Only allowed execution-method edits become a new revision — checked against the base revision, out-of-scope items refused, an edit that cannot run creates no revision"""
        if DET is None:
            self.skipTest("no local runtime manifest")
        self.svc.put_task(people_task("t_edit", self.inp["input_id"], concept=KO["PlannerChecks.test_plan_edits_make_new_revision.2"]))
        p1 = self.svc.make_plan("t_edit")["plan"]
        out = self.svc.make_plan("t_edit", p1["plan_id"], overrides={"detector": "open", "score_min": 0.35}, expected_base_revision=1)
        det = next(n for n in out["plan"]["nodes"] if n["node_id"] == "det")
        self.assertEqual((out["plan"]["plan_revision"], det["block"], det["params"]["queries"], det["params"]["score_min"]), (2, "detect.open", ["person"], 0.35))
        with self.assertRaises(ServiceError) as cm:                      # r2 already exists — an edit based on r1 does not overwrite it
            self.svc.make_plan("t_edit", p1["plan_id"], overrides={"score_min": 0.4}, expected_base_revision=1)
        self.assertEqual(cm.exception.code, "plan_revision_conflict")
        for bad, code in (({"classes": ["dog"]}, "edit_not_allowed"), ({"score_min": 2}, "edit_value_invalid"), ({"detector": "yolo"}, "edit_value_invalid")):
            with self.assertRaises(ServiceError) as cm:
                self.svc.make_plan("t_edit", p1["plan_id"], overrides=bad, expected_base_revision=2)
            self.assertEqual(cm.exception.code, code)
        self.svc.put_task(people_task("t_edit_ko", self.inp["input_id"], concept=KO["PlannerChecks.test_plan_edits_make_new_revision.3"]))
        out = self.svc.make_plan("t_edit_ko")
        self.assertIsNone(out["plan"])

    def test_config_drift_blocks_run(self):
        """If the reference table / domain fingerprint pinned in the plan differ from the current ones, config_changed before running"""
        if DET is None or device.matcher() is None:
            self.skipTest("no local runtime manifest or attribute matcher")
        t = people_task("t_drift", self.inp["input_id"])
        t.update(action="find", conditions=[{"condition_id": "blk", "role_id": "person", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "black"}],
                 match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "blk"}})
        t.pop("aggregate")
        self.svc.put_task(t)
        plan = self.svc.make_plan("t_drift")["plan"]
        attr = next(n for n in plan["nodes"] if n["block"] == "attribute.clip")
        self.assertEqual(len(attr["params"]["config_sha256"]), 64)
        self.assertEqual(self.svc._config_drift(plan), [])
        attr["params"]["calibration_sha256"] = "0" * 64
        attr["params"]["config_sha256"] = "1" * 64
        whats = [d["what"] for d in self.svc._config_drift(plan)]
        self.assertTrue(any(KO["PlannerChecks.test_config_drift_blocks_run.2"] in w for w in whats) and any(KO["PlannerChecks.test_config_drift_blocks_run.3"] in w for w in whats), whats)

    def test_video_plan_shape_and_refusals(self):
        """Register a video → plans for count (unique_tracks · appearances) and attribute conditions. Photo scope (frame) and text conditions are refused"""
        import cv2
        vp = self.root / "clip.mp4"
        vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
        for _ in range(12):
            vw.write(np.full((48, 64, 3), 90, np.uint8))
        vw.release()
        vin = self.svc.register_path(str(vp))
        self.assertEqual((vin["kind"], vin["probe"]["decodable"], vin["probe"]["frames"]), ("video", True, 12))
        t = people_task("t_vid", vin["input_id"])
        t["inputs"] = [{"input_id": vin["input_id"], "kind": "video"}]
        t["aggregate"]["scope"] = "unique_tracks"
        self.svc.put_task(t)
        out = self.svc.make_plan("t_vid")
        if DET is None:
            return
        self.assertEqual([n["block"] for n in out["plan"]["nodes"]], ["source.video", "track.video", "aggregate.count", "output.answer"])
        self.assertEqual(out["plan"]["inputs"][0]["kind"], "video")
        self.assertEqual(next(n for n in out["plan"]["nodes"] if n["node_id"] == "cnt")["params"]["scope"], "unique_tracks")
        trk = next(n for n in out["plan"]["nodes"] if n["block"] == "track.video")["params"]
        self.assertIn(trk["link"], ("appearance", "none"))
        if trk["link"] == "appearance":                                     # appearance linking pins the CLIP image engine hash in the plan
            self.assertEqual(len(trk["link_model"]["artifact_sha256"]), 64)
        C = lambda attr, val: {"conditions": [{"condition_id": "c", "role_id": "person", "kind": "attribute", "attribute": attr, "operator": "equals", "value": val}],
                               "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}}
        app = {**t, "task_id": "t_vid_app", "aggregate": {"kind": "count", "of": "person", "scope": "appearances"}}
        self.svc.put_task(app)
        o = self.svc.make_plan("t_vid_app")
        self.assertEqual(next(n for n in o["plan"]["nodes"] if n["node_id"] == "cnt")["params"]["scope"], "appearances")
        if device.matcher() is not None:
            self.svc.put_task({**app, "task_id": "t_vid_attr", **C("top.color", "black")})
            o = self.svc.make_plan("t_vid_attr")
            self.assertEqual([n["block"] for n in o["plan"]["nodes"]],
                             ["source.video", "track.video", "attribute.clip", "match.parent", "objects.filter", "aggregate.count", "output.matches"])
        dog = {**app, "task_id": "t_vid_dog", "roles": [{"role_id": "person", "concept": "german shepherd"}], **C("color", "brown")}
        self.svc.put_task(dog)
        o = self.svc.make_plan("t_vid_dog")                                  # object color uses the pixel rule — works without the CLIP matcher
        attr = next(n for n in o["plan"]["nodes"] if n["node_id"] == "attr")
        self.assertEqual((attr["block"], attr["params"]["object_noun"], attr["params"]["conditions"][0]["parts"]),
                         ("attribute.color", "german shepherd", [{"group": "color", "label": "brown", "negate": False}]))
        plate = {"roles": [{"role_id": "person", "concept": "car"}, {"role_id": "plate", "concept": KO["PlannerChecks.test_video_plan_shape_and_refusals.1"], "parent_role_id": "person"}],
                 "conditions": [{"condition_id": "c", "role_id": "plate", "kind": "text", "operator": "contains", "value": "7"}],
                 "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}}
        self.svc.put_task({**t, "task_id": "t_vid_plate", **plate})          # video plate-text condition: read several observations per target and take a consensus
        o = self.svc.make_plan("t_vid_plate")
        self.assertEqual([n["block"] for n in o["plan"]["nodes"]],
                         ["source.video", "track.video", "detect.within", "ocr.text", "predicate.text", "match.parent", "objects.filter", "aggregate.count", "output.matches"])
        self.assertEqual(next(n for n in o["plan"]["nodes"] if n["block"] == "track.video")["params"]["obs_max_side"], 1280)
        for name, change, code in (("frame", {"aggregate": {"kind": "count", "of": "person", "scope": "frame"}}, "scope_not_supported"),
                                   ("selftext", {"conditions": [{"condition_id": "c", "role_id": "person", "kind": "text", "operator": "contains", "value": "7"}],
                                                 "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}}, "condition_not_supported")):
            t2 = {**t, "task_id": f"t_vid_{name}", **change}
            self.svc.put_task(t2)
            o = self.svc.make_plan(t2["task_id"])
            self.assertIsNone(o["plan"])
            self.assertIn(code, {r["code"] for r in o["readiness"]["reasons"]})

    def _clip(self, n=30, fps=10, name="clip.mp4"):
        import cv2
        vp = self.root / name
        vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 48))
        for i in range(n):
            vw.write(np.full((48, 64, 3), 40 + i * 5, np.uint8))             # each frame has a different brightness, so it shows which frame was captured
        vw.release()
        return self.svc.register_path(str(vp))

    def test_capture_at_question_time(self):
        """Pin one moment of a video as a photo input — the source (video, frame number, time) is kept; out of range or a photo source is refused"""
        import cv2
        vin = self._clip()
        cap = self.svc.register_capture(vin["input_id"], pts_s=1.2)
        self.assertEqual((cap["kind"], cap["origin"], cap["source"]["input_id"], cap["source"]["frame_index"], cap["source"]["pts_s"]),
                         ("image", "capture", vin["input_id"], 12, 1.2))
        self.assertEqual((cap["probe"]["width"], cap["probe"]["height"]), (64, 48))
        meta = self.svc.store.get_input(cap["input_id"])
        img = cv2.imread(str(self.svc.store.input_dir(cap["input_id"]) / meta["file"]))
        self.assertAlmostEqual(float(img.mean()), 40 + 12 * 5, delta=6)       # brightness of the 12th frame (within compression error)
        self.assertEqual(self.svc.register_capture(vin["input_id"], frame_index=3)["source"]["frame_index"], 3)
        for bad, code in (({"pts_s": 99}, "capture_out_of_range"), ({}, "bad_request")):
            with self.assertRaises(ServiceError) as cm:
                self.svc.register_capture(vin["input_id"], **bad)
            self.assertEqual(cm.exception.code, code)
        with self.assertRaises(ServiceError) as cm:
            self.svc.register_capture(self.inp["input_id"], pts_s=0)
        self.assertEqual(cm.exception.code, "capture_source_not_supported")

    def test_selected_target_plan(self):
        """Selected-target condition — a box given directly or an object from an earlier run is resolved to a frame and box of this video and pinned in the plan. Objects of another input and photo inputs are refused"""
        if DET is None:
            self.skipTest("no local runtime manifest")
        vin = self._clip()
        def task(tid, value, **kw):
            t = people_task(tid, vin["input_id"])
            t["inputs"] = [{"input_id": vin["input_id"], "kind": "video"}]
            t.pop("aggregate")
            t.update(action="track", conditions=[{"condition_id": "sel", "role_id": "person", "kind": "attribute", "attribute": "selected",
                                                  "operator": "equals", "value": value}],
                     match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "sel"}},
                     output={"kind": "events", "evidence": ["boxes"], "role_id": "person"}, **kw)
            self.svc.put_task(t)
            return self.svc.make_plan(tid)
        out = task("t_sel_box", "box:10,5,40,45@1.5")
        self.assertEqual([n["block"] for n in out["plan"]["nodes"]], ["source.video", "track.video", "select.track", "match.parent", "output.matches"])
        trk = next(n for n in out["plan"]["nodes"] if n["block"] == "track.video")["params"]
        self.assertEqual(trk["select"], {"frame_index": 15, "bbox": [10, 5, 40, 45]})
        sel = next(n for n in out["plan"]["nodes"] if n["block"] == "select.track")
        self.assertEqual((sel["params"]["selection"]["pts_s"], sel["model"]["card_id"]), (1.5, "builtin:selection"))
        # an object from an earlier run: an object found in a capture of this video (fake run record) → the capture's frame number and its box
        cap = self.svc.register_capture(vin["input_id"], pts_s=2.0)
        run = {"run_id": "run_fake_sel", "state": "succeeded", "result": {"data": {"items": [
            {"kind": "detection", "object_ref": {"input_id": cap["input_id"], "frame_index": 0, "object_id": "thing_3"}, "label": "car", "bbox": [4, 6, 30, 40],
             "frame_ref": {"input_id": cap["input_id"], "frame_index": 0, "pts_s": 0, "width": 64, "height": 48}}]}}}
        self.svc.store.get_run = lambda rid, _orig=self.svc.store.get_run: run if rid == "run_fake_sel" else _orig(rid)
        got = self.svc._resolve_selection(self.svc.store.get_input(vin["input_id"]), "run_fake_sel:thing_3")
        self.assertEqual((got["frame_index"], got["bbox"], got["label"], got["from"]["object_id"]), (20, [4, 6, 30, 40], "car", "thing_3"))
        out = task("t_sel_run", "run_fake_sel:thing_3")
        trk = next(n for n in out["plan"]["nodes"] if n["block"] == "track.video")["params"]
        self.assertIn("car", trk["classes"])                                 # the selected object's class is added to the detection targets
        self.assertEqual(self.svc._resolve_selection(self.svc.store.get_input(vin["input_id"]), "run_fake_sel:nope")["error"][0], "selection_not_found")
        other = self._clip(name="other.mp4")
        self.assertEqual(self.svc._resolve_selection(self.svc.store.get_input(other["input_id"]), "run_fake_sel:thing_3")["error"][0], "selection_not_in_input")
        self.assertEqual(task("t_sel_bad", "box:10,5,400,45@1.5")["readiness"]["reasons"][0]["code"], "selection_invalid")

    def test_select_track_block(self):
        """Selected-target verdict: the marked target is true, the rest false; if it was not found in that scene, all unknown (selection_not_found). Incoming attribute verdicts are merged as they are"""
        from tasks.worker import Runner
        objs = [{"object_id": f"p_t{k}", "role_id": "p", "frame_ref": {"input_id": "in_x", "frame_index": 5}, "track_ref": {"input_id": "in_x", "session_id": "r", "track_id": f"t{k}"},
                 **({"selected": True} if k == 2 else {})} for k in (1, 2)]
        node = {"node_id": "sel", "block": "select.track", "model": {"card_id": "builtin:selection", "revision": "iou-1", "runtime": "tracker"},
                "params": {"role_id": "p", "condition_id": "sel", "attribute": "selected", "operator": "equals",
                           "selection": {"frame_index": 5, "pts_s": 1.0, "bbox": [0, 0, 5, 5]}}}
        plan = {"nodes": [{"node_id": "trk", "block": "track.video", "params": {}}, node],
                "edges": [{"from": {"node_id": "trk", "port": "objects"}, "to": {"node_id": "sel", "port": "objects"}}]}
        r = Runner({"plan": plan, "run_id": "r", "input": {}, "evidence_dir": str(self.root / "ev")})
        r.ports[("trk", "objects")] = objs
        r.video_selection = {"matched": True, "iou": 0.82, "track_id": "t2"}
        r.b_select_track(node)
        got = {i["object_id"]: (i["truth"], i.get("score"), i.get("score_kind")) for i in r.ports[("sel", "attributes")]}
        self.assertEqual(got, {"p_t1": ("false", None, None), "p_t2": ("true", 0.82, "heuristic")})
        r.video_selection = {"matched": False}
        r.b_select_track(node)
        self.assertEqual({(i["truth"], i["reason_code"]) for i in r.ports[("sel", "attributes")]}, {("unknown", "selection_not_found")})

    def test_evidence_page_and_streaming_upload(self):
        """Paged evidence list (total · next_cursor); a video upload is read in chunks from the file object and refused at the cap"""
        import io
        from tasks import service as _svc
        refs = [{"evidence_id": f"run_x.e{k}"} for k in range(1, 8)]
        self.svc.evidence_refs = lambda rid: refs
        a = self.svc.evidence_page("run_x", None, 3)
        self.assertEqual(([e["evidence_id"] for e in a["evidence"]], a["total"], a["next_cursor"]), (["run_x.e1", "run_x.e2", "run_x.e3"], 7, "3"))
        b = self.svc.evidence_page("run_x", "6", 3)
        self.assertEqual((len(b["evidence"]), b["next_cursor"]), (1, None))
        self.assertEqual(len(self.svc.evidence_page("run_x")["evidence"]), 7)       # without limit/cursor, everything (same as before)
        with self.assertRaises(ServiceError):
            self.svc.evidence_page("run_x", "abc", 3)
        vin = self._clip(name="up_src.mp4")
        data = (self.svc.store.input_dir(vin["input_id"]) / self.svc.store.get_input(vin["input_id"])["file"]).read_bytes()
        up = self.svc.register_upload_file("clip.mp4", io.BytesIO(data))
        self.assertEqual((up["kind"], up["origin"], up["sha256"], up["size_bytes"]), ("video", "upload", vin["sha256"], len(data)))
        old = _svc.VIDEO_UPLOAD_MAX_BYTES
        _svc.VIDEO_UPLOAD_MAX_BYTES = 100
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.register_upload_file("clip.mp4", io.BytesIO(data))
            self.assertEqual(cm.exception.code, "input_too_large")
        finally:
            _svc.VIDEO_UPLOAD_MAX_BYTES = old
        self.assertFalse(list(self.root.glob("tmp*.mp4")))                    # no temp file is left from a refused upload

    def test_live_session_capture_clip_and_plan(self):
        """A session starts only with consent; a photo at question time and a video of the last N seconds are pinned from the buffer as inputs; a plan on a session input has source.session; turning it off removes the buffer"""
        from tasks import sessions
        vp = self._clip(n=60, fps=10, name="cam.mp4")
        path = str(self.svc.store.input_dir(vp["input_id"]) / self.svc.store.get_input(vp["input_id"])["file"])
        body = {"kind": "camera", "source": {"file": path, "loop": True}, "fps": 10, "buffer_s": 5}
        with self.assertRaises(ServiceError) as cm:
            self.svc.start_session(body)
        self.assertEqual(cm.exception.code, "consent_required")
        try:
            s = self.svc.start_session({**body, "consent": {"capture": True}})["session"]
            sid = s["session_id"]
            self.assertEqual((s["kind"], s["state"], s["width"], s["height"]), ("camera", "active", 64, 48))
            for _ in range(60):
                if (self.svc.get_session(sid).get("buffered") or 0) >= 12:
                    break
                time.sleep(0.1)
            cap = self.svc.register_session_capture(sid)
            self.assertEqual((cap["kind"], cap["origin"], cap["source"]["session_id"], cap["source"]["kind"]), ("image", "capture", sid, "camera"))
            self.assertEqual(cap["source"]["frame_index"], cap["source"]["seq"])
            clip = self.svc.register_session_clip(sid, 1.0)
            self.assertEqual((clip["kind"], clip["origin"], clip["probe"]["frames"]), ("video", "session_clip", len(clip["source"]["seqs"])))
            self.assertGreaterEqual(len(clip["source"]["seqs"]), 5)
            with self.assertRaises(ServiceError) as cm:
                self.svc.register_session_capture(sid, seconds_ago=60)
            self.assertEqual(cm.exception.code, "capture_out_of_range")
            if DET is not None:
                t = people_task("t_live", s["input_id"])
                t["inputs"] = [{"input_id": s["input_id"], "kind": "camera"}]
                t["aggregate"]["scope"] = "unique_tracks"
                self.svc.put_task(t)
                out = self.svc.make_plan("t_live")
                self.assertEqual(out["plan"]["nodes"][0]["block"], "source.session")
                self.assertEqual(out["plan"]["inputs"][0], {"input_id": s["input_id"], "kind": "camera", "session_id": sid})
                self.assertEqual(out["plan"]["nodes"][0]["params"]["duration_s"], 20.0)
                r2 = self.svc.make_plan("t_live", out["plan"]["plan_id"], overrides={"duration_s": 6}, expected_base_revision=1)
                self.assertEqual(r2["plan"]["nodes"][0]["params"]["duration_s"], 6.0)
            spool = Path(self.svc.sessions.spool(sid))
            self.assertTrue(spool.is_dir())
            self.assertEqual(self.svc.stop_session(sid)["session"]["state"], "stopped")
            self.assertFalse(spool.exists())                                  # the memory buffer is deleted
            with self.assertRaises(ServiceError) as cm:
                self.svc.register_session_capture(sid)
            self.assertEqual(cm.exception.code, "session_not_active")
        finally:
            self.svc.sessions.stop_all()
        for kind, src, code in (("screen", {"mode": "nope"}, None), ("tv", {}, "source_invalid"), ("camera", {"device": "abc"}, "source_invalid")):
            with self.assertRaises(sessions.SessionError) as cm:
                sessions.normalize(kind, src)
            if code:
                self.assertEqual(cm.exception.code, code)

    def setUp_quick_blur(self):
        """Quick-answer tests: without a face detection model — pretend a detection model exists, and blurring is a stub that changes nothing"""
        self.svc.face_blur_ready = lambda: True
        self.svc.outbound_blur = lambda img, people=(), force=False: {"faces": 0, "heads": 0, "kept": 0}

    def test_quick_answer_needs_quote_and_consent(self):
        """External LLM quick answer: quote first; nothing is sent without consent and a quote number. The same command gives the same record. A video goes as the file or as scene samples depending on the provider and face blurring"""
        from tasks import quick_answer as qa
        self.setUp_quick_blur()
        calls = []
        old_backend, old_run = qa._backend, qa._run
        gem = (KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.1"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k-test", "gemini-3.6-flash")
        try:
            qa._backend = lambda: (None, KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.2"])
            self.assertEqual(self.svc.quick_answer_quote(self.inp["input_id"], KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.3"])["available"], False)
            qa._backend = lambda: (gem, None)
            qa._run = lambda svc, rec, backend, inp: (calls.append(rec["quick_answer_id"]), rec.update(state="succeeded", answer=KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.4"]), svc.put_quick(rec))
            q = self.svc.quick_answer_quote(self.inp["input_id"], KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.5"])
            self.assertEqual((q["available"], q["mode"], q["provider"], len(q["quote_id"]), q["sends_external"]), (True, "image", "gemini", 64, True))
            body = {"input_id": self.inp["input_id"], "text": KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.6"]}
            for extra, code in (({}, "consent_required"), ({"consent": {"external_send": True}}, "quote_required"),
                                ({"consent": {"external_send": True}, "expected_quote_id": "0" * 64}, "quote_changed")):
                with self.assertRaises(ServiceError) as cm:
                    self.svc.start_quick_answer({**body, **extra})
                self.assertEqual(cm.exception.code, code)
            self.assertEqual(calls, [])                                          # a refused request sends nothing
            ok = {**body, "consent": {"external_send": True}, "expected_quote_id": q["quote_id"], "command_id": "cmd_qa_t"}
            rec = self.svc.start_quick_answer(ok)
            for _ in range(50):
                if self.svc.get_quick_answer(rec["quick_answer_id"])["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(self.svc.start_quick_answer(ok)["quick_answer_id"], rec["quick_answer_id"])
            by = self.svc.get_quick_answer_by_command("cmd_qa_t")                    # when the response was lost, look it up by number (do not send again)
            self.assertEqual((by["quick_answer"]["quick_answer_id"], by["command"]["kind"], by["command"]["receipt"]["quick_answer_id"]),
                             (rec["quick_answer_id"], "quick_answer.start", rec["quick_answer_id"]))
            self.assertEqual(len(calls), 1)
            got = self.svc.get_quick_answer(rec["quick_answer_id"])
            self.assertEqual((got["state"], got["answer"], KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.7"] in got["note"]), ("succeeded", KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.8"], True))
            with self.assertRaises(ServiceError) as cm:
                self.svc.start_quick_answer({**ok, "text": KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.9"]})
            self.assertEqual(cm.exception.code, "command_conflict")
            vin = self._clip(n=50, fps=10, name="qa.mp4")                       # video: with face blurring (default) Gemini also gets scene samples; without blurring, the file as is
            q1 = self.svc.quick_answer_quote(vin["input_id"], KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.10"])
            self.assertEqual((q1["mode"], q1["face_blur"]["applied"]), ("frames", True))
            old_pol = self.svc.face_blur_policy
            self.svc.face_blur_policy = lambda: {**old_pol(), "out_general": False}
            try:
                q0 = self.svc.quick_answer_quote(vin["input_id"], KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.11"])
                self.assertEqual((q0["mode"], q0["face_blur"]["applied"]), ("video", False))
                self.assertNotEqual(q0["quote_id"], q1["quote_id"])            # whether blurring is on is part of the quote number — if it changes in between, quote_changed
            finally:
                self.svc.face_blur_policy = old_pol
            qa._backend = lambda: ((KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.12"], "https://api.openai.com/v1/chat/completions", "k-test", "gpt-5.4-mini"), None)
            q2 = self.svc.quick_answer_quote(vin["input_id"], KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.13"])
            self.assertEqual((q2["mode"], q2["provider"]), ("frames", "openai"))
            self.assertIn(KO["PlannerChecks.test_quick_answer_needs_quote_and_consent.14"], q2["what_is_sent"])
        finally:
            qa._backend, qa._run = old_backend, old_run

    def test_found_model_is_used_before_open_vocabulary(self):
        """When the model library has a registered (found) detection model, non-COCO targets use that model (detect.hf). An unknown license is not blocked but shown as is.
        If the user chooses open vocabulary, that is used. Without a registration, open vocabulary."""
        if DET is None:
            self.skipTest("no local runtime manifest")
        from tasks import model_library as ml
        old = os.environ.get("EFANTAS_EXTRA_MODELS")
        os.environ["EFANTAS_EXTRA_MODELS"] = str(self.root / "extra.json")
        try:
            self.svc.put_task(people_task("t_ph0", self.inp["input_id"], concept="pothole"))
            self.assertEqual(self.svc.make_plan("t_ph0")["plan"]["nodes"][1]["block"], "detect.open")
            ml._save([{"card_id": "hf:someone/detr-pothole", "source": "hf", "hf_id": "someone/detr-pothole", "revision": "a" * 40, "model_type": "detr",
                       "license": None, "label_map": {"LABEL_0": "pothole"}, "label_map_basis": KO["PlannerChecks.test_found_model_is_used_before_open_vocabulary.2"], "classes": ["pothole"], "score_min": 0.5,
                       "installed_at": "2026-10-10T00:00:00Z"}])
            self.svc.put_task(people_task("t_ph1", self.inp["input_id"], concept="Potholes"))
            out = self.svc.make_plan("t_ph1")
            det = out["plan"]["nodes"][1]
            self.assertEqual((det["block"], det["params"]["concepts"], det["model"]["card_id"], det["model"]["revision"]),
                             ("detect.hf", ["pothole"], "hf:someone/detr-pothole", "a" * 40))
            self.assertEqual(out["readiness"]["state"], "needs_setup")            # the weights are not in the cache — they are not downloaded during a run
            lic = out["plan"]["licenses"][0]
            self.assertEqual((lic["license"], lic["commercial_use"]), ("unknown", "unknown"))
            self.assertIn(KO["PlannerChecks.test_found_model_is_used_before_open_vocabulary.3"], out["plan"]["quality"]["scope"])
            r2 = self.svc.make_plan("t_ph1", out["plan"]["plan_id"], overrides={"detector": "open"}, expected_base_revision=1)
            self.assertEqual(r2["plan"]["nodes"][1]["block"], "detect.open")
            self.assertEqual([d["classes"] for d in self.svc.capabilities()["model_library"]["installed"]], [["pothole"]])
            with self.assertRaises(ServiceError) as cm:
                self.svc.install_extra_model({"card_id": "hf:someone/detr-pothole", "concept": "pothole"})
            self.assertEqual(cm.exception.code, "consent_required")
            self.assertEqual(self.svc.remove_extra_model("hf:someone/detr-pothole"), {"removed": "hf:someone/detr-pothole"})
        finally:
            if old is None:
                os.environ.pop("EFANTAS_EXTRA_MODELS", None)
            else:
                os.environ["EFANTAS_EXTRA_MODELS"] = old

    def test_example_condition_plan_and_block(self):
        """Example condition — the reference picture (a photo input) is pinned in the plan with its content hash, and targets are found by resemblance instead of by name. People, video references and the input itself are refused.
        The verdict uses similarity thresholds (true at 0.55 or above · false below 0.45 · unknown in between) and the score kind is similarity"""
        if DET is None:
            self.skipTest("no local runtime manifest")
        import cv2
        rp = self.root / "ref.png"
        cv2.imwrite(str(rp), np.full((40, 40, 3), 30, np.uint8))
        ref = self.svc.register_path(str(rp))
        def task(tid, value, inp=None, concept="mascot", **kw):
            inp = inp or self.inp
            t = people_task(tid, inp["input_id"], concept=concept)
            t["inputs"] = [{"input_id": inp["input_id"], "kind": inp["kind"]}]
            t.pop("aggregate")
            t.update(action="find", conditions=[{"condition_id": "ex", "role_id": "person", "kind": "attribute", "attribute": "example",
                                                 "operator": "equals", "value": value}],
                     match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "ex"}},
                     output={"kind": "answer", "evidence": ["boxes"], "role_id": "person"}, **kw)
            self.svc.put_task(t)
            return self.svc.make_plan(tid)
        out = task("t_ex1", ref["input_id"])
        self.assertEqual([n["block"] for n in out["plan"]["nodes"]], ["source.image", "detect.example", "objects.deduplicate", "attribute.example", "match.parent", "output.matches"])
        det = out["plan"]["nodes"][1]["params"]
        self.assertEqual((det["example"], det["sim_min"], det["label"]), ({"input_id": ref["input_id"], "sha256": ref["sha256"]}, 0.45, "mascot"))
        exa = next(n for n in out["plan"]["nodes"] if n["block"] == "attribute.example")
        self.assertEqual((exa["params"]["true_min"], exa["params"]["false_max"], exa["params"]["margin"], exa["model"]["card_id"]),
                         (0.55, 0.45, 0.15, "builtin:example-similarity"))
        self.assertIn(KO["PlannerChecks.test_example_condition_plan_and_block.2"], out["plan"]["quality"]["scope"])
        self.assertFalse(out["plan"]["quality"]["confirmed"])
        self.assertEqual(task("t_ex2", ref["input_id"] + "#4,4,36,36")["plan"]["nodes"][1]["params"]["example"]["bbox"], [4, 4, 36, 36])
        code = lambda o: o["readiness"]["reasons"][0]["code"]
        self.assertEqual(code(task("t_ex3", ref["input_id"] + "#4,4,360,36")), "example_invalid")       # region outside the picture
        self.assertEqual(code(task("t_ex4", "in_nope")), "example_not_found")
        self.assertEqual(code(task("t_ex5", self.inp["input_id"])), "example_invalid")                # the input being searched itself
        self.assertEqual(code(task("t_ex6", ref["input_id"], concept=KO["PlannerChecks.test_example_condition_plan_and_block.3"])), "example_person_not_supported")
        vin = self._clip()
        self.assertEqual(code(task("t_ex7", vin["input_id"])), "example_invalid")                     # references are photos only
        vout = task("t_ex8", ref["input_id"], inp=vin)
        self.assertEqual([n["block"] for n in vout["plan"]["nodes"]], ["source.video", "track.video", "attribute.example", "match.parent", "output.matches"])
        trk = vout["plan"]["nodes"][1]["params"]
        self.assertEqual((trk["detector"], trk["score_min"], trk["example"]["input_id"]), ("example", 0.45, ref["input_id"]))
        self.assertIn("example", self.svc.capabilities()["special_conditions"])
        # verdict block: with a clear target, weak candidates are false and ones above the threshold but far less similar are unknown; without a clear target, ambiguous ones are unknown. Video uses the median of observations
        from tasks.worker import Runner
        node = {"node_id": "exa", "block": "attribute.example", "model": exa["model"],
                "params": {"role_id": "p", "condition_id": "ex", "attribute": "example", "operator": "equals", "true_min": 0.55, "false_max": 0.45, "margin": 0.15}}
        fr = {"input_id": "in_x", "frame_index": 0}
        plan = {"nodes": [{"node_id": "det", "block": "detect.example", "params": {}}, node],
                "edges": [{"from": {"node_id": "det", "port": "objects"}, "to": {"node_id": "exa", "port": "objects"}}]}
        def judge(sims):
            r = Runner({"plan": plan, "run_id": "r", "input": {}, "evidence_dir": str(self.root / "ev")})
            r.ports[("det", "objects")] = [{"object_id": f"p_{k + 1}", "role_id": "p", "frame_ref": fr, "score": v if not isinstance(v, list) else v[0],
                                            **({"_obs": [{"score": x} for x in v]} if isinstance(v, list) else {"similarity": v})} for k, v in enumerate(sims)]
            r.b_attribute_example(node)
            return [(i["truth"], i.get("reason_code"), i["score_kind"]) for i in r.ports[("exa", "attributes")]]
        self.assertEqual(judge([0.82, 0.74, 0.58, 0.5]), [("true", "unmeasured", "similarity"), ("true", "unmeasured", "similarity"),
                                                         ("unknown", "example_weaker_match", "similarity"), ("false", None, "similarity")])
        self.assertEqual(judge([0.53, 0.47]), [("unknown", "example_similarity_unsure", "similarity")] * 2)
        self.assertEqual(judge([[0.61, 0.58, 0.47], [0.5, 0.52]]), [("true", "unmeasured", "similarity"), ("false", None, "similarity")])

    def _fake_faces(self, faces):
        """Fake engine that runs without a face model: detect → a preset list of faces, embed → the face's 'vec'"""
        class Eng:
            def detect(self, img, sides=(1280,), score_min=0.6):
                return [dict(f) for f in faces]
            def embed(self, img, row):
                v = np.asarray(row, np.float32)
                return v / (float(np.linalg.norm(v)) or 1.0)
            def aligned(self, img, row):
                return np.zeros((112, 112, 3), np.uint8)
            def blur(self, img, fs, keep=()):
                return 0
        self.svc.identity._engine = Eng()

    def test_identity_is_off_by_default_and_needs_consent(self):
        """Real-person identification is off by default — even with a condition no plan is made (policy_identity_disabled). Turning it on needs consent to the terms version; references carry a source note.
        Turning it off deletes the references. The audit log stays, and the status for external tools has no labels or sources."""
        if DET is None:
            self.skipTest("no local runtime manifest")
        from tasks import identity as idn
        def task(tid, value, inp=None, concept=KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.task.1"], **kw):
            inp = inp or self.inp
            t = people_task(tid, inp["input_id"], concept=concept)
            t["inputs"] = [{"input_id": inp["input_id"], "kind": inp["kind"]}]
            t.update(conditions=[{"condition_id": "who", "role_id": "person", "kind": "attribute", "attribute": "identity", "operator": "equals", "value": value}],
                     match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "who"}}, **kw)
            self.svc.put_task(t)
            return self.svc.make_plan(tid)
        code = lambda o: o["readiness"]["reasons"][0]["code"]
        st = self.svc.identity_status()["identity"]
        self.assertEqual((st["enabled"], st["realtime_enabled"], st["retention_days"], st["blur_others"], st["audit"]), (False, False, 7, True, "always_on"))
        out = task("t_id0", "person_0123456789ab")
        self.assertEqual((out["plan"], out["readiness"]["state"], code(out)), (None, "unsupported", "policy_identity_disabled"))
        for body in ({"enabled": True}, {"enabled": True, "consent": {"identity": True, "terms_version": "v0.0"}}, {"enabled": True, "consent": {"identity": "yes"}}):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_settings(body)
            self.assertEqual(cm.exception.code, "consent_required")
        with self.assertRaises(ServiceError) as cm:                              # while it is off, references cannot be added either
            self.svc.identity_add_reference({"input_id": self.inp["input_id"], "source_note": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.2"], "label": "A"})
        self.assertEqual(cm.exception.code, "policy_identity_disabled")
        ok = {"identity": True, "terms_version": idn.TERMS_VERSION}
        self.assertTrue(self.svc.identity_settings({"enabled": True, "consent": ok})["identity"]["enabled"])
        with self.assertRaises(ServiceError) as cm:                              # real time needs separate consent
            self.svc.identity_settings({"realtime_enabled": True, "consent": ok})
        self.assertEqual(cm.exception.code, "consent_required")
        face = {"bbox": [20, 4, 44, 30], "score": 0.95, "px": 80, "row": [1.0, 0.0, 0.0, 0.0]}
        self._fake_faces([face])
        for body, want in (({"input_id": self.inp["input_id"], "label": "A"}, "source_note_required"),
                           ({"input_id": self.inp["input_id"], "source_note": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.3"]}, "bad_request")):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_add_reference(body)
            self.assertEqual(cm.exception.code, want)
        self._fake_faces([face, {**face, "bbox": [2, 2, 12, 12]}])
        with self.assertRaises(ServiceError) as cm:                              # with two faces, the user is asked to choose
            self.svc.identity_add_reference({"input_id": self.inp["input_id"], "source_note": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.4"], "label": "A"})
        self.assertEqual((cm.exception.code, len(cm.exception.details["faces"])), ("reference_face_ambiguous", 2))
        self._fake_faces([{**face, "px": 40}])
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_add_reference({"input_id": self.inp["input_id"], "source_note": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.5"], "label": "A"})
        self.assertEqual(cm.exception.code, "reference_face_too_small")
        self._fake_faces([face])
        import cv2
        rp = self.root / "refphoto.png"
        cv2.imwrite(str(rp), np.full((60, 60, 3), 90, np.uint8))
        rin = self.svc.register_path(str(rp))
        person, status = self.svc.identity_add_reference({"input_id": rin["input_id"], "source_note": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.6"], "label": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.7"]})
        pid = person["person"]["person_id"]
        self.assertEqual((status, person["person"]["label"], person["person"]["references"][0]["image_sha256"]), (201, KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.8"], rin["sha256"]))
        self.assertTrue(person["input_removed"] and self.svc.store.get_input(rin["input_id"]) is None)   # the photo input used as a reference is not kept
        pdir = self.root / "identity" / "persons" / pid
        self.assertEqual(sorted(f.suffix for f in pdir.iterdir()), [".jpg", ".json", ".npy"])   # only the face crop, features and metadata — the original photo is not copied
        pub = self.svc.identity_status(private=False)["identity"]["persons"][0]
        self.assertTrue("label" not in pub and "source_note" not in pub["references"][0])
        self.assertEqual([p["person_id"] for p in self.svc.capabilities()["identity"]["persons"]], [pid])
        # plan: photo and video, only for person roles, real time separately
        old = idn.models_status
        idn.models_status = lambda: {"ready": True}
        try:
            out = task("t_id1", pid)
            self.assertEqual([n["block"] for n in out["plan"]["nodes"]],
                             ["source.image", "detect", "objects.deduplicate", "identity.face", "match.parent", "objects.filter", "aggregate.count", "output.matches"])
            node = next(n for n in out["plan"]["nodes"] if n["block"] == "identity.face")
            self.assertEqual((node["params"]["person_id"], node["params"]["true_min"], node["params"]["terms_version"], node["model"]["card_id"],
                              node["params"]["reference_rule"]), (pid, idn.TRUE_MIN, idn.TERMS_VERSION, "hf:opencv/face_recognition_sface", "max"))
            self.assertNotIn(KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.9"], json.dumps(out["plan"], ensure_ascii=False))            # the plan has no label
            self.assertTrue({"hf:opencv/face_detection_yunet", "hf:opencv/face_recognition_sface"} <= {l["card_id"] for l in out["plan"]["licenses"]})
            self.assertIn(KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.10"], out["plan"]["quality"]["scope"])
            self.assertEqual({l["card_id"]: l["commercial_use"] for l in out["plan"]["licenses"] if "opencv" in l["card_id"]},
                             {"hf:opencv/face_detection_yunet": "allowed", "hf:opencv/face_recognition_sface": "unknown"})   # if the training data is not on the card, 'needs checking'
            self.assertEqual(code(task("t_id2", pid, concept="car")), "condition_not_supported")
            self.assertEqual(code(task("t_id3", "person_ffffffffffff")), "identity_reference_not_found")
            vin = self._clip()
            vout = task("t_id4", pid, inp=vin, aggregate={"kind": "count", "of": "person", "scope": "appearances"})
            self.assertEqual([n["block"] for n in vout["plan"]["nodes"]],
                             ["source.video", "track.video", "identity.face", "match.parent", "objects.filter", "aggregate.count", "output.matches"])
            self.assertEqual(vout["plan"]["nodes"][1]["params"]["faces"], {"min_px": idn.FACE_MIN_PX, "keep": 8})
            self.assertEqual(self.svc._resolve_identity(pid, live=True)["error"][0], "policy_identity_realtime_disabled")
        finally:
            idn.models_status = old
        # deleted after the retention period · turning it off deletes everything · the audit log stays
        meta = json.loads((pdir / "meta.json").read_text())
        meta["expires_at"] = "2020-01-01T00:00:00Z"
        (pdir / "meta.json").write_text(json.dumps(meta))
        self.assertEqual(self.svc.identity.purge()["persons"], [pid])
        self.assertFalse(pdir.exists())
        kept = self.svc.identity_add_reference({"input_id": self.inp["input_id"], "source_note": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.11"], "label": KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.12"]})[0]
        self.assertFalse(kept["input_removed"])                                   # an input that another task uses is not deleted
        off = self.svc.identity_settings({"enabled": False})
        self.assertEqual((off["persons_removed"], off["identity"]["enabled"], off["identity"]["persons"]), (1, False, []))
        self.assertEqual(code(task("t_id5", pid)), "policy_identity_disabled")
        events = [a["event"] for a in self.svc.identity_audit()["audit"]][::-1]
        self.assertEqual(events, ["identity_enabled", "reference_added", "person_removed", "reference_added", "identity_disabled"])
        self.assertNotIn(KO["PlannerChecks.test_identity_is_off_by_default_and_needs_consent.13"], (self.root / "identity" / "audit.jsonl").read_text())            # the audit log has no label or source note

    def test_person_photo_collection_needs_typed_consent_and_human_choice(self):
        """Collecting person photos from the internet: off by default · turns on only when person identification is on and the confirmation phrase is typed · of the candidates, only faces the user picks become references ·
        groups of photos that resemble each other are only reported · turning it off deletes the collected references · queries and history stay in the audit log · internal network addresses are not accepted"""
        from tasks import identity as idn, identity_collect as col, identity_terms as terms
        ok = {"identity": True, "terms_version": idn.TERMS_VERSION}
        cok = {"collect": True, "terms_version": idn.TERMS_VERSION, "typed": terms.TYPED_CONFIRM}
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_collection_start({"query": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.1"]})
        self.assertEqual(cm.exception.code, "policy_identity_disabled")
        with self.assertRaises(ServiceError) as cm:                              # collection cannot be turned on while person identification is off
            self.svc.identity_settings({"collect_enabled": True, "consent": cok})
        self.assertEqual(cm.exception.code, "policy_identity_disabled")
        self.svc.identity_settings({"enabled": True, "consent": ok})
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_collection_start({"query": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.2"]})
        self.assertEqual(cm.exception.code, "policy_collect_disabled")
        for consent in (ok, {"collect": True, "terms_version": idn.TERMS_VERSION}, {**cok, "typed": "yes"}, {**cok, "terms_version": "v0.1"}):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_settings({"collect_enabled": True, "consent": consent})
            self.assertEqual((cm.exception.code, cm.exception.details["typed"]), ("consent_required", terms.TYPED_CONFIRM))
            self.assertIn(KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.3"], " ".join(cm.exception.details["consent_text"]["responsibility"]))
        st = self.svc.identity_settings({"collect_enabled": True, "consent": cok})["identity"]
        self.assertTrue(st["collect_enabled"] and st["collect_consent"]["typed"])
        # fake search provider, download and face engine (no network, no model): photos 1–3 are the same person, 4 is another person, 5 is a copy of photo 1
        vec = {1: [1, 0.6, 0, 0], 2: [1, 0, 0.6, 0], 3: [1, -0.6, 0, 0], 4: [0, 0, 0, 1], 5: [1, 0.6, 0, 0]}
        class Eng:
            def detect(self, img, sides=(1280,), score_min=0.6):
                return [{"bbox": [60, 40, 140, 130], "score": 0.95, "px": 80, "clipped": False, "row": vec[int(img[0, 0, 0])]}]
            def embed(self, img, row):
                v = np.asarray(row, np.float32)
                return v / float(np.linalg.norm(v))
            def aligned(self, img, row):
                return np.zeros((112, 112, 3), np.uint8)
        self.svc.identity._engine = Eng()
        old = (col.SEARCHERS, col._fetch, col._decode)
        col.SEARCHERS = {**col.SEARCHERS, "commons": lambda q, n: [{"provider": "commons", "image_url": f"https://example.org/{k}.jpg", "thumb_url": f"https://example.org/{k}.jpg",
                                                                    "page_url": f"https://example.org/page/{k}", "title": f"photo {k}", "license": "CC BY 4.0", "creator": "x"}
                                                                   for k in (1, 2, 3, 4, 5)]}
        col._fetch = lambda url: f"IMG{url.rsplit('/', 1)[1][0]}".encode()
        col._decode = lambda data: np.full((200, 200, 3), int(data[3:4]), np.uint8)
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_collection_start({"query": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.4"], "providers": ["naver"]})
            self.assertEqual(cm.exception.code, "bad_request")
            out, status = self.svc.identity_collection_start({"query": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.5"], "providers": ["commons"]})
            cid = out["collection"]["collection_id"]
            self.assertEqual((status, out["collection"]["state"]), (202, "running"))
            for _ in range(100):
                c = self.svc.identity_collection(cid)["collection"]
                if c["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual((c["state"], c["candidate_count"], c["progress"]["commons"]["with_face"]), ("ready", 5, 5))
            by = {x["title"]: x for x in c["candidates"]}
            self.assertEqual({t: x["suggested_face_index"] for t, x in by.items()}, {"photo 1": 0, "photo 2": 0, "photo 3": 0, "photo 4": None, "photo 5": 0})
            dup = by["photo 5"] if "near_duplicate_of" in by["photo 5"] else by["photo 1"]
            self.assertIn("near_duplicate_of", dup)                                 # copies of the same photo are flagged and not counted as supporting photos
            self.assertEqual(by["photo 2"]["faces"][0]["support"], 2)
            self.assertEqual(self.svc.identity_status()["identity"]["persons"], [])    # candidates are not references yet
            for body, code in (({}, "selection_required"), ({"select": []}, "selection_required"), ({"select": [{"candidate_id": "c999"}], "label": "A"}, "bad_request"),
                               ({"select": [{"candidate_id": by["photo 2"]["candidate_id"]}]}, "bad_request")):          # no label
                with self.assertRaises(ServiceError) as cm:
                    self.svc.identity_collection_confirm(cid, body)
                self.assertEqual(cm.exception.code, code)
            pick = [{"candidate_id": by["photo 2"]["candidate_id"]}, {"candidate_id": by["photo 3"]["candidate_id"], "face_index": 0}]
            done, status = self.svc.identity_collection_confirm(cid, {"select": pick, "label": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.6"]})
            refs = done["person"]["references"]
            self.assertEqual((status, done["selected"], [r["origin"] for r in refs], refs[0]["provider"]), (201, 2, ["collected", "collected"], "commons"))
            self.assertIn("https://example.org/page/", refs[0]["source_url"])
            self.assertFalse((self.root / "identity" / "collections" / cid).exists())       # candidates that were not picked are not kept
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_collection(cid)
            self.assertEqual(cm.exception.code, "collection_not_found")
            # collected references are not used for real-time (camera/screen) identification by default — only with separate consent (typing the confirmation phrase). Recorded videos and photos as before
            pid = done["person"]["person_id"]
            rt = {"realtime": True, "terms_version": idn.TERMS_VERSION}
            xrt = {"collected_realtime": True, "terms_version": idn.TERMS_VERSION, "typed": terms.TYPED_CONFIRM}
            with self.assertRaises(ServiceError) as cm:                              # cannot be turned on while real time is off
                self.svc.identity_settings({"collected_realtime_enabled": True, "consent": xrt})
            self.assertEqual(cm.exception.code, "policy_identity_realtime_disabled")
            self.svc.identity_settings({"realtime_enabled": True, "consent": rt})
            self.assertEqual(self.svc._resolve_identity(pid, live=True)["error"][0], "policy_identity_collected_realtime_disabled")
            self.assertEqual(len(self.svc._resolve_identity(pid, live=False)["references"]), 2)
            # after adding one reference the user put in directly, real time uses only that reference
            self.svc.identity._engine = Eng()
            import cv2
            rp = self.root / "own.png"
            cv2.imwrite(str(rp), np.full((60, 60, 3), 1, np.uint8))
            rin = self.svc.register_path(str(rp))
            self.svc.identity_add_reference({"input_id": rin["input_id"], "source_note": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.7"], "person_id": done["person"]["person_id"]})
            got = self.svc._resolve_identity(pid, live=True)
            self.assertEqual((len(got["references"]), got["collected_excluded"]), (1, 2))
            for consent in (rt, {"collected_realtime": True, "terms_version": idn.TERMS_VERSION}):     # real-time consent alone, without the confirmation phrase, is not enough
                with self.assertRaises(ServiceError) as cm:
                    self.svc.identity_settings({"collected_realtime_enabled": True, "consent": consent})
                self.assertEqual((cm.exception.code, cm.exception.details["consent_text"]["appendix"]), ("consent_required", "A-4"))
            self.assertTrue(self.svc.identity_settings({"collected_realtime_enabled": True, "consent": xrt})["identity"]["collected_realtime_enabled"])
            got = self.svc._resolve_identity(pid, live=True)
            self.assertEqual((len(got["references"]), got["collected_excluded"]), (3, 0))
            off_rt = self.svc.identity_settings({"realtime_enabled": False})["identity"]       # turning real time off turns this off too
            self.assertEqual((off_rt["realtime_enabled"], off_rt["collected_realtime_enabled"]), (False, False))
            # turning collection off: only collected references are deleted, references added directly stay
            out2, _ = self.svc.identity_collection_start({"query": KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.8"], "providers": ["commons"]})
            for _ in range(100):
                if self.svc.identity_collection(out2["collection"]["collection_id"])["collection"]["state"] != "running":
                    break
                time.sleep(0.05)
            off = self.svc.identity_settings({"collect_enabled": False})
            self.assertEqual(off["collected_removed"], {"collections_removed": 1, "collected_references_removed": 2, "collected_persons_removed": 0})
            left = self.svc.identity_status()["identity"]["persons"][0]["references"]
            self.assertEqual([r["origin"] for r in left], ["user"])
            events = [a["event"] for a in self.svc.identity_audit()["audit"]][::-1]
            for ev in ("identity_collect_enabled", "collection_started", "collection_finished", "collection_confirmed", "collection_discarded", "identity_collect_disabled",
                       "identity_collected_realtime_enabled", "identity_collected_realtime_disabled"):
                self.assertIn(ev, events)
            started = next(a for a in self.svc.identity_audit()["audit"][::-1] if a["event"] == "collection_started")
            self.assertEqual((started["query"], started["providers"]), (KO["PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.9"], ["commons"]))   # the query stays in the audit log
        finally:
            col.SEARCHERS, col._fetch, col._decode = old
        lan = "http://" + ".".join(("192", "168", "0", "10")) + "/a.jpg"                               # an internal network address (assembled so the public-copy check does not catch the address text)
        for bad in ("http://127.0.0.1/a.jpg", lan, "http://localhost/a.jpg", "file:///etc/passwd", "https://user:pw@example.org/a.jpg",
                    "http://[::1]/a.jpg", "https://example.org:8443/a.jpg"):
            with self.assertRaises(idn.IdentityError) as cm:
                col._safe_url(bad)
            self.assertEqual(cm.exception.code, "url_not_allowed", bad)
        self.assertEqual([p["provider"] for p in col.providers()], ["wikidata", "commons", "openverse", "brave", "urls"])
        # Brave image search response (shape of a real response, 2026-10-10) → candidate rows. The key goes only in the request header
        sent, old_b = [], (col._get_json, col._brave_key)
        col._brave_key = lambda: "BSA_test_key_value"
        col._get_json = lambda url, params, headers=None: (sent.append((url, dict(params), dict(headers or {}))), {"type": "images", "query": {"original": "x"}, "results": [
            {"type": "image_result", "title": "t1", "url": "https://site.example/page", "source": "site.example", "thumbnail": {"src": "https://imgs.search.brave.com/a", "width": 500, "height": 400},
             "properties": {"url": "https://site.example/img/a.jpg", "width": 1200, "height": 900}, "confidence": "high"},
            {"type": "image_result", "title": "no image", "url": "https://site.example/p2", "source": "site.example", "thumbnail": {}, "properties": {}}]})[1]
        try:
            rows = col._brave("x", 10)
            self.assertEqual([(r["provider"], r["image_url"], r["thumb_url"], r["page_url"], r["creator"]) for r in rows],
                             [("brave", "https://site.example/img/a.jpg", "https://imgs.search.brave.com/a", "https://site.example/page", "site.example")])
            self.assertEqual((sent[0][2]["X-Subscription-Token"], sent[0][1]["safesearch"]), ("BSA_test_key_value", "strict"))
            self.assertNotIn("BSA_test_key_value", json.dumps(rows))
        finally:
            col._get_json, col._brave_key = old_b
        root = Path(__file__).resolve().parents[3]
        self.assertTrue((root / terms.terms_document()).is_file())                                  # the terms document the server points to actually exists in this install (TERMS.md in the public copy)
        doc = (root / terms.terms_document()).read_text(encoding="utf-8")                           # that document has every consent phrase of the current version — in the public copy, a pre-publication gate
        for kind in terms.CONSENTS:
            for line in terms.lines(kind):
                self.assertIn(line, doc, kind)
            self.assertIn(f"{KO['PlannerChecks.test_person_photo_collection_needs_typed_consent_and_human_choice.10']}{terms.TERMS_VERSION})", terms.CONSENTS[kind]["checkbox"], kind)
        import re
        self.assertEqual(re.findall(r"<!--\s*efantas-terms-version:\s*(\S+?)\s*-->", doc), [terms.TERMS_VERSION])   # exactly one version mark, equal to the server's version (same rule as the export gate)
        pub = root / "docs" / "public" / "TERMS.md"                                                 # public copy — PENDING_PUBLIC equals exactly the consents not fully carried in it
        if pub.is_file():
            ptext = pub.read_text(encoding="utf-8")
            for kind in terms.CONSENTS:
                missing = [line for line in terms.lines(kind) if line not in ptext]
                self.assertEqual(bool(missing), kind in terms.PENDING_PUBLIC,
                                 f"{kind}: " + ("not all of it is in the public document — put it in PENDING_PUBLIC" if missing else "all of it is in the public document — take it out of PENDING_PUBLIC"))
        mcp = (Path(__file__).resolve().parents[1] / "mcp_server.py").read_text(encoding="utf-8")       # MCP has no path to turn on, collect or approve
        for path in ("/identity/settings", "/identity/collections", "/identity/persons"):
            self.assertNotIn(path, mcp)

    def test_face_safe_evidence_never_falls_back_to_the_original(self):
        """When a face-blurred copy is needed but missing, it is an error — it does not fall back to the original. Delivery modes (face_blur.py): app screen (default) · outbound (formerly identity) · strict.
        Person identification runs: an error without a copy (app screen too — a display copy that does not know what was blurred is not served). Other runs: when blurring is needed the copy is made now, and if it cannot be made (no model, failure), an error.
        The response info tells whether it was applied and the hash of the file served."""
        import cv2
        from tasks import identity as idn
        from tasks.store import new_id
        def evidence(identity_run: bool, with_anon: bool = False):
            rid = new_id("run")
            self.svc.store.put_run({"run_id": rid, "state": "succeeded"})    # evidence goes out only when a run record exists
            d = self.svc.store.run_dir(rid) / "evidence"
            d.mkdir(parents=True)
            cv2.imwrite(str(d / f"{rid}.e1.jpg"), np.full((40, 60, 3), 200, np.uint8))
            if with_anon:
                cv2.imwrite(str(d / f"{rid}.e1.anon.jpg"), np.full((40, 60, 3), 90, np.uint8))
                (d / f"{rid}.e1.anon.json").write_text('{"faces_blurred": 3, "generated": "run"}')
            kinds[rid] = identity_run
            return f"{rid}.e1", d / f"{rid}.e1.jpg"
        kinds, old_node = {}, self.svc._identity_node
        self.svc._identity_node = lambda run_id: ({"block": "identity.face"} if kinds.get(run_id) else None)
        class Blur:
            def detect(self, img, sides=(1280,), score_min=0.6, upscale=False):
                return [{"bbox": [10, 5, 30, 25]}]
            def blur(self, img, faces, keep=()):
                img[5:25, 10:30] = 0
                return len(faces)
        self.svc._evidence_kind = lambda run_id: "identity" if kinds.get(run_id) else "general"   # fake run kind (runs whose plan cannot be read are covered by FaceBlurNoGpu)
        try:
            ev, orig = evidence(identity_run=True)                              # identification run without a copy → error (the original is not served)
            for mode in ("strict", "identity", "outbound", None, "app"):        # app screen too: a display copy without a side record does not know what was blurred
                with self.assertRaises(ServiceError) as cm:
                    self.svc.evidence_get(ev, mode)
                self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.details["reason"], cm.exception.details["original_returned"]),
                                 ("face_safe_unavailable", 409, "anonymized_copy_missing", False), mode)
            with self.assertRaises(ServiceError):
                self.svc.evidence_file(ev, face_safe=True)
            p, info = self.svc.evidence_get(ev, "original")                    # mode used only inside the server — the original as is
            self.assertEqual((p, info["face_safe"], info["source"], info["identity_run"]), (orig, "not_requested", "original", True))
            ev, orig = evidence(identity_run=True, with_anon=True)              # a copy exists → outbound gets the copy and its hash
            p, info = self.svc.evidence_get(ev, "identity")
            self.assertEqual((p.name, info["face_safe"], info["face_blur"], info["source"], info["faces_blurred"], info["sha256"]),
                             (ev + ".anon.jpg", "applied", "all", "stored", 3, contract.sha256_file(p)))
            self.assertNotEqual(info["sha256"], contract.sha256_file(orig))
            p, info = self.svc.evidence_get(ev)                                 # app screen: an old side record (non-target faces were blurred) · target faces are kept by default → display copy
            self.assertEqual((p, info["face_blur"], info["face_blur_rule"], info["face_safe"]), (orig, "partial", "app_identity", "not_requested"))
            ev, orig = evidence(identity_run=False)                             # other runs: original as is; outbound and app screen are blurred by default (made now)
            p, info = self.svc.evidence_get(ev, "original")
            self.assertEqual((p, info["face_safe"], info["face_blur"]), (orig, "not_requested", "none"))
            self.svc._blur_engine = Blur()
            p, info = self.svc.evidence_get(ev, "strict")
            self.assertEqual((p.name, info["face_safe"], info["source"], info["faces_blurred"]), (ev + ".anon.jpg", "applied", "generated", 1))
            self.assertEqual(int(cv2.imread(str(p))[15, 20, 0]), 0)                # the face area is covered
            self.assertEqual(self.svc.evidence_get(ev, "strict")[1]["source"], "stored")   # from the second time on, the stored copy
            for mode, rule in ((None, "app_general"), ("outbound", "out_general"), ("identity", "out_general")):   # default settings: a blurred copy for both app screen and outbound
                p, info = self.svc.evidence_get(ev, mode)
                self.assertEqual((p.name, info["face_blur"], info["face_blur_rule"]), (ev + ".anon.jpg", "all", rule), mode)
            old_pol = self.svc.face_blur_policy
            self.svc.face_blur_policy = lambda: {**old_pol(), "app_general": False, "out_general": False}   # settings with blurring off (consent is covered by the settings test)
            try:
                self.assertEqual(self.svc.evidence_get(ev)[0], orig)
                self.assertEqual(self.svc.evidence_get(ev, "outbound")[1]["face_safe"], "not_applicable")
                self.assertEqual(self.svc.evidence_get(ev, "strict")[0].name, ev + ".anon.jpg")   # strict gives the blurred copy regardless of settings
            finally:
                self.svc.face_blur_policy = old_pol
            ev, orig = evidence(identity_run=False)                             # without a face model, an error — no fallback to the original
            self.svc._blur_engine, old_engine = None, idn.FaceEngine
            def no_models(*a, **k):
                raise idn.IdentityError("model_artifact_missing", KO["PlannerChecks.test_face_safe_evidence_never_falls_back_to_the_original.no_models.1"], 409)
            idn.FaceEngine = no_models
            try:
                for mode in ("strict", None, "outbound"):
                    with self.assertRaises(ServiceError) as cm:
                        self.svc.evidence_get(ev, mode)
                    self.assertEqual((cm.exception.code, cm.exception.details["reason"], cm.exception.details["original_returned"]),
                                     ("face_safe_unavailable", "models_missing", False), mode)
                self.assertFalse((orig.parent / (ev + ".anon.jpg")).exists())
            finally:
                idn.FaceEngine = old_engine
            for bad in ("yes", "1", "orig"):                                    # the service accepts names only (values like 1 · true are converted by the server route)
                with self.assertRaises(ServiceError) as cm:
                    self.svc.evidence_get(ev, bad)
                self.assertEqual(cm.exception.code, "bad_request")
        finally:
            self.svc._identity_node = old_node
            del self.svc._evidence_kind

    def test_screen_preview_for_region_choice(self):
        """Screen preview before a session: needs consent, returns one downscaled frame (not stored), and converts a rectangle chosen on the preview into screen coordinates. Per-minute rate cap"""
        from tasks import sessions, session_capture
        class FakeScreen:
            def __init__(self, src):
                self.rect = (100, 50, 1920, 1080)
            def read(self):
                return np.full((1080, 1920, 3), 60, np.uint8)
        old = (sessions.normalize, session_capture.Screen, list(sessions._preview_times))
        sessions.normalize = lambda kind, source: ({"mode": "full", "display": ":9", "rect": [100, 50, 1920, 1080]}, KO["PlannerChecks.test_screen_preview_for_region_choice.1"])
        session_capture.Screen = FakeScreen
        sessions._preview_times[:] = []
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.session_preview({"source": {"mode": "full"}})
            self.assertEqual(cm.exception.code, "consent_required")
            with self.assertRaises(ServiceError) as cm:
                self.svc.session_preview({"source": {"mode": "full"}, "consent": {"capture": True}, "expected_server_instance_id": "srv_other"})
            self.assertEqual(cm.exception.code, "server_instance_mismatch")
            data, info = self.svc.session_preview({"source": {"mode": "full"}, "consent": {"capture": True}, "select": [640, 360, 320, 180]})
            import cv2
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual((img.shape[:2], info["screen_rect"], info["preview_size"], info["stored"]), ((720, 1280), [100, 50, 1920, 1080], [1280, 720], False))
            self.assertEqual(info["region_rect"], [1060, 590, 480, 270])              # screen coordinates = origin + preview coordinates / scale
            self.assertEqual(sessions.region_from(info, 1200, 700, 500, 500), [1900, 1100, 120, 30])   # clipped so it does not go off the screen
            self.assertEqual(list((self.root).rglob("*preview*")), [])                  # nothing is stored
            for _ in range(sessions.PREVIEW_PER_MIN - 1):
                self.svc.session_preview({"source": {"mode": "full"}, "consent": {"capture": True}})
            with self.assertRaises(ServiceError) as cm:                              # so it does not become a way to keep looking at the screen without a session
                self.svc.session_preview({"source": {"mode": "full"}, "consent": {"capture": True}})
            self.assertEqual((cm.exception.code, cm.exception.status), ("preview_rate_limited", 429))
        finally:
            sessions.normalize, session_capture.Screen = old[0], old[1]
            sessions._preview_times[:] = old[2]

    def test_mutating_requests_have_command_receipts(self):
        """Command IDs for mutating requests: a request that expects another server is refused before anything changes · the same ID + the same content is not run again and returns the first result ·
        different content is a conflict · a failure replays as the same failure · results can be looked up by ID · receipts carry no label or source note · long downloads run in the background and are checked by ID"""
        from tasks import identity as idn
        ok = {"identity": True, "terms_version": idn.TERMS_VERSION}
        with self.assertRaises(ServiceError) as cm:                              # expects another server → nothing changes (checked even without a command ID)
            self.svc.identity_settings({"enabled": True, "consent": ok, "expected_server_instance_id": "srv_other"})
        self.assertEqual((cm.exception.code, self.svc.identity_status()["identity"]["enabled"]), ("server_instance_mismatch", False))
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_settings({"enabled": True, "consent": ok, "command_id": "bad id!"})
        self.assertEqual(cm.exception.code, "bad_command_id")
        out = self.svc.identity_settings({"enabled": True, "consent": ok, "command_id": "cmd_set_1", "expected_server_instance_id": "srv_test"})
        self.assertEqual((out["identity"]["enabled"], out["command"]["state"], out["command"]["kind"], out["command"]["receipt"]["enabled"]),
                         (True, "succeeded", "identity.settings", True))
        again = self.svc.identity_settings({"enabled": True, "consent": ok, "command_id": "cmd_set_1", "expected_server_instance_id": "srv_test"})
        self.assertTrue(again["replayed"] and again["identity"]["enabled"])
        self.assertEqual([a["event"] for a in self.svc.identity_audit()["audit"]].count("identity_enabled"), 1)
        with self.assertRaises(ServiceError) as cm:                              # same ID, different content
            self.svc.identity_settings({"retention_days": 3, "command_id": "cmd_set_1"})
        self.assertEqual(cm.exception.code, "command_conflict")
        self.assertEqual(self.svc.identity_status()["identity"]["retention_days"], 7)
        # reference registration: the receipt has only the anonymous ID — labels and source notes are not kept in the command log
        self._fake_faces([{"bbox": [20, 4, 44, 30], "score": 0.95, "px": 80, "row": [1.0, 0.0, 0.0, 0.0]}])
        import cv2
        rp = self.root / "cmdref.png"
        cv2.imwrite(str(rp), np.full((60, 60, 3), 70, np.uint8))
        rin = self.svc.register_path(str(rp))
        body = {"input_id": rin["input_id"], "source_note": KO["PlannerChecks.test_mutating_requests_have_command_receipts.1"], "label": KO["PlannerChecks.test_mutating_requests_have_command_receipts.2"], "command_id": "cmd_add_1"}
        person, status = self.svc.identity_add_reference(body)
        pid = person["person"]["person_id"]
        self.assertEqual((status, person["command"]["receipt"]), (201, {"person_id": pid, "input_removed": True}))
        raw = self.svc.store.command_path("cmd_add_1").read_text(encoding="utf-8")
        self.assertTrue(KO["PlannerChecks.test_mutating_requests_have_command_receipts.3"] not in raw and KO["PlannerChecks.test_mutating_requests_have_command_receipts.4"] not in raw and pid in raw)
        rep, status = self.svc.identity_add_reference(body)                     # sending again registers only once (not an error even though the input was already deleted)
        self.assertEqual((status, rep["replayed"], rep["person"]["label"], len(self.svc.identity_status()["identity"]["persons"])), (201, True, KO["PlannerChecks.test_mutating_requests_have_command_receipts.5"], 1))
        self.assertEqual(self.svc.get_command("cmd_add_1")["command"]["state"], "succeeded")
        # delete: the second one is not run again. Deleting a missing person returns the same failure
        self.assertEqual(self.svc.identity_remove_person(pid, {"command_id": "cmd_rm_1"})["removed"], pid)
        self.assertTrue(self.svc.identity_remove_person(pid, {"command_id": "cmd_rm_1"})["replayed"])
        self.assertIsNone(self.svc.identity_add_reference(body)[0]["person"])    # asking the old registration command again after the deletion gives the current state (null)
        for _ in range(2):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_remove_person("person_ffffffffffff", {"command_id": "cmd_rm_2"})
            self.assertEqual(cm.exception.code, "identity_reference_not_found")
        self.assertEqual((cm.exception.details["command"]["state"], self.svc.get_command("cmd_rm_2")["command"]["error"]["code"]), ("failed", "identity_reference_not_found"))
        with self.assertRaises(ServiceError) as cm:
            self.svc.get_command("cmd_never_sent")
        self.assertEqual((cm.exception.code, cm.exception.status), ("command_not_found", 404))
        # long download: runs in the background and is checked by ID. A command during which the server stopped becomes interrupted
        gate, old_install = __import__("threading").Event(), idn.install_models
        idn.install_models = lambda progress=None, only=None: (gate.wait(5), {"ready": True, "detector": {"verified": True}})[1]
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_install_models({"consent": {"download": True}, "async": True})
            self.assertEqual(cm.exception.code, "bad_request")
            acc = self.svc.identity_install_models({"consent": {"download": True}, "async": True, "command_id": "cmd_dl_1"})
            self.assertEqual((acc["accepted"], acc["command"]["state"]), (True, "started"))
            self.assertEqual(self.svc.identity_install_models({"consent": {"download": True}, "async": True, "command_id": "cmd_dl_1"})["command"]["state"], "started")
            gate.set()
            for _ in range(100):
                if self.svc.get_command("cmd_dl_1")["command"]["state"] != "started":
                    break
                time.sleep(0.02)
            self.assertEqual(self.svc.get_command("cmd_dl_1")["command"]["state"], "succeeded")
        finally:
            idn.install_models = old_install
        self.svc.store.put_command("cmd_old_1", {"kind": "model.install", "fingerprint": "x", "state": "started", "server_instance_id": "srv_before_restart", "at": "2026-10-10T00:00:00Z"})
        self.assertEqual(self.svc.get_command("cmd_old_1")["command"]["state"], "interrupted")

    def test_identity_judgement_rules(self):
        """Face observations → three values: true needs 2 or more observations at or above the threshold (or that one if there is only one), false needs every observation below the false threshold, otherwise unknown. Face assignment gives each face to one person only"""
        from tasks import identity as idn
        j = lambda sims: idn.judge(sims, 0.42, 0.25)[::2][:2] if False else (idn.judge(sims, 0.42, 0.25)[0], idn.judge(sims, 0.42, 0.25)[2])
        self.assertEqual(j([]), ("unknown", "face_not_found"))
        self.assertEqual(j([0.6]), ("true", "unverified_identity"))
        self.assertEqual(j([0.6, 0.5, 0.1]), ("true", "unverified_identity"))
        self.assertEqual(j([0.6, 0.3, 0.1]), ("unknown", "identity_single_observation"))
        self.assertEqual(j([0.35, 0.1]), ("unknown", "identity_unsure"))
        self.assertEqual(j([0.2, 0.1, 0.05]), ("false", None))
        f = lambda x1, y1, x2, y2: {"bbox": [x1, y1, x2, y2], "px": min(x2 - x1, y2 - y1), "score": 0.9}
        got = idn.assign_faces([[0, 0, 100, 300], [60, 0, 160, 300]], [f(30, 10, 60, 45), f(100, 12, 130, 46), f(70, 250, 90, 275)])
        self.assertEqual({k: v["bbox"][0] for k, v in got.items()}, {0: 30, 1: 100})              # a face at someone's feet (another person) goes to no one
        # verdict block (video): from face observations gathered during tracking — true if in the same direction as the reference, false if different, unknown without faces, face_too_small if they were only small
        from tasks.worker import Runner
        node = {"node_id": "idf", "block": "identity.face", "model": idn.model_ref("recognizer"),
                "params": {"role_id": "p", "condition_id": "who", "attribute": "identity", "operator": "equals", "person_id": "person_0123456789ab",
                           "references": [{"ref_id": "ref_1", "image_sha256": "0" * 64}], "true_min": 0.42, "false_max": 0.25, "face_min_px": 32}}
        plan = {"nodes": [{"node_id": "src", "block": "source.video", "params": {}}, {"node_id": "trk", "block": "track.video", "params": {}}, node],
                "edges": [{"from": {"node_id": "src", "port": "frame"}, "to": {"node_id": "idf", "port": "frame"}},
                          {"from": {"node_id": "trk", "port": "objects"}, "to": {"node_id": "idf", "port": "objects"}}]}
        r = Runner({"plan": plan, "run_id": "r", "input": {}, "evidence_dir": str(self.root / "ev"), "identity": {"person_id": "person_0123456789ab", "refs": []}})
        e = lambda *v: {"emb": np.asarray(v, np.float32) / np.linalg.norm(v)}
        fr = {"input_id": "in_x", "frame_index": 0}
        r._face_ctx = (None, np.asarray([[1.0, 0.0, 0.0]], np.float32), idn)
        r.ports[("src", "frame")] = {"video": {"fps": 10}, "ref": fr}
        r.ports[("trk", "objects")] = [{"object_id": "p_t1", "role_id": "p", "frame_ref": fr, "_faces": [e(1, 0.2, 0), e(1, 0.5, 0), e(0, 1, 0)]},
                                       {"object_id": "p_t2", "role_id": "p", "frame_ref": fr, "_faces": [e(0, 1, 0), e(0.1, 1, 0.3)]},
                                       {"object_id": "p_t3", "role_id": "p", "frame_ref": fr, "_faces": []},
                                       {"object_id": "p_t4", "role_id": "p", "frame_ref": fr, "_faces": [], "_face_small": 4}]
        r.b_identity_face(node)
        got = {i["object_id"]: (i["truth"], i.get("reason_code"), i.get("score_kind")) for i in r.ports[("idf", "attributes")]}
        self.assertEqual(got, {"p_t1": ("true", "unverified_identity", "similarity"), "p_t2": ("false", None, "similarity"),
                               "p_t3": ("unknown", "face_not_found", None), "p_t4": ("unknown", "face_too_small", None)})
        self.assertEqual([bool(o.get("_id_match")) for o in r.ports[("trk", "objects")]], [True, False, False, False])
        # with several references, compare with the mean feature: a face that resembles only one reference (and differs from the others) scores lower than with the most-similar-single-photo rule
        refs = np.asarray([[1.0, 0.0, 0.0], [0.6, 0.8, 0.0], [0.6, -0.8, 0.0]], np.float32)
        one = np.asarray([0.6, 0.8, 0.0], np.float32)
        self.assertAlmostEqual(Runner._ref_sim(refs, one, "max"), 1.0, places=5)
        self.assertLess(Runner._ref_sim(refs, one, "centroid"), 0.7)
        self.assertAlmostEqual(Runner._ref_sim(refs[:1], one, "centroid"), 0.6, places=5)   # with one reference the two are equal

    def test_model_source_adapters_shape(self):
        """Search provider adapters: a Kaggle response (shape of a real response, 2026-10-10) becomes candidate cards; Roboflow reports it when there is no key"""
        from tasks import model_sources as ms
        class R:
            status_code = 200
            def json(self):
                return {"models": [{"ref": "a/pothole", "title": "pothole", "author": "a", "url": "https://www.kaggle.com/models/a/pothole", "voteCount": 1,
                                    "updateTime": "2026-07-14T19:54:09Z", "instances": [{"slug": "default", "framework": "pyTorch", "licenseName": "MIT",
                                                                                         "url": "https://www.kaggle.com/models/a/pothole/PyTorch/default",
                                                                                         "versionNumber": 1, "totalUncompressedBytes": 64982}]}], "totalResults": 1}
        class RF:                                                              # shape of a real Roboflow Universe response
            status_code = 200
            def json(self):
                row = lambda slug, typ, models: {"name": "pothole", "url": f"https://universe.roboflow.com/ws/{slug}", "workspace": {"name": "WS", "url": "ws"},
                                                 "projectId": "P1", "type": typ, "classes": ["pothole"], "classCount": 1, "images": 1302, "license": "CC BY 4.0",
                                                 "tags": [typ], "updated": "2024-06-11T10:34:24.548Z", "stars": 0, "downloads": 20, "modelCount": models,
                                                 "latestVersion": 18, "thumbnail": "https://source.roboflow.com/x/thumb.jpg"}
                return {"query": "pothole", "page": 1, "page_size": 12, "count": 2, "results": [row("seg-1", "instance-segmentation", 1), row("det-1", "object-detection", 1)]}
        old_get, old_key, old_secret = ms._get, ms._roboflow_key, None
        ms._get = lambda url, params, headers=None: R()
        ms._roboflow_key = lambda: None
        try:
            c = ms.search("kaggle", "Pothole")["candidates"][0]
            self.assertEqual((c["card_id"], c["license"], c["license_tag"], c["commercial_use"], c["runnable"]),
                             ("kaggle:a/pothole/pyTorch/default", "MIT", "mit", "allowed", False))
            self.assertIn(KO["PlannerChecks.test_model_source_adapters_shape.1"], c["why_not"])
            with self.assertRaises(ms.SourceError) as cm:
                ms.search("roboflow", "pothole")
            self.assertEqual(cm.exception.code, "source_needs_key")
            self.assertEqual([x["source"] for x in ms.sources()["sources"]], ["hf", "kaggle", "roboflow"])
            sent = []
            ms._roboflow_key = lambda: "rf_test_key_value"
            ms._get = lambda url, params, headers=None: (sent.append((url, dict(params), dict(headers or {}))), RF())[1]
            out = ms.search("roboflow", "pothole")
            c = out["candidates"][0]
            self.assertEqual((len(out["candidates"]), out["not_detection"], c["card_id"], c["license_tag"], c["commercial_use"], c["has_hosted_model"], c["runnable"]),
                             (1, 1, "roboflow:ws/det-1", "cc-by-4.0", "allowed", True, False))
            self.assertIn(KO["PlannerChecks.test_model_source_adapters_shape.2"], c["why_not"])
            self.assertNotIn("rf_test_key_value", json.dumps(out, ensure_ascii=False))      # the key is not in the response (only in the request header)
            self.assertEqual(sent[0][2]["Authorization"], "Bearer rf_test_key_value")
        finally:
            ms._get, ms._roboflow_key = old_get, old_key

    def test_domain_choice_beyond_urban_street(self):
        """A common task picks the domain definition file: worker helmet → warehouse_demo, top color → urban_street, mixed requests are refused (within one domain)"""
        if DET is None or device.matcher() is None:
            self.skipTest("no local runtime manifest or attribute matcher")
        def plan_for(tid, concept, conds):
            t = people_task(tid, self.inp["input_id"], concept=concept)
            t.update(action="find", conditions=[{"condition_id": f"c{i}", "role_id": "person", "kind": "attribute", "attribute": a, "operator": "equals",
                                                 "value": v} for i, (a, v) in enumerate(conds)],
                     match={"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": f"c{i}"} for i in range(len(conds))]}})
            t.pop("aggregate")
            self.svc.put_task(t)
            return self.svc.make_plan(tid)
        out = plan_for("t_dom_helmet", KO["PlannerChecks.test_domain_choice_beyond_urban_street.2"], [("helmet", "false"), ("vest", "true")])
        attr = next(n for n in out["plan"]["nodes"] if n["node_id"] == "attr")["params"]
        self.assertEqual((attr["domain"], attr["target_type"]), ("warehouse_demo", "person"))
        self.assertEqual(attr["conditions"][0]["parts"], [{"group": "helmet", "label": "a safety helmet", "negate": True}])
        self.assertNotIn("calibration_sha256", attr)                          # the calibration table was measured only with the urban_street sentence templates
        self.assertEqual(self.svc._config_drift(out["plan"]), [])
        self.assertEqual(out["plan"]["quality"]["basis"], "none")
        out = plan_for("t_dom_top", KO["PlannerChecks.test_domain_choice_beyond_urban_street.3"], [("top.color", "black")])
        self.assertEqual(next(n for n in out["plan"]["nodes"] if n["node_id"] == "attr")["params"]["domain"], "urban_street")
        out = plan_for("t_dom_mixed", KO["PlannerChecks.test_domain_choice_beyond_urban_street.4"], [("helmet", "false"), ("top.color", "black")])
        self.assertIsNone(out["plan"])
        self.assertTrue(any(KO["PlannerChecks.test_domain_choice_beyond_urban_street.5"] in a for a in out["readiness"]["alternatives"]))
        out = plan_for("t_dom_breed", "dog", [("breed", "german shepherd")])
        self.assertIsNone(out["plan"])
        self.assertTrue(any("concept 'german shepherd'" in a for a in out["readiness"]["alternatives"]))

    def test_frame_nms_merges_same_object_boxes(self):
        from tasks.worker import _frame_nms
        keep, merged = _frame_nms([(0.59, "dog", [378, 186, 746, 520]), (0.54, "dog", [377, 185, 868, 520]), (0.9, "dog", [10, 10, 60, 60])])
        self.assertEqual((len(keep), merged), (2, 1))                      # two boxes, with and without the tail → one (measured on the shepherd video)

    def test_link_fragments_rules(self):
        """Appearance linking: overlapping times are not linked, a short gap at a nearby position uses a low threshold, a reappearance needs similar colors, grayscale has no reappearance linking, a short gap across a scene cut counts as a long gap"""
        from tasks.worker import _link_fragments
        e = np.array([1.0, 0.0], np.float32)
        col = lambda *v: np.array(v, np.float32) / sum(v)
        brown, white = col(18, 1, 1), col(1, 1, 18)
        F = lambda t0, t1, box, c: {"t0": t0, "t1": t1, "box0": box, "box1": box, "emb": e, "col": c}
        P = {"link_short_gap_s": 3.0, "link_max_gap_s": 30.0, "link_short_color": 0.65, "link_long_color": 0.75, "link_short_cos": 0.7, "link_long_cos": 0.75}
        a, b = [0, 0, 100, 100], [600, 0, 700, 100]
        frags = [F(0, 2, a, brown), F(1, 3, a, brown), F(2.5, 4, a, brown), F(10, 12, b, brown), F(13, 14, b, white)]
        groups = sorted(sorted(g) for g in _link_fragments(frags, P))
        self.assertEqual(groups, [[0, 2, 3], [1], [4]])                       # 1 overlaps 0 in time, so separate; 4 has different colors, so separate
        mono = sorted(sorted(g) for g in _link_fragments(frags[:4], P, mono=True))
        self.assertEqual(mono, [[0, 2], [1], [3]])                            # grayscale: a reappearance at a far position (3) is not linked
        e2 = np.array([0.72, (1 - 0.72 ** 2) ** 0.5], np.float32)             # CLIP 0.72 — passes the short-gap threshold (0.7) but not the reappearance threshold (0.75)
        pair = [F(0, 2, a, brown), {**F(2.5, 4, a, brown), "emb": e2}]
        self.assertEqual(len(_link_fragments(pair, P)), 1)
        self.assertEqual(len(_link_fragments(pair, P, cuts=[2.4])), 2)       # a short gap across a scene cut is judged with the reappearance threshold

    def test_segments_and_vote(self):
        from tasks.worker import _merge_segments, _vote
        segs = _merge_segments([(0.0, 3.0, 0), (4.0, 6.0, 1), (9.5, 12.0, 2)], 2.0)
        self.assertEqual([(s["start"], s["end"], s["frags"]) for s in segs], [(0.0, 6.0, [0, 1]), (9.5, 12.0, [2])])
        self.assertEqual(_vote(["true", "unknown", "true"])[0], "true")
        self.assertEqual(_vote(["true", "false"])[0:3:2], ("unknown", True))  # split vote → unknown
        self.assertEqual(_vote(["unknown", "unknown"])[0:3:2], ("unknown", False))

    def test_pixel_colors_ignore_background(self):
        """Object color (pixel ratio): leave out the grass-green background that matches the border band, and count only the brown target and the black pattern"""
        from tasks.worker import _pixel_colors
        import cv2
        img = np.zeros((200, 200, 3), np.uint8)
        img[:] = (40, 160, 40)                                              # grass green (BGR)
        img[40:160, 40:160] = (40, 80, 140)                                # brown
        img[90:160, 40:100] = (20, 20, 20)                                 # black part
        fr, n = _pixel_colors(img, [20, 20, 180, 180])
        self.assertGreater(n, 1000)
        self.assertLess(fr.get("green", 0), 0.05)
        self.assertGreater(fr["brown"], 0.5)
        self.assertGreater(fr["black"], 0.15)

    def test_graph_issues_catch_bad_wiring(self):
        plan = json.loads((EXAMPLES / "people.plan.json").read_text(encoding="utf-8"))
        plan["edges"] = [e for e in plan["edges"] if not (e["to"]["node_id"] == "cnt" and e["to"]["port"] == "frame")]
        plan["edges"].append({"from": {"node_id": "det", "port": "objects"}, "to": {"node_id": "out", "port": "frame"}})
        codes = {i["code"] for i in planner.graph_issues(plan)}
        self.assertTrue({"missing_input", "port_type_mismatch"} <= codes)


class PlateLogicNoGpu(unittest.TestCase):
    """Only the three-valued combination rules, without a GPU: unreadable → unknown, no plate → plate_not_found, ambiguous parent → parent_ambiguous, several children → any"""

    def run_blocks(self, children, texts):
        from tasks import worker
        r = worker.Runner({"plan": {"nodes": [], "edges": []}, "run_id": "run_t", "input": {}, "evidence_dir": "/tmp"})
        cars = [{"object_id": f"car_{i}", "role_id": "car", "frame_ref": {"input_id": "in", "frame_index": 0, "pts_s": 0, "width": 10, "height": 10}}
                for i in (1, 2, 3, 4)]
        r.incoming = {("ptxt", "texts"): ("ocr", "texts"), ("m", "objects"): ("dedup", "objects"), ("m", "children"): ("plate", "objects"),
                      ("m", "predicates"): ("ptxt", "predicates")}
        r.ports = {("ocr", "texts"): texts, ("dedup", "objects"): cars, ("plate", "objects"): children}
        r.b_predicate_text({"node_id": "ptxt", "params": {"conditions": [{"condition_id": "has7", "operator": "contains", "value": "7", "case_sensitive": False}]}})
        r.b_match_parent({"node_id": "m", "params": {"role_id": "car", "child_role_id": "plate", "child_conditions": ["has7"],
                                                     "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "has7"}}}})
        return {p["object_id"]: p for p in r.ports[("m", "predicates")]}

    def test_rules(self):
        ref = lambda oid: {"input_id": "in", "frame_index": 0, "object_id": oid}
        children = [{"object_id": "plate_1", "parent_id": "car_1"}, {"object_id": "plate_2", "parent_id": "car_2"},
                    {"object_id": "plate_3", "ambiguous_parents": ["car_3", "car_1"]}]
        texts = [{"object_id": "plate_1", "object_ref": ref("plate_1"), "status": "read", "text": KO["PlateLogicNoGpu.test_rules.1"]},
                 {"object_id": "plate_2", "object_ref": ref("plate_2"), "status": "unreadable", "text": None, "reason": KO["PlateLogicNoGpu.test_rules.2"], "reason_code": "ocr_low_confidence"},
                 {"object_id": "plate_3", "object_ref": ref("plate_3"), "status": "read", "text": "AB-1234"}]
        out = self.run_blocks(children, texts)
        self.assertEqual(out["car_1"]["value"], "true")
        self.assertEqual((out["car_2"]["value"], out["car_2"]["reason_code"]), ("unknown", "ocr_low_confidence"))
        self.assertEqual((out["car_3"]["value"], out["car_3"]["reason_code"]), ("unknown", "parent_ambiguous"))
        self.assertEqual((out["car_4"]["value"], out["car_4"]["reason_code"]), ("unknown", "plate_not_found"))   # no fake plate is made up

    def test_normalization(self):
        from tasks.worker import norm_text
        self.assertEqual(norm_text(KO["PlateLogicNoGpu.test_normalization.1"]), norm_text(KO["PlateLogicNoGpu.test_normalization.2"]))
        self.assertEqual(norm_text("tdl·8365"), "TDL8365")
        self.assertEqual(norm_text("Ab-1", case_sensitive=True), "Ab1")


class ImproveNoGpu(unittest.TestCase):
    """Improving 'unknown': picking targets, question sentences, VLM sentences — without a GPU or external calls"""

    def _plan_run(self):
        node = {"node_id": "attr", "block": "attribute.clip", "params": {"role_id": "person", "target_type": "person", "conditions": [
            {"condition_id": "beanie", "attribute": "headwear.type", "operator": "equals", "value": "beanie",
             "parts": [{"group": "headwear_style", "label": "a knit beanie", "negate": False}]},
            {"condition_id": "red", "attribute": "headwear.color", "operator": "equals", "value": "red",
             "parts": [{"group": "headwear", "label": "no hat, bare head", "negate": True}, {"group": "headwear_color", "label": "red", "negate": False}]}]}}
        plan = {"nodes": [node, {"node_id": "match", "block": "match.parent", "params": {"match": {"semantics": "strict", "expr": {"op": "all", "args": [
            {"op": "condition", "condition_id": "beanie"}, {"op": "condition", "condition_id": "red"}]}}}}]}
        ref = lambda o: {"input_id": "in", "frame_index": 0, "object_id": o}
        items = [{"kind": "attribute", "object_ref": ref("person_1"), "condition_id": "beanie", "attribute": "headwear.type", "truth": "unknown", "reason_code": "attribute_unreliable"},
                 {"kind": "attribute", "object_ref": ref("person_1"), "condition_id": "red", "attribute": "headwear.color", "truth": "unknown", "reason_code": "occluded"},
                 {"kind": "attribute", "object_ref": ref("person_2"), "condition_id": "beanie", "attribute": "headwear.type", "truth": "false"}]
        return plan, {"state": "succeeded", "result": {"data": {"items": items}}}

    def test_targets_and_claims(self):
        from tasks import improve
        plan, run = self._plan_run()
        t = improve.unknown_targets(run, plan)
        self.assertEqual([(x["object_id"], x["condition_id"]) for x in t], [("person_1", "beanie")])   # occluded and true/false are not targets
        node = plan["nodes"][0]
        self.assertEqual(improve.claim_for(node["params"]["conditions"][0], node), "the person is wearing a knit beanie")
        self.assertEqual(improve.claim_for(node["params"]["conditions"][1], node), "the person is wearing a red hat")   # the wearing gate is carried by the color sentence
        obj = {"params": {"target_type": "object", "object_noun": "tumbler", "conditions": []}}
        self.assertEqual(improve.claim_for({"parts": [{"group": "color", "label": "pink", "negate": False}], "operator": "equals"}, obj), "this is a pink tumbler")

    def test_part_labels_and_fingerprint(self):
        """Answer → reference label: not_equals is inverted, and a 'no' for a multi-part AND makes no label. The fingerprint covers consent, answer, quote and server"""
        from tasks import improve
        one = [{"group": "headwear_style", "label": "a knit beanie", "negate": False}]
        two = [{"group": "outerwear", "label": "a jacket or coat", "negate": False}, {"group": "outerwear_material", "label": "leather", "negate": False}]
        gate = [{"group": "headwear", "label": "no hat, bare head", "negate": True}, {"group": "headwear_color", "label": "red", "negate": False}]
        self.assertEqual(improve.part_labels(one, "equals", "no"), [{"group": "headwear_style", "label": "a knit beanie", "value": False}])
        self.assertEqual(improve.part_labels(one, "not_equals", "yes"), [{"group": "headwear_style", "label": "a knit beanie", "value": False}])
        self.assertEqual(improve.part_labels(one, "not_equals", "no"), [{"group": "headwear_style", "label": "a knit beanie", "value": True}])
        self.assertEqual(improve.part_labels(two, "equals", "no"), [])                      # unknown whether it is not a jacket or not leather
        self.assertEqual([x["value"] for x in improve.part_labels(gate, "equals", "yes")], [False, True])   # not 'no hat' + red
        a = improve.fingerprint("r1", {"option_id": "vlm_verify", "consent": {"external_send": True}, "expected_quote_id": "q1"})
        b = improve.fingerprint("r1", {"option_id": "vlm_verify", "consent": {"external_send": True}, "expected_quote_id": "q2"})
        c = improve.fingerprint("r1", {"option_id": "user_review", "labels": [{"object_id": "p2", "condition_id": "c", "answer": "no"},
                                                                                {"object_id": "p1", "condition_id": "c", "answer": "yes"}]})
        d = improve.fingerprint("r1", {"option_id": "user_review", "labels": [{"object_id": "p1", "condition_id": "c", "answer": "yes"},
                                                                                {"object_id": "p2", "condition_id": "c", "answer": "no"}]})
        self.assertNotEqual(a, b)
        self.assertEqual(c, d)                                                               # answers that differ only in order are the same request

    def test_vlm_statement(self):
        from tasks.vlm_verify import statement
        self.assertEqual(statement("a photo of a person with {}", "a hat or cap"), "the person has a hat or cap")
        self.assertEqual(statement("a surveillance photo of a pedestrian {}", "wearing glasses"), "the person is wearing glasses")


class DownloadProgressNoNetwork(unittest.TestCase):
    """Download progress and cancel: simulates a child process growing a cache part file — without the network"""

    def setUp(self):
        from tasks import downloads
        self.dl = downloads
        self.tmp = Path(tempfile.mkdtemp(prefix="dl_"))
        self.blobs = self.tmp / "models--org--m" / "blobs"
        self.blobs.mkdir(parents=True)
        self.snap = self.tmp / "snap"
        self.snap.mkdir()
        self.old = (downloads._CHILD, downloads._repo_cache, downloads.POLL_S)
        downloads._repo_cache = lambda repo: self.tmp / "models--org--m"
        downloads.POLL_S = 0.05
        self.pl = {"repo": "org/m", "revision": "a" * 40, "total": 4000, "files": [{"path": "config.json", "size": 1000, "blob": "c1"},
                                                                                    {"path": "model.safetensors", "size": 3000, "blob": "w1"}]}

    def tearDown(self):
        self.dl._CHILD, self.dl._repo_cache, self.dl.POLL_S = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def child(self, steps: int, delay: float, fail: bool = False):
        """After the config is fully received, grow the weights part `steps` times and turn it into the finished file (on failure it stops midway)"""
        b, snap = str(self.blobs), str(self.snap)
        self.dl._CHILD = (
            "import sys, time, os, json\n"
            f"b = {b!r}\n"
            "open(os.path.join(b, 'c1'), 'wb').write(b'x' * 1000)\n"
            f"for i in range({steps}):\n"
            "    open(os.path.join(b, 'w1.incomplete'), 'ab').write(b'y' * 100)\n"
            f"    time.sleep({delay})\n"
            + ("    sys.exit(3) if i == 2 else None\n" if fail else "")
            + "os.replace(os.path.join(b, 'w1.incomplete'), os.path.join(b, 'w1'))\n"
            f"print(json.dumps({{'path': {snap!r}}}))\n")

    def test_progress_counts_bytes_on_disk_and_finishes_at_total(self):
        self.child(steps=30, delay=0.01)
        pg = self.dl.Progress()
        pg.update(bytes_total=4000, files_total=2)
        path = self.dl.hf_snapshot("org/m", ["*"], progress=pg, planned=self.pl)
        self.assertEqual(path, str(self.snap))
        p = pg.public()
        self.assertEqual((p["bytes_done"], p["bytes_total"], p["percent"], p["files_done"], p["files_total"]), (4000, 4000, 100.0, 2, 2))
        self.assertEqual(p["phase"], "downloading")

    def test_cancel_stops_the_child_and_removes_the_partial_piece(self):
        self.child(steps=400, delay=0.05)                                     # a 20-second one — stopped by cancel
        pg = self.dl.Progress()
        pg.update(bytes_total=4000, files_total=2)
        import threading
        t0 = time.time()
        threading.Timer(0.6, pg.request_cancel).start()
        with self.assertRaises(self.dl.Cancelled) as cm:
            self.dl.hf_snapshot("org/m", ["*"], progress=pg, planned=self.pl)
        self.assertLess(time.time() - t0, 5)                                  # stops without waiting
        self.assertGreater(cm.exception.bytes_done, 1000)                     # the fully received config + part of the piece being received
        self.assertTrue((self.blobs / "c1").exists())                          # fully received files stay
        self.assertFalse((self.blobs / "w1.incomplete").exists())              # the piece being received is deleted (a new download starts from scratch)
        self.assertTrue(pg.public()["cancel_requested"])

    def test_child_failure_is_reported_and_partial_removed(self):
        self.child(steps=10, delay=0.01, fail=True)
        with self.assertRaises(self.dl.DownloadError):
            self.dl.hf_snapshot("org/m", ["*"], progress=self.dl.Progress(), planned=self.pl)
        self.assertFalse((self.blobs / "w1.incomplete").exists())

    def test_cancel_only_while_cancellable_and_offsets_add_up(self):
        pg = self.dl.Progress()
        pg.update(cancellable=False)
        self.assertFalse(pg.request_cancel())                                 # does not stop during the verify/place stage
        pg = self.dl.Progress()
        pg.update(bytes_total=10000, files_total=4)
        self.child(steps=5, delay=0.01)
        self.dl.hf_snapshot("org/m", ["*"], progress=pg, planned=self.pl, offset=6000, files_offset=2)   # 6000 bytes were received from the previous repository
        self.assertEqual((pg.public()["bytes_done"], pg.public()["files_done"], pg.public()["percent"]), (10000, 4, 100.0))

    def test_command_records_cancel_and_refuses_what_cannot_be_cancelled(self):
        root = Path(tempfile.mkdtemp(prefix="cmd_"))
        svc = TaskService(root=root, server_instance_id="srv_dl")
        try:
            pg, gate = self.dl.Progress(), __import__("threading").Event()

            def work():
                pg.update(phase="downloading", bytes_total=100, bytes_done=40)
                gate.wait(5)
                raise self.dl.Cancelled(40)
            out = svc._command("setup.prepare", {"command_id": "cmd_dl_one", "async": True}, work, background=True, progress=pg)
            self.assertEqual(out["command"]["state"], "started")
            got = svc.get_command("cmd_dl_one")["command"]
            self.assertEqual((got["state"], got["progress"]["bytes_done"], got["progress"]["cancellable"]), ("started", 40, True))
            with self.assertRaises(ServiceError) as cm:                         # a cancel that expects another server
                svc.cancel_command("cmd_dl_one", {"expected_server_instance_id": "srv_other"})
            self.assertEqual(cm.exception.code, "server_instance_mismatch")
            r = svc.cancel_command("cmd_dl_one", {})
            self.assertTrue(r["cancel_requested"] and r["command"]["progress"]["cancel_requested"])
            gate.set()
            deadline = time.time() + 5
            while svc.get_command("cmd_dl_one")["command"]["state"] == "started" and time.time() < deadline:
                time.sleep(0.05)
            done = svc.get_command("cmd_dl_one")["command"]
            self.assertEqual((done["state"], done["cancel"]["bytes_done"], done["cancel"]["partial"]), ("cancelled", 40, "partial_removed"))
            self.assertNotIn("progress", done)
            with self.assertRaises(ServiceError) as cm:                         # a finished command cannot be cancelled
                svc.cancel_command("cmd_dl_one", {})
            self.assertEqual(cm.exception.code, "command_not_running")
            again = svc._command("setup.prepare", {"command_id": "cmd_dl_one", "async": True}, work, background=True, progress=self.dl.Progress())
            self.assertEqual((again["command"]["state"], again.get("replayed")), ("cancelled", True))    # the same ID is not done again
            with self.assertRaises(ServiceError) as cm:
                svc.cancel_command("cmd_never_sent", {})
            self.assertEqual(cm.exception.code, "command_not_found")
            svc._command("model.remove", {"command_id": "cmd_quick_one"}, lambda: {"ok": True})
            with self.assertRaises(ServiceError) as cm:                         # a command with no progress state (not a download)
                svc.cancel_command("cmd_quick_one", {})
            self.assertEqual(cm.exception.code, "command_not_running")
            caps = svc.capabilities()["commands"]["async"]
            self.assertEqual((caps["progress"], caps["cancel"], caps["on_cancel"]), (True, True, "partial_removed"))
        finally:
            shutil.rmtree(root, ignore_errors=True)


class CameraNodeStreamsNoGpu(unittest.TestCase):
    """Camera-node streams as live-session camera inputs: another device pushes its camera to this PC over RTP and the server keeps the
    received .sdp. Sessions list the registered streams by a stable source_id (stream:<name>) without the device address or the .sdp path, and open only a registered,
    live stream, one session per stream. The end-to-end case sends a test picture from a local ffmpeg over loopback — no camera, no other device."""

    def setUp(self):
        from tasks import sessions
        self.sessions = sessions
        self.root = Path(tempfile.mkdtemp(prefix="tasks_stream_"))
        self.svc = TaskService(root=self.root, server_instance_id="srv_test")
        self.table, self._old = [], sessions._stream_provider
        sessions.set_stream_provider(lambda: self.table)

    def tearDown(self):
        self.svc.sessions.stop_all()
        self.sessions.set_stream_provider(self._old)
        shutil.rmtree(self.root, ignore_errors=True)

    def _start(self, name):
        return self.svc.start_session({"kind": "camera", "source": {"device": f"stream:{name}"}, "fps": 5, "buffer_s": 5, "consent": {"capture": True}})

    @staticmethod
    def _free_port():
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1] // 2 * 2                                          # RTP takes an even port (RTCP the next one)
        s.close()
        return port

    def _silent_sdp(self, name):
        """A registered stream whose device sends nothing — on a free port, so a parallel run holding a fixed one cannot break it"""
        sdp = self.root / name
        sdp.write_text(f"v=0\no=- 0 0 IN IP4 127.0.0.1\ns=x\nc=IN IP4 127.0.0.1\nt=0 0\nm=video {self._free_port()} RTP/AVP 96\na=rtpmap:96 H264/90000\n")
        return sdp

    @staticmethod
    def _sender(sdp, port):
        import subprocess
        return subprocess.Popen(["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15", "-c:v", "libx264", "-preset", "ultrafast",
                                 "-tune", "zerolatency", "-g", "15", "-x264-params", "repeat-headers=1", "-f", "rtp", "-sdp_file", str(sdp),   # as ops/stream_camera.sh sends
                                 f"rtp://127.0.0.1:{port}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @staticmethod
    def _wait_sdp(sdp):
        deadline = time.time() + 10
        while time.time() < deadline and not (sdp.exists() and "m=video" in sdp.read_text()):
            time.sleep(0.1)

    def _helper(self, d, mark):
        """The capture helper as the server runs it, plus an exit hook that writes mark only when the interpreter finalizes normally — os._exit skips it"""
        import subprocess
        from tasks import session_capture as cap
        code = ("import atexit, os, runpy, sys; atexit.register(lambda: open(os.environ['EFANTAS_TEST_EXIT_MARK'], 'w').close()); "
                "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        return subprocess.Popen([sys.executable, "-B", "-c", code, str(Path(cap.__file__)), str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={**os.environ, "EFANTAS_TEST_EXIT_MARK": str(mark)})

    def test_streams_are_listed_by_source_id_without_the_device_address_or_the_sdp_path(self):
        sdp = self.root / "cam.sdp"
        sdp.write_text("v=0\n")
        self.table[:] = [{"name": "cam", "alive": True, "sdp_path": str(sdp), "size": "640x480", "fps": 30, "started_at": "2026-11-04 15:00:00", "host": "user@192.0.2.7"},
                         {"name": "old", "alive": False, "sdp_path": str(sdp)}, {"name": "bad name!", "alive": True, "sdp_path": str(sdp)}]
        out = self.svc.session_sources()
        self.assertEqual(out["streams"]["items"], [{"source_id": "stream:cam", "name": "cam", "size": "640x480", "fps": 30, "started_at": "2026-11-04 15:00:00", "in_use": False}])
        self.assertTrue(out["streams"]["available"])
        self.assertTrue(out["streams"]["how"])
        text = json.dumps(out, ensure_ascii=False)
        self.assertNotIn(str(sdp), text)
        self.assertNotIn("192.0.2.7", text)
        self.assertEqual(self.svc.capabilities()["sessions"]["camera_streams"]["source"], {"device": "stream:<name>"})
        self.table[:] = []
        self.assertEqual(self.svc.session_sources()["streams"], {"available": False, "how": out["streams"]["how"], "items": []})

    def test_an_unregistered_stopped_or_badly_named_stream_is_refused(self):
        sdp = self.root / "cam.sdp"
        sdp.write_text("v=0\n")
        self.table[:] = [{"name": "cam", "alive": False, "sdp_path": str(sdp)}, {"name": "gone", "alive": True, "sdp_path": str(self.root / "missing.sdp")}]
        for name, code, status in (("nope", "source_not_found", 404), ("cam", "source_unavailable", 409), ("gone", "source_unavailable", 409),
                                   ("../cam", "source_invalid", 400), ("", "source_invalid", 400)):
            with self.assertRaises(ServiceError) as cm:
                self._start(name)
            self.assertEqual((cm.exception.code, cm.exception.status), (code, status), name)
        self.assertEqual(self.svc.list_sessions()["sessions"], [])

    def test_a_stream_device_search_or_another_session_receives_is_refused_and_listed_in_use(self):
        sdp = self.root / "cam.sdp"
        sdp.write_text("v=0\n")
        self.table[:] = [{"name": "cam", "alive": True, "sdp_path": str(sdp), "in_use_by_search": True}]
        with self.assertRaises(ServiceError) as cm:
            self._start("cam")
        self.assertEqual((cm.exception.code, cm.exception.status), ("source_in_use", 409))
        self.assertEqual([(i["source_id"], i["in_use"]) for i in self.svc.session_sources()["streams"]["items"]], [("stream:cam", True)])
        self.table[0]["in_use_by_search"] = False
        self.assertEqual([i["in_use"] for i in self.svc.session_sources()["streams"]["items"]], [False])
        self.svc.sessions.recs["sess_fake"] = {"session_id": "sess_fake", "kind": "camera", "state": "active", "source": {"device": "stream:cam"},   # another live session holds it
                                               "label": "x", "fps": 5, "buffer_s": 5, "created_at": "x", "_t0": time.time(), "_used": time.time(), "_dir": str(self.root)}
        try:
            self.assertEqual([i["in_use"] for i in self.svc.session_sources()["streams"]["items"]], [True])
        finally:
            self.svc.sessions.recs.pop("sess_fake", None)

    def test_a_registered_stream_that_never_sends_reads_as_stalled_not_starting(self):
        sdp = self._silent_sdp("silent.sdp")
        self.table[:] = [{"name": "cam", "alive": True, "sdp_path": str(sdp)}]
        sid = self._start("cam")["session"]["session_id"]
        deadline = time.time() + 25
        while time.time() < deadline and self.svc.get_session(sid)["state"] != "stalled":
            time.sleep(0.3)
        got = self.svc.get_session(sid)
        self.assertEqual((got["state"], got["frames"], got["error"]), ("stalled", 0, "stream_no_data"), got)

    def test_the_helper_leaves_cleanly_when_stopped_and_a_long_gap_does_not_end_it(self):
        """On stop the stream pump is usually inside OpenCV — returning from there during interpreter finalization aborted the helper (SIGABRT · SIGSEGV, about one stop
        in twenty while streaming). So once the pump runs, the helper writes its final state and leaves with os._exit; stopped during the first open, the pump never
        starts and it leaves the normal way. The exit hook tells the two apart (it runs only on normal finalization), so the test does not rely on catching a crash.
        And a stream gap must not count toward the camera's 'too many failed reads' exit — the stream may come back."""
        import signal
        from tasks import session_capture as cap
        if not shutil.which("ffmpeg"):
            self.skipTest("no ffmpeg")

        def config(d, sdp):
            d.mkdir()
            (d / "config.json").write_text(json.dumps({"session_id": "s", "kind": "camera", "source": {"device": "stream:cam", "_sdp": str(sdp)}, "fps": 5, "buffer_s": 5}))

        def state(d):
            try:
                return json.loads((d / "state.json").read_text())
            except (OSError, ValueError):
                return {}
        port = self._free_port()
        live = self.root / "live.sdp"
        tx = self._sender(live, port)
        try:
            self._wait_sdp(live)
            for i in range(3):                                                      # stopped while the pump streams
                d, mark = self.root / f"live_{i}", self.root / f"live_{i}.exit"
                config(d, live)
                p = self._helper(d, mark)
                deadline = time.time() + 20
                while time.time() < deadline and not state(d).get("seq"):
                    time.sleep(0.1)
                self.assertTrue(state(d).get("seq"), state(d))
                p.send_signal(signal.SIGTERM)
                self.assertEqual(p.wait(timeout=30), 0, i)                         # no SIGABRT · SIGSEGV (a negative code is a signal death)
                self.assertEqual(state(d)["state"], "stopped", i)                   # the final state is written before it leaves
                self.assertFalse(mark.exists(), "the pump ran — the helper must leave with os._exit, without finalization")
        finally:
            tx.kill()
            tx.wait(timeout=10)
        d, mark = self.root / "first_open", self.root / "first_open.exit"            # stopped during the first open (a silent stream: the open waits its 8 s)
        config(d, self._silent_sdp("silent.sdp"))
        p = self._helper(d, mark)
        deadline = time.time() + 20
        while time.time() < deadline and not state(d):                              # the stop handlers are in place once the first state is written
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=30), 0)
        self.assertEqual(state(d)["state"], "stopped")
        self.assertTrue(mark.exists(), "stopped before the pump started — it starts no pump and leaves the normal way")
        self.assertFalse(cap.gives_up("stream_no_data", 10 ** 6, 1.0))                   # a gap never ends the helper
        self.assertTrue(cap.gives_up("camera_read_failed", 31, 1.0))                    # a camera that keeps failing still does
        self.assertFalse(cap.gives_up("camera_read_failed", 30, 1.0))
        self.assertTrue(cap.gives_up("source_ended", 1, 5.0))

    def test_a_session_start_checks_device_search_again_under_the_shared_claim(self):
        """Device search checks the sessions and takes the stream under sessions.STREAM_CLAIM; a session start that passed its first check before that must check again
        once it holds the claim"""
        import threading
        sdp = self.root / "cam.sdp"
        sdp.write_text("v=0\n")
        self.table[:] = [{"name": "cam", "alive": True, "sdp_path": str(sdp), "in_use_by_search": False}]
        out = {}

        def start():
            try:
                self._start("cam")
                out["r"] = "started"
            except ServiceError as e:
                out["r"] = (e.code, e.status)
        with self.sessions.STREAM_CLAIM:                                            # device search holds the claim: its check is done, it is taking the stream
            t = threading.Thread(target=start, daemon=True)
            t.start()
            time.sleep(0.4)
            self.assertTrue(t.is_alive())                                           # the session waits for the claim
            self.table[0]["in_use_by_search"] = True                                # the search took it
        t.join(15)
        self.assertEqual(out.get("r"), ("source_in_use", 409))
        self.assertEqual(self.svc.list_sessions()["sessions"], [])

    def test_a_local_rtp_sender_feeds_a_session_and_its_stop_reads_as_stalled(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("no ffmpeg")
        port = self._free_port()
        sdp = self.root / "cam.sdp"

        def send():
            return self._sender(sdp, port)
        sender = send()
        try:
            self._wait_sdp(sdp)
            self.table[:] = [{"name": "cam", "alive": True, "sdp_path": str(sdp), "size": "320x240", "fps": 15, "started_at": "2026-11-04 15:00:00"}]
            sess = self._start("cam")["session"]
            sid = sess["session_id"]
            self.assertEqual(sess["source"], {"device": "stream:cam"})                 # the .sdp path stays in the helper's settings
            deadline = time.time() + 15
            while time.time() < deadline and not (self.svc.get_session(sid)["state"] == "active" and self.svc.get_session(sid)["frames"] > 2):
                time.sleep(0.2)
            got = self.svc.get_session(sid)
            self.assertEqual((got["state"], got["width"], got["height"]), ("active", 320, 240), got)
            with self.assertRaises(ServiceError) as cm:                                 # one RTP port has one receiver
                self._start("cam")
            self.assertEqual((cm.exception.code, cm.exception.status), ("source_in_use", 409))
            self.assertNotIn(str(sdp), json.dumps(self.svc.list_sessions(), ensure_ascii=False))
            sender.kill()
            deadline = time.time() + 15
            while time.time() < deadline and self.svc.get_session(sid)["state"] != "stalled":
                time.sleep(0.2)
            seen = []
            for _ in range(8):                                                          # stays stalled: after its read timeout FFmpeg still hands back frames —
                got = self.svc.get_session(sid)                                         # a read that waited that long must not count as a new frame
                seen.append((got["state"], got["frames"], got["error"]))
                time.sleep(0.5)
            self.assertEqual({x[0] for x in seen}, {"stalled"}, seen)
            self.assertEqual(len({x[1] for x in seen}), 1, seen)
            self.assertEqual({x[2] for x in seen}, {"stream_no_data"}, seen)
            sender.wait(timeout=10)
            sender = send()                                                             # the device sends again: the picture returns
            deadline = time.time() + 15
            while time.time() < deadline and not (self.svc.get_session(sid)["state"] == "active" and self.svc.get_session(sid)["frames"] > seen[-1][1] + 2):
                time.sleep(0.2)
            got = self.svc.get_session(sid)
            self.assertEqual((got["state"], got["error"]), ("active", None), got)
        finally:
            sender.kill()
            sender.wait(timeout=10)


class PhysicalCameraNoGpu(unittest.TestCase):
    """What a real webcam revealed: a metadata node is not a camera · a large frame instead of the default 640x480 · the current frame, not stale buffered ones"""

    def test_display_found_after_the_service_started_before_login(self):
        from tasks import sessions
        keep = {k: os.environ.get(k) for k in sessions.DISPLAY_VARS}
        old_run = sessions._run
        try:
            for k in sessions.DISPLAY_VARS:
                os.environ.pop(k, None)
            sessions._run = lambda cmd, timeout=3.0: ""                       # before login: not in the user manager either
            self.assertIsNone(sessions.display_name())
            self.assertFalse(sessions.backend()["available"])
            sessions._run = lambda cmd, timeout=3.0: ("LANG=C.UTF-8\nDISPLAY=:1\nXAUTHORITY=/run/user/1000/gdm/Xauthority\nXDG_SESSION_TYPE=x11\n"
                                                      if cmd[:3] == ["systemctl", "--user", "show-environment"] else "")
            self.assertEqual(sessions.display_name(), ":1")                   # after login: found without restarting the server
            self.assertEqual((os.environ.get("DISPLAY"), os.environ.get("XAUTHORITY")), (":1", "/run/user/1000/gdm/Xauthority"))   # shared by the helper and xrandr
            os.environ["DISPLAY"] = ":7"
            self.assertEqual(sessions.display_name(), ":7")                   # if the process already has it, that value is used
        finally:
            sessions._run = old_run
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_camera_list_has_only_nodes_that_give_video(self):
        from tasks import sessions
        old = (sessions.video_nodes, sessions.is_capture_node)
        try:
            sessions.video_nodes = lambda: [(0, Path("/dev/video0")), (1, Path("/dev/video1")), (2, Path("/dev/video2"))]
            sessions.is_capture_node = lambda p: {"video0": True, "video1": False, "video2": True}[p.name]      # one webcam = video node + metadata node
            self.assertEqual([c["device"] for c in sessions.cameras()], [0, 2])
            self.assertEqual(sessions.sources()["camera"]["available"], True)
            sessions.is_capture_node = lambda p: False
            self.assertEqual(sessions.cameras(), [])
            self.assertEqual(sessions.sources()["camera"]["available"], False)
        finally:
            sessions.video_nodes, sessions.is_capture_node = old

    def test_metadata_node_is_refused_before_a_session_starts(self):
        from tasks import sessions
        node = next((p for _, p in sessions.video_nodes() if sessions.is_capture_node(p) is False), None)
        if node is None:
            self.skipTest("no camera with a metadata node is plugged in")
        for dev in (int(node.name[5:]), str(node)):
            with self.assertRaises(sessions.SessionError) as cm:
                sessions.normalize("camera", {"device": dev})
            self.assertEqual((cm.exception.code, cm.exception.status), ("source_invalid", 400))
            self.assertNotIn(str(node), [c["path"] for c in cm.exception.details["cameras"]])

    def test_plugged_camera_is_opened_large_and_read_fresh(self):
        try:
            from tasks import session_capture as sc
        except ImportError:
            self.skipTest("no OpenCV")
        cv2 = sc.cv2

        class Fake:
            made = []

            def __init__(self, dev):
                self.dev, self.sets, self.calls, self.fail_first = dev, [], [], Fake.fail_next
                Fake.fail_next = False
                Fake.made.append(self)

            def isOpened(self): return True
            def set(self, k, v): self.sets.append((k, v)); return True
            def get(self, k): return 30.0 if k == cv2.CAP_PROP_FPS else 0.0
            def grab(self): self.calls.append("grab"); return True
            def release(self): self.calls.append("release")

            def read(self):
                self.calls.append("read")
                if self.fail_first:
                    self.fail_first = False
                    return False, None
                return True, np.zeros((4, 4, 3), np.uint8)
        Fake.fail_next = False
        old = cv2.VideoCapture
        cv2.VideoCapture = Fake
        try:
            cam = sc.Camera({"device": 0})
            f = Fake.made[-1]
            self.assertIn((cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG")), f.sets)
            self.assertIn((cv2.CAP_PROP_FRAME_WIDTH, 1920), f.sets)
            self.assertIn((cv2.CAP_PROP_FRAME_HEIGHT, 1080), f.sets)
            self.assertIn((cv2.CAP_PROP_BUFFERSIZE, 1), f.sets)
            f.calls.clear()
            cam.last = time.time() - 0.2                                    # read at 5 frames per second (the camera gives 30) → drop the stale frames in the buffer and read the current one
            cam.read()
            self.assertEqual(f.calls, ["grab", "read"])
            f.calls.clear()
            cam.read()                                                      # when reading back to back at camera speed, nothing is dropped (the rate is not halved)
            self.assertEqual(f.calls, ["read"])
            Fake.fail_next = True                                           # a device that cannot read with the requested settings → reopened with the defaults
            n = len(Fake.made)
            cam = sc.Camera({"device": "/dev/video0"})
            self.assertEqual(len(Fake.made), n + 2)
            self.assertEqual(Fake.made[-1].sets, [(cv2.CAP_PROP_BUFFERSIZE, 1)])
            n = len(Fake.made)
            cam = sc.Camera({"device": "rtsp://camera.example/stream"})         # network cameras and files are not touched
            self.assertEqual((cam.live, Fake.made[-1].sets), (False, []))
            cam = sc.Camera({"file": "/nonexistent/video.mp4"})
            self.assertEqual((cam.live, Fake.made[-1].sets), (False, []))
        finally:
            cv2.VideoCapture = old


class AppFedSessionsNoGpu(unittest.TestCase):
    """Sessions the app captures and sends: the server opens nothing and puts the JPEGs the app sends into the same ring buffer — captures and clips work as before"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="tasks_test_"))
        self.svc = TaskService(root=self.root, server_instance_id="srv_test")

    def tearDown(self):
        self.svc.sessions.stop_all()
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def _jpeg(w=640, h=480, v=90):
        import cv2
        ok, buf = cv2.imencode(".jpg", np.full((h, w, 3), v, np.uint8))
        return buf.tobytes()

    def _start(self, **kw):
        body = {"kind": "screen", "source": {"from": "app", "label": KO["AppFedSessionsNoGpu._start.1"], "mode": "full"}, "fps": 10, "buffer_s": 5, "consent": {"capture": True}, **kw}
        return self.svc.start_session(body)

    def test_the_newest_frame_comes_with_its_age(self):
        """service.session_frame_age — what quick answers check before they call a frame 'the current scene'"""
        from unittest.mock import patch
        out = self._start()
        sid, ing = out["session"]["session_id"], out["ingest"]
        frame = self._jpeg()
        self.svc.push_session_frame(sid, ing["token"], frame)
        data, age = self.svc.session_frame_age(sid)
        self.assertEqual(data[:2], b"\xff\xd8")
        self.assertLess(age, 3)
        later = time.time() + 30
        with patch("tasks.service.time.time", return_value=later):
            self.assertGreater(self.svc.session_frame_age(sid)[1], 25)        # the input stopped — its newest frame is 30 s old
        with self.assertRaises(ServiceError) as cm:
            self.svc.session_frame_age("sess_nope")
        self.assertEqual(cm.exception.status, 404)

    def test_count_now_on_a_live_session_plans_the_photo_path_on_one_frame(self):
        """"How many right now" on a live input (count + scope frame): count 'one current frame' via the photo path, not with a watching plan. The frame is grabbed at run time, and a stale frame is not used to answer"""
        out = self._start()
        s, ing = out["session"], out["ingest"]
        sid = s["session_id"]
        self.svc.push_session_frame(sid, ing["token"], self._jpeg())
        t = people_task("t_now", s["input_id"])
        t["inputs"] = [{"input_id": s["input_id"], "kind": "screen"}]
        self.svc.put_task(t)                                                 # count + scope frame
        made = self.svc.make_plan("t_now")
        plan = made["plan"]
        self.assertEqual([n["block"] for n in plan["nodes"]], ["source.session_frame", "detect", "objects.deduplicate", "aggregate.count", "output.answer"])
        self.assertEqual(plan["nodes"][0]["params"], {"input_id": s["input_id"], "session_id": sid, "max_age_s": planner.SNAPSHOT_MAX_AGE_S})
        self.assertEqual(plan["inputs"], [{"input_id": s["input_id"], "kind": "screen", "session_id": sid}])
        self.assertTrue(plan["quality"]["scope"].startswith(KO["AppFedSessionsNoGpu.test_count_now_on_a_live_session_plans_the_photo_path_on_one_frame.1"]))
        if DET is not None:                                                  # a watch duration cannot be used in a one-frame plan
            ed = self.svc.make_plan("t_now", plan["plan_id"], overrides={"duration_s": 6}, expected_base_revision=1)
            self.assertEqual((ed["plan"], [r["code"] for r in ed["readiness"]["reasons"]]), (None, ["edit_not_possible"]))
        read = {"spec_version": "efantas.task/v0", "task_id": "t_now_read", "request": KO["AppFedSessionsNoGpu.test_count_now_on_a_live_session_plans_the_photo_path_on_one_frame.2"], "action": "find",      # 'read the text' on a live input → read it from the current frame
                "inputs": [{"input_id": s["input_id"], "kind": "screen"}], "roles": [{"role_id": "text", "concept": "text"}], "conditions": [],
                "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": "text"}}
        self.svc.put_task(read)
        self.assertEqual([n["block"] for n in self.svc.make_plan("t_now_read")["plan"]["nodes"]],
                         ["source.session_frame", "detect.text", "ocr.text", "aggregate.count", "output.answer"])
        if DET is not None:                                                  # on a live input, 'find objects with text on them' also looks at the current frame (text lines are read from one frame only)
            by_text = {"spec_version": "efantas.task/v0", "task_id": "t_now_sign", "request": KO["AppFedSessionsNoGpu.test_count_now_on_a_live_session_plans_the_photo_path_on_one_frame.3"], "action": "find",
                       "inputs": [{"input_id": s["input_id"], "kind": "screen"}],
                       "roles": [{"role_id": "sign", "concept": "sign"}, {"role_id": "text", "concept": "text", "parent_role_id": "sign"}],
                       "conditions": [{"condition_id": "c", "role_id": "text", "kind": "text", "operator": "contains", "value": "EXIT"}],
                       "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}},
                       "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": "sign"}}
            self.svc.put_task(by_text)
            self.assertEqual([n["block"] for n in self.svc.make_plan("t_now_sign")["plan"]["nodes"]][:2], ["source.session_frame", "detect.open"])
        watch = dict(t, task_id="t_watch", aggregate={"kind": "count", "of": "person", "scope": "unique_tracks"})   # a count over time is watched as before
        self.svc.put_task(watch)
        self.assertEqual(self.svc.make_plan("t_watch")["plan"]["nodes"][0]["block"], "source.session")
        run = {"run_id": "run_snap", "created_at": device.now()}
        snap = self.svc._take_snapshot(run, sid, planner.SNAPSHOT_MAX_AGE_S)
        self.assertEqual((snap["session_id"], snap["seq"] >= 0, len(snap["sha256"]), Path(snap["path"]).is_file()), (sid, True, 64, True))
        self.assertEqual(contract.sha256_file(Path(snap["path"])), snap["sha256"])
        from datetime import datetime, timedelta, timezone
        late = {"run_id": "run_late", "created_at": (datetime.now(timezone.utc) + timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        with self.assertRaises(ServiceError) as cm:                          # there are only frames from well before the question (the input stopped) — 'now' is not answered with them
            self.svc._take_snapshot(late, sid, planner.SNAPSHOT_MAX_AGE_S)
        self.assertEqual((cm.exception.code, cm.exception.retryable), ("session_stalled", True))
        (self.root / "runs" / "run_snap" / "snapshot.jpg").unlink(missing_ok=True)
        # a frame's age is measured from the request time (fractional seconds) — measured with created_at truncated to seconds, a 3.6-second-old frame could pass the limit (3 s) (found in the post-integration check)
        newest = self.svc.sessions._state(sid)["index"][-1][2]
        for age, stalled in ((2.0, False), (3.6, True)):
            rid = f"run_age_{int(age * 10)}"
            self.svc._asked_ts[rid] = newest + age
            run = {"run_id": rid, "created_at": datetime.fromtimestamp(newest + age, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            if stalled:
                with self.assertRaises(ServiceError) as cm:
                    self.svc._take_snapshot(run, sid, planner.SNAPSHOT_MAX_AGE_S)
                self.assertEqual(cm.exception.code, "session_stalled")
            else:
                self.assertTrue(Path(self.svc._take_snapshot(run, sid, planner.SNAPSHOT_MAX_AGE_S)["path"]).is_file())
                (self.root / "runs" / rid / "snapshot.jpg").unlink(missing_ok=True)

    def test_a_live_input_reports_its_size_once_a_frame_has_arrived(self):
        """The size of an app-fed session is known only after the first frame arrives — an input lookup gives null for both before that, and the session's current size after"""
        out = self._start()
        s, ing = out["session"], out["ingest"]
        pr = self.svc.get_input(s["input_id"])["probe"]
        self.assertEqual((pr["width"], pr["height"]), (None, None))
        self.svc.push_session_frame(s["session_id"], ing["token"], self._jpeg(640, 480))
        pr = self.svc.get_input(s["input_id"])["probe"]
        self.assertEqual((pr["width"], pr["height"], pr["decodable"]), (640, 480, True))
        self.svc.sessions.stop_all()                                        # a finished session: the stored values as is (the lookup does not fail)
        self.assertIn("probe", self.svc.get_input(s["input_id"]))

    def test_the_frame_of_a_moment_is_picked_by_its_time_not_by_seconds_before_the_newest(self):
        """Counting 'N seconds before the newest frame' picks a frame further in the past by the length of any pause in the input — the frame at question time is picked by its timestamp"""
        out = self._start(buffer_s=30)
        sid, tok = out["session"]["session_id"], out["ingest"]["token"]
        for v in (40, 90, 140):
            self.svc.push_session_frame(sid, tok, self._jpeg(v=v))
            time.sleep(0.35)
        idx = self.svc.sessions._state(sid)["index"]
        self.assertEqual(len(idx), 3)
        for seq, _, ts in idx:
            self.assertEqual(self.svc.sessions.frame(sid, at_ts=ts)[1]["seq"], seq)
        self.assertEqual(self.svc.sessions.frame(sid, at_ts=idx[-1][2] + 60)[1]["seq"], idx[-1][0])        # a time after the newest one → the newest frame
        from tasks import sessions as _sessions
        with self.assertRaises(_sessions.SessionError) as cm:
            self.svc.sessions.frame(sid, at_ts=idx[0][2] - 60)
        self.assertEqual(cm.exception.code, "capture_out_of_range")

    def test_a_run_on_a_live_frame_that_did_not_succeed_leaves_no_picture_of_it(self):
        """When a live 'current frame' run is cancelled, fails or is interrupted, no picture from that frame is left — not only the original (e0) but also the box image already written (e1) and the crops"""
        out = self._start()
        s = out["session"]
        self.svc.push_session_frame(s["session_id"], out["ingest"]["token"], self._jpeg())
        t = people_task("t_gone", s["input_id"])
        t["inputs"] = [{"input_id": s["input_id"], "kind": "screen"}]
        self.svc.put_task(t)
        made = self.svc.make_plan("t_gone")
        plan, now = made["plan"], device.now()
        self.svc._save = lambda run: None                                    # saving the record is not what this test checks (it checks only the files left)
        for state in ("cancelled", "failed", "interrupted", "succeeded"):
            rid = f"run_{state}"
            rd = self.svc.store.run_dir(rid)
            (rd / "evidence").mkdir(parents=True)
            for name in ("snapshot.jpg", f"evidence/{rid}.e0.jpg", f"evidence/{rid}.e1.jpg", f"evidence/{rid}.e2.jpg"):
                (rd / name).write_bytes(self._jpeg())
            run = {"spec_version": contract.SPEC_VERSION["run"], "run_id": rid, "task_id": "t_gone", "plan_id": plan["plan_id"], "plan_revision": plan["plan_revision"],
                   "plan_sha256": made["plan_sha256"], "command_id": f"cmd_{state}", "server_instance_id": "srv_test", "device_id": plan["device"]["device_id"],
                   "input_ids": [s["input_id"]], "state": "running", "readiness": plan["readiness"], "quality": plan["quality"], "created_at": now, "updated_at": now,
                   "started_at": now, "node_states": [{"node_id": n["node_id"], "state": "pending"} for n in plan["nodes"]]}
            self.svc._finish(run, state, error=None if state == "succeeded" else {"code": "x", "message": "x", "retryable": False},
                             result={"summary": "x", "data": {"items": [], "evidence": []}} if state == "succeeded" else None)
            left = sorted(p.name for p in rd.rglob("*.jpg"))
            self.assertEqual(left, [f"{rid}.e0.jpg", f"{rid}.e1.jpg", f"{rid}.e2.jpg"] if state == "succeeded" else [], state)

    def test_start_push_capture_clip_and_stop(self):
        from tasks import sessions
        self.assertTrue(self.svc.session_sources()["app"]["available"])
        with self.assertRaises(ServiceError) as cm:
            self.svc.start_session({"kind": "screen", "source": {"from": "app"}})
        self.assertEqual(cm.exception.code, "consent_required")
        out = self._start()
        s, ing = out["session"], out["ingest"]
        sid = s["session_id"]
        self.assertEqual((s["kind"], s["state"], s["source"]["from"], s["label"]), ("screen", "starting", "app", KO["AppFedSessionsNoGpu.test_start_push_capture_clip_and_stop.1"]))
        self.assertEqual((ing["path"], ing["content_type"], ing["max_fps"]), (f"/api/v1/sessions/{sid}/frames", "image/jpeg", 10.0))
        self.assertNotIn("token", json.dumps(s))                             # the token does not appear in a session lookup — only the starter knows it
        self.assertNotIn(ing["token"], json.dumps(self.svc.list_sessions()))
        for bad, code in ((None, "session_token_invalid"), ("x" * 32, "session_token_invalid")):
            with self.assertRaises(ServiceError) as cm:
                self.svc.push_session_frame(sid, bad, self._jpeg())
            self.assertEqual((cm.exception.code, cm.exception.status), (code, 403))
        with self.assertRaises(ServiceError) as cm:
            self.svc.push_session_frame(sid, ing["token"], b"not a jpeg at all")
        self.assertEqual(cm.exception.code, "frame_invalid")
        with self.assertRaises(ServiceError) as cm:                           # PNG is not accepted
            import cv2
            self.svc.push_session_frame(sid, ing["token"], cv2.imencode(".png", np.zeros((80, 80, 3), np.uint8))[1].tobytes())
        self.assertEqual(cm.exception.code, "frame_invalid")
        old = sessions.APP_MAX_BYTES
        sessions.APP_MAX_BYTES = 100
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.push_session_frame(sid, ing["token"], self._jpeg())
            self.assertEqual((cm.exception.code, cm.exception.status), ("frame_too_large", 413))
        finally:
            sessions.APP_MAX_BYTES = old
        self.assertEqual(self.svc.get_session(sid)["state"], "starting")     # the refused one did not go into the buffer
        got = []
        for i in range(6):
            got.append(self.svc.push_session_frame(sid, ing["token"], self._jpeg(v=40 + i * 30)))
            time.sleep(0.11)
        self.assertEqual([g["accepted"] for g in got], [True] * 6)
        self.assertEqual(self.svc.push_session_frame(sid, ing["token"], self._jpeg())["accepted"], True)
        fast = self.svc.push_session_frame(sid, ing["token"], self._jpeg())  # sending again right away is not accepted (rate cap)
        self.assertEqual((fast["accepted"], fast["reason"]), (False, "too_fast"))
        st = self.svc.get_session(sid)
        self.assertEqual((st["state"], st["frames"], st["buffered"], st["width"], st["height"]), ("active", 7, 7, 640, 480))
        time.sleep(0.11)
        big = self.svc.push_session_frame(sid, ing["token"], self._jpeg(2560, 1440))   # large pictures are stored downscaled
        self.assertEqual((big["accepted"], big["width"], big["height"]), (True, 1920, 1080))
        cap = self.svc.register_session_capture(sid)
        self.assertEqual((cap["kind"], cap["origin"], cap["source"]["session_id"], cap["source"]["kind"], cap["probe"]["width"]), ("image", "capture", sid, "screen", 1920))
        clip = self.svc.register_session_clip(sid, 1.0)
        self.assertEqual((clip["kind"], clip["source"]["session_id"]), ("video", sid))
        spool = Path(self.svc.sessions.spool(sid))
        self.assertTrue(any(spool.glob("f*.jpg")))
        self.assertFalse(list(spool.glob("helper.log")))                     # there is no helper process
        stopped = self.svc.stop_session(sid, {})["session"]
        self.assertEqual(stopped["state"], "stopped")
        self.assertFalse(spool.exists())                                      # turning it off removes the buffer — only registered captures and clips stay
        with self.assertRaises(ServiceError) as cm:
            self.svc.push_session_frame(sid, ing["token"], self._jpeg())
        self.assertEqual(cm.exception.code, "session_not_active")

    def test_same_start_command_returns_the_same_session_and_ingest(self):
        cid = "cmd_" + "a" * 32
        a = self._start(command_id=cid, kind="camera", source={"from": "app", "label": KO["AppFedSessionsNoGpu.test_same_start_command_returns_the_same_session_and_ingest.1"]})
        b = self._start(command_id=cid, kind="camera", source={"from": "app", "label": KO["AppFedSessionsNoGpu.test_same_start_command_returns_the_same_session_and_ingest.2"]})
        self.assertEqual((a["session"]["session_id"], a["ingest"]["token"]), (b["session"]["session_id"], b["ingest"]["token"]))
        self.assertEqual((a["session"]["kind"], a["session"]["label"]), ("camera", KO["AppFedSessionsNoGpu.test_same_start_command_returns_the_same_session_and_ingest.3"]))
        self.assertEqual(len([s for s in self.svc.list_sessions()["sessions"] if s["state"] in ("starting", "active", "stalled")]), 1)

    def test_session_ends_when_the_app_stops_sending(self):
        from tasks import sessions
        out = self._start()
        sid, tok = out["session"]["session_id"], out["ingest"]["token"]
        self.svc.push_session_frame(sid, tok, self._jpeg())
        old = sessions.APP_GONE_S
        sessions.APP_GONE_S = 0.2
        try:
            time.sleep(0.35)
            st = self.svc.get_session(sid)
            self.assertEqual((st["state"], st["stop_reason"], st["error"]), ("stopped", "source_ended", "app_stopped_sending"))
        finally:
            sessions.APP_GONE_S = old

    def test_server_captured_sessions_do_not_accept_frames(self):
        from tasks import sessions
        with self.assertRaises(ServiceError) as cm:
            self.svc.push_session_frame("sess_nope", "t", self._jpeg())
        self.assertEqual((cm.exception.code, cm.exception.status), ("session_not_found", 404))
        with self.assertRaises(sessions.SessionError) as cm:
            sessions.normalize("video", {"from": "app"})
        self.assertEqual(cm.exception.code, "source_invalid")
        src, name = sessions.normalize("screen", {"from": "app", "label": "a\x00b" + "c" * 200, "mode": "nope", "device": "/dev/video0"})
        self.assertEqual((set(src), src["label"][:3], len(src["label"])), ({"from", "label"}, "a b", 80))   # other keys are dropped · no control characters · length limit


class FreshInstallNoGpu(unittest.TestCase):
    """What a freshly installed PC revealed: guidance that fits the install stage · ready only when every needed file is present · no claiming measurements of a path that is not used"""

    def test_missing_detector_reason_follows_the_install_stage(self):
        old = device.runtime_dir
        tmp = Path(tempfile.mkdtemp(prefix="rt_"))
        try:
            device.runtime_dir = lambda: tmp / "none"                       # no runtime folder → installation is needed
            r = planner._no_detector_reason("det")
            self.assertEqual((r["code"], r["node_id"], r["required_capability"]), ("device_runtime_missing", "det", "detect"))
            self.assertIn("install_pc.sh", i18n.source_text(r["message"]))           # sentences of the stored plan are an ID plus values (Msg) — the source text goes into the plan
            device.runtime_dir = lambda: tmp                                # installed (the folder exists) → asks to prepare the detector
            r = planner._no_detector_reason("trk")
            self.assertEqual((r["code"], r["node_id"]), ("detector_not_deployed", "trk"))
            self.assertNotIn("install_pc.sh", i18n.source_text(r["message"]))
        finally:
            device.runtime_dir = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_video_plan_before_the_detector_is_prepared_asks_for_setup(self):
        """A user who picks a video before preparing the detector: they must get 'prepare the detector', not a server error"""
        import cv2
        root = Path(tempfile.mkdtemp(prefix="tasks_test_"))
        old_det, old_rt = device.detector, device.runtime_dir
        try:
            device.detector = lambda: None
            device.runtime_dir = lambda: root                               # installed (the folder exists)
            svc = TaskService(root=root, server_instance_id="srv_test")
            vp = root / "clip.mp4"
            vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
            for _ in range(12):
                vw.write(np.full((48, 64, 3), 90, np.uint8))
            vw.release()
            vin = svc.register_path(str(vp))
            for tid, concept in (("t_vid_person", "person"), ("t_vid_dog", "dog")):
                task = people_task(tid, vin["input_id"], concept)
                task["inputs"] = [{"input_id": vin["input_id"], "kind": "video"}]
                task["aggregate"]["scope"] = "unique_tracks"
                svc.put_task(task)
                out = svc.make_plan(tid)
                rd = out["readiness"]
                self.assertEqual(rd["state"], "needs_setup")
                self.assertIn("detector_not_deployed", [r["code"] for r in rd["reasons"]])
        finally:
            device.detector, device.runtime_dir = old_det, old_rt
            shutil.rmtree(root, ignore_errors=True)

    def test_local_commands_run_in_the_servers_python_environment(self):
        import orchestrator as orch
        here = str(Path(sys.executable).parent)
        old = os.environ.get("PATH", "")
        os.environ["PATH"] = os.pathsep.join(x for x in old.split(os.pathsep) if x != here) or "/usr/bin:/bin"    # a server started by hand: the venv is not on PATH
        try:
            self.assertEqual(orch.local_env()["PATH"].split(os.pathsep)[0], here)
            self.assertEqual(orch.local_env()["PATH"].split(os.pathsep).count(here), 1)
            got = orch.ssh("local", "command -v python3").strip()            # python3 in the engine build/verify commands must be the same environment as the server
            self.assertEqual(str(Path(got).parent), here)
        finally:
            os.environ["PATH"] = old

    def test_text_side_needs_weights_preprocessor_and_tokenizer(self):
        import huggingface_hub
        old = huggingface_hub.try_to_load_from_cache
        have = set()
        huggingface_hub.try_to_load_from_cache = lambda repo, name, **kw: f"/cache/{repo}/snap/{name}" if name in have else None
        try:
            have.update({"model.safetensors", "config.json"})               # only what is downloaded for building the engine — not enough for text embeddings
            self.assertIsNone(device.text_side_cached("org/clip"))
            have.add("preprocessor_config.json")
            self.assertIsNone(device.text_side_cached("org/clip"))
            have.add("vocab.json")                                          # the tokenizer is either vocab.json or tokenizer.json
            self.assertEqual(device.text_side_cached("org/clip"), "/cache/org/clip/snap/model.safetensors")
            have.discard("vocab.json"); have.add("tokenizer.json")
            self.assertTrue(device.text_side_cached("org/clip"))
            have.discard("model.safetensors")
            self.assertIsNone(device.text_side_cached("org/clip"))
            self.assertIsNone(device.text_side_cached(None))
        finally:
            huggingface_hub.try_to_load_from_cache = old

    def test_setup_status_says_what_is_missing_and_how_to_get_it(self):
        from tasks import setup
        names = ("runtime_dir", "detector", "matcher", "verifier", "open_detector", "plate_detector", "ocr_models")
        old = {n: getattr(device, n) for n in names}
        tmp = Path(tempfile.mkdtemp(prefix="setup_"))
        rev = "a" * 40
        try:
            device.runtime_dir = lambda: tmp / "none"                       # a PC with nothing
            device.detector = device.matcher = lambda: None
            device.verifier = lambda: {"card_id": device.VERIFIER, "cached": False, "revision": "unknown"}
            device.open_detector = lambda: {"card_id": device.OPEN_DETECTOR, "weights_cached": False, "revision": "unknown"}
            device.plate_detector = lambda: {"card_id": device.PLATE_DETECTOR, "weights_cached": False, "revision": "unknown"}
            device.ocr_models = lambda: {"ready": False}
            st = setup.status({"available": {"external": False, "local": False}})
            self.assertEqual([i["id"] for i in st["items"]], ["runtime", "detector", "attribute_matcher", "attribute_verifier", "open_detector", "plate_detector", "ocr", "person_reid", "llm"])
            self.assertTrue(all(i["state"] == "missing" and i["how"] for i in st["items"]))
            self.assertEqual((st["next"], set(st["features"].values())), ("runtime", {False}))
            by = {i["id"]: i for i in st["items"]}
            self.assertEqual(by["detector"]["how"]["body"], {"layer": "detector", "card": setup.DEFAULT_DETECTOR})       # building the engine goes through device deployment
            self.assertEqual(by["open_detector"]["how"]["body"], {"item": "open_detector", "consent": {"download": True}})
            self.assertEqual((by["detector"]["required"], by["open_detector"]["required"]), (True, False))
            device.runtime_dir = lambda: tmp                                # installed → next is the detector
            self.assertEqual(setup.status()["next"], "detector")
            device.detector = lambda: {"card_id": setup.DEFAULT_DETECTOR, "engine_exists": True, "revision": rev}
            device.matcher = lambda: {"card_id": setup.DEFAULT_MATCHER, "engine_exists": True, "text_model_cached": False, "revision": rev}
            st = setup.status()
            by = {i["id"]: i for i in st["items"]}
            self.assertEqual((st["next"], by["detector"]["state"], by["attribute_matcher"]["state"]), (None, "ready", "incomplete"))   # the engine exists but the text-side files are missing
            self.assertNotIn("how", by["detector"])
            self.assertEqual(by["detector"]["model"]["revision"], rev)
            self.assertEqual((st["features"]["count_and_find"], st["features"]["attributes"], "natural_language" in st["features"]), (True, False, False))
            if by["detector"]["model"]["checked_revision"]:                 # if the default card is registered, compare with the checked revision
                self.assertIs(by["detector"]["model"]["revision_matches_checked"], False)
            device.detector = lambda: {"card_id": "hf:other/detector", "engine_exists": False, "revision": rev}   # another detector was chosen but it has no engine
            by = {i["id"]: i for i in setup.status()["items"]}
            self.assertEqual((by["detector"]["how"]["body"], by["detector"]["model"]["card_id"]), ({"layer": "detector", "card": "hf:other/detector"}, "hf:other/detector"))
            self.assertTrue(all(i["how"]["body"]["card"] == i["model"]["card_id"] for i in by.values() if (i.get("how") or {}).get("kind") == "deploy"))   # the two fields the app compares
        finally:
            for n, f in old.items():
                setattr(device, n, f)
            shutil.rmtree(tmp, ignore_errors=True)

    def test_setup_prepare_downloads_only_safe_files_of_builtin_models(self):
        from tasks import downloads, setup
        with self.assertRaises(setup.SetupError) as cm:                     # items that build an engine are not accepted here
            setup.prepare("detector")
        self.assertEqual(cm.exception.code, "setup_item_not_downloadable")
        old = downloads.hf_snapshot                                         # downloads handles the download (progress, cancel) — that slot is swapped out
        tmp = Path(tempfile.mkdtemp(prefix="snap_"))
        snap = tmp / ("b" * 40)
        snap.mkdir()
        seen = {}

        def fake(repo, allow, revision=None, progress=None, **kw):
            seen.update(repo=repo, patterns=list(allow or []), revision=revision, kw=kw)
            return str(snap)
        downloads.hf_snapshot = fake
        try:
            (snap / "config.json").write_text("{}")
            with self.assertRaises(setup.SetupError) as cm:                 # a repository without safetensors does not count as ready
                setup.prepare("plate_detector")
            self.assertEqual(cm.exception.code, "format_not_supported")
            (snap / "model.safetensors").write_bytes(b"x")
            out = setup.prepare("plate_detector")
            self.assertEqual((out["item"], out["card_id"], out["revision"]), ("plate_detector", device.PLATE_DETECTOR, "b" * 40))
            self.assertEqual(seen["repo"], device.PLATE_DETECTOR.split(":", 1)[1])
            self.assertIn("model.safetensors", seen["patterns"])
            self.assertFalse(any(x.endswith((".bin", ".pt", ".pth", ".ckpt", ".pkl")) or "*" in x for x in seen["patterns"]))   # no pickle weights, no wildcards
            self.assertIsNone(seen["revision"])                              # main is downloaded (the received commit is recorded)
            if out["checked_revision"]:
                self.assertIs(out["revision_matches_checked"], False)
        finally:
            downloads.hf_snapshot = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_measured_basis_only_when_the_measured_path_is_used(self):
        import domains
        from tasks import attributes as A
        g = domains.load("urban_street")["targets"]["person"]["groups"]
        cal = A.calibration()
        cond = lambda cid, attr, val: ({"condition_id": cid, "attribute": attr, "operator": "equals", "value": val}, A.resolve("person", attr, val, g)[0])
        gender = [cond("w", "gender", "woman")]
        if A.evidence_for("person", gender[0][1], cal)[0]["state"] != "measured":
            self.skipTest("no gender measurement threshold")
        node = lambda groups: [{"block": "attribute.clip", "params": {"verifier": {"groups": groups}} if groups else {}}]
        with_recheck = planner._attr_quality("person", gender, False, nodes=node(["gender"]))
        without = planner._attr_quality("person", gender, False, nodes=node(None))
        self.assertEqual(with_recheck["basis"], "measured")
        self.assertIsInstance(with_recheck["metrics"]["w:gender=" + gender[0][1][0]["label"]], float)
        self.assertEqual(without["basis"], "none")                          # values measured on the verifier path are not a basis for a plan without the verifier
        self.assertTrue(all(str(v).startswith("unmeasured") for v in without["metrics"].values()), without["metrics"])
        self.assertIn(KO["FreshInstallNoGpu.test_measured_basis_only_when_the_measured_path_is_used.2"], i18n.source_text(without["scope"]))
        top = [cond("b", "top.color", "black")]                             # groups the verifier does not handle do not depend on whether the verifier exists
        self.assertEqual(planner._attr_quality("person", top, False, nodes=node(None))["basis"],
                         planner._attr_quality("person", top, False, nodes=node(["gender"]))["basis"])
        self.assertEqual(planner._attr_quality("person", gender, False)["basis"], "measured")     # old calls that pass no node work as before


class AttributeNoGpu(unittest.TestCase):
    """2-5 · 2-6: vocabulary mapping (no widening), the same-person rule, judging by measured thresholds — without a GPU"""

    def test_vocabulary_never_broadens(self):
        import domains
        from tasks import attributes as A
        g = domains.load("urban_street")["targets"]["person"]["groups"]
        self.assertEqual(A.resolve("person", "headwear.type", "fedora", g)[1]["code"], "value_not_supported")      # out-of-vocabulary values are not widened
        self.assertEqual(A.resolve("person", "bottom.material", "denim", g)[1]["code"], "attribute_not_supported")
        parts, _ = A.resolve("person", "headwear.type", KO["AttributeNoGpu.test_vocabulary_never_broadens.1"], g)           # beanie is one pass of its dedicated group (with a 'no hat' option inside the group) — not turned into 'hat or cap'
        self.assertEqual(parts, [{"group": "headwear_style", "label": "a knit beanie", "negate": False}])
        parts, _ = A.resolve("person", "outerwear.material", KO["AttributeNoGpu.test_vocabulary_never_broadens.2"], g)
        self.assertEqual([(p["group"], p["label"]) for p in parts], [("outerwear", "a jacket or coat"), ("outerwear_material", "leather")])
        self.assertEqual(A.resolve("object", "color", KO["AttributeNoGpu.test_vocabulary_never_broadens.3"], A.object_groups("tumbler"))[0], [{"group": "color", "label": "pink", "negate": False}])
        self.assertEqual(A.resolve("object", "material", "steel", A.object_groups("tumbler"))[1]["code"], "attribute_not_supported")
        self.assertEqual(A.object_groups("pink{}tumbler")["color"]["template"], "a photo of a {} pinktumbler")   # braces in the name do not break the sentence template
        parts, _ = A.resolve("person", "outerwear.color", KO["AttributeNoGpu.test_vocabulary_never_broadens.4"], g)
        self.assertEqual([(p["group"], p["label"]) for p in parts], [("outerwear", "a jacket or coat"), ("top_color", "black")])
        parts, _ = A.resolve("person", "person.headwear.color", "red", g, role_ids=("person",))
        self.assertTrue(parts[0]["negate"] and parts[1] == {"group": "headwear_color", "label": "red", "negate": False})

    def test_same_person_rule(self):
        """A's hat + B's jacket → nobody has 'both'. An occluded attribute stays unknown"""
        from tasks import worker
        r = worker.Runner({"plan": {"nodes": [], "edges": []}, "run_id": "run_t", "input": {}, "evidence_dir": "/tmp"})
        fr = {"input_id": "in", "frame_index": 0, "pts_s": 0, "width": 10, "height": 10}
        people = [{"object_id": f"person_{i}", "role_id": "person", "frame_ref": fr} for i in (1, 2, 3)]
        A = lambda oid, cid, truth: {"object_id": oid, "condition_id": cid, "truth": truth, **({"reason": KO["AttributeNoGpu.test_same_person_rule.1"], "reason_code": "occluded"} if truth == "unknown" else {})}
        r.incoming = {("m", "objects"): ("dedup", "objects"), ("m", "attributes"): ("attr", "attributes")}
        r.ports = {("dedup", "objects"): people, ("attr", "attributes"): [A("person_1", "hat", "true"), A("person_1", "jacket", "false"),
                                                                           A("person_2", "hat", "false"), A("person_2", "jacket", "true"),
                                                                           A("person_3", "hat", "unknown"), A("person_3", "jacket", "true")]}
        r.b_match_parent({"node_id": "m", "params": {"role_id": "person", "child_conditions": [], "self_conditions": ["hat", "jacket"],
                                                     "match": {"semantics": "strict", "expr": {"op": "all", "args": [
                                                         {"op": "condition", "condition_id": "hat"}, {"op": "condition", "condition_id": "jacket"}]}}}})
        out = {p["object_id"]: p for p in r.ports[("m", "predicates")]}
        self.assertEqual([out[f"person_{i}"]["value"] for i in (1, 2, 3)], ["false", "false", "unknown"])
        self.assertEqual(out["person_3"]["reason_code"], "occluded")

    def test_decide_with_calibration(self):
        from tasks import worker
        cal = {"targets": {"person": {"headwear": {"dataset": "pa100k", "labels": {
            "a hat or cap": {"true": {"state": "unreliable", "best_precision": 0.53}, "false": {"state": "measured", "min_prob": 0.4, "precision": 0.98}},
            "no hat, bare head": {"true": {"state": "measured", "min_prob": 0.4, "precision": 0.98}, "false": {"state": "unreliable"}}}}}}}
        r = worker.Runner({"plan": {"nodes": [], "edges": []}, "run_id": "run_t", "input": {}, "evidence_dir": "/tmp", "calibration": cal})
        hat = lambda lb, p: {"label": lb, "prob": p}
        self.assertEqual(r._decide("person", "headwear", "a hat or cap", hat("a hat or cap", 0.9), 0.5)[0:2][0], "unknown")     # not trustworthy enough by measurement
        self.assertEqual(r._decide("person", "headwear", "a hat or cap", hat("a hat or cap", 0.9), 0.5)[1][0], "attribute_unreliable")
        self.assertEqual(r._decide("person", "headwear", "a hat or cap", hat("no hat, bare head", 0.6), 0.5)[0], "false")
        self.assertEqual(r._decide("person", "headwear", "no hat, bare head", hat("no hat, bare head", 0.35), 0.5)[0], "unknown")
        v, why, thr = r._decide("person", "headwear_color", "red", hat("red", 0.7), 0.5)                                    # no measurement → default rule + a no-basis mark
        self.assertEqual((v, why[0], thr), ("true", "unmeasured", 0.5))

    def test_unknown_parts_keep_their_own_reason(self):
        """Multi-part condition: when the first part is true without measurement and the second part is occluded, the reason for unknown is 'occluded' — it is not covered by the generic sentence ('could not judge the attribute').
        The order where the first part is occluded, and decided cases (first part false without measurement → false · no-measurement mark), stay as they are."""
        from tasks import worker
        r = worker.Runner({"plan": {"nodes": [], "edges": []}, "run_id": "run_t", "input": {}, "evidence_dir": "/tmp"})
        parts = [{"group": "headwear_color", "label": "red", "negate": False}, {"group": "headwear", "label": "a hat or cap", "negate": False}]
        P = lambda ps: {"target_type": "person", "conditions": [{"condition_id": "c", "operator": "equals", "parts": ps}]}   # noqa: E731
        obs = lambda label: {"groups": {"headwear_color": {"label": label, "prob": 0.7}}, "unjudged": ["headwear"], "gates": {}}   # noqa: E731
        minp = {"headwear_color": 0.5, "headwear": 0.5}
        truth, main, why = r._cond_truths(P(parts), obs("red"), minp)["c"]
        self.assertEqual((truth, why[0]), ("unknown", "occluded"))
        it = r._attr_item({"params": {}, "model": {"card_id": "m"}}, {"object_id": "person_1", "frame_ref": {"input_id": "in", "frame_index": 0}},
                          {"condition_id": "c", "attribute": "headwear.color"}, truth, main, why)
        self.assertEqual((it["reason_code"], i18n.source_text(it["reason"])), ("occluded", KO["AttributeNoGpu.test_unknown_parts_keep_their_own_reason.1"]))
        self.assertEqual(r._cond_truths(P(parts[::-1]), obs("red"), minp)["c"][2][0], "occluded")
        truth, _, why = r._cond_truths(P(parts), obs("blue"), minp)["c"]
        self.assertEqual((truth, why[0]), ("false", "unmeasured"))


class InterpretWithFakeLLM(unittest.TestCase):
    """3-2: only the interpretation flow, with simulated LLM answers — storing, clarification, one retry, refusal, overwriting server fields"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="tasks_interp_"))
        import cv2
        p = self.root / "gray.png"
        cv2.imwrite(str(p), np.full((48, 64, 3), 127, np.uint8))
        self.answers = []
        self.calls = []

        def fake(messages):
            self.calls.append(messages)
            return self.answers.pop(0), "fake-model"
        self.svc = TaskService(root=self.root, server_instance_id="srv_test", interpreter=fake)
        self.inp = self.svc.register_path(str(p))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    PEOPLE = {"action": "count", "roles": [{"role_id": "person", "concept": KO["InterpretWithFakeLLM.1"]}], "conditions": [],
              "aggregate": {"kind": "count", "of": "person", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}

    def test_task_is_stored_with_server_fields(self):
        bad_fields = dict(self.PEOPLE, task_id="llm_chosen", inputs=[{"input_id": "other", "kind": "video"}], request=KO["InterpretWithFakeLLM.test_task_is_stored_with_server_fields.1"])
        self.answers = [json.dumps({"kind": "task", "task": bad_fields, "summary": KO["InterpretWithFakeLLM.test_task_is_stored_with_server_fields.2"], "assumptions": [KO["InterpretWithFakeLLM.test_task_is_stored_with_server_fields.3"]]})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_task_is_stored_with_server_fields.4"], self.inp["input_id"])
        self.assertEqual(status, 201)
        t = out["task"]
        self.assertNotEqual(t["task_id"], "llm_chosen")
        self.assertEqual((t["request"], t["inputs"]), (KO["InterpretWithFakeLLM.test_task_is_stored_with_server_fields.5"], [{"input_id": self.inp["input_id"], "kind": "image"}]))
        self.assertEqual(out["interpretation"]["assumptions"], [KO["InterpretWithFakeLLM.test_task_is_stored_with_server_fields.6"]])
        self.assertEqual(self.svc.get_task(t["task_id"])["task"], t)

    def test_one_retry_with_feedback_then_accept(self):
        broken = {k: v for k, v in self.PEOPLE.items() if k != "output"}
        self.answers = [json.dumps({"kind": "task", "task": broken}), json.dumps({"kind": "task", "task": self.PEOPLE})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_one_retry_with_feedback_then_accept.1"], self.inp["input_id"])
        self.assertEqual((status, out["interpretation"]["attempts"]), (201, 2))
        self.assertIn("Fix the errors", self.calls[1][-1]["content"])          # the second call carries the list of errors

    def test_clarify_stores_nothing(self):
        self.answers = [json.dumps({"kind": "clarify", "question": KO["InterpretWithFakeLLM.test_clarify_stores_nothing.1"], "options": [KO["InterpretWithFakeLLM.test_clarify_stores_nothing.2"], KO["InterpretWithFakeLLM.test_clarify_stores_nothing.3"]]})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_clarify_stores_nothing.4"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["state"]), (200, None, "needs_clarification"))
        self.assertEqual(list((self.root / "tasks").glob("*.json")), [])

    def test_rejects_after_two_bad_answers(self):
        self.answers = ["not json", json.dumps({"kind": "task", "task": {"action": "count"}})]
        with self.assertRaises(ServiceError) as cm:
            self.svc.interpret(KO["InterpretWithFakeLLM.test_rejects_after_two_bad_answers.1"], self.inp["input_id"])
        self.assertEqual((cm.exception.code, cm.exception.status), ("interpretation_invalid", 422))

    def test_unused_role_becomes_clarification(self):
        both = dict(self.PEOPLE, roles=[{"role_id": "bike", "concept": KO["InterpretWithFakeLLM.test_unused_role_becomes_clarification.1"]}, {"role_id": "moto", "concept": KO["InterpretWithFakeLLM.test_unused_role_becomes_clarification.2"]}],
                    aggregate={"kind": "count", "of": "bike", "scope": "frame"}, output={"kind": "answer", "evidence": ["boxes"], "role_id": "bike"})
        self.answers = [json.dumps({"kind": "task", "task": both})]          # 'how many bicycles or motorcycles' (in Korean) wrongly turned into counting only bicycles
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_unused_role_becomes_clarification.3"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))
        self.assertEqual(len(self.calls), 1)                                  # it is not asked to rewrite — a rewrite would drop one side

    def test_a_condition_on_an_unrelated_role_does_not_make_it_used(self):
        """The local model with the English prompt counted bicycles and put 'body_type motorcycle' on a separate motorcycle role — that condition describes
        another target, so the request is still about two targets and is asked back. A condition on a child of the output (the plate of a car) still counts."""
        hack = dict(self.PEOPLE, roles=[{"role_id": "vehicle", "concept": KO["InterpretWithFakeLLM.test_a_condition_on_an_unrelated_role_does_not_make_it_used.1"]}, {"role_id": "motorcycle", "concept": KO["InterpretWithFakeLLM.test_a_condition_on_an_unrelated_role_does_not_make_it_used.2"]}],
                    conditions=[{"condition_id": "m", "role_id": "motorcycle", "kind": "attribute", "attribute": "body_type", "operator": "equals", "value": "motorcycle"}],
                    match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "m"}},
                    aggregate={"kind": "count", "of": "vehicle", "scope": "frame"}, output={"kind": "answer", "evidence": ["boxes"], "role_id": "vehicle"})
        self.answers = [json.dumps({"kind": "task", "task": hack})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_a_condition_on_an_unrelated_role_does_not_make_it_used.3"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))
        plate = dict(hack, action="find", roles=[{"role_id": "car", "concept": KO["InterpretWithFakeLLM.test_a_condition_on_an_unrelated_role_does_not_make_it_used.4"]}, {"role_id": "plate", "concept": KO["InterpretWithFakeLLM.test_a_condition_on_an_unrelated_role_does_not_make_it_used.5"], "parent_role_id": "car"}],
                     conditions=[{"condition_id": "p", "role_id": "plate", "kind": "text", "operator": "contains", "value": "7"}],
                     match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "p"}}, output={"kind": "answer", "evidence": ["crop", "text"], "role_id": "car"})
        plate.pop("aggregate")
        self.answers = [json.dumps({"kind": "task", "task": plate})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_a_condition_on_an_unrelated_role_does_not_make_it_used.6"], self.inp["input_id"])
        self.assertEqual((status, [r["role_id"] for r in out["task"]["roles"]]), (201, ["car", "plate"]))

    def test_a_wrong_parent_id_gets_a_rewrite_before_any_two_target_question(self):
        """A plate whose parent_role_id names a role that does not exist leaves the car outside the output's family —
        with that fixable issue present, the model is asked to rewrite first instead of being asked back about two targets"""
        good = {"action": "find", "roles": [{"role_id": "car", "concept": KO["InterpretWithFakeLLM.test_a_wrong_parent_id_gets_a_rewrite_before_any_two_target_question.1"]}, {"role_id": "plate", "concept": KO["InterpretWithFakeLLM.test_a_wrong_parent_id_gets_a_rewrite_before_any_two_target_question.2"], "parent_role_id": "car"}],
                "conditions": [{"condition_id": "car_black", "role_id": "car", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "black"}],
                "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "car_black"}},
                "output": {"kind": "answer", "evidence": ["crop", "text"], "role_id": "plate"}}
        typo = json.loads(json.dumps(good))
        typo["roles"][1]["parent_role_id"] = "vehicle"
        self.answers = [json.dumps({"kind": "task", "task": t, "summary": KO["InterpretWithFakeLLM.test_a_wrong_parent_id_gets_a_rewrite_before_any_two_target_question.3"], "assumptions": [], "unexpressed": []}) for t in (typo, good)]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_a_wrong_parent_id_gets_a_rewrite_before_any_two_target_question.4"], self.inp["input_id"])
        self.assertEqual((status, len(self.calls), [(r["role_id"], r.get("parent_role_id")) for r in out["task"]["roles"]]), (201, 2, [("car", None), ("plate", "car")]))

    def test_the_two_target_question_names_the_targets_as_the_model_wrote_them(self):
        """The server turns 'woman' · 'man' (in Korean) into person + gender before the check — the question and its choices still use
        the model's names, so the choices differ and picking one keeps the gender"""
        both = dict(self.PEOPLE, roles=[{"role_id": "woman", "concept": KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.1"]}, {"role_id": "man", "concept": KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.2"]}],
                    aggregate={"kind": "count", "of": "woman", "scope": "frame"}, output={"kind": "answer", "evidence": ["boxes"], "role_id": "woman"})
        self.answers = [json.dumps({"kind": "task", "task": both, "summary": KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.3"], "assumptions": [], "unexpressed": []})] * 2
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.4"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["clarification"]["options"]), (200, None, [KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.5"], KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.6"]]))
        self.assertIn(KO["InterpretWithFakeLLM.test_the_two_target_question_names_the_targets_as_the_model_wrote_them.7"], out["clarification"]["question"])

    def test_unused_role_question_does_not_claim_a_combined_count(self):
        """Two targets in a request do not make it ask back as if it were 'a request to count them together' — wrong guidance for requests about a relation"""
        both = dict(self.PEOPLE, action="find", roles=[{"role_id": "laptop", "concept": "laptop"}, {"role_id": "table", "concept": "dining table"}],
                    output={"kind": "answer", "evidence": ["boxes"], "role_id": "laptop"})
        both.pop("aggregate")
        self.answers = [json.dumps({"kind": "task", "task": both})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_unused_role_question_does_not_claim_a_combined_count.1"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))
        q = out["clarification"]["question"]
        self.assertIn(KO["InterpretWithFakeLLM.test_unused_role_question_does_not_claim_a_combined_count.2"], q)
        self.assertNotIn(KO["InterpretWithFakeLLM.test_unused_role_question_does_not_claim_a_combined_count.3"], q)
        self.assertEqual(out["clarification"]["options"], [KO["InterpretWithFakeLLM.test_unused_role_question_does_not_claim_a_combined_count.4"], KO["InterpretWithFakeLLM.test_unused_role_question_does_not_claim_a_combined_count.5"]])

    def test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not(self):
        """A small model added a plate role to 'find the white car' (in Korean) — if it is not in the request and not used, it is removed (recorded in the repairs). A target that is in the request is not removed; ask back instead"""
        white = {"action": "find", "roles": [{"role_id": "car", "concept": KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.1"]}, {"role_id": "plate", "concept": KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.2"], "parent_role_id": "car"}],
                 "conditions": [{"condition_id": "c", "role_id": "car", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "white"}],
                 "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "car"}}
        self.answers = [json.dumps({"kind": "task", "task": white, "summary": KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.3"], "assumptions": [], "unexpressed": []})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.4"], self.inp["input_id"])
        self.assertEqual((status, [r["concept"] for r in out["task"]["roles"]]), (201, [KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.5"]]))
        self.assertTrue(any(KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.6"] in n for n in out["interpretation"]["repairs"]))
        self.answers = [json.dumps({"kind": "task", "task": white})]         # if the request mentioned the plate, it is not removed — ask back
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.7"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))
        odd = dict(white, roles=[{"role_id": "car", "concept": KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.8"]}, {"role_id": "x", "concept": "dining table"}])   # targets other than plates are not removed (the request may have used another word for them)
        self.answers = [json.dumps({"kind": "task", "task": odd})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_role_the_request_never_mentioned_is_dropped_but_a_mentioned_one_is_not.9"], self.inp["input_id"])
        self.assertEqual((status, out["task"]), (200, None))

    def test_vehicle_kind_names_become_a_vehicle_condition(self):
        """Vehicle-type words that arrive as the target name (van · SUV · taxi, in Korean) become vehicle + an attribute condition — what the detector knows by name (bus) is left as is"""
        from tasks import interpret
        mk = lambda concept, conds=(): {"action": "find", "roles": [{"role_id": "v", "concept": concept}],
                                        "conditions": [{"condition_id": f"c{i}", "role_id": "v", "kind": "attribute", "attribute": a, "operator": "equals", "value": val}
                                                       for i, (a, val) in enumerate(conds)],
                                        "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "v"}}
        t, notes = interpret.kind_roles(mk(KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.1"], [("color", "gray")]))
        self.assertEqual((t["roles"][0]["concept"], [(c["attribute"], c["value"]) for c in t["conditions"]]), ("vehicle", [("color", "gray"), ("body_type", "van")]))
        self.assertNotIn("match", t)        # when the LLM wrote a condition (gray) but no expression, no expression is invented — building it from the added condition alone would leave gray outside the expression
        self.assertTrue(notes)
        with_match = mk(KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.2"], [("color", "gray")])
        with_match["match"] = {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c0"}}
        t, _ = interpret.kind_roles(with_match)                                  # if there was an expression, join with 'and'
        self.assertEqual(planner.match_condition_ids(t["match"]), {"c0", "v_body_type"})
        t, _ = interpret.kind_roles(mk(KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.3"]))                                 # without other conditions, that one condition is the expression
        self.assertEqual(t["match"]["expr"], {"op": "condition", "condition_id": "v_body_type"})
        t, notes = interpret.kind_roles(mk("police"))                            # 'police' as a target name means police officers (people) — not turned into a police car
        self.assertEqual((t["roles"][0]["concept"], notes), ("police", []))
        t, _ = interpret.kind_roles(mk("pickup truck"))                          # the value is the word as written — shortening it to 'pickup' would raise a false omission that 'truck' is missing
        self.assertEqual([(c["attribute"], c["value"]) for c in t["conditions"]], [("body_type", "pickup truck")])
        t["request"] = KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.4"]
        self.assertEqual(interpret.coverage_gaps(t) + interpret.value_gaps(t), [])
        t, _ = interpret.kind_roles(mk(KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.5"], [("body_type", "van")]))        # if a condition with the same meaning already exists, nothing is added
        self.assertEqual(len(t["conditions"]), 1)
        t, _ = interpret.kind_roles(mk(KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.6"]))
        self.assertEqual((t["roles"][0]["concept"], [(c["attribute"], c["value"]) for c in t["conditions"]]), ("vehicle", [("taxi", "true")]))
        for keep in (KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.7"], "truck", KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.8"], KO["InterpretWithFakeLLM.test_vehicle_kind_names_become_a_vehicle_condition.9"], "tumbler"):
            t, notes = interpret.kind_roles(mk(keep))
            self.assertEqual((t["roles"][0]["concept"], notes), (keep, []))

    def test_text_two_levels_deep_is_cut_to_one_and_disclosed(self):
        """Text nested two levels deep, like cow → ear tag → text, is cut to one level, and the dropped relation is disclosed as an 'unexpressed part'. If the top target is used, nothing is touched"""
        from tasks import interpret
        mk = lambda conds=(): {"action": "find", "roles": [{"role_id": "cow", "concept": "cow"}, {"role_id": "tag", "concept": "ear tag", "parent_role_id": "cow"},
                                                            {"role_id": "text", "concept": "text", "parent_role_id": "tag"}],
                               "conditions": list(conds), "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": "text"}}
        t, notes, left, _ = interpret.nested_text_roles(mk())                          # fourth: the 'missing part' sentence written by the server
        self.assertEqual([(r["role_id"], r.get("parent_role_id")) for r in t["roles"]], [("tag", None), ("text", "tag")])
        self.assertTrue(notes and left and "cow" in left[0])
        cond = {"condition_id": "c1", "role_id": "cow", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "black"}
        t, notes, left, _ = interpret.nested_text_roles(mk([cond]))              # if the top target has a condition, it is left as is (the plan refuses with a reason)
        self.assertEqual((len(t["roles"]), notes, left), (3, [], []))
        ans = {"kind": "task", "task": mk(), "unexpressed": [KO["InterpretWithFakeLLM.test_text_two_levels_deep_is_cut_to_one_and_disclosed.1"]]}            # assembly adds what was dropped to the answer's unexpressed — it carries on into the warnings and the quality note
        task, _ = interpret.assemble(ans, "task_x", KO["InterpretWithFakeLLM.test_text_two_levels_deep_is_cut_to_one_and_disclosed.2"], {"input_id": "input_x", "kind": "image"})
        self.assertEqual(len(task["roles"]), 2)
        self.assertEqual(len(interpret.unexpressed_parts(ans)), 2)
        self.assertIn(KO["InterpretWithFakeLLM.test_text_two_levels_deep_is_cut_to_one_and_disclosed.3"], planner.TEXT_NOTE)                           # a text-reading plan states up front that it 'does not interpret the meaning'

    def test_clarify_reason_separates_cannot_from_ambiguous(self):
        self.answers = [json.dumps({"kind": "clarify", "reason": "inexpressible", "question": KO["InterpretWithFakeLLM.test_clarify_reason_separates_cannot_from_ambiguous.1"],
                                    "options": [KO["InterpretWithFakeLLM.test_clarify_reason_separates_cannot_from_ambiguous.2"]]})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_clarify_reason_separates_cannot_from_ambiguous.3"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))
        self.answers = [json.dumps({"kind": "clarify", "question": KO["InterpretWithFakeLLM.test_clarify_reason_separates_cannot_from_ambiguous.4"], "options": []})]      # without reason, ambiguous as before
        out, _ = self.svc.interpret(KO["InterpretWithFakeLLM.test_clarify_reason_separates_cannot_from_ambiguous.5"], self.inp["input_id"])
        self.assertEqual(out["readiness"]["reasons"][0]["code"], "ambiguous_request")

    def test_unexpressed_parts_follow_the_task_to_the_plan(self):
        """Parts of the request that the interpretation could not put into the spec are not thrown away: they go out as warnings and are written at the very start of the plan's quality note"""
        dog = dict(self.PEOPLE, roles=[{"role_id": "person", "concept": "dog"}])
        self.answers = [json.dumps({"kind": "task", "task": dog, "summary": KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.1"], "assumptions": [],
                                    "unexpressed": [KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.2"], "", 3]})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.3"], self.inp["input_id"])
        self.assertEqual(status, 201)
        self.assertEqual(out["interpretation"]["unexpressed"], [KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.4"]])           # non-strings and empty ones are removed
        w = out["interpretation"]["warnings"]
        self.assertEqual([(x["code"], KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.5"] in x["message"]) for x in w], [("request_part_not_expressed", True)])
        self.assertEqual(self.svc.store.get_task_note(out["task"]["task_id"]), {"unexpressed": [KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.6"]]})
        self.assertEqual(len(list((self.root / "tasks").glob("*.json"))), 1)                 # the memo is not mixed into the task snapshot folder
        made = self.svc.make_plan(out["task"]["task_id"])
        if made["plan"] is not None:                                                         # a plan is made only on a PC with the local runtime
            self.assertTrue(made["plan"]["quality"]["scope"].startswith(KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.7"]), made["plan"]["quality"]["scope"][:80])
            self.assertIn(KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.8"], made["plan"]["quality"]["scope"])
        self.assertEqual((TaskService._not_reflected(None), TaskService._not_reflected(["", 3]), TaskService._not_reflected([KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.9"], KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.10"]])),
                         ("", "", KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.11"]))
        plain = planner.with_unexpressed({"quality": {"scope": "x"}}, [])                    # if nothing was left unexpressed, nothing is touched
        self.assertEqual(plain, {"quality": {"scope": "x"}})
        self.answers = [json.dumps({"kind": "task", "task": dog, "summary": KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.12"], "assumptions": [], "unexpressed": [KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.13"]]})]
        again, _ = self.svc.interpret(KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.14"], self.inp["input_id"], reply=KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.15"])   # when the reply is given separately, the server adds the marker (it becomes the same sentence)
        self.assertEqual(again["task"]["request"], out["task"]["request"])
        self.assertIn(KO["InterpretWithFakeLLM.test_unexpressed_parts_follow_the_task_to_the_plan.16"], self.calls[-1][-1]["content"])

    def test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning(self):
        """'the car whose plate contains 7' (in Korean): when an unexpressed part contains the value of a text condition, the unexpressed_hints field at the same position carries that condition (ID · target · operator · value) and
        the task fingerprint — the warning (request_part_not_expressed) stays · it is kept in the memo, and the plan and the answer use it. Other positions are None; without hints the memo has no such field."""
        from tasks import interpret as I
        self.answers = [json.dumps({"kind": "task", "task": self._plate("contains", "7"), "summary": KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.1"], "assumptions": [],
                                    "unexpressed": [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.2"], KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.3"]]})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.4"], self.inp["input_id"])
        self.assertEqual(status, 201)
        it = out["interpretation"]
        self.assertEqual(len(it["unexpressed_hints"]), len(it["unexpressed"]))
        i = it["unexpressed"].index(KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.5"])
        self.assertEqual(it["unexpressed_hints"][i], {"kind": "maybe_in_text_condition", "condition_id": "p", "role_id": "plate", "concept": KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.6"],
                                                      "operator": "contains", "value": "7", "task_sha256": out["task_sha256"]})
        self.assertEqual([h for j, h in enumerate(it["unexpressed_hints"]) if j != i], [None] * (len(it["unexpressed"]) - 1))
        self.assertTrue(any(w["code"] == "request_part_not_expressed" and KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.7"] in w["message"] for w in it["warnings"]))   # the warning stays
        note = self.svc.store.get_task_note(out["task"]["task_id"])
        self.assertEqual((note["unexpressed"], note["unexpressed_hints"]), (it["unexpressed"], it["unexpressed_hints"]))
        dog = dict(self.PEOPLE, roles=[{"role_id": "person", "concept": "dog"}])
        self.answers = [json.dumps({"kind": "task", "task": dog, "summary": KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.8"], "assumptions": [], "unexpressed": [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.9"]]})]
        plain, _ = self.svc.interpret(KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.10"], self.inp["input_id"])
        self.assertEqual(plain["interpretation"]["unexpressed_hints"], [None])
        self.assertNotIn("unexpressed_hints", self.svc.store.get_task_note(plain["task"]["task_id"]))
        t = self._plate("contains", "7")
        self.assertEqual([h and h["value"] for h in I.unexpressed_hints(t, [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.11"], KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.12"], 3])], ["7", None, None])   # carrying the value makes the mismatch ('17' ↔ '7') visible
        cond = lambda c: {"op": "condition", "condition_id": c}      # noqa: E731
        two = dict(t, conditions=t["conditions"] + [{"condition_id": "q", "role_id": "plate", "kind": "text", "operator": "contains", "value": KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.13"]}],
                   match={"semantics": "strict", "expr": {"op": "all", "args": [cond("p"), cond("q")]}})
        self.assertEqual(I.unexpressed_hints(two, [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.14"]]), [None])                                          # when two conditions match, none is picked
        self.assertEqual([h and h["condition_id"] for h in I.unexpressed_hints(two, [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.15"]])], ["q"])          # a condition joined with 'and' is picked
        for expr in ({"op": "not", "arg": cond("p")}, {"op": "any", "args": [cond("p")]}, {"op": "at_least", "k": 1, "args": [cond("p")]},
                     {"op": "all", "args": [{"op": "not", "arg": cond("p")}]}):
            self.assertEqual(I.unexpressed_hints(dict(t, match={"semantics": "strict", "expr": expr}), [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.16"]]), [None], expr)   # nothing under 'not' or 'or' is picked
        mixed = dict(two, match={"semantics": "strict", "expr": {"op": "all", "args": [cond("p"), {"op": "not", "arg": cond("q")}]}})
        self.assertEqual([h and h["condition_id"] for h in I.unexpressed_hints(mixed, [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.17"], KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.18"]])], ["p", None])   # a 'not' next to 'and' excludes only that condition
        self.assertEqual(I.unexpressed_hints(t, [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.19"]], [i18n.Msg("plan.scope.unmeasured")]), [None])       # a part written by the server
        self.assertEqual(I.unexpressed_hints(dict(t, conditions=[dict(t["conditions"][0], value="  ")]), [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.20"]]), [None])
        self.assertEqual(I.unexpressed_hints(dict(t, conditions=[dict(t["conditions"][0], kind="attribute")]), [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.21"]]), [None])
        self.assertEqual([h and h["value"] for h in I.unexpressed_hints(self._plate("equals", "AB 12"), [KO["InterpretWithFakeLLM.test_a_part_inside_a_text_condition_comes_with_a_hint_and_keeps_its_warning.22"]])], ["AB 12"])   # spaces and letter case are ignored

    def test_response_grammar_requires_the_new_fields(self):
        from tasks import interpret
        a, b = interpret.response_schema()["oneOf"]
        self.assertIn("unexpressed", a["required"])
        self.assertEqual((b["properties"]["reason"]["enum"], "reason" in b["required"]), (["ambiguous", "inexpressible"], True))

    def _plate(self, op, value):
        return {"action": "find", "roles": [{"role_id": "car", "concept": KO["InterpretWithFakeLLM._plate.1"]}, {"role_id": "plate", "concept": KO["InterpretWithFakeLLM._plate.2"], "parent_role_id": "car"}],
                "conditions": [{"condition_id": "p", "role_id": "plate", "kind": "text", "operator": op, "value": value}],
                "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "p"}},
                "output": {"kind": "answer", "evidence": ["crop", "text"], "role_id": "car"}}

    def test_text_value_must_come_from_request(self):
        # measured with a small local model: it dropped the Korean letter from a plate number (12 · letter · 3456 → '123456') — the meaning changes, so the retry feedback makes it fix that
        self.answers = [json.dumps({"kind": "task", "task": self._plate("equals", "123456")}),
                        json.dumps({"kind": "task", "task": self._plate("equals", KO["InterpretWithFakeLLM.test_text_value_must_come_from_request.1"])})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_text_value_must_come_from_request.2"], self.inp["input_id"])
        self.assertEqual((status, out["interpretation"]["attempts"]), (201, 2))
        self.assertIn("text_value_not_in_request", self.calls[1][-1]["content"])
        self.assertEqual(out["task"]["conditions"][0]["value"], KO["InterpretWithFakeLLM.test_text_value_must_come_from_request.3"])     # differences in spacing count as the same text (the same normalization as the run's text comparison)

    def test_text_value_spacing_and_symbols_are_same_text(self):
        self.answers = [json.dumps({"kind": "task", "task": self._plate("contains", "001098")})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_text_value_spacing_and_symbols_are_same_text.1"], self.inp["input_id"])
        self.assertEqual((status, out["interpretation"]["attempts"]), (201, 1))

    def _count(self, rid, concept, constraints=None):
        t = {"action": "count", "roles": [{"role_id": rid, "concept": concept}], "conditions": [],
             "aggregate": {"kind": "count", "of": rid, "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": rid}}
        return dict(t, constraints=constraints) if constraints else t

    def test_broadened_concept_is_asked_again(self):
        # measured: it widened 'bicycles or motorcycles' (in Korean) to 'vehicles' and counted — after one retry: two roles → inexpressible → ask back
        two = dict(self._count("bike", KO["InterpretWithFakeLLM.test_broadened_concept_is_asked_again.1"]), roles=[{"role_id": "bike", "concept": KO["InterpretWithFakeLLM.test_broadened_concept_is_asked_again.2"]}, {"role_id": "moto", "concept": KO["InterpretWithFakeLLM.test_broadened_concept_is_asked_again.3"]}])
        self.answers = [json.dumps({"kind": "task", "task": self._count("vehicle", KO["InterpretWithFakeLLM.test_broadened_concept_is_asked_again.4"])}), json.dumps({"kind": "task", "task": two})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_broadened_concept_is_asked_again.5"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "inexpressible_request"))
        self.assertIn("concept_not_covered", self.calls[1][-1]["content"])

    def test_dropped_commercial_constraint_is_asked_again(self):
        self.answers = [json.dumps({"kind": "task", "task": self._count("moto", KO["InterpretWithFakeLLM.test_dropped_commercial_constraint_is_asked_again.1"])}),
                        json.dumps({"kind": "task", "task": self._count("moto", KO["InterpretWithFakeLLM.test_dropped_commercial_constraint_is_asked_again.2"], {"commercial_only": True})})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_dropped_commercial_constraint_is_asked_again.3"], self.inp["input_id"])
        self.assertEqual((status, out["interpretation"]["attempts"], out["task"]["constraints"]), (201, 2, {"commercial_only": True}))
        self.assertNotIn("warnings", out["interpretation"])

    def test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply(self):
        """If a word of the request is still missing after the rewrite, it is not silently accepted: the first time it stops and asks, and if the gap remains after the user replies, it is disclosed as a missing part and accepted"""
        self.answers = [json.dumps({"kind": "task", "task": self._count("moto", KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.1"])})] * 2
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.2"], self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "interpretation_incomplete"))
        self.assertEqual(out["clarification"]["options"], [KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.3"]])
        self.assertEqual(list((self.root / "tasks").glob("*.json")), [])                        # nothing is stored
        self.answers = [json.dumps({"kind": "task", "task": self._count("moto", KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.4"])})] * 2
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.5"], self.inp["input_id"], reply=KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.6"])
        self.assertEqual(status, 201)
        self.assertEqual([w["code"] for w in out["interpretation"]["warnings"]], ["constraint_not_covered"])
        self.assertEqual(out["interpretation"]["unexpressed"], [KO["InterpretWithFakeLLM.test_persistent_gap_stops_and_asks_then_is_disclosed_after_the_reply.7"]])

    def _person(self, conds):
        cs = [{"condition_id": f"c{i}", "role_id": "person", "kind": "attribute", "attribute": a, "operator": "equals", "value": v} for i, (a, v) in enumerate(conds)]
        return {"action": "find", "roles": [{"role_id": "person", "concept": KO["InterpretWithFakeLLM._person.1"]}], "conditions": cs,
                "match": {"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": c["condition_id"]} for c in cs]}},
                "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}

    def test_a_dropped_attribute_word_is_asked_again_and_never_accepted_silently(self):
        """When the local model drops the kind (beanie) from “wearing a red beanie and a black leather jacket” (in Korean) and writes only the color, it is not accepted in the broader sense (hat)"""
        text = KO["InterpretWithFakeLLM.test_a_dropped_attribute_word_is_asked_again_and_never_accepted_silently.1"]
        lost = self._person([("headwear.color", "red"), ("outerwear.color", "black"), ("outerwear.material", "leather")])
        full = self._person([("headwear.type", "beanie"), ("headwear.color", "red"), ("outerwear.color", "black"), ("outerwear.material", "leather")])
        self.answers = [json.dumps({"kind": "task", "task": lost}), json.dumps({"kind": "task", "task": full})]
        out, status = self.svc.interpret(text, self.inp["input_id"])                       # after one rewrite it is expressed
        self.assertEqual((status, out["interpretation"]["attempts"]), (201, 2))
        self.assertIn("condition_not_covered", self.calls[1][-1]["content"])
        self.assertIn(("headwear.type", "beanie"), [(c["attribute"], c["value"]) for c in out["task"]["conditions"]])
        self.assertNotIn("warnings", out["interpretation"])
        self.answers = [json.dumps({"kind": "task", "task": lost})] * 2                    # if it is still missing after the rewrite, stop and ask
        out, status = self.svc.interpret(text, self.inp["input_id"])
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "interpretation_incomplete"))
        self.assertIn(KO["InterpretWithFakeLLM.test_a_dropped_attribute_word_is_asked_again_and_never_accepted_silently.2"], out["clarification"]["question"])

    def test_a_condition_left_out_of_the_match_expression_is_sent_back(self):
        """An answer that adds a condition but leaves it out of the expression is not 'expressed' — a condition outside the expression is not used in the verdict"""
        text = KO["InterpretWithFakeLLM.test_a_condition_left_out_of_the_match_expression_is_sent_back.1"]
        full = self._person([("headwear.type", "beanie"), ("headwear.color", "red"), ("outerwear.color", "black"), ("outerwear.material", "leather")])
        idle = json.loads(json.dumps(full))
        idle["match"]["expr"]["args"] = idle["match"]["expr"]["args"][1:]                     # the beanie condition (c0) exists but is not in the expression
        self.answers = [json.dumps({"kind": "task", "task": idle}), json.dumps({"kind": "task", "task": full})]
        out, status = self.svc.interpret(text, self.inp["input_id"])
        self.assertEqual((status, out["interpretation"]["attempts"]), (201, 2))
        self.assertIn("unused_condition", self.calls[1][-1]["content"])
        self.assertEqual(planner.match_condition_ids(out["task"]["match"]), {"c0", "c1", "c2", "c3"})
        direct = {"spec_version": "efantas.task/v0", "task_id": "t_idle", "request": "x", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}], **idle}
        with self.assertRaises(ServiceError) as cm:                                           # the same for a spec submitted directly
            self.svc.put_task(direct)
        self.assertEqual([i["code"] for i in cm.exception.details["issues"]], ["unused_condition"])

    def test_compound_nouns_are_not_blocked_as_dropped_words(self):
        """The target-word check searches by substring — it neither blocks an answer that translated a compound word correctly (the Korean word for wristwatch → wristwatch) nor records it as 'not expressed'. Only a change to a broader category is blocked"""
        find = lambda rid, concept: {"action": "find", "roles": [{"role_id": rid, "concept": concept}], "conditions": [],   # noqa: E731
                                     "output": {"kind": "answer", "evidence": ["boxes"], "role_id": rid}}
        self.answers = [json.dumps({"kind": "task", "task": find("w", "wristwatch")})] * 2
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_compound_nouns_are_not_blocked_as_dropped_words.1"], self.inp["input_id"])
        self.assertEqual((status, out["task"]["roles"][0]["concept"]), (201, "wristwatch"))
        self.assertNotIn("unexpressed", out["interpretation"])                                # in fact it is a plan that looks for the wristwatch as such
        self.assertEqual([w["code"] for w in out["interpretation"].get("warnings", [])], ["concept_not_covered"])   # only reported
        self.answers = [json.dumps({"kind": "task", "task": self._count("b", "school bus")})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_compound_nouns_are_not_blocked_as_dropped_words.2"], self.inp["input_id"])           # if the target is inside the role name, it is not an omission
        self.assertEqual((status, out["interpretation"]["attempts"], "warnings" in out["interpretation"]), (201, 1, False))
        self.answers = [json.dumps({"kind": "task", "task": self._count("v", "vehicle")})] * 2
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_compound_nouns_are_not_blocked_as_dropped_words.3"], self.inp["input_id"])   # a specific target changed into a broad category is blocked as before
        self.assertEqual((status, out["task"], out["readiness"]["reasons"][0]["code"]), (200, None, "interpretation_incomplete"))

    def test_true_or_false_values_only_count_for_their_own_attribute(self):
        """helmet = true must not count as expressing 'glasses' or 'taxi' (in Korean) — a true/false value is resolved only when the attribute name is that word's"""
        from tasks import interpret
        t = dict(self._person([("helmet", "true")]), request=KO["InterpretWithFakeLLM.test_true_or_false_values_only_count_for_their_own_attribute.1"])
        self.assertEqual(interpret.gap_words(interpret.value_gaps(t)), [KO["InterpretWithFakeLLM.test_true_or_false_values_only_count_for_their_own_attribute.2"]])
        t = dict(self._person([("helmet", "true"), ("eyewear", "true")]), request=KO["InterpretWithFakeLLM.test_true_or_false_values_only_count_for_their_own_attribute.3"])
        self.assertEqual(interpret.value_gaps(t), [])

    def test_value_word_check_knows_what_counts_as_covered(self):
        from tasks import interpret
        gaps = lambda req, conds, role=KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.1"]: interpret.gap_words(interpret.value_gaps({"request": req, **dict(self._person(conds), roles=[{"role_id": "person", "concept": role}])})
                                                                  + interpret.coverage_gaps({"request": req, **dict(self._person(conds), roles=[{"role_id": "person", "concept": role}])}))
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.2"], [("headwear.color", "red"), ("outerwear.color", "black"), ("outerwear.material", "leather")]), [])   # a broad word is expressed if there is a condition on that garment
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.3"], [("headwear.type", "none")]), [])                      # asked as 'none'
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.4"], [("eyewear", "glasses"), ("bag", "backpack")]), [])           # backpack is also a target word — if it is expressed as an attribute value, it is not missing
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.5"], []), [KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.6"], KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.7"]])
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.8"], [("headwear.type", "helmet"), ("headwear.color", "black")]), [])   # 'silver' (eunsaek) inside 'black' (geomeunsaek) is not counted separately
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.9"], [("helmet", "true"), ("vest", "false")]), [])      # the attribute name of another domain is that word
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.10"], [("color", "yellow")], KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.11"]), [])                                # expressed as the target name
        self.assertEqual(gaps(KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.12"], [], KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.13"]), [KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.14"]])
        self.assertEqual(gaps("find the person in a red beanie", [("headwear.color", "red")], "person"), ["beanie"])
        declared = interpret.value_gaps({"request": KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.15"], **self._person([])}, [KO["InterpretWithFakeLLM.test_value_word_check_knows_what_counts_as_covered.16"]])   # words the LLM declared it could not express are not omissions
        self.assertEqual(declared, [])

    def test_one_syllable_words_do_not_trigger(self):
        self.answers = [json.dumps({"kind": "task", "task": self.PEOPLE})]
        out, status = self.svc.interpret(KO["InterpretWithFakeLLM.test_one_syllable_words_do_not_trigger.1"], self.inp["input_id"])
        self.assertEqual((status, out["interpretation"]["attempts"]), (201, 1))

    def test_quota_is_not_retryable(self):
        def broke(m):
            raise RuntimeError("HTTPError: HTTP 429: You have no credits remaining. Add credits to continue using the API")
        svc = TaskService(root=self.root, server_instance_id="srv_test", interpreter=broke)
        with self.assertRaises(ServiceError) as cm:
            svc.interpret(KO["InterpretWithFakeLLM.test_quota_is_not_retryable.1"], self.inp["input_id"])
        self.assertEqual((cm.exception.code, cm.exception.retryable, cm.exception.status), ("llm_quota_exhausted", False, 503))

    def test_llm_errors(self):
        svc = TaskService(root=self.root, server_instance_id="srv_test", interpreter=lambda m: (_ for _ in ()).throw(TimeoutError(KO["InterpretWithFakeLLM.test_llm_errors.1"])))
        with self.assertRaises(ServiceError) as cm:
            svc.interpret(KO["InterpretWithFakeLLM.test_llm_errors.2"], self.inp["input_id"])
        self.assertEqual((cm.exception.code, cm.exception.retryable), ("llm_failed", True))
        with self.assertRaises(ServiceError) as cm:
            TaskService(root=self.root, server_instance_id="srv_test").interpret(KO["InterpretWithFakeLLM.test_llm_errors.3"], self.inp["input_id"])
        self.assertEqual(cm.exception.code, "llm_unavailable")


@unittest.skipUnless(HAS_ENGINE, KO["TextBlocksOnDrawnPictures.1"])
class TextBlocksOnDrawnPictures(unittest.TestCase):
    """Actually runs the text blocks on synthetic pictures with drawn text (no detector or GPU, only the OCR model) — detect.text → ocr.text → predicate.text → match.parent.
    Pins the pairing of lines and scores · lines split inside a parent · text outside the box · overlapping parents · phrases spanning several lines · unknown parents."""
    M = {"card_id": "t", "revision": "r", "runtime": "onnx"}

    @classmethod
    def setUpClass(cls):
        if not (device.ocr_models()["ready"] and device.ocr_aux()["ready"]):
            raise unittest.SkipTest(KO["TextBlocksOnDrawnPictures.setUpClass.1"])
        cls.ocr = {**device.ocr_models(), "aux": device.ocr_aux()}

    @staticmethod
    def _canvas(w=1280, h=720):
        return np.full((h, w, 3), (130, 110, 90), np.uint8)

    @staticmethod
    def _put(img, text, org, scale=1.4, th=3, color=(20, 20, 20)):
        import cv2
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, th, cv2.LINE_AA)

    def _run(self, img, parents, conds):
        from tasks.worker import Runner
        nodes = [{"node_id": "txt", "block": "detect.text", "params": {"role_id": "text", "score_min": 0.5, "parent_role_id": "sign"}, "model": self.M},
                 {"node_id": "ocr", "block": "ocr.text", "params": {"score_min": 0.5, "min_chars": 1}, "model": self.M},
                 {"node_id": "ptxt", "block": "predicate.text", "params": {"conditions": conds, "join_by_parent": True}},
                 {"node_id": "match", "block": "match.parent",
                  "params": {"role_id": "sign", "child_conditions": [c["condition_id"] for c in conds], "child_kind": "text", "self_conditions": [],
                             "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": conds[0]["condition_id"]}}}}]
        e = lambda a, ap, b, bp: {"from": {"node_id": a, "port": ap}, "to": {"node_id": b, "port": bp}}   # noqa: E731
        edges = [e("src", "frame", "txt", "frame"), e("par", "objects", "txt", "parents"), e("src", "frame", "ocr", "frame"), e("txt", "objects", "ocr", "objects"),
                 e("ocr", "texts", "ptxt", "texts"), e("txt", "objects", "ptxt", "objects"), e("par", "objects", "match", "objects"),
                 e("txt", "objects", "match", "children"), e("ptxt", "predicates", "match", "predicates")]
        r = Runner({"plan": {"nodes": nodes, "edges": edges}, "run_id": "r", "input": {}, "evidence_dir": str(Path(tempfile.gettempdir()) / "unused"), "ocr": self.ocr})
        ref = {"input_id": "in", "frame_index": 0, "pts_s": 0.0, "width": img.shape[1], "height": img.shape[0]}
        r.ports[("src", "frame")] = {"image": img, "ref": ref}
        r.ports[("par", "objects")] = [{"object_id": f"sign_{i + 1}", "role_id": "sign", "label": "sign", "bbox": b, "score": 0.9, "model_ref": self.M, "frame_ref": ref}
                                       for i, b in enumerate(parents)]
        info = {n["node_id"]: getattr(r, "b_" + n["block"].replace(".", "_"))(n) for n in nodes}
        texts = {t["object_id"]: t.get("text") for t in r.ports[("ocr", "texts")]}
        lines = [(texts[o["object_id"]], o.get("parent_id"), o.get("ambiguous_parents")) for o in r.ports[("txt", "objects")]]
        verdict = {p["object_id"]: {c["condition_id"]: (c["value"], c.get("reason_code")) for c in p["condition_results"]} for p in r.ports[("match", "predicates")]}
        return lines, verdict, info

    @staticmethod
    def _c(cid, value, op="contains"):
        return {"condition_id": cid, "operator": op, "value": value, "case_sensitive": False}

    def test_scores_stay_with_their_own_lines(self):
        """The score from the text-location model must belong to its own line — when only one line is blurred, that line's score is the lowest.
        Through the RapidOCR call, only the boxes were sorted into reading order, so the blurred line's low score got attached to the opposite line (measured on 3.9.2)."""
        import cv2
        from tasks.worker import Runner
        r = Runner({"plan": {"nodes": [], "edges": []}, "run_id": "r", "input": {}, "evidence_dir": "/tmp", "ocr": self.ocr})
        for blurred in (0, 2):                                               # top line, bottom line
            img = np.full((680, 1000, 3), 235, np.uint8)
            for k, (y, text) in enumerate(((120, "ALPHA 100"), (330, "BRAVO 2222"), (540, "CHARLIE 33"))):
                cv2.putText(img, text, (60, y), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (20, 20, 20), 3, cv2.LINE_AA)
                if k == blurred:
                    img[y - 70:y + 30] = cv2.GaussianBlur(img[y - 70:y + 30], (0, 0), 6)
            got = [sc for _, sc in sorted((float(q[:, 1].mean()), sc) for sc, q in r._text_lines(img, 0.2))]   # top → bottom
            self.assertEqual(len(got), 3, blurred)
            others = [sc for k, sc in enumerate(got) if k != blurred]
            self.assertLess(got[blurred], min(others) - 0.04, (blurred, got))

    def test_lines_of_a_sign_stay_whole_and_text_outside_the_box_is_not_its_text(self):
        import cv2
        img = self._canvas()
        cv2.rectangle(img, (200, 150), (700, 330), (240, 245, 245), -1)
        self._put(img, "OPEN", (230, 215)); self._put(img, "24 HOURS", (230, 295))
        self._put(img, "70", (712, 250), color=(250, 250, 250))             # text just outside the box on the right (within the 8% margin)
        lines, verdict, info = self._run(img, [[200, 150, 700, 330]], [self._c("c1", "OPEN 24"), self._c("c2", "70"), self._c("c3", "HOURS")])
        self.assertEqual(lines, [("OPEN", "sign_1", None), ("24 HOURS", "sign_1", None)])     # reading order, lines intact
        self.assertEqual(info["txt"]["outside_parents"], 1)
        self.assertEqual(verdict["sign_1"], {"c1": ("true", None), "c2": ("false", None), "c3": ("true", None)})   # a phrase across two lines is read joined; text outside does not belong to this sign
        for scale, th in ((0.8, 2), (3.0, 6)):                               # several words on one line are not split depending on the text size
            img = self._canvas()
            (tw, thh), _ = cv2.getTextSize("OPEN 24 HOURS", cv2.FONT_HERSHEY_SIMPLEX, scale, th)
            box = [150, 300, 150 + tw + 60, 300 + thh + 60]
            cv2.rectangle(img, tuple(box[:2]), tuple(box[2:]), (240, 245, 245), -1)
            self._put(img, "OPEN 24 HOURS", (180, 300 + thh + 30), scale, th)
            lines, verdict, _ = self._run(img, [box], [self._c("c1", "24 HOURS")])
            self.assertEqual((lines, verdict["sign_1"]["c1"][0]), ([("OPEN 24 HOURS", "sign_1", None)], "true"), scale)

    def test_a_line_between_two_overlapping_signs_is_not_given_to_either(self):
        import cv2
        img = self._canvas()
        cv2.rectangle(img, (100, 100), (700, 400), (240, 245, 245), -1); cv2.rectangle(img, (450, 100), (900, 400), (225, 235, 240), -1)
        self._put(img, "EXIT", (510, 270)); self._put(img, "LEFT", (130, 180))
        lines, verdict, info = self._run(img, [[100, 100, 700, 400], [450, 100, 900, 400]], [self._c("c1", "EXIT")])
        self.assertEqual(lines, [("LEFT", "sign_1", None), ("EXIT", None, ["sign_2", "sign_1"])])
        self.assertEqual(info["txt"]["ambiguous"], 1)
        self.assertEqual((verdict["sign_1"]["c1"], verdict["sign_2"]["c1"]), (("unknown", "parent_ambiguous"),) * 2)   # not asserted as true or false

    def test_a_small_sign_missed_on_the_whole_frame_is_looked_at_again(self):
        import cv2
        img = self._canvas(1920, 1080)
        cv2.rectangle(img, (900, 500), (980, 530), (240, 245, 245), -1)
        self._put(img, "EXIT 12", (904, 522), 0.5, 1)
        lines, verdict, info = self._run(img, [[900, 500, 980, 530]], [self._c("c1", "EXIT 12", "equals")])
        self.assertEqual((lines, info["txt"]["rechecked_parents"], verdict["sign_1"]["c1"][0]), ([("EXIT 12", "sign_1", None)], 1, "true"))

    def test_one_word_values_are_not_glued_across_lines(self):
        """If '1' and '2' are on different lines, '12' is not written there — lines are joined only for multi-word values"""
        import cv2
        img = self._canvas()
        cv2.rectangle(img, (200, 150), (700, 330), (240, 245, 245), -1)
        self._put(img, "GATE 1", (230, 215)); self._put(img, "2 WAY", (230, 295))
        lines, verdict, _ = self._run(img, [[200, 150, 700, 330]], [self._c("c1", "12"), self._c("c2", "GATE 12"), self._c("c3", "1 2")])
        self.assertEqual([x[0] for x in lines], ["GATE 1", "2 WAY"])
        self.assertEqual({k: v[0] for k, v in verdict["sign_1"].items()}, {"c1": "false", "c2": "false", "c3": "true"})

    def test_a_reading_result_shows_the_parents_that_were_not_read(self):
        """A reading plan that picks parents by attribute: parents whose condition is unknown or false also appear in the result with their verdicts, and the summary states how many (they are not silently dropped)"""
        from tasks.worker import Runner
        e = lambda a, ap, b, bp: {"from": {"node_id": a, "port": ap}, "to": {"node_id": b, "port": bp}}   # noqa: E731
        edges = [e("cnt", "count", "out", "count"), e("txt", "objects", "out", "objects"), e("ocr", "texts", "out", "texts"), e("dedup", "objects", "out", "parents"),
                 e("pmatch", "predicates", "out", "predicates"), e("attr", "attributes", "out", "attributes")]
        root = Path(tempfile.mkdtemp(prefix="tasks_read_"))
        try:
            r = Runner({"plan": {"nodes": [{"node_id": "out", "block": "output.answer", "params": {}}], "edges": edges}, "run_id": "run_x", "input": {}, "evidence_dir": str(root)})
            ref = {"input_id": "in", "frame_index": 0, "pts_s": 0.0, "width": 640, "height": 480}
            obj = lambda oid, role, box, **kw: {"object_id": oid, "role_id": role, "label": role, "bbox": box, "score": 0.9, "model_ref": self.M, "frame_ref": ref, **kw}   # noqa: E731
            oref = lambda oid: {"input_id": "in", "frame_index": 0, "object_id": oid}       # noqa: E731
            r.ports[("dedup", "objects")] = [obj("car_1", "car", [10, 10, 200, 200]), obj("car_2", "car", [300, 10, 500, 200])]
            r.ports[("txt", "objects")] = [obj("plate_1", "plate", [60, 150, 140, 180], parent_id="car_1")]
            r.ports[("ocr", "texts")] = [{"object_id": "plate_1", "object_ref": oref("plate_1"), "model_ref": self.M, "status": "read", "text": "12A3456", "score": 0.9, "score_kind": "probability"}]
            r.ports[("cnt", "count")] = {"role_id": "plate", "scope": "frame", "value": 1, "frame_ref": ref}
            r.ports[("pmatch", "predicates")] = [
                {"object_id": "car_1", "object_ref": oref("car_1"), "value": "true", "condition_results": [{"condition_id": "blk", "value": "true"}]},
                {"object_id": "car_2", "object_ref": oref("car_2"), "value": "unknown", "reason": KO["TextBlocksOnDrawnPictures.test_a_reading_result_shows_the_parents_that_were_not_read.1"], "reason_code": "attribute_low_confidence",
                 "condition_results": [{"condition_id": "blk", "value": "unknown", "reason": KO["TextBlocksOnDrawnPictures.test_a_reading_result_shows_the_parents_that_were_not_read.2"], "reason_code": "attribute_low_confidence"}]}]
            r.ports[("attr", "attributes")] = []
            r.b_output_answer(r.plan["nodes"][0])
            items = r.result["items"]
            self.assertEqual(sorted(i["object_ref"]["object_id"] for i in items if i["kind"] == "detection"), ["car_1", "car_2", "plate_1"])
            self.assertEqual({i["object_ref"]["object_id"]: i["value"] for i in items if i["kind"] == "predicate"}, {"car_1": "true", "car_2": "unknown"})
            task = {"output": {"role_id": "plate"}, "roles": [{"role_id": "car", "concept": "car"}, {"role_id": "plate", "concept": KO["TextBlocksOnDrawnPictures.test_a_reading_result_shows_the_parents_that_were_not_read.3"], "parent_role_id": "car"}],
                    "conditions": [{"condition_id": "blk", "role_id": "car", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "black"}]}
            text = TaskService._reading_summary(task, {"items": items}, KO["TextBlocksOnDrawnPictures.test_a_reading_result_shows_the_parents_that_were_not_read.4"], True)
            self.assertIn(KO["TextBlocksOnDrawnPictures.test_a_reading_result_shows_the_parents_that_were_not_read.5"], text)
            self.assertIn(KO["TextBlocksOnDrawnPictures.test_a_reading_result_shows_the_parents_that_were_not_read.6"], text)
            self.assertIn("'12A3456'", text)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_the_count_of_a_live_frame_points_at_the_drawn_picture(self):
        """In a 'current frame' run the original (e0) comes first among the evidence — the evidence for the aggregate must be the picture with the verdicts drawn (e1)"""
        import cv2
        from tasks.worker import Runner
        root = Path(tempfile.mkdtemp(prefix="tasks_read_"))
        try:
            snap = root / "snapshot.jpg"
            cv2.imwrite(str(snap), self._canvas(640, 480))
            e = lambda a, ap, b, bp: {"from": {"node_id": a, "port": ap}, "to": {"node_id": b, "port": bp}}   # noqa: E731
            plan = {"nodes": [{"node_id": "out", "block": "output.matches", "params": {}}],
                    "edges": [e("flt", "objects", "out", "objects"), e("match", "predicates", "out", "predicates"), e("src", "frame", "out", "frame"), e("cnt", "count", "out", "count")]}
            r = Runner({"plan": plan, "run_id": "run_y", "input": {}, "evidence_dir": str(root / "evidence"), "snapshot": {"path": str(snap)}})
            ref = {"input_id": "in", "frame_index": 7, "pts_s": 1.4, "width": 640, "height": 480}
            r.ports[("src", "frame")] = {"image": self._canvas(640, 480), "ref": ref}
            r.ports[("flt", "objects")] = [{"object_id": "person_1", "role_id": "person", "label": "person", "bbox": [10, 10, 100, 200], "score": 0.9, "model_ref": self.M, "frame_ref": ref}]
            r.ports[("match", "predicates")] = [{"object_id": "person_1", "object_ref": {"input_id": "in", "frame_index": 7, "object_id": "person_1"}, "value": "true", "condition_results": []}]
            r.ports[("cnt", "count")] = {"role_id": "person", "scope": "frame", "value": 1, "frame_ref": ref}
            r.b_output_matches(plan["nodes"][0])
            self.assertEqual([(x["evidence_id"], x["kind"]) for x in r.result["evidence"]], [("run_y.e0", "frame"), ("run_y.e1", "overlay")])
            self.assertEqual(next(i for i in r.result["items"] if i["kind"] == "count")["evidence_ids"], ["run_y.e1"])
        finally:
            shutil.rmtree(root, ignore_errors=True)


def phrase_task(task_id, input_id, concept, attr, value, role="obj", action="count", op="equals", kind="image"):
    """A task with one out-of-vocabulary attribute condition (free phrase)"""
    t = {"spec_version": "efantas.task/v0", "task_id": task_id, "request": KO["phrase_task.1"], "action": action, "inputs": [{"input_id": input_id, "kind": kind}],
         "roles": [{"role_id": role, "concept": concept}],
         "conditions": [{"condition_id": "free", "role_id": role, "kind": "attribute", "attribute": attr, "operator": op, "value": value}],
         "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "free"}},
         "output": {"kind": "answer", "evidence": ["boxes"], "role_id": role}, "constraints": {"execution": "local"}}
    if action == "count":
        t["aggregate"] = {"kind": "count", "of": role, "scope": "frame"}
    return t


class FreePhraseNoGpu(unittest.TestCase):
    """Out-of-vocabulary attribute = free phrase: building sentences · person words · folding the confirmation ledger — without a GPU"""

    def test_sentences_are_built_from_the_request_words_only(self):
        from tasks import attributes as A
        claim = lambda *a: A.free_phrase(*a)[0]["claim"]                # noqa: E731
        self.assertEqual(claim(True, "person", "headwear.type", "fedora"), "this is a person wearing a fedora")
        self.assertEqual(claim(True, "person", "bottom.material", "wool"), "this is a person wearing wool pants")
        self.assertEqual(claim(True, "person", "footwear", "rain boots"), "this is a person wearing rain boots")      # no article for plural nouns
        self.assertEqual(claim(True, "person", "top.pattern", "striped"), "this is a person wearing a striped top")
        self.assertEqual(claim(True, "person", "posture", "lying down"), "this is a person lying down")
        self.assertEqual(claim(True, "person", "state", "injured"), "this is a person who is injured")
        self.assertEqual(claim(True, "person", "age", "child"), "this is a child")
        self.assertEqual(claim(True, "person", "age", "elderly"), "this is an elderly person")
        self.assertEqual(claim(False, "box", "state", "dented"), "this is a dented box")
        self.assertEqual(claim(False, "car", "state", "with a flat tire"), "this is a car with a flat tire")
        ph, _ = A.free_phrase(True, "person", "helmet", "false")                                                    # with a true/false value, the phrase is in the attribute name
        self.assertEqual((ph["claim"], ph["negate"]), ("this is a person with a helmet", True))
        ph, _ = A.free_phrase(True, "person", "wearing a mask", True)
        self.assertEqual((ph["claim"], ph["negate"]), ("this is a person wearing a mask", False))
        ph, _ = A.free_phrase(True, "person", "footwear", "none")                                                   # 'none' is a negation (it does not ask whether they wear 'a none')
        self.assertEqual((ph["claim"], ph["negate"]), ("this is a person with footwear", True))
        # the attribute name is not dropped — using only the value would ask about something else (e.g. a dog with a red collar → 'red dog')
        self.assertEqual(claim(False, "dog", "collar.color", "red"), "this is a dog whose collar color is red")
        self.assertEqual(claim(False, "car", "window", "broken"), "this is a car whose window is broken")
        self.assertEqual(claim(False, "vehicle", "door.state", "open"), "this is a vehicle whose door state is open")
        self.assertEqual(claim(True, "person", "hair.length", "long"), "this is a person whose hair length is long")
        self.assertEqual(claim(True, "person", "holding", "umbrella"), "this is a person holding an umbrella")
        self.assertEqual(claim(True, "person", "beard", True), "this is a person with a beard")
        self.assertEqual(claim(True, "person", "watching_tv", True), "this is a person watching tv")                 # 'watch' inside 'watching' is not taken as something worn
        self.assertEqual(claim(True, "person", "coat", "red"), "this is a person wearing a red coat")
        self.assertEqual(claim(True, "person", "footwear.color", "white"), "this is a person wearing white shoes")
        self.assertEqual(claim(True, "person", "bag.color", "red"), "this is a person carrying a red bag")
        self.assertEqual(claim(True, "person", "description", "tall"), "this is a tall person")
        self.assertEqual(claim(True, "person", "state", "injured"), "this is a person who is injured")
        # even when the value is a person word, it is not turned into 'is that person' · the attribute name is kept even when the value starts with a preposition · garment details go with the garment name
        for args, want in (((True, "person", "following", "woman"), "a person following a woman"), ((True, "person", "talking.to", "child"), "a person talking to a child"),
                           ((True, "person", "accompanied_by", "child"), "a person accompanied by a child"), ((True, "person", "person.holding", "baby"), "a person holding a baby"),
                           ((True, "person", "shirt.text", "security guard"), "a person whose shirt text is security guard"), ((False, "car", "driver", "woman"), "a car whose driver is woman"),
                           ((False, "dog", "gender", "male"), "a dog whose gender is male"), ((False, "dog", "age", "old"), "an old dog"),
                           ((False, "sewing machine", "brand", "singer"), "a sewing machine whose brand is singer"),
                           ((False, "vehicle", "headlights", "on"), "a vehicle whose headlights is on"), ((True, "person", "tattoo", "on arm"), "a person whose tattoo is on arm"),
                           ((True, "person", "glasses", "on head"), "a person whose glasses is on head"), ((True, "person", "helmet", "off"), "a person whose helmet is off"),
                           ((True, "person", "shoes.color", "red"), "a person wearing red shoes"), ((True, "person", "scarf.pattern", "striped"), "a person wearing a striped scarf"),
                           ((True, "person", "outerwear.hood", "up"), "a person whose outerwear hood is up"), ((True, "person", "top.sleeve", "short"), "a person whose top sleeve is short"),
                           ((False, "vehicle", "parked", True), "a vehicle that is parked"), ((True, "person", "is_running", True), "a person running"),
                           ((False, "bird", "flying", True), "a bird flying"), ((True, "person", "sitting", "on a bench"), "a person sitting on a bench"),
                           ((True, "person", "lying", "down"), "a person lying down"), ((False, "vehicle", "on", "fire"), "a vehicle on fire"),
                           ((False, "hat", "state", "worn"), "a worn hat"), ((False, "cow", "posture", "lying down"), "a cow lying down")):
            self.assertEqual(claim(*args), "this is " + want, args)
        for args, want in (((False, "door", "open", False), "a door that is open"), ((True, "person", "has_backpack", False), "a person with a backpack"),
                           ((True, "person", "helmet", "not wearing"), "a person with a helmet"), ((True, "person", "footwear", "barefoot"), "a person with footwear"),
                           ((True, "person", "holding", "nothing"), "a person holding something"), ((True, "person", "wearing", "none"), "a person wearing something")):
            ph, _ = A.free_phrase(*args)                                                                             # a negation becomes an affirmative sentence + negate
            self.assertEqual((ph["claim"], ph["negate"]), ("this is " + want, True), args)
        # only forms in a closed list are phrased naturally; everything else falls back to the basic form with the attribute name and value as they are (the part of speech is not guessed from the word's shape)
        for args, want in (((True, "person", "injured", True), "a person that is injured"), ((True, "person", "is_child", True), "a person for which 'is child' is true"),
                           ((True, "person", "has_fallen", True), "a person for which 'has fallen' is true"), ((True, "person", "earring", True), "a person for which 'earring' is true"),
                           ((False, "vehicle", "is_police_car", True), "a vehicle for which 'is police car' is true"), ((False, "vehicle", "moving", True), "a vehicle moving"),
                           ((False, "pizza", "topping", "pepperoni"), "a pizza whose topping is pepperoni"), ((False, "sign", "writing", "red"), "a sign whose writing is red"),
                           ((True, "person", "companion.age", "child"), "a person whose companion age is child"), ((True, "person", "car.color", "red"), "a person whose car color is red"),
                           ((False, "wine glass", "wine.color", "red"), "a wine glass whose wine color is red"), ((False, "dog", "dog.collar.color", "red"), "a dog whose collar color is red"),
                           ((False, "bench", "person.sitting", True), "a bench for which 'person sitting' is true"), ((False, "car", "wheel", "missing"), "a car whose wheel is missing"),
                           ((False, "tire", "tread", "worn"), "a tire whose tread is worn"), ((True, "person", "feet", "barefoot"), "a person whose feet is barefoot"),
                           ((True, "person", "top", "red"), "a person whose top is red"), ((True, "person", "helmet", "missing"), "a person whose helmet is missing"),
                           ((True, "person", "shirt", "taken off"), "a person whose shirt is taken off"), ((True, "person", "hat.type", "cowboy"), "a person wearing a cowboy hat"),
                           ((False, "chair", "description", "person sitting on the chair"), "a chair whose description is person sitting on the chair"),
                           ((False, "sign", "text", "no"), "a sign whose text is no"), ((True, "person", "holding", "his head"), "a person holding his head"),
                           ((True, "person", "looking", "left"), "a person looking left"), ((True, "person", "standing.next.to", "car"), "a person standing next to a car")):
            self.assertEqual(claim(*args), "this is " + want, args)
        for bad_attr in (".", "_"):                                                                                  # an attribute name with no word gives a reason, not an exception
            self.assertEqual(A.free_phrase(False, "car", bad_attr, "red")[1]["code"], "value_not_supported")
        self.assertTrue(A.free_phrase(True, "person", "age", "child")[0]["person_phrase"])                           # a sentence that says 'what kind of person'
        self.assertTrue(A.free_phrase(False, "object", "description", "old woman")[0]["person_phrase"])
        self.assertFalse(A.free_phrase(True, "person", "following", "woman")[0]["person_phrase"])
        for bad_attr in (KO["FreePhraseNoGpu.test_sentences_are_built_from_the_request_words_only.1"], "a{b}"):                                                                            # the attribute name also goes into the sentence, so it must be English
            self.assertEqual(A.free_phrase(True, "person", bad_attr, "striped")[1]["code"], "value_not_supported")
        for bad in (KO["FreePhraseNoGpu.test_sentences_are_built_from_the_request_words_only.2"], "", "x" * (A.FREE_VALUE_MAX + 1), "a{b}", "rm -rf; ls"):                                # English phrases only — not translated
            ph, why = A.free_phrase(True, "person", "top.pattern", bad)
            self.assertEqual((ph, why["code"]), (None, "value_not_supported"), bad)
        self.assertEqual(A.phrase_noun("vehicle", "car"), "vehicle")                                               # a truck is not asked 'is this a parked car'
        self.assertEqual(A.phrase_noun("tvmonitor", "tvmonitor"), "tv monitor")

    def test_person_words_in_target_names(self):
        from tasks import attributes as A
        # only clear cases count as people: a broad reading would refuse object searches or turn them into person searches. The direction of error is 'missing a person'.
        people = {"old woman": "woman", "police officer": "officer", "children": "children", "delivery workers": "worker", "man with a red hat": "man",
                  "person lying down": "person", "man sitting": "man", "man riding a bike": "man", "babies": "baby", "policemen": "policeman", "elderly": "elderly",
                  "grandmother": "grandmother", "thief": "thief", "bus driver": "driver", "security guard": "guard", "football player": "player", "man reading a book": "man",
                  "woman holding a sign": "woman", "young soldier": "soldier", "marathon runners": "runner", "woman police officer": "officer", "construction worker": "worker", "delivery man": "man",
                  "group of people": "people", "face of a woman": "woman", "hands of an old man": "man", "police": "police", "someone": "someone", "mom": "mom",
                  "woman alone": "woman", "person who is sitting": "person", "woman in a wheelchair": "woman", "two men": "men", "sleeping baby": "baby"}
        things = ("baby stroller", "police car", "tumbler", KO["FreePhraseNoGpu.test_person_words_in_target_names.1"], "woman's bag", "baby clothing", "passenger car", "driver seat", "guard rail", "face", "car model",
                  # words that can be a person or an object + an object-side modifier
                  "vacuum cleaner", "record player", "dvd player", "mouth guard", "table runner", "golf driver", "toy soldier", "task manager", "lightning conductor",
                  "wooden staff", "window cleaner", "car guard", "project manager", "piano staff", "pedestrian crossing", "baby bed", "baby changing table",
                  # ambiguous words on their own · plurals that are objects · only a person word in front
                  "driver", "runner", "cleaner", "player", "staff", "guard", "joggers", "runners", "mums", "manes", "mens driver", "baby guard", "kids runners",
                  "subway surfers", "mother in law tongue", "doctor on demand",
                  # person word + action word + object
                  "mens running shoes", "kids running shoes", "baby sleeping bag", "mens reading glasses", "kids cycling helmet", "kids shopping cart", "baby walking shoes",
                  "patient waiting room", "baby back ribs", "kids down jacket", "man down alarm", "runner up trophy", "man-eating shark", "children playing football",
                  # signs, fixed names, characters
                  "staff only sign", "men working sign", "baby on board sign", "men at work sign", "children at play sign", "lifeguard on duty sign",
                  "employee of the month plaque", "man of war", "mother of pearl", "family of ducks", "couple of chairs", "doctor who", "gingerbread man", "snow man",
                  "iron man", "spider-man", "pac-man", "wonder woman", "game boy", "pink lady", "dumb waiter", "low rider", "honda pilot", "final boss", "best seller",
                  "font family", "cabbage patch kid", "night nurse", "bear family", "furry friend", "usb male", "vintage singer",
                  "hair dryer", "baby monitor", "kids bike", "guest book", "family car", "pilot light", "member card", "cook book", "nurse shark", "student desk",
                  "doctor bag", "patient bed", "chef knife", "police dog", "guide dog", "mother board", "owner manual", "senior center", "artist palette", "model")
        for c, want in (*people.items(), *((t, None) for t in things)):
            self.assertEqual(A.person_noun_in(c), want, c)
        self.assertTrue(A.is_person_target("person"))
        self.assertTrue(A.is_person_target("worker", KO["FreePhraseNoGpu.test_person_words_in_target_names.2"]))
        self.assertFalse(A.is_person_target("vehicle", KO["FreePhraseNoGpu.test_person_words_in_target_names.3"]))
        self.assertTrue(A.body_part_in("face") and A.body_part_in("human hands") and A.body_part_in("left hand") and A.body_part_in("feet") and not A.body_part_in("clock"))
        for part in ("clock face", "watch face", "chair leg", "robot arm", "shower head", "dog face", "car body", "banana skin"):   # parts of objects and animals are not a human body
            self.assertFalse(A.body_part_in(part), part)
        like = planner._person_like                                                     # the person switch asks about what will actually be searched for, not only the name
        self.assertTrue(like("object", "object", ["person", "car", "dog"], None))       # 'anything' — person is among the detection classes
        self.assertTrue(like("dog", "dog", ["dog", "person"], None))                    # the selected target's label is person
        self.assertTrue(like("face", "face", None, "face"))                             # a modifier on a body part
        self.assertTrue(like("person lying down", "person lying down", None, "person lying down"))
        self.assertFalse(like("vehicle", KO["FreePhraseNoGpu.test_person_words_in_target_names.4"], ["car", "bus", "truck"], None))
        self.assertFalse(like("tumbler", "tumbler", None, "tumbler"))
        self.assertFalse(like("clock face", "clock face", None, "clock face"))
        self.assertTrue(like("object", "object", None, "object"))                        # a plan edited to find 'anything' with open vocabulary
        self.assertEqual(A.free_phrase(False, "object", "description", "old woman")[0]["claim"], "this is an old woman")

    def test_identity_settings_validate_everything_before_any_side_effect(self):
        """With several switches in one request, if a later one is refused, the side effects of the earlier ones (deleting references · an audit entry saying 'turned on') do not remain"""
        from tasks import identity as idn
        root = Path(tempfile.mkdtemp(prefix="tasks_idset_"))
        try:
            st = idn.IdentityStore(root)
            st.set_settings({"enabled": True}, {"identity": True, "terms_version": idn.TERMS_VERSION})
            (root / "persons" / "person_x").mkdir(parents=True)
            with self.assertRaises(idn.IdentityError) as cm:                             # identification off + free phrases on (old terms version) → nothing changes
                st.set_settings({"enabled": False, "person_phrases_enabled": True}, {"person_phrases": True, "terms_version": "v0.0"})
            self.assertEqual(cm.exception.code, "consent_required")
            self.assertTrue((root / "persons" / "person_x").is_dir())
            self.assertEqual((st.settings()["enabled"], [a["event"] for a in st.audit_tail(5)]), (True, ["identity_enabled"]))
            out = st.set_settings({"enabled": False, "person_phrases_enabled": True}, {"person_phrases": True, "terms_version": idn.TERMS_VERSION})
            self.assertEqual((out["enabled"], out["person_phrases_enabled"], out["persons_removed"]), (False, True, 1))
            self.assertEqual([a["event"] for a in st.audit_tail(5)][:2], ["person_phrases_enabled", "identity_disabled"])
            st.set_settings({"enabled": True}, {"identity": True, "terms_version": idn.TERMS_VERSION})
            (root / "persons" / "person_y").mkdir(parents=True)
            st.set_settings({"person_phrases_enabled": False})
            n0 = len(st.audit_tail(50))
            st.set_settings({"enabled": False, "person_phrases_enabled": False})                # an independent switch that was already off is not logged as 'turned off', and the deletion counts of other switches are not attached
            new = st.audit_tail(50)[:len(st.audit_tail(50)) - n0]
            self.assertEqual([(a["event"], a.get("persons_removed")) for a in new], [("identity_disabled", 1)])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_person_description_in_target_name_becomes_a_condition(self):
        """Interpretation repair: when a description of a person arrives as the target name, the target becomes person and the description a condition (meaning preserved) — gender words, domain targets and objects are not touched"""
        from tasks import interpret as I
        def fix(concept, conds=()):
            t = {"action": "find", "roles": [{"role_id": "p", "concept": concept}], "conditions": [dict(c) for c in conds],
                 "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "p"}}
            if conds:
                t["match"] = {"semantics": "strict", "expr": {"op": "condition", "condition_id": conds[0]["condition_id"]}}
            t, _ = I.gender_roles(t)
            t, notes = I.person_phrase_roles(t)
            return t["roles"][0]["concept"], [(c["attribute"], c["value"]) for c in t["conditions"]], (t.get("match") or {}).get("expr"), notes
        self.assertEqual(fix("old woman")[:2], ("person", [("description", "old woman")]))
        self.assertEqual(fix("child")[2], {"op": "condition", "condition_id": "p_description"})
        self.assertEqual(fix("woman")[:2], ("person", [("gender", "woman")]))                    # gender becomes an in-vocabulary condition (gender_roles)
        for keep in ("worker", "police car", "pedestrian", "person", KO["FreePhraseNoGpu.test_person_description_in_target_name_becomes_a_condition.1"], "tumbler", "vacuum cleaner", "record player", "baby bed"):   # domain targets · objects · words with no descriptive meaning
            self.assertEqual(fix(keep)[:2], (keep, []), keep)
        red = {"condition_id": "c1", "role_id": "p", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "red"}
        concept, conds, expr, notes = fix("delivery workers", [red])
        self.assertEqual((concept, conds), ("person", [("top.color", "red"), ("description", "delivery workers")]))
        self.assertEqual(expr, {"op": "all", "args": [{"op": "condition", "condition_id": "c1"}, {"op": "condition", "condition_id": "p_description"}]})   # the original condition stays, joined with 'and'
        self.assertIn(KO["FreePhraseNoGpu.test_person_description_in_target_name_becomes_a_condition.2"], i18n.source_text(notes[0]))                     # the repair is a sentence (the Korean is the old text as is)

    def test_prompt_carries_only_the_rules_this_request_needs(self):
        """The prompt carries only the rules needed for the input kind and the given context — always including everything leaves no room for the answer in the local model (8192-token context, measured)"""
        import re
        from tasks import interpret as I
        rules = re.split(r"\n(?=- )", I.SYSTEM[:I.SYSTEM.index(I._EXAMPLES_AT)])
        for head, _ in I._RULE_WHEN:                                              # each table head matches exactly one rule in the prompt (editing the prompt is caught here)
            self.assertEqual(sum(1 for r in rules if r.startswith(head)), 1, head)
        img, vid, cam = I.system_for("image"), I.system_for("video"), I.system_for("camera")
        self.assertNotIn("If the input is camera · screen (live)", img)
        self.assertNotIn("If the input is a video (video)", img)
        self.assertIn("If the input is a photo (image)", img)
        self.assertIn("If the input is a video (video)", vid)
        self.assertNotIn("If the input is camera · screen (live)", vid)
        self.assertIn("If the input is camera · screen (live)", cam)
        self.assertIn("If the input is a video (video)", cam)                               # 'over time' on a live input follows the same rule as video
        for t in (img, vid, cam):
            self.assertNotIn("If a 'selected target' is given", t)
            self.assertIn("No selected target is given", t)                        # the rule to ask back when the request points at context that was not given stays
            self.assertIn("No reference person is given", t)
            self.assertTrue(t.endswith(I.SYSTEM[I.SYSTEM.index(I._EXAMPLES_AT):]))   # the examples stay as they are
        sel = I.system_for("video", ["selection"])
        self.assertIn("If a 'selected target' is given", sel)
        self.assertNotIn("No selected target is given", sel)
        self.assertIn("No reference image is given", sel)
        every = I.system_for("camera", ["selection", "example", "identity"])
        self.assertTrue(all(h in every for h, _ in I._RULE_WHEN if "photo (image)" not in h))
        unknown = I.system_for("something_new")                                    # for an unknown input kind, the input rules are not removed
        self.assertTrue(all(x in unknown for x in ("If the input is a photo (image)", "If the input is a video (video)", "If the input is camera · screen (live)")))
        m = I.messages_for(KO["FreePhraseNoGpu.test_prompt_carries_only_the_rules_this_request_needs.1"], "video", {"models": [], "actions": {}}, selection={"value": "run_x:obj_t1", "label": "person", "pts_s": 1.0})
        self.assertIn("If a 'selected target' is given", m[0]["content"])
        # size guard: the prompt for a photo request (the part before the capability list) stays under 18,500 characters (≈ 5,050 tokens — leaving room for the capability list's 1,600 + the answer's 1,200 tokens).
        # the prompt is English: 17,451 characters = 4,781 tokens with Qwen3-14B (the Korean prompt before it: 5,198 tokens) — English takes more characters per token, so the limits are in the new scale
        self.assertLess(len(img), 18500, len(img))
        self.assertLess(len(I.SYSTEM), 22000, len(I.SYSTEM))
        # the live-input prompt is guarded too — up to the largest form with selected target · reference picture · reference person all attached (13,209 characters ≈ 6,000 tokens: tight room for the answer in an 8,192 context — do not grow it further)
        self.assertLess(len(I.system_for("camera")), 20300, len(I.system_for("camera")))                       # 19,227 characters = 5,213 tokens
        self.assertLess(len(I.system_for("camera", ["selection", "example", "identity"])), 22000, len(I.system_for("camera", ["selection", "example", "identity"])))   # 20,867 = 5,649 tokens
        # the live-input 'count over time' line (measured with the local model, 16/16) — only in the live-input prompt
        for k in ("camera", "screen"):
            self.assertIn("distinct targets — how many people · how many passed — are unique_tracks, appearances — how many times — are appearances", I.system_for(k))
            self.assertIn('"from now on · from now … in total how many" is also a count over time', I.system_for(k))
        for k in ("image", "video"):
            self.assertNotIn("from now on · from now", I.system_for(k))

    def test_ledger_fold_person_first_and_model_no_is_only_a_hint(self):
        from tasks import confirm
        row = lambda o, by, **kw: {"object_id": o, "condition_id": "c", "by": by, "at": "t", **kw}     # noqa: E731
        got = confirm.fold([row("a", "external_vlm", answer="yes", model="m"), row("b", "external_vlm", answer="no", model="m"),
                            row("c", "external_vlm", answer="unsure"), row("d", "external_vlm", answer="yes", model="m"), row("d", "user", verdict="false"),
                            row("e", "user", verdict="true"), row("e", "user", verdict=None), row("f", "external_vlm", answer="no", model="m"), row("f", "user", verdict="true")])
        v = lambda o: (got[(o, "c")]["verdict"], got[(o, "c")]["by"])   # noqa: E731
        self.assertEqual(v("a"), ("true", "external_vlm"))                                     # the model's 'yes' means true (along with who confirmed it)
        self.assertEqual((v("b"), got[("b", "c")]["hint"]["answer"]), ((None, None), "no"))    # the model's 'no' does not mean false — a hint mark
        self.assertEqual((v("c"), got[("c", "c")]["asked"]["answer"], "hint" in got[("c", "c")]), ((None, None), "unsure", False))   # 'unsure' is neither a verdict nor a hint mark — only the fact that it was asked remains
        self.assertEqual(v("d"), ("false", "user"))                                            # a person's answer takes precedence over the model's
        self.assertEqual(v("e"), (None, None))                                                 # when the person withdraws the answer, back to unconfirmed
        self.assertEqual((v("f"), "hint" in got[("f", "c")]), (("true", "user"), False))
        self.assertEqual(confirm.fold([]), {})
        with tempfile.TemporaryDirectory(prefix="tasks_ledger_") as d:                         # non-object lines and broken lines are dropped (so the whole lookup does not die)
            class _S:
                class store:
                    @staticmethod
                    def run_dir(_rid):
                        return Path(d)
            (Path(d) / confirm.LEDGER).write_text('[1,2]\n"x"\nnull\n{broken\n' + json.dumps(row("a", "user", verdict="true")) + "\n", encoding="utf-8")
            self.assertEqual([r["object_id"] for r in confirm._read_ledger(_S, "run_x")], ["a"])
        cond = {"condition_id": "c", "operator": "equals"}
        self.assertEqual(confirm._leaf(cond, "true"), "true")                                  # a confirmation answers 'is the sentence written in the plan right' → mapped to the condition's value
        self.assertEqual(confirm._leaf({**cond, "negate": True}, "true"), "false")
        self.assertEqual(confirm._leaf({**cond, "operator": "not_equals"}, "true"), "false")
        self.assertEqual(confirm._leaf({**cond, "operator": "not_equals", "negate": True}, "true"), "true")

    def test_uncovered_modifiers_are_disclosed_not_dropped(self):
        """A modifier right before the target that is not in the conditions is disclosed as an 'unexpressed part' (not blocked) — in measurements the local model silently dropped the modifier from “parked car” · “walking person” (in Korean)"""
        from tasks import interpret as I, morph
        T = lambda concept, conds=(): {"roles": [{"role_id": "r", "concept": concept}], "conditions": list(conds)}     # noqa: E731
        saved = list(morph._KIWI)
        self.addCleanup(lambda: morph._KIWI.__setitem__(slice(None), saved))
        for path in ("shape", "morph"):                             # sentences for which both paths must give the same answer — the word-shape path · the morphological analyzer path
            morph._KIWI[:] = [None, KO["FreePhraseNoGpu.test_uncovered_modifiers_are_disclosed_not_dropped.1"]] if path == "shape" else saved
            if path == "morph" and morph._kiwi() is None:
                continue                                            # an environment without the analyzer installed
            self._modifier_cases(I, T, path)
        morph._KIWI[:] = saved

    def _modifier_cases(self, I, T, path):
        for text, concept, want in ((KO["FreePhraseNoGpu._modifier_cases.1"], KO["FreePhraseNoGpu._modifier_cases.2"], [KO["FreePhraseNoGpu._modifier_cases.3"]]), (KO["FreePhraseNoGpu._modifier_cases.4"], KO["FreePhraseNoGpu._modifier_cases.5"], [KO["FreePhraseNoGpu._modifier_cases.6"]]), (KO["FreePhraseNoGpu._modifier_cases.7"], KO["FreePhraseNoGpu._modifier_cases.8"], [KO["FreePhraseNoGpu._modifier_cases.9"]]),
                                    (KO["FreePhraseNoGpu._modifier_cases.10"], "person", [KO["FreePhraseNoGpu._modifier_cases.11"]]), (KO["FreePhraseNoGpu._modifier_cases.12"], "dog", [KO["FreePhraseNoGpu._modifier_cases.13"]]), (KO["FreePhraseNoGpu._modifier_cases.14"], KO["FreePhraseNoGpu._modifier_cases.15"], [KO["FreePhraseNoGpu._modifier_cases.16"]]),
                                    # not modifiers: where it is · where it is seen · topic particle · the particle man (only) · colors (vocabulary words are covered by value_gaps)
                                    (KO["FreePhraseNoGpu._modifier_cases.17"], KO["FreePhraseNoGpu._modifier_cases.18"], []), (KO["FreePhraseNoGpu._modifier_cases.19"], KO["FreePhraseNoGpu._modifier_cases.20"], []), (KO["FreePhraseNoGpu._modifier_cases.21"], KO["FreePhraseNoGpu._modifier_cases.22"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.23"], KO["FreePhraseNoGpu._modifier_cases.24"], []), (KO["FreePhraseNoGpu._modifier_cases.25"], KO["FreePhraseNoGpu._modifier_cases.26"], []), (KO["FreePhraseNoGpu._modifier_cases.27"], KO["FreePhraseNoGpu._modifier_cases.28"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.29"], KO["FreePhraseNoGpu._modifier_cases.30"], []), (KO["FreePhraseNoGpu._modifier_cases.31"], KO["FreePhraseNoGpu._modifier_cases.32"], []), (KO["FreePhraseNoGpu._modifier_cases.33"], KO["FreePhraseNoGpu._modifier_cases.34"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.35"], KO["FreePhraseNoGpu._modifier_cases.36"], []), ("How many cars are in this picture?", "car", []),
                                    # kinds of false warnings — words meaning 'there is' · nouns and adverbs ending in a final consonant n · the ending -myeon (if) · contracted pronouns · particles attached to names · words written without spaces ·
                                    # the head of another word (chaek 'book' ≠ chaeksang 'desk') · particles after Latin letters
                                    (KO["FreePhraseNoGpu._modifier_cases.37"], KO["FreePhraseNoGpu._modifier_cases.38"], []), (KO["FreePhraseNoGpu._modifier_cases.39"], "person", []), (KO["FreePhraseNoGpu._modifier_cases.40"], KO["FreePhraseNoGpu._modifier_cases.41"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.42"], KO["FreePhraseNoGpu._modifier_cases.43"], []), (KO["FreePhraseNoGpu._modifier_cases.44"], KO["FreePhraseNoGpu._modifier_cases.45"], []), (KO["FreePhraseNoGpu._modifier_cases.46"], KO["FreePhraseNoGpu._modifier_cases.47"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.48"], KO["FreePhraseNoGpu._modifier_cases.49"], []), (KO["FreePhraseNoGpu._modifier_cases.50"], KO["FreePhraseNoGpu._modifier_cases.51"], []), (KO["FreePhraseNoGpu._modifier_cases.52"], KO["FreePhraseNoGpu._modifier_cases.53"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.54"], KO["FreePhraseNoGpu._modifier_cases.55"], []), (KO["FreePhraseNoGpu._modifier_cases.56"], KO["FreePhraseNoGpu._modifier_cases.57"], []), (KO["FreePhraseNoGpu._modifier_cases.58"], KO["FreePhraseNoGpu._modifier_cases.59"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.60"], KO["FreePhraseNoGpu._modifier_cases.61"], []), (KO["FreePhraseNoGpu._modifier_cases.62"], KO["FreePhraseNoGpu._modifier_cases.63"], []), (KO["FreePhraseNoGpu._modifier_cases.64"], KO["FreePhraseNoGpu._modifier_cases.65"], []),
                                    (KO["FreePhraseNoGpu._modifier_cases.66"], KO["FreePhraseNoGpu._modifier_cases.67"], []), (KO["FreePhraseNoGpu._modifier_cases.68"], KO["FreePhraseNoGpu._modifier_cases.69"], []),
                                    # what used to be missed — cha written as car by the LLM · -go itneun (-ing) · -dwae itneun (has been …) · -i eomneun (without …) · counters in between · English names · predicate endings after a noun
                                    (KO["FreePhraseNoGpu._modifier_cases.70"], "car", [KO["FreePhraseNoGpu._modifier_cases.71"]]), (KO["FreePhraseNoGpu._modifier_cases.72"], "car", [KO["FreePhraseNoGpu._modifier_cases.73"]]), (KO["FreePhraseNoGpu._modifier_cases.74"], KO["FreePhraseNoGpu._modifier_cases.75"], [KO["FreePhraseNoGpu._modifier_cases.76"]]),
                                    (KO["FreePhraseNoGpu._modifier_cases.77"], "vehicle", [KO["FreePhraseNoGpu._modifier_cases.78"]]), (KO["FreePhraseNoGpu._modifier_cases.79"], KO["FreePhraseNoGpu._modifier_cases.80"], [KO["FreePhraseNoGpu._modifier_cases.81"]]),
                                    (KO["FreePhraseNoGpu._modifier_cases.82"], KO["FreePhraseNoGpu._modifier_cases.83"], [KO["FreePhraseNoGpu._modifier_cases.84"]]), (KO["FreePhraseNoGpu._modifier_cases.85"], "tvmonitor", [KO["FreePhraseNoGpu._modifier_cases.86"]]), (KO["FreePhraseNoGpu._modifier_cases.87"], KO["FreePhraseNoGpu._modifier_cases.88"], [KO["FreePhraseNoGpu._modifier_cases.89"]]),
                                    (KO["FreePhraseNoGpu._modifier_cases.90"], KO["FreePhraseNoGpu._modifier_cases.91"], [KO["FreePhraseNoGpu._modifier_cases.92"]]), (KO["FreePhraseNoGpu._modifier_cases.93"], KO["FreePhraseNoGpu._modifier_cases.94"], [KO["FreePhraseNoGpu._modifier_cases.95"]]),
                                    (KO["FreePhraseNoGpu._modifier_cases.96"], KO["FreePhraseNoGpu._modifier_cases.97"], []), (KO["FreePhraseNoGpu._modifier_cases.98"], KO["FreePhraseNoGpu._modifier_cases.99"], [KO["FreePhraseNoGpu._modifier_cases.100"]])):
            if path == "morph":                                            # with the analyzer, words that narrow to a position in the scene are checked too (there is no field for them, so a dropped one is disclosed)
                want = {KO["FreePhraseNoGpu._modifier_cases.101"]: [KO["FreePhraseNoGpu._modifier_cases.102"]], KO["FreePhraseNoGpu._modifier_cases.103"]: [KO["FreePhraseNoGpu._modifier_cases.104"]]}.get(text, want)
            self.assertEqual(I.uncovered_modifiers(T(concept), text), want, (path, text))
        for junk in ({"roles": 5}, {"roles": [5, None, {"concept": 3}]}, {}):
            self.assertEqual(I.uncovered_modifiers(junk, KO["FreePhraseNoGpu._modifier_cases.105"]), [], junk)
        self.assertEqual(I.uncovered_modifiers({"roles": [{"role_id": "r", "concept": KO["FreePhraseNoGpu._modifier_cases.106"]}], "conditions": 5}, KO["FreePhraseNoGpu._modifier_cases.107"]), [KO["FreePhraseNoGpu._modifier_cases.108"]])
        self.assertEqual(I.uncovered_modifiers(T(KO["FreePhraseNoGpu._modifier_cases.109"]), None), [])                                                     # does not die on a malformed shape — that is the schema check's job
        t0 = time.time()
        got = I.uncovered_modifiers(T(KO["FreePhraseNoGpu._modifier_cases.110"]), KO["FreePhraseNoGpu._modifier_cases.111"] * 20000 + KO["FreePhraseNoGpu._modifier_cases.112"])
        self.assertLess(time.time() - t0, 1.5)                                                                         # does not slow down on long text without spaces (16 seconds before)
        self.assertEqual(got, [KO["FreePhraseNoGpu._modifier_cases.113"]] if path == "shape" else [], path)                                             # the analyzer reads only the first 2,000 characters
        parked = {"condition_id": "c", "role_id": "r", "kind": "attribute", "attribute": "state", "operator": "equals", "value": "parked"}
        self.assertEqual(I.uncovered_modifiers(T(KO["FreePhraseNoGpu._modifier_cases.114"], [parked]), KO["FreePhraseNoGpu._modifier_cases.115"]), [])                        # not checked when there is a condition
        ans = {"task": {"action": "count", "roles": [{"role_id": "car", "concept": KO["FreePhraseNoGpu._modifier_cases.116"]}], "conditions": [], "aggregate": {"kind": "count", "of": "car", "scope": "frame"},
                        "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "car"}}, "unexpressed": []}
        I.assemble(ans, "task_x", KO["FreePhraseNoGpu._modifier_cases.117"], {"input_id": "in_x", "kind": "image"})
        self.assertEqual(I.unexpressed_parts(ans), [KO["FreePhraseNoGpu._modifier_cases.118"]])                                                         # carried into the warnings and the quality note
        ans2 = {**ans, "unexpressed": [KO["FreePhraseNoGpu._modifier_cases.119"]]}
        I.assemble(ans2, "task_y", KO["FreePhraseNoGpu._modifier_cases.120"], {"input_id": "in_x", "kind": "image"})
        self.assertEqual(I.unexpressed_parts(ans2), [KO["FreePhraseNoGpu._modifier_cases.121"]])                                                   # if the model already declared it, it is not written twice
        for concept, text in ((KO["FreePhraseNoGpu._modifier_cases.122"], KO["FreePhraseNoGpu._modifier_cases.123"]), (KO["FreePhraseNoGpu._modifier_cases.124"], KO["FreePhraseNoGpu._modifier_cases.125"]), (KO["FreePhraseNoGpu._modifier_cases.126"], KO["FreePhraseNoGpu._modifier_cases.127"])):
            a = {"task": {"action": "count", "roles": [{"role_id": "x", "concept": concept}], "conditions": [], "aggregate": {"kind": "count", "of": "x", "scope": "frame"},
                          "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "x"}}, "unexpressed": []}
            spec, _ = I.assemble(a, "task_z", text, {"input_id": "in_x", "kind": "image"})
            self.assertEqual((len(spec["conditions"]), I.unexpressed_parts(a)), (1, [text.split()[0]]), text)          # the modifier is disclosed even when a condition moved out of the name appears (checked before moving)

    def test_morph_reads_parts_of_speech_where_word_shapes_cannot(self):
        """The morphological analyzer (Kiwi) path — what word shapes could not tell apart. On 220 sentences written blind, false warnings 1 → 0 · misses 35 → 2"""
        from tasks import interpret as I, morph
        if morph._kiwi() is None:
            self.skipTest("kiwipiepy is missing — " + str(morph.status()["ko"]["why_unavailable"]))
        T = lambda *concepts: {"roles": [{"role_id": f"r{i}", "concept": c} for i, c in enumerate(concepts)], "conditions": []}     # noqa: E731
        for text, concepts, want in (
                # words written without spaces · stacked modifiers (a color is a vocabulary word, so it is skipped and the words before it are checked) · forms that leave out the connective ending
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.2"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.3"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.4"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.5"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.6"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.7"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.8"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.9"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.10"], KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.11"]]),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.12"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.13"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.14"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.15"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.16"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.17"]]),
                # told apart by part of speech: naneun (na 'I' + neun / nalda 'fly') · han (the number one / hada 'do') · boneun (bon geot 'what was seen' / bogo itneun geot 'what is being looked at') · deulgo itneun 'holding' (not deureo itneun 'contained')
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.18"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.19"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.20"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.21"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.22"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.23"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.24"],), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.25"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.26"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.27"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.28"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.29"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.30"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.31"],), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.32"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.33"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.34"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.35"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.36"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.37"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.38"],), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.39"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.40"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.41"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.42"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.43"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.44"]]),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.45"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.46"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.47"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.48"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.49"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.50"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.51"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.52"]]),
                # the first part of another word is not the target
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.53"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.54"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.55"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.56"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.57"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.58"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.59"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.60"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.61"]]),
                # when there is only one target and its name cannot be found in the request (the model wrote 'man' (namja) as person, 'box' (sangja) as box) — names of places and of the photo are skipped
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.62"], ("person",), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.63"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.64"], ("box",), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.65"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.66"], ("person",), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.67"], ("person",), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.68"], ("person", "box"), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.69"]]),
                # the path for an unfound name must not take a clause describing the background as the target
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.70"], ("person",), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.71"], ("person",), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.72"], ("person",), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.73"], ("vehicle",), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.74"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.75"], ("person",), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.76"]]),
                # su and jeok in 'su itneun' (can) · 'jeok itneun' (has ever) are not subjects · not returning just 'in' · the counter gae · words asking about the target
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.77"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.78"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.79"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.80"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.81"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.82"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.83"],), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.84"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.85"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.86"], ("dog",), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.87"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.88"],), []),
                # a predicate meaning 'there is' is also a modifier when it has its own subject · object · starting point
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.89"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.90"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.91"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.92"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.93"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.94"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.95"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.96"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.97"]]),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.98"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.99"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.100"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.101"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.102"],), []), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.103"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.104"],), []),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.105"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.106"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.107"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.108"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.109"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.110"]]),
                # tense endings · a color name in between · a predicate the analyzer read as noun + neun · zero-length morphemes
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.111"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.112"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.113"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.114"], ("car",), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.115"]]), (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.116"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.117"],), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.118"]]),
                (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.119"], (KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.120"], KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.121"]), [KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.122"]])):
            self.assertEqual(I.uncovered_modifiers(T(*concepts), text), want, text)
        self.assertEqual((I.uncovered_modifiers(None, KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.123"]), I.uncovered_modifiers([1], KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.124"])), ([], []))
        st = morph.status()["ko"]
        self.assertEqual((st["analyzer"], st["available"], st["why_unavailable"]), ("kiwipiepy", True, None))
        self.assertEqual(morph.ko_noun_modifiers("", {KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.125"]}), [])
        self.assertTrue(morph.has_hangul(KO["FreePhraseNoGpu.test_morph_reads_parts_of_speech_where_word_shapes_cannot.126"]) and not morph.has_hangul("parked car") and not morph.has_hangul(None))

    def test_age_words_as_target_names_become_a_condition(self):
        """When a word meaning an age arrives as the target name, the target becomes person and the age a condition (it does not silently count all people)"""
        from tasks import interpret as I
        t = {"action": "count", "roles": [{"role_id": "kid", "concept": KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.1"]}], "conditions": []}
        t, notes = I.age_roles(t)
        self.assertEqual((t["roles"][0]["concept"], [(c["attribute"], c["value"]) for c in t["conditions"]], t["match"]["expr"]),
                         ("person", [("age", "child")], {"op": "condition", "condition_id": "kid_age"}))
        have = {"condition_id": "a", "role_id": "p", "kind": "attribute", "attribute": "age", "operator": "equals", "value": "elderly"}
        t2, _ = I.age_roles({"roles": [{"role_id": "p", "concept": KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.2"]}], "conditions": [have], "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "a"}}})
        self.assertEqual((t2["roles"][0]["concept"], len(t2["conditions"])), ("person", 1))                             # if there is already an age condition, only the name is fixed
        self.assertEqual(I.age_roles({"roles": [{"role_id": "p", "concept": KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.3"]}], "conditions": []})[1], [])
        # malformed conditions are not moved — rewriting the list would pass the schema check and silently lose the conditions the LLM wrote
        red = {"condition_id": "c1", "role_id": "p", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "red"}
        for move, concept in ((I.age_roles, KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.4"]), (I.gender_roles, KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.5"]), (I.kind_roles, KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.6"]), (I.person_phrase_roles, "police officer")):
            for bad in (red, "red top", [red, "also wearing a hat"], 5):
                t0 = {"roles": [{"role_id": "p", "concept": concept}], "conditions": bad}
                got, notes = move(t0)
                self.assertEqual((got["roles"][0]["concept"], got["conditions"], notes), (concept, bad, []), (move.__name__, bad))
        odd = {"roles": [{"role_id": "p", "concept": KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.7"]}], "conditions": [{"condition_id": ["x"], "role_id": "p"}, {"condition_id": "p_age", "role_id": "q"},
                                                                              {"condition_id": "p_age_2", "role_id": "q"}]}
        self.assertEqual(I.age_roles(odd)[0]["conditions"][-1]["condition_id"], "p_age_3")                              # does not die when names collide or a name is not a string
        t3, _ = I.age_roles({"roles": [{"role_id": "g", "concept": KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.8"]}], "conditions": []})                        # a word that also carries gender gets both — moving only the age would widen the meaning
        self.assertEqual(([(c["attribute"], c["value"]) for c in t3["conditions"]], t3["match"]["expr"]["op"], len(t3["match"]["expr"]["args"])),
                         ([("age", "elderly"), ("gender", "woman")], "all", 2))
        other = {"condition_id": "c1", "role_id": "b", "kind": "attribute", "attribute": "top.color", "operator": "equals", "value": "red"}
        t4, _ = I.age_roles({"roles": [{"role_id": "b", "concept": KO["FreePhraseNoGpu.test_age_words_as_target_names_become_a_condition.9"]}], "conditions": [other], "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c1"}}})
        self.assertEqual(([c["condition_id"] for c in t4["conditions"]], [a["condition_id"] for a in t4["match"]["expr"]["args"]]),
                         (["c1", "b_age", "b_gender"], ["c1", "b_age", "b_gender"]))                                   # the existing conditions and expression are not lost

    def test_phrase_values_count_as_covering_the_words_inside_them(self):
        """Omission check: a target word inside a free phrase (bicycle in 'riding a bicycle') is expressed — it does not ask back as if it were missing"""
        from tasks import interpret as I
        C = lambda attr, val: {"condition_id": "c", "role_id": "p", "kind": "attribute", "attribute": attr, "operator": "equals", "value": val}   # noqa: E731
        task = lambda req, concept, conds: {"request": req, "roles": [{"role_id": "p", "concept": concept}], "conditions": conds}          # noqa: E731
        self.assertEqual(I.coverage_gaps(task(KO["FreePhraseNoGpu.test_phrase_values_count_as_covering_the_words_inside_them.1"], "person", [C("action", "riding a bicycle")])), [])
        self.assertEqual(I.coverage_gaps(task(KO["FreePhraseNoGpu.test_phrase_values_count_as_covering_the_words_inside_them.2"], "person", [C("riding a bicycle", True)])), [])
        self.assertEqual(I.coverage_gaps(task(KO["FreePhraseNoGpu.test_phrase_values_count_as_covering_the_words_inside_them.3"], "person", [C("description", "bus driver")])), [])
        self.assertEqual([g["code"] for g in I.coverage_gaps(task(KO["FreePhraseNoGpu.test_phrase_values_count_as_covering_the_words_inside_them.4"], "person", []))], ["concept_not_covered"])   # if it is really missing, it is still caught


class BackdropNarrowingAndOtherLanguages(unittest.TestCase):
    """Three checks the server runs on the request text by itself: parts saying where or when it was taken (the background) · positions in the scene · words that narrow by time · modifiers in four languages other than Korean.
    The background is passed to the interpretation (so it is not used as a condition and does not trigger a clarification); narrowing words and modifiers are only disclosed when dropped."""

    def setUp(self):
        from tasks import morph
        if morph._kiwi() is None:
            self.skipTest("kiwipiepy is missing")

    def test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word(self):
        from tasks import interpret as I
        for text, want in ((KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.1"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.2"]]), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.3"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.4"]]),
                           (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.5"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.6"]]), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.7"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.8"]]),
                           (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.9"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.10"]]), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.11"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.12"]]),
                           (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.13"], []), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.14"], []), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.15"], []),        # without an anchor (photo · video · camera) nothing is touched
                           (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.16"], []), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.17"], []), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.18"], []),          # if that name is the target or an object in the scene, it is not background
                           (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.19"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.20"]]), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.21"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_is_only_what_hangs_on_a_photo_video_camera_word.22"]])):
            self.assertEqual(I.context_phrases(text), want, text)

    def test_narrowing_by_place_or_time_inside_the_scene(self):
        from tasks import interpret as I
        T = lambda c: {"roles": [{"role_id": "r", "concept": c}], "conditions": []}      # noqa: E731
        for text, c, want in ((KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.1"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.2"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.3"]]), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.4"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.5"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.6"]]), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.7"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.8"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.9"]]),
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.10"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.11"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.12"]]), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.13"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.14"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.15"]]),
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.16"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.17"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.18"]]),
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.19"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.20"], []), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.21"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.22"], []), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.23"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.24"], []),      # 'in' / 'in front of' a photo or camera are not narrowing words
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.25"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.26"], []), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.27"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.28"], []), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.29"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.30"], []),
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.31"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.32"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.33"]]),       # when there is a separate background, 'ane' (inside) is a position in the scene
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.34"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.35"], []), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.36"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.37"], []),         # a watch duration and 'is it on screen' are not selecting words
                              (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.38"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.39"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.40"]]), (KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.41"], KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.42"], [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.43"]])):
            self.assertEqual(I.uncovered_modifiers(T(c), text), want, text)
        free = {"roles": [{"role_id": "r", "concept": KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.44"]}], "conditions": [{"condition_id": "c", "role_id": "r", "kind": "attribute", "attribute": "position", "operator": "equals", "value": "in front of door"}]}
        self.assertEqual(I.uncovered_modifiers(free, KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.45"]), [])           # with a free-phrase condition it may be expressed there — not flagged
        self.assertEqual(I.uncovered_modifiers(T(KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.46"]), KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.47"]), [KO["BackdropNarrowingAndOtherLanguages.test_narrowing_by_place_or_time_inside_the_scene.48"]])   # a dropped part is disclosed even after the clarification was answered

    def test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows(self):
        from tasks import interpret as I
        caps = {"models": [], "actions": {}}
        user = lambda text: I.messages_for(text, "image", caps)[1]["content"]      # noqa: E731
        u = user(KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.1"])
        self.assertIn(KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.2"], u)
        self.assertIn(KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.3"], u)
        self.assertIn("ask back", u.split("Words narrowing by place or time")[1])
        self.assertNotIn("Background:", user(KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.4"]))
        self.assertNotIn("narrowing by place", user(KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.5"]))
        again = user(I.with_reply(KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.6"], KO["BackdropNarrowingAndOtherLanguages.test_the_request_tells_the_model_which_part_is_backdrop_and_which_narrows.7"]))        # the user already answered — the 'ask back' line is not given again (so clarification does not loop)
        self.assertNotIn("narrowing by place", again)
        self.assertEqual(I.messages_for("How many parked cars are there?", "image", caps)[1]["content"], "Input kind: image\nRequest: How many parked cars are there?")

    def test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption(self):
        from tasks import interpret as I
        inp = {"input_id": "in_x", "kind": "image"}
        task = {"action": "count", "roles": [{"role_id": "dog", "concept": KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.1"]}], "conditions": [], "aggregate": {"kind": "count", "of": "dog", "scope": "frame"},
                "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "dog"}}
        text = KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.2"]
        ans = {"kind": "task", "task": dict(task), "summary": "x", "assumptions": [], "unexpressed": [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.3"]]}
        I.assemble(ans, "t1", text, inp)
        self.assertEqual(I.unexpressed_parts(ans), [])
        self.assertTrue(any(KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.4"] in a and KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.5"] in a for a in ans["assumptions"]), ans["assumptions"])
        self.assertEqual(I.declared_parts(ans), [])
        # if the model copied the background phrase into the assumptions exactly as written in the request (double spaces, quotes and all), the server does not add the same assumption again (the phrase in the background line has spaces and quotes cleaned up)
        for raw, said in ((KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.6"], KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.7"]),
                          (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.8"], KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.9"]),
                          (text, KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.10"])):
            ans_d = {"kind": "task", "task": dict(task), "summary": "x", "assumptions": [said], "unexpressed": []}
            I.assemble(ans_d, "t1d", raw, inp)
            self.assertEqual(ans_d["assumptions"], [said], raw)
        twice = KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.11"]    # the same background phrase twice — the server assumption once
        ans_t = {"kind": "task", "task": dict(task), "summary": "x", "assumptions": [], "unexpressed": []}
        I.assemble(ans_t, "t1t", twice, inp)
        self.assertEqual(sum(1 for a in ans_t["assumptions"] if KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.12"] in a and KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.13"] in a), 1, ans_t["assumptions"])
        from tasks import i18n as _i18n
        tok = _i18n.use("en")                                                          # English app — the assumption the server adds is in the request language too (the source text is the same as above)
        try:
            ans_e = {"kind": "task", "task": dict(task), "summary": "x", "assumptions": [], "unexpressed": []}
            I.assemble(ans_e, "t1e", text, inp)
        finally:
            _i18n.reset(tok)
        self.assertEqual(ans_e["assumptions"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.14"]])
        ans_p = {"kind": "task", "task": dict(task), "summary": "x", "assumptions": ["The photo was taken last Saturday"], "unexpressed": []}   # words not copied verbatim are not recognized — the server adds it
        I.assemble(ans_p, "t1p", text, inp)
        self.assertEqual(len(ans_p["assumptions"]), 2)
        text2 = KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.15"]                          # a phrase wider than the background (it contains a position in the scene) is not removed
        car = {**task, "roles": [{"role_id": "dog", "concept": KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.16"]}]}
        ans2 = {"kind": "task", "task": dict(car), "summary": "x", "assumptions": [], "unexpressed": [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.17"]]}
        I.assemble(ans2, "t2", text2, inp)
        self.assertEqual(I.unexpressed_parts(ans2), [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.18"]])
        ans3 = {"kind": "task", "task": dict(car), "summary": "x", "assumptions": [], "unexpressed": []}      # the model silently dropped it — the server discloses it
        I.assemble(ans3, "t3", text2, inp)
        self.assertEqual(I.unexpressed_parts(ans3), [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.19"]])
        self.assertEqual(I.declared_parts(ans3), [])                                     # what the server found and added does not count as 'declared by the model' (so the omission check is not switched off)
        pup = {**task, "roles": [{"role_id": "dog", "concept": KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.20"]}]}                  # what precedes the photo word is the target itself — the server writes no assumption
        ans4 = {"kind": "task", "task": dict(pup), "summary": "x", "assumptions": [], "unexpressed": []}
        I.assemble(ans4, "t4", KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.21"], inp)
        self.assertFalse(any(KO["BackdropNarrowingAndOtherLanguages.test_backdrop_leaves_the_not_expressed_list_and_becomes_an_assumption.22"] in a for a in ans4["assumptions"]), ans4["assumptions"])

    def test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean(self):
        """A target word inside the background does not trip the omission check into a clarification · a Korean request with Latin letters mixed in is not read as English ·
        a malformed spec does not kill it · on text of thousands of words the rules do not take minutes"""
        import copy
        from tasks import interpret as I, morph
        inp = {"input_id": "in_x", "kind": "video"}
        base = {"action": "count", "roles": [{"role_id": "r1", "concept": "person"}], "conditions": [], "aggregate": {"kind": "count", "of": "r1", "scope": "frame"},
                "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "r1"}}

        def gaps(req):
            ans = {"kind": "task", "task": copy.deepcopy(base), "summary": "x", "assumptions": [], "unexpressed": []}
            spec, _ = I.assemble(ans, "t", req, inp)
            said, back = I.declared_parts(ans), I.backdrop_parts(ans)
            return I.gap_words(I.blocking_gaps(spec, I.coverage_gaps(spec, said, back) + I.value_gaps(spec, said, back)))
        for req in (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.1"], KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.2"], KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.3"]):
            self.assertEqual(gaps(req), [], req)                          # a word that appears only inside the background is not a missing target
        self.assertEqual(gaps(KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.4"]), [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.5"]])          # if it also appears outside the background, it is checked as usual
        self.assertEqual(gaps(KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.6"]), [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.7"]])
        T = lambda c: {"roles": [{"role_id": "r", "concept": c}], "conditions": []}      # noqa: E731
        for text, c, want in ((KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.8"], KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.9"], [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.10"]]), (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.11"], "SUV", [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.12"]]),
                              (KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.13"], "person", [KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.14"]])):
            self.assertEqual(morph.lang_of(text), "ko", text)
            self.assertEqual(I.uncovered_modifiers(T(c), text), want, text)
        for junk in ({"roles": [{"role_id": ["x"], "concept": KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.15"]}], "output": {"role_id": "r"}}, {"roles": [{"role_id": {"a": 1}, "concept": KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.16"]}], "aggregate": {"of": "r"}},
                     {"roles": [{"role_id": "r", "concept": KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.17"], "parent_role_id": ["p"]}], "output": {"role_id": "r"}}):
            self.assertIsInstance(I.uncovered_modifiers(junk, KO["BackdropNarrowingAndOtherLanguages.test_backdrop_words_are_not_missing_targets_and_mixed_korean_stays_korean.18"]), list)
        if morph.status()["en"]["available"]:
            t0 = time.time()
            self.assertIsInstance(morph.other_noun_modifiers("en", "How many parked cars are there near the gate " + "\U0001F697" * 2100, {"car"}, single_target=True), list)
            self.assertLess(time.time() - t0, 20)                         # before the fix it took 3 minutes (it walked up the ancestors for every word)

    def test_four_more_languages_and_nothing_else(self):
        from tasks import interpret as I, morph
        self.assertEqual([morph.lang_of(x) for x in (KO["BackdropNarrowingAndOtherLanguages.test_four_more_languages_and_nothing_else.1"], "How many cars are there?", "停着的车有几辆", "駐車している車は何台", "Сколько машин?", "Combien de voitures garées y a-t-il ?",
                                                     "¿Cuántos coches hay?", "Wie viele Autos sind das?", "Скільки машин?", "parked cars", "", None)],
                         ["ko", "en", "zh", "ja", "ru", None, None, None, None, None, None, None])
        st = morph.status()
        T = lambda c: {"roles": [{"role_id": "r", "concept": c}], "conditions": []}      # noqa: E731
        cases = {"en": [("How many parked cars are there?", "car", ["parked"]), ("find the person in a red jacket", "person", ["in a red jacket"]), ("How many cars are in this photo?", "car", []),
                        ("Count the people visible on the screen.", "person", []), ("Find the police car.", "police car", []),
                        ("Count parked cars.", "car", ["parked"]), ("show me parked cars", "car", ["parked"]), ("Count the cars.", "car", [])],      # short imperatives: the analyzer's habit of reading the first word as a noun
                 "ru": [("Сколько припаркованных машин на этой фотографии?", "car", ["припаркованных"]), ("Найди человека в красной куртке", "person", ["в красной куртке"]),
                        ("Сколько людей на этом фото?", "person", [])],
                 "zh": [("这张图里停着的车有几辆？", "car", ["停着"]), ("沒戴安全帽的機車騎士有幾個？", "person", ["沒戴安全帽"]), ("这张照片里有多少人?", "person", [])],
                 "ja": [("駐車している車は何台ありますか？", "car", ["駐車している"]), ("赤い帽子をかぶった人を探して", "person", ["赤い帽子をかぶった"]), ("この写真に写っている人は何人?", "person", [])]}
        ran = 0
        for lang, rows in cases.items():
            if not st[lang]["available"]:
                continue                                                # the analyzer for that language is not installed — skipped (checked separately below)
            ran += 1
            for text, c, want in rows:
                self.assertEqual(I.uncovered_modifiers(T(c), text), want, text)
        self.assertEqual(I.uncovered_modifiers(T("car"), "Combien de voitures garées y a-t-il ?"), [])        # nothing is said for languages that are not checked
        real = morph.other_noun_modifiers
        morph.other_noun_modifiers = lambda *a, **k: None               # without the analyzer: passes quietly (the server keeps running)
        try:
            self.assertEqual(I.uncovered_modifiers(T("car"), "How many parked cars are there?"), [])
        finally:
            morph.other_noun_modifiers = real
        caps = TaskService.request_checks()
        self.assertEqual(set(caps), {"dropped_modifiers", "capture_context", "scene_narrowing"})
        self.assertEqual(set(caps["dropped_modifiers"]["languages"]), {"ko", "en", "zh", "ru", "ja"})
        self.assertEqual([caps["dropped_modifiers"]["languages"][k]["method"] for k in ("en", "zh", "ru", "ja")], ["dependency_parser" if st[k]["available"] else None for k in ("en", "zh", "ru", "ja")])
        if not ran:
            self.skipTest("no spaCy analyzer is installed (requirements-pc-lang.txt)")


class FreePhraseAndConfirmation(unittest.TestCase):
    """Planning, running and confirming free-phrase conditions — those about people sit behind a settings switch (off by default); verdicts come only from confirmation"""
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="tasks_free_"))
        cls.svc = TaskService(root=cls.root, server_instance_id="srv_test").start()
        cls.inp = cls.svc.register_path(str(REF_IMG))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def _plan(self, tid, *a, **kw):
        self.svc.put_task(phrase_task(tid, self.inp["input_id"], *a, **kw))
        return self.svc.make_plan(tid)

    def test_1_switch_is_off_by_default_independent_and_needs_consent(self):
        from tasks import identity as idn
        st = self.svc.identity_status()["identity"]
        self.assertEqual((st["person_phrases_enabled"], st["person_phrases_needs_reconsent"], st["enabled"]), (False, False, False))
        caps = self.svc.capabilities()
        self.assertFalse(caps["identity"]["person_phrases"]["enabled"])
        self.assertIn("needs_confirmation", caps["attributes"]["unknown_reason_codes"])
        self.assertEqual(caps["attributes"]["free_phrases"]["confirmation"]["methods"], ["user", "local_vlm", "external_vlm"])
        for body in ({"person_phrases_enabled": True}, {"person_phrases_enabled": True, "consent": {"identity": True, "terms_version": idn.TERMS_VERSION}},
                     {"person_phrases_enabled": True, "consent": {"person_phrases": True, "terms_version": "v0.0"}}):
            with self.assertRaises(ServiceError) as cm:                          # does not turn on without consent · with another feature's consent · with an old terms version
                self.svc.identity_settings(body)
            self.assertEqual((cm.exception.code, cm.exception.details["consent_key"]), ("consent_required", "person_phrases"))
        if DET is not None and device.matcher() is not None:
            out = self._plan("t_pp_off", "person", "top.pattern", "striped", role="person")
            self.assertEqual((out["plan"], out["readiness"]["reasons"][0]["code"]), (None, "policy_person_phrase_disabled"))
            out = self._plan("t_pp_worker", "delivery worker", "posture", "lying down", role="w")     # cannot get around it with another word for a person
            self.assertIn("policy_person_phrase_disabled", {r["code"] for r in out["readiness"]["reasons"]})
            out = self._plan("t_pp_concept", "old woman", "top.color", "black", role="w")             # nor by putting the description into the target name
            self.assertEqual((out["plan"], out["readiness"]["reasons"][0]["code"]), (None, "person_description_in_concept"))
            codes = lambda o: {r["code"] for r in o["readiness"]["reasons"]}             # noqa: E731
            # other workarounds — all blocked
            out = self._plan("t_pp_any", "object", "description", "old woman")                        # giving a broad name (person is among the detection classes)
            self.assertEqual((out["plan"], codes(out)), (None, {"policy_person_phrase_disabled"}))
            for i, concept in enumerate(("person lying down", "babies", "woman walking")):            # participle after a person word · irregular plurals
                t = people_task(f"t_pp_c{i}", self.inp["input_id"], concept=concept)
                self.svc.put_task(t)
                out = self.svc.make_plan(f"t_pp_c{i}")
                self.assertEqual((out["plan"], codes(out)), (None, {"person_description_in_concept"}), concept)
            out = self._plan("t_pp_face", "face", "expression", "smiling")                            # a modifier on a body part
            self.assertEqual((out["plan"], codes(out)), (None, {"policy_person_phrase_disabled"}))
            self.svc.put_task(people_task("t_face_only", self.inp["input_id"], concept="face"))       # counting faces without a modifier works as before
            self.assertEqual(self.svc.make_plan("t_face_only")["readiness"]["state"], "ready")
            out = self._plan("t_pp_type", "person", "type", "homeless", role="person")                # it does not suggest giving the 'type' of person as the target name
            self.assertIsNone(out["plan"])
            self.assertFalse(any("concept 'homeless'" in a for a in out["readiness"]["alternatives"]), out["readiness"]["alternatives"])
            self.assertTrue(any("description" in a for a in out["readiness"]["alternatives"]))
            rd = {"spec_version": "efantas.task/v0", "task_id": "t_pp_read", "request": KO["FreePhraseAndConfirmation.test_1_switch_is_off_by_default_independent_and_needs_consent.1"], "action": "find", "inputs": [{"input_id": self.inp["input_id"], "kind": "image"}],
                  "roles": [{"role_id": "w", "concept": "old woman"}, {"role_id": "txt", "concept": "text", "parent_role_id": "w"}], "conditions": [],
                  "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": "txt"}}
            self.svc.put_task(rd)                                                                     # also as the parent name in text reading
            self.assertIn("person_description_in_concept", codes(self.svc.make_plan("t_pp_read")))
            ex = people_task("t_pp_ex", self.inp["input_id"], concept="man")                          # finding 'a similar person' via a reference picture cannot get around it by changing the name either
            ex.update(action="find", conditions=[{"condition_id": "ex", "role_id": "person", "kind": "attribute", "attribute": "example", "operator": "equals",
                                                  "value": self.inp["input_id"]}], match={"semantics": "strict", "expr": {"op": "condition", "condition_id": "ex"}})
            ex.pop("aggregate")
            self.svc.put_task(ex)
            self.assertIn("example_person_not_supported", codes(self.svc.make_plan("t_pp_ex")))
        ok = {"person_phrases": True, "terms_version": idn.TERMS_VERSION}
        st = self.svc.identity_settings({"person_phrases_enabled": True, "consent": ok})["identity"]
        self.assertEqual((st["person_phrases_enabled"], st["enabled"], st["needs_reconsent"]), (True, False, False))   # person identification stays off
        self.assertEqual(self.svc.identity.audit_tail(5)[0]["event"], "person_phrases_enabled")              # newest first
        if DET is not None and device.matcher() is not None:
            out = self._plan("t_pp_on", "person", "top.pattern", "striped", role="person")
            self.assertEqual(out["readiness"]["state"], "ready", out["readiness"])
            phr = next(n for n in out["plan"]["nodes"] if n["block"] == "attribute.phrase")["params"]
            self.assertEqual((phr["about"], phr["terms_version"], phr["conditions"][0]["claim"]), ("person", idn.TERMS_VERSION, "this is a person wearing a striped top"))
            self.assertEqual(out["plan"]["quality"]["basis"], "none")
            self.assertIn(KO["FreePhraseAndConfirmation.test_1_switch_is_off_by_default_independent_and_needs_consent.2"], out["plan"]["quality"]["scope"])
            anyp = self._plan("t_pp_any_on", "object", "description", "old woman")                    # a broadly named target also gets a plan once it is on, and is recorded as being about people
            if anyp["plan"] is not None:
                ap = next(n for n in anyp["plan"]["nodes"] if n["block"] == "attribute.phrase")["params"]
                self.assertEqual((ap["about"], ap["object_noun"], ap["conditions"][0]["claim"]), ("person", "object", "this is an old woman"))
            if HAS_ENGINE and device.matcher()["engine_exists"]:
                # a run while on → if the switch is turned off during external model confirmation, it stops there (the remaining person crops are not sent)
                from tasks import confirm, vlm_verify
                run, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_pp_on")
                r = wait_terminal(self.svc, run["run_id"])
                self.assertEqual(r["state"], "succeeded", r.get("error"))
                self.assertEqual(self.svc.identity.audit_tail(5)[0]["event"], "person_phrase_search_started")
                self.assertEqual(self.svc.identity.audit_tail(5)[0]["query"], "this is a person wearing a striped top")
                self.assertNotIn("query", self.svc.identity_audit(5, private=False)["audit"][0])        # the phrase only in the admin view
                sent, old = [], (confirm._backend, vlm_verify.ask)
                confirm._backend = lambda: ((KO["FreePhraseAndConfirmation.test_1_switch_is_off_by_default_independent_and_needs_consent.3"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-vlm"), None)
                def fake_ask(backend, img, claim, timeout=60):
                    sent.append(claim)
                    if len(sent) == 2:
                        self.svc.identity_settings({"person_phrases_enabled": False})
                    return {"answer": "yes", "reason": KO["FreePhraseAndConfirmation.test_1_switch_is_off_by_default_independent_and_needs_consent.fake_ask.1"], "model": backend[3]}
                vlm_verify.ask = fake_ask
                try:
                    ext = next(x for x in self.svc.confirmation(run["run_id"])["confirmation"]["methods"] if x["method"] == "external_vlm")
                    self.assertIn(KO["FreePhraseAndConfirmation.test_1_switch_is_off_by_default_independent_and_needs_consent.4"], ext["what_is_sent"])
                    self.assertGreaterEqual(ext["targets"], 4)
                    self.svc.confirm(run["run_id"], {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": ext["quote_id"]})
                    for _ in range(100):
                        job = confirm._job(self.svc, run["run_id"])
                        if job["state"] != "running":
                            break
                        time.sleep(0.1)
                finally:
                    confirm._backend, vlm_verify.ask = old
                self.assertEqual((job["state"], job["stopped_by"]["code"], len(sent)), ("cancelled", "policy_person_phrase_disabled", 2))
                self.assertIn("person_phrase_external_confirmation", [a["event"] for a in self.svc.identity.audit_tail(10)])
                cf = self.svc.confirmation(run["run_id"])["confirmation"]                               # after turning it off: the status is visible but blocked, and a person's confirmation is not accepted either
                self.assertEqual((cf["blocked"]["code"], [m["available"] for m in cf["methods"]]), ("policy_person_phrase_disabled", [False, False, False]))
                with self.assertRaises(ServiceError) as cm:
                    self.svc.confirm(run["run_id"], {"method": "user", "verdicts": [{"object_id": cf["targets"][0]["object_id"], "condition_id": "free", "verdict": "true"}]},
                                     by_user_gate=True)
                self.assertEqual(cm.exception.code, "policy_person_phrase_disabled")
            off = self.svc.identity_settings({"person_phrases_enabled": False})["identity"]           # turning it off also keeps already-made plans from running
            self.assertFalse(off["person_phrases_enabled"])
            run, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_pp_off")
            r = wait_terminal(self.svc, run["run_id"])
            self.assertEqual((r["state"], r["error"]["code"]), ("failed", "policy_person_phrase_disabled"))
            self.assertEqual(sum(a["event"] == "person_phrase_search_started" for a in self.svc.identity.audit_tail(30)), 1 if HAS_ENGINE else 0)   # a run that did not run is not logged as 'searched'
        else:
            self.svc.identity_settings({"person_phrases_enabled": False})
        self.assertEqual(self.svc.identity.audit_tail(5)[0]["event"], "person_phrases_disabled")
        self.assertFalse(self.svc.identity_status()["identity"]["person_phrases_enabled"])

    def test_2_plan_rules_for_things(self):
        if DET is None or device.matcher() is None:
            self.skipTest("no local runtime manifest or attribute matcher")
        out = self._plan("t_fp_car", KO["FreePhraseAndConfirmation.test_2_plan_rules_for_things.2"], "state", "parked")
        self.assertEqual(out["readiness"]["state"], "ready", out["readiness"])
        plan = out["plan"]
        self.assertEqual([n["block"] for n in plan["nodes"]],
                         ["source.image", "detect", "objects.deduplicate", "attribute.phrase", "match.parent", "objects.filter", "aggregate.count", "output.matches"])
        phr = next(n for n in plan["nodes"] if n["block"] == "attribute.phrase")["params"]
        self.assertEqual((phr["about"], phr["object_noun"], phr["conditions"][0]["text"]), ("object", "vehicle", "a photo of a parked vehicle"))
        self.assertNotIn("terms_version", phr)                                                         # the person switch does not apply to objects
        contract.validate("plan", plan)
        both = phrase_task("t_fp_mix", self.inp["input_id"], KO["FreePhraseAndConfirmation.test_2_plan_rules_for_things.3"], "state", "parked")                  # in-vocabulary conditions (color) are judged; only out-of-vocabulary ones are left to confirmation
        both["conditions"].append({"condition_id": "white", "role_id": "obj", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "white"})
        both["match"]["expr"] = {"op": "all", "args": [{"op": "condition", "condition_id": "free"}, {"op": "condition", "condition_id": "white"}]}
        self.svc.put_task(both)
        blocks_ = [n["block"] for n in self.svc.make_plan("t_fp_mix")["plan"]["nodes"]]
        self.assertTrue({"attribute.clip", "attribute.phrase"} <= set(blocks_), blocks_)
        out = self._plan("t_fp_ko", KO["FreePhraseAndConfirmation.test_2_plan_rules_for_things.4"], "state", KO["FreePhraseAndConfirmation.test_2_plan_rules_for_things.5"])                                            # non-English phrases are refused without translating
        self.assertEqual((out["plan"], out["readiness"]["reasons"][0]["code"]), (None, "value_not_supported"))
        out = self._plan("t_fp_breed", "dog", "breed", "german shepherd")                               # words narrowing the kind go into the target name
        self.assertIsNone(out["plan"])
        self.assertTrue(any("concept 'german shepherd'" in a for a in out["readiness"]["alternatives"]))

    def test_3_run_judges_nothing_and_confirmation_decides(self):
        """Real run: every target is 'unknown (needs_confirmation)', nothing is counted (complete=false) → the result is decided only by the confirmation ledger. The run record does not change."""
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"]:
            self.skipTest("no detector or attribute matcher engine")
        from tasks import confirm, vlm_verify
        plan = self._plan("t_fp_run", KO["FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.2"], "state", "parked")["plan"]
        run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_fp_run")
        r = wait_terminal(self.svc, run["run_id"])
        self.assertEqual(r["state"], "succeeded", r.get("error"))
        contract.validate("run", r)
        rid, items = run["run_id"], r["result"]["data"]["items"]
        dets = [i for i in items if i["kind"] == "detection"]
        attrs = [i for i in items if i["kind"] == "attribute"]
        preds = [i for i in items if i["kind"] == "predicate"]
        cnt = next(i for i in items if i["kind"] == "count")
        self.assertGreaterEqual(len(dets), 2)
        self.assertEqual(len(attrs), len(dets))
        self.assertTrue(all((a["truth"], a["reason_code"], a["score_kind"], a["value"]) == ("unknown", "needs_confirmation", "similarity", None) for a in attrs))
        self.assertTrue(all(p["value"] == "unknown" for p in preds))
        self.assertEqual((cnt["value"], cnt["complete"]), (0, False))                                  # 0 is not the answer — nothing was counted
        self.assertIn(f"{KO['FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.3']}{len(dets)}{KO['FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.4']}", r["result"]["summary"])
        self.assertIn(KO["FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.5"], r["result"]["summary"])
        cf = self.svc.confirmation(rid)["confirmation"]
        self.assertEqual((cf["state"], cf["counts"]["pending"], cf["derived"]["count"]), ("pending", len(dets), {"scope": "frame", "value": 0, "complete": False}))
        sims = [t["similarity"] for t in cf["targets"]]
        self.assertEqual((sims, [t["order"] for t in cf["targets"]]), (sorted(sims, reverse=True), list(range(1, len(dets) + 1))))   # order of similarity = order of confirmation
        m = {x["method"]: x for x in cf["methods"]}
        self.assertEqual((m["user"]["available"], m["user"]["requires"], m["local_vlm"]["available"], m["external_vlm"]["sends_external"]), (True, "admin_token", False, True))
        first, second = cf["targets"][0]["object_id"], cf["targets"][1]["object_id"]
        V = lambda o, v: {"object_id": o, "condition_id": "free", "verdict": v}       # noqa: E731
        with self.assertRaises(ServiceError) as cm:                                    # a person's confirmation only from requests that passed the server endpoint's gate (loopback + admin token)
            self.svc.confirm(rid, {"method": "user", "verdicts": [V(first, "true")]})
        self.assertEqual((cm.exception.code, cm.exception.status), ("admin_token_required", 401))
        with self.assertRaises(ServiceError) as cm:
            self.svc.confirm(rid, {"method": "local_vlm"})
        self.assertEqual(cm.exception.code, "method_unavailable")
        out = self.svc.confirm(rid, {"method": "user", "verdicts": [V(first, "true"), V(second, False), V("nope", "true")]}, by_user_gate=True)
        c2 = out["confirmation"]
        self.assertEqual((out["accepted"], len(out["not_accepted"]), c2["state"], c2["derived"]["matched"], c2["derived"]["count"]["value"], c2["derived"]["count"]["complete"]),
                         (2, 1, "pending", 1, 1, False))
        # external model (fake): does not start without consent and a quote. Only 'yes' means true, 'no' is a hint mark, a person's answer is not overwritten
        sent, old = [], (confirm._backend, vlm_verify.ask)
        confirm._backend = lambda: ((KO["FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.6"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-vlm"), None)
        answers = iter(["yes", "no", "unsure"])
        def fake_ask(backend, img, claim, timeout=60):
            sent.append((img.shape, claim))
            return {"answer": next(answers, "unsure"), "reason": KO["FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.fake_ask.1"], "model": backend[3]}
        vlm_verify.ask = fake_ask
        try:
            ext = next(x for x in self.svc.confirmation(rid)["confirmation"]["methods"] if x["method"] == "external_vlm")
            self.assertEqual((ext["available"], ext["targets"], ext["provider"], ext["provider_model"]), (True, len(dets) - 2, "gemini", "fake-vlm"))
            self.assertNotIn("k_fake_value", json.dumps(ext))
            for body, code in (({"method": "external_vlm"}, "consent_required"), ({"method": "external_vlm", "consent": {"external_send": True}}, "quote_required"),
                               ({"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": "x" * 64}, "quote_changed")):
                with self.assertRaises(ServiceError) as cm:
                    self.svc.confirm(rid, body)
                self.assertEqual(cm.exception.code, code)
            self.assertEqual(sent, [])
            job, status = self.svc.confirm(rid, {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": ext["quote_id"]})
            self.assertEqual((status, job["job"]["total"]), (202, len(dets) - 2))
            for _ in range(100):
                c3 = self.svc.confirmation(rid)["confirmation"]
                if c3["job"]["state"] != "running":
                    break
                time.sleep(0.1)
        finally:
            confirm._backend, vlm_verify.ask = old
        self.assertEqual((c3["job"]["state"], c3["job"]["yes"], c3["job"]["no"]), ("succeeded", 1, 1 if len(dets) >= 4 else 0))
        self.assertTrue(all(claim == "this is a parked vehicle" for _, claim in sent))
        self.assertEqual(len(sent), len(dets) - 2)                                                       # items a person already answered are not sent
        self.assertEqual((c3["counts"]["by"]["user"], c3["counts"]["by"]["external_vlm"], c3["derived"]["matched"]), (2, 1, 2))
        self.assertIn(KO["FreePhraseAndConfirmation.test_3_run_judges_nothing_and_confirmation_decides.7"], c3["summary"])
        if len(dets) >= 4:
            hinted = [t for t in c3["targets"] if t.get("hint")]
            self.assertEqual([(t["verdict"], t["hint"]["answer"]) for t in hinted], [(None, "no")])       # 'no' stays unconfirmed
        again_ext = next(x for x in c3["methods"] if x["method"] == "external_vlm")                    # the same model is not asked the same thing again (cost)
        self.assertEqual((again_ext["targets"], again_ext["already_asked"]), (0, c3["counts"]["pending"]))
        rest = [V(t["object_id"], "false") for t in c3["targets"] if t["verdict"] is None]
        if rest:
            c3 = self.svc.confirm(rid, {"method": "user", "verdicts": rest}, by_user_gate=True)["confirmation"]
        self.assertEqual((c3["state"], c3["counts"]["pending"], c3["derived"]["count"]), ("complete", 0, {"scope": "frame", "value": 2, "complete": True}))
        c4 = self.svc.confirm(rid, {"method": "user", "verdicts": [V(first, None)]}, by_user_gate=True)["confirmation"]   # withdrawing the answer makes it unconfirmed again
        self.assertEqual((c4["state"], c4["derived"]["count"]["value"], c4["derived"]["count"]["complete"]), ("pending", 1, False))
        again = self.svc.get_run(rid)                                                                    # the run record is unchanged (a finished run is immutable)
        self.assertEqual((again["result"], again["updated_at"]), (r["result"], r["updated_at"]))
        self.svc.put_task(people_task("t_fp_plain", self.inp["input_id"]))
        p2 = self.svc.make_plan("t_fp_plain")["plan"]
        run2, _ = self.svc.start_run(p2["plan_id"], 1, "cmd_fp_plain")
        wait_terminal(self.svc, run2["run_id"])
        none = self.svc.confirmation(run2["run_id"])["confirmation"]                                     # a run without free phrases
        self.assertEqual((none["state"], none["targets"]), ("none", []))
        with self.assertRaises(ServiceError) as cm:
            self.svc.confirm(run2["run_id"], {"method": "user", "verdicts": [V("person_1", "true")]}, by_user_gate=True)
        self.assertEqual(cm.exception.code, "confirmation_not_applicable")


    def test_4_settled_targets_identity_runs_and_bad_bodies(self):
        """A target already settled by another confirmation is not asked again · person identification runs are not sent outside · a malformed request gives 400, not 500 ·
        too many conditions give a reason · in-vocabulary conditions confirmed in 'improve unknown' also go into the derived verdict"""
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"]:
            self.skipTest("no detector or attribute matcher engine")
        from tasks import confirm
        C = lambda cid, attr, val: {"condition_id": cid, "role_id": "obj", "kind": "attribute", "attribute": attr, "operator": "equals", "value": val}   # noqa: E731
        texts = plate_task("t_txt_many", self.inp["input_id"], "7")                                    # 17 text conditions also give a reason (before, the exception escaped)
        texts["conditions"] = [{"condition_id": f"p{i}", "role_id": "plate", "kind": "text", "operator": "contains", "value": str(i)} for i in range(17)]
        texts["match"]["expr"] = {"op": "any", "args": [{"op": "condition", "condition_id": f"p{i}"} for i in range(17)]}
        self.svc.put_task(texts)
        out = self.svc.make_plan("t_txt_many")
        self.assertEqual((out["plan"], [r["code"] for r in out["readiness"]["reasons"]]), (None, ["condition_not_supported"]))
        many = phrase_task("t_fp_many", self.inp["input_id"], KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.2"], "state", "parked")                 # 17 conditions: it does not die in the plan self-check and comes back with a reason
        many["conditions"] = [C(f"f{i}", f"mark{i}", "scratched") for i in range(17)]
        many["match"]["expr"] = {"op": "all", "args": [{"op": "condition", "condition_id": f"f{i}"} for i in range(17)]}
        self.svc.put_task(many)
        out = self.svc.make_plan("t_fp_many")
        self.assertEqual((out["plan"], [r["code"] for r in out["readiness"]["reasons"]]), (None, ["condition_not_supported"]))
        def run_with(tid, conds):
            t = phrase_task(tid, self.inp["input_id"], KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.run_with.1"], "state", "parked")
            t["conditions"] = conds
            t["match"]["expr"] = {"op": "all", "args": [{"op": "condition", "condition_id": c["condition_id"]} for c in conds]}
            self.svc.put_task(t)
            plan = self.svc.make_plan(tid)["plan"]
            run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_" + tid)
            r = wait_terminal(self.svc, run["run_id"])
            self.assertEqual(r["state"], "succeeded", r.get("error"))
            return plan, r, run["run_id"]
        plan, r, rid = run_with("t_fp_two", [C("f1", "state", "parked"), C("f2", "condition", "dirty")])       # two free phrases with 'all'
        cf = self.svc.confirmation(rid)["confirmation"]
        objs = sorted({t["object_id"] for t in cf["targets"]})
        self.assertGreaterEqual(len(objs), 2)
        self.assertEqual(len(cf["targets"]), 2 * len(objs))
        o1 = objs[0]
        V = lambda o, c, v: {"object_id": o, "condition_id": c, "verdict": v}       # noqa: E731
        for body in ({"method": "user", "verdicts": [{"object_id": [o1], "condition_id": "f1", "verdict": "true"}]},      # malformed rows — 400, not 500
                     {"method": "user", "verdicts": [{"object_id": o1, "condition_id": "f1", "verdict": {"x": 1}}]}, {"method": "user", "verdicts": "all"},
                     {"method": "user", "verdicts": [{"object_id": o1, "condition_id": "f1"}]},                           # a row without a verdict field is refused, not a 'withdrawal'
                     {"method": "user", "verdicts": [{"object_id": o1, "condition_id": "f1", "verdict": float("nan")}]}):
            with self.assertRaises(ServiceError) as cm:
                self.svc.confirm(rid, body, by_user_gate=True)
            self.assertEqual((cm.exception.code, cm.exception.status), ("bad_request", 400), body)
        c2 = self.svc.confirm(rid, {"method": "user", "verdicts": [V(o1, "f1", "false")]}, by_user_gate=True)["confirmation"]
        left = next(t for t in c2["targets"] if (t["object_id"], t["condition_id"]) == (o1, "f2"))
        self.assertTrue(left.get("settled"))                                         # if f1 is false, the 'all' expression is already false — confirming f2 changes nothing
        mixed = self.svc.confirm(rid, {"method": "user", "verdicts": [V(o1, "f1", "false"), {"object_id": "nope", "condition_id": "f1", "verdict": float("inf")}]}, by_user_gate=True)
        self.assertEqual((mixed["accepted"], mixed["not_accepted"][0]["index"], mixed["not_accepted"][0]["object_id"]), (1, 1, "nope"))   # refused rows return only their index and the string ID
        json.dumps(mixed, allow_nan=False)                                           # no NaN/Infinity goes out in the response
        self.assertEqual((c2["counts"]["settled"], next(o["value"] for o in c2["derived"]["objects"] if o["object_id"] == o1)), (1, "false"))
        old = confirm._backend
        confirm._backend = lambda: ((KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.3"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-vlm"), None)
        try:
            ext = next(m for m in self.svc.confirmation(rid)["confirmation"]["methods"] if m["method"] == "external_vlm")
            self.assertEqual(ext["targets"], c2["counts"]["pending"])                # remaining conditions of a settled target are not sent outside (not in the quote either)
            self.assertEqual(c2["counts"]["pending"], c2["counts"]["targets"] - 2)
            self.assertGreater(ext["targets"], 0)
            for bad in ("yes", ["external_send"]):                                   # a malformed consent field is not a 500 either
                with self.assertRaises(ServiceError) as cm:
                    self.svc.confirm(rid, {"method": "external_vlm", "consent": bad, "expected_quote_id": ext["quote_id"]})
                self.assertEqual(cm.exception.code, "consent_required")
            # items whose result gets settled during the job are not sent: if, while the first item is being sent, a person enters 'false' for f1 of another target, that target's f1 and f2 are skipped
            from tasks import vlm_verify
            o3 = objs[-1]
            sent, old_ask = [], vlm_verify.ask
            def fake_ask(backend, img, claim, timeout=60):
                sent.append(claim)
                if len(sent) == 1:
                    self.svc.confirm(rid, {"method": "user", "verdicts": [V(o3, "f1", "false")]}, by_user_gate=True)
                return {"answer": "unsure", "reason": KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.fake_ask.1"], "model": backend[3]}
            vlm_verify.ask = fake_ask
            try:
                job, status = self.svc.confirm(rid, {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": ext["quote_id"], "command_id": "cmd_fp_two_ext"})
                self.assertEqual(status, 202)
                for _ in range(100):
                    j = confirm._job(self.svc, rid)
                    if j["state"] != "running":
                        break
                    time.sleep(0.1)
                self.assertEqual((j["state"], j["total"], j["skipped"], len(sent)), ("succeeded", ext["targets"], 2 if o3 != o1 and len(objs) > 2 else j["skipped"], j["total"] - j["skipped"]))
                self.assertIn(KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.4"], j["summary"])
                again, _ = self.svc.confirm(rid, {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": "x" * 64, "command_id": "cmd_fp_two_ext"})
                self.assertEqual((again["job"]["job_id"], len(sent)), (j["job_id"], j["total"] - j["skipped"]))   # sending the same command again sends nothing new and returns that job
            finally:
                vlm_verify.ask = old_ask
            node = confirm.phrase_node(plan)                                         # person identification run: person crops are not sent to the external model (same rule as 'improve unknown')
            ms = confirm.methods(self.svc, r, node, [t for t in c2["targets"] if t["verdict"] is None], None, [*plan["nodes"], {"block": "identity.face"}])
            ext2 = next(m for m in ms if m["method"] == "external_vlm")
            self.assertEqual((ext2["available"], KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.5"] in ext2["why_unavailable"]), (False, True))
        finally:
            confirm._backend = old
        # a target whose in-vocabulary condition (white) was 'unknown': confirming the free phrase as true still does not settle it → once white is confirmed in 'improve unknown', it becomes true here too
        plan, r, rid = run_with("t_fp_mixed", [C("white", "color", "white"), C("f1", "state", "parked")])
        whites = {p["object_ref"]["object_id"]: next(c["value"] for c in p["condition_results"] if c["condition_id"] == "white")
                  for p in r["result"]["data"]["items"] if p["kind"] == "predicate"}
        unk = next((o for o in sorted(whites) if whites[o] == "unknown"), None)
        if unk is not None:
            c3 = self.svc.confirm(rid, {"method": "user", "verdicts": [V(unk, "f1", "true")]}, by_user_gate=True)["confirmation"]
            self.assertIn(KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.6"], c3["summary"] if c3["state"] == "complete" else KO["FreePhraseAndConfirmation.test_4_settled_targets_identity_runs_and_bad_bodies.7"])
            self.assertNotIn(unk, [o["object_id"] for o in c3["derived"]["objects"]])
            imp = {"improvement_id": "imp_test_free", "run_id": rid, "state": "succeeded", "option_id": "vlm_verify", "created_at": "2026-10-12T00:00:00Z",
                   "answers": [{"object_id": unk, "condition_id": "white", "answer": "yes", "applied": True}]}
            self.svc.store_put_improvement(imp)
            c4 = self.svc.confirmation(rid)["confirmation"]
            self.assertEqual((next(o["value"] for o in c4["derived"]["objects"] if o["object_id"] == unk), c4["counts"]["from_improvements"]), ("true", 1))


    def test_6_parts_the_spec_could_not_hold_reach_the_answer_sentence(self):
        """Parts of the request the interpretation could not express are also written at the very start of the answer sentence — so that reading only the answer does not suggest the whole request was done (e.g. an answer of just “11 people” in Korean)"""
        if not HAS_ENGINE:
            self.skipTest("Local detector engine is required for this real inference test")
        t = phrase_task("task_left_out", self.inp["input_id"], "person", "x", "y")
        t.update(conditions=[], request=KO["FreePhraseAndConfirmation.test_6_parts_the_spec_could_not_hold_reach_the_answer_sentence.1"])
        t.pop("match")
        self.svc.put_task(t)
        self.svc.store.put_task_note("task_left_out", {"unexpressed": [KO["FreePhraseAndConfirmation.test_6_parts_the_spec_could_not_hold_reach_the_answer_sentence.2"]]})
        made = self.svc.make_plan("task_left_out")
        self.assertTrue(made["plan"]["quality"]["scope"].startswith(KO["FreePhraseAndConfirmation.test_6_parts_the_spec_could_not_hold_reach_the_answer_sentence.3"]))
        run, _ = self.svc.start_run(made["plan"]["plan_id"], 1, "cmd_left_out")
        done = wait_terminal(self.svc, run["run_id"])
        self.assertEqual(done["state"], "succeeded", done.get("error"))
        self.assertTrue(done["result"]["summary"].startswith(KO["FreePhraseAndConfirmation.test_6_parts_the_spec_could_not_hold_reach_the_answer_sentence.4"]), done["result"]["summary"][:90])

    def test_7_local_vision_model_confirms_without_sending_anything(self):
        """Confirming with this PC's vision model: no consent or quote (nothing leaves). Without the hook the server passes it cannot be used, and if the image runtime cannot be started it closes as failed without asking about a single picture.
        Only 'yes' counts · a person's answer is not overwritten · what was already answered is not asked again — the same rules as the external model."""
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"]:
            self.skipTest("no detector or attribute matcher engine")
        import contextlib
        from tasks import confirm, vlm_verify
        plan = self._plan("t_fp_local", KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.2"], "state", "parked")["plan"]
        run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_fp_local")
        self.assertEqual(wait_terminal(self.svc, run["run_id"])["state"], "succeeded")
        rid = run["run_id"]
        local = lambda: next(x for x in self.svc.confirmation(rid)["confirmation"]["methods"] if x["method"] == "local_vlm")     # noqa: E731
        n = len(self.svc.confirmation(rid)["confirmation"]["targets"])
        self.assertGreaterEqual(n, 3)
        m = local()                                                                                     # no hook (outside the server) → unusable, and it says why
        self.assertEqual((m["available"], m["sends_external"], KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.3"] in m["why_unavailable"]), (False, False, True))
        with self.assertRaises(ServiceError) as cm:
            self.svc.confirm(rid, {"method": "local_vlm"})
        self.assertEqual((cm.exception.code, cm.exception.status), ("method_unavailable", 409))

        class Hook:
            backend = (KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.Hook.1"], "http://127.0.0.1:1/v1/chat/completions", None, "fake-local-vlm")
            log, fail = [], None

            def status(self):
                return {"available": True, "why": None, "model": "fake-local-vlm", "title": KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.Hook.status.1"], "backend": self.backend,
                        "measured": {"yes_precision": 0.9, "yes_recall": 0.7, "n": 100, "date": "2026-10-12", "set": KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.Hook.status.2"], "seconds_per_item": 0.25}}

            @contextlib.contextmanager
            def session(self, purpose="confirm", cancel=None):
                self.log.append("enter")
                if self.fail:
                    raise self.fail
                try:
                    yield self.backend
                finally:
                    self.log.append("exit")
        hook, sent, old = Hook(), [], (self.svc.local_vlm, vlm_verify.ask)
        sends_before = [e["event"] for e in self.svc.identity.audit_tail(50)].count("person_phrase_external_confirmation")
        answers = iter(["yes", "no", "unsure", "yes"])
        def fake_ask(backend, img, claim, timeout=60):
            sent.append((backend[3], backend[2], claim))
            return {"answer": next(answers, "unsure"), "reason": KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.fake_ask.1"], "model": backend[3]}
        self.svc.local_vlm, vlm_verify.ask = hook, fake_ask
        try:
            m = local()
            self.assertEqual((m["available"], m["why_unavailable"], m["provider"], m["provider_model"], m["targets"], m["evidence"]["yes_precision"]),
                             (True, None, "local", "fake-local-vlm", n, 0.9))
            self.assertEqual((sorted(m["estimate"]), m["estimate"]["calls"], "quote_id" in m, "consent_required" in m), (["basis", "calls", "seconds"], n, False, False))
            # if the image runtime cannot be started: failure without asking about a single picture — no rows appear in the ledger
            err = RuntimeError(KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.4"]); err.code = "memory_insufficient"
            hook.fail = err
            job, status = self.svc.confirm(rid, {"method": "local_vlm", "limit": 2})
            self.assertEqual((status, job["job"]["method"], job["job"]["quote_id"], job["job"]["total"]), (202, "local_vlm", None, 2))
            for _ in range(100):
                c = self.svc.confirmation(rid)["confirmation"]
                if c["job"]["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual((c["job"]["state"], c["job"]["error_detail"]["code"], c["job"]["done"], sent, c["counts"]["pending"]), ("failed", "memory_insufficient", 0, [], n))
            self.assertIn(KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.5"], c["job"]["summary"])
            self.assertFalse((self.svc.store.run_dir(rid) / "confirmations.jsonl").exists())
            # normal: starts without consent or a quote. Items a person answered first are not asked
            hook.fail = None
            first = c["targets"][0]["object_id"]
            self.svc.confirm(rid, {"method": "user", "verdicts": [{"object_id": first, "condition_id": "free", "verdict": "false"}]}, by_user_gate=True)
            job, status = self.svc.confirm(rid, {"method": "local_vlm", "command_id": "cmd_lv_1"})
            self.assertEqual((status, job["job"]["total"], job["job"]["provider"], job["job"]["provider_model"]), (202, n - 1, "local", "fake-local-vlm"))
            for _ in range(200):
                c = self.svc.confirmation(rid)["confirmation"]
                if c["job"]["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual((c["job"]["state"], c["job"]["done"], c["job"]["yes"], hook.log), ("succeeded", n - 1, 2 if n >= 5 else 1, ["enter", "enter", "exit"]))
            self.assertTrue(c["job"]["summary"].startswith(KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.6"]))
            self.assertEqual((len(sent), {x[0] for x in sent}, {x[1] for x in sent}, {x[2] for x in sent}), (n - 1, {"fake-local-vlm"}, {None}, {"this is a parked vehicle"}))
            self.assertEqual((c["counts"]["by"]["local_vlm"], c["counts"]["by"]["external_vlm"], c["counts"]["by"]["user"]), (c["job"]["yes"], 0, 1))
            rows = [json.loads(x) for x in (self.svc.store.run_dir(rid) / "confirmations.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual({r["by"] for r in rows}, {"user", "local_vlm"})
            self.assertTrue(all(r["model"] == "fake-local-vlm" and r["job_id"] == c["job"]["job_id"] for r in rows if r["by"] == "local_vlm"))
            self.assertEqual(next(t for t in c["targets"] if t["object_id"] == first)["by"], "user")      # the person's answer stays
            # sending the same command again returns that job (no new questions) · candidates already answered (no/unsure) are not asked of this model again
            again, _ = self.svc.confirm(rid, {"method": "local_vlm", "command_id": "cmd_lv_1"})
            self.assertEqual((again["job"]["job_id"], len(sent)), (c["job"]["job_id"], n - 1))
            m = local()
            left = c["counts"]["pending"]
            self.assertEqual((m["available"], m["targets"], m["already_asked"]), (False, 0, left))
            self.assertIn(KO["FreePhraseAndConfirmation.test_7_local_vision_model_confirms_without_sending_anything.7"], m["why_unavailable"])
            with self.assertRaises(ServiceError) as cm:
                self.svc.confirm(rid, {"method": "local_vlm"})
            self.assertEqual(cm.exception.code, "method_unavailable")
            self.assertEqual([e["event"] for e in self.svc.identity.audit_tail(50)].count("person_phrase_external_confirmation"), sends_before)   # nothing left the PC — no external-send audit entry is written
            # model confirmation is not used for person identification runs (same as external)
            ms = confirm.methods(self.svc, run, {"params": {"about": "object"}}, [{"object_id": "o", "condition_id": "free"}], None,
                                 [{"block": "identity.face"}], local_status=hook.status())
            self.assertEqual([(x["method"], x["available"]) for x in ms if x["method"] != "user"], [("local_vlm", False), ("external_vlm", False)])
        finally:
            self.svc.local_vlm, vlm_verify.ask = old

    def test_8_local_confirmation_holds_under_switches_cancels_and_failures(self):
        """Alternating two models does not resend candidates already answered (with an external model that would cost twice) · limit · no overlapping starts · cancel ·
        if the runtime dies, it closes as failed without piling up error rows · connections that are not this PC's address are not accepted · dying while starting does not leave it stuck as 'running' · when the server comes back up, the job is closed as interrupted"""
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"]:
            self.skipTest("no detector or attribute matcher engine")
        import contextlib
        import threading
        import requests
        from tasks import confirm, vlm_verify
        plan = self._plan("t_fp_rev", KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.2"], "state", "parked")["plan"]
        run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_fp_rev")
        self.assertEqual(wait_terminal(self.svc, run["run_id"])["state"], "succeeded")
        rid = run["run_id"]
        method = lambda name: next(x for x in self.svc.confirmation(rid)["confirmation"]["methods"] if x["method"] == name)     # noqa: E731
        ledger = lambda: ([json.loads(x) for x in (self.svc.store.run_dir(rid) / "confirmations.jsonl").read_text(encoding="utf-8").splitlines()]       # noqa: E731
                          if (self.svc.store.run_dir(rid) / "confirmations.jsonl").exists() else [])
        n = len(self.svc.confirmation(rid)["confirmation"]["targets"])
        self.assertGreaterEqual(n, 3)

        def wait_job():
            for _ in range(200):
                j = confirm._job(self.svc, rid)
                if j["state"] != "running":
                    break
                time.sleep(0.05)
            return j

        class Hook:
            def __init__(self, model, url="http://127.0.0.1:1/v1/chat/completions", key=None):
                self.backend, self.given, self.raise_at_call, self.cancels = (KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.Hook.__init__.1"], url, key, model), None, None, []

            def status(self):
                return {"available": True, "why": None, "model": self.backend[3], "title": KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.Hook.status.1"], "backend": self.backend, "measured": None}

            def session(self, purpose="confirm", cancel=None):
                self.cancels.append(cancel)
                if self.raise_at_call:
                    raise self.raise_at_call
                return contextlib.nullcontext(self.given or self.backend)
        sent, old = [], (self.svc.local_vlm, vlm_verify.ask, confirm._backend)
        say = {"answer": "no", "raise": 0}
        def fake_ask(backend, img, claim, timeout=60):
            if say["raise"]:
                say["raise"] -= 1
                raise requests.ConnectionError("connection refused")
            sent.append(backend[3])
            return {"answer": say["answer"], "reason": KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.fake_ask.1"], "model": backend[3]}
        vlm_verify.ask = fake_ask
        try:
            # a connection that is not this PC's address, or that carries a key, is not accepted as 'this PC's model' (it would be a way to hand out pictures without consent)
            for hook in (Hook("m", url="https://example.com/v1/chat/completions"), Hook("m", key="k_fake_value"), Hook("m", url="http://192.0.2.7:8081/v1/chat/completions")):
                self.svc.local_vlm = hook
                m = method("local_vlm")
                self.assertEqual((m["available"], KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.3"] in m["why_unavailable"]), (False, True))
                with self.assertRaises(ServiceError) as cm:
                    self.svc.confirm(rid, {"method": "local_vlm"})
                self.assertEqual(cm.exception.code, "method_unavailable")
            hook = Hook("fake-local")
            self.svc.local_vlm = hook
            hook.given = (KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.4"], "https://example.com/v1/chat/completions", None, "fake-local")      # the status looks fine but the session hands out a different address
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["state"], j["error_detail"]["code"], j["done"], sent, ledger()), ("failed", "method_unavailable", 0, [], []))
            hook.given, hook.raise_at_call = None, RuntimeError(KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.5"])                           # it dies while making the session — not stuck as 'running'
            out, status = self.svc.confirm(rid, {"method": "local_vlm"})
            self.assertEqual((status, out["job"]["state"], confirm._job(self.svc, rid)["state"]), (202, "failed", "failed"))
            self.assertIn(KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.6"], out["job"]["summary"])
            hook.raise_at_call = None
            # limit · no overlapping starts · on cancel, the answers received stay
            gate, entered = threading.Event(), threading.Event()
            def slow_ask(backend, img, claim, timeout=60):
                sent.append(backend[3]); entered.set(); gate.wait(10)
                return {"answer": "no", "reason": KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.slow_ask.1"], "model": backend[3]}
            vlm_verify.ask = slow_ask
            out, status = self.svc.confirm(rid, {"method": "local_vlm", "limit": 2})
            self.assertEqual((status, out["job"]["total"], out["job"]["state"]), (202, 2, "running"))
            self.assertTrue(entered.wait(10))
            self.assertTrue(callable(hook.cancels[-1]))                                                 # passed in so a cancel can be seen even while starting up
            with self.assertRaises(ServiceError) as cm:
                self.svc.confirm(rid, {"method": "local_vlm"})
            self.assertEqual((cm.exception.code, cm.exception.status), ("confirmation_running", 409))
            self.svc.confirm(rid, {"method": "cancel"})
            gate.set()
            j = wait_job()
            self.assertEqual((j["state"], j["done"], j["no"], len(ledger()), sent), ("cancelled", 1, 1, 1, ["fake-local"]))
            vlm_verify.ask = fake_ask
            # alternating two models: the external model says 'no' to all → this PC's model says 'unsure' to all → nothing to resend to the external model (looking only at the last answer would resend)
            confirm._backend = lambda: ((KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.7"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-ext"), None)
            ext = method("external_vlm")
            self.assertEqual((ext["targets"], ext["already_asked"]), (n, 0))                            # candidates answered by another model (this PC's) are new to the external model
            del sent[:]
            self.svc.confirm(rid, {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": ext["quote_id"]})
            self.assertEqual((wait_job()["state"], sent), ("succeeded", ["fake-ext"] * n))
            say["answer"] = "unsure"
            loc = method("local_vlm")
            self.assertEqual((loc["targets"], loc["already_asked"]), (n - 1, 1))
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["state"], j["done"], sent[n:]), ("succeeded", n - 1, ["fake-local"] * (n - 1)))
            ext, loc = method("external_vlm"), method("local_vlm")
            self.assertEqual((ext["targets"], ext["already_asked"], ext["available"], loc["targets"], loc["already_asked"]), (0, n, False, 0, n))
            ts = self.svc.confirmation(rid)["confirmation"]["targets"]                                # every model that answered is kept — the last answer (asked) is for display
            self.assertTrue(all(sorted(t["asked_models"]) == ["fake-ext", "fake-local"] for t in ts))
            self.assertEqual(sorted(t["asked"]["model"] for t in ts), ["fake-ext"] + ["fake-local"] * (n - 1))   # only for the one item this PC's model answered first, before the cancel, is the external model the last
            with self.assertRaises(ServiceError) as cm:
                self.svc.confirm(rid, {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": ext["quote_id"]})
            self.assertEqual(cm.exception.code, "method_unavailable")
            # the runtime died (consecutive connection failures): closes as failed without piling up an error row per candidate — those candidates can be asked again
            self.svc.local_vlm = Hook("fake-local-2")
            rows0, say["raise"] = len(ledger()), 99
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["state"], j["error_detail"]["code"], j["done"], j["error"], len(ledger())), ("failed", "runtime_lost", 0, 0, rows0))
            self.assertIn(KO["FreePhraseAndConfirmation.test_8_local_confirmation_holds_under_switches_cancels_and_failures.8"], j["summary"])
            self.assertEqual(method("local_vlm")["targets"], n)
            say["raise"] = 1                                                                            # dropped once and came back: only that item stays as an error, the rest get answers
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["state"], j["done"], j["error"], j["unsure"], j["provider_model"]), ("succeeded", n, 1, n - 1, "fake-local-2"))
            self.assertEqual(method("local_vlm")["targets"], 1)                                         # an error is not an answer — that item can be asked again
            # the server came back up: a running job is closed as 'interrupted' (not asked again)
            confirm._put_job(self.svc, rid, {**j, "state": "running"})
            self.assertGreaterEqual(confirm.recover(self.svc), 1)
            self.assertEqual(confirm._job(self.svc, rid)["state"], "interrupted")
        finally:
            self.svc.local_vlm, vlm_verify.ask, confirm._backend = old

    def test_91_local_confirmation_handles_startup_cancels_drops_and_addresses(self):
        """Cancel before / during startup · the sentence and log tail explaining why startup failed · cancelling while disconnected is 'cancelled' ·
        only items that dropped and came back get an error row · a drop at the end is a failure · external model connection errors stay as rows as before · items already answered by the model actually asked are skipped · the same command ID with a different method is a different request ·
        an address disguised to look like this PC's · a list whose measured time is not a number"""
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"]:
            self.skipTest("no detector or attribute matcher engine")
        import contextlib
        import threading
        import requests
        from tasks import confirm, vlm_verify
        for url, ok in (("http://127.0.0.1:8081/v1/chat/completions", True), ("http://localhost:8081/v1", True), ("http://[::1]:8081/v1", True),
                        ("http://evil.example\\@127.0.0.1:8081/v1/chat/completions", False), ("http://user:pw@127.0.0.1:8081/v1", False),
                        ("http://127.0.0.1.evil.example/v1", False), ("https://127.0.0.1:8081/v1", False), ("http://127.0.0.1 .evil.example/", False), ("", False)):
            self.assertEqual(confirm._is_local_backend(("x", url, None, "m")), ok, url)
        plan = self._plan("t_fp_rev2", KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.2"], "state", "parked")["plan"]
        run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_fp_rev2")
        self.assertEqual(wait_terminal(self.svc, run["run_id"])["state"], "succeeded")
        rid = run["run_id"]
        method = lambda name: next(x for x in self.svc.confirmation(rid)["confirmation"]["methods"] if x["method"] == name)     # noqa: E731
        lp = self.svc.store.run_dir(rid) / "confirmations.jsonl"
        ledger = lambda: [json.loads(x) for x in lp.read_text(encoding="utf-8").splitlines()] if lp.exists() else []           # noqa: E731
        n = len(self.svc.confirmation(rid)["confirmation"]["targets"])
        self.assertGreaterEqual(n, 4)

        def wait_job():
            for _ in range(300):
                j = confirm._job(self.svc, rid)
                if j["state"] != "running":
                    break
                time.sleep(0.05)
            return j

        class Hook:
            """Like the server's hook: on entering the session it listens for a cancel during the startup time (delay) (SllmError 'cancelled'), and raises fail if it cannot start"""
            def __init__(self, model, given=None):
                self.model, self.given, self.delay, self.fail, self.log, self.before = model, given, 0.0, None, [], None

            def backend(self, model=None):
                return (KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.Hook.backend.1"], "http://127.0.0.1:1/v1/chat/completions", None, model or self.model)

            def status(self):
                return {"available": True, "why": None, "model": self.model, "title": KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.Hook.status.1"], "backend": self.backend(), "measured": self.measured}
            measured = None

            def session(self, purpose="confirm", cancel=None):
                if self.before:
                    self.before()
                return self._session(cancel)

            @contextlib.contextmanager
            def _session(self, cancel):
                self.log.append("enter")
                end = time.time() + self.delay
                while time.time() < end:
                    if cancel and cancel():
                        self.log.append("saw_cancel")
                        e = RuntimeError(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.Hook._session.1"]); e.code = "cancelled"
                        raise e
                    time.sleep(0.02)
                if self.fail:
                    raise self.fail
                yield self.backend(self.given)
        sent, old = [], (self.svc.local_vlm, vlm_verify.ask, confirm._backend)
        script = []                                     # answers used in order: "yes"|"no"|"unsure"|"lost" (connection error) — "unsure" once they run out
        def fake_ask(backend, img, claim, timeout=60):
            a = script.pop(0) if script else "unsure"
            if callable(a):
                a = a()
            if a == "lost":
                raise requests.ConnectionError("connection refused")
            sent.append(backend[3])
            return {"answer": a, "reason": KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.fake_ask.1"], "model": backend[3]}
        vlm_verify.ask = fake_ask
        try:
            # cancel during startup: the hook hears the cancel and stops → 'cancelled' (not a failure); no picture was asked, and the next job does not stop right away either
            hook = Hook("m-a"); hook.delay = 3.0
            self.svc.local_vlm = hook
            self.svc.confirm(rid, {"method": "local_vlm"})
            time.sleep(0.2)
            self.svc.confirm(rid, {"method": "cancel"})
            j = wait_job()
            self.assertEqual((j["state"], j["done"], sent, hook.log, "error_detail" in j, rid in confirm._CANCEL), ("cancelled", 0, [], ["enter", "saw_cancel"], False, False))
            # the cancel came after the job was written but before the thread ran: the session is not entered (the model is not loaded)
            hook = Hook("m-a"); hook.before = lambda: confirm.cancel(self.svc, rid)
            self.svc.local_vlm = hook
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["state"], hook.log, sent, rid in confirm._CANCEL), ("cancelled", [], [], False))
            # why startup failed: the sentence on the confirmation screen (it does not point at the interpretation port or the external API) and the log tail
            for code, words in (("timeout", KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.3"]), ("port_in_use", KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.4"]), ("memory_insufficient", KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.5"])):
                hook = Hook("m-a")
                e = RuntimeError(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.6"]); e.code = code; e.detail = {"log_tail": "x" * 700 + " CUDA out of memory"}
                e.public = lambda: {"code": code, "action": KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.7"]}
                hook.fail = e
                self.svc.local_vlm = hook
                self.svc.confirm(rid, {"method": "local_vlm"})
                j = wait_job()
                self.assertEqual((j["state"], j["error_detail"]["code"], j["done"], ledger()), ("failed", code, 0, []))
                self.assertIn(words, j["error_detail"]["message"])
                self.assertNotIn(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.8"], j["error_detail"]["message"])
                self.assertTrue(j["error_detail"]["log_tail"].endswith("CUDA out of memory") and len(j["error_detail"]["log_tail"]) <= 600)
                self.assertIn(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.9"], j["summary"])
            # a cancel arrived while one item was disconnected: it is 'cancelled' (not covered by a 'runtime lost' failure). The disconnected item leaves no row
            hook = Hook("m-a")
            self.svc.local_vlm = hook
            script[:] = ["lost", lambda: (confirm.cancel(self.svc, rid), "no")[1]]
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["state"], "error_detail" in j, j["no"], len(ledger())), ("cancelled", False, 1, 2))   # the disconnected item (error row) + the answered item
            # only the item that dropped and came back gets one error row · a drop at the end is a failure (the last two items have no rows — they can be asked again)
            self.svc.local_vlm = Hook("m-b")
            rows0 = len(ledger())
            script[:] = ["lost", "no"] + ["unsure"] * (n - 4) + ["lost", "lost"]
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            mine = [r for r in ledger()[rows0:] if r["job_id"] == j["job_id"]]
            self.assertEqual((j["state"], j["error_detail"]["code"], j["done"], j["error"], [r["answer"] for r in mine].count("error"), len(mine)),
                             ("failed", "runtime_lost", n - 2, 1, 1, n - 2))
            self.assertIn(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.10"], j["summary"])
            # the model actually asked differs from the one picked at lookup time (another confirmation is using that model): the ledger and the job record the model asked, and what that model already answered is not asked again
            hook = Hook("m-c", given="m-d")
            self.svc.local_vlm = hook
            script[:] = []
            del sent[:]
            self.assertEqual(method("local_vlm")["provider_model"], "m-c")
            self.svc.confirm(rid, {"method": "local_vlm"})
            j = wait_job()
            self.assertEqual((j["provider_model"], j["done"], set(sent), {r["model"] for r in ledger() if r.get("job_id") == j["job_id"]}), ("m-d", n, {"m-d"}, {"m-d"}))
            self.svc.confirm(rid, {"method": "local_vlm", "command_id": "cmd_rev2_same"})                # the lookup still quotes with m-c, but right before asking it checks what m-d answered
            j = wait_job()
            self.assertEqual((j["state"], j["done"], j["skipped"], len(sent)), ("succeeded", 0, n, n))
            self.assertIn(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.11"], j["summary"])
            # the same command ID with a different method is a different request (this PC's job is not returned as the answer to an external request — consent and quote are asked as usual)
            confirm._backend = lambda: ((KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.12"], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "k_fake_value", "fake-ext"), None)
            with self.assertRaises(ServiceError) as cm:
                self.svc.confirm(rid, {"method": "external_vlm", "command_id": "cmd_rev2_same"})
            self.assertEqual(cm.exception.code, "consent_required")
            # external model connection errors stay as one error row per item as before, and the job runs to the end ('runtime lost' exists only for this PC's model)
            ext = method("external_vlm")
            rows0 = len(ledger())
            script[:] = ["lost"] * 50
            self.svc.confirm(rid, {"method": "external_vlm", "consent": {"external_send": True}, "expected_quote_id": ext["quote_id"]})
            j = wait_job()
            self.assertEqual((j["state"], j["error"], j["done"], len(ledger()) - rows0), ("succeeded", ext["targets"], ext["targets"], ext["targets"]))
            # the lookup does not die when the listed measured time is not a number (the default estimate is used)
            hook = Hook("m-e"); hook.measured = {"yes_precision": 0.9, "seconds_per_item": "0.3s"}
            self.svc.local_vlm = hook
            loc = method("local_vlm")
            self.assertEqual((loc["available"], loc["estimate"]["basis"].startswith(KO["FreePhraseAndConfirmation.test_91_local_confirmation_handles_startup_cancels_drops_and_addresses.13"]), loc["evidence"]["yes_precision"]), (True, True, 0.9))
        finally:
            self.svc.local_vlm, vlm_verify.ask, confirm._backend = old

    def test_9_local_confirmation_of_people_follows_the_switch(self):
        """Confirming free phrases about people with this PC's model also follows the switch: turning it off while running stops there, and while it is off nothing starts.
        Nothing leaves the PC, so no external-send audit entry (person_phrase_external_confirmation) is written."""
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"]:
            self.skipTest("no detector or attribute matcher engine")
        import contextlib
        from tasks import confirm, identity as idn, vlm_verify
        self.svc.identity_settings({"person_phrases_enabled": True, "consent": {"person_phrases": True, "terms_version": idn.TERMS_VERSION}})   # this is the service in the temp folder
        sent, old = [], (self.svc.local_vlm, vlm_verify.ask)
        try:
            out = self._plan("t_pp_local", "person", "top.pattern", "striped", role="person")
            self.assertEqual(out["readiness"]["state"], "ready", out["readiness"])
            run, _ = self.svc.start_run(out["plan"]["plan_id"], 1, "cmd_pp_local")
            self.assertEqual(wait_terminal(self.svc, run["run_id"])["state"], "succeeded")
            rid = run["run_id"]
            backend = (KO["FreePhraseAndConfirmation.test_9_local_confirmation_of_people_follows_the_switch.2"], "http://127.0.0.1:1/v1/chat/completions", None, "fake-local")

            class Hook:
                def status(self):
                    return {"available": True, "why": None, "model": "fake-local", "title": KO["FreePhraseAndConfirmation.test_9_local_confirmation_of_people_follows_the_switch.Hook.status.1"], "backend": backend, "measured": None}

                def session(self, purpose="confirm", cancel=None):
                    return contextlib.nullcontext(backend)
            def fake_ask(b, img, claim, timeout=60):
                sent.append(claim)
                if len(sent) == 2:
                    self.svc.identity_settings({"person_phrases_enabled": False})
                return {"answer": "yes", "reason": KO["FreePhraseAndConfirmation.test_9_local_confirmation_of_people_follows_the_switch.fake_ask.1"], "model": b[3]}
            self.svc.local_vlm, vlm_verify.ask = Hook(), fake_ask
            before = [a["event"] for a in self.svc.identity.audit_tail(200)].count("person_phrase_external_confirmation")
            loc = next(x for x in self.svc.confirmation(rid)["confirmation"]["methods"] if x["method"] == "local_vlm")
            self.assertEqual((loc["available"], loc["sends_external"]), (True, False))
            self.assertGreaterEqual(loc["targets"], 4)
            self.svc.confirm(rid, {"method": "local_vlm"})
            for _ in range(200):
                job = confirm._job(self.svc, rid)
                if job["state"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual((job["state"], job["stopped_by"]["code"], len(sent)), ("cancelled", "policy_person_phrase_disabled", 2))
            self.assertEqual([a["event"] for a in self.svc.identity.audit_tail(200)].count("person_phrase_external_confirmation"), before)
            cf = self.svc.confirmation(rid)["confirmation"]                                             # after turning it off: all three methods are blocked
            self.assertEqual((cf["blocked"]["code"], [m["available"] for m in cf["methods"]]), ("policy_person_phrase_disabled", [False, False, False]))
            with self.assertRaises(ServiceError) as cm:
                self.svc.confirm(rid, {"method": "local_vlm"})
            self.assertEqual((cm.exception.code, len(sent)), ("policy_person_phrase_disabled", 2))
        finally:
            self.svc.local_vlm, vlm_verify.ask = old
            self.svc.identity_settings({"person_phrases_enabled": False})

    def test_5_person_looking_targets_stop_an_object_plan(self):
        """The person switch's last gate is the actual targets, not the words: a free-phrase run not planned as being about people stops if half or more of the targets it found look like people.
        Word lists miss some words ('passerby'). An object (umbrella) runs as usual even with low-score noise boxes mixed in."""
        od = device.open_detector()
        if not HAS_ENGINE or device.matcher() is None or not device.matcher()["engine_exists"] or not od or not od.get("weights_cached"):
            self.skipTest("no detector, attribute matcher engine or open-vocabulary detector")
        from tasks import attributes as A
        self.assertIsNone(A.person_noun_in("passerby"))                                    # a word not in the list — the planning stage does not know it is a person
        def run_low(tid, concept, attr, value):
            p1 = self._plan(tid, concept, attr, value)
            self.assertEqual(p1["readiness"]["state"], "ready", p1["readiness"])
            self.assertEqual(next(n for n in p1["plan"]["nodes"] if n["block"] == "attribute.phrase")["params"]["about"], "object")
            p2 = self.svc.make_plan(tid, p1["plan"]["plan_id"], overrides={"score_min": 0.1}, expected_base_revision=1)["plan"]   # down to low scores — so targets are caught in this photo
            run, _ = self.svc.start_run(p2["plan_id"], 2, "cmd_" + tid)
            return wait_terminal(self.svc, run["run_id"])
        r = run_low("t_guard_person", "passerby", "posture", "standing")
        self.assertEqual((r["state"], r["error"]["code"]), ("failed", "person_targets_in_object_plan"), r.get("error"))
        self.assertIn(KO["FreePhraseAndConfirmation.test_5_person_looking_targets_stop_an_object_plan.2"], r["error"]["message"])
        self.assertEqual(self.svc.confirmation(r["run_id"])["confirmation"]["state"], "none")                   # a failed run has nothing to confirm
        r = run_low("t_guard_thing", "umbrella", "state", "open")
        self.assertEqual(r["state"], "succeeded", r.get("error"))
        self.assertGreater(len([i for i in r["result"]["data"]["items"] if i["kind"] == "attribute"]), 0)


class RunLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="tasks_run_"))
        cls.svc = TaskService(root=cls.root, server_instance_id="srv_test").start()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def _plan(self, task_id, path):
        if not HAS_ENGINE:
            self.skipTest("Local detector engine is required for this real inference test")
        inp = self.svc.register_path(str(path))
        self.svc.put_task(people_task(task_id, inp["input_id"]))
        out = self.svc.make_plan(task_id)
        self.assertEqual(out["readiness"]["state"], "ready")
        return out["plan"]

    def test_count_now_on_a_live_session_runs_end_to_end(self):
        """A live session's 'current frame' end to end with the real detector: send a street photo to the session and run “how many people now?” (in Korean) → the count for that frame, the original evidence (e0) and the box image (e1), the session's frame number"""
        if not HAS_ENGINE:
            self.skipTest("no detector engine")
        out = self.svc.start_session({"kind": "camera", "source": {"from": "app", "label": KO["RunLifecycle.test_count_now_on_a_live_session_runs_end_to_end.2"]}, "fps": 5, "buffer_s": 5, "consent": {"capture": True}})
        s, ing = out["session"], out["ingest"]
        try:
            for _ in range(3):
                self.svc.push_session_frame(s["session_id"], ing["token"], REF_IMG.read_bytes())
                time.sleep(0.25)
            t = people_task("t_live_now", s["input_id"])
            t["inputs"] = [{"input_id": s["input_id"], "kind": "camera"}]
            self.svc.put_task(t)
            made = self.svc.make_plan("t_live_now")
            self.assertEqual(made["readiness"]["state"], "ready", made["readiness"])
            run, _ = self.svc.start_run(made["plan"]["plan_id"], 1, "cmd_live_now")
            r = wait_terminal(self.svc, run["run_id"])
            self.assertEqual(r["state"], "succeeded", r.get("error"))
            contract.validate("run", r)
            items = r["result"]["data"]["items"]
            cnt = next(i for i in items if i["kind"] == "count")
            dets = [i for i in items if i["kind"] == "detection"]
            self.assertGreater(cnt["value"], 0)
            self.assertEqual(cnt["value"], len(dets))
            seq = cnt["frame_ref"]["frame_index"]
            self.assertTrue(all(d["object_ref"]["frame_index"] == seq and d["frame_ref"].get("captured_at") for d in dets))   # the session's frame number and the capture time
            refs = self.svc.evidence_refs(run["run_id"])
            self.assertEqual([(e["evidence_id"].rsplit(".", 1)[1], e["kind"], e["frame_index"]) for e in refs], [("e0", "frame", seq), ("e1", "overlay", seq)])
            self.assertTrue(all(self.svc.evidence_file(e["evidence_id"]).is_file() for e in refs))
            self.assertFalse((self.svc.store.run_dir(run["run_id"]) / "snapshot.jpg").exists())      # the temporary copy is deleted when the run ends
            self.assertIn(KO["RunLifecycle.test_count_now_on_a_live_session_runs_end_to_end.3"], r["result"]["summary"])
            crop, info = self.svc.object_crop(run["run_id"], dets[0]["object_ref"]["object_id"], "original")   # the target crop can be read again from the original evidence
            self.assertEqual((len(crop) > 500, info["face_blur"]), (True, "none"))
        finally:
            self.svc.sessions.stop_all()

    def test_people_count_real_detector(self):
        plan = self._plan("t_street", REF_IMG)
        run, dup = self.svc.start_run(plan["plan_id"], 1, "cmd_street")
        self.assertFalse(dup)
        r = wait_terminal(self.svc, run["run_id"])
        self.assertEqual(r["state"], "succeeded", r.get("error"))
        contract.validate("run", r)
        cnt = next(i for i in r["result"]["data"]["items"] if i["kind"] == "count")
        dets = [i for i in r["result"]["data"]["items"] if i["kind"] == "detection"]
        self.assertGreater(cnt["value"], 0)
        self.assertEqual(cnt["value"], len(dets))
        w, h = cnt["frame_ref"]["width"], cnt["frame_ref"]["height"]
        self.assertTrue(all(0 <= d["bbox"][0] < d["bbox"][2] <= w and 0 <= d["bbox"][1] < d["bbox"][3] <= h for d in dets))
        refs = self.svc.evidence_refs(run["run_id"])
        self.assertEqual([e["evidence_id"] for e in refs], r["result"]["evidence_ids"])
        self.assertTrue(self.svc.evidence_file(refs[0]["evidence_id"]).is_file())
        # resending the same command → the same run. A different plan with the same command ID → conflict
        again, dup = self.svc.start_run(plan["plan_id"], 1, "cmd_street")
        self.assertTrue(dup)
        self.assertEqual(again["run_id"], run["run_id"])
        with self.assertRaises(ServiceError) as cm:
            self.svc.start_run(plan["plan_id"], 2, "cmd_street")
        self.assertEqual(cm.exception.code, "command_conflict")
        with self.assertRaises(ServiceError) as cm:
            self.svc.start_run(plan["plan_id"], 2, "cmd_street_rev")
        self.assertEqual(cm.exception.code, "plan_revision_conflict")
        # reruns do not accumulate — a new run holds only its own results
        run2, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_street_again")
        r2 = wait_terminal(self.svc, run2["run_id"])
        self.assertEqual(next(i for i in r2["result"]["data"]["items"] if i["kind"] == "count")["value"], cnt["value"])

    def test_zero_is_success_not_failure(self):
        import cv2
        p = self.root / "blank.png"
        cv2.imwrite(str(p), np.full((480, 640, 3), 200, np.uint8))
        plan = self._plan("t_blank", p)
        r = wait_terminal(self.svc, self.svc.start_run(plan["plan_id"], 1, "cmd_blank")[0]["run_id"])
        self.assertEqual(r["state"], "succeeded")
        cnt = next(i for i in r["result"]["data"]["items"] if i["kind"] == "count")
        self.assertEqual((cnt["value"], cnt["complete"]), (0, True))
        self.assertIn(KO["RunLifecycle.test_zero_is_success_not_failure.1"], r["result"]["summary"])

    def test_corrupt_image_fails_with_decode_error(self):
        p = self.root / "broken.jpg"
        p.write_bytes(b"not really a jpeg" * 10)
        plan = self._plan("t_broken", p)
        r = wait_terminal(self.svc, self.svc.start_run(plan["plan_id"], 1, "cmd_broken")[0]["run_id"])
        self.assertEqual((r["state"], r["error"]["code"], r["error"]["retryable"]), ("failed", "input_decode_failed", False))
        src = next(n for n in r["node_states"] if n["node_id"] == "src")
        self.assertEqual(src["state"], "failed")
        contract.validate("run", r)

    def test_cancel_queued_and_running(self):
        plan = self._plan("t_cancel", REF_IMG)
        run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_cancel_run")
        c, dup = self.svc.cancel_run(run["run_id"], "cmd_cancel_1")
        self.assertFalse(dup)
        r = wait_terminal(self.svc, run["run_id"])
        self.assertIn(r["state"], ("cancelled", "succeeded"))           # if it finished very quickly the cancel was late — a success is not turned into a cancel
        print(f"\n  (immediate cancel: {r['state']}, state when cancelled {c['state']})", end=" ")
        if r["state"] == "cancelled":
            self.assertEqual(r.get("cancellation_reason"), "user_requested")
            self.assertNotIn("error", r)
        again, dup = self.svc.cancel_run(run["run_id"], "cmd_cancel_1")
        self.assertTrue(dup)
        contract.validate("run", r)

    def test_cancel_checks_expected_server(self):
        # race where the server changed right before sending — if the receiving server is not the expected one, 409 without touching the state
        plan = self._plan("t_cancel_sid", REF_IMG)
        run, _ = self.svc.start_run(plan["plan_id"], 1, "cmd_cancel_sid_run")
        r = wait_terminal(self.svc, run["run_id"])
        with self.assertRaises(ServiceError) as cm:
            self.svc.cancel_run(run["run_id"], "cmd_cancel_sid_other", expected_server_instance_id="srv_other")
        self.assertEqual((cm.exception.code, cm.exception.status), ("server_instance_mismatch", 409))
        same, dup = self.svc.cancel_run(run["run_id"], "cmd_cancel_sid_same", expected_server_instance_id="srv_test")
        self.assertEqual((same["state"], dup), (r["state"], False))     # a finished run on the same server: state unchanged, only a receipt
        self.assertTrue(self.svc.cancel_run(run["run_id"], "cmd_cancel_sid_same", expected_server_instance_id="srv_test")[1])

    def test_cancel_terminates_live_worker(self):
        """Stopping while the worker process is up — reproduced with a slow-starting Python wrapper instead of putting a test delay into the production code"""
        slow = self.root / "slow_python.sh"
        slow.write_text(f"#!/bin/sh\nsleep 5\nexec {sys.executable} \"$@\"\n")
        slow.chmod(0o755)
        svc = TaskService(root=self.root, server_instance_id="srv_test", python=str(slow)).start()
        plan = self._plan("t_cancel_live", REF_IMG)
        run, _ = svc.start_run(plan["plan_id"], 1, "cmd_cancel_live")
        t0 = time.time()
        while svc.get_run(run["run_id"])["state"] == "queued" and time.time() - t0 < 10:
            time.sleep(0.05)
        while run["run_id"] not in svc.procs and time.time() - t0 < 10:
            time.sleep(0.05)
        self.assertEqual(svc.get_run(run["run_id"])["state"], "preparing")
        c, _ = svc.cancel_run(run["run_id"], "cmd_cancel_live_stop")
        self.assertEqual(c["state"], "cancelling")
        self.assertNotIn("finished_at", c)                                # not marked finished before the exit is confirmed
        r = wait_terminal(svc, run["run_id"], timeout=20)
        self.assertEqual(r["state"], "cancelled")
        self.assertLess(time.time() - t0, 5, "stop must end the process without waiting for the wrapper's delay (5 s)")
        contract.validate("run", r)

    def test_plate_contains_on_reference_photo(self):
        """The SUV plate '001-098' in the reference photo (CC0): contains '098' → true, contains '7' → false. A car whose plate is not visible is unknown (plate_not_found)."""
        if not (HAS_ENGINE and device.plate_detector()["weights_cached"] and device.ocr_models()["ready"]):
            self.skipTest("The detector engine, plate detector weights or OCR models are not on this PC")
        inp = self.svc.register_path(str(REF_IMG))
        verdicts = {}
        for value in ("098", "7"):
            tid = f"t_ref_plate_{value}"
            self.svc.put_task(plate_task(tid, inp["input_id"], value))
            plan = self.svc.make_plan(tid)["plan"]
            self.assertEqual(plan["readiness"]["state"], "ready")
            r = wait_terminal(self.svc, self.svc.start_run(plan["plan_id"], 1, f"cmd_{tid}")[0]["run_id"])
            self.assertEqual(r["state"], "succeeded", r.get("error"))
            contract.validate("run", r)
            items = r["result"]["data"]["items"]
            texts = [i for i in items if i["kind"] == "text" and i["status"] == "read"]
            self.assertTrue(any("098" in i["text"] for i in texts), [i.get("text") for i in texts])
            verdicts[value] = {i["object_ref"]["object_id"]: i["value"] for i in items if i["kind"] == "predicate"}
            self.assertTrue(any(i["kind"] == "predicate" and i.get("reason_code") == "plate_not_found" for i in items))
            crops = [e for e in self.svc.evidence_refs(r["run_id"]) if e["kind"] == "crop"]
            self.assertTrue(crops and all("bbox" in e for e in crops))
        suv = next(k for k, v in verdicts["098"].items() if v == "true")
        self.assertEqual(verdicts["7"][suv], "false")

    def test_reading_text_on_reference_photo(self):
        """Reads text in the reference photo: the vehicle's plate (text read '001…098' · the parent vehicle appears in the result) and the scene's text lines (the same plate text is also read as a text line).
        What could not be read stays as 'not read' with a reason — it does not become empty or invented text."""
        if not (HAS_ENGINE and device.plate_detector()["weights_cached"] and device.ocr_models()["ready"] and device.ocr_aux()["ready"]):
            self.skipTest("The detector engine, plate detector weights or OCR models (text location included) are not on this PC")
        inp = self.svc.register_path(str(REF_IMG))

        def run(tid, roles, out_role):
            self.svc.put_task({"spec_version": "efantas.task/v0", "task_id": tid, "request": KO["RunLifecycle.test_reading_text_on_reference_photo.run.1"], "action": "find",
                               "inputs": [{"input_id": inp["input_id"], "kind": "image"}], "roles": roles, "conditions": [],
                               "output": {"kind": "answer", "evidence": ["boxes", "text"], "role_id": out_role}})
            plan = self.svc.make_plan(tid)["plan"]
            self.assertEqual(plan["readiness"]["state"], "ready")
            r = wait_terminal(self.svc, self.svc.start_run(plan["plan_id"], 1, f"cmd_{tid}")[0]["run_id"])
            self.assertEqual(r["state"], "succeeded", r.get("error"))
            contract.validate("run", r)
            return r
        from tasks.worker import norm_text
        r = run("t_read_plate", [{"role_id": "car", "concept": "vehicle"}, {"role_id": "plate", "concept": KO["RunLifecycle.test_reading_text_on_reference_photo.1"], "parent_role_id": "car"}], "plate")
        items = r["result"]["data"]["items"]
        texts = [i for i in items if i["kind"] == "text"]
        read = [i for i in texts if i["status"] == "read"]
        self.assertTrue(any(norm_text(i["text"]) == "001098" for i in read), [i.get("text") for i in texts])
        self.assertTrue(all(i["status"] == "read" or (i.get("text") is None and i.get("reason_code")) for i in texts))      # what was not read comes with a reason
        plates = [i for i in items if i["kind"] == "detection" and i["role_id"] == "plate"]
        cars = {i["object_ref"]["object_id"] for i in items if i["kind"] == "detection" and i["role_id"] == "car"}
        self.assertTrue(plates and all(p["parent_ref"]["object_id"] in cars for p in plates))                               # the vehicles the plates belong to are in the result too
        self.assertIn(KO["RunLifecycle.test_reading_text_on_reference_photo.2"], r["result"]["summary"])
        self.assertIn("001", r["result"]["summary"])
        r = run("t_read_scene", [{"role_id": "text", "concept": "text"}], "text")
        texts = [i for i in r["result"]["data"]["items"] if i["kind"] == "text"]
        self.assertTrue(any(i["status"] == "read" and norm_text(i["text"]) == "001098" for i in texts), [(i.get("text"), i.get("score")) for i in texts])
        self.assertIn(KO["RunLifecycle.test_reading_text_on_reference_photo.3"], r["result"]["summary"])

    def test_attributes_same_person_on_reference_photo(self):
        """Reference photo: woman AND black top — a person is true only if both attributes are true for that person (attributes of different people are not combined)"""
        if not (device.matcher() and device.matcher()["engine_exists"] and device.matcher()["text_model_cached"]):
            self.skipTest("no attribute matcher engine or sentence model")
        if not device.verifier()["cached"]:                    # a freshly installed PC: without the verifier (ViT-L), gender stays 'unknown'
            self.skipTest("no attribute re-verifier (ViT-L) — the gender 'true' in this photo comes only from the re-verifier path")
        inp = self.svc.register_path(str(REF_IMG))
        C = lambda cid, attr, val: {"condition_id": cid, "role_id": "person", "kind": "attribute", "attribute": attr, "operator": "equals", "value": val}
        t = people_task("t_ref_woman_black", inp["input_id"])
        t.update(action="find", conditions=[C("w", "gender", "woman"), C("b", "top.color", "black")],
                 match={"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "w"}, {"op": "condition", "condition_id": "b"}]}})
        t.pop("aggregate")
        self.svc.put_task(t)
        plan = self.svc.make_plan("t_ref_woman_black")["plan"]
        r = wait_terminal(self.svc, self.svc.start_run(plan["plan_id"], 1, "cmd_ref_wb")[0]["run_id"])
        self.assertEqual(r["state"], "succeeded", r.get("error"))
        contract.validate("run", r)
        items = r["result"]["data"]["items"]
        preds = {i["object_ref"]["object_id"]: i["value"] for i in items if i["kind"] == "predicate"}
        attrs = {(i["object_ref"]["object_id"], i["condition_id"]): i["truth"] for i in items if i["kind"] == "attribute"}
        self.assertTrue(any(v == "true" for v in preds.values()), preds)
        for oid, v in preds.items():
            if v == "true":
                self.assertEqual((attrs[(oid, "w")], attrs[(oid, "b")]), ("true", "true"))

    def test_restart_marks_live_runs_interrupted(self):
        plan = self._plan("t_restart", REF_IMG)
        other = TaskService(root=self.root, server_instance_id="srv_test")   # a second instance without a dispatcher
        run, _ = other.start_run(plan["plan_id"], 1, "cmd_restart")
        self.assertEqual(other.get_run(run["run_id"])["state"], "queued")
        n = TaskService(root=self.root, server_instance_id="srv_test").recover()
        self.assertGreaterEqual(n, 1)
        r = self.svc.get_run(run["run_id"])
        self.assertEqual((r["state"], r["error"]["code"], r["error"]["retryable"]), ("interrupted", "server_restarted", True))
        contract.validate("run", r)


class PlateBoxInFrameNoGpu(unittest.TestCase):
    """Video plate (child) boxes do not go outside the frame — rounding up when mapping back from the downscaled observation crop overshot the width/height by 1px.
    Only the plate detector (transformers) is faked — the real _detect_within_video runs. No model, no network."""

    def test_a_plate_on_the_frame_edge_stays_inside_the_frame(self):
        import types
        from tasks import worker as W
        planned = {}

        class Batch(dict):
            def to(self, dev):
                return self

        class Proc:
            @classmethod
            def from_pretrained(cls, *a, **k):
                return cls()

            def __call__(self, images=None, return_tensors=None):
                return Batch()

            def post_process_object_detection(self, outputs, threshold=0.0, target_sizes=()):
                import torch
                return [{"scores": torch.tensor([0.9]), "boxes": torch.tensor([planned[tuple(int(v) for v in hw)]], dtype=torch.float32)} for hw in target_sizes]

        class Model:
            @classmethod
            def from_pretrained(cls, *a, **k):
                return cls()

            def eval(self):
                return self

            def to(self, dev):
                return self

            def __call__(self, **kw):
                return None
        fake = types.ModuleType("transformers")
        fake.AutoImageProcessor, fake.AutoModelForObjectDetection = Proc, Model
        old = sys.modules.get("transformers")
        sys.modules["transformers"] = fake
        root = Path(tempfile.mkdtemp(prefix="tasks_plate_"))
        try:
            fw, fh = 3840, 2160
            img = np.full((fh, fw, 3), 90, np.uint8)
            obs = []
            for fi, bbox in ((12, [3100, 300, 3800, 1400]), (29, [2998, 200, 3840, 1500])):     # a car touching the right edge of the frame — the crop is downscaled to 1280 on the long side
                a, lb, org = W._crop_arr(img, bbox, max_side=1280)
                h, w = a.shape[:2]
                planned[(h, w)] = [w - 60, int(lb[3]) - 80, w, int(lb[3]) - 20]          # a plate touching the right edge of the crop (= the frame edge)
                obs.append({"jpg": W._enc(a), "bbox": lb, "fi": fi, "pts": fi / 10, "origin": [int(org[0]), int(org[1])], "scale": float(org[2])})
            r = W.Runner({"plan": {"nodes": [], "edges": []}, "run_id": "r", "input": {}, "evidence_dir": str(root / "ev")})
            par = {"object_id": "car_t1", "role_id": "car", "bbox": [2998, 200, 3840, 1500], "track_ref": {"input_id": "in_x", "session_id": "r", "track_id": "t1"},
                   "frame_ref": {"input_id": "in_x", "frame_index": 12, "pts_s": 1.2, "width": fw, "height": fh}, "_obs_big": obs}
            frame = {"video": {"width": fw, "height": fh, "fps": 10.0}, "ref": {"input_id": "in_x", "frame_index": 0, "pts_s": 0.0, "width": fw, "height": fh}}
            n = {"node_id": "plate", "params": {}, "model": {"card_id": "plate-det", "revision": "0" * 40, "runtime": "transformers"}}
            r._detect_within_video(n, frame, [par], {"hf_id": "fake/plate"}, "plate", 0.3)
            kid = r.ports[("plate", "objects")][0]
            for b in [kid["bbox"]] + [p["bbox"] for p in kid["_plates"]]:
                self.assertTrue(0 <= b[0] < b[2] <= fw and 0 <= b[1] < b[3] <= fh, b)
            self.assertEqual(max(p["bbox"][2] for p in kid["_plates"]), fw)                   # a plate touching the frame edge reaches the edge (nothing lost by clipping)
        finally:
            shutil.rmtree(root, ignore_errors=True)
            if old is None:
                sys.modules.pop("transformers", None)
            else:
                sys.modules["transformers"] = old


class IdentitySwitchesNoGpu(unittest.TestCase):
    """The pending contract of the person identification switches and safety fixes.
    Switches are turned on only in this test's temp folder. No face model, no network — references are registered directly with fake features, and collection runs on a fake search provider and download."""

    def setUp(self):
        from tasks import identity as idn, identity_terms as terms
        self.idn, self.terms = idn, terms
        self.root = Path(tempfile.mkdtemp(prefix="tasks_idsw_"))
        self.svc = TaskService(root=self.root, server_instance_id="srv_test")
        self.st = self.svc.identity

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def ok(self, key, **kw):
        return {key: True, "terms_version": self.idn.TERMS_VERSION, **kw}

    def _on(self, *keys):
        """Turn switches on in the temp-folder server (tests only)"""
        names = {"identity": "enabled", "realtime": "realtime_enabled", "collect": "collect_enabled", "collected_realtime": "collected_realtime_enabled",
                 "person_phrases": "person_phrases_enabled"}
        for key in keys:
            typed = {"typed": self.terms.TYPED_CONFIRM} if key in ("collect", "collected_realtime") else {}
            self.svc.identity_settings({names[key]: True, "consent": self.ok(key, **typed)})

    def _add(self, label=None, person_id=None, origin="user"):
        face = {"emb": np.ones(4, np.float32), "crop_jpg": b"jpg", "image_sha256": "0" * 64, "source_note": KO["IdentitySwitchesNoGpu._add.1"], "face_bbox": [0, 0, 10, 10],
                "face_px": 80, "det_score": 0.9,
                **({"provider": "commons", "source_url": "https://example.org/p", "collection_id": "col_" + "0" * 12} if origin == "collected" else {})}
        return self.st.enroll([face], label=label, person_id=person_id, origin=origin)["person_id"]

    def _age(self, *slots):
        """As if the terms version changed — set those switches' consent records to an old version"""
        p = self.root / "identity" / "settings.json"
        s = json.loads(p.read_text(encoding="utf-8"))
        for slot in slots:
            s[slot]["terms_version"] = "v0.2"
        p.write_text(json.dumps(s), encoding="utf-8")

    def _sw(self):
        return self.svc.identity_status()["identity"]["switches"]

    def _settings_file(self):
        return (self.root / "identity" / "settings.json").read_bytes()

    def test_pending_switches_keep_intent_until_explicitly_turned_off(self):
        self._on("identity", "realtime", "collect", "person_phrases")
        a = self._add("A")                                                       # only references added directly
        b = self._add("B", origin="collected")                                   # only collected references
        c = self._add("C")
        self._add(person_id=c, origin="collected")                               # both
        self.assertEqual(self._sw()["collect_enabled"], {"stored": True, "effective": True, "pending": False, "consented_version": self.idn.TERMS_VERSION, "blocked_by": []})
        # only the collection consent is an old version → collection pending: collected references are not used even for recorded videos and photos (references added directly are). A policy code saying to turn collection on
        self._age("collect_consent")
        st = self.svc.identity_status()["identity"]
        self.assertEqual((st["collect_enabled"], st["needs_reconsent"], st["switches"]["collect_enabled"]),
                         (False, True, {"stored": True, "effective": False, "pending": True, "consented_version": "v0.2", "blocked_by": []}))
        self.assertEqual(self.svc._resolve_identity(b)["error"][0], "policy_collect_disabled")
        got = self.svc._resolve_identity(c)
        self.assertEqual((len(got["references"]), got["collected_excluded"], got["excluded_by"]), (1, 1, "collect_enabled"))
        self.assertEqual(len(self.svc._resolve_identity(a)["references"]), 1)
        self.assertEqual(planner._excluded_note(got).id, "plan.scope.collected_excluded_collect_off")
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_collection_start({"query": KO["IdentitySwitchesNoGpu.test_pending_switches_keep_intent_until_explicitly_turned_off.1"]})
        self.assertEqual(cm.exception.code, "policy_collect_disabled")
        # saving just the retention period leaves the pending state as is (intent · consent records · references)
        self.svc.identity_settings({"retention_days": 9})
        self.assertEqual((self._sw()["collect_enabled"]["pending"], self.st.person(b) is not None), (True, True))
        # explicitly turning off a pending switch deletes the collected references like a normal turn-off — the reason in the audit log: declined after the terms changed
        off = self.svc.identity_settings({"collect_enabled": False})
        self.assertEqual((off["collected_removed"]["collected_references_removed"], off["collected_removed"]["collected_persons_removed"]), (2, 1))
        self.assertEqual((self.st.person(b), [r["origin"] for r in self.st.person(c)["references"]]), (None, ["user"]))
        ev = next(x for x in self.svc.identity_audit()["audit"] if x["event"] == "identity_collect_disabled")
        self.assertEqual(ev.get("reason"), "declined_after_terms_change")
        self.assertEqual(self._sw()["collect_enabled"], {"stored": False, "effective": False, "pending": False, "consented_version": None, "blocked_by": []})
        # only the person identification consent is an old version → real time has its own consent at the current version, so it is not pending; it is blocked by the switch above
        self._age("consent")
        sw = self._sw()
        self.assertEqual((sw["enabled"]["pending"], sw["realtime_enabled"]["pending"], sw["realtime_enabled"]["effective"], sw["realtime_enabled"]["blocked_by"]),
                         (True, False, False, ["enabled"]))
        self.assertEqual(self.svc._resolve_identity(a)["error"][0], "policy_identity_disabled")
        n0, s0 = len(self.svc.identity_audit()["audit"]), self._settings_file()
        with self.assertRaises(ServiceError) as cm:                              # the stored 'on' intent of a pending switch above does not turn on the switch below — no side effects
            self.svc.identity_settings({"collect_enabled": True, "consent": self.ok("collect", typed=self.terms.TYPED_CONFIRM)})
        self.assertEqual(cm.exception.code, "policy_identity_disabled")
        self.assertEqual((len(self.svc.identity_audit()["audit"]), self._settings_file()), (n0, s0))
        self.svc.identity_settings({"enabled": True, "consent": self.ok("identity")})      # re-consenting only the switch above makes real time effective again on its own consent (no new consent is created)
        sw = self._sw()
        self.assertEqual((sw["enabled"]["effective"], sw["realtime_enabled"]["effective"], sw["realtime_enabled"]["blocked_by"]), (True, True, []))
        self.assertEqual(sum(1 for x in self.svc.identity_audit()["audit"] if x["event"] == "identity_realtime_enabled"), 1)
        # explicitly turning off a pending person identification: the switches below are turned off too, judged by their stored intent (pending ones included), and all references are deleted. Person free phrases stay as they are
        self._age("consent", "realtime_consent")
        off = self.svc.identity_settings({"enabled": False})
        self.assertEqual({k: v["stored"] for k, v in self._sw().items()}, {"enabled": False, "realtime_enabled": False, "collect_enabled": False,
                                                                          "collected_realtime_enabled": False, "person_phrases_enabled": True,
                                                                          "face_unblur_others": False, "face_unblur_general": False,
                                                                          "face_unblur_out_general": False, "face_unblur_out_identity": False})
        self.assertEqual((off["persons_removed"], self.st.persons(), off.get("cleanup_incomplete")), (2, [], None))
        last = [(x["event"], x.get("reason")) for x in self.svc.identity_audit()["audit"][:2]]
        self.assertEqual(last, [("identity_disabled", "declined_after_terms_change"), ("identity_realtime_disabled", "identity_disabled")])

    def test_settings_revision_and_typed_confirmation_in_either_language(self):
        r0 = self.svc.identity_status()["identity"]["settings_revision"]
        self._on("identity")
        r1 = self.svc.identity_status()["identity"]["settings_revision"]
        self.assertTrue(r0 == "initial" and r1 != r0)
        s0, n0 = self._settings_file(), len(self.svc.identity_audit()["audit"])
        with self.assertRaises(ServiceError) as cm:                              # changed elsewhere after it was read — nothing is changed
            self.svc.identity_settings({"retention_days": 3, "expected_settings_revision": r0})
        self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.details["settings_revision"]), ("settings_conflict", 409, r1))
        self.assertEqual((self._settings_file(), len(self.svc.identity_audit()["audit"])), (s0, n0))
        for bad in (5, "", "x" * 65):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_settings({"retention_days": 3, "expected_settings_revision": bad})
            self.assertEqual(cm.exception.code, "bad_request")
        out = self.svc.identity_settings({"retention_days": 3, "expected_settings_revision": r1})["identity"]
        self.assertEqual((out["retention_days"], out["settings_revision"] != r1), (3, True))
        # typed confirmation: 'I agree' in Korean on the Korean screen · 'I agree' on the English screen — the server accepts both (only leading/trailing spaces ignored, case kept)
        self.assertEqual(self.svc.identity_terms()["terms"]["typed_confirms"], {"ko": KO["IdentitySwitchesNoGpu.test_settings_revision_and_typed_confirmation_in_either_language.1"], "en": "I agree"})
        for typed in ("i agree", "I Agree", KO["IdentitySwitchesNoGpu.test_settings_revision_and_typed_confirmation_in_either_language.2"], "agree", ["I agree"]):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_settings({"collect_enabled": True, "consent": self.ok("collect", typed=typed)})
            self.assertEqual((cm.exception.code, cm.exception.details["typed"]), ("consent_required", KO["IdentitySwitchesNoGpu.test_settings_revision_and_typed_confirmation_in_either_language.3"]))
        self.assertIn(KO["IdentitySwitchesNoGpu.test_settings_revision_and_typed_confirmation_in_either_language.4"], cm.exception.message)
        tok = i18n.use("en")
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_settings({"collect_enabled": True, "consent": self.ok("collect", typed="i agree")})
            self.assertEqual(cm.exception.details["typed"], "I agree")
            self.assertIn("typed: 'I agree'", cm.exception.msg.text())
            self.assertTrue(cm.exception.msg.text().startswith("Turning this on requires agreement to the Terms"))
        finally:
            i18n.reset(tok)
        self.assertTrue(self.svc.identity_settings({"collect_enabled": True, "consent": self.ok("collect", typed=" I agree ")})["identity"]["collect_enabled"])
        self.svc.identity_settings({"collect_enabled": False})
        self.assertTrue(self.svc.identity_settings({"collect_enabled": True, "consent": self.ok("collect", typed=KO["IdentitySwitchesNoGpu.test_settings_revision_and_typed_confirmation_in_either_language.5"])})["identity"]["collect_enabled"])

    def _ready_collection(self):
        """Create one collection that is only waiting for approval, directly in the folder (no search or download)"""
        cid = "col_" + "ab" * 6
        d = self.root / "identity" / "collections" / cid
        d.mkdir(parents=True)
        np.save(d / "c001_f0.npy", np.ones(4, np.float32))
        (d / "c001_f0.jpg").write_bytes(b"jpg")
        (d / "c001.jpg").write_bytes(b"jpg")
        cand = {"candidate_id": "c001", "provider": "commons", "title": "t", "page_url": "https://example.org/p", "image_url": "https://example.org/a.jpg",
                "source_host": "example.org", "license": None, "creator": None, "width": 200, "height": 200, "thumb_size": [200, 200], "image_sha256": "1" * 64,
                "faces": [{"face_index": 0, "bbox": [0, 0, 10, 10], "px": 80, "score": 0.9, "usable": True}]}
        (d / "meta.json").write_text(json.dumps({"collection_id": cid, "query": KO["IdentitySwitchesNoGpu._ready_collection.1"], "providers": ["commons"], "state": "ready", "created_at": "2026-10-23T00:00:00Z",
                                                 "expires_at": "2099-01-01T00:00:00Z", "progress": {}, "candidates": [cand]}), encoding="utf-8")
        return cid

    def test_confirming_a_collection_and_turning_collection_off_do_not_interleave(self):
        import threading
        self._on("identity", "collect")
        pick = {"select": [{"candidate_id": "c001"}], "label": KO["IdentitySwitchesNoGpu.test_confirming_a_collection_and_turning_collection_off_do_not_interleave.1"]}
        # 1) turn-off first: the late approval is refused and no reference is created
        self.svc.identity_settings({"collect_enabled": False})
        cid = self._ready_collection()
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_collection_confirm(cid, pick)
        self.assertEqual((cm.exception.code, self.st.persons()), ("policy_collect_disabled", []))
        shutil.rmtree(self.root / "identity" / "collections" / cid)
        # 2) approval first (the turn-off arrives during registration): the turn-off waits until the approval finishes, then deletes that collected reference too
        self._on("collect")
        cid = self._ready_collection()
        entered, go, res = threading.Event(), threading.Event(), {}
        real = self.st.enroll

        def slow(*a, **kw):
            entered.set()
            go.wait(10)
            return real(*a, **kw)
        self.st.enroll = slow
        try:
            t1 = threading.Thread(target=lambda: res.update(c=self.svc.identity_collection_confirm(cid, pick)))
            t1.start()
            self.assertTrue(entered.wait(10))
            t2 = threading.Thread(target=lambda: res.update(off=self.svc.identity_settings({"collect_enabled": False})))
            t2.start()
            time.sleep(0.3)
            self.assertTrue(t2.is_alive())                                       # the same lock — the turn-off waits until the approval finishes
            go.set()
            t1.join(10)
            t2.join(10)
        finally:
            go.set()
            self.st.enroll = real
        self.assertEqual((res["c"][0]["selected"], res["off"]["collected_removed"]["collected_persons_removed"], self.st.persons()), (1, 1, []))
        evs = [x["event"] for x in self.svc.identity_audit()["audit"]][::-1]
        self.assertLess(evs.index("collection_confirmed"), max(i for i, e in enumerate(evs) if e == "identity_collect_disabled"))

    def test_collection_worker_writes_nothing_after_collection_is_turned_off(self):
        import threading
        from tasks import identity_collect as col
        self._on("identity", "collect")

        class Eng:
            def detect(self, img, sides=(1280,), score_min=0.6):
                return [{"bbox": [60, 40, 140, 130], "score": 0.95, "px": 80, "clipped": False, "row": [1.0, 0.0, 0.0, 0.0]}]
            def embed(self, img, row):
                return np.asarray(row, np.float32)
            def aligned(self, img, row):
                return np.zeros((112, 112, 3), np.uint8)
        self.st._engine = Eng()
        hold, held = threading.Event(), threading.Event()

        def fetch(url):
            if url.endswith("/2.jpg"):
                held.set()
                hold.wait(10)
            return url.encode()
        old = (col.SEARCHERS, col._fetch, col._decode)
        col.SEARCHERS = {**col.SEARCHERS, "commons": lambda q, n: [{"provider": "commons", "image_url": f"https://example.org/{k}.jpg", "thumb_url": f"https://example.org/{k}.jpg",
                                                                    "page_url": None, "title": f"photo {k}", "license": None, "creator": None} for k in (1, 2, 3)]}
        col._fetch, col._decode = fetch, (lambda data: np.full((200, 200, 3), 1, np.uint8))
        try:
            out, _ = self.svc.identity_collection_start({"query": KO["IdentitySwitchesNoGpu.test_collection_worker_writes_nothing_after_collection_is_turned_off.1"], "providers": ["commons"]})
            cid = out["collection"]["collection_id"]
            self.assertTrue(held.wait(10))
            off = self.svc.identity_settings({"collect_enabled": False})        # turned off in the middle of downloading
            self.assertEqual((off["collected_removed"]["collections_removed"], off.get("cleanup_incomplete")), (1, None))
            hold.set()
            self.svc.collector.running[cid].join(10)
            self.assertFalse(self.svc.collector.running[cid].is_alive())
            self.assertFalse((self.root / "identity" / "collections" / cid).exists())     # a late write does not bring back the deleted folder
            evs = [x["event"] for x in self.svc.identity_audit()["audit"]]
            self.assertTrue("collection_discarded" in evs and "collection_finished" not in evs, evs)
            self.assertEqual(self.svc.collector.stopped, set())
        finally:
            hold.set()
            col.SEARCHERS, col._fetch, col._decode = old

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentitySwitchesNoGpu.test_a_failed_deletion_is_reported_and_blocks_turning_the_feature_back_on.1"])
    def test_a_failed_deletion_is_reported_and_blocks_turning_the_feature_back_on(self):
        self._on("identity")
        pid = self._add("A")
        pd = self.root / "identity" / "persons" / pid
        os.chmod(pd, 0o500)                                                      # so the files in this person's folder cannot be deleted
        try:
            off = self.svc.identity_settings({"enabled": False})
            self.assertEqual((off["persons_removed"], off["cleanup_incomplete"]), (0, {"persons": 1}))   # it does not claim 'deleted'
            self.assertEqual(self.svc.identity_status()["identity"]["cleanup_incomplete"], {"persons": 1})
            self.assertIn("cleanup_incomplete", [x["event"] for x in self.svc.identity_audit()["audit"]])
            self.assertEqual(self.svc._resolve_identity(pid)["error"][0], "policy_identity_disabled")   # not used even though it remains
            s0 = self._settings_file()
            with self.assertRaises(ServiceError) as cm:                          # it does not turn on again while leftovers remain (so data meant for deletion does not come back)
                self.svc.identity_settings({"enabled": True, "consent": self.ok("identity")})
            self.assertEqual((cm.exception.code, cm.exception.details["cleanup_incomplete"], self._settings_file()), ("cleanup_incomplete", {"persons": 1}, s0))
        finally:
            os.chmod(pd, 0o700)
        self.assertTrue(self.svc.identity_settings({"enabled": True, "consent": self.ok("identity")})["identity"]["enabled"])   # once deletion is possible, it deletes and turns on
        self.assertEqual((self.st.persons(), self.svc.identity_status()["identity"]["cleanup_incomplete"]), ([], None))
        # also when deleting one person: if even the index (meta) cannot be deleted, 'nothing was deleted' (it stays in use) — no 'deleted' audit entry is written
        pid = self._add("B")
        pd = self.root / "identity" / "persons" / pid
        os.chmod(pd, 0o500)
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_remove_person(pid)
            self.assertEqual((cm.exception.code, cm.exception.status, self.st.person(pid) is not None), ("person_remove_failed", 500, True))
            evs = [x["event"] for x in self.svc.identity_audit()["audit"][:2]]
            self.assertEqual(evs[0], "person_remove_failed")
        finally:
            os.chmod(pd, 0o700)
        self.assertEqual(self.svc.identity_remove_person(pid)["removed"], pid)
        # removed from the index but the folder could not be fully deleted: cleanup_incomplete · runs looking for that person stop (even on error) · the cleanup deletes the leftovers later and records it
        pid = self._add("D")
        pd = self.root / "identity" / "persons" / pid
        (pd / "sub").mkdir()
        (pd / "sub" / "x").write_bytes(b"x")
        os.chmod(pd / "sub", 0o500)
        stopped = []
        self.svc._cancel_locked = lambda run, reason: stopped.append((run["run_id"], reason)) or True
        self.svc.store.put_run({"run_id": "run_d1", "state": "running"})
        self.svc._id_runs["run_d1"] = {"person_id": pid, "live": True, "collected": False}
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_remove_person(pid)
            self.assertEqual((cm.exception.code, self.st.person(pid), stopped), ("cleanup_incomplete", None, [("run_d1", "identity_person_removed")]))
            self.assertEqual(cm.exception.details["runs_stopping"], ["run_d1"])                         # also carried in the error response
            self.assertEqual(self.svc.identity_status()["identity"]["cleanup_incomplete"], {"persons": 1})   # a leftover without meta
        finally:
            os.chmod(pd / "sub", 0o700)
        self.svc._identity_purge(force=True)
        self.assertEqual((pd.exists(), self.svc.identity_status()["identity"]["cleanup_incomplete"]), (False, None))
        done = next(x for x in self.svc.identity_audit()["audit"] if x["event"] == "cleanup_completed")
        self.assertEqual(done.get("persons"), 1)
        # if collected references cannot be deleted when collection is turned off: the leftovers are reported, remaining collected references are not used, and the cleanup deletes them later
        self._on("collect")
        c = self._add("C")
        self._add(person_id=c, origin="collected")
        pd = self.root / "identity" / "persons" / c
        os.chmod(pd, 0o500)
        try:
            off = self.svc.identity_settings({"collect_enabled": False})
            self.assertEqual((off["collected_removed"]["collected_references_removed"], off["cleanup_incomplete"]), (0, {"collected_references": 1}))
            got = self.svc._resolve_identity(c)
            self.assertEqual((len(got["references"]), got["collected_excluded"], got["excluded_by"]), (1, 1, "collect_enabled"))
        finally:
            os.chmod(pd, 0o700)
        self.svc._identity_purge(force=True)
        self.assertEqual((self.svc.identity_status()["identity"]["cleanup_incomplete"], [r["origin"] for r in self.st.person(c)["references"]]), (None, ["user"]))

    def test_identity_runs_stop_when_their_feature_or_person_goes(self):
        # even if the settings request ends in an error (version conflict), runs using a feature that is no longer in effect stop, and the error response carries those runs
        halted = []
        self.svc._cancel_locked = lambda run, reason: halted.append(run["run_id"]) or True
        self.svc.store.put_run({"run_id": "run_z", "state": "running"})
        self.svc._id_runs["run_z"] = {"person_id": "person_z", "live": True, "collected": False}
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_settings({"retention_days": 8, "expected_settings_revision": "stale"})
        self.assertEqual((cm.exception.code, cm.exception.details.get("runs_stopping"), "settings_revision" in cm.exception.details, halted),
                         ("settings_conflict", ["run_z"], True, ["run_z"]))
        self.svc._id_runs.pop("run_z")
        stopped = []
        self.svc._cancel_locked = lambda run, reason: stopped.append((run["run_id"], reason)) or True
        for rid, live, coll in (("run_a", False, False), ("run_b", True, False), ("run_c", False, True), ("run_d", True, True)):
            self.svc.store.put_run({"run_id": rid, "state": "running"})
            self.svc._id_runs[rid] = {"person_id": "person_" + rid[-1], "live": live, "collected": coll}

        def stop(**kw):
            stopped.clear()
            return sorted(self.svc._stop_identity_runs(**kw))
        self.assertEqual(stop(turned_off=["realtime_enabled"]), ["run_b", "run_d"])
        self.assertEqual(stop(turned_off=["collect_enabled"]), ["run_c", "run_d"])
        self.assertEqual(stop(turned_off=["collected_realtime_enabled"]), ["run_d"])
        self.assertEqual(stop(turned_off=["person_phrases_enabled"]), [])
        self.assertEqual(stop(turned_off=["enabled"]), ["run_a", "run_b", "run_c", "run_d"])
        self.assertEqual((stop(person_ids=["person_c"]), stopped), (["run_c"], [("run_c", "identity_person_removed")]))
        # in a settings request: turning real time off counts the switch below (collected-reference real time) as off too — runs_stopping in the response
        self._on("identity", "realtime", "collect", "collected_realtime")
        stopped.clear()
        out = self.svc.identity_settings({"realtime_enabled": False})
        self.assertEqual((sorted(out["runs_stopping"]), stopped[0][1]), (["run_b", "run_d"], "identity_settings_changed"))
        # runs stop even when an error occurs after saving: a turn-off whose audit write fails
        stopped.clear()
        real = self.st.audit

        def broken(event, **kw):
            if event.endswith("_disabled"):
                raise OSError("disk full")
            return real(event, **kw)
        self.st.audit = broken
        try:
            with self.assertRaises(OSError):
                self.svc.identity_settings({"collect_enabled": False})
        finally:
            self.st.audit = real
        self.assertEqual(sorted(r for r, _ in stopped), ["run_b", "run_c", "run_d"])   # every run using real time or collection that is no longer in effect (the cancel is fake, so already stopped ones are called again)


class IdentityCollectionGuardsNoGpu(IdentitySwitchesNoGpu):
    """Person identification switches: a collection turned off stops at every step, switches turned off together count once, a confirmed collection closes once — the same temp-folder setup (switches are turned on only in the temp folder)."""

    test_pending_switches_keep_intent_until_explicitly_turned_off = None
    test_settings_revision_and_typed_confirmation_in_either_language = None
    test_confirming_a_collection_and_turning_collection_off_do_not_interleave = None
    test_collection_worker_writes_nothing_after_collection_is_turned_off = None
    test_a_failed_deletion_is_reported_and_blocks_turning_the_feature_back_on = None
    test_identity_runs_stop_when_their_feature_or_person_goes = None

    def _fakes(self, col, searchers, fetch):
        class Eng:
            def detect(self, img, sides=(1280,), score_min=0.6):
                return [{"bbox": [60, 40, 140, 130], "score": 0.95, "px": 80, "clipped": False, "row": [1.0, 0.0, 0.0, 0.0]}]
            def embed(self, img, row):
                return np.asarray(row, np.float32)
            def aligned(self, img, row):
                return np.zeros((112, 112, 3), np.uint8)
        self.st._engine = Eng()
        old = (col.SEARCHERS, col._fetch, col._decode)
        col.SEARCHERS = {**col.SEARCHERS, **searchers}
        col._fetch, col._decode = fetch, (lambda data: np.full((200, 200, 3), 1, np.uint8))
        return old

    def test_a_collection_does_not_start_when_turned_off_between_the_checks(self):
        """Starting a collection re-checks the switch inside the lock — if it was turned off between the earlier check and the lock, it does not start"""
        from tasks import identity_collect as col
        self._on("identity", "collect")
        real = col.providers

        def flip():
            self.svc.identity_settings({"collect_enabled": False})          # turned off during the start (outside the lock)
            return real()
        col.providers = flip
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_collection_start({"query": KO["IdentityCollectionGuardsNoGpu.test_a_collection_does_not_start_when_turned_off_between_the_checks.1"], "providers": ["commons"]})
        finally:
            col.providers = real
        self.assertEqual(cm.exception.code, "policy_collect_disabled")
        cd = self.root / "identity" / "collections"
        self.assertEqual([p for p in cd.iterdir() if p.is_dir()] if cd.is_dir() else [], [])
        self.assertNotIn("collection_started", [x["event"] for x in self.svc.identity_audit()["audit"]])

    def test_a_turned_off_collection_sends_no_more_searches_or_downloads(self):
        """After turning it off, no query is sent to the remaining search providers and queued downloads do not start (only those in progress finish)"""
        import threading
        from tasks import identity_collect as col
        self._on("identity", "collect")
        hold, held, asked, fetched = threading.Event(), threading.Event(), [], []

        def slow_commons(q, n):
            asked.append("commons")
            held.set()
            hold.wait(10)
            return []
        old = self._fakes(col, {"commons": slow_commons, "openverse": lambda q, n: asked.append("openverse") or []}, lambda url: fetched.append(url) or url.encode())
        try:
            out, _ = self.svc.identity_collection_start({"query": KO["IdentityCollectionGuardsNoGpu.test_a_turned_off_collection_sends_no_more_searches_or_downloads.1"], "providers": ["commons", "openverse"]})
            cid = out["collection"]["collection_id"]
            self.assertTrue(held.wait(10))
            self.svc.identity_settings({"collect_enabled": False})          # turned off while querying the first search provider
            hold.set()
            self.svc.collector.running[cid].join(10)
            self.assertEqual((asked, fetched), (["commons"], []))           # the next search provider (openverse) was not queried
        finally:
            hold.set()
            col.SEARCHERS, col._fetch, col._decode = old
        # download stage: four in progress (blocked) · two queued → turn off and release: only the four in progress finish and the two queued are not downloaded
        self._on("collect")
        hold2, calls, lock = threading.Event(), [], threading.Lock()

        def fetch(url):
            with lock:
                calls.append(url)
            hold2.wait(10)
            return url.encode()
        rows = [{"provider": "commons", "image_url": f"https://example.org/{k}.jpg", "thumb_url": f"https://example.org/{k}.jpg", "page_url": None,
                 "title": f"photo {k}", "license": None, "creator": None} for k in range(6)]
        old = self._fakes(col, {"commons": lambda q, n: rows}, fetch)
        try:
            out, _ = self.svc.identity_collection_start({"query": KO["IdentityCollectionGuardsNoGpu.test_a_turned_off_collection_sends_no_more_searches_or_downloads.2"], "providers": ["commons"]})
            cid = out["collection"]["collection_id"]
            for _ in range(200):
                if len(calls) >= col.FETCH_WORKERS:
                    break
                time.sleep(0.02)
            self.assertEqual(len(calls), col.FETCH_WORKERS)
            self.svc.identity_settings({"collect_enabled": False})
            hold2.set()
            self.svc.collector.running[cid].join(10)
            self.assertEqual(len(calls), col.FETCH_WORKERS)
            self.assertFalse((self.root / "identity" / "collections" / cid).exists())
        finally:
            hold2.set()
            col.SEARCHERS, col._fetch, col._decode = old

    def test_turning_several_switches_off_in_one_request_counts_each_once(self):
        """Turning off person identification, real time and collection in one request, as the app does: the deletion counts of an earlier switch do not leak into a later switch's audit entry or response"""
        self._on("identity", "realtime", "collect")
        self._add("A")
        cid = "col_" + "cd" * 6
        d = self.root / "identity" / "collections" / cid
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({"collection_id": cid, "query": "q", "providers": [], "state": "ready", "created_at": "2026-10-23T00:00:00Z",
                                                 "expires_at": "2099-01-01T00:00:00Z", "progress": {}, "candidates": []}), encoding="utf-8")
        n0 = len(self.svc.identity_audit()["audit"])
        out = self.svc.identity_settings({"enabled": False, "realtime_enabled": False, "collect_enabled": False})
        new = [(x["event"], x.get("persons_removed"), x.get("reason")) for x in self.svc.identity_audit()["audit"][:len(self.svc.identity_audit()["audit"]) - n0]][::-1]
        self.assertEqual([e for e in new if e[0].endswith("_disabled")],
                         [("identity_realtime_disabled", None, "identity_disabled"), ("identity_collect_disabled", None, "identity_disabled"), ("identity_disabled", 1, None)])
        self.assertEqual((out["persons_removed"], out["collected_removed"]["collections_removed"]), (1, 1))

    def test_confirmed_collection_cannot_be_confirmed_again_and_fragments_are_cleaned(self):
        """A confirmed collection deletes its meta first — even if the folder cannot be fully deleted, it cannot be confirmed again. Leftovers without meta are reported and deleted even while collection is on"""
        self._on("identity", "collect")
        cid = self._ready_collection()
        d = self.root / "identity" / "collections" / cid
        (d / "sub").mkdir()
        (d / "sub" / "x").write_bytes(b"x")
        os.chmod(d / "sub", 0o500)                                       # so the folder cannot be fully deleted
        try:
            done, _ = self.svc.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityCollectionGuardsNoGpu.test_confirmed_collection_cannot_be_confirmed_again_and_fragments_are_cleaned.1"]})
            self.assertTrue(done["collection_removed"])                    # the meta was deleted — gone as a collection
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityCollectionGuardsNoGpu.test_confirmed_collection_cannot_be_confirmed_again_and_fragments_are_cleaned.2"]})
            self.assertEqual(cm.exception.code, "collection_not_found")
            self.assertEqual((len(self.st.persons()), self.svc.identity_status()["identity"]["cleanup_incomplete"]), (1, {"collections": 1}))
        finally:
            os.chmod(d / "sub", 0o700)
        self.svc.collector.expire()
        self.assertEqual((d.exists(), self.svc.identity_status()["identity"]["cleanup_incomplete"]), (False, None))
        self.assertIn("collection_fragment_removed", [x["event"] for x in self.svc.identity_audit()["audit"]])

    def test_plan_facts_carry_the_exclusion_cause(self):
        """The exclusion count in a photo plan carries its cause — old plans (no cause field) are read as they are"""
        for ident, want in (({"collected_excluded": 2, "excluded_by": "collect_enabled"}, {"excluded_references": 2, "excluded_by": "collect_enabled"}),
                            ({"collected_excluded": 1, "excluded_by": "collected_realtime_enabled"}, {"excluded_references": 1, "excluded_by": "collected_realtime_enabled"}),
                            ({"collected_excluded": 0, "excluded_by": None}, {"excluded_references": 0}), (None, {"excluded_references": 0}),
                            ({"collected_excluded": 3, "excluded_by": "nonsense"}, {"excluded_references": 3})):
            side = {}
            planner._keep_sentences({"readiness": {"state": "ready", "reasons": []}}, side, ident)
            self.assertEqual(side["facts"], want)
        self.svc.store.put_plan_side("plan_x", 1, {"messages": {}, "facts": {"excluded_references": 2, "excluded_by": "collect_enabled"}})
        self.svc.store.put_plan_side("plan_y", 1, {"messages": {}, "facts": {"excluded_references": 2}})
        self.assertEqual(self.svc._plan_facts("plan_x", 1), {"plan_id": "plan_x", "plan_revision": 1, "excluded_references": 2, "excluded_by": "collect_enabled"})
        self.assertEqual(self.svc._plan_facts("plan_y", 1), {"plan_id": "plan_y", "plan_revision": 1, "excluded_references": 2})


class IdentityReferenceCleanupNoGpu(IdentitySwitchesNoGpu):
    """Person identification references: runs that used deleted references stop, searchers check the switch on every request, unreadable or unremovable entries are reported — the same temp-folder setup (switches are turned on only in the temp folder)."""

    test_pending_switches_keep_intent_until_explicitly_turned_off = None
    test_settings_revision_and_typed_confirmation_in_either_language = None
    test_confirming_a_collection_and_turning_collection_off_do_not_interleave = None
    test_collection_worker_writes_nothing_after_collection_is_turned_off = None
    test_a_failed_deletion_is_reported_and_blocks_turning_the_feature_back_on = None
    test_identity_runs_stop_when_their_feature_or_person_goes = None

    def test_runs_that_used_deleted_references_stop_even_if_turned_back_on_meanwhile(self):
        """Stopping runs at the end of a settings request combines what this request turned off and what is no longer in effect — runs stop even if another request turned it back on in between"""
        self._on("identity", "collect")
        stopped = []
        self.svc._cancel_locked = lambda run, reason: stopped.append(run["run_id"]) or True
        self.svc.store.put_run({"run_id": "run_col", "state": "running"})
        self.svc._id_runs["run_col"] = {"person_id": "person_x", "live": False, "collected": True}
        self.svc._identity_off_now = lambda: []                          # assume another request turned collection back on in between
        out = self.svc.identity_settings({"collect_enabled": False})
        self.assertEqual((stopped, out.get("runs_stopping")), (["run_col"], ["run_col"]))

    def test_each_request_inside_a_searcher_checks_the_switch(self):
        """A stop check for every request inside a search provider — when one provider calls twice and it is turned off after the first request, the second is not sent"""
        import requests
        from tasks import identity_collect as col
        self._on("identity", "collect")
        sent = []

        class Resp:
            status_code = 200
            def json(self):
                return {}

        def fake_get(url, params=None, headers=None, timeout=None):
            sent.append(url)
            if len(sent) == 1:
                self.svc.identity_settings({"collect_enabled": False})  # the user turns it off while the first request is being received
            return Resp()

        def two_requests(q, n):
            col._get_json("https://example.org/first", {"q": q})
            col._get_json("https://example.org/second", {"q": q})
            return []
        old = (col.SEARCHERS, requests.get)
        col.SEARCHERS = {**col.SEARCHERS, "commons": two_requests}
        requests.get = fake_get
        try:
            out, _ = self.svc.identity_collection_start({"query": KO["IdentityReferenceCleanupNoGpu.test_each_request_inside_a_searcher_checks_the_switch.1"], "providers": ["commons"]})
            self.svc.collector.running[out["collection"]["collection_id"]].join(10)
        finally:
            col.SEARCHERS, requests.get = old
        self.assertEqual(sent, ["https://example.org/first"])

    def test_a_person_whose_list_entry_is_unreadable_is_reported_and_cleaned(self):
        """A person folder whose index (meta) is broken or unreadable — it is not in the index, so retention would not delete it either; it is counted as a leftover and the cleanup deletes it"""
        self._on("identity")
        pid = self._add("A")
        meta = self.root / "identity" / "persons" / pid / "meta.json"
        meta.write_text("{broken", encoding="utf-8")
        self.assertEqual((self.st.persons(), self.st._leftovers()), ([], {"persons": 1}))
        self.svc._identity_purge(force=True)
        self.assertEqual((meta.parent.exists(), self.st._leftovers()), (False, {}))
        done = next(x for x in self.svc.identity_audit()["audit"] if x["event"] == "cleanup_completed")
        self.assertEqual(done.get("persons"), 1)
        if not (hasattr(os, "geteuid") and os.geteuid() == 0):          # an unreadable index (permission 000)
            pid = self._add("B")
            meta = self.root / "identity" / "persons" / pid / "meta.json"
            os.chmod(meta, 0o000)
            try:
                self.assertEqual(self.st._leftovers(), {"persons": 1})
                self.svc._identity_purge(force=True)
                self.assertFalse(meta.parent.exists())
            finally:
                if meta.exists():
                    os.chmod(meta, 0o600)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityReferenceCleanupNoGpu.test_a_collection_that_cannot_be_removed_is_not_reported_as_discarded.1"])
    def test_a_collection_that_cannot_be_removed_is_not_reported_as_discarded(self):
        """When a discard cannot even delete the index (meta), it does not claim 'discarded' · a collection whose index could not be deleted after confirmation does not show up again for confirmation or in the list ·
        resending the discard command re-checks removal_incomplete against the current state"""
        self._on("identity", "collect")
        cid = self._ready_collection()
        d = self.root / "identity" / "collections" / cid
        os.chmod(d, 0o500)
        try:
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_collection_discard(cid)
            self.assertEqual((cm.exception.code, cm.exception.status), ("collection_discard_failed", 500))
            self.assertEqual([c["collection_id"] for c in self.svc.identity_collections()["collections"]], [cid])   # it is still there
            self.assertEqual(self.svc.identity_audit()["audit"][0]["event"], "collection_discard_failed")
            done, _ = self.svc.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityReferenceCleanupNoGpu.test_a_collection_that_cannot_be_removed_is_not_reported_as_discarded.2"]})   # the confirmation succeeds but the index cannot be deleted
            self.assertFalse(done["collection_removed"])
            self.assertEqual(self.svc.identity_collections()["collections"], [])                                     # does not show up again
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityReferenceCleanupNoGpu.test_a_collection_that_cannot_be_removed_is_not_reported_as_discarded.3"]})
            self.assertEqual((cm.exception.code, len(self.st.persons())), ("collection_not_found", 1))                # references are not duplicated
        finally:
            os.chmod(d, 0o700)
        # a discard that leaves only leftovers · resending with the same command ID
        cid2 = "col_" + "ef" * 6
        d2 = self.root / "identity" / "collections" / cid2
        d2.mkdir(parents=True)
        (d2 / "meta.json").write_text(json.dumps({"collection_id": cid2, "query": "q", "providers": [], "state": "ready", "created_at": "2026-10-23T00:00:00Z",
                                                  "expires_at": "2099-01-01T00:00:00Z", "progress": {}, "candidates": []}), encoding="utf-8")
        (d2 / "sub").mkdir()
        (d2 / "sub" / "x").write_bytes(b"x")
        os.chmod(d2 / "sub", 0o500)
        try:
            out = self.svc.identity_collection_discard(cid2, {"command_id": "cmd_discard_fragment"})
            self.assertEqual((out["discarded"], out.get("removal_incomplete")), (cid2, True))
        finally:
            os.chmod(d2 / "sub", 0o700)
        self.svc.collector.expire()                                      # the cleanup deletes the leftovers
        again = self.svc.identity_collection_discard(cid2, {"command_id": "cmd_discard_fragment"})
        self.assertEqual((again.get("replayed"), again["discarded"], again.get("removal_incomplete")), (True, cid2, None))


class IdentityStoreRobustnessNoGpu(IdentitySwitchesNoGpu):
    """Person identification store: a brief read error never deletes a person, a malformed list entry is a fragment, a confirmed collection stays closed after a restart — the same temp-folder setup (switches are turned on only in the temp folder)."""

    test_pending_switches_keep_intent_until_explicitly_turned_off = None
    test_settings_revision_and_typed_confirmation_in_either_language = None
    test_confirming_a_collection_and_turning_collection_off_do_not_interleave = None
    test_collection_worker_writes_nothing_after_collection_is_turned_off = None
    test_a_failed_deletion_is_reported_and_blocks_turning_the_feature_back_on = None
    test_identity_runs_stop_when_their_feature_or_person_goes = None

    def test_a_brief_read_error_never_deletes_a_person(self):
        """If reading the index fails briefly (out of file descriptors, etc.), it is only counted as left over and not deleted — once it can be read again, it is used as before"""
        import errno
        from unittest import mock
        self._on("identity")
        pid = self._add("A")
        meta = self.root / "identity" / "persons" / pid / "meta.json"
        real = Path.read_text

        def flaky(p, *a, **kw):
            if p == meta:
                raise OSError(errno.EMFILE, "Too many open files")
            return real(p, *a, **kw)
        with mock.patch.object(Path, "read_text", flaky):
            self.assertEqual((self.st._meta_state(pid), self.st._leftovers()), ("unknown", {"persons": 1}))
            self.st._sweep()
        self.assertTrue(meta.is_file())
        self.assertEqual((self.st._meta_state(pid), self.st.person(pid)["person_id"], self.st._leftovers()), ("ok", pid, {}))

    def test_a_list_entry_of_the_wrong_shape_is_a_fragment(self):
        """A readable index of the wrong shape ({} · [] · missing fields · a string) is a leftover not in the list — it does not break the list lookup, and the cleanup deletes it"""
        self._on("identity")
        good = self._add("A")
        for body in ("{}", "[]", '{"person_id": "x"}', '"x"', "null"):
            pid = self._add("B")
            (self.root / "identity" / "persons" / pid / "meta.json").write_text(body, encoding="utf-8")
            self.assertEqual(([m["person_id"] for m in self.st.persons()], self.st._meta_state(pid)), ([good], "garbage"), body)
            self.assertEqual(self.st._leftovers(), {"persons": 1}, body)
            self.st._sweep()
            self.assertFalse((self.root / "identity" / "persons" / pid).exists(), body)
        self.assertEqual([m["person_id"] for m in self.st.persons()], [good])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityStoreRobustnessNoGpu.test_a_confirmed_collection_stays_closed_after_a_restart.1"])
    def test_a_confirmed_collection_stays_closed_after_a_restart(self):
        """A confirmed collection whose index (meta) could not be deleted does not show up for confirmation, in the list or in thumbnails even after a server restart — it is also counted as left over"""
        self._on("identity", "collect")
        cid = self._ready_collection()
        d = self.root / "identity" / "collections" / cid
        os.chmod(d, 0o500)
        try:
            done, _ = self.svc.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityStoreRobustnessNoGpu.test_a_confirmed_collection_stays_closed_after_a_restart.2"]})
            self.assertFalse(done["collection_removed"])
            again = TaskService(root=self.root, server_instance_id="srv_test2")          # the restarted server
            self.assertEqual(again.identity_collections()["collections"], [])
            for call in (lambda: again.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityStoreRobustnessNoGpu.test_a_confirmed_collection_stays_closed_after_a_restart.3"]}),
                         lambda: again.identity_collection(cid), lambda: again.identity_collection_thumb(cid, "c001")):
                with self.assertRaises(ServiceError) as cm:
                    call()
                self.assertEqual(cm.exception.code, "collection_not_found")
            self.assertEqual((len(again.identity.persons()), again.identity_status()["identity"]["cleanup_incomplete"]), (1, {"collections": 1}))
        finally:
            os.chmod(d, 0o700)
        self.svc.identity_settings({"collect_enabled": False})                          # turning it off deletes it and removes it from the blocked list too
        self.assertEqual((d.exists(), self.st._confirmed_collections()), (False, set()))


class IdentityRetentionNoGpu(IdentitySwitchesNoGpu):
    """Checking that data past the retention period is deleted — the same temp-folder setup (switches are turned on only in the temp folder)."""

    test_pending_switches_keep_intent_until_explicitly_turned_off = None
    test_settings_revision_and_typed_confirmation_in_either_language = None
    test_confirming_a_collection_and_turning_collection_off_do_not_interleave = None
    test_collection_worker_writes_nothing_after_collection_is_turned_off = None
    test_a_failed_deletion_is_reported_and_blocks_turning_the_feature_back_on = None
    test_identity_runs_stop_when_their_feature_or_person_goes = None

    OLD = "2026-01-01T00:00:00Z"                                          # a time well past the retention period (default 7 days)

    def _runs(self, **runs):
        (self.root / "identity").mkdir(parents=True, exist_ok=True)
        (self.root / "identity" / "runs.json").write_text(json.dumps(runs), encoding="utf-8")

    def _listed(self):
        return set(json.loads((self.root / "identity" / "runs.json").read_text(encoding="utf-8")))

    def _events(self, name):
        return [x for x in self.svc.identity_audit()["audit"] if x["event"] == name]

    def _left(self):
        return self.svc.identity_status()["identity"]["retention_incomplete"]

    def _trash(self, rid):
        return self.svc.store.run_dir(rid).with_name(".purge_" + rid)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_an_expired_run_result_is_removed_only_when_it_is_really_gone.1"])
    def test_an_expired_run_result_is_removed_only_when_it_is_really_gone(self):
        """A run result left over from a failed deletion stays in the list, is reported via status and the audit log, and is deleted again · running runs are waited for · a broken list does not lead to deleting outside the runs folder ·
        a run left over from deletion stays renamed, so it does not show up in lookups or the list · if anything is left, a status lookup 30 seconds later cleans up again"""
        put = self.svc.store.put_run
        put({"run_id": "run_stuck", "state": "succeeded"})
        put({"run_id": "run_live", "state": "running"})
        put({"run_id": "run_gone", "state": "succeeded"})
        ev = self.svc.store.run_dir("run_stuck") / "evidence"
        ev.mkdir()
        (ev / "e1.jpg").write_bytes(b"jpg")
        outside = self.root / "escape"
        outside.mkdir()
        (outside / "keep.txt").write_text("x", encoding="utf-8")
        self._runs(run_stuck=self.OLD, run_live=self.OLD, run_gone=self.OLD, **{"..": self.OLD, "run_new": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        os.chmod(ev, 0o500)
        trash = self._trash("run_stuck")
        try:
            self.assertIsNone(self.svc._remove_identity_run("run_live"))
            self.svc._identity_purge(force=True)
            self.assertEqual(self._listed(), {"run_stuck", "run_live", "run_new"})       # the leftover one · the running one · the one still within the period
            self.assertEqual((self.svc.store.run_dir("run_stuck").exists(), (trash / "evidence" / "e1.jpg").exists(), self.svc.store.get_run("run_stuck")),
                             (False, True, None))                                        # a run left over from deletion stays renamed
            self.assertNotIn("run_stuck", [r["run_id"] for r in self.svc.store.list_runs()])
            self.assertEqual((self.svc.store.run_dir("run_gone").exists(), (outside / "keep.txt").exists()), (False, True))
            self.assertEqual(self._left(), {"runs": 1})                                 # a running run is not counted as left over
            self.assertEqual([x.get("runs") for x in self._events("retention_incomplete")], [["run_stuck"]])
            done = self._events("retention_purged")[0]
            self.assertEqual((done.get("runs"), done.get("unlisted")), (["run_gone"], 1))       # those removed only from the list are kept separate and only counted
            self.svc._identity_purge(force=True)                                        # failing again does not add the same line again
            self.assertEqual((len(self._events("retention_incomplete")), self._left()), (1, {"runs": 1}))
        finally:
            if (trash / "evidence").exists():
                os.chmod(trash / "evidence", 0o700)
        self.assertEqual(self._left(), {"runs": 1})                                     # less than 30 seconds since the previous cleanup — not checked again yet
        self.svc._id_purged = time.time() - 31                                          # if anything is left, a status lookup 30 seconds later cleans up again
        self.assertIsNone(self._left())
        self.assertEqual((self._listed(), trash.exists()), ({"run_live", "run_new"}, False))
        self.assertEqual(self._events("retention_purged")[0]["runs"], ["run_stuck"])
        put({"run_id": "run_live", "state": "succeeded"})                               # deleted in the cleanup after it finishes
        self.svc._id_purged = time.time() - 31                                          # with nothing left, 30 seconds is not enough to check again (10 minutes)
        self.assertIsNone(self._left())
        self.assertEqual(self._listed(), {"run_live", "run_new"})
        self.svc._identity_purge(force=True)
        self.assertEqual((self._listed(), self.svc.store.run_dir("run_live").exists()), ({"run_new"}, False))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_a_run_that_cannot_be_moved_aside_is_left_whole.1"])
    def test_a_run_that_cannot_be_moved_aside_is_left_whole(self):
        """If renaming fails (the runs folder location is not writable), nothing is deleted — no half-deleted run is produced, and it is reported as left over"""
        self.svc.store.put_run({"run_id": "run_a", "state": "succeeded"})
        ev = self.svc.store.run_dir("run_a") / "evidence"
        ev.mkdir()
        (ev / "run_a.e1.jpg").write_bytes(b"jpg")
        self._runs(run_a=self.OLD)
        runs = self.svc.store.run_dir("run_a").parent
        os.chmod(runs, 0o500)
        try:
            self.assertIs(self.svc._remove_identity_run("run_a"), False)
            self.svc._identity_purge(force=True)
            self.assertEqual((self.svc.store.get_run("run_a")["run_id"], (ev / "run_a.e1.jpg").exists(), self._listed(), self.st._retention_left()),
                             ("run_a", True, {"run_a"}, {"runs": 1}))
        finally:
            os.chmod(runs, 0o700)

    def test_evidence_without_its_run_record_is_not_served(self):
        """Evidence pictures without a run record (run.json) are not served — it cannot be known whether it was an identification run, so the original is not given · names being deleted are not in the run list"""
        d = self.svc.store.run_dir("run_x") / "evidence"
        d.mkdir(parents=True)
        (d / "run_x.e1.jpg").write_bytes(b"ORIGINAL")
        for fs in (None, "identity", "strict"):
            with self.assertRaises(ServiceError) as cm:
                self.svc.evidence_get("run_x.e1", face_safe=fs)
            self.assertEqual((cm.exception.code, cm.exception.status), ("evidence_not_found", 404), fs)
        trash = self._trash("run_y")
        trash.mkdir(parents=True)
        (trash / "run.json").write_text(json.dumps({"run_id": "run_y", "state": "succeeded"}), encoding="utf-8")
        self.assertNotIn("run_y", [r["run_id"] for r in self.svc.store.list_runs()])

    def test_a_broken_retention_period_counts_as_the_default(self):
        """If the retention period in the settings file is broken (a string · empty · out of range · a boolean · a list), the default period is used — it neither deletes all results at once nor stops the cleanup"""
        fresh = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400))           # one day ago — within the default 7 days
        for bad in ("30", None, 0, 9999, True, [7]):
            (self.root / "identity").mkdir(parents=True, exist_ok=True)
            (self.root / "identity" / "settings.json").write_text(json.dumps({"retention_days": bad}), encoding="utf-8")
            for rid in ("run_old", "run_fresh"):
                self.svc.store.put_run({"run_id": rid, "state": "succeeded"})
            self._runs(run_old=self.OLD, run_fresh=fresh)
            self.assertEqual(self.st.settings()["retention_days"], self.idn.RETENTION_DEFAULT, bad)
            self.svc._identity_purge(force=True)
            self.assertEqual((self._listed(), self.svc.store.run_dir("run_fresh").exists(), self.svc.store.run_dir("run_old").exists()),
                             ({"run_fresh"}, True, False), bad)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_a_clean_up_step_that_breaks_is_reported_and_does_not_stop_the_others.1"])
    def test_a_clean_up_step_that_breaks_is_reported_and_does_not_stop_the_others(self):
        """Even if one cleanup step breaks (run list of the wrong shape · person folder unreadable), the other steps run, and the broken one is reported via status and the audit log (the first time) —
        the run list is not overwritten"""
        cid = self._ready_collection()
        meta = self.root / "identity" / "collections" / cid / "meta.json"
        m = json.loads(meta.read_text(encoding="utf-8"))
        m["expires_at"] = self.OLD
        meta.write_text(json.dumps(m), encoding="utf-8")
        self.svc.store.put_run({"run_id": "run_old", "state": "succeeded"})
        p = self.root / "identity" / "runs.json"
        p.write_text("[]", encoding="utf-8")
        for _ in range(2):
            self.svc._identity_purge(force=True)
        self.assertEqual((p.read_text(encoding="utf-8"), self.svc.store.run_dir("run_old").exists(), self.st._retention_left()), ("[]", True, {"check_failed": 1}))
        self.assertFalse(meta.parent.exists())                                          # the next step (cleaning up candidates of a turned-off collection) ran as usual
        self.assertEqual([x.get("errors") for x in self._events("retention_incomplete")], [["runs:AttributeError"]])
        self._runs(run_old=self.OLD)
        pd = self.root / "identity" / "persons"
        pd.mkdir(parents=True, exist_ok=True)
        os.chmod(pd, 0o000)                                                             # the run step runs even if the person step breaks
        try:
            self.svc._identity_purge(force=True)
            self.assertEqual((self.svc.store.run_dir("run_old").exists(), self._listed(), self.st._retention_left()), (False, set(), {"check_failed": 1}))
            self.assertEqual(self._events("retention_incomplete")[0].get("errors"), ["persons:PermissionError"])
        finally:
            os.chmod(pd, 0o700)
        self.svc._identity_purge(force=True)
        self.assertEqual(self.st._retention_left(), {})

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_status_shows_what_is_left_even_when_the_audit_log_cannot_be_written.1"])
    def test_status_shows_what_is_left_even_when_the_audit_log_cannot_be_written(self):
        """Even when the audit log cannot be written, the leftover count shows in the status — the count is updated first and the log after"""
        self.svc.store.put_run({"run_id": "run_gone", "state": "succeeded"})
        self.svc.store.put_run({"run_id": "run_stuck", "state": "succeeded"})
        ev = self.svc.store.run_dir("run_stuck") / "evidence"
        ev.mkdir()
        (ev / "e1.jpg").write_bytes(b"jpg")
        self._runs(run_gone=self.OLD, run_stuck=self.OLD)
        self.st.audit("test_marker")
        log = self.root / "identity" / "audit.jsonl"
        os.chmod(ev, 0o500)
        os.chmod(log, 0o400)
        trash = self._trash("run_stuck")
        try:
            self.svc._identity_purge(force=True)
            left = self.st._retention_left()
            self.assertEqual((left.get("runs"), left.get("check_failed")), (1, 1))
        finally:
            os.chmod(log, 0o600)
            if (trash / "evidence").exists():
                os.chmod(trash / "evidence", 0o700)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_an_expired_person_that_cannot_be_unlisted_is_reported.1"])
    def test_an_expired_person_that_cannot_be_unlisted_is_reported(self):
        """If an expired person cannot even be removed from the index (it is not used), it is reported via status and the audit log and the next cleanup deletes it again — the audit entry only once"""
        self._on("identity")
        pid = self._add("A")
        pd = self.root / "identity" / "persons" / pid
        m = json.loads((pd / "meta.json").read_text(encoding="utf-8"))
        m["expires_at"] = self.OLD
        (pd / "meta.json").write_text(json.dumps(m), encoding="utf-8")
        os.chmod(pd, 0o500)
        try:
            for _ in range(3):
                self.svc._identity_purge(force=True)
            self.assertEqual((self.st.person(pid), self._left(), self.svc.identity_status()["identity"]["cleanup_incomplete"]), (None, {"persons": 1}, None))
            self.assertEqual([x.get("persons") for x in self._events("retention_incomplete")], [[pid]])
            self.assertEqual(len(self._events("person_remove_failed")), 1)
            real = self.st.audit                                                        # even if only the later line (retention_incomplete) cannot be written, person_remove_failed is not added again
            self.st._audited["persons"].clear()
            self.st.audit = lambda ev, **kw: (_ for _ in ()).throw(OSError(28, "full")) if ev == "retention_incomplete" else real(ev, **kw)
            try:
                for _ in range(2):
                    self.svc._identity_purge(force=True)
            finally:
                self.st.audit = real
            self.assertEqual(len(self._events("person_remove_failed")), 1)
            self.svc._identity_purge(force=True)                                        # a cleanup that can write again — the step error clears
        finally:
            os.chmod(pd, 0o700)
        self.assertTrue(self.st.remove_person(pid))                                    # deleted another way before the next cleanup — no longer counted as left over
        self.assertEqual((pd.exists(), self._left()), (False, None))
        self.svc._identity_purge(force=True)
        self.assertEqual((pd.exists(), self._left()), (False, None))

    def test_an_unreadable_date_does_not_stop_the_clean_up(self):
        """Even when the expiry time in a person's index or the time in a run record cannot be read, the cleanup and the status lookup do not break — that person is counted as a leftover and deleted, and that run is treated as expired and deleted"""
        self._on("identity")
        pid = self._add("A")
        meta = self.root / "identity" / "persons" / pid / "meta.json"
        m = json.loads(meta.read_text(encoding="utf-8"))
        m["expires_at"] = KO["IdentityRetentionNoGpu.test_an_unreadable_date_does_not_stop_the_clean_up.1"]
        meta.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        self.assertEqual((self.st.persons(), self.st._meta_state(pid), self.st._leftovers()), ([], "garbage", {"persons": 1}))
        for rid in ("run_old", "run_bad"):
            self.svc.store.put_run({"run_id": rid, "state": "succeeded"})
        self._runs(run_old=self.OLD, run_bad=KO["IdentityRetentionNoGpu.test_an_unreadable_date_does_not_stop_the_clean_up.2"])
        self.svc._identity_purge(force=True)
        self.assertEqual((meta.parent.exists(), self._listed(), [self.svc.store.run_dir(r).exists() for r in ("run_old", "run_bad")]), (False, set(), [False, False]))
        st = self.svc.identity_status()["identity"]                                    # the status lookup does not break either
        self.assertEqual((st["persons"], st["cleanup_incomplete"], st["retention_incomplete"]), ([], None, None))

    def test_a_list_entry_missing_reference_fields_is_a_fragment(self):
        """If a reference lacks the fields the response and the cleanup read, is not an object, or has no label, it is a leftover not in the list — the status lookup does not break, and the cleanup deletes it"""
        self._on("identity")
        good = self._add("A")
        breaks = (lambda m: m["references"][0].pop("face_px"), lambda m: m["references"].__setitem__(0, "ref_x"), lambda m: m.pop("label"),
                  lambda m: m["references"][0].__setitem__("det_score", "0.9"), lambda m: m["references"][0].pop("added_at"))
        for i, brk in enumerate(breaks):
            pid = self._add("B")
            meta = self.root / "identity" / "persons" / pid / "meta.json"
            m = json.loads(meta.read_text(encoding="utf-8"))
            brk(m)
            meta.write_text(json.dumps(m), encoding="utf-8")
            self.assertEqual(self.st._meta_state(pid), "garbage", i)
            st = self.svc.identity_status()["identity"]                                # does not break
            self.assertEqual([p["person_id"] for p in st["persons"]], [good], i)
            self.st._sweep()
            self.assertFalse(meta.parent.exists(), i)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_an_expired_collection_is_hidden_reported_and_retried.1"])
    def test_an_expired_collection_is_hidden_reported_and_retried(self):
        """An expired collection that cannot be discarded still does not show up in the list, lookups, thumbnails or confirmation; it is reported through retention_incomplete.collections in the status,
        and the audit entry (collection_discard_failed) is written only on the first failure — if anything is left, it is discarded again 30 seconds later"""
        self._on("identity", "collect")
        cid = self._ready_collection()
        d = self.root / "identity" / "collections" / cid
        m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        m["expires_at"] = self.OLD
        (d / "meta.json").write_text(json.dumps(m), encoding="utf-8")
        os.chmod(d, 0o500)
        try:
            for _ in range(3):
                self.svc._identity_purge(force=True)
            self.assertEqual((self.svc.identity_collections()["collections"], self._left()), ([], {"collections": 1}))
            for call in (lambda: self.svc.identity_collection(cid), lambda: self.svc.identity_collection_thumb(cid, "c001"),
                         lambda: self.svc.identity_collection_confirm(cid, {"select": [{"candidate_id": "c001"}], "label": KO["IdentityRetentionNoGpu.test_an_expired_collection_is_hidden_reported_and_retried.2"]})):
                with self.assertRaises(ServiceError) as cm:
                    call()
                self.assertEqual(cm.exception.code, "collection_not_found")
            self.assertEqual((len(self._events("collection_discard_failed")), self.st.persons()), (1, []))
        finally:
            os.chmod(d, 0o700)
        self.svc._id_purged = time.time() - 31
        self.assertEqual((self._left(), d.exists()), (None, False))

    def test_a_collection_whose_date_or_shape_cannot_be_read_does_not_stop_expiry(self):
        """If a collection index's expiry time cannot be read, it is treated as expired and discarded · an index of the wrong shape is deleted as a leftover — the expiry of other collections is not blocked"""
        root = self.root / "identity" / "collections"
        base = {"query": KO["IdentityRetentionNoGpu.test_a_collection_whose_date_or_shape_cannot_be_read_does_not_stop_expiry.1"], "providers": ["commons"], "state": "ready", "created_at": self.OLD, "progress": {}, "candidates": []}
        made = {"a": {**base, "expires_at": KO["IdentityRetentionNoGpu.test_a_collection_whose_date_or_shape_cannot_be_read_does_not_stop_expiry.2"]}, "b": [1, 2], "c": {**base, "expires_at": self.OLD}, "d": {**base, "expires_at": "2099-01-01T00:00:00Z"},
                "e": {**base, "expires_at": "2099-01-01T00:00:00Z", "candidates": ["x"]}}
        for k, meta in made.items():
            cid = "col_" + k * 12
            (root / cid).mkdir(parents=True)
            (root / cid / "meta.json").write_text(json.dumps({**meta, "collection_id": cid} if isinstance(meta, dict) else meta, ensure_ascii=False), encoding="utf-8")
        self.svc.collector.expire()
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["col_" + "d" * 12])

    def _plan(self, plan_id, identity: bool):
        d = self.svc.store.plan_dir(plan_id)
        d.mkdir(parents=True, exist_ok=True)
        nodes = [{"node_id": "src", "block": "source.video"}] + ([{"node_id": "idf", "block": "identity.face"}] if identity else [])
        (d / "r1.json").write_text(json.dumps({"plan_id": plan_id, "plan_revision": 1, "nodes": nodes}), encoding="utf-8")

    def test_evidence_of_a_run_whose_plan_cannot_be_read_is_never_the_original(self):
        """Evidence of a run whose plan cannot be read is treated as an identification run — only the blurred copy, an error without it (the original is not given) ·
        the MCP evidence-list URLs are fetched under the same rule (face_safe=identity)"""
        self.svc.store.put_run({"run_id": "run_p", "state": "succeeded", "plan_id": "plan_gone", "plan_revision": 1})
        d = self.svc.store.run_dir("run_p") / "evidence"
        d.mkdir(parents=True)
        (d / "run_p.e1.jpg").write_bytes(b"ORIGINAL")
        for fs in ("identity", "strict"):
            with self.assertRaises(ServiceError) as cm:
                self.svc.evidence_get("run_p.e1", face_safe=fs)
            self.assertEqual((cm.exception.code, cm.exception.details["identity_run"], cm.exception.details["original_returned"]),
                             ("face_safe_unavailable", True, False), fs)
        self.svc.store.put_run({"run_id": "run_q", "state": "succeeded", "plan_id": "plan_idq", "plan_revision": 1})
        self._plan("plan_idq", identity=True)                                           # an identification run whose plan can be read — an error without the blurred copy (the original is not given)
        dq = self.svc.store.run_dir("run_q") / "evidence"
        dq.mkdir(parents=True)
        (dq / "run_q.e1.jpg").write_bytes(b"ORIGINAL")
        with self.assertRaises(ServiceError) as cm:
            self.svc.evidence_get("run_q.e1", face_safe="identity")
        self.assertEqual((cm.exception.code, cm.exception.details["identity_run"]), ("face_safe_unavailable", True))
        self.svc.store.put_run({"run_id": "run_m", "state": "succeeded", "plan_id": "plan_bad", "plan_revision": 1})   # a plan with malformed nodes — treated as unreadable
        dm = self.svc.store.plan_dir("plan_bad")
        dm.mkdir(parents=True)
        (dm / "r1.json").write_text(json.dumps({"plan_id": "plan_bad", "plan_revision": 1, "nodes": "identity.face"}), encoding="utf-8")
        (self.svc.store.run_dir("run_m") / "evidence").mkdir(parents=True)
        (self.svc.store.run_dir("run_m") / "evidence" / "run_m.e1.jpg").write_bytes(b"ORIGINAL")
        with self.assertRaises(ServiceError) as cm:
            self.svc.evidence_get("run_m.e1", face_safe="identity")
        self.assertEqual(cm.exception.code, "face_safe_unavailable")
        for rid, plan in (("run_p", None), ("run_q", "plan_idq")):                       # target crops: now served blurred (crop tests are in FaceBlurNoGpu) — here there is no target, so 404
            for fs in ("identity", "outbound", "strict", None):
                with self.assertRaises(ServiceError) as cm:
                    self.svc.object_crop(rid, "p_1", face_safe=fs)
                self.assertEqual(cm.exception.code, "object_not_found", (rid, fs))
        self._plan("plan_gone", identity=False)                                         # if readable, according to that plan — for a non-identification run, identity gives the original
        _, info = self.svc.evidence_get("run_p.e1", face_safe="original")
        self.assertEqual((info["identity_run"], info["face_safe"]), (False, "not_requested"))
        with self.assertRaises(ServiceError) as cm:                                     # crops of non-identification runs are not blocked (here that target does not exist, so 404)
            self.svc.object_crop("run_p", "p_1", face_safe="identity")
        self.assertEqual(cm.exception.code, "object_not_found")
        mcp = (Path(__file__).resolve().parents[1] / "mcp_server.py").read_text(encoding="utf-8")
        body = mcp.split("def get_run_evidence", 1)[1].split("@mcp.tool", 1)[0]
        uri = next(ln for ln in body.splitlines() if 'e["uri"] =' in ln)                    # the line that builds the address, not the description text — fix uri, and url follows from it
        self.assertIn('_outbound(e["uri"])', uri)
        self.assertIn('e["url"] = OPS + e["uri"]', body)
        conf = mcp.split("def get_run_confirmation", 1)[1].split("@mcp.tool", 1)[0]
        self.assertIn("_outbound_urls(", conf)                                          # crop URLs follow the outbound-picture rule too (the rewriting text is checked by FaceBlurNoGpu)

    def test_a_list_entry_named_for_another_person_is_a_fragment(self):
        """If the person_id in a person's index differs from the folder name, it is a leftover — the cleanup counts it and then deletes it"""
        self._on("identity")
        pid = self._add("A")
        moved = self.root / "identity" / "persons" / "person_ffffffffffff"
        (self.root / "identity" / "persons" / pid).rename(moved)
        self.assertEqual((self.st._meta_state("person_ffffffffffff"), self.st.persons(), self.st._leftovers()), ("garbage", [], {"persons": 1}))
        self.st._sweep()
        self.assertFalse(moved.exists())

    def test_identity_runs_missing_from_the_list_are_found_at_start(self):
        """Even if runs.json is gone or empty, at server start (forced cleanup) person identification runs are found in the runs folder, added, and deleted according to the retention period —
        non-identification runs are not added · an unreadable start time is taken as now"""
        self._plan("plan_id1", identity=True)
        self._plan("plan_no", identity=False)
        fresh = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for rid, plan, at in (("run_old", "plan_id1", self.OLD), ("run_fresh", "plan_id1", fresh), ("run_odd", "plan_id1", KO["IdentityRetentionNoGpu.test_identity_runs_missing_from_the_list_are_found_at_start.1"]), ("run_plain", "plan_no", self.OLD)):
            self.svc.store.put_run({"run_id": rid, "state": "succeeded", "plan_id": plan, "plan_revision": 1, "created_at": at})
        self.svc.store.put_run({"run_id": "run_odd2", "state": "succeeded", "plan_id": "plan_id1", "plan_revision": 1, "started_at": KO["IdentityRetentionNoGpu.test_identity_runs_missing_from_the_list_are_found_at_start.2"], "created_at": self.OLD})
        trash = self._trash("run_t")                                                    # a run left over from deletion — already expired, so it is deleted again right away
        (trash / "evidence").mkdir(parents=True)
        (trash / "evidence" / "run_t.e1.jpg").write_bytes(b"jpg")
        self._runs()                                                                    # empty
        self.svc._identity_purge(force=True)
        self.assertEqual((self._listed(), [self.svc.store.run_dir(r).exists() for r in ("run_old", "run_fresh", "run_odd", "run_plain", "run_odd2")], trash.exists()),
                         ({"run_fresh", "run_odd"}, [False, True, True, True, False], False))   # if started_at cannot be read, created_at is used
        self.assertEqual(self._events("retention_runs_adopted")[0]["runs"], 5)
        (self.root / "identity" / "runs.json").unlink()                                 # even when missing
        self.svc._identity_purge(force=True)
        self.assertEqual(self._listed(), {"run_fresh", "run_odd"})
        self._runs()                                                                    # even emptied while the server runs — the next cleanup (10 minutes) finds them again
        self.svc._id_purged = time.time() - 601
        self.svc._identity_purge()
        self.assertEqual(self._listed(), {"run_fresh", "run_odd"})
        self.svc.store.put_run({"run_id": "run_unk", "state": "succeeded", "plan_id": "plan_none", "plan_revision": 1})   # a run whose plan cannot be read — reported, not deleted
        self._runs()
        self.svc._identity_purge(force=True)
        self.assertEqual((self.svc.store.run_dir("run_unk").exists(), self.st._retention_left()), (True, {"check_failed": 1}))
        self.assertIn("adopt:plan_unreadable", self._events("retention_incomplete")[0].get("errors"))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_an_audit_line_that_could_not_be_written_is_written_later.1"])
    def test_an_audit_line_that_could_not_be_written_is_written_later(self):
        """If the audit entry could not be written the first time, the next cleanup writes it — 'written' is marked only after writing"""
        self.svc.store.put_run({"run_id": "run_stuck", "state": "succeeded"})
        ev = self.svc.store.run_dir("run_stuck") / "evidence"
        ev.mkdir()
        (ev / "e1.jpg").write_bytes(b"jpg")
        self._runs(run_stuck=self.OLD)
        self.st.audit("test_marker")
        log = self.root / "identity" / "audit.jsonl"
        os.chmod(ev, 0o500)
        trash = self._trash("run_stuck")
        try:
            os.chmod(log, 0o400)
            self.svc._identity_purge(force=True)
            os.chmod(log, 0o600)
            self.assertEqual(self._events("retention_incomplete"), [])
            for _ in range(2):                                                          # the cleanup once writing works again — written only once (a cleared step error is not written again)
                self.svc._identity_purge(force=True)
            self.assertEqual([x.get("runs") for x in self._events("retention_incomplete")], [["run_stuck"]])
        finally:
            os.chmod(log, 0o600)
            if (trash / "evidence").exists():
                os.chmod(trash / "evidence", 0o700)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_left_over_fragments_and_unremovable_collection_scraps_are_counted.1"])
    def test_left_over_fragments_and_unremovable_collection_scraps_are_counted(self):
        """If leftovers remain after deleting again, the cleanup is rechecked more often · a malformed collection leftover that cannot be deleted is counted as left over"""
        pd = self.root / "identity" / "persons" / "person_aaaaaaaaaaaa" / "sub"
        pd.mkdir(parents=True)
        (pd / "x").write_bytes(b"x")
        col = self.root / "identity" / "collections" / ("col_" + "e" * 12)
        col.mkdir(parents=True)
        (col / "meta.json").write_text("[1]", encoding="utf-8")
        bare = self.root / "identity" / "collections" / ("col_" + "f" * 12)               # a leftover without an index — counted only in cleanup_incomplete (not counted twice)
        bare.mkdir()
        (bare / "x.jpg").write_bytes(b"x")
        os.chmod(pd, 0o500)
        os.chmod(col, 0o500)
        os.chmod(bare, 0o500)
        try:
            self.svc._identity_purge(force=True)
            self.assertEqual((self.st.overdue(), self.st._overdue["fragments"], self.st._retention_left()), (True, {"persons", "collections"}, {"collections": 1}))
            self.assertEqual(self.st._leftovers().get("collections"), 2)
        finally:
            os.chmod(pd, 0o700)
            os.chmod(col, 0o700)
            os.chmod(bare, 0o700)
        self.svc._identity_purge(force=True)
        self.assertEqual((self.st.overdue(), self.st._retention_left(), pd.exists(), col.exists()), (False, {}, False, False))
        (self.root / "identity" / "persons" / "person_bbbbbbbbbbbb").mkdir(parents=True)          # a leftover that appeared between cleanups — it goes into the 30-second cycle without waiting for the next cleanup
        self.assertTrue(self.st.overdue())

    def test_rmtree_ok_counts_an_unreadable_path_as_left(self):
        """If the check after deletion cannot read the path (e.g. permissions on the parent folder), it is counted as left over — not taken as 'gone'"""
        from unittest import mock
        p = self.root / "x"
        real = os.lstat

        def lstat(q, *a, **k):
            if str(q) == str(p):
                raise PermissionError(13, "denied")
            return real(q, *a, **k)
        with mock.patch.object(Path, "is_file", return_value=False), mock.patch.object(self.idn.shutil, "rmtree"), mock.patch.object(self.idn.os, "lstat", lstat):
            self.assertIs(self.idn._rmtree_ok(p), False)
        self.assertIs(self.idn._rmtree_ok(p), True)                                    # True if it is really gone

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, KO["IdentityRetentionNoGpu.test_a_step_error_line_and_a_failed_expiry_audit_are_retried_or_skipped.1"])
    def test_a_step_error_line_and_a_failed_expiry_audit_are_retried_or_skipped(self):
        """A step-error line that could not be written the first time is also written in the next cleanup · if the audit entry cannot be written during collection expiry, it moves on to the other collections and reports an error at the end"""
        (self.root / "identity").mkdir(parents=True, exist_ok=True)
        (self.root / "identity" / "runs.json").write_text("[]", encoding="utf-8")
        self.st.audit("test_marker")
        log = self.root / "identity" / "audit.jsonl"
        root = self.root / "identity" / "collections"
        base = {"query": KO["IdentityRetentionNoGpu.test_a_step_error_line_and_a_failed_expiry_audit_are_retried_or_skipped.2"], "providers": ["commons"], "state": "ready", "created_at": self.OLD, "progress": {}, "candidates": []}
        for k in "ab":
            cid = "col_" + k * 12
            (root / cid).mkdir(parents=True)
            (root / cid / "meta.json").write_text(json.dumps({**base, "collection_id": cid, "expires_at": self.OLD}), encoding="utf-8")
        (root / ("col_" + "0" * 12)).mkdir()                                            # a leftover without an index — it comes first in order (even if its audit entry fails, it moves on to the later collections)
        os.chmod(log, 0o400)
        try:
            with self.assertRaises(PermissionError):
                self.svc.collector.expire()
            self.assertEqual(sorted(p.name for p in root.iterdir()), [])                 # all three deleted (it did not stop even though the audit entry failed)
            self.svc._identity_purge(force=True)
        finally:
            os.chmod(log, 0o600)
        self.assertEqual(self._events("retention_incomplete"), [])
        self.svc._identity_purge(force=True)
        self.assertEqual([x.get("errors") for x in self._events("retention_incomplete")], [["runs:AttributeError"]])

    def test_one_broken_run_does_not_stop_the_others(self):
        """If deleting one run raises (the record is not an object, etc.), only that run is counted as left over and the other runs are deleted"""
        self.svc.store.put_run({"run_id": "run_after", "state": "succeeded"})
        bad = self.svc.store.run_dir("run_bad")
        bad.mkdir(parents=True)
        (bad / "run.json").write_text("[1]", encoding="utf-8")
        odd = self.svc.store.run_dir("run_file")                                        # there is a file where the run folder should be — that file is deleted
        odd.write_bytes(b"x")
        self._runs(run_bad=self.OLD, run_after=self.OLD, run_file=self.OLD)
        self.svc._identity_purge(force=True)
        self.assertEqual((self._listed(), bad.exists(), self.svc.store.run_dir("run_after").exists(), os.path.lexists(self._trash("run_file"))),
                         (set(), False, False, False))
        self._runs(run_x=self.OLD, run_y=self.OLD)
        boom = lambda rid: (_ for _ in ()).throw(RuntimeError("x")) if rid == "run_x" else True    # noqa: E731
        got = self.st.purge(boom)
        self.assertEqual((got["runs"], self._listed(), self.st._retention_left()), (["run_y"], {"run_x"}, {"runs": 1}))


class _BlurEng:
    """Stands in for the face detection model — reports faces at preset positions, and blurring paints those areas with 0 (no face images, no model)"""

    def __init__(self, faces):
        self.faces = [list(b) for b in faces]

    def detect(self, img, sides=(1280,), score_min=0.6, upscale=False):
        return [{"bbox": list(b), "px": b[3] - b[1], "score": 0.9} for b in self.faces]

    def blur(self, img, faces, keep=()):
        n = 0
        for f in faces:
            x1, y1, x2, y2 = f["bbox"]
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            if any(k[0] <= cx <= k[2] and k[1] <= cy <= k[3] for k in keep):
                continue
            img[y1:y2, x1:x2] = 0
            n += 1
        return n


class FaceBlurNoGpu(unittest.TestCase):
    """Face blur classes (face_blur.py): blurred by default (only the searched target's face is kept by default); turning it off needs consent (A-6 · for pictures of person identification runs that go outside, A-7 + the confirmation phrase);
    a changed terms version brings blurring back; evidence pictures, crops, outbound pictures and the worker's copies follow the settings. Settings are changed only in this test's temp folder. No face model (fake detector)."""

    FACES = [[25, 15, 45, 35], [110, 15, 130, 35]]                          # face positions of person 1 · person 2

    def setUp(self):
        from tasks import identity as idn, identity_terms as terms
        self.idn, self.terms = idn, terms
        self.root = Path(tempfile.mkdtemp(prefix="tasks_fblur_"))
        self.svc = TaskService(root=self.root, server_instance_id="srv_test")
        self.svc._blur_engine = _BlurEng(self.FACES)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def ok(self, key, **kw):
        return {key: True, "terms_version": self.idn.TERMS_VERSION, **kw}

    def _cats(self):
        return self.svc.identity_status()["identity"]["face_blur"]["categories"]

    def test_policy_table(self):
        """face_blur decisions: delivery mode · run kind (identity · general · unknown) · settings → the blurring needed, whether the display copy honors the settings, crops by the settings at run time and the current settings"""
        from tasks import face_blur as fb
        on = dict(fb.DEFAULT_BLUR)
        off = {k: False for k in fb.CATEGORIES}
        self.assertEqual([fb.evidence_need(m, k, on) for m, k in (("app", "general"), ("outbound", "general"), ("app", "identity"), ("outbound", "identity"),
                                                                    ("strict", "general"), ("original", "identity"), ("app", "unknown"), ("outbound", "unknown"))],
                         [("all", "app_general"), ("all", "out_general"), ("view", "app_identity"), ("all", "out_identity"), ("all", "strict"), ("none", "internal"),
                          ("all", "unknown_run"), ("all", "unknown_run")])
        self.assertEqual([fb.evidence_need(m, k, off) for m, k in (("app", "general"), ("outbound", "general"), ("outbound", "identity"), ("app", "unknown"))],
                         [("none", "app_general"), ("none", "out_general"), ("view", "out_identity"), ("all", "unknown_run")])   # an unknown run is blurred even with every setting off
        self.assertEqual(fb.crop_blur("app", "identity", on, {"blur_others": True, "blur_target": False}), (True, False, "app_identity"))
        self.assertEqual(fb.crop_blur("outbound", "identity", on), (True, True, "out_identity"))
        self.assertEqual(fb.crop_blur("app", "identity", off, {"blur_others": True, "blur_target": False}), (True, False, "app_identity"))   # if it was blurred at run time, it is blurred even if turned off now
        self.assertEqual(fb.crop_blur("app", "identity", off, {"blur_others": False, "blur_target": False}), (False, False, "app_identity"))
        self.assertEqual(fb.crop_blur("app", "identity", off), (True, True, "app_identity"))   # blurred when the settings at run time are unknown
        self.assertEqual(fb.crop_blur("app", "unknown", off), (True, True, "unknown_run"))
        old = fb.main_view({"faces_blurred": 2, "generated": "run"})          # old record: non-target faces were blurred · unknown whether the target was covered
        new = fb.main_view({"generated": "run", "main": {"others_blurred": False, "target_blurred": False, "kept_faces": 1}})
        self.assertEqual((old, fb.view_ok(old, on), fb.view_ok(old, {**on, "app_target": True})),
                         ({"others_blurred": True, "target_blurred": False, "kept_faces": None, "blurred": None}, True, False))
        self.assertEqual((fb.view_ok(new, on), fb.view_ok(new, {**on, "app_others": False}), fb.view_ok(None, on), fb.view_ok(None, off)), (False, True, False, True))
        self.assertIsNone(fb.main_view({"faces_blurred": 1, "heads_blurred": 0, "generated": "request", "v": 3}))   # the record of a copy made at request time says nothing about the display copy
        no_face = fb.main_view({"generated": "run", "main": {"others_blurred": True, "target_blurred": False, "kept_faces": 0}})   # no target face was detected — 0 faces kept
        self.assertFalse(fb.view_ok(no_face, {**on, "app_target": True}))                 # switching to blurring the target makes that copy unusable (the head area may be unchanged)
        only_t = fb.main_view({"generated": "run", "main": {"others_blurred": False, "target_blurred": True, "kept_faces": 0, "blurred": 1}})
        both = fb.main_view({"generated": "run", "main": {"others_blurred": True, "target_blurred": True, "kept_faces": 0, "blurred": 2}})
        self.assertEqual([fb.view_label(v) for v in (old, new, None, only_t, both)], ["partial", "none", "none", "partial", "all"])
        self.assertIsNone(fb.main_view({"generated": "run", "main": {"others_blurred": True, "kept_faces": True}})["kept_faces"])   # true/false is not a number — unknown
        plan = {"nodes": [{"block": "detect.open", "params": {"role_id": "w"}}, {"block": "attribute.clip", "params": {"role_id": "w", "target_type": "person"}},
                          {"block": "detect", "params": {"role_id": "car", "classes": ["car"]}}, KO["FaceBlurNoGpu.test_policy_table.1"]]}
        self.assertEqual(fb.person_roles(plan), {"w"})                                    # an open-vocabulary label ('worker') is a person too if it is a person role
        items = [{"kind": "detection", "role_id": "w", "label": "worker", "bbox": [1, 2, 30, 60], "frame_ref": {"frame_index": 0}},
                 {"kind": "detection", "role_id": "car", "label": "car", "bbox": [5, 5, 9, 9], "frame_ref": {"frame_index": 0}}]
        self.assertEqual((fb.person_boxes(items, 0, fb.person_roles(plan)), fb.person_boxes(items, 0)), ([[1, 2, 30, 60]], []))
        self.assertEqual((fb.person_roles(None), fb.person_roles({"nodes": "identity.face"})), (set(), set()))

    def test_defaults_are_blur_on_except_the_target_and_show_in_status(self):
        cats = self._cats()
        self.assertEqual({c: v["blur"] for c, v in cats.items()},
                         {"app_others": True, "app_target": False, "app_general": True, "out_identity": True, "out_general": True})
        self.assertEqual({c: (v["consent_key"], v["typed"], v["default"]) for c, v in cats.items()},
                         {"app_others": ("face_unblur", False, True), "app_target": (None, False, False), "app_general": ("face_unblur", False, True),
                          "out_identity": ("face_unblur_identity_out", True, True), "out_general": ("face_unblur", False, True)})
        st = self.svc.identity_status()["identity"]
        self.assertEqual((st["blur_others"], st["blur_target"], st["face_blur"]["needs_reconsent"], st["needs_reconsent"]), (True, False, False, False))
        caps = self.svc._identity_caps()["face_blur"]
        self.assertEqual({c: caps[c] for c in cats}, {c: v["blur"] for c, v in cats.items()})
        self.assertIn("detector_ready", caps)

    def test_turning_blur_off_needs_consent_and_turning_it_on_does_not(self):
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_settings({"face_blur": {"app_general": False}})
        self.assertEqual((cm.exception.code, cm.exception.details["consent_key"], cm.exception.details["consent_text"]["title"]),
                         ("consent_required", "face_unblur", KO["FaceBlurNoGpu.test_turning_blur_off_needs_consent_and_turning_it_on_does_not.1"]))
        self.assertTrue(self.svc.face_blur_policy()["app_general"])                     # when refused, it stays blurred
        with self.assertRaises(ServiceError):
            self.svc.identity_settings({"face_blur": {"app_general": False}, "consent": {"face_unblur": True, "terms_version": "v0.0"}})   # consent for an old version
        out = self.svc.identity_settings({"face_blur": {"app_general": False}, "consent": self.ok("face_unblur"), "command_id": "cmd_fb_1"})
        self.assertEqual((out["identity"]["face_blur"]["categories"]["app_general"]["blur"], out["command"]["receipt"]["face_blur"]["app_general"]), (False, False))
        self.assertFalse(self.svc.face_blur_policy()["app_general"])
        self.assertEqual([(x["event"], x.get("terms_version")) for x in self.svc.identity_audit()["audit"] if x["event"].startswith("face_unblur")],
                         [("face_unblur_general_enabled", self.idn.TERMS_VERSION)])
        self.svc.identity_settings({"face_blur": {"app_general": True}})              # blurring again needs no consent
        self.assertTrue(self.svc.face_blur_policy()["app_general"])
        self.assertEqual(self.svc.identity_audit()["audit"][0]["event"], "face_unblur_general_disabled")
        # pictures of person identification runs that go outside: separate consent plus the confirmation phrase
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_settings({"face_blur": {"out_identity": False}, "consent": self.ok("face_unblur_identity_out")})
        self.assertEqual((cm.exception.code, cm.exception.details["consent_key"], cm.exception.details["typed"]),
                         ("consent_required", "face_unblur_identity_out", self.terms.TYPED_CONFIRM))
        with self.assertRaises(ServiceError):                                           # A-6's consent is not enough
            self.svc.identity_settings({"face_blur": {"out_identity": False}, "consent": self.ok("face_unblur", typed="I agree")})
        self.svc.identity_settings({"face_blur": {"out_identity": False}, "consent": self.ok("face_unblur_identity_out", typed="I agree")})
        self.assertFalse(self.svc.face_blur_policy()["out_identity"])
        # the searched target's face: changed without consent, and the same value as the old field (blur_target)
        self.svc.identity_settings({"face_blur": {"app_target": True}})
        st = self.svc.identity_status()["identity"]
        self.assertEqual((st["blur_target"], st["face_blur"]["categories"]["app_target"]["blur"]), (True, True))
        self.svc.identity_settings({"blur_target": False})
        self.assertFalse(self._cats()["app_target"]["blur"])
        for bad in ({"face_blur": {"app_people": False}}, {"face_blur": {"app_general": "no"}}, {"face_blur": []}, {"face_blur": {}},
                    {"face_blur": {"app_target": True}, "blur_target": False}, {"face_unblur_general": True, "consent": self.ok("face_unblur")}):
            with self.assertRaises(ServiceError) as cm:
                self.svc.identity_settings(bad)
            self.assertEqual(cm.exception.code, "bad_request", bad)
        self.assertTrue(self.svc.face_blur_policy()["app_general"])                     # sending the stored field name directly does not change it either (the last request above)

    def test_a_terms_change_puts_blur_back_on_until_consent_is_given_again(self):
        self.svc.identity_settings({"face_blur": {"app_general": False, "out_general": False}, "consent": self.ok("face_unblur")})
        p = self.root / "identity" / "settings.json"
        s = json.loads(p.read_text(encoding="utf-8"))
        s["face_unblur_general_consent"]["terms_version"] = "v0.2"                      # as if the terms version changed
        p.write_text(json.dumps(s), encoding="utf-8")
        st = self.svc.identity_status()["identity"]
        c = st["face_blur"]["categories"]["app_general"]
        self.assertEqual((c["blur"], c["stored_blur"], c["pending"], c["consented_version"], st["face_blur"]["needs_reconsent"]), (True, False, True, "v0.2", True))
        self.assertEqual((st["face_blur"]["categories"]["out_general"]["blur"], st["needs_reconsent"]), (False, False))   # separate from person identification's re-consent flag
        self.assertTrue(self.svc.face_blur_policy()["app_general"])
        self.svc.identity_settings({"face_blur": {"app_general": False}, "consent": self.ok("face_unblur")})   # re-consenting turns it off again
        self.assertFalse(self.svc.face_blur_policy()["app_general"])
        s = json.loads(p.read_text(encoding="utf-8"))
        s["face_unblur_out_general"] = "yes"                                            # a hand-edited value of the wrong shape — blurred
        p.write_text(json.dumps(s), encoding="utf-8")
        self.assertTrue(self.svc.face_blur_policy()["out_general"])

    def _scene(self, identity: bool, rid: str = "run_fb") -> str:
        """A photo run with two people (input · result items · plan). For person identification, person 1 is the searched target (value match)"""
        import cv2
        p = self.root / f"{rid}.png"
        cv2.imwrite(str(p), np.full((120, 160, 3), 200, np.uint8))
        inp = self.svc.register_path(str(p))
        fr = {"input_id": inp["input_id"], "frame_index": 0}
        ref = lambda oid: {**fr, "object_id": oid}                                      # noqa: E731
        items = [{"kind": "detection", "object_ref": ref("person_1"), "frame_ref": fr, "role_id": "person", "label": "person", "bbox": [10, 10, 60, 110]},
                 {"kind": "detection", "object_ref": ref("person_2"), "frame_ref": fr, "role_id": "person", "label": "person", "bbox": [90, 10, 150, 110]}]
        if identity:
            items.append({"kind": "attribute", "object_ref": ref("person_1"), "condition_id": "who", "attribute": "identity", "value": "match", "truth": "true"})
        nodes = [{"node_id": "src", "block": "source.image"}] + ([{"node_id": "idf", "block": "identity.face", "params": {"condition_id": "who"}}] if identity else [])
        d = self.svc.store.plan_dir(f"plan_{rid}")
        d.mkdir(parents=True, exist_ok=True)
        (d / "r1.json").write_text(json.dumps({"plan_id": f"plan_{rid}", "plan_revision": 1, "nodes": nodes}), encoding="utf-8")
        self.svc.store.put_run({"run_id": rid, "state": "succeeded", "input_ids": [inp["input_id"]], "plan_id": f"plan_{rid}", "plan_revision": 1,
                                "result": {"data": {"items": items}}})
        if identity:                                                                     # the face blur settings at run time (default — non-target faces only)
            (self.svc.store.run_dir(rid) / "job.json").write_text(json.dumps({"identity": {"person_id": "p", "blur_others": True, "blur_target": False}}))
        return rid

    def test_a_run_whose_input_record_is_gone_gives_410_and_rejections_not_a_crash(self):
        """If a run's input record is gone (input folder deleted · broken meta.json · tampered run.json) or the input was replaced with a smaller picture, crops give 410 input_missing,
        answer collection refuses each label with input_missing, and an external confirmation job reports 'could not read the frame' per target — not a 500 or an AttributeError"""
        import cv2
        from tasks import improve, vlm_verify
        for case in ("dir", "meta", "meta_list", "meta_empty", "ids", "smaller", "partial"):
            rid = self._scene(False, f"run_gone_{case}")
            run = self.svc.store.get_run(rid)
            iid = run["input_ids"][0]
            if case == "dir":
                shutil.rmtree(self.svc.store.input_dir(iid))
            elif case.startswith("meta"):
                (self.svc.store.input_dir(iid) / "meta.json").write_text({"meta": "{", "meta_list": "[]", "meta_empty": "{}"}[case], encoding="utf-8")
            elif case == "ids":
                self.svc.store.put_run({**run, "input_ids": []})
            else:                                                       # a picture shrunk to outside the box · a small picture that only partly overlaps the box — the size differs from registration
                cv2.imwrite(str(self.svc.store.input_dir(iid) / self.svc.store.get_input(iid)["file"]), np.full((8, 8, 3) if case == "smaller" else (40, 80, 3), 200, np.uint8))
            for mode in ("original", None):
                with self.assertRaises(ServiceError) as cm:
                    self.svc.object_crop(rid, "person_1", mode)
                self.assertEqual((cm.exception.code, cm.exception.status), ("input_missing", 410), (case, mode))
            run = self.svc.store.get_run(rid)
            node = {"node_id": "attr", "block": "attribute.clip", "params": {"role_id": "person", "target_type": "person", "conditions": [
                {"condition_id": "c", "attribute": "headwear.type", "operator": "equals", "value": "beanie", "parts": [{"group": "headwear_style", "label": "a knit beanie", "negate": False}]}]}}
            targets = [{"object_id": "person_1", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [10, 10, 60, 110]}]
            out = improve._user_review(self.svc, run, {"nodes": [node]}, targets, [{"object_id": "person_1", "condition_id": "c", "answer": "yes"}])
            self.assertEqual((out["saved"], [(r["reason_code"], r["why"]) for r in out["rejected"]]), (0, [("input_missing", KO["FaceBlurNoGpu.test_a_run_whose_input_record_is_gone_gives_410_and_rejections_not_a_crash.1"])]), case)
        old = vlm_verify.ask
        vlm_verify.ask = lambda *a, **k: self.fail("asked for a confirmation although the picture is gone or changed (a paid call)")
        try:
            for case in ("gone", "smaller"):
                rid = self._scene(False, f"run_{case}_vlm")
                run = self.svc.store.get_run(rid)
                iid = run["input_ids"][0]
                if case == "gone":
                    shutil.rmtree(self.svc.store.input_dir(iid))
                else:
                    cv2.imwrite(str(self.svc.store.input_dir(iid) / self.svc.store.get_input(iid)["file"]), np.full((8, 8, 3), 200, np.uint8))
                job = {"improvement_id": f"imp_{case}", "run_id": rid, "option_id": "vlm_verify", "state": "running", "face_blur": False,
                       "targets": [{"object_id": "person_1", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [10, 10, 60, 110]}]}
                improve._vlm_job(self.svc, job, run, {"nodes": [node, {"node_id": "match", "block": "match.parent", "params": {
                    "role_id": "person", "self_conditions": ["c"], "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}}}]},
                    ("ext", "http://127.0.0.1:9/v1", "k", "fake-model"))
                self.assertEqual([(a["answer"], a["reason"]) for a in job["answers"]], [("error", KO["FaceBlurNoGpu.test_a_run_whose_input_record_is_gone_gives_410_and_rejections_not_a_crash.3"])], case)
        finally:
            vlm_verify.ask = old

    def test_paid_checks_and_saved_labels_refuse_an_input_replaced_at_the_same_size(self):
        """An input replaced at the same size (an overwritten photo · a video edited in place): no paid confirmation is asked and no answers are collected — the file sha256 is compared with the one at registration.
        Crops check only the size (they are only displayed — so a large video is not re-hashed for every first crop). Unchanged inputs work as before"""
        import cv2
        from tasks import improve, vlm_verify
        node = {"node_id": "attr", "block": "attribute.clip", "params": {"role_id": "person", "target_type": "person", "conditions": [
            {"condition_id": "c", "attribute": "headwear.type", "operator": "equals", "value": "beanie", "parts": [{"group": "headwear_style", "label": "a knit beanie", "negate": False}]}]}}
        match = {"node_id": "match", "block": "match.parent", "params": {"role_id": "person", "self_conditions": ["c"],
                                                                          "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "c"}}}}
        targets = [{"object_id": "person_1", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [10, 10, 60, 110]}]
        rid = self._scene(False, "run_same_size")
        run = self.svc.store.get_run(rid)
        iid = run["input_ids"][0]
        self.assertTrue(improve.run_image(self.svc, run, 0, verify=True)[0] is not None)          # an unchanged input works as before
        cv2.imwrite(str(self.svc.store.input_dir(iid) / self.svc.store.get_input(iid)["file"]), np.full((120, 160, 3), 30, np.uint8))   # same size · different picture
        out = improve._user_review(self.svc, run, {"nodes": [node]}, targets, [{"object_id": "person_1", "condition_id": "c", "answer": "yes"}])
        self.assertEqual((out["saved"], [r["reason_code"] for r in out["rejected"]]), (0, ["input_missing"]))
        old = vlm_verify.ask
        vlm_verify.ask = lambda *a, **k: self.fail("asked for a confirmation with an input replaced at the same size (a paid call)")
        try:
            job = {"improvement_id": "imp_same_size", "run_id": rid, "option_id": "vlm_verify", "state": "running", "face_blur": False, "targets": targets}
            improve._vlm_job(self.svc, job, run, {"nodes": [node, match]}, ("ext", "http://127.0.0.1:9/v1", "k", "fake-model"))
        finally:
            vlm_verify.ask = old
        self.assertEqual([(a["answer"], a["reason"]) for a in job["answers"]], [("error", KO["FaceBlurNoGpu.test_paid_checks_and_saved_labels_refuse_an_input_replaced_at_the_same_size.2"])])
        self.assertEqual(self.svc.object_crop(rid, "person_1", "original")[1]["run_id"], rid)    # crops check only the size — they are only displayed
        from tasks import confirm                                                                # the confirmation job (this PC's vision model) does not ask with a replaced input either
        sent = []
        old = (confirm._policy, confirm._state, confirm._append, confirm._put_job, vlm_verify.ask)
        confirm._policy = lambda svc, node: None
        confirm._state = lambda *a, **k: (_ for _ in ()).throw(RuntimeError(KO["FaceBlurNoGpu.test_paid_checks_and_saved_labels_refuse_an_input_replaced_at_the_same_size.3"]))
        confirm._append = confirm._put_job = lambda *a, **k: None
        vlm_verify.ask = lambda backend, img, claim, timeout=60: (sent.append(1), {"answer": "unsure", "reason": "", "model": "m"})[1]
        try:
            j = {"job_id": "cfj_same", "state": "running", "done": 0, "yes": 0, "no": 0, "unsure": 0, "error": 0, "skipped": 0, "face_blur": False}
            confirm._ask_all(self.svc, run, j, targets, {"c": {"claim": "x"}}, ("x", "http://127.0.0.1:8081/v1", "", "m"), {}, "local_vlm")
        finally:
            confirm._policy, confirm._state, confirm._append, confirm._put_job, vlm_verify.ask = old
        self.assertEqual((sent, j["error"]), ([], 1))
        from tasks import quick_answer                                                           # the quick answer (pictures and video sent outside) too
        inp = self.svc.store.get_input(iid)
        for call in (lambda: quick_answer._images(self.svc, inp, {"mode": "image"}),
                     lambda: quick_answer._gemini_video(("x", "https://example.invalid/v1", "k", "m"), inp, self.svc, "q")):
            with self.assertRaises(quick_answer.QuickError) as cm:
                call()
            self.assertEqual(cm.exception.code, "input_decode_failed")

    def test_the_replaced_input_check_remembers_by_inode_size_and_both_times(self):
        """The memo of the replaced-input check: ino · size · modification time · change time (ctime) are the key — even if the file is edited at the same size and its modification time set back, it is hashed again.
        A file edited just now is not memoized (a re-edit within the same timestamp tick — racy). For photos, the bytes that were hashed are returned as is"""
        import hashlib
        from tasks import contract
        p = self.root / "same.bin"
        p.write_bytes(b"A" * 1000)
        want = hashlib.sha256(b"A" * 1000).hexdigest()
        contract._SEEN.clear()
        self.assertTrue(contract.same_file(p, want))
        self.assertEqual(contract._SEEN, {})                                                    # a file written just now is not memoized (racy — a re-edit within the same timestamp tick keeps the same key)
        p.write_bytes(b"B" * 1000)
        self.assertFalse(contract.same_file(p, want))
        keep = contract.RACY_NS
        contract.RACY_NS = -1                                                                   # exercise the memoizing path
        try:
            p.write_bytes(b"A" * 1000)
            st = p.stat()
            self.assertTrue(contract.same_file(p, want))
            time.sleep(0.02)                                                                    # move past the timestamp tick (a rewrite within the same tick is caught by the racy rule — above)
            p.write_bytes(b"C" * 1000)                                                          # edit at the same size and set the modification time back — ctime cannot be set back
            __import__("os").utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertFalse(contract.same_file(p, want))
        finally:
            contract.RACY_NS = keep
        self.assertEqual((contract.read_verified(p, hashlib.sha256(b"C" * 1000).hexdigest()), contract.read_verified(p, want), contract.read_verified(self.root / "none", want)),
                         (b"C" * 1000, None, None))
        self.assertIsNone(contract.read_verified(p, hashlib.sha256(b"C" * 1000).hexdigest(), 999))   # not read if the size differs from the one at registration

    def test_quick_answer_video_samples_refuse_a_video_edited_in_place(self):
        """Video samples for the quick answer: taken only from the same video as at registration — a video edited in place at the same size is not sent"""
        import cv2
        from tasks import quick_answer
        vp = self.root / "clip.avi"
        vw = cv2.VideoWriter(str(vp), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
        for i in range(10):
            vw.write(np.full((48, 64, 3), 20 * i, np.uint8))
        vw.release()
        inp = self.svc.register_path(str(vp))
        inp = self.svc.store.get_input(inp["input_id"])
        sent, _ = quick_answer._images(self.svc, inp, {"mode": "frames", "frames": 3})
        self.assertEqual(len(sent), 3)
        stored = self.svc.store.input_dir(inp["input_id"]) / inp["file"]
        data = bytearray(stored.read_bytes())
        data[len(data) // 2] ^= 0xFF                                                            # same size · different content
        stored.write_bytes(bytes(data))
        with self.assertRaises(quick_answer.QuickError) as cm:
            quick_answer._images(self.svc, inp, {"mode": "frames", "frames": 3})
        self.assertEqual(cm.exception.code, "input_decode_failed")


    def _crop(self, rid, oid, mode=None):
        import cv2
        data, info = self.svc.object_crop(rid, oid, mode)
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        return img, info

    def test_crops_are_blurred_from_the_whole_scene_by_the_settings(self):
        """Crops are cut after faces are found in the whole scene and blurred — app screen · outbound · strict · inside the server (original). The searched target of a person identification run follows the app screen setting"""
        g = self._scene(identity=False, rid="run_g")
        img, info = self._crop(g, "person_1")                                           # general run · app screen (blurred by default): person 1's face (15..35, 15..35 in the crop) is covered
        self.assertEqual((int(img[20, 25, 0]) < 40, info["face_blur"], info["face_blur_rule"], info["faces_blurred"]), (True, "all", "app_general", 2))
        img, info = self._crop(g, "person_1", "original")
        self.assertEqual((int(img[20, 25, 0]) > 150, info["face_blur"]), (True, "none"))
        i = self._scene(identity=True, rid="run_i")
        img1, info1 = self._crop(i, "person_1")                                         # person identification · app screen: the target's face is kept (default), non-target faces are blurred
        img2, _ = self._crop(i, "person_2")
        self.assertEqual((int(img1[20, 25, 0]) > 150, int(img2[20, 30, 0]) < 40, info1["face_blur"], info1["face_blur_rule"]), (True, True, "partial", "app_identity"))
        for mode in ("outbound", "identity", "strict"):                                 # outbound (default) · strict: everything, including the target's face
            img1, info1 = self._crop(i, "person_1", mode)
            self.assertEqual((int(img1[20, 25, 0]) < 40, info1["face_blur"]), (True, "all"), mode)
        self.svc.identity_settings({"face_blur": {"app_target": True}})               # a setting that blurs the target's face too — crops follow the current settings
        self.assertLess(int(self._crop(i, "person_1")[0][20, 25, 0]), 40)
        self.svc.identity_settings({"face_blur": {"app_others": False}, "consent": self.ok("face_unblur")})   # turn off blurring of other people for identification runs
        self.assertEqual((int(self._crop(i, "person_2")[0][20, 30, 0]) < 40, int(self._crop(i, "person_1")[0][20, 25, 0]) < 40), (True, True))   # this run ran with blurring — the off setting applies from later runs on
        self.assertLess(int(self._crop(g, "person_1")[0][20, 25, 0]), 40)              # crops of general runs follow only app_general (still blurred)
        self.svc.identity_settings({"face_blur": {"app_general": False}, "consent": self.ok("face_unblur")})   # turning off app-screen blurring for general runs gives original crops
        img, info = self._crop(g, "person_1")
        self.assertEqual((int(img[20, 25, 0]) > 150, info["face_blur"]), (True, "none"))
        self.assertLess(int(self._crop(g, "person_1", "outbound")[0][20, 25, 0]), 40)  # outbound is separate (still blurred)
        self.svc._blur_engine, old = None, self.idn.FaceEngine                          # without the face detection model, a crop that must be blurred is an error — the original is not given

        def no_models(*a, **k):
            raise self.idn.IdentityError("model_artifact_missing", KO["FaceBlurNoGpu.test_crops_are_blurred_from_the_whole_scene_by_the_settings.no_models.1"], 409)
        self.idn.FaceEngine = no_models
        try:
            for rid, mode in ((g, "outbound"), (i, None), (i, "strict")):
                with self.assertRaises(ServiceError) as cm:
                    self.svc.object_crop(rid, "person_1", mode)
                self.assertEqual((cm.exception.code, cm.exception.status, cm.exception.details["reason"], cm.exception.details["original_returned"]),
                                 ("face_safe_unavailable", 409, "models_missing", False), (rid, mode))
            self.assertEqual(self.svc.object_crop(g, "person_1")[1]["face_blur"], "none")   # with blurring off, it works without the model
        finally:
            self.idn.FaceEngine = old
        with self.assertRaises(ServiceError) as cm:
            self.svc.object_crop(g, "person_1", "bogus")
        self.assertEqual(cm.exception.code, "bad_request")

    def test_identity_evidence_made_without_blurring_others_is_not_shown_once_blur_is_back_on(self):
        """The display copy of a person identification run follows the settings at run time — if blurring is turned on afterwards (or the target's face is blurred too), the copy with every face blurred is served. Outbound gives the same picture as the app screen when out_identity is off"""
        import cv2
        rid = self._scene(identity=True, rid="run_v")
        d = self.svc.store.run_dir(rid) / "evidence"
        d.mkdir(parents=True)
        cv2.imwrite(str(d / f"{rid}.e1.jpg"), np.full((40, 60, 3), 200, np.uint8))
        cv2.imwrite(str(d / f"{rid}.e1.anon.jpg"), np.full((40, 60, 3), 0, np.uint8))
        (d / f"{rid}.e1.anon.json").write_text(json.dumps({"faces_blurred": 2, "generated": "run", "main": {"others_blurred": False, "kept_faces": 1}}))
        ev = f"{rid}.e1"
        self.assertEqual(self.svc.evidence_get(ev)[0].name, ev + ".anon.jpg")         # non-target faces are blurred now — that copy is not served
        self.svc.identity_settings({"face_blur": {"app_others": False}, "consent": self.ok("face_unblur")})
        p, info = self.svc.evidence_get(ev)
        self.assertEqual((p.name, info["face_blur"]), (ev + ".jpg", "none"))
        self.assertEqual(self.svc.evidence_get(ev, "outbound")[0].name, ev + ".anon.jpg")   # outbound stays blurred
        self.svc.identity_settings({"face_blur": {"out_identity": False}, "consent": self.ok("face_unblur_identity_out", typed=self.terms.TYPED_CONFIRM)})
        self.assertEqual(self.svc.evidence_get(ev, "outbound")[0].name, ev + ".jpg")       # with blurring off, the same picture as the app screen
        self.svc.identity_settings({"face_blur": {"app_target": True}})               # if the target's face is blurred too, the copy that kept the target's face is not served
        self.assertEqual(self.svc.evidence_get(ev)[0].name, ev + ".anon.jpg")
        self.assertEqual(self.svc.evidence_get(ev, "outbound")[0].name, ev + ".anon.jpg")

    def test_the_worker_blurs_identity_evidence_by_the_settings_of_the_run(self):
        """The worker: the display copy of a person identification run (non-target faces · target face — settings at run time) + a copy with every face blurred + a record of what was blurred. Crop evidence too"""
        from tasks import identity as idn
        from tasks import worker as W
        r = W.Runner.__new__(W.Runner)
        r._face_ctx = (_BlurEng(self.FACES), None, idn)
        frame = lambda: np.full((120, 160, 3), 200, np.uint8)                          # noqa: E731
        t, o = (20, 30), (20, 115)                                                      # one point on the face of the target (person 1) · another person (person 2)
        M = lambda o, t, k, b: {"others_blurred": o, "target_blurred": t, "kept_faces": k, "blurred": b}   # noqa: E731
        for job, kept_t, kept_o, meta in (({"blur_others": True, "blur_target": False}, True, False, M(True, False, 1, 1)),
                                          ({"blur_others": False, "blur_target": False}, True, True, M(False, False, 1, 0)),
                                          ({"blur_others": True, "blur_target": True}, False, False, M(True, True, 0, 2)),
                                          ({"blur_others": False, "blur_target": True}, False, True, M(False, True, 0, 1)),
                                          ({"blur_target": False}, True, False, M(True, False, 1, 1))):   # old jobs (no field) are blurred
            r.job = {"identity": {"person_id": "p", **job}}
            im, anon = r._face_privacy(frame(), [10, 10, 60, 110], True)
            self.assertEqual((im[t][0] > 150, im[o][0] > 150, anon[t][0], anon[o][0], r._anon_meta["main"]), (kept_t, kept_o, 0, 0, meta), job)
        im, anon = r._face_privacy(frame(), [90, 10, 150, 110], False)                 # if the drawn person is not the target, that face is blurred too (blur_others) — the target was not drawn (counted as covered)
        self.assertEqual((im[o][0], r._anon_meta["main"]["kept_faces"], r._anon_meta["main"]["target_blurred"]), (0, 0, True))
        r._face_ctx = (_BlurEng([self.FACES[1]]), None, idn)                           # the target's face was not detected — 0 faces kept, but the target is not covered
        im, anon = r._face_privacy(frame(), [10, 10, 60, 110], True)
        self.assertEqual((int(im[20, 35][0]), r._anon_meta["main"]["kept_faces"], r._anon_meta["main"]["target_blurred"]), (200, 0, False))
        r._face_ctx = (_BlurEng(self.FACES), None, idn)
        r.job = {"identity": {"person_id": "p", "blur_others": True}}
        main, anon, side = r._crop_privacy(frame())                                     # crop evidence: there is no target — treated as non-target faces
        self.assertEqual((main[t][0], anon[o][0], side["main"]), (0, 0, {"others_blurred": True, "target_blurred": True, "kept_faces": 0, "blurred": 2}))
        r.job = {"identity": {"person_id": "p", "blur_others": False}}
        main, _, side = r._crop_privacy(frame())
        self.assertEqual((int(main[t][0]), side["main"]["target_blurred"]), (200, False))   # non-target faces were not blurred — the target was not covered either
        self.assertEqual(r._crop_privacy(np.full((8, 30, 3), 200, np.uint8))[2]["faces_blurred"], 0)   # very small crops (plates) are not fed to the detector
        r.job = {}
        img = frame()
        self.assertEqual((r._face_privacy(img, [10, 10, 60, 110], True), r._crop_privacy(img)), ((img, None), (img, None, None)))   # non-identification runs as is (blurred when served)

    def test_pictures_sent_out_are_blurred_and_a_failed_blur_sends_nothing(self):
        """Pictures sent outside: quick-answer photos (detected faces) · videos go as frames instead of the file when blurred · crops for improving unknowns (after blurring the scene) — if blurring fails, that scene is sent nowhere"""
        import cv2
        from tasks import improve, quick_answer as qa, vlm_verify
        rid = self._scene(identity=False, rid="run_o")
        inp = self.svc.store.get_input(self.svc.get_run(rid)["input_ids"][0])
        dec = lambda b: cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)    # noqa: E731
        self.assertLess(int(dec(qa._images(self.svc, inp, {"mode": "image"}, True)[0][0])[20, 30, 0]), 40)
        self.assertGreater(int(dec(qa._images(self.svc, inp, {"mode": "image"}, False)[0][0])[20, 30, 0]), 150)
        vid = {"kind": "video", "probe": {"duration_s": 5, "decodable": True}, "size_bytes": 1000}
        self.assertEqual([qa._plan(self.svc, vid, "gemini", b)["mode"] for b in (True, False)], ["frames", "video"])
        self.svc._blur_engine, old = None, self.idn.FaceEngine

        def no_models(*a, **k):
            raise self.idn.IdentityError("model_artifact_missing", KO["FaceBlurNoGpu.test_pictures_sent_out_are_blurred_and_a_failed_blur_sends_nothing.no_models.1"], 409)
        self.idn.FaceEngine = no_models
        try:
            with self.assertRaises(ServiceError) as cm:
                qa._images(self.svc, inp, {"mode": "image"}, True)
            self.assertEqual((cm.exception.code, cm.exception.details["original_returned"]), ("face_safe_unavailable", False))
        finally:
            self.idn.FaceEngine = old
        # improving unknowns: a scene where blurring failed is not included — the next target in the same scene does not use the unblurred scene either
        node = {"node_id": "attr", "block": "attribute.clip", "params": {"role_id": "person", "target_type": "person", "conditions": [
            {"condition_id": "beanie", "attribute": "headwear.type", "operator": "equals", "value": "beanie",
             "parts": [{"group": "headwear_style", "label": "a knit beanie", "negate": False}]}]}}
        plan = {"nodes": [node, {"node_id": "match", "block": "match.parent", "params": {"role_id": "person", "match": {"semantics": "strict",
                                                                                                                       "expr": {"op": "condition", "condition_id": "beanie"}}}}]}
        run = self.svc.get_run(rid)
        job = {"improvement_id": "imp_t", "targets": [{"object_id": "person_1", "condition_id": "beanie"}, {"object_id": "person_2", "condition_id": "beanie"}],
               "face_blur": True}
        sent, fails = [], [True]
        old_ask, old_blur, old_put = vlm_verify.ask, self.svc.outbound_blur, self.svc.store_put_improvement

        def blur(img, people=(), force=False):
            if fails[0]:
                raise ServiceError("face_safe_unavailable", KO["FaceBlurNoGpu.test_pictures_sent_out_are_blurred_and_a_failed_blur_sends_nothing.blur.1"], 409, details={"reason": "models_missing", "original_returned": False})
            img[:] = 0
            return {"faces": 1, "heads": 0, "kept": 0}
        vlm_verify.ask = lambda backend, img, claim, timeout=60: (sent.append(int(img.max())), {"answer": "unsure", "reason": "", "model": "m"})[1]
        self.svc.outbound_blur, self.svc.store_put_improvement = blur, lambda j: None
        try:
            improve._vlm_job(self.svc, job, run, plan, ("x", "https://example.invalid/v1", "k", "m"))
            self.assertEqual((sent, [a["answer"] for a in job["answers"]]), ([], ["error", "error"]))   # not a single picture was sent
            fails[0] = False
            job.pop("answers", None)
            improve._vlm_job(self.svc, job, run, plan, ("x", "https://example.invalid/v1", "k", "m"))
            self.assertEqual(sent, [0, 0])                                              # only crops cut from the blurred scene
        finally:
            vlm_verify.ask, self.svc.outbound_blur, self.svc.store_put_improvement = old_ask, old_blur, old_put

    def test_confirmation_blurs_only_what_goes_out(self):
        """Confirmation: crops sent to the external vision model are cut after the scene is blurred (not sent if blurring fails) · this PC's vision model does not blur (processing inside the analysis server)"""
        from tasks import confirm, vlm_verify
        rid = self._scene(identity=False, rid="run_c")
        run = self.svc.get_run(rid)
        send = [{"object_id": "person_1", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [10, 10, 60, 110]},
                {"object_id": "person_2", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [90, 10, 150, 110]}]
        sent, fails = [], [True]

        def blur(img, people=(), force=False):
            if fails[0]:
                raise ServiceError("face_safe_unavailable", KO["FaceBlurNoGpu.test_confirmation_blurs_only_what_goes_out.blur.1"], 409, details={"reason": "models_missing", "original_returned": False})
            img[:] = 0
            return {"faces": 2, "heads": 0, "kept": 0}
        job = lambda: {"job_id": "cfj_t", "state": "running", "done": 0, "yes": 0, "no": 0, "unsure": 0, "error": 0, "skipped": 0, "face_blur": True}   # noqa: E731
        old = (confirm._policy, confirm._state, confirm._append, confirm._put_job, vlm_verify.ask, self.svc.outbound_blur)
        confirm._policy = lambda svc, node: None
        confirm._state = lambda *a, **k: (_ for _ in ()).throw(RuntimeError(KO["FaceBlurNoGpu.test_confirmation_blurs_only_what_goes_out.1"]))
        confirm._append = confirm._put_job = lambda *a, **k: None
        vlm_verify.ask = lambda backend, img, claim, timeout=60: (sent.append(int(img.max())), {"answer": "unsure", "reason": "", "model": "m"})[1]
        self.svc.outbound_blur = blur
        try:
            j = job()
            confirm._ask_all(self.svc, run, j, send, {"c": {"claim": "x"}}, ("x", "https://example.invalid/v1", "k", "m"), {}, "external_vlm")
            self.assertEqual((sent, j["error"]), ([], 2))                                # scenes that could not be blurred are not sent
            fails[0] = False
            confirm._ask_all(self.svc, run, job(), send, {"c": {"claim": "x"}}, ("x", "https://example.invalid/v1", "k", "m"), {}, "external_vlm")
            self.assertEqual(sent, [0, 0])                                              # only crops cut from the blurred scene
            sent.clear()
            fails[0] = True
            confirm._ask_all(self.svc, run, job(), send, {"c": {"claim": "x"}}, ("x", "http://127.0.0.1:8081/v1", "", "m"), {}, "local_vlm")
            self.assertEqual(sent, [200, 200])                                          # this PC's vision model: no blurring (the blur function is not called)
        finally:
            confirm._policy, confirm._state, confirm._append, confirm._put_job, vlm_verify.ask, self.svc.outbound_blur = old

    def _corrupt_plan(self, rid):
        (self.svc.store.plan_dir(f"plan_{rid}") / "r1.json").write_text("{not json", encoding="utf-8")

    def test_a_run_whose_plan_cannot_be_read_is_always_fully_blurred(self):
        """For a run whose plan cannot be read (deleted · broken) it is unknown whether it is person identification — every face is blurred on both the app screen and outbound. The record of a request copy made during a general run
        is not read as the record of an identification run's display copy, so the original is not served"""
        import cv2
        rid = self._scene(identity=False, rid="run_u")
        d = self.svc.store.run_dir(rid) / "evidence"
        d.mkdir(parents=True)
        cv2.imwrite(str(d / f"{rid}.e1.jpg"), np.full((120, 160, 3), 200, np.uint8))
        ev = f"{rid}.e1"
        self.assertEqual(self.svc.evidence_get(ev)[0].name, ev + ".anon.jpg")          # view it once as a general run — a request copy and its record are created
        self._corrupt_plan(rid)
        self.svc.identity_settings({"face_blur": {"app_others": False, "app_general": False}, "consent": self.ok("face_unblur")})   # an unknown run is blurred even with everything off
        self.svc.identity_settings({"face_blur": {"out_identity": False}, "consent": self.ok("face_unblur_identity_out", typed=self.terms.TYPED_CONFIRM)})
        for mode in (None, "outbound", "identity"):
            p, info = self.svc.evidence_get(ev, mode)
            self.assertEqual((p.name, info["face_blur"], info["face_blur_rule"], info["run_kind"], info["identity_run"]),
                             (ev + ".anon.jpg", "all", "unknown_run", "unknown", True), mode)
        (d / f"{ev}.anon.jpg").unlink()
        (d / f"{ev}.anon.json").unlink()
        p, info = self.svc.evidence_get(ev)                                             # without a copy, one is made now (all blurred) — the original is not served
        self.assertEqual((p.name, info["source"], int(__import__("cv2").imread(str(p))[25, 35, 0]) < 40), (ev + ".anon.jpg", "generated", True))
        img, info = self._crop(rid, "person_1")                                         # crops are fully blurred too (the target is unknown)
        self.assertEqual((int(img[20, 25, 0]) < 40, info["face_blur"], info["face_blur_rule"]), (True, "all", "unknown_run"))

    def test_turning_target_blur_on_hides_a_target_whose_face_was_not_detected(self):
        """A display copy in which the target's face was not detected (0 faces kept, head area unchanged) — after switching to blurring the target too, that copy is not served"""
        import cv2
        from tasks import identity as idn
        from tasks import worker as W
        rid = self._scene(identity=True, rid="run_h")
        r = W.Runner.__new__(W.Runner)
        r._face_ctx = (_BlurEng([self.FACES[1]]), None, idn)                            # only the other person's face is detected
        r.job = {"identity": {"person_id": "p", "blur_others": True, "blur_target": False}}
        im, anon = r._face_privacy(np.full((120, 160, 3), 200, np.uint8), [10, 10, 60, 110], True)
        d = self.svc.store.run_dir(rid) / "evidence"
        d.mkdir(parents=True)
        ev = f"{rid}.e2"
        cv2.imwrite(str(d / f"{ev}.jpg"), im)
        cv2.imwrite(str(d / f"{ev}.anon.jpg"), anon)
        (d / f"{ev}.anon.json").write_text(json.dumps(r._anon_meta))
        self.assertEqual(self.svc.evidence_get(ev)[0].name, ev + ".jpg")               # default (target face kept): the display copy
        self.svc.identity_settings({"face_blur": {"app_target": True}})
        p, info = self.svc.evidence_get(ev)
        self.assertEqual((p.name, info["face_blur"], int(cv2.imread(str(p))[20, 35, 0]) < 40), (ev + ".anon.jpg", "all", True))

    def test_turning_blur_on_during_a_job_blurs_the_next_picture_sent(self):
        """Improving unknowns and external vision model confirmation started with blurring off — if blurring is turned back on while they run, the next crop sent is blurred (scenes already read too)"""
        from tasks import confirm, improve, vlm_verify
        rid = self._scene(identity=False, rid="run_f")
        run = self.svc.get_run(rid)
        node = {"node_id": "attr", "block": "attribute.clip", "params": {"role_id": "person", "target_type": "person", "conditions": [
            {"condition_id": "beanie", "attribute": "headwear.type", "operator": "equals", "value": "beanie",
             "parts": [{"group": "headwear_style", "label": "a knit beanie", "negate": False}]}]}}
        plan = {"nodes": [node, {"node_id": "match", "block": "match.parent", "params": {"role_id": "person", "match": {"semantics": "strict",
                                                                                                                       "expr": {"op": "condition", "condition_id": "beanie"}}}}]}
        flip, sent = {"on": False}, []
        old_pol, old_ask, old_put = self.svc.face_blur_policy, vlm_verify.ask, self.svc.store_put_improvement

        def ask(backend, img, claim, timeout=60):
            sent.append(int(img.min()))                                                 # 0 if the face area is covered
            flip["on"] = True                                                           # after the first crop was sent, the user turned blurring back on
            return {"answer": "unsure", "reason": "", "model": "m"}
        self.svc.face_blur_policy = lambda: {**old_pol(), "out_general": flip["on"]}
        vlm_verify.ask, self.svc.store_put_improvement = ask, (lambda j: None)
        old_c = (confirm._policy, confirm._state, confirm._append, confirm._put_job)
        confirm._policy = lambda svc, node: None
        confirm._state = lambda *a, **k: (_ for _ in ()).throw(RuntimeError(KO["FaceBlurNoGpu.test_turning_blur_on_during_a_job_blurs_the_next_picture_sent.1"]))
        confirm._append = confirm._put_job = lambda *a, **k: None
        try:
            job = {"improvement_id": "imp_f", "face_blur": False,
                   "targets": [{"object_id": "person_1", "condition_id": "beanie"}, {"object_id": "person_2", "condition_id": "beanie"}]}
            improve._vlm_job(self.svc, job, run, plan, ("x", "https://example.invalid/v1", "k", "m"))
            self.assertEqual(sent, [200, 0])                                            # the second comes from the blurred scene
            sent.clear()
            flip["on"] = False
            cj = {"job_id": "cfj_f", "state": "running", "done": 0, "yes": 0, "no": 0, "unsure": 0, "error": 0, "skipped": 0, "face_blur": False}
            send = [{"object_id": "person_1", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [10, 10, 60, 110]},
                    {"object_id": "person_2", "condition_id": "c", "frame_ref": {"frame_index": 0}, "bbox": [90, 10, 150, 110]}]
            confirm._ask_all(self.svc, run, cj, send, {"c": {"claim": "x"}}, ("x", "https://example.invalid/v1", "k", "m"), {}, "external_vlm")
            self.assertEqual(sent, [200, 0])
        finally:
            self.svc.face_blur_policy, vlm_verify.ask, self.svc.store_put_improvement = old_pol, old_ask, old_put
            confirm._policy, confirm._state, confirm._append, confirm._put_job = old_c

    def test_sending_the_same_unblur_again_needs_no_new_consent(self):
        """Sending a class that is already unblurred again gives the same result — consent is not asked again, and other changes sent with it go through. If pending (consent of an old version), re-consent is needed"""
        self.svc.identity_settings({"face_blur": {"app_general": False}, "consent": self.ok("face_unblur")})
        n = len(self.svc.identity_audit()["audit"])
        out = self.svc.identity_settings({"face_blur": {"app_general": False, "app_target": True}})
        self.assertEqual((out["identity"]["face_blur"]["categories"]["app_general"]["blur"], out["identity"]["blur_target"]), (False, True))
        self.assertEqual([x["event"] for x in self.svc.identity_audit()["audit"][:len(self.svc.identity_audit()["audit"]) - n]], ["settings_changed"])   # no new 'off' entry
        p = self.root / "identity" / "settings.json"
        s = json.loads(p.read_text(encoding="utf-8"))
        s["face_unblur_general_consent"]["terms_version"] = "v0.2"
        p.write_text(json.dumps(s), encoding="utf-8")
        with self.assertRaises(ServiceError) as cm:
            self.svc.identity_settings({"face_blur": {"app_general": False}})
        self.assertEqual(cm.exception.code, "consent_required")

    def test_crops_of_a_past_identity_run_keep_the_blur_it_was_run_with(self):
        """Crops of a person identification run: if non-target faces were blurred at run time, they are blurred even if blurring is turned off now (the off setting applies from later runs on — same as evidence pictures)"""
        rid = self._scene(identity=True, rid="run_rt")
        jp = self.svc.store.run_dir(rid) / "job.json"
        jp.write_text(json.dumps({"identity": {"person_id": "p", "blur_others": True, "blur_target": False}}), encoding="utf-8")
        self.svc.identity_settings({"face_blur": {"app_others": False}, "consent": self.ok("face_unblur")})
        self.assertLess(int(self._crop(rid, "person_2")[0][20, 30, 0]), 40)            # blurred at run time — stays blurred
        jp.write_text(json.dumps({"identity": {"person_id": "p", "blur_others": False, "blur_target": False}}), encoding="utf-8")
        self.assertGreater(int(self._crop(rid, "person_2")[0][20, 30, 0]), 150)        # not blurred at run time either — follows the current settings
        jp.unlink()
        self.assertLess(int(self._crop(rid, "person_1")[0][20, 25, 0]), 40)            # if the run-time settings are unknown, the target is blurred too

    def test_blurred_copies_cover_the_heads_of_later_appearances_and_open_vocabulary_people(self):
        """Blurred copies made at request time: the head areas of other appearance segments in a video (evidence with only a track_ref) and of people with an open-vocabulary label ('worker') are covered too"""
        run = {"run_id": "run_s", "result": {"data": {"items": [
            {"kind": "detection", "object_ref": {"object_id": "w_1"}, "track_ref": {"track_id": "t1"}, "role_id": "w", "label": "worker", "bbox": [0, 0, 5, 5],
             "frame_ref": {"frame_index": 3}}]}}}
        refs = [{"evidence_id": "run_s.e3", "bbox": [10, 10, 60, 110], "track_ref": {"track_id": "t1"}},
                {"evidence_id": "run_s.e4", "bbox": [20, 20, 40, 40], "track_ref": {"track_id": "t9"}}]
        old = (self.svc.store.get_run, self.svc.store.evidence_refs, self.svc._plan_of)
        self.svc.store.get_run = lambda rid: run
        self.svc.store.evidence_refs = lambda rid: refs
        self.svc._plan_of = lambda rid: {"nodes": [{"block": "attribute.clip", "params": {"role_id": "w", "target_type": "person"}}]}
        try:
            self.assertEqual((self.svc._person_boxes("run_s", "run_s.e3"), self.svc._person_boxes("run_s", "run_s.e4")), ([[10, 10, 60, 110]], []))
        finally:
            self.svc.store.get_run, self.svc.store.evidence_refs, self.svc._plan_of = old

    def test_quick_answer_keeps_the_blur_it_was_quoted_with(self):
        """Quick answer: if blurring was chosen at quote time, it is sent blurred even if blurring is turned off right before sending"""
        import base64
        import cv2
        import llm_router
        from tasks import quick_answer as qa
        rid = self._scene(identity=False, rid="run_q")
        inp = self.svc.store.get_input(self.svc.get_run(rid)["input_ids"][0])
        got = []

        class R:
            def json(self):
                return {"choices": [{"message": {"content": KO["FaceBlurNoGpu.test_quick_answer_keeps_the_blur_it_was_quoted_with.R.json.1"]}}], "usage": {}}
        old_post, old_pol = llm_router.post_chat, self.svc.face_blur_policy
        llm_router.post_chat = lambda backend, body, route, timeout: (got.append(body), (R(), backend))[1]
        self.svc.face_blur_policy = lambda: {**old_pol(), "out_general": False}           # blurring turned off after the quote
        try:
            rec = {"quick_answer_id": "qa_t", "mode": "image", "face_blur": True, "text": KO["FaceBlurNoGpu.test_quick_answer_keeps_the_blur_it_was_quoted_with.1"], "provider_model": "m"}
            qa._run(self.svc, rec, ("x", "https://api.openai.com/v1/chat/completions", "k", "m"), inp)
            url = got[0]["messages"][1]["content"][1]["image_url"]["url"]
            img = cv2.imdecode(np.frombuffer(base64.b64decode(url.split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual((rec["state"], int(img[20, 30, 0]) < 40), ("succeeded", True))
        finally:
            llm_router.post_chat, self.svc.face_blur_policy = old_post, old_pol

    def test_without_the_face_detection_model_nothing_that_needs_blurring_is_shown_or_sent(self):
        """A device without the face detection model: the status says so, evidence pictures that must be blurred give 409 (the original is not given), and the quick answer reports that it is unavailable"""
        import cv2
        from tasks import quick_answer as qa
        empty = self.root / "no_models"
        empty.mkdir()
        old_env, old_backend = os.environ.get("EFANTAS_FACE_MODELS"), qa._backend
        os.environ["EFANTAS_FACE_MODELS"] = str(empty)
        self.svc._blur_engine = None
        qa._backend = lambda: (("x", "https://api.openai.com/v1/chat/completions", "k", "m"), None)
        try:
            self.assertFalse(self.svc.identity_status()["identity"]["face_blur"]["detector_ready"])
            rid = self._scene(identity=False, rid="run_n")
            d = self.svc.store.run_dir(rid) / "evidence"
            d.mkdir(parents=True)
            cv2.imwrite(str(d / f"{rid}.e1.jpg"), np.full((40, 60, 3), 200, np.uint8))
            with self.assertRaises(ServiceError) as cm:
                self.svc.evidence_get(f"{rid}.e1")
            self.assertEqual((cm.exception.code, cm.exception.details["reason"], cm.exception.details["original_returned"]), ("face_safe_unavailable", "models_missing", False))
            inp = self.svc.get_run(rid)["input_ids"][0]
            q = qa.quote(self.svc, inp, KO["FaceBlurNoGpu.test_without_the_face_detection_model_nothing_that_needs_blurring_is_shown_or_sent.1"])
            self.assertEqual((q["available"], KO["FaceBlurNoGpu.test_without_the_face_detection_model_nothing_that_needs_blurring_is_shown_or_sent.2"] in q["why_unavailable"]), (False, True))
        finally:
            qa._backend = old_backend
            if old_env is None:
                os.environ.pop("EFANTAS_FACE_MODELS", None)
            else:
                os.environ["EFANTAS_FACE_MODELS"] = old_env

    def test_mcp_rewrites_every_picture_address_it_hands_out(self):
        """MCP: every picture URL in a response (crop_uri · thumb_url — down to the improvement records) follows the outbound-picture rule"""
        mcp = (Path(__file__).resolve().parents[1] / "mcp_server.py").read_text(encoding="utf-8")
        ns = {}
        for fn in ("_outbound", "_outbound_urls"):
            src = mcp.split("def " + fn + "(", 1)[1].split("\n\n\n", 1)[0]
            exec("def " + fn + "(" + src, ns)                                            # noqa: S102 — only the functions of this file (no server is started)
        d = {"data": {"targets": [{"crop_uri": "/api/v1/runs/r/objects/o/crop.jpg"}], "records": [{"targets": [{"crop_uri": "/api/v1/runs/r/objects/p/crop.jpg?face_safe=app"}]}]},
             "rows": [{"thumb_url": "/api/events/7/thumb.jpg", "other": "/api/x"}]}
        ns["_outbound_urls"](d)
        self.assertEqual((d["data"]["targets"][0]["crop_uri"], d["data"]["records"][0]["targets"][0]["crop_uri"], d["rows"][0]["thumb_url"], d["rows"][0]["other"]),
                         ("/api/v1/runs/r/objects/o/crop.jpg?face_safe=outbound", "/api/v1/runs/r/objects/p/crop.jpg?face_safe=outbound",
                          "/api/events/7/thumb.jpg?face_safe=outbound", "/api/x"))
        for tool in ("def query_logs", "def get_feedback", "def get_run_confirmation", "def get_improvements", "def get_improvement(", "def start_improvement"):
            self.assertIn("_outbound_urls(", mcp.split(tool, 1)[1].split("@mcp.tool", 1)[0], tool)

    def test_a_target_in_someone_elses_frame_is_covered_only_when_others_are(self):
        """Video evidence that does not draw the target (another person's representative frame) may still contain the target — if non-target faces were not blurred, the target was not covered either"""
        import cv2
        from tasks import identity as idn
        from tasks import worker as W
        rid = self._scene(identity=True, rid="run_o2")
        r = W.Runner.__new__(W.Runner)
        r._face_ctx = (_BlurEng(self.FACES), None, idn)
        r.job = {"identity": {"person_id": "p", "blur_others": False, "blur_target": False}}
        im, anon = r._face_privacy(np.full((120, 160, 3), 200, np.uint8), [90, 10, 150, 110], False)   # another person (person 2) was drawn — the target (person 1) is in the frame too
        self.assertEqual(r._anon_meta["main"]["target_blurred"], False)
        d = self.svc.store.run_dir(rid) / "evidence"
        d.mkdir(parents=True)
        ev = f"{rid}.e3"
        cv2.imwrite(str(d / f"{ev}.jpg"), im)
        cv2.imwrite(str(d / f"{ev}.anon.jpg"), anon)
        (d / f"{ev}.anon.json").write_text(json.dumps(r._anon_meta))
        self.svc.identity_settings({"face_blur": {"app_others": False}, "consent": self.ok("face_unblur")})
        self.assertEqual(self.svc.evidence_get(ev)[0].name, ev + ".jpg")               # a setting with blurring of other people off — that copy is used
        self.svc.identity_settings({"face_blur": {"app_target": True}})               # the target is set to be blurred — the copy that kept the target's face is not served
        p, info = self.svc.evidence_get(ev)
        self.assertEqual((p.name, int(cv2.imread(str(p))[20, 30, 0]) < 40), (ev + ".anon.jpg", True))
        R = W.Runner._main_record
        self.assertEqual([R({"blur_others": o, "blur_target": t}, {"kept": 0, "faces": 0, "heads": 0}, h)["target_blurred"]
                          for o, t, h in ((True, False, False), (False, True, False), (False, True, True), (True, False, True), ({}, None, False))],
                         [True, False, True, False, True])                              # if drawn, the target blur setting; otherwise the same as non-target faces (old jobs are blurred)

    def test_crop_header_does_not_claim_all_faces_when_the_target_is_kept(self):
        """The blur flag of a crop: with a setting that keeps the target, it is not all even when the target's face was not detected (same rule as evidence pictures)"""
        rid = self._scene(identity=True, rid="run_k")
        self.svc._blur_engine = _BlurEng([self.FACES[1]])                               # the target's face is not detected
        img, info = self._crop(rid, "person_1")
        self.assertEqual((info["face_blur"], int(img[10, 25, 0]) > 150), ("partial", True))   # the target's head area is unchanged — it does not say 'all'
        self.assertEqual(self._crop(rid, "person_1", "strict")[1]["face_blur"], "all")
        (self.svc.store.run_dir(rid) / "job.json").write_text(json.dumps({"identity": {"person_id": "p", "blur_others": False, "blur_target": False}}))
        self.svc.identity_settings({"face_blur": {"app_others": False, "app_target": True}, "consent": self.ok("face_unblur")})
        self.svc._blur_engine = _BlurEng([])                                            # nothing to blur at all — 'none' even with a setting that blurs only the target (same rule as evidence pictures)
        rid2 = self._scene(identity=True, rid="run_k2")
        (self.svc.store.run_dir(rid2) / "job.json").write_text(json.dumps({"identity": {"person_id": "p", "blur_others": False, "blur_target": False}}))
        items = self.svc.store.get_run(rid2)["result"]["data"]["items"]
        run2 = self.svc.store.get_run(rid2)
        run2["result"]["data"]["items"] = [it for it in items if not (it.get("kind") == "attribute")]   # a scene without the searched target
        self.svc.store.put_run(run2)
        self.assertEqual(self._crop(rid2, "person_2")[1]["face_blur"], "none")

    def test_identity_review_note_follows_the_crop_rule(self):
        """The person-confirmation note of an identification run: the same rule as crops — if blurred at run time, it says they are shown blurred even if turned off now"""
        from tasks import confirm
        rid = self._scene(identity=True, rid="run_n2")
        run = self.svc.get_run(rid)
        node = {"params": {"about": "object", "conditions": []}}
        meths = lambda: confirm._methods(self.svc, run, node, [], plan_nodes=[{"block": "identity.face"}], local_status={"available": False, "why": "x"},   # noqa: E731
                                         backend_why=(None, "x"))
        u = meths()[0]
        self.assertEqual((u["face_blur"]["applied"], u["face_blur"]["note"].id), (True, "identity.face_blur.review_note_identity"))
        self.svc.identity_settings({"face_blur": {"app_others": False}, "consent": self.ok("face_unblur")})
        self.assertTrue(meths()[0]["face_blur"]["applied"])                             # this run ran with other people blurred — stays blurred
        (self.svc.store.run_dir(rid) / "job.json").write_text(json.dumps({"identity": {"person_id": "p", "blur_others": False, "blur_target": False}}))
        u = meths()[0]                                                                  # this run ran without blurring other people and it is still off — it does not say it blurs
        self.assertEqual((u["face_blur"]["applied"], u["face_blur"]["note"].id), (False, "identity.face_blur.review_off"))
        self.assertGreater(int(self._crop(rid, "person_2")[0][20, 30, 0]), 150)
        g = self._scene(identity=False, rid="run_n3")
        u = confirm._methods(self.svc, self.svc.get_run(g), node, [], plan_nodes=[], local_status={"available": False, "why": "x"}, backend_why=(None, "x"))[0]
        self.assertEqual((u["face_blur"]["applied"], u["face_blur"]["note"].id), (True, "identity.face_blur.review_note"))

    def test_old_request_copies_are_made_again_and_unknown_runs_treat_every_box_as_a_person(self):
        """When the method version of request copies changes, they are made again (old copies lacked the head areas of other appearance segments and roles) · if the plan cannot be read, every detection is a person candidate"""
        import cv2
        from tasks import service as S
        rid = self._scene(identity=False, rid="run_v2")
        d = self.svc.store.run_dir(rid) / "evidence"
        d.mkdir(parents=True)
        ev = f"{rid}.e1"
        cv2.imwrite(str(d / f"{ev}.jpg"), np.full((120, 160, 3), 200, np.uint8))
        cv2.imwrite(str(d / f"{ev}.anon.jpg"), np.full((120, 160, 3), 123, np.uint8))
        (d / f"{ev}.anon.json").write_text(json.dumps({"faces_blurred": 0, "heads_blurred": 0, "generated": "request", "v": S.FACE_SAFE_V - 1}))
        p, info = self.svc.evidence_get(ev)
        self.assertEqual((info["source"], json.loads((d / f"{ev}.anon.json").read_text())["v"], int(cv2.imread(str(p))[60, 80, 0]) > 150), ("generated", S.FACE_SAFE_V, True))
        run = {"run_id": "run_x", "result": {"data": {"items": [
            {"kind": "detection", "object_ref": {"object_id": "c_1"}, "role_id": "car", "label": "car", "bbox": [1, 1, 50, 50], "frame_ref": {"frame_index": 0}}]}}}
        old = (self.svc.store.get_run, self.svc.store.evidence_refs, self.svc._plan_of)
        self.svc.store.get_run, self.svc.store.evidence_refs, self.svc._plan_of = (lambda r: run), (lambda r: [{"evidence_id": "run_x.e1", "frame_index": 0}]), (lambda r: None)
        try:
            self.assertEqual(self.svc._person_boxes("run_x", "run_x.e1"), [[1, 1, 50, 50]])   # when unknown, the top of a car box is covered too (erring toward more blurring)
        finally:
            self.svc.store.get_run, self.svc.store.evidence_refs, self.svc._plan_of = old

    def test_a_deeply_nested_job_file_means_blur_everything(self):
        rid = self._scene(identity=True, rid="run_j")
        (self.svc.store.run_dir(rid) / "job.json").write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
        self.assertEqual(self.svc._run_blur(rid), {"blur_others": True, "blur_target": True})
        side = self.root / "deep.anon.json"                                             # the side record too — deep nesting is treated as absent (it goes to the all-blurred copy or 409)
        side.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
        self.assertIsNone(self.svc._side(side))

    def test_crops_of_a_run_whose_plan_cannot_be_read_cover_every_box_head(self):
        """Crops of a run whose plan cannot be read: the head areas of people with an open-vocabulary label ('worker') are covered too (even when no face is detected)"""
        rid = self._scene(identity=False, rid="run_w")
        run = self.svc.store.get_run(rid)
        for it in run["result"]["data"]["items"]:
            it.update(label="worker", role_id="w")
        self.svc.store.put_run(run)
        self._corrupt_plan(rid)
        self.svc._blur_engine = _BlurEng([])                                            # no face is detected at all
        img, info = self._crop(rid, "person_1")
        self.assertEqual((int(img[5, 20, 0]) < 40, info["heads_blurred"] >= 1, info["face_blur"], info["face_blur_rule"]), (True, True, "all", "unknown_run"))

    def test_blur_detection_also_looks_at_a_twice_enlarged_picture(self):
        """Detection for blurring also searches pictures with a long side of 1280 or less enlarged twofold (small faces), and maps boxes back to the original coordinates. Detection for person identification verdicts (no upscale) is unchanged"""
        import cv2
        from tasks import identity as idn
        seen = []

        class Det:                                                                       # stands in for YuNet — records the size of each picture it gets, and returns one face only in the doubled picture
            def setInputSize(self, size):
                pass

            def detect(self, im):
                seen.append(im.shape[1])
                if im.shape[1] != 320:
                    return None, None
                return None, np.array([[40, 20, 20, 20] + [0] * 10 + [0.9]], np.float32)
        eng = idn.FaceEngine.__new__(idn.FaceEngine)
        eng.cv2, eng.det = cv2, Det()
        img = np.zeros((90, 160, 3), np.uint8)
        self.assertEqual((eng.detect(img), seen), ([], [160]))                          # a small picture: once as is (nothing to shrink)
        seen.clear()
        f = eng.detect(img, upscale=True)
        self.assertEqual((seen, [x["bbox"] for x in f]), ([160, 320], [[20, 10, 30, 20]]))   # the box found at double size (320) mapped back to the original coordinates
        seen.clear()
        big = np.zeros((1300, 2000, 3), np.uint8)
        eng.detect(big, sides=(1280,), upscale=True)
        self.assertEqual(seen, [1280])                                                  # pictures with a long side over 1280 are not enlarged

    def test_a_finished_run_leaves_no_raw_work_frames(self):
        """The worker's raw frames (runs/<id>/work) are deleted however the run ends — including those the worker could not delete because it was killed"""
        self.svc.store.put_run({"run_id": "run_w", "state": "running", "node_states": []})
        w = self.svc.store.run_dir("run_w") / "work"
        w.mkdir(parents=True)
        (w / "f1.jpg").write_bytes(b"RAW")
        self.svc._finish(self.svc.store.get_run("run_w"), "failed", error={"code": "timeout", "message": "x", "retryable": True})
        self.assertFalse(w.exists())

    def test_served_consent_texts_and_mcp_follow_the_outbound_rule(self):
        terms = self.terms
        self.assertEqual((terms.CONSENTS["face_unblur"]["appendix"], terms.CONSENTS["face_unblur_identity_out"]["appendix"],
                          terms.CONSENTS["face_unblur_identity_out"]["typed"]), ("A-6", "A-7", terms.TYPED_CONFIRM))
        mcp = (Path(__file__).resolve().parents[1] / "mcp_server.py").read_text(encoding="utf-8")
        img = mcp.split("def get_evidence_image", 1)[1].split("@mcp.tool", 1)[0]
        self.assertIn('params={"face_safe": "outbound"}', img)
        self.assertNotIn('"identity"}', img)
        for fn in ("def get_improvements", "def get_improvement(", "def start_improvement"):
            self.assertIn("_outbound_urls(", mcp.split(fn, 1)[1].split("@mcp.tool", 1)[0], fn)
        src = mcp.split("def _outbound", 1)[1].split("\n\n\n", 1)[0]
        ns = {}
        exec("def _outbound" + src, ns)                                                 # noqa: S102 — only one function of this file (no server is started)
        self.assertEqual([ns["_outbound"](u) for u in ("/a.jpg", "/a.jpg?x=1", "/a.jpg?face_safe=identity&x=1", "/a.jpg?face_safe=1")],
                         ["/a.jpg?face_safe=outbound", "/a.jpg?x=1&face_safe=outbound", "/a.jpg?x=1&face_safe=outbound", "/a.jpg?face_safe=outbound"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
