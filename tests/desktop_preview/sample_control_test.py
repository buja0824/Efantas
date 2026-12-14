"""Native boundary checks without a renderer, device, or operations server."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "sample_control_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('sample_control', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/sample_control.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SampleControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='efantas-control-boundary-')
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'session.json'
        self.descriptor = {'protocol': module.PROTOCOL, 'origin': 'http://127.0.0.1:12345', 'token': 'a' * 64}
        self.write(self.descriptor)
        self.read = Mock(origin=self.descriptor['origin'])
        self.client = module.SampleControlClient(self.path, self.read)
        self.addCleanup(self.client.close)
        self.calls = []
        self.client._request = lambda method, path, body, callback: self.calls.append((method, path, body, callback))
        self.session = {'protocol': module.PROTOCOL, 'sample': True, 'revision': 0, 'commands': {},
                        'status': 'idle', 'job_busy': False, 'cameras': [{'id': 'fixture', 'name': _KO["text_a5fd9b4f1cab"]}]}

    def write(self, value):
        self.path.write_text(json.dumps(value))

    def command(self, **changes):
        return json.dumps({'action': 'start', 'revision': 0, 'request': _KO["text_3cabecb3c8cc"], 'camera': 'fixture', **changes})

    def authorize(self):
        self.client.refresh()
        self.calls[-1][-1](200, self.session, True)

    def test_descriptor_requires_fixture_protocol_token_and_exact_loopback_origin(self):
        for changes in [{'protocol': 'ops'}, {'token': 'bad'}, {'origin': 'https://127.0.0.1:1'},
                        {'origin': 'http://example.com:80'}, {'origin': 'http://user:pass@127.0.0.1:80'},
                        {'origin': 'http://127.0.0.1:80/path'}, {'origin': 'http://127.0.0.1:80?x=y'},
                        {'origin': 'http://127.0.0.1:99999'}]:
            with self.subTest(changes=changes):
                self.write({**self.descriptor, **changes})
                with self.assertRaises(ValueError):
                    module.read_descriptor(self.path)

    def test_sample_identity_is_not_translated_or_relaxed_by_app_language(self):
        self.addCleanup(self.app.setProperty, 'efantas_app_language', 'ko')
        for language in ('ko', 'en'):
            self.app.setProperty('efantas_app_language', language)
            self.authorize()
            self.assertTrue(self.client.available)
            for cameras in ([{'id':'fixture', 'name':'Sample camera'}],
                            [{'id':'fixture', 'name':'other'}],
                            [{'id':'other', 'name':self.session['cameras'][0]['name']}], []):
                with self.subTest(language=language, cameras=cameras):
                    self.client.refresh()
                    self.calls[-1][-1](200, {**self.session, 'cameras':cameras}, True)
                    self.assertFalse(self.client.available)
                    self.assertTrue(all(method == 'GET' for method, *_ in self.calls))

    def test_no_post_before_handshake_or_on_ordinary_server_response(self):
        self.client.submit(self.command())
        self.assertTrue(all(method == 'GET' for method, *_ in self.calls))
        self.calls[-1][-1](200, {'backend': 'sample'}, True)
        self.client.submit(self.command())
        self.assertFalse(self.client.available)
        self.assertTrue(all(method == 'GET' for method, *_ in self.calls))

    def test_invalid_session_status_revision_and_source_never_send_post(self):
        self.authorize()
        for changes in [{'revision': True}, {'revision': 99}, {'camera': '/tmp/video.mp4'},
                        {'request': ''}, {'action': 'aux'}, {'request': 2}]:
            with self.subTest(changes=changes):
                self.client.submit(self.command(**changes))
                self.assertTrue(all(method == 'GET' for method, *_ in self.calls))

    def test_unknown_result_stays_locked_without_record_and_resolves_only_from_receipt(self):
        self.authorize()
        self.client.submit(self.command())
        command = self.calls[-1]
        self.client.submit(self.command())
        self.assertEqual(sum(method == 'POST' for method, *_ in self.calls), 1)
        command[-1](None, None, False)
        command_id = command[2]['command_id']
        self.assertEqual(self.client.unresolved, command_id)
        self.calls[-1][-1](200, self.session, True)
        self.client.submit(self.command())
        self.assertEqual(sum(method == 'POST' for method, *_ in self.calls), 1)
        self.assertEqual(self.client.outcome, 'unknown')
        self.client.refresh()
        self.calls[-1][-1](200, {**self.session, 'revision': 1, 'status': 'running', 'commands': {command_id: {'outcome': 'accepted'}}}, True)
        self.assertIsNone(self.client.unresolved)
        self.assertEqual(self.client.outcome, 'accepted')
        self.client.close()
        self.client.submit(self.command())
        self.assertEqual(sum(method == 'POST' for method, *_ in self.calls), 1)

    def test_exact_domain_and_version_are_forwarded_with_confirmed_request(self):
        self.authorize()
        self.client.submit(self.command(domain='warehouse_demo', domain_version='1'))
        method, path, body, _ = self.calls[-1]
        self.assertEqual((method, path), ('POST', '/api/search'))
        self.assertEqual((body['domain'], body['domain_version']), ('warehouse_demo', '1'))

    def test_partial_or_path_like_domain_selection_never_sends_post(self):
        self.authorize()
        for changes in [{'domain': 'warehouse_demo'}, {'domain_version': '1'}, {'domain': None, 'domain_version': '1'},
                        {'domain': '../secret', 'domain_version': '1'}, {'domain': 'warehouse_demo', 'domain_version': ''}]:
            with self.subTest(changes=changes):
                self.client.submit(self.command(**changes))
                self.assertTrue(all(method == 'GET' for method, *_ in self.calls))


if __name__ == '__main__':
    unittest.main()
