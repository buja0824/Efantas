"""Deferred native preview replies use explicit codes without replaying work."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "prompt_error_code_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal


NATIVE = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
spec = importlib.util.spec_from_file_location('prompt_flow_x', NATIVE / 'prompt_flow.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class DeferredChain(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.read_client = SimpleNamespace(origin='http://127.0.0.1:9876', identity='fixture-prompt')
        self.busy = self.unresolved = self.journal_error = False
        self.workflow_owner = self.review = None
        self.calls, self.callbacks = [], []

    def _request(self, method, path, body, callback):
        self.calls.append((method, path, copy.deepcopy(body)))
        self.callbacks.append(callback)

    def reply(self, status, value, ok=False):
        callback = self.callbacks.pop(0)
        QTimer.singleShot(0, lambda: callback(status, value, ok))

    def _emit(self):
        self.stateChanged.emit(json.dumps({'busy': self.busy, 'unresolved': self.unresolved}))


class Planner:
    @staticmethod
    def select(*_):
        return {'domain': 'garden', 'version': '1'}, None

    @staticmethod
    def choices(*_):
        return [{'domain': 'garden', 'version': '1', 'targets': ['leaf']}]


class PromptErrorCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        previous = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', previous)
        self.app.setProperty('efantas_app_language', 'ko')
        directory = tempfile.TemporaryDirectory(prefix='efantas-prompt-code-')
        self.addCleanup(directory.cleanup)
        self.chain = DeferredChain()
        self.flow = module.PromptFlow(self.chain, Planner, Path(directory.name) / 'flow.json')
        self.addCleanup(self.flow.close)
        self.values = {'/api/domains': {}, '/api/llm/capabilities': {'revision': 'fixture-revision',
            'defaults': dict.fromkeys(('query_compile', 'report', 'server_chat'), 'local'),
            'profiles': {'local': {'available': True}}}}
        self.request = {'request': _KO["text_258e39a97b34"]}
        self.ready, self.states = [], []
        self.flow.state['request'] = self.request['request']
        self.flow.stateChanged.connect(lambda raw: self.states.append(json.loads(raw)))

    def settle(self):
        for _ in range(6):
            self.app.processEvents()

    def preview(self, status, value, *, ok=False):
        self.chain.workflow_owner = self.flow
        self.flow._preview(self.request, self.values, self.ready.append)
        self.assertTrue(self.flow.loading)
        self.assertEqual(self.flow.state['phase'], 'interpreting')
        self.chain.reply(status, value, ok)
        self.settle()

    def assert_stopped(self, expected_calls=1):
        self.assertEqual(self.flow.state['phase'], 'error')
        self.assertFalse(self.flow.active)
        self.assertFalse(self.flow.loading)
        self.assertFalse(self.flow.timer.isActive())
        self.assertEqual(self.ready, [])
        self.assertIsNone(self.flow.plan)
        self.assertIsNone(self.chain.workflow_owner)
        self.assertEqual(self.flow.state['request'], _KO["text_258e39a97b34"])
        self.assertEqual(len(self.chain.calls), expected_calls)
        self.assertTrue(all((method, path) == ('POST', '/api/search/preview')
                            for method, path, _ in self.chain.calls))
        before = copy.deepcopy(self.chain.calls)
        self.settle()
        self.assertEqual(self.chain.calls, before)

    def test_code_502_identifies_connection_failure_without_korean_substring(self):
        value = {'code': 'llm_unreachable', 'error': 'Cannot reach fixture interpretation service. <raw>&'}
        original = copy.deepcopy(value)
        self.preview(502, value)
        self.assert_stopped()
        self.assertTrue(self.flow.state['llm_connection_error'])
        self.assertEqual(self.flow.state['preview_message_key'], 'prompt.native.preview_llm_unreachable')
        self.assertEqual(self.flow.state['preview_error'], {'http_status': 502, 'code_present': True,
                         'code': 'llm_unreachable', 'message': value['error']})
        self.assertEqual(value, original)
        self.assertNotIn('<raw>', self.flow.state['message'])
        self.assertEqual(self.states[-1]['preview_error']['message'], value['error'])

    def test_code_based_app_guidance_uses_korean_and_english_without_touching_server_original(self):
        raw = _KO["text_80b289986fc6"] + 'x' * 507
        for index, language in enumerate(('ko', 'en'), 1):
            self.app.setProperty('efantas_app_language', language)
            self.preview(502, {'code': 'llm_unreachable', 'error': raw})
            self.assert_stopped(index)
            self.assertEqual(self.flow.state['preview_error']['message'], raw)
            message = self.flow.state['message']
            self.assertIn(_KO["text_9ddd533fe795"] if language == 'ko' else 'App chat keys and server keys', message)
            self.assertEqual(self.chain.calls[-1][2]['request'], _KO["text_258e39a97b34"])

    def test_present_unknown_or_malformed_codes_disable_legacy_text_guessing(self):
        raw = _KO["text_756f571309d8"]
        for index, code in enumerate(('other_failure', '', None, False, 1, [], {}, 'x' * 65, '<script>'), 1):
            with self.subTest(code=code):
                self.preview(502, {'code': code, 'error': raw})
                self.assert_stopped(index)
                self.assertFalse(self.flow.state.get('llm_connection_error', False))
                self.assertEqual(self.flow.state['preview_message_key'], 'prompt.native.preview_failed')
                self.assertEqual(self.flow.state['preview_error']['message'], raw)
                self.assertTrue(self.flow.state['preview_error']['code_present'])
                self.assertNotEqual(self.flow.state['message'], raw)

    def test_known_code_with_wrong_or_invalid_http_status_is_generic(self):
        raw = _KO["text_d8be0eae2441"]
        for index, status in enumerate((200, 400, 500, 503, None, False, 502.0, '502'), 1):
            with self.subTest(status=status):
                self.preview(status, {'code': 'llm_unreachable', 'error': raw})
                self.assert_stopped(index)
                self.assertFalse(self.flow.state.get('llm_connection_error', False))
                self.assertEqual(self.flow.state['preview_message_key'], 'prompt.native.preview_failed')
                self.assertEqual(self.flow.state['preview_error']['message'], raw)

    def test_code_in_an_apparently_successful_200_does_not_advance(self):
        self.preview(200, {'ok': True, 'code': 'llm_unreachable', 'error': 'Conflicting fixture response'}, ok=True)
        self.assert_stopped()
        self.assertFalse(self.flow.state.get('llm_connection_error', False))

    def test_codeless_old_server_retains_korean_compatibility_and_original_detail(self):
        raw = _KO["text_ac968ffc3183"]
        self.preview(502, {'error': raw})
        self.assert_stopped()
        self.assertTrue(self.flow.state['llm_connection_error'])
        self.assertFalse(self.flow.state['preview_error']['code_present'])
        self.assertIsNone(self.flow.state['preview_error']['code'])
        self.assertEqual(self.flow.state['preview_error']['message'], raw)

    def test_codeless_other_error_keeps_existing_original_presentation(self):
        raw = 'Unknown old-server fixture issue <raw>&'
        self.preview(500, {'error': raw})
        self.assert_stopped()
        self.assertFalse(self.flow.state.get('llm_connection_error', False))
        self.assertEqual(self.flow.state['message'], raw)
        self.assertNotIn('preview_message_key', self.flow.state)

    def test_sllm_503_advice_branch_is_unchanged_and_never_retries_itself(self):
        self.preview(503, {'code': 'llm_unreachable', 'error': 'raw/private/fixture',
                          'sllm': {'code': 'model_missing', 'action': 'raw fixture action'}, 'retry': True})
        self.assert_stopped()
        self.assertTrue(self.flow.state['sllm_retry'])
        self.assertEqual(self.flow.state['sllm_error']['code'], 'model_missing')
        self.assertNotIn('preview_error', self.flow.state)
        self.assertNotIn('preview_message_key', self.flow.state)
        self.assertFalse(self.flow.state.get('llm_connection_error', False))
        self.assertNotIn('raw', json.dumps(self.flow.state))

    def test_later_unknown_failure_cannot_inherit_the_previous_connection_hint(self):
        self.preview(502, {'code': 'llm_unreachable', 'error': 'First fixture error'})
        self.assertTrue(self.flow.state['llm_connection_error'])
        self.preview(502, {'code': 'fixture_unknown', 'error': _KO["text_d8be0eae2441"]})
        self.assert_stopped(2)
        self.assertFalse(self.flow.state.get('llm_connection_error', False))
        self.assertEqual(self.flow.state['preview_error']['code'], 'fixture_unknown')

    def test_new_general_error_or_prepare_permission_block_clears_previous_preview_context(self):
        self.chain.allow_search = False
        for index, trigger in enumerate((lambda: self.flow._error('New fixture guard blocked this request.'),
                                         lambda: self.flow.prepare(json.dumps(self.request))), 1):
            with self.subTest(trigger=index):
                self.preview(502, {'code': 'llm_unreachable', 'error': 'Old fixture preview diagnostic'})
                self.assertTrue(self.flow.state['llm_connection_error'])
                self.assertIn('preview_message_key', self.flow.state)
                trigger()
                self.settle()
                self.assert_stopped(index)
                self.assertNotIn('preview_message_key', self.flow.state)
                self.assertNotIn('preview_error', self.flow.state)
                self.assertNotIn('llm_connection_error', self.flow.state)
                self.assertNotIn('Old fixture preview diagnostic', json.dumps(self.flow.state))
                self.assertIn('New fixture guard' if index == 1 else _KO["text_52da6c971649"], self.flow.state['message'])

    def test_non_string_error_payload_never_becomes_an_arbitrary_ui_message(self):
        self.preview(502, {'code': ['llm_unreachable'], 'error': {'message': 'raw object'}})
        self.assert_stopped()
        self.assertEqual(self.flow.state['preview_error'],
                         {'http_status': 502, 'code_present': True, 'code': None, 'message': None})
        self.assertNotIn('raw object', self.flow.state['message'])

    def test_cancelled_and_closed_flows_ignore_late_error_callbacks(self):
        for mode in ('cancel', 'close'):
            with self.subTest(mode=mode):
                if mode == 'close':
                    self.flow.closed = False
                self.flow._preview(self.request, self.values, self.ready.append)
                getattr(self.flow, mode)()
                before = copy.deepcopy(self.flow.state)
                self.chain.reply(502, {'code': 'llm_unreachable', 'error': 'Late fixture response'})
                self.settle()
                self.assertEqual(self.flow.state, before)
                self.assertEqual(self.ready, [])
                self.assertNotIn('preview_error', self.flow.state)

    def test_success_remains_review_only_and_clears_previous_error_diagnostics(self):
        self.preview(502, {'code': 'llm_unreachable', 'error': 'First fixture error'})
        value = {'ok': True, 'domain': {'name': 'garden', 'version': '1'},
                 'interpretation': {'targets': [{'type': 'leaf'}], 'query_id': 'fixture-query'},
                 'preview_token': 'fixture-preview', 'preview_ttl_s': 60}
        self.preview(200, value, ok=True)
        self.assertEqual(self.ready, [self.values])
        self.assertFalse(self.flow.loading)
        self.assertNotIn('preview_error', self.flow.state)
        self.assertNotIn('preview_message_key', self.flow.state)
        self.assertFalse(self.flow.state.get('llm_connection_error', False))
        self.assertEqual(len(self.chain.calls), 2)
        self.assertIsNone(self.flow.plan)


if __name__ == '__main__':
    unittest.main()
