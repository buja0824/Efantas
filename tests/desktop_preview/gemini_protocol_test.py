"""Gemini wire contract tests; no credentials, network, or model invocation."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "gemini_protocol_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('gemini_protocol_test_module', ROOT / 'deploy/desktop_preview/assistant_protocol.py')
protocol = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(protocol)


def reply(parts, finish='STOP'):
    return {'candidates': [{'content': {'role': 'model', 'parts': parts}, 'finishReason': finish}]}


class GeminiProtocolTest(unittest.TestCase):
    def test_model_url_and_optional_models_prefix(self):
        expected = 'https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent'
        self.assertEqual(protocol.endpoint('gemini', 'gemini-test'), expected)
        self.assertEqual(protocol.endpoint('gemini', 'models/gemini-test'), expected)

    def test_model_cannot_inject_url_or_query(self):
        for model in ('../secret', 'gemini:generateContent?key=secret', 'https://elsewhere/', '', None, 'models/models/x', 'x#key', 'x?key'):
            with self.subTest(model=model), self.assertRaises(ValueError):
                protocol.endpoint('gemini', model)

    def test_fixture_endpoint_override_is_preserved(self):
        with patch.dict(protocol.PROVIDERS, {'gemini': ('Gemini', 'http://127.0.0.1:8765/gemini')}):
            self.assertEqual(protocol.endpoint('gemini', 'gemini-test'), 'http://127.0.0.1:8765/gemini')

    def test_auth_header_is_provider_specific(self):
        self.assertEqual(protocol.request_headers('gemini', 'test-key'), {'x-goog-api-key': 'test-key'})
        self.assertEqual(protocol.request_headers('openai', 'test-key'), {'Authorization': 'Bearer test-key'})
        self.assertEqual(protocol.request_headers('claude', 'test-key'),
                         {'x-api-key': 'test-key', 'anthropic-version': '2023-06-01'})

    def test_native_payload_and_json_schema(self):
        history = [{'role': 'user', 'content': _KO["text_6ed7d516a644"]}]
        before = copy.deepcopy(history)
        body = protocol.payload('gemini', 'gemini-test', history, protocol.APP_TOOLS)
        self.assertEqual(body['contents'], [{'role': 'user', 'parts': [{'text': history[0]['content']}]}])
        self.assertEqual(body['systemInstruction']['parts'][0]['text'], protocol.SYSTEM)
        self.assertNotIn('model', body)
        self.assertNotIn('messages', body)
        declarations = body['tools'][0]['functionDeclarations']
        self.assertEqual(declarations[1]['parametersJsonSchema'], protocol.APP_TOOLS[1]['parameters'])
        self.assertNotIn('parameters', declarations[1])
        self.assertIs(declarations[1]['parametersJsonSchema']['additionalProperties'], False)
        self.assertEqual(history, before)

    def test_empty_tools_omits_tool_declarations(self):
        self.assertNotIn('tools', protocol.payload('gemini', 'gemini-test', [], []))

    def test_named_tool_and_system_for_discovery(self):
        spec = protocol.tool('model_advice', 'Select existing models.')
        body = protocol.payload('gemini', 'gemini-test', [], [spec], system='custom', tool_choice='model_advice')
        self.assertEqual(body['systemInstruction'], {'parts': [{'text': 'custom'}]})
        self.assertEqual(body['toolConfig'], {'functionCallingConfig': {'mode': 'ANY', 'allowedFunctionNames': ['model_advice']}})
        for provider, field, choice in [('openai', 'instructions', 'function'), ('claude', 'system', 'tool')]:
            with self.subTest(provider=provider):
                body = protocol.payload(provider, 'model', [], [spec], system='custom', tool_choice='model_advice')
                self.assertEqual(body[field], 'custom')
                self.assertEqual(body['tool_choice'], {'type': choice, 'name': 'model_advice'})

    def test_tool_choice_must_be_declared(self):
        for provider in protocol.PROVIDERS:
            with self.subTest(provider=provider), self.assertRaises(ValueError):
                protocol.payload(provider, 'model', [], protocol.APP_TOOLS, tool_choice='shell')

    def test_visible_text_excludes_thought_but_continuation_retains_it(self):
        parts = [{'text': 'internal reasoning', 'thought': True, 'thoughtSignature': 'opaque-thought'},
                 {'text': _KO["text_54ecc85e62af"], 'thoughtSignature': 'opaque-answer'}]
        result = reply(parts)
        continuation, text, calls = protocol.response('gemini', result)
        self.assertEqual(text, _KO["text_54ecc85e62af"])
        self.assertEqual(calls, [])
        self.assertEqual(continuation, [result['candidates'][0]['content']])
        continuation[0]['parts'][0]['text'] = 'changed'
        self.assertEqual(parts[0]['text'], 'internal reasoning')

    def test_parallel_tool_round_preserves_signatures_ids_and_same_names(self):
        parts = [{'functionCall': {'name': 'read_app_context', 'args': {}, 'id': 'provided-id'}, 'thoughtSignature': 'opaque-A'},
                 {'functionCall': {'name': 'read_app_context', 'args': {}}}]
        continuation, text, calls = protocol.response('gemini', reply(parts))
        self.assertEqual(text, '')
        self.assertNotEqual(calls[0]['id'], calls[1]['id'])
        history = [{'role': 'user', 'content': 'Check twice.'}] + continuation
        protocol.append_result('gemini', history, calls[0]['id'], {'connected': True})
        protocol.append_result('gemini', history, calls[1]['id'], {'connected': False})
        self.assertEqual(len(history), 3)
        self.assertEqual(history[-1], {'role': 'user', 'parts': [
            {'functionResponse': {'name': 'read_app_context', 'id': 'provided-id', 'response': {'connected': True}}},
            {'functionResponse': {'name': 'read_app_context', 'response': {'connected': False}}}]})
        body = protocol.payload('gemini', 'gemini-test', history, protocol.APP_TOOLS)
        self.assertEqual(body['contents'][1]['parts'], parts)
        self.assertEqual(body['contents'][2], history[2])

    def test_no_arguments_tool_accepts_omitted_args(self):
        _, _, calls = protocol.response('gemini', reply([{'functionCall': {'name': 'read_app_context'}}]))
        self.assertEqual(calls[0]['args'], {})

    def test_empty_function_name_rejected_before_dispatch(self):
        for name in ('', '  '):
            with self.subTest(name=name), self.assertRaises(ValueError):
                protocol.response('gemini', reply([{'functionCall': {'name': name, 'args': {}}}]))

    def test_result_uses_latest_round_when_local_ids_repeat(self):
        history = []
        for name, wire_id in [('read_app_context', 'first'), ('mcp_get_status', 'second')]:
            continuation, _, calls = protocol.response('gemini', reply([{'functionCall': {'name': name, 'id': wire_id}}]))
            history.extend(continuation)
            protocol.append_result('gemini', history, calls[0]['id'], {'ok': True})
        self.assertEqual(history[-1]['parts'][0]['functionResponse']['name'], 'mcp_get_status')
        self.assertEqual(history[-1]['parts'][0]['functionResponse']['id'], 'second')

    def test_tool_response_does_not_merge_into_user_text(self):
        history = [{'role': 'model', 'parts': [{'functionCall': {'name': 'read_app_context'}}]},
                   {'role': 'user', 'parts': [{'text': 'A separate message.'}]}]
        protocol.append_result('gemini', history, 'gemini-part-0', {'ok': True})
        self.assertEqual(len(history), 3)

    def test_tool_response_rejects_unmatched_call(self):
        for ident in ('gemini-part-2', 'gemini-part--1', 'wire-id', None):
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                protocol.append_result('gemini', [{'role': 'model', 'parts': [{'text': 'Hello'}]}], ident, {})

    def test_response_rejects_malformed_calls(self):
        for function in (None, {}, {'name': 'read_app_context', 'args': []},
                         {'name': 'read_app_context', 'id': None}, {'name': 'read_app_context', 'id': ''},
                         {'name': 'read_app_context', 'id': 'a' * 201}, {'name': 'a' * 101}):
            with self.subTest(function=function), self.assertRaises(ValueError):
                protocol.response('gemini', reply([{'functionCall': function}]))

    def test_response_limits_tool_count(self):
        with self.assertRaises(ValueError):
            protocol.response('gemini', reply([{'functionCall': {'name': 'read_app_context'}}] * 9))

    def test_blocked_malformed_and_thought_only_responses(self):
        for value in ({}, {'error': {'message': 'private provider text'}}, {'candidates': []},
                      {'promptFeedback': {'blockReason': 'SAFETY'}}, reply([], 'SAFETY'),
                      reply([{'text': 'Rejected content'}], 'RECITATION'),
                      reply([{'text': 'thought only', 'thought': True}]), reply([{'text': '  '}]),
                      reply([None]), reply([{'text': 'not finished'}], 'FINISH_REASON_UNSPECIFIED')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                protocol.response('gemini', value)

    def test_truncated_text_is_marked_and_truncated_tool_is_never_dispatched(self):
        _, text, calls = protocol.response('gemini', reply([{'text': 'Partial answer'}], 'MAX_TOKENS'))
        self.assertIn(_KO["text_e1f7dcd09caa"], text)
        self.assertFalse(calls)
        with self.assertRaises(ValueError):
            protocol.response('gemini', reply([{'functionCall': {'name': 'read_app_context'}}], 'MAX_TOKENS'))

    def test_unknown_provider_rejected(self):
        for operation in (lambda: protocol.request_headers('other', 'test'),
                          lambda: protocol.payload('other', 'model', [], []),
                          lambda: protocol.response('other', {})):
            with self.assertRaises(ValueError):
                operation()


if __name__ == '__main__':
    unittest.main()
