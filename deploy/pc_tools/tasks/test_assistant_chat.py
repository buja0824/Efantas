#!/usr/bin/env python3
"""Pure-logic tests of the helper chat (local LLM) — run without a model, GPU or network.

  python deploy/pc_tools/tasks/test_assistant_chat.py
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tasks import assistant_chat as AC, i18n  # noqa: E402

STEPS = ["input", "request", "interpretation", "plan", "setup", "run", "result", "settings"]
GUIDE = {"name": "guide_analysis_step", "description": "Offer the next analysis step.",
         "input_schema": {"type": "object", "properties": {"step": {"type": "string", "enum": STEPS}, "reason": {"type": "string"}},
                          "required": ["step", "reason"], "additionalProperties": False}}
PROPOSE = {"name": "propose_app_action", "description": "Offer a navigation button.",
           "input_schema": {"type": "object", "properties": {"page": {"type": "string"}, "request": {"type": "string"}, "reason": {"type": "string"}},
                            "required": ["page", "request", "reason"], "additionalProperties": False}}
READ = {"name": "read_common_task", "description": "Read the task summary.",
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}
TOOLS = [GUIDE, PROPOSE, READ]


def body(**kw) -> dict:
    b = {"expected_server_instance_id": "sid-1", "system": "You are the assistant. Answer in Korean.",
         "messages": [{"role": "user", "content": KO["body.1"]}], "tools": TOOLS}
    b.update(kw)
    return {k: v for k, v in b.items() if v is not None}


# ── the pinned Korean per spot ──
KT_GUIDE = {"name": "guide", "description": "d", "input_schema": {"type": "object", "properties": {"step": {"type": "string", "enum": ["a", "b"]}},
                                                                  "required": ["step"], "additionalProperties": False}}


def kt_b(**kw):
    b = {"expected_server_instance_id": "sid", "messages": [{"role": "user", "content": "hi"}], "tools": [KT_GUIDE]}
    b.update(kw)
    return b


def kt_t(schema, name="t", desc="d"):
    return {"name": name, "description": desc, "input_schema": schema}


def kt_deep(n):
    s = {"type": "string"}
    for _ in range(n):
        s = {"type": "object", "properties": {"a": s}}
    return s


def kt_o(**props):
    return {"type": "object", "properties": props}


KT_U, KT_A = {"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}
KT_REQ = {   # name → request (one malformed spot each)
    "esid_missing": {"messages": []},
    "esid_mismatch": kt_b(expected_server_instance_id="other"),
    "schema_not_object": kt_b(tools=[kt_t("x")]),
    "schema_too_deep": kt_b(tools=[kt_t(kt_deep(9))]),
    "schema_extra_kw": kt_b(tools=[kt_t({"type": "object", "$ref": "#/x", "pattern": "a"})]),
    "schema_bad_type": kt_b(tools=[kt_t(kt_o(a={"type": "objectx"}))]),
    "schema_bad_props": kt_b(tools=[kt_t({"type": "object", "properties": {"$a": {}}})]),
    "schema_bad_required": kt_b(tools=[kt_t({"type": "object", "required": ["a", "a"]})]),
    "schema_anyof_empty": kt_b(tools=[kt_t(kt_o(a={"anyOf": []}))]),
    "schema_oneof_bad": kt_b(tools=[kt_t(kt_o(a={"oneOf": "x"}))]),
    "schema_enum_bad": kt_b(tools=[kt_t(kt_o(a={"enum": []}))]),
    "schema_const_bad": kt_b(tools=[kt_t(kt_o(a={"const": {"x": 1}}))]),
    "schema_minitems_neg": kt_b(tools=[kt_t(kt_o(a={"type": "array", "minItems": -1}))]),
    "schema_maxlength_float": kt_b(tools=[kt_t(kt_o(a={"type": "string", "maxLength": 1.5}))]),
    "schema_minlength_big": kt_b(tools=[kt_t(kt_o(a={"type": "string", "minLength": 5000}))]),
    "schema_minitems_big": kt_b(tools=[kt_t(kt_o(a={"type": "array", "minItems": 2001}))]),
    "schema_minimum_str": kt_b(tools=[kt_t(kt_o(a={"type": "number", "minimum": "x"}))]),
    "schema_maximum_bool": kt_b(tools=[kt_t(kt_o(a={"type": "number", "maximum": True}))]),
    "schema_desc_num": kt_b(tools=[kt_t(kt_o(a={"type": "string", "description": 3}))]),
    "schema_title_num": kt_b(tools=[kt_t(kt_o(a={"type": "string", "title": ["x"]}))]),
    "tools_not_list": kt_b(tools="x"),
    "tools_too_many": kt_b(tools=[kt_t({"type": "object"}, name=f"t{i}") for i in range(9)]),
    "tool_not_object": kt_b(tools=[3]),
    "tool_bad_name": kt_b(tools=[kt_t({"type": "object"}, name="a b")]),
    "tool_dup_name": kt_b(tools=[KT_GUIDE, KT_GUIDE]),
    "tool_desc_num": kt_b(tools=[{"name": "t", "description": 5, "input_schema": {"type": "object"}}]),
    "tool_schema_not_object_type": kt_b(tools=[kt_t({"type": "string"})]),
    "tool_schema_invalid": kt_b(tools=[kt_t(kt_o(a={"type": ["string", "string"]}))]),
    "tools_chars": kt_b(tools=[kt_t({"type": "object"}, desc="d" * 7000)]),
    "choice_not_object": kt_b(tool_choice="auto"),
    "choice_any_no_tools": kt_b(tools=None, tool_choice={"type": "any"}),
    "choice_bad_type": kt_b(tool_choice={"type": "x"}),
    "choice_unknown_name": kt_b(tool_choice={"type": "tool", "name": "nope"}),
    "content_bad": kt_b(messages=[{"role": "user", "content": 3}]),
    "content_empty_list": kt_b(messages=[{"role": "user", "content": []}]),
    "text_not_str": kt_b(messages=[{"role": "user", "content": [{"type": "text", "text": 3}]}]),
    "tool_use_bad_id": kt_b(messages=[KT_U, {"role": "assistant", "content": [{"type": "tool_use", "id": "", "name": "guide", "input": {}}]}, KT_U]),
    "tool_use_bad_name": kt_b(messages=[KT_U, {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "a-b", "input": {}}]}, KT_U]),
    "tool_use_bad_input": kt_b(messages=[KT_U, {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "guide", "input": []}]}, KT_U]),
    "tool_result_bad_id": kt_b(messages=[{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x" * 201, "content": "r"}]}]),
    "tool_result_bad_content": kt_b(messages=[{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": 5}]}]),
    "block_wrong_role": kt_b(messages=[{"role": "user", "content": [{"type": "image"}]}]),
    "block_none_type": kt_b(messages=[{"role": "assistant", "content": [{"text": "x"}]}]),
    "nan": kt_b(max_output_tokens=float("nan")),
    "stream": kt_b(stream=True),
    "request_id_bad": kt_b(request_id="bad id!"),
    "purpose_bad": kt_b(purpose="play"),
    "system_not_str": kt_b(system=["x"]),
    "system_too_large": kt_b(system="s" * 7000),
    "messages_empty": kt_b(messages=[]),
    "messages_too_many": kt_b(messages=[KT_U, KT_A] * 12 + [KT_U]),
    "role_bad": kt_b(messages=[{"role": "system", "content": "x"}]),
    "message_chars": kt_b(messages=[{"role": "user", "content": "x" * 8001}]),
    "message_empty": kt_b(messages=[{"role": "user", "content": ""}]),
    "first_last_not_user": kt_b(messages=[KT_U, KT_A]),
    "total_chars": kt_b(messages=[{"role": "user", "content": "x" * 7000}, {"role": "assistant", "content": "y" * 7000}, {"role": "user", "content": "z" * 7000}]),
    "max_output_tokens_bad": kt_b(max_output_tokens=0),
    "max_tokens_bool": kt_b(max_tokens=True),
}
KT_C = {"name": "guide", "input": {"step": "a"}}
KT_OUT = {   # name → (the model's answer, how it is read)
    "plain_empty": ("", {"envelope": False}),
    "plain_think_only": ("<think>x</think>  ", {"envelope": False}),
    "truncated_unreadable": ("not json", {"truncated": True}),
    "not_json": ("not json", {}),
    "not_object": ("[1, 2]", {}),
    "text_not_str": (json.dumps({"text": 3, "tool_calls": []}), {}),
    "calls_not_list": (json.dumps({"text": "a", "tool_calls": {}}), {}),
    "too_many": (json.dumps({"text": "a", "tool_calls": [KT_C] * 5}), {}),
    "none_but_call": (json.dumps({"text": "a", "tool_calls": [KT_C]}), {"choice": ("none", None)}),
    "forced_two": (json.dumps({"text": "a", "tool_calls": [KT_C, KT_C]}), {"choice": ("tool", "guide")}),
    "call_required": (json.dumps({"text": "a", "tool_calls": []}), {"choice": ("tool", "guide")}),
    "any_required": (json.dumps({"text": "a", "tool_calls": []}), {"choice": ("any", None)}),
    "unknown_tool": (json.dumps({"text": "a", "tool_calls": [{"name": "nope", "input": {}}]}), {}),
    "unknown_tool_long": (json.dumps({"text": "a", "tool_calls": [{"name": "n" * 90 + "'\"", "input": {}}]}), {}),
    "unknown_tool_none": (json.dumps({"text": "a", "tool_calls": [{"input": {}}]}), {}),
    "input_not_object": (json.dumps({"text": "a", "tool_calls": [{"name": "guide", "input": 3}]}), {}),
    "input_schema_fail": (json.dumps({"text": "a", "tool_calls": [{"name": "guide", "input": {"step": "zz"}}]}), {}),
    "smuggled": (json.dumps({"text": '{"tool_calls": [{"name": "guide", "input": {}}]}', "tool_calls": []}), {"choice": ("none", None)}),
    "empty": (json.dumps({"text": "", "tool_calls": []}), {}),
    "unencodable": ('{"text": "a\\ud800", "tool_calls": []}', {}),
    "several": (json.dumps({"text": 3, "tool_calls": [{"name": "nope", "input": {}}, {"name": "guide", "input": 1}]}), {}),
}
KT_UP = {"context": (400, "HTTP 400: the request exceeds the available context size, try increasing it", False),
         "timeout_flag": (None, "", True), "read_timed_out": (None, "ConnectionError: HTTPConnectionPool(host='127.0.0.1', port=8080): Read timed out.", False),
         "refused": (400, "HTTPError: HTTP 400: number of repetitions exceeds sane defaults", False),
         "refused_braces": (400, KO["<module>.1"], False), "failed": (500, "HTTPError: HTTP 500: boom", False), "failed_empty": (None, "", False)}
KT_PROMPT = {"auto": kt_b(system="sys"), "none": kt_b(tool_choice={"type": "none"}), "forced": kt_b(tool_choice={"type": "tool", "name": "guide"}),
             "any": kt_b(tool_choice={"type": "any"}), "plain": kt_b(tools=None),
             "turns": kt_b(messages=[KT_U, {"role": "assistant", "content": [{"type": "text", "text": "t"}, {"type": "tool_use", "id": "c1", "name": "guide", "input": {"step": "a"}}]},
                                     {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "res", "is_error": True}]}, KT_U])}
KO_REQUEST = {
    "esid_missing": KO["<module>.2"],
    "esid_mismatch": KO["<module>.3"],
    "schema_not_object": KO["<module>.4"],
    "schema_too_deep": KO["<module>.5"],
    "schema_extra_kw": KO["<module>.6"],
    "schema_bad_type": KO["<module>.7"],
    "schema_bad_props": KO["<module>.8"],
    "schema_bad_required": KO["<module>.9"],
    "schema_anyof_empty": KO["<module>.10"],
    "schema_oneof_bad": KO["<module>.11"],
    "schema_enum_bad": KO["<module>.12"],
    "schema_const_bad": KO["<module>.13"],
    "schema_minitems_neg": KO["<module>.14"],
    "schema_maxlength_float": KO["<module>.15"],
    "schema_minlength_big": KO["<module>.16"],
    "schema_minitems_big": KO["<module>.17"],
    "schema_minimum_str": KO["<module>.18"],
    "schema_maximum_bool": KO["<module>.19"],
    "schema_desc_num": KO["<module>.20"],
    "schema_title_num": KO["<module>.21"],
    "tools_not_list": KO["<module>.22"],
    "tools_too_many": KO["<module>.23"],
    "tool_not_object": KO["<module>.24"],
    "tool_bad_name": KO["<module>.25"],
    "tool_dup_name": KO["<module>.26"],
    "tool_desc_num": KO["<module>.27"],
    "tool_schema_not_object_type": KO["<module>.28"],
    "tool_schema_invalid": KO["<module>.29"],
    "tools_chars": KO["<module>.30"],
    "choice_not_object": KO["<module>.31"],
    "choice_any_no_tools": KO["<module>.32"],
    "choice_bad_type": KO["<module>.33"],
    "choice_unknown_name": KO["<module>.34"],
    "content_bad": KO["<module>.35"],
    "content_empty_list": KO["<module>.36"],
    "text_not_str": KO["<module>.37"],
    "tool_use_bad_id": KO["<module>.38"],
    "tool_use_bad_name": KO["<module>.39"],
    "tool_use_bad_input": KO["<module>.40"],
    "tool_result_bad_id": KO["<module>.41"],
    "tool_result_bad_content": KO["<module>.42"],
    "block_wrong_role": KO["<module>.43"],
    "block_none_type": KO["<module>.44"],
    "nan": KO["<module>.45"],
    "stream": KO["<module>.46"],
    "request_id_bad": KO["<module>.47"],
    "purpose_bad": KO["<module>.48"],
    "system_not_str": KO["<module>.49"],
    "system_too_large": KO["<module>.50"],
    "messages_empty": KO["<module>.51"],
    "messages_too_many": KO["<module>.52"],
    "role_bad": KO["<module>.53"],
    "message_chars": KO["<module>.54"],
    "message_empty": KO["<module>.55"],
    "first_last_not_user": KO["<module>.56"],
    "total_chars": KO["<module>.57"],
    "max_output_tokens_bad": KO["<module>.58"],
    "max_tokens_bool": KO["<module>.59"],
}
KO_OUTPUT = {
    "plain_empty": [KO["<module>.60"]],
    "plain_think_only": [KO["<module>.61"]],
    "truncated_unreadable": [KO["<module>.62"]],
    "not_json": [KO["<module>.63"]],
    "not_object": [KO["<module>.64"]],
    "text_not_str": [KO["<module>.65"]],
    "calls_not_list": [KO["<module>.66"]],
    "too_many": [KO["<module>.67"]],
    "none_but_call": [KO["<module>.68"]],
    "forced_two": [KO["<module>.69"]],
    "call_required": [KO["<module>.70"]],
    "any_required": [KO["<module>.71"]],
    "unknown_tool": [KO["<module>.72"]],
    "unknown_tool_long": [KO["<module>.73"]],
    "unknown_tool_none": [KO["<module>.74"]],
    "input_not_object": [KO["<module>.75"]],
    "input_schema_fail": ["tool_calls[0].input.step: 'zz' is not one of ['a', 'b']"],
    "smuggled": [KO["<module>.76"]],
    "empty": [KO["<module>.77"]],
    "unencodable": [KO["<module>.78"]],
    "several": [KO["<module>.79"], KO["<module>.80"], KO["<module>.81"]],
}
KO_UPSTREAM = {
    "context": KO["<module>.82"],
    "timeout_flag": KO["<module>.83"],
    "read_timed_out": KO["<module>.84"],
    "refused": KO["<module>.85"],
    "refused_braces": KO["<module>.86"],
    "failed": KO["<module>.87"],
    "failed_empty": KO["<module>.88"],
}
PINNED_PROMPT = "93b5a18f8b64d5e472777d022eaa954f52862b7fbdf94615e31ce97fd4f9299e"   # fingerprint of the text sent to the model (to_chat · build_schema · instruction of the six KT_PROMPT requests). If changed on purpose, re-measure with the local model, then update


def ids():
    n = iter(range(1, 100))
    return lambda: f"call_{next(n)}"


class Fails(unittest.TestCase):
    def fails(self, code: str, status: int, fn, *a, **k) -> AC.AssistantError:
        with self.assertRaises(AC.AssistantError) as cm:
            fn(*a, **k)
        self.assertEqual((cm.exception.code, cm.exception.status), (code, status), cm.exception.message)
        return cm.exception


class Instance(Fails):
    def test_missing_id_is_bad_request_and_other_id_is_conflict(self):
        AC.check_instance({"expected_server_instance_id": "sid-1"}, "sid-1")
        self.fails("bad_request", 400, AC.check_instance, {}, "sid-1")
        self.fails("bad_request", 400, AC.check_instance, {"expected_server_instance_id": 7}, "sid-1")
        e = self.fails("server_instance_mismatch", 409, AC.check_instance, {"expected_server_instance_id": "other"}, "sid-1")
        self.assertEqual(e.details, {"server_instance_id": "sid-1"})


class Requests(Fails):
    def test_plain_request_is_normalised(self):
        rq = AC.parse_request(body(request_id="a" * 32, purpose="analysis", max_tokens=2048, model="ignored"))
        self.assertEqual(rq["messages"], [{"role": "user", "blocks": [{"type": "text", "text": KO["Requests.test_plain_request_is_normalised.1"]}]}])
        self.assertEqual((rq["purpose"], rq["request_id"], rq["tool_choice"]), ("analysis", "a" * 32, ("auto", None)))
        self.assertEqual(rq["max_output_tokens"], AC.LIMITS["max_output_tokens"])          # 2048 is lowered to the limit
        self.assertEqual([t["name"] for t in rq["tools"]], ["guide_analysis_step", "propose_app_action", "read_common_task"])

    def test_output_tokens_are_clamped_and_checked(self):
        self.assertEqual(AC.parse_request(body(max_output_tokens=300))["max_output_tokens"], 300)
        self.assertEqual(AC.parse_request(body(max_output_tokens=1))["max_output_tokens"], AC.MIN_OUTPUT_TOKENS)
        self.assertEqual(AC.parse_request(body(max_output_tokens=300, max_tokens=900))["max_output_tokens"], 300)
        for bad in (0, -5, "100", 1.5, True):
            self.fails("bad_request", 400, AC.parse_request, body(max_output_tokens=bad))

    def test_shape_errors_are_bad_request(self):
        cases = [body(messages=[]), body(messages="hi"), body(messages=[{"role": "system", "content": "x"}]),
                 body(messages=[{"role": "user", "content": ""}]), body(messages=[{"role": "user", "content": []}]),
                 body(messages=[{"role": "user", "content": [{"type": "image", "source": {}}]}]),
                 body(messages=[{"role": "user", "content": [{"type": "tool_use", "id": "a", "name": "x", "input": {}}]}]),   # tool_use is for assistant only
                 body(messages=[{"role": "user", "content": "a"}, {"role": "assistant", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "x"}]},
                                {"role": "user", "content": "b"}]),
                 body(messages=[{"role": "assistant", "content": KO["Requests.test_shape_errors_are_bad_request.1"]}, {"role": "user", "content": "a"}]),
                 body(messages=[{"role": "user", "content": "a"}, {"role": "assistant", "content": KO["Requests.test_shape_errors_are_bad_request.2"]}]),
                 body(purpose="report"), body(system=3), body(request_id="has space"), body(stream=True), body(tools="x"),
                 body(tools=[{"name": "bad-name", "input_schema": {"type": "object"}}]), body(tools=[GUIDE, GUIDE]),
                 body(tools=[{"name": "x", "input_schema": {"type": "string"}}]), body(tools=[{"name": "x"}]),
                 body(tool_choice={"name": "missing"}), body(tool_choice={"type": "weird"}), body(tool_choice="auto"),
                 body(tools=None, tool_choice={"type": "any"})]
        for b in cases:
            with self.subTest(b=json.dumps(b, ensure_ascii=False)[:150]):
                self.fails("bad_request", 400, AC.parse_request, b)

    def test_schema_words_outside_the_subset_are_refused(self):
        for extra in ({"$ref": "https://example.invalid/s.json"}, {"pattern": "(a+)+$"}, {"format": "uri"}, {"$defs": {}},
                      {"properties": {"a": {"type": "str"}}}, {"properties": {"a": {"enum": []}}}, {"required": ["a", "a"]},
                      {"properties": {"a": {"enum": [{"x": 1}]}}}, {"properties": {"a": {"minLength": -1}}}):
            with self.subTest(extra=extra):
                self.fails("bad_request", 400, AC.parse_request, body(tools=[{"name": "x", "input_schema": {"type": "object", **extra}}]))
        deep = {"type": "object"}
        for _ in range(AC.SCHEMA_DEPTH + 2):
            deep = {"type": "object", "properties": {"a": deep}}
        self.fails("bad_request", 400, AC.parse_request, body(tools=[{"name": "x", "input_schema": deep}]))

    def test_what_the_runtime_grammar_cannot_take_is_refused_or_left_out_of_the_grammar(self):
        """What llama-server rejects with 400 (repetitions over 2000, a '$ref' string, non-finite numbers) is blocked in the request or dropped only from the grammar copy"""
        obj = lambda **props: {"type": "object", "properties": props}       # noqa: E731
        for bad in (obj(a={"type": "string", "minLength": 2001}), obj(a={"type": "array", "minItems": 5000}), obj(**{"$ref": {"type": "string"}}),
                    obj(a={"type": "number", "maximum": float("inf")})):
            with self.subTest(bad=bad):
                self.fails("bad_request", 400, AC.parse_request, body(tools=[{"name": "x", "input_schema": bad}]))
        self.fails("bad_request", 400, AC.parse_request, body(messages=[{"role": "user", "content": "x"}], max_output_tokens=float("nan")))
        big = obj(request={"type": "string", "maxLength": 6000, "title": KO["Requests.test_what_the_runtime_grammar_cannot_take_is_refused_or_left_out_of_the_grammar.1"], "default": {"$ref": "http://x"}}, title={"type": "string"})
        rq = AC.parse_request(body(tools=[{"name": "x", "input_schema": big}]))        # a large 'maximum' and default · title are accepted in the request
        self.assertEqual(rq["tools"][0]["input_schema"], big)                        # the original is unchanged — the answer is re-checked against it
        sent = AC.build_schema(rq["tools"])["properties"]["tool_calls"]["items"]["properties"]["input"]
        self.assertEqual(sent, obj(request={"type": "string"}, title={"type": "string"}))   # grammar copy: no length limits · default · title, but a property named title stays
        self.assertNotIn("$ref", json.dumps(AC.build_schema(rq["tools"])))

    def test_size_limits_answer_413_with_the_limit_name(self):
        L = AC.LIMITS
        turn = [{"role": "user", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.1"]}, {"role": "assistant", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.2"]}]
        big_tool = {"name": "x", "description": "d" * L["tools_chars"], "input_schema": {"type": "object"}}
        cases = {"system_chars": body(system="s" * (L["system_chars"] + 1)),
                 "message_chars": body(messages=[{"role": "user", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.3"] * (L["message_chars"] + 1)}]),
                 "messages": body(messages=turn * (L["messages"] // 2) + [{"role": "user", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.4"]}]),
                 "total_chars": body(messages=[{"role": "user", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.5"] * 7000}, {"role": "assistant", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.6"] * 7000},
                                               {"role": "user", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.7"] * 7000}]),
                 "tools_chars": body(tools=[big_tool]), "max_tools": body(tools=[dict(READ, name=f"t{i}") for i in range(AC.MAX_TOOLS + 1)])}
        for limit, b in cases.items():
            with self.subTest(limit=limit):
                e = self.fails("assistant_request_too_large", 413, AC.parse_request, b)
                self.assertEqual(e.details["limit"], limit)
                self.assertGreater(e.details["actual"], e.details["max"])
        AC.parse_request(body(system="s" * L["system_chars"], tools=None))                     # exactly at the limit passes
        AC.parse_request(body(messages=turn * (L["messages"] // 2 - 1) + [{"role": "user", "content": KO["Requests.test_size_limits_answer_413_with_the_limit_name.8"]}]))

    def test_tool_result_characters_count_towards_the_limits(self):
        msgs = [{"role": "user", "content": "a"},
                {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "read_common_task", "input": {}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "x" * (AC.LIMITS["message_chars"] + 1)}]}]
        self.assertEqual(self.fails("assistant_request_too_large", 413, AC.parse_request, body(messages=msgs)).details["limit"], "message_chars")

    def test_smaller_context_scales_the_character_limits(self):
        lim = AC.limits_for(4096)
        self.assertEqual((lim["context_tokens"], lim["total_chars"]), (4096, 10000))
        self.assertEqual(AC.limits_for(None)["total_chars"], AC.LIMITS["total_chars"])
        self.assertIsNone(AC.limits_for(None)["context_tokens"])
        b = body(messages=[{"role": "user", "content": KO["Requests.test_smaller_context_scales_the_character_limits.1"] * 6000}, {"role": "assistant", "content": KO["Requests.test_smaller_context_scales_the_character_limits.2"] * 3000}, {"role": "user", "content": KO["Requests.test_smaller_context_scales_the_character_limits.3"] * 3000}])
        AC.parse_request(b)
        self.assertEqual(self.fails("assistant_request_too_large", 413, AC.parse_request, b, lim).details["limit"], "total_chars")

    def test_tool_choice_forms(self):
        self.assertEqual(AC.parse_request(body(tool_choice={"name": "guide_analysis_step"}))["tool_choice"], ("tool", "guide_analysis_step"))
        self.assertEqual(AC.parse_request(body(tool_choice={"type": "tool", "name": "read_common_task"}))["tool_choice"], ("tool", "read_common_task"))
        for kind in ("auto", "any", "none"):
            self.assertEqual(AC.parse_request(body(tool_choice={"type": kind}))["tool_choice"], (kind, None))


class Schema(unittest.TestCase):
    def test_envelope_lists_every_tool_with_its_own_input_schema(self):
        s = AC.build_schema(TOOLS)
        self.assertEqual((s["required"], s["additionalProperties"], list(s["properties"])), (["text", "tool_calls"], False, ["text", "tool_calls"]))
        calls = s["properties"]["tool_calls"]
        self.assertEqual(calls["maxItems"], AC.MAX_CALLS)
        self.assertNotIn("minItems", calls)
        alts = calls["items"]["anyOf"]
        self.assertEqual([a["properties"]["name"]["const"] for a in alts], [t["name"] for t in TOOLS])
        self.assertEqual(alts[0]["properties"]["input"], GUIDE["input_schema"])
        self.assertTrue(all(a["required"] == ["name", "input"] and a["additionalProperties"] is False for a in alts))
        from jsonschema import Draft202012Validator
        Draft202012Validator.check_schema(s)

    def test_forced_tool_allows_exactly_that_tool_once(self):
        calls = AC.build_schema(TOOLS, ("tool", "propose_app_action"))["properties"]["tool_calls"]
        self.assertEqual((calls["minItems"], calls["maxItems"], calls["items"]["properties"]["name"]["const"]), (1, 1, "propose_app_action"))
        self.assertEqual(AC.build_schema(TOOLS, ("any", None))["properties"]["tool_calls"]["minItems"], 1)

    def test_no_tools_means_plain_text_and_choice_none_keeps_the_envelope_without_calls(self):
        self.assertIsNone(AC.build_schema([]))
        self.assertIsNone(AC.build_schema([], ("none", None)))
        none = AC.build_schema(TOOLS, ("none", None))
        # the same shape with tool_calls bound to an empty list — with only {"text"} allowed, the local model wrote calls inside the text value (measured)
        self.assertEqual((list(none["properties"]), none["required"], none["additionalProperties"]), (["text", "tool_calls"], ["text", "tool_calls"], False))
        self.assertEqual(none["properties"]["tool_calls"], {"const": []})
        self.assertIn("must not contain tool calls", AC.instruction(TOOLS, ("none", None)))
        self.assertEqual(AC.parse_output(KO["Schema.test_no_tools_means_plain_text_and_choice_none_keeps_the_envelope_without_calls.1"], TOOLS, ("none", None)), ([{"type": "text", "text": KO["Schema.test_no_tools_means_plain_text_and_choice_none_keeps_the_envelope_without_calls.2"]}], "end_turn"))
        with self.assertRaises(AC.BadOutput) as cm:
            AC.parse_output(json.dumps({"text": KO["Schema.test_no_tools_means_plain_text_and_choice_none_keeps_the_envelope_without_calls.3"], "tool_calls": [{"name": "read_common_task", "input": {}}]}), TOOLS, ("none", None))
        self.assertTrue(cm.exception.problems[0].startswith(KO["Schema.test_no_tools_means_plain_text_and_choice_none_keeps_the_envelope_without_calls.4"]))

    def test_instruction_names_the_tools_and_the_forced_one(self):
        text = AC.instruction(TOOLS)
        for t in TOOLS:
            self.assertIn(f"- {t['name']}: {t['description']}", text)
        self.assertIn('"enum":["input","request"', text)
        forced = AC.instruction(TOOLS, ("tool", "guide_analysis_step"))
        self.assertIn("exactly one tool call, to guide_analysis_step", forced)
        self.assertNotIn("propose_app_action", forced)


class Flatten(unittest.TestCase):
    HISTORY = [{"role": "user", "content": KO["Flatten.1"]},
               {"role": "assistant", "content": [{"type": "text", "text": KO["Flatten.2"]},
                                                 {"type": "tool_use", "id": "call_a", "name": "read_common_task", "input": {}}]},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_a", "content": "{\"task_status\":\"draft\"}"}]}]

    def test_tool_blocks_become_plain_turns(self):
        chat = AC.to_chat(AC.parse_request(body(messages=self.HISTORY)))
        self.assertEqual([m["role"] for m in chat], ["system", "user", "assistant", "user"])
        self.assertTrue(chat[0]["content"].startswith("You are the assistant. Answer in Korean.\n\n[Reply format"))
        self.assertEqual(json.loads(chat[2]["content"]), {"text": KO["Flatten.test_tool_blocks_become_plain_turns.1"], "tool_calls": [{"name": "read_common_task", "input": {}}]})
        self.assertEqual(chat[3]["content"], "[tool_result read_common_task]\n{\"task_status\":\"draft\"}\n[/tool_result]")
        self.assertTrue(all(isinstance(m["content"], str) and set(m) == {"role", "content"} for m in chat))

    def test_without_tools_nothing_is_added_to_the_system_text(self):
        chat = AC.to_chat(AC.parse_request(body(messages=self.HISTORY, tools=None)))
        self.assertEqual(chat[0], {"role": "system", "content": "You are the assistant. Answer in Korean."})
        self.assertEqual(chat[2]["content"], KO["Flatten.test_without_tools_nothing_is_added_to_the_system_text.1"])
        self.assertEqual(AC.to_chat(AC.parse_request(body(system=None, tools=None)))[0]["role"], "user")

    def test_error_results_unknown_ids_and_same_role_runs(self):
        msgs = [{"role": "user", "content": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.1"]}, {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "gone", "content": [{"type": "text", "text": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.2"]}], "is_error": True}, {"type": "text", "text": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.3"]}]}]
        chat = AC.to_chat(AC.parse_request(body(messages=msgs)))
        self.assertEqual(len(chat), 2)
        self.assertEqual(chat[1]["content"], KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.4"])
        two = [{"role": "user", "content": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.5"]}, {"role": "assistant", "content": [{"type": "text", "text": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.6"]}]},
               {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "read_common_task", "input": {}}]}, {"role": "user", "content": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.7"]}]
        chat = AC.to_chat(AC.parse_request(body(messages=two)))                # consecutive assistant turns are merged into one answer shape (two JSONs are not concatenated)
        self.assertEqual(json.loads(chat[2]["content"]), {"text": KO["Flatten.test_error_results_unknown_ids_and_same_role_runs.8"], "tool_calls": [{"name": "read_common_task", "input": {}}]})


class Output(unittest.TestCase):
    def out(self, obj, **k):
        return AC.parse_output(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), TOOLS, new_id=ids(), **k)

    def problems(self, obj, **k) -> list:
        with self.assertRaises(AC.BadOutput) as cm:
            self.out(obj, **k)
        return cm.exception.problems

    def test_text_only(self):
        self.assertEqual(self.out({"text": KO["Output.test_text_only.1"], "tool_calls": []}), ([{"type": "text", "text": KO["Output.test_text_only.2"]}], "end_turn"))

    def test_valid_calls_get_ids_and_tool_use_stop(self):
        content, stop = self.out({"text": KO["Output.test_valid_calls_get_ids_and_tool_use_stop.1"], "tool_calls": [
            {"name": "guide_analysis_step", "input": {"step": "plan", "reason": KO["Output.test_valid_calls_get_ids_and_tool_use_stop.2"]}}, {"name": "read_common_task", "input": {}}]})
        self.assertEqual(stop, "tool_use")
        self.assertEqual(content[1], {"type": "tool_use", "id": "call_1", "name": "guide_analysis_step",
                                      "input": {"step": "plan", "reason": KO["Output.test_valid_calls_get_ids_and_tool_use_stop.3"]}})
        self.assertEqual((content[2]["id"], content[2]["name"], content[2]["input"]), ("call_2", "read_common_task", {}))

    def test_default_ids_are_distinct_and_short(self):
        content, _ = AC.parse_output(json.dumps({"text": "", "tool_calls": [{"name": "read_common_task", "input": {}}] * 2}), TOOLS)
        self.assertEqual([b["type"] for b in content], ["tool_use", "tool_use"])                # no text block when the text is empty
        self.assertNotEqual(content[0]["id"], content[1]["id"])
        self.assertTrue(all(b["id"].startswith("call_") and len(b["id"]) <= 200 for b in content))

    def test_invalid_calls_fail_the_whole_reply(self):
        good = {"name": "guide_analysis_step", "input": {"step": "plan", "reason": "r"}}
        cases = {"enum": {"name": "guide_analysis_step", "input": {"step": "deploy", "reason": "r"}},
                 "missing": {"name": "guide_analysis_step", "input": {"step": "plan"}},
                 "extra": {"name": "guide_analysis_step", "input": {"step": "plan", "reason": "r", "run": True}},
                 "type": {"name": "propose_app_action", "input": {"page": 3, "request": "", "reason": "r"}},
                 "unknown tool": {"name": "run_shell", "input": {"cmd": "ls"}}, "no input": {"name": "read_common_task"}, "not object": "guide"}
        for label, call in cases.items():
            with self.subTest(label=label):
                p = self.problems({"text": KO["Output.test_invalid_calls_fail_the_whole_reply.1"], "tool_calls": [good, call]})
                self.assertEqual(len(p), 1)
                self.assertTrue(p[0].startswith("tool_calls[1]"), p[0])

    def test_shape_errors(self):
        self.assertEqual(self.problems(KO["Output.test_shape_errors.1"]), [KO["Output.test_shape_errors.2"]])
        self.assertEqual(self.problems("[1, 2]"), [KO["Output.test_shape_errors.3"]])
        self.assertEqual(self.problems({"text": "", "tool_calls": []}), [KO["Output.test_shape_errors.4"]])
        self.assertIn(KO["Output.test_shape_errors.5"], self.problems({"text": 3, "tool_calls": []}))
        self.assertIn(KO["Output.test_shape_errors.6"], self.problems({"text": "a", "tool_calls": {}}))
        many = {"text": "a", "tool_calls": [{"name": "read_common_task", "input": {}}] * (AC.MAX_CALLS + 1)}
        self.assertTrue(self.problems(many)[0].startswith(KO["Output.test_shape_errors.7"]))

    def test_call_written_inside_the_text_is_refused(self):
        smuggled = KO["Output.test_call_written_inside_the_text_is_refused.1"]
        self.assertEqual(self.problems({"text": smuggled}, choice=("none", None)), [KO["Output.test_call_written_inside_the_text_is_refused.2"]])
        named = KO["Output.test_call_written_inside_the_text_is_refused.3"]
        self.assertEqual(self.problems({"text": named, "tool_calls": []}), [KO["Output.test_call_written_inside_the_text_is_refused.4"]])
        # passes unless it has the shape of a call — an answer that describes or quotes this field is normal
        for ok in (KO["Output.test_call_written_inside_the_text_is_refused.5"], KO["Output.test_call_written_inside_the_text_is_refused.6"], 'x "tool_calls": []'):
            self.assertEqual(self.out({"text": ok, "tool_calls": []})[1], "end_turn")
        cut = KO["Output.test_call_written_inside_the_text_is_refused.7"]   # the same check on text salvaged from an answer cut at the length limit
        with self.assertRaises(AC.BadOutput):
            AC.parse_output(cut, TOOLS, ("none", None), truncated=True)

    def test_code_fence_around_the_object_is_accepted(self):
        self.assertEqual(self.out(KO["Output.test_code_fence_around_the_object_is_accepted.1"])[0], [{"type": "text", "text": KO["Output.test_code_fence_around_the_object_is_accepted.2"]}])
        inline = KO["Output.test_code_fence_around_the_object_is_accepted.3"]                                    # not fooled by an inline fence inside the text value — the whole thing is read first
        self.assertEqual(self.out({"text": inline, "tool_calls": []})[0], [{"type": "text", "text": inline}])

    def test_forced_tool_must_be_called_and_only_that_tool(self):
        ch = ("tool", "guide_analysis_step")
        ok = {"text": "", "tool_calls": [{"name": "guide_analysis_step", "input": {"step": "run", "reason": "r"}}]}
        self.assertEqual(self.out(ok, choice=ch)[1], "tool_use")
        self.assertIn(KO["Output.test_forced_tool_must_be_called_and_only_that_tool.1"], self.problems({"text": KO["Output.test_forced_tool_must_be_called_and_only_that_tool.2"], "tool_calls": []}, choice=ch))
        self.assertTrue(self.problems({"text": "", "tool_calls": [{"name": "read_common_task", "input": {}}]}, choice=ch)[0].startswith("tool_calls[0].name"))
        self.assertTrue(self.problems({"text": "", "tool_calls": ok["tool_calls"] * 2}, choice=ch)[0].startswith(KO["Output.test_forced_tool_must_be_called_and_only_that_tool.3"]))
        self.assertIn(KO["Output.test_forced_tool_must_be_called_and_only_that_tool.4"], self.problems({"text": KO["Output.test_forced_tool_must_be_called_and_only_that_tool.5"], "tool_calls": []}, choice=("any", None)))

    def test_truncated_reply_keeps_readable_text_only(self):
        cut = KO["Output.test_truncated_reply_keeps_readable_text_only.1"], KO["Output.test_truncated_reply_keeps_readable_text_only.2"], KO["Output.test_truncated_reply_keeps_readable_text_only.3"]
        want = (KO["Output.test_truncated_reply_keeps_readable_text_only.4"], KO["Output.test_truncated_reply_keeps_readable_text_only.5"], KO["Output.test_truncated_reply_keeps_readable_text_only.6"])
        for raw, text in zip(cut, want):
            self.assertEqual(self.out(raw, truncated=True), ([{"type": "text", "text": text}], "max_tokens"))
        half = KO["Output.test_truncated_reply_keeps_readable_text_only.7"]
        self.assertEqual(self.out(half, truncated=True), ([{"type": "text", "text": KO["Output.test_truncated_reply_keeps_readable_text_only.8"]}], "max_tokens"))   # a cut call is discarded
        self.assertEqual(self.problems('{"te', truncated=True), [KO["Output.test_truncated_reply_keeps_readable_text_only.9"]])
        self.assertEqual(self.problems(cut[0]), [KO["Output.test_truncated_reply_keeps_readable_text_only.10"]])                       # nothing is salvaged without the truncation marker

    def test_plain_mode_strips_thinking_and_reports_truncation(self):
        self.assertEqual(self.out(KO["Output.test_plain_mode_strips_thinking_and_reports_truncation.1"], envelope=False), ([{"type": "text", "text": KO["Output.test_plain_mode_strips_thinking_and_reports_truncation.2"]}], "end_turn"))
        self.assertEqual(self.out(KO["Output.test_plain_mode_strips_thinking_and_reports_truncation.3"], envelope=False, truncated=True)[1], "max_tokens")
        self.assertEqual(self.problems("  ", envelope=False), [KO["Output.test_plain_mode_strips_thinking_and_reports_truncation.4"]])

    def test_unpaired_surrogate_is_refused_not_crashed(self):
        self.assertEqual(self.problems(KO["Output.test_unpaired_surrogate_is_refused_not_crashed.1"]), [KO["Output.test_unpaired_surrogate_is_refused_not_crashed.2"]])


class Stream(unittest.TestCase):
    def sse(self, *objs) -> list:
        return [b"data: " + json.dumps(o, ensure_ascii=False).encode() for o in objs] + [b"", b"data: [DONE]", b"data: {\"ignored\": true}"]

    def test_collects_text_finish_reason_and_usage(self):
        lines = self.sse({"choices": [{"delta": {"role": "assistant", "content": None}}]}, {"choices": [{"delta": {"content": KO["Stream.test_collects_text_finish_reason_and_usage.1"]}}]},
                         {"choices": [{"delta": {"content": KO["Stream.test_collects_text_finish_reason_and_usage.2"]}, "finish_reason": None}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                         {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 5}})
        self.assertEqual(AC.read_stream([": keep-alive", "garbage"] + lines), (KO["Stream.test_collects_text_finish_reason_and_usage.3"], "stop", {"prompt_tokens": 12, "completion_tokens": 5}))

    def test_check_can_stop_the_read_and_stream_errors_surface(self):
        seen = []

        def check():
            seen.append(1)
            if len(seen) == 2:
                raise AC.Cancelled()
        with self.assertRaises(AC.Cancelled):
            AC.read_stream(self.sse({"choices": [{"delta": {"content": "a"}}]}, {"choices": [{"delta": {"content": "b"}}]}), check)
        with self.assertRaises(RuntimeError):
            AC.read_stream(self.sse({"error": {"message": "slot unavailable"}}))


class Reply(Fails):
    def run_with(self, outputs, rq=None, **k):
        calls, outs = [], iter(outputs)

        def generate(messages, schema, max_tokens, left):
            calls.append({"messages": messages, "schema": schema, "max_tokens": max_tokens, "left": left})
            raw, finish = next(outs)
            return raw, finish, {"prompt_tokens": 100, "completion_tokens": 20}
        return calls, (lambda: AC.reply(rq or AC.parse_request(body()), generate, new_id=ids(), **k))

    def test_good_first_answer(self):
        calls, go = self.run_with([(json.dumps({"text": KO["Reply.test_good_first_answer.1"], "tool_calls": [{"name": "guide_analysis_step", "input": {"step": "input", "reason": "r"}}]}), "stop")])
        out = go()
        self.assertEqual((out["stop_reason"], out["tool_mode"], out["profile"], out["attempts"]), ("tool_use", "schema", "local", 1))
        self.assertEqual(out["usage"], {"input_tokens": 100, "output_tokens": 20})
        self.assertEqual((len(calls), calls[0]["max_tokens"]), (1, AC.LIMITS["max_output_tokens"]))
        self.assertEqual(calls[0]["schema"], AC.build_schema(TOOLS))
        self.assertNotIn("fallback", out)

    def test_bad_answer_is_retried_once_then_502(self):
        bad = (json.dumps({"text": "x", "tool_calls": [{"name": "guide_analysis_step", "input": {"step": "nope", "reason": "r"}}]}), "stop")
        calls, go = self.run_with([bad, (json.dumps({"text": KO["Reply.test_bad_answer_is_retried_once_then_502.1"], "tool_calls": []}), "stop")])
        out = go()
        self.assertEqual((out["attempts"], out["stop_reason"], out["usage"]["input_tokens"], len(calls)), (2, "end_turn", 200, 2))
        calls, go = self.run_with([bad, bad, bad])
        e = self.fails("assistant_bad_output", 502, go)
        self.assertTrue(e.retryable)
        self.assertEqual((len(calls), e.details["attempts"]), (2, 2))
        self.assertTrue(i18n.resolve(e.details["problems"])[0].startswith("tool_calls[0].input.step"))   # the problem list stays as messages — the server renders it in the requested language

    def test_no_retry_when_time_is_short(self):
        now = [0.0]

        def clock():
            now[0] += 60.0
            return now[0]
        calls, go = self.run_with([(KO["Reply.test_no_retry_when_time_is_short.1"], "stop"), (KO["Reply.test_no_retry_when_time_is_short.2"], "stop")], timeout_s=120, clock=clock)
        e = self.fails("assistant_bad_output", 502, go)
        self.assertEqual((len(calls), e.details["attempts"]), (1, 1))

    def test_no_tools_is_plain_text_mode(self):
        calls, go = self.run_with([(KO["Reply.test_no_tools_is_plain_text_mode.1"], "stop")], rq=AC.parse_request(body(tools=None)))
        out = go()
        self.assertEqual((out["tool_mode"], out["content"], calls[0]["schema"]), ("none", [{"type": "text", "text": KO["Reply.test_no_tools_is_plain_text_mode.2"]}], None))

    def test_truncated_answer_is_returned_as_max_tokens_without_retry(self):
        calls, go = self.run_with([(KO["Reply.test_truncated_answer_is_returned_as_max_tokens_without_retry.1"], "length")])
        out = go()
        self.assertEqual((out["stop_reason"], out["content"], len(calls)), ("max_tokens", [{"type": "text", "text": KO["Reply.test_truncated_answer_is_returned_as_max_tokens_without_retry.2"]}], 1))


class Upstream(unittest.TestCase):
    def test_errors_map_to_codes(self):
        e = AC.upstream_error(400, 'HTTP 400: the request exceeds the available context size, try increasing it', context_tokens=8192)
        self.assertEqual((e.code, e.status, e.retryable, e.details), ("assistant_context_too_long", 422, False, {"context_tokens": 8192}))
        e = AC.upstream_error(None, "ReadTimeout", timed_out=True)
        self.assertEqual((e.code, e.status, e.retryable), ("assistant_timeout", 504, True))
        e = AC.upstream_error(500, "HTTP 500: boom")
        self.assertEqual((e.code, e.status, e.retryable), ("llm_failed", 502, True))
        self.assertEqual(AC.upstream_error(None, "ConnectionError: refused").code, "llm_failed")
        e = AC.upstream_error(400, "HTTPError: HTTP 400: number of repetitions exceeds sane defaults")    # the runtime rejects the request — resending gives the same
        self.assertEqual((e.code, e.status, e.retryable, e.details["source"]), ("bad_request", 400, False, "local_llm"))
        e = AC.upstream_error(None, "ConnectionError: HTTPConnectionPool(host='127.0.0.1', port=8080): Read timed out.")   # a streaming answer stalled
        self.assertEqual((e.code, e.status), ("assistant_timeout", 504))


class Language(Fails):
    """Response sentences as ids and values — they go out in the requested language, and Korean (headerless requests) is the pinned Korean text as is. The text sent to the model does not depend on the language."""
    HANGUL = __import__("re").compile(KO["Language.1"])

    def under(self, lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def shown(self, e) -> str:                                         # the text the server puts in: ServiceError(e.code, e.msg or e.message) → text()
        return i18n.text_of(e.msg or e.message)

    def test_request_errors_keep_korean_and_follow_the_request_language(self):
        cases = {   # request → pinned Korean (down to the byte)
            "no_id": ({"messages": []}, KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.1"]),
            "other": (body(expected_server_instance_id="x"), KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.2"]),
            "dup": (body(tools=[GUIDE, GUIDE]), KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.3"]),
            "deep": (body(tools=[{"name": "t", "input_schema": {"type": "object", "properties": {"a": {"type": "array", "minItems": 2001}}}}]),
                     KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.4"]),
            "block": (body(messages=[{"role": "user", "content": [{"type": "image"}]}]),
                      KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.5"]),
            "purpose": (body(purpose="x"), KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.6"]),
            "over": (body(system="s" * 7000), KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.7"]),
        }
        for name, (b, ko) in cases.items():
            with self.subTest(name=name):
                def go():
                    with self.assertRaises(AC.AssistantError) as cm:
                        AC.check_instance(b, "sid-1")
                        AC.parse_request(b)
                    return cm.exception
                e = go()
                self.assertEqual((e.message, str(e), self.shown(e)), (ko, ko, ko))          # headerless request · text kept in records = pinned Korean
                self.assertEqual(self.under("ko", lambda: self.shown(go())), ko)
                en = self.under("en", lambda: self.shown(go()))
                self.assertFalse(self.HANGUL.search(en), en)
                self.assertEqual(self.under("en", lambda: go().message), ko)                # .message is the source text whatever the request language
        self.assertEqual(self.under("en", lambda: self.shown(self.fails("bad_request", 400, AC.parse_request, body(purpose="x")))), "purpose must be one of chat, analysis.")
        e = self.fails("bad_request", 400, AC.parse_request, [1])                            # a spot blocked in front of the server — uses an existing id
        self.assertEqual((e.message, e.msg.id), (KO["Language.test_request_errors_keep_korean_and_follow_the_request_language.8"], "request.json_object_required"))

    def test_bad_output_problems_are_korean_text_and_sentences_for_the_response(self):
        with self.assertRaises(AC.BadOutput) as cm:
            AC.parse_output(json.dumps({"text": 3, "tool_calls": [{"name": "nope", "input": {}}] * 5}), TOOLS, new_id=ids())
        e = cm.exception
        ko = [KO["Language.test_bad_output_problems_are_korean_text_and_sentences_for_the_response.1"], KO["Language.test_bad_output_problems_are_korean_text_and_sentences_for_the_response.2"], KO["Language.test_bad_output_problems_are_korean_text_and_sentences_for_the_response.3"], KO["Language.test_bad_output_problems_are_korean_text_and_sentences_for_the_response.4"],
              KO["Language.test_bad_output_problems_are_korean_text_and_sentences_for_the_response.5"], KO["Language.test_bad_output_problems_are_korean_text_and_sentences_for_the_response.6"]]
        self.assertEqual((e.problems, str(e)), (ko, "; ".join(ko)))
        self.assertEqual(i18n.resolve(e.msgs), ko)
        def under_en():                                                                    # even when raised inside an English request, .problems · str(e) are the source text (Korean)
            with self.assertRaises(AC.BadOutput) as c2:
                AC.parse_output(json.dumps({"text": 3, "tool_calls": [{"name": "nope", "input": {}}] * 5}), TOOLS, new_id=ids())
            return c2.exception.problems, str(c2.exception)
        self.assertEqual(self.under("en", under_en), (ko, "; ".join(ko)))
        self.assertEqual(i18n.resolve(e.msgs, "en")[:3], ["text: not a string", "tool_calls: 5, at most 4", "tool_calls[0].name: tool that cannot be used: 'nope'"])
        with self.assertRaises(AC.BadOutput) as cm:                                           # the schema validator's text (English) stays as text, without an id
            AC.parse_output(json.dumps({"text": "a", "tool_calls": [{"name": "guide_analysis_step", "input": {"step": "x", "reason": "r"}}]}), TOOLS, new_id=ids())
        self.assertEqual(cm.exception.msgs, cm.exception.problems)
        self.assertTrue(cm.exception.problems[0].startswith("tool_calls[0].input.step: 'x' is not one of"))

    def test_reply_failure_carries_the_problem_sentences(self):
        bad = json.dumps({"text": "x", "tool_calls": {}})
        with self.assertRaises(AC.AssistantError) as cm:
            AC.reply(AC.parse_request(body()), lambda m, s, n, left: (bad, "stop", {}), 120)
        e = cm.exception
        self.assertEqual((e.message, i18n.resolve(e.details["problems"])), (KO["Language.test_reply_failure_carries_the_problem_sentences.1"], [KO["Language.test_reply_failure_carries_the_problem_sentences.2"]]))
        self.assertEqual((e.msg.text("en"), i18n.resolve(e.details["problems"], "en")),
                         ("The local model's reply is not in the agreed shape. Try sending it again.", ["tool_calls: not a list"]))

    def test_upstream_errors_cut_the_korean_where_they_did_and_keep_other_languages_in_the_limit(self):
        text = "HTTPError: HTTP 400: " + "q" * 700
        e = AC.upstream_error(400, text)
        old = f"{KO['Language.test_upstream_errors_cut_the_korean_where_they_did_and_keep_other_languages_in_the_limit.1']}{text}"[:500]
        self.assertEqual((e.message, self.shown(e)), (old, old))
        en = e.msg.text("en")
        self.assertTrue(len(en) <= 500 and en.endswith("…") and en.startswith("The local LLM did not accept this request."), en[:80])
        e = AC.upstream_error(502, "ConnectionError: " + "w" * 800)
        self.assertEqual(e.message, f"{KO['Language.test_upstream_errors_cut_the_korean_where_they_did_and_keep_other_languages_in_the_limit.2']}{'w' * 800}"[:500])
        self.assertTrue(len(e.msg.text("en")) <= 500 and e.msg.text("en").startswith("LLM call failed (local): "))
        self.assertEqual(AC.upstream_error(None, "", timed_out=True).message, KO["Language.test_upstream_errors_cut_the_korean_where_they_did_and_keep_other_languages_in_the_limit.3"])
        self.assertEqual(AC.upstream_error(None, "", timed_out=True).msg.text("en"), "The local LLM did not reply within 120 seconds.")

    def test_capability_notes_and_reasons_follow_the_request_language(self):
        c = AC.capability(model_path="/m/a.gguf", observed={"state": "ready"}, context_tokens=8192)
        self.assertEqual(c["note"], KO["Language.test_capability_notes_and_reasons_follow_the_request_language.1"])
        self.assertEqual(c["tools"]["after_tool_result"], {"proposal": "tool_choice_none", "read": "auto",
                                                          "note": KO["Language.test_capability_notes_and_reasons_follow_the_request_language.2"]})
        en = self.under("en", lambda: AC.capability(model_path="/m/a.gguf", observed={"state": "ready"}, context_tokens=8192))
        self.assertFalse(self.HANGUL.search(json.dumps(en, ensure_ascii=False)))
        self.assertIn("{type: none}", en["tools"]["after_tool_result"]["note"])                # the braces are not placeholders — they go out as is
        self.assertEqual({k: v for k, v in en.items() if k not in ("note", "tools")}, {k: v for k, v in c.items() if k not in ("note", "tools")})
        self.assertEqual({k: i18n.source_text(v) for k, v in AC.UNSUPPORTED.items()},
                         {"sample_mode": KO["Language.test_capability_notes_and_reasons_follow_the_request_language.3"], "no_manager": KO["Language.test_capability_notes_and_reasons_follow_the_request_language.4"],
                          "no_model": KO["Language.test_capability_notes_and_reasons_follow_the_request_language.5"],
                          "context_too_small": KO["Language.test_capability_notes_and_reasons_follow_the_request_language.6"], "state_unknown": KO["Language.test_capability_notes_and_reasons_follow_the_request_language.7"]})
        self.assertTrue(all(isinstance(v, i18n.Msg) for v in AC.UNSUPPORTED.values()))
        self.assertEqual({k: i18n.text_of(v, "en") for k, v in AC.UNSUPPORTED.items()},
                         {"sample_mode": "In sample mode, the assistant chat does not use the local LLM.", "no_manager": "This server has no local LLM manager.",
                          "no_model": "There is no local LLM model. Install a local LLM model first.",
                          "context_too_small": "The local LLM's context length is too short for the assistant chat (at least 4096 tokens).",
                          "state_unknown": "The state of the local LLM could not be read."})

    def test_what_the_model_reads_does_not_depend_on_the_request_language(self):
        b = body(messages=[{"role": "user", "content": "a"}, {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "read_common_task", "input": {}}]},
                           {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "r"}]}], tool_choice={"type": "none"})
        def sent():
            rq = AC.parse_request(b)
            return AC.to_chat(rq), AC.build_schema(rq["tools"], rq["tool_choice"])
        self.assertEqual(self.under("en", sent), sent())
        self.assertEqual(self.under("ja", sent), sent())


class KoreanTable(Fails):
    """The Korean of response sentences is the pinned text as is — one per spot (a wrongly chosen id or a missing value is caught here). English requests get English (no Hangul)."""
    HANGUL = __import__("re").compile(KO["KoreanTable.1"])

    def under(self, lang, fn):
        tok = i18n.use(lang)
        try:
            return fn()
        finally:
            i18n.reset(tok)

    def raised(self, body):
        with self.assertRaises(AC.AssistantError) as cm:
            AC.check_instance(body, "sid")
            AC.parse_request(body)
        return cm.exception

    def test_every_request_check_keeps_its_korean_and_has_english(self):
        self.assertEqual(sorted(KO_REQUEST), sorted(KT_REQ))
        seen = set()
        for name, body in KT_REQ.items():
            with self.subTest(name=name):
                e = self.raised(body)
                ko = KO_REQUEST[name]
                self.assertEqual((e.message, str(e), i18n.text_of(e.msg or e.message)), (ko, ko, ko))
                self.assertEqual(self.under("ko", lambda: i18n.text_of(self.raised(body).msg)), ko)
                en = self.under("en", lambda: i18n.text_of(self.raised(body).msg))
                self.assertFalse(self.HANGUL.search(en), en)
                self.assertNotEqual(en, ko)
                seen.add(e.msg.id)
        heads = ("assistant.schema.", "assistant.field.", "assistant.tools.", "assistant.choice.", "assistant.messages.", "assistant.request.")
        want = {k for k in i18n.catalog("ko")["messages"] if k.startswith(heads)} | {"assistant.instance_id_required", "assistant.other_server_expected", "assistant.over_limit"}
        self.assertEqual(seen, want)                                                      # every message id of the request check is exercised

    def test_every_output_problem_keeps_its_korean_and_has_english(self):
        self.assertEqual(sorted(KO_OUTPUT), sorted(KT_OUT))
        seen = set()
        for name, (raw, kw) in KT_OUT.items():
            with self.subTest(name=name):
                with self.assertRaises(AC.BadOutput) as cm:
                    AC.parse_output(raw, [KT_GUIDE], kw.get("choice", ("auto", None)), kw.get("envelope", True), kw.get("truncated", False), lambda: "call_x")
                e = cm.exception
                self.assertEqual((e.problems, str(e), i18n.resolve(e.msgs)), (KO_OUTPUT[name], "; ".join(KO_OUTPUT[name]), KO_OUTPUT[name]))
                en = i18n.resolve(e.msgs, "en")
                self.assertEqual(len(en), len(KO_OUTPUT[name]))
                self.assertFalse(any(self.HANGUL.search(x) for x in en), en)
                seen.update(m.id for m in e.msgs if isinstance(m, i18n.Msg))
        self.assertEqual(seen, {k for k in i18n.catalog("ko")["messages"] if k.startswith("assistant.output.")})   # every message id of answer reading too

    def test_every_upstream_failure_keeps_its_korean_and_has_english(self):
        seen = set()
        for name, (status, text, timed_out) in KT_UP.items():
            with self.subTest(name=name):
                e = AC.upstream_error(status, text, timed_out=timed_out, context_tokens=8192)
                self.assertEqual((e.message, i18n.text_of(e.msg)), (KO_UPSTREAM[name], KO_UPSTREAM[name]))
                en = e.msg.text("en")
                self.assertFalse(self.HANGUL.search(en.replace(text, "")), en)            # the runtime's text (a value) is data
                seen.add(e.msg.params["text"].id if e.msg.id == "text.clip" else e.msg.id)
        self.assertEqual(seen, {k for k in i18n.catalog("ko")["messages"] if k.startswith("assistant.upstream.")} | {"interpret.llm_failed_profile"})

    def test_the_text_sent_to_the_model_is_pinned(self):
        import hashlib

        def sent():
            out = []
            for body in KT_PROMPT.values():
                rq = AC.parse_request(body)
                out.append({"schema": AC.build_schema(rq["tools"], rq["tool_choice"]), "chat": AC.to_chat(rq), "instruction": AC.instruction(rq["tools"], rq["tool_choice"])})
            return hashlib.sha256(json.dumps(out, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.assertEqual(sent(), PINNED_PROMPT)
        self.assertEqual(self.under("en", sent), PINNED_PROMPT)


class Capability(unittest.TestCase):
    def test_ready_runtime(self):
        c = AC.capability(model_path="/m/Qwen3-14B-Q4_K_M.gguf", observed={"state": "ready", "model_matches": True}, context_tokens=8192)
        self.assertEqual((c["supported"], c["reason"], c["state"], c["ready"], c["starts_on_request"]), (True, None, "ready", True, True))
        self.assertEqual((c["contract"], c["endpoint"], c["profile"], c["external_fallback"]), (1, "POST /api/v1/assistant/messages", "local", False))
        self.assertEqual(c["model"], {"file": "Qwen3-14B-Q4_K_M.gguf", "matches_config": True})
        after = c["tools"].pop("after_tool_result")
        self.assertEqual((after["proposal"], after["read"]), ("tool_choice_none", "auto"))      # the rule from the measurements — after a proposal tool's result the app sends none
        self.assertEqual(c["tools"], {"supported": True, "mode": "schema", "max_tools": 8, "max_calls_per_reply": 4, "tool_choice": True})
        self.assertEqual(c["limits"], {"request_bytes": 65536, "system_chars": 6000, "tools_chars": 6000, "messages": 24, "message_chars": 8000,
                                       "total_chars": 20000, "max_output_tokens": 1024, "context_tokens": 8192, "prepare_wait_s": 45,
                                       "timeout_s": 120, "client_timeout_s": 180, "concurrent": 1})
        self.assertEqual((c["storage"], c["cancel"]), ({"conversation": "none", "log": "metadata_only"}, "close_connection"))
        json.dumps(c)

    def test_states_follow_observation_and_the_running_prepare_job(self):
        cap = lambda **k: AC.capability(model_path="/m/a.gguf", context_tokens=8192, **k)      # noqa: E731
        self.assertEqual((cap(observed={"state": "stopped"})["state"], cap(observed={"state": "stopped"})["ready"]), ("stopped", False))
        self.assertEqual(cap(observed={"state": "stopped"}, job_state="checking")["state"], "starting")
        self.assertEqual(cap(observed={"state": "loading"}, job_state="loading")["state"], "loading")
        self.assertEqual(cap(observed={"state": "weird"})["state"], "unavailable")
        self.assertEqual(cap(observed=None)["state"], "unavailable")
        manual = cap(observed={"state": "stopped"}, mode="manual", target="remote_device", shared_runtime=False)
        self.assertEqual((manual["starts_on_request"], manual["target"], manual["shared_runtime"], manual["supported"]), (False, "remote_device", False, True))

    def test_unsupported_reasons(self):
        self.assertEqual(AC.capability(sample=True)["target"], "sample")
        cases = {"sample_mode": (AC.capability(sample=True, model_path="/m/a.gguf"), "sample"), "no_manager": (AC.capability(manager=False), "unavailable"),
                 "state_unknown": (AC.capability(unknown=True), "unavailable"),
                 "no_model": (AC.capability(model_path=None, observed={"state": "ready"}), "no_model"),
                 "context_too_small": (AC.capability(model_path="/m/a.gguf", observed={"state": "ready"}, context_tokens=1536), "ready")}
        for reason, (c, state) in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual((c["supported"], c["reason"], c["state"], c["ready"], c["starts_on_request"]), (False, reason, state, False, False))
                self.assertIn(reason, AC.UNSUPPORTED)
        unknown = AC.capability(model_path="/m/a.gguf", observed={"state": "ready"}, context_tokens=None)
        self.assertEqual((unknown["supported"], unknown["limits"]["context_tokens"]), (True, None))   # not blocked when the context length is unknown


if __name__ == "__main__":
    unittest.main()
