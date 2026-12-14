"""Native request language follows the app, including receipt and cancel paths."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "request_language_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qt_test_isolation import isolate_qt_paths
_storage = tempfile.TemporaryDirectory(prefix='efantas-request-language-')
isolate_qt_paths(_storage.name)
from PySide6.QtCore import QCoreApplication, QLocale

ROOT = Path(__file__).resolve().parents[2]
APP = QCoreApplication.instance() or QCoreApplication([])


def load(name):
    spec = importlib.util.spec_from_file_location('request_language_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class ReachedTransport(Exception):
    pass


class Wire:
    def __init__(self): self.requests = []
    def capture(self, request, *args):
        self.requests.append((request, args))
        raise ReachedTransport()
    get = post = sendCustomRequest = capture


class RequestLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {name: load(name) for name in ('chain_control', 'promotion_control', 'registration_api', 'sample_control', 'sllm_client')}

    def setUp(self):
        old_language = APP.property('efantas_app_language'); old_default = QLocale()
        self.addCleanup(APP.setProperty, 'efantas_app_language', old_language)
        self.addCleanup(QLocale.setDefault, old_default)

    def transport(self, language, os_language):
        APP.setProperty('efantas_app_language', language); QLocale.setDefault(QLocale(os_language))
        wire = Wire(); origin = 'http://127.0.0.1:12345'
        fake = SimpleNamespace(network=wire, read_client=SimpleNamespace(origin=origin),
                               descriptor={'origin': origin, 'token': 'a' * 64},
                               api=SimpleNamespace(origin=origin, transport_available=True), closed=False,
                               timeout_ms=6000,
                               _allowed_request=lambda *args: True)
        return fake, wire

    def test_all_request_builders_send_current_app_language_despite_opposite_os(self):
        m = self.modules; receipt = '/api/device/command/' + 'a' * 32
        cases = [
            ('chain_job', m['chain_control'].ChainClient._request, 'GET', '/api/device/job', None),
            ('chain_cancel', m['chain_control'].ChainClient._request, 'POST', '/api/device/job/cancel', {'command_id': 'a' * 32}),
            ('chain_receipt', m['chain_control'].ChainClient._request, 'GET', receipt, None),
            ('promotion_receipt', m['promotion_control'].PromotionClient._request, 'GET', receipt, None),
            ('promotion_save', m['promotion_control'].PromotionClient._request, 'POST', '/api/promotion/synthetic', {'to': 'canary'}),
            ('sample_read', m['sample_control'].SampleControlClient._request, 'GET', m['sample_control'].SESSION_PATH, None),
            ('sample_stop', m['sample_control'].SampleControlClient._request, 'POST', '/api/search/stop', {'command_id': 'a' * 32}),
            ('restore_receipt', m['sample_control'].RestoreControlClient._request, 'GET', receipt, None),
            ('registration_receipt', m['registration_api'].RegistrationClient._command_request, 'GET', receipt, None),
            ('registration_save', m['registration_api'].RegistrationClient._command_request, 'POST', m['registration_api'].REGISTER_PATH, {'synthetic': True}),
            ('sllm_read', m['sllm_client'].SllmClient._request, 'GET', '/api/sllm/status', None),
            ('sllm_cancel', m['sllm_client'].SllmClient._request, 'POST', '/api/sllm/jobs/sllm_synthetic/cancel', {}),
        ]
        # Reuse loaded modules while changing the app property between requests.
        # A cached module/OS language would fail the second pass.
        for language, os_language, expected in [('ko', 'en_US', 'ko'), ('en', 'ko_KR', 'en'), ('ja', 'en_US', 'ko'), (None, 'en_US', 'ko')]:
            for name, call, method, path, body in cases:
                with self.subTest(language=language, case=name):
                    fake, wire = self.transport(language, os_language)
                    if name.startswith('sample'):
                        fake._allowed_request = lambda method, path: m['sample_control'].SampleControlClient._allowed_request(fake, method, path)
                    elif name.startswith('restore'):
                        fake._allowed_request = lambda method, path: m['sample_control'].RestoreControlClient._allowed_request(fake, method, path)
                    with self.assertRaises(ReachedTransport):
                        call(fake, method, path, body, method == 'GET' if name.startswith('registration') else lambda *_: None)
                    self.assertEqual(len(wire.requests), 1)
                    request, args = wire.requests[0]
                    self.assertEqual(bytes(request.rawHeader('Accept-Language')), expected.encode())
                    self.assertEqual(request.url().path(), path)
                    self.assertEqual(request.url().host(), '127.0.0.1')
                    if body is not None:
                        raw = args[-1]
                        self.assertEqual(json.loads(bytes(raw) if not isinstance(raw, bytes) else raw), body)
                    if name.startswith(('sample', 'restore')):
                        self.assertEqual(bytes(request.rawHeader('X-Efantas-Sample-Token')), b'a' * 64)

    def test_model_prepare_uses_same_app_header_without_rewriting_user_input(self):
        module = self.modules['registration_api']
        draft = dict.fromkeys(module.FIELDS, '')
        draft.update(source='hf', name='synthetic/model', note=_KO["text_b922be2be03c"])
        for language, os_language in [('en', 'ko_KR'), ('ko', 'en_US')]:
            fake, wire = self.transport(language, os_language)
            fake.busy = fake.unresolved = fake.journal_error = False
            fake.cancel = lambda: None; fake.epoch = 0; fake.emit_state = lambda *_: None
            fake.read_client.running = True; fake.read_client.connection = 'ready'
            with self.assertRaises(ReachedTransport):
                module.RegistrationClient.prepare(fake, json.dumps({'request_id': 'synthetic', 'draft': draft}))
            request, args = wire.requests[0]
            self.assertEqual(bytes(request.rawHeader('Accept-Language')), language.encode())
            self.assertEqual(json.loads(args[0])['declared']['note'], draft['note'])


if __name__ == '__main__': unittest.main()
