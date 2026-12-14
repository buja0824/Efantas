"""Manual search preview guidance without backend imports or network traffic."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "chain_preview_test.json").read_text(encoding="utf-8")
)

import copy
import json
import unittest

import search_restart_test as existing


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


class ManualPreviewAdviceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        existing.SearchTest.setUpClass()
        cls.app = existing.SearchTest.app

    def setUp(self):
        self.fixture = existing.SearchTest('test_mismatched_preview_is_not_approved')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        previous = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', previous)
        self.app.setProperty('efantas_app_language', 'ko')
        self.states = []
        self.fixture.client.stateChanged.connect(lambda raw: self.states.append(json.loads(raw)))

    def begin(self, action='restart_search'):
        f = self.fixture
        f.data = {'action': action, 'expected_revision': f.config['requested']['revision']}
        if action == 'start_search':
            f.data.update(request='find a plate containing 7', source='selected-video=0',
                          domain='plate', domain_version='2',
                          llm={'query_compile': 'local', 'report': 'report-fixture',
                               'server_chat': 'chat-fixture'})
        original = copy.deepcopy((f.data, f.state, f.device, f.config, f.catalog))
        start = len(f.calls)
        f.client.prepare(json.dumps(f.data))
        for value in (f.catalog, f.state, f.device, f.config, f.state):
            f.calls[-1][3](200, value, True)
        self.assertEqual([call[:2] for call in f.calls[start:]], [
            ('GET', '/api/domains'), ('GET', '/api/state'), ('GET', '/api/device'),
            ('GET', '/api/device/config'), ('GET', '/api/state'),
            ('POST', '/api/search/preview')])
        self.assertTrue(f.client.busy)
        return start, original

    def reject(self, status, packet, *, action='restart_search', ok=False):
        f = self.fixture
        start, original = self.begin(action)
        raw_packet = copy.deepcopy(packet)
        f.calls[-1][3](status, packet, ok)
        self.assertEqual(packet, raw_packet)
        self.assertEqual((f.data, f.state, f.device, f.config, f.catalog), original)
        self.assertEqual(f.client.state['outcome'], 'rejected')
        self.assertFalse(f.client.busy)
        self.assertFalse(f.client.unresolved)
        self.assertIsNone(f.client.review)
        self.assertIsNone(f.client.command)
        self.assertFalse(f.path.exists())
        self.assertEqual(len(f.calls) - start, 6)
        before = list(f.calls)
        f.client.submit('unapproved-fixture-token')
        f.client.refresh()
        for _ in range(4):
            self.app.processEvents()
        self.assertEqual(f.calls, before)
        self.assertFalse(any(call[:2] in (('POST', '/api/search'),
                                        ('POST', '/api/device/deploy')) for call in f.calls))

    def test_known_codes_have_same_specific_guidance_in_new_and_restart_review(self):
        f = self.fixture
        for action in ('start_search', 'restart_search'):
            for code, status in CONTRACT.items():
                with self.subTest(action=action, code=code):
                    raw = 'Original diagnostic <fixture>&: ' + code
                    self.reject(status, {'code': code, 'error': raw}, action=action)
                    self.assertEqual(f.client.state['app_message_key'],
                                     'prompt.native.preview_' + code)
                    self.assertEqual(f.client.state['preview_error'],
                                     {'http_status': status, 'code_present': True,
                                      'code': code, 'message': raw})
                    self.assertEqual(self.states[-1]['preview_error']['message'], raw)
                    self.assertNotIn('<fixture>', f.client.state['message'])

    def test_profile_error_is_purpose_neutral_for_both_app_languages(self):
        f = self.fixture
        for language in ('ko', 'en'):
            self.app.setProperty('efantas_app_language', language)
            self.reject(400, {'code': 'llm_profile_invalid', 'error': 'report fixture'},
                        action='start_search')
            message = f.client.state['message']
            self.assertNotIn(_KO["text_e341a9015004"] if language == 'ko' else 'selected interpretation', message)
            for label in ((_KO["text_dccabf6a1249"], _KO["text_752e5f7f7076"], _KO["text_118d5a978bf5"]) if language == 'ko'
                          else ('interpretation', 'report', 'chat')):
                self.assertIn(label, message)

    def test_wrong_http_status_never_uses_a_known_code_or_prose_diagnosis(self):
        f = self.fixture
        for code, required in CONTRACT.items():
            for status in (200, None, False, float(required), str(required),
                           400 if required != 400 else 502):
                with self.subTest(code=code, status=status):
                    self.reject(status, {'ok': True, 'code': code,
                                        'error': _KO["text_d8be0eae2441"]}, ok=True)
                    self.assertEqual(f.client.state['app_message_key'],
                                     'prompt.native.preview_failed')

    def test_explicit_unknown_null_malformed_code_prevents_legacy_guessing(self):
        f = self.fixture
        for code in ('future_preview_code', '', None, False, 0, [], {}, '<raw>', 'x' * 65):
            with self.subTest(code=code):
                self.reject(502, {'code': code, 'error': _KO["text_d8be0eae2441"]})
                self.assertEqual(f.client.state['app_message_key'], 'prompt.native.preview_failed')
                self.assertTrue(f.client.state['preview_error']['code_present'])

    def test_codeless_old_server_keeps_compatibility_and_raw_diagnostic(self):
        f = self.fixture
        raw = _KO["text_fb498ce940bb"]
        self.reject(502, {'error': raw})
        self.assertEqual(f.client.state['app_message_key'], 'prompt.native.preview_llm_unreachable')
        self.assertFalse(f.client.state['preview_error']['code_present'])
        raw = 'Old-server fixture diagnostic <raw>& — ' + 'x' * 1200
        self.reject(500, {'error': raw})
        self.assertFalse(f.client.state.get('app_message_key'))
        self.assertEqual(f.client.state['preview_error']['message'], raw)
        self.assertEqual(f.client.state['message'], raw[:600])
        self.assertEqual(self.states[-1]['preview_error']['message'], raw)

    def test_non_object_and_non_string_error_payloads_remain_generic(self):
        f = self.fixture
        for packet in (None, [], 'fixture', {'code': ['llm_unreachable'], 'error': {}},
                       {'error': 99}):
            with self.subTest(packet=packet):
                self.reject(502, packet)
                self.assertEqual(f.client.state['app_message_key'], 'prompt.native.preview_failed')
                self.assertIsNone(f.client.state['preview_error']['message'])

    def test_http200_code_with_otherwise_valid_preview_never_becomes_a_review(self):
        f = self.fixture
        for code in ('bad_request', 'future_preview_code', None, []):
            with self.subTest(code=code):
                self.reject(200, self.success_packet(code=code), ok=True)
                self.assertEqual(f.client.state['app_message_key'], 'prompt.native.preview_failed')

    def test_non_integer_success_status_cannot_approve_an_otherwise_valid_preview(self):
        f = self.fixture
        for status in (200.0, '200', True):
            with self.subTest(status=status):
                self.reject(status, self.success_packet(), ok=True)
                self.assertEqual(f.client.state['app_message_key'], 'prompt.native.preview_failed')

    def test_unrelated_later_rejection_clears_previous_preview_error(self):
        f = self.fixture
        self.reject(502, {'code': 'llm_unreachable', 'error': 'old fixture detail'})
        f.client.allow_restart = False
        f.client.prepare(json.dumps(f.data))
        self.assertEqual(f.client.state['outcome'], 'rejected')
        self.assertNotIn('preview_error', f.client.state)
        self.assertNotIn('app_message_key', f.client.state)
        self.assertNotIn('old fixture detail', json.dumps(f.client.state))

    def success_packet(self, **updates):
        f = self.fixture
        return {'ok': True, 'request': 'find leaves',
                'domain': {'name': 'leaves', 'version': '1'},
                'config_revision': f.config['requested']['revision'],
                'llm_revision': 'llm-r1', 'llm_profiles': copy.deepcopy(f.preview_profiles),
                'preview_token': 'fixture-manual-token', 'preview_ttl_s': 300,
                'executable': True, 'blockers': [], 'questions': [],
                'interpretation': {'query_id': 'fixture-query', 'summary': 'fixture summary'},
                **updates}

    def test_valid_success_is_review_only_and_clears_previous_error_context(self):
        f = self.fixture
        self.reject(400, {'code': 'llm_profile_invalid', 'error': 'first fixture'})
        start, original = self.begin()
        f.calls[-1][3](200, self.success_packet(), True)
        self.assertEqual(f.client.state['outcome'], 'review')
        self.assertIsNotNone(f.client.review)
        self.assertIsNone(f.client.command)
        self.assertFalse(f.client.busy)
        self.assertFalse(f.path.exists())
        self.assertNotIn('preview_error', f.client.state)
        self.assertNotIn('app_message_key', f.client.state)
        self.assertEqual((f.data, f.state, f.device, f.config, f.catalog), original)
        self.assertEqual(len(f.calls) - start, 6)
        f.client.submit('wrong-fixture-token')
        self.assertEqual(len(f.calls) - start, 6)
        self.assertEqual(f.client.review['preview']['preview_token'], 'fixture-manual-token')

    def test_existing_permission_unresolved_and_stale_configuration_guards_precede_preview(self):
        f = self.fixture
        f.client.allow_restart = False
        f.client.prepare(json.dumps(f.data))
        self.assertEqual(f.calls, [])
        f.client.allow_restart = True
        f.client.unresolved = True
        f.client.prepare(json.dumps(f.data))
        self.assertEqual(f.calls, [])
        f.client.unresolved = False
        f.config['applied']['manifest_synced'] = False
        f.client.prepare(json.dumps(f.data))
        for value in (f.catalog, f.state, f.device, f.config, f.state):
            if f.client.busy:
                f.calls[-1][3](200, value, True)
        self.assertEqual(f.client.state['outcome'], 'rejected')
        self.assertTrue(all(call[0] == 'GET' for call in f.calls))
        self.assertFalse(f.path.exists())

    def test_late_preview_failure_after_close_is_ignored(self):
        f = self.fixture
        self.begin()
        f.client.close()
        before = copy.deepcopy(f.client.state)
        f.calls[-1][3](400, {'code': 'domain_invalid', 'error': 'late fixture'}, False)
        self.assertEqual(f.client.state, before)
        self.assertNotIn('preview_error', f.client.state)
        self.assertFalse(f.path.exists())


if __name__ == '__main__':
    unittest.main()
