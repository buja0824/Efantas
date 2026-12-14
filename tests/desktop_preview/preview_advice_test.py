"""Preview guidance is selected by contract codes, never translated prose.

All responses are synthetic. This module imports only desktop adapters and Qt;
it does not import the server, read backend configuration, or send requests.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "preview_advice_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
from pathlib import Path
import unittest

import prompt_error_code_test as existing


spec = importlib.util.spec_from_file_location(
    'preview_errors_x', Path(__file__).resolve().parents[2]
    / 'deploy/desktop_preview/preview_errors.py')
advice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(advice)

CONTRACT = {
    'bad_request': 400,
    'request_empty': 400,
    'domain_invalid': 400,
    'domain_version_mismatch': 409,
    'llm_profile_invalid': 400,
    'llm_unreachable': 502,
    'interpretation_failed': 502,
    'sllm_not_ready': 503,
}
LEGACY_CONNECTION_TEXT = _KO["text_3d1ec7d32de8"]


class PreviewAdviceTest(unittest.TestCase):
    def test_every_known_code_requires_its_exact_integer_http_status(self):
        for code, expected_status in CONTRACT.items():
            for status in (200, 400, 409, 502, 503, None, False,
                           float(expected_status), str(expected_status)):
                with self.subTest(code=code, status=status):
                    packet = {'code': code, 'error': LEGACY_CONNECTION_TEXT}
                    original = copy.deepcopy(packet)
                    result = advice.classify(status, packet)
                    matched = type(status) is int and status == expected_status
                    self.assertEqual(result['message_key'], 'prompt.native.preview_'
                                     + (code if matched else 'failed'))
                    self.assertEqual(result['llm_connection_error'],
                                     matched and code == 'llm_unreachable')
                    self.assertEqual(result['preview_error']['message'], LEGACY_CONNECTION_TEXT)
                    self.assertEqual(result['preview_error']['code'], code)
                    self.assertEqual(result['preview_error']['http_status'],
                                     status if type(status) is int else None)
                    self.assertEqual(packet, original)

    def test_explicit_unknown_null_and_malformed_codes_disable_text_guessing(self):
        for code in ('future_failure', '', None, False, 0, [], {}, '<script>',
                     'A_CODE', 'x' * 65):
            with self.subTest(code=code):
                packet = {'code': code, 'error': LEGACY_CONNECTION_TEXT}
                result = advice.classify(502, packet)
                self.assertEqual(result['message_key'], 'prompt.native.preview_failed')
                self.assertFalse(result['llm_connection_error'])
                self.assertTrue(result['preview_error']['code_present'])
                self.assertEqual(result['preview_error']['message'], LEGACY_CONNECTION_TEXT)
                self.assertEqual(result['preview_error']['code'],
                                 code if code == 'future_failure' else None)

    def test_codeless_legacy_behavior_is_separate_from_explicit_null(self):
        result = advice.classify(502, {'error': LEGACY_CONNECTION_TEXT})
        self.assertTrue(result['llm_connection_error'])
        self.assertEqual(result['message_key'], 'prompt.native.preview_llm_unreachable')
        self.assertFalse(result['preview_error']['code_present'])
        self.assertIsNone(result['preview_error']['code'])
        raw = 'Old server diagnostic <script>fixture()</script> — ' + 'x' * 900
        result = advice.classify(500, {'error': raw})
        self.assertIsNone(result['message_key'])
        self.assertEqual(result['message'], raw)
        self.assertEqual(result['preview_error']['message'], raw)
        self.assertFalse(result['llm_connection_error'])

    def test_invalid_packets_and_non_string_errors_do_not_become_ui_prose(self):
        for packet in (None, False, [], 'fixture', {'error': {'message': 'object'}},
                       {'code': ['llm_unreachable'], 'error': 7}):
            with self.subTest(packet=packet):
                result = advice.classify(500, packet)
                self.assertEqual(result['message_key'], 'prompt.native.preview_failed')
                self.assertFalse(result['llm_connection_error'])
                self.assertIsNone(result['preview_error']['message'])
                self.assertNotIn('object', result['message'])

    def test_diagnostic_keeps_full_raw_detail_and_bounds_only_status_and_code(self):
        raw = '<script>diagnostic()</script> — ' + 'x' * 1400
        packet = {'code': 'interpretation_failed', 'error': raw,
                  'purpose': 'report', 'private_fixture': {'ignored': True}}
        original = copy.deepcopy(packet)
        for status in (-1, 0, 99, 600, '502', 502.0, True, 502):
            with self.subTest(status=status):
                result = advice.classify(status, packet)
                self.assertEqual(result['preview_error']['message'], raw)
                self.assertEqual(result['preview_error']['http_status'],
                                 502 if type(status) is int and status == 502 else None)
                self.assertNotIn('diagnostic()', result['message'])
                self.assertEqual(packet, original)

    def test_profile_error_does_not_guess_which_llm_purpose_failed(self):
        expected = advice.classify(400, {'code': 'llm_profile_invalid', 'error': 'fixture'})
        for purpose in ('query_compile', 'report', 'server_chat', None, 'future_purpose'):
            with self.subTest(purpose=purpose):
                result = advice.classify(400, {'code': 'llm_profile_invalid',
                                             'error': 'fixture', 'purpose': purpose})
                self.assertEqual(result, expected)
        self.assertNotIn(_KO["text_e341a9015004"], expected['message'])
        for purpose_label in (_KO["text_dccabf6a1249"], _KO["text_752e5f7f7076"], _KO["text_118d5a978bf5"]):
            self.assertIn(purpose_label, expected['message'])


class PromptProfileAdviceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        existing.PromptErrorCodeTest.setUpClass()

    def setUp(self):
        self.fixture = existing.PromptErrorCodeTest(
            'test_code_502_identifies_connection_failure_without_korean_substring')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_any_purpose_profile_error_is_neutral_in_korean_and_english(self):
        f = self.fixture
        calls = 0
        for language in ('ko', 'en'):
            f.app.setProperty('efantas_app_language', language)
            for purpose in ('query_compile', 'report', 'server_chat'):
                with self.subTest(language=language, purpose=purpose):
                    profile = 'unavailable-' + purpose
                    f.values['/api/llm/capabilities']['profiles'][profile] = {'available': False}
                    f.request['llm'] = {purpose: profile}
                    original = copy.deepcopy((f.request, f.values))
                    raw = 'Unavailable fixture profile for ' + purpose + ' <raw>&'
                    f.preview(400, {'code': 'llm_profile_invalid', 'error': raw})
                    calls += 1
                    f.assert_stopped(calls)
                    self.assertEqual(f.flow.state['preview_message_key'],
                                     'prompt.native.preview_llm_profile_invalid')
                    self.assertEqual(f.flow.state['preview_error']['message'], raw)
                    self.assertEqual((f.request, f.values), original)
                    self.assertEqual(f.chain.calls[-1][2]['llm'][purpose], profile)
                    message = f.flow.state['message']
                    self.assertNotIn(_KO["text_e341a9015004"] if language == 'ko' else 'selected interpretation',
                                     message)
                    for label in ((_KO["text_dccabf6a1249"], _KO["text_752e5f7f7076"], _KO["text_118d5a978bf5"]) if language == 'ko'
                                  else ('interpretation', 'report', 'chat')):
                        self.assertIn(label, message)
                    self.assertNotIn('<raw>', message)

    def test_previous_connection_diagnosis_cannot_leak_into_profile_error(self):
        f = self.fixture
        f.preview(502, {'code': 'llm_unreachable', 'error': 'first fixture'})
        self.assertTrue(f.flow.state['llm_connection_error'])
        f.preview(400, {'code': 'llm_profile_invalid', 'error': 'second fixture'})
        f.assert_stopped(2)
        self.assertFalse(f.flow.state.get('llm_connection_error'))
        self.assertEqual(f.flow.state['preview_error']['message'], 'second fixture')

    def test_non_integer_success_status_cannot_advance_an_automatic_preview(self):
        f = self.fixture
        packet = {'ok': True, 'domain': {'name': 'garden', 'version': '1'},
                  'interpretation': {'targets': [{'type': 'leaf'}], 'query_id': 'fixture-query'},
                  'preview_token': 'fixture-preview', 'preview_ttl_s': 60}
        for index, status in enumerate((200.0, '200', True), 1):
            with self.subTest(status=status):
                f.preview(status, packet, ok=True)
                f.assert_stopped(index)
                self.assertEqual(f.flow.state['preview_message_key'],
                                 'prompt.native.preview_failed')


if __name__ == '__main__':
    unittest.main()
