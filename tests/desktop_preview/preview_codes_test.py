"""New legacy-preview code guidance keeps diagnostics and never replays work."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "preview_codes_test.json").read_text(encoding="utf-8")
)

import copy
import unittest

import prompt_error_code_test as existing


class PreviewCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        existing.PromptErrorCodeTest.setUpClass()

    def setUp(self):
        self.fixture = existing.PromptErrorCodeTest('test_code_502_identifies_connection_failure_without_korean_substring')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_interpretation_failure_is_not_diagnosed_as_a_connection_failure(self):
        f = self.fixture
        raw = _KO["text_058cdac8f74d"]
        f.preview(502, {'code': 'interpretation_failed', 'error': raw})
        f.assert_stopped()
        self.assertEqual(f.flow.state['preview_message_key'], 'prompt.native.preview_interpretation_failed')
        self.assertFalse(f.flow.state.get('llm_connection_error'))
        self.assertEqual(f.flow.state['preview_error']['message'], raw)

    def test_proposed_validation_codes_have_specific_status_bound_guidance(self):
        f = self.fixture
        for index, (code, status) in enumerate((('bad_request', 400), ('request_empty', 400),
                ('domain_invalid', 400), ('domain_version_mismatch', 409), ('llm_profile_invalid', 400)), 1):
            with self.subTest(code=code):
                f.preview(status, {'code': code, 'error': 'Original server diagnostic'})
                f.assert_stopped(index)
                self.assertEqual(f.flow.state['preview_message_key'], 'prompt.native.preview_' + code)
                self.assertFalse(f.flow.state.get('llm_connection_error'))
                self.assertEqual(f.flow.state['preview_error']['code'], code)

    def test_sllm_code_without_advice_packet_has_a_non_retrying_preparation_hint(self):
        f = self.fixture
        f.preview(503, {'code': 'sllm_not_ready', 'error': 'Local model not ready'})
        f.assert_stopped()
        self.assertEqual(f.flow.state['preview_message_key'], 'prompt.native.preview_sllm_not_ready')
        self.assertFalse(f.flow.state.get('llm_connection_error'))
        self.assertNotIn('sllm_retry', f.flow.state)

    def test_wrong_status_or_success_with_a_failure_code_never_advances(self):
        f = self.fixture
        for index, (code, status) in enumerate((('interpretation_failed', 400), ('request_empty', 502),
                ('domain_version_mismatch', 400), ('bad_request', 200), ('sllm_not_ready', 503.0)), 1):
            with self.subTest(code=code, status=status):
                f.preview(status, {'ok': True, 'code': code, 'error': 'Contradictory response'}, ok=True)
                f.assert_stopped(index)
                self.assertEqual(f.flow.state['preview_message_key'], 'prompt.native.preview_failed')

    def test_explicit_unknown_code_uses_neutral_guidance_and_keeps_raw_detail(self):
        f = self.fixture
        f.preview(409, {'code': 'future_domain_code', 'error': _KO["text_d8be0eae2441"]})
        f.assert_stopped()
        self.assertFalse(f.flow.state.get('llm_connection_error'))
        self.assertEqual(f.flow.state['preview_message_key'], 'prompt.native.preview_failed')
        self.assertNotIn(_KO["text_70030740cae2"], f.flow.state['message'])
        self.assertEqual(f.flow.state['preview_error']['message'], _KO["text_d8be0eae2441"])

    def test_known_hint_uses_app_language_but_server_message_and_request_stay_original(self):
        f = self.fixture
        for index, language in enumerate(('ko', 'en'), 1):
            f.app.setProperty('efantas_app_language', language)
            raw = _KO["text_cf74ac70d66c"] + 'x' * 700
            packet = {'code': 'domain_version_mismatch', 'error': raw}
            before = copy.deepcopy(packet)
            f.preview(409, packet)
            f.assert_stopped(index)
            self.assertIn(_KO["text_b731281f45b4"] if language == 'ko' else 'execution plan', f.flow.state['message'])
            self.assertEqual(f.flow.state['preview_error']['message'], raw)
            self.assertEqual(packet, before)


if __name__ == '__main__':
    unittest.main()
