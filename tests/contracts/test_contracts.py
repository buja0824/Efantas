"""Validate the versioned wire contracts and their synthetic handoff examples.

Run from the repository root:
    python -m unittest discover -s tests/contracts -p 'test_*.py' -v

These checks validate JSON structure and documented field constraints. Runtime
checks such as graph cycles, matching IDs, port compatibility, and three-valued
predicate evaluation remain the execution service's responsibility.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012


ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "contracts" / "v0"
EXAMPLES = CONTRACTS / "examples"
URN_PREFIX = "urn:efantas:contracts:v0:"


def _reject_external_reference(uri: str) -> Resource:
    """Never download or read an undeclared schema during contract checks."""
    raise NoSuchResource(ref=uri)


def _walk_refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"$ref", "$dynamicRef"}:
                yield item
            else:
                yield from _walk_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_refs(item)


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = {
            path.name.removesuffix(".schema.json"): json.loads(
                path.read_text(encoding="utf-8")
            )
            for path in sorted(CONTRACTS.glob("*.schema.json"))
        }
        if not cls.schemas:
            raise AssertionError("No contract schemas were found")
        cls.registry = Registry(retrieve=_reject_external_reference).with_resources(
            (
                schema["$id"],
                Resource.from_contents(schema, default_specification=DRAFT202012),
            )
            for schema in cls.schemas.values()
        )
        cls.validators = {
            name: Draft202012Validator(
                schema, registry=cls.registry, format_checker=FormatChecker()
            )
            for name, schema in cls.schemas.items()
        }
        cls.manifest = json.loads((EXAMPLES / "index.json").read_text(encoding="utf-8"))
        cls.fixtures = {}
        for entry in cls.manifest["fixtures"]:
            relative = Path(entry["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise AssertionError(f"Invalid example path: {relative}")
            if entry["path"] in cls.fixtures:
                raise AssertionError(f"Duplicate example: {entry['path']}")
            cls.fixtures[entry["path"]] = (
                entry["schema"],
                json.loads((EXAMPLES / relative).read_text(encoding="utf-8")),
            )

    def fixture(self, name):
        """Return a fresh, baseline-validated example for mutation checks."""
        schema, value = self.fixtures[name]
        self.validators[schema].validate(value)
        return schema, copy.deepcopy(value)

    def assert_rejected(self, schema, value):
        with self.assertRaises(ValidationError):
            self.validators[schema].validate(value)

    def test_schemas_are_valid_draft_2020_12(self):
        ids = set()
        for name, schema in self.schemas.items():
            with self.subTest(schema=name):
                self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
                self.assertEqual(schema["$id"], URN_PREFIX + name)
                self.assertNotIn(schema["$id"], ids)
                ids.add(schema["$id"])
                Draft202012Validator.check_schema(schema)

    def test_all_references_resolve_locally(self):
        for name, schema in self.schemas.items():
            resolver = self.registry.resolver(base_uri=schema["$id"])
            for reference in _walk_refs(schema):
                with self.subTest(schema=name, reference=reference):
                    self.assertTrue(
                        reference.startswith("#") or reference.startswith(URN_PREFIX),
                        f"External schema reference: {reference}",
                    )
                    resolver.lookup(reference)

    def test_unknown_references_cannot_use_network_or_local_files(self):
        for uri in (
            "https://example.invalid/schema.json",
            "file:///tmp/undeclared.schema.json",
            URN_PREFIX + "undeclared",
        ):
            with self.subTest(uri=uri), self.assertRaises(NoSuchResource):
                self.registry.get_or_retrieve(uri)

    def test_manifest_covers_every_example(self):
        self.assertTrue(self.fixtures, "The handoff needs executable examples")
        self.assertIs(self.manifest["synthetic"], True)
        self.assertIs(self.manifest["not_execution_evidence"], True)
        actual = {
            path.relative_to(EXAMPLES).as_posix()
            for path in EXAMPLES.rglob("*.json")
            if path != EXAMPLES / "index.json"
        }
        self.assertEqual(set(self.fixtures), actual)
        for entry in self.manifest["fixtures"]:
            with self.subTest(example=entry["path"]):
                self.assertIn(entry["schema"], self.schemas)
                self.assertTrue(entry["purpose"].strip())

    def test_all_published_examples_validate(self):
        for name, (schema, value) in self.fixtures.items():
            with self.subTest(example=name):
                self.validators[schema].validate(value)

    def test_example_block_parameter_schemas_are_valid(self):
        for name, (schema, value) in self.fixtures.items():
            if schema != "block":
                continue
            with self.subTest(example=name):
                Draft202012Validator.check_schema(value["params_schema"])
                for reference in _walk_refs(value["params_schema"]):
                    self.assertTrue(
                        reference.startswith("#") or reference.startswith(URN_PREFIX),
                        f"External parameter-schema reference: {reference}",
                    )

    def test_people_example_references_are_consistent(self):
        # This checks the handoff examples, not arbitrary server records.
        _, task = self.fixture("people.task.json")
        _, plan = self.fixture("people.plan.json")
        _, run = self.fixture("people.run.json")
        _, data = self.fixture("people.data.json")
        _, evidence = self.fixture("people.evidence.json")
        self.assertEqual(task["task_id"], plan["task_id"])
        self.assertEqual(task["task_id"], run["task_id"])
        self.assertEqual(plan["plan_id"], run["plan_id"])
        self.assertEqual(plan["plan_revision"], run["plan_revision"])
        input_ids = [item["input_id"] for item in task["inputs"]]
        self.assertEqual(input_ids, [item["input_id"] for item in plan["inputs"]])
        self.assertEqual(input_ids, run["input_ids"])
        self.assertIn(evidence["input_id"], input_ids)
        self.assertEqual(run["run_id"], evidence["run_id"])
        self.assertEqual(run["run_id"], data["run_id"])
        self.assertEqual(data, run["result"]["data"])
        self.assertIn(evidence["evidence_id"], run["result"]["evidence_ids"])
        self.assertEqual(evidence["uri"], "/api/v1/evidence/" + evidence["evidence_id"])
        blocks = {
            value["block_id"]: value
            for schema, value in self.fixtures.values()
            if schema == "block"
        }
        for node in plan["nodes"]:
            if node["block"] not in blocks:
                continue
            with self.subTest(node=node["node_id"]):
                block = blocks[node["block"]]
                self.assertEqual(node["block_version"], block["block_version"])
                Draft202012Validator(
                    block["params_schema"],
                    registry=self.registry,
                    format_checker=FormatChecker(),
                ).validate(node["params"])

    def test_people_example_snapshot_hashes_match_published_bytes(self):
        # These fixture snapshots hash the exact UTF-8 file bytes, including
        # the final newline. This is not a new runtime canonicalization rule.
        _, plan = self.fixture("people.plan.json")
        _, run = self.fixture("people.run.json")
        self.assertEqual(
            plan["task_sha256"],
            hashlib.sha256((EXAMPLES / "people.task.json").read_bytes()).hexdigest(),
        )
        self.assertEqual(
            run["plan_sha256"],
            hashlib.sha256((EXAMPLES / "people.plan.json").read_bytes()).hexdigest(),
        )

    def test_count_examples_preserve_frame_when_no_objects_exist(self):
        # Validate the published wiring only; the server validates new plans.
        _, block = self.fixture("count.block.json")
        frame_port = next(port for port in block["inputs"] if port["name"] == "frame")
        self.assertEqual(frame_port["type"], "frame")
        self.assertIs(frame_port["required"], True)
        for name in ("people.plan.json", "needs_setup.plan.json"):
            with self.subTest(example=name):
                _, plan = self.fixture(name)
                source = next(node for node in plan["nodes"] if node["block"] == "source.image")
                count = next(node for node in plan["nodes"] if node["block"] == "aggregate.count")
                self.assertIn(
                    {
                        "from": {"node_id": source["node_id"], "port": "frame"},
                        "to": {"node_id": count["node_id"], "port": "frame"},
                    },
                    plan["edges"],
                )

    def test_unknown_spec_versions_are_rejected(self):
        checked = set()
        for name, (schema, _) in self.fixtures.items():
            if schema in checked:
                continue
            _, value = self.fixture(name)
            if "spec_version" not in value:
                continue
            with self.subTest(schema=schema):
                value["spec_version"] = f"efantas.{schema}/v999"
                self.assert_rejected(schema, value)
                checked.add(schema)
        self.assertTrue({"task", "plan", "run", "evidence", "block"} <= checked)

    def test_misspelled_root_fields_are_rejected(self):
        for name, (schema, _) in self.fixtures.items():
            with self.subTest(example=name):
                _, value = self.fixture(name)
                value["misspelled_filed"] = "must not silently disappear"
                self.assert_rejected(schema, value)

    def test_malformed_timestamp_is_rejected(self):
        schema, value = self.fixture("people.run.json")
        value["created_at"] = "2026-99-45T24:90:00Z"
        self.assert_rejected(schema, value)

    def test_failed_run_requires_error(self):
        schema, value = self.fixture("failed.run.json")
        del value["error"]
        self.assert_rejected(schema, value)

    def test_terminal_run_requires_finish_time(self):
        for name in ("people.run.json", "failed.run.json", "cancelled.run.json"):
            with self.subTest(example=name):
                schema, value = self.fixture(name)
                del value["finished_at"]
                self.assert_rejected(schema, value)

    def test_active_run_cannot_report_finished(self):
        for state in ("queued", "preparing", "running", "cancelling"):
            with self.subTest(state=state):
                schema, value = self.fixture("people.run.json")
                value["state"] = state
                value.pop("result")
                self.assert_rejected(schema, value)
                del value["finished_at"]
                self.validators[schema].validate(value)

    def test_cancellation_cannot_report_complete_result(self):
        schema, value = self.fixture("people.run.json")
        value["state"] = "cancelled"
        self.assert_rejected(schema, value)
        value["result"]["complete"] = False
        self.validators[schema].validate(value)

    def test_success_requires_complete_result(self):
        schema, value = self.fixture("people.run.json")
        value["result"]["complete"] = False
        self.assert_rejected(schema, value)
        del value["result"]
        self.assert_rejected(schema, value)

    def test_input_loss_is_not_user_cancellation(self):
        schema, value = self.fixture("failed.run.json")
        value["state"] = "interrupted"
        value["error"]["code"] = "input_lost"
        self.validators[schema].validate(value)
        del value["error"]
        self.assert_rejected(schema, value)

    def test_conditions_require_explicit_match_semantics(self):
        schema, value = self.fixture("outfit.task.json")
        del value["match"]
        self.assert_rejected(schema, value)

    def test_output_requires_explicit_target_role(self):
        for name, role_id in (
            ("people.task.json", "person"),
            ("plate.task.json", "car"),
            ("outfit.task.json", "person"),
        ):
            with self.subTest(example=name):
                schema, value = self.fixture(name)
                self.assertEqual(value["output"]["role_id"], role_id)
                del value["output"]["role_id"]
                self.assert_rejected(schema, value)

    def test_unknown_logical_operator_is_rejected(self):
        schema, value = self.fixture("outfit.task.json")
        value["match"]["expr"]["op"] = "AND"
        self.assert_rejected(schema, value)

    def test_at_least_requires_positive_threshold(self):
        schema, value = self.fixture("outfit.task.json")
        value["match"]["expr"]["op"] = "at_least"
        value["match"]["expr"]["k"] = 0
        self.assert_rejected(schema, value)
        value["match"]["expr"]["k"] = 1
        self.validators[schema].validate(value)

    def test_not_takes_one_expression_instead_of_argument_list(self):
        schema, value = self.fixture("outfit.task.json")
        value["match"]["expr"]["op"] = "not"
        self.assert_rejected(schema, value)
        arg = value["match"]["expr"]["args"][0]
        value["match"]["expr"] = {"op": "not", "arg": arg}
        self.validators[schema].validate(value)

    def test_file_and_live_input_bindings_are_not_interchangeable(self):
        schema, value = self.fixture("people.plan.json")
        binding = value["inputs"][0]
        del binding["sha256"]
        self.assert_rejected(schema, value)
        binding["kind"] = "screen"
        self.assert_rejected(schema, value)
        binding["session_id"] = "capture_fixture"
        self.validators[schema].validate(value)
        binding["sha256"] = "0" * 64
        self.assert_rejected(schema, value)

    def test_evidence_cannot_escape_same_server_api(self):
        for uri in (
            "/api/v1/evidence/../../private",
            "/api/v1/evidence/..",
            "/api/v1/evidence/%2e%2e",
            "/api/v1/evidence/ev_01?path=/etc/passwd",
            "/api/v1/evidence/ev_01#fragment",
            "/api/v1/evidence/ev_01\n",
            "https://example.invalid/api/v1/evidence/ev_01",
            "file:///home/remote/evidence.png",
            "/home/remote/evidence.png",
        ):
            with self.subTest(uri=uri):
                schema, value = self.fixture("people.evidence.json")
                value["uri"] = uri
                self.assert_rejected(schema, value)

    def test_crop_evidence_requires_original_frame_box(self):
        schema, value = self.fixture("people.evidence.json")
        value["kind"] = "crop"
        value.pop("bbox", None)
        self.assert_rejected(schema, value)
        value["bbox"] = [10, 10, 50, 50]
        self.validators[schema].validate(value)

    def test_negative_count_is_rejected(self):
        schema, value = self.fixture("people.data.json")
        count = next(item for item in value["items"] if item["kind"] == "count")
        count["value"] = -1
        self.assert_rejected(schema, value)

    def test_zero_count_is_success_instead_of_failure(self):
        _, value = self.fixture("people_zero.run.json")
        self.assertEqual(value["state"], "succeeded")
        self.assertTrue(value["result"]["complete"])
        counts = [item for item in value["result"]["data"]["items"] if item["kind"] == "count"]
        self.assertTrue(counts)
        self.assertTrue(all(item["value"] == 0 for item in counts))
        self.assertNotIn("error", value)

    def test_detection_score_needs_interpretation(self):
        schema, value = self.fixture("people.data.json")
        detection = next(item for item in value["items"] if item["kind"] == "detection")
        del detection["score_kind"]
        self.assert_rejected(schema, value)
        detection["score_kind"] = "probability"
        detection["score"] = 1.01
        self.assert_rejected(schema, value)

    def test_unreadable_ocr_is_not_empty_readable_text(self):
        schema, value = self.fixture("people.data.json")
        text = {
            "kind": "text",
            "object_ref": {"input_id": "in_fixture", "frame_index": 0, "object_id": "f0:plate"},
            "model_ref": {"card_id": "fixture:ocr", "revision": "fixture-v0", "runtime": "fixture"},
            "status": "unreadable",
            "text": None,
            "reason": "Characters are blurred in this synthetic example.",
            "reason_code": "ocr_low_confidence",
        }
        value["items"] = [text]
        self.validators[schema].validate(value)
        del text["reason"]
        self.assert_rejected(schema, value)
        text["status"] = "read"
        for invalid in (None, "", "  "):
            with self.subTest(text=invalid):
                text["text"] = invalid
                self.assert_rejected(schema, value)
        for readable in ("1234", "1274"):
            with self.subTest(text=readable):
                text["text"] = readable
                self.validators[schema].validate(value)

    def test_unknown_observations_require_machine_readable_reason(self):
        cases = (
            ("unreadable.data.json", (0,)),
            ("unreadable.data.json", (1,)),
            ("unreadable.data.json", (1, "condition_results", 0)),
            ("outfit_unknown.data.json", (0,)),
        )
        for name, path in cases:
            with self.subTest(example=name, observation=path):
                schema, value = self.fixture(name)
                observation = value["items"]
                for key in path:
                    observation = observation[key]
                del observation["reason_code"]
                self.assert_rejected(schema, value)

    def test_ready_is_not_a_quality_confirmation(self):
        schema, value = self.fixture("people.plan.json")
        value["readiness"]["state"] = "ready"
        value["quality"]["confirmed"] = False
        value["quality"]["basis"] = "none"
        self.validators[schema].validate(value)
        value["quality"]["confirmed"] = True
        self.assert_rejected(schema, value)

    def test_non_ready_plan_explains_missing_requirement(self):
        schema, value = self.fixture("people.plan.json")
        value["readiness"] = {"state": "needs_setup", "reasons": []}
        self.assert_rejected(schema, value)
        value["readiness"]["reasons"].append(
            {"code": "adapter_missing", "message": "The requested OCR adapter is not installed."}
        )
        self.validators[schema].validate(value)


if __name__ == "__main__":
    unittest.main()
