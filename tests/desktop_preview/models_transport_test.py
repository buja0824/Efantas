"""Optional device snapshot lifecycle, including an aborted response after re-entry."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('read_api', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/read_api.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ModelsTransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.client = module.ReadApiClient('http://127.0.0.1:12345')
        self.client.running = True
        self.calls, self.received, self.connections = [], [], []
        def get(path, finished=None, **kwargs):
            reply = Mock()
            self.calls.append((path, finished, reply))
            return reply
        self.client._get = get
        self.client.modelsReady.connect(lambda value: self.received.append(json.loads(value)))
        self.client.connectionChanged.connect(self.connections.append)
        self.addCleanup(self.client.stop)

    def test_hidden_screen_does_not_read_device_and_visible_reads_are_coalesced(self):
        self.client.refresh()
        self.assertEqual([call[0] for call in self.calls], ['/api/home', '/api/state'])
        self.client.watchModels(True)
        self.client._read_models()
        self.assertEqual([call[0] for call in self.calls[2:]], ['/api/device'])

    def test_old_response_cannot_replace_new_request_after_navigation(self):
        self.client.watchModels(True)
        _, old_callback, old_reply = self.calls[-1]
        self.client.watchModels(False)
        self.client.watchModels(True)
        new_reply = self.calls[-1][2]
        old_callback(True, b'{"old": true}', 200)
        old_reply.abort.assert_called_once()
        self.assertEqual(self.received, [])
        self.assertIs(self.client.models_reply, new_reply)
        self.calls[-1][1](True, b'{"cards": []}', 200)
        self.assertEqual(self.received[-1]['data'], {'cards': []})

    def test_optional_failures_do_not_change_the_main_connection(self):
        self.client.watchModels(True)
        for ok, body, status, expected in [(False, b'{}', 404, 'unsupported'), (False, b'{}', 403, 'denied'),
                                           (False, b'{}', 503, 'offline'), (True, b'[]', 200, 'invalid')]:
            self.calls[-1][1](ok, body, status)
            self.assertEqual(self.received[-1]['status'], expected)
            self.client._read_models()
        self.assertEqual(self.connections, [])

    def test_stop_prevents_new_requests_and_suppresses_pending_callbacks(self):
        self.client.watchModels(True)
        callback = self.calls[-1][1]
        self.client.stop()
        callback(True, b'{}', 200)
        self.client.watchModels(True)
        self.assertEqual(self.received, [])
        self.assertEqual(len(self.calls), 1)


if __name__ == '__main__':
    unittest.main()
