"""Read-only optional endpoints: lifecycle, errors and late responses, without HTTP."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('read_api', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/read_api.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class OperationsTransportTest(unittest.TestCase):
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
        self.client.operationsReady.connect(lambda value: self.received.append(json.loads(value)))
        self.client.connectionChanged.connect(self.connections.append)
        self.addCleanup(self.client.stop)

    def test_optional_routes_are_dormant_until_visible_and_coalesce_inflight_reads(self):
        self.client.refresh()
        self.assertEqual([call[0] for call in self.calls], ['/api/home', '/api/state'])
        self.client.watchOperations(True)
        self.client._read_operations()
        self.assertEqual([call[0] for call in self.calls[2:]], ['/api/search/aux', '/api/search/policy'])

    def test_unsupported_endpoint_does_not_change_main_connection(self):
        self.client.watchOperations(True)
        self.calls[0][1](False, b'{}', 404)
        self.calls[1][1](True, b'{"active": false}', 200)
        self.assertEqual([packet['status'] for packet in self.received], ['unsupported', 'ready'])
        self.assertEqual(self.connections, [])

    def test_hiding_cancels_requests_and_ignores_previous_generation(self):
        self.client.watchOperations(True)
        old = self.calls[:]
        self.client.watchOperations(False)
        for _, callback, reply in old:
            reply.abort.assert_called_once()
            callback(True, b'{"late": true}', 200)
        self.assertEqual(self.received, [])
        self.client.watchOperations(True)
        self.calls[-1][1](True, b'{}', 200)
        self.assertEqual(len(self.received), 1)

    def test_invalid_and_denied_responses_stay_distinct(self):
        self.client.watchOperations(True)
        self.calls[0][1](True, b'[]', 200)
        self.calls[1][1](False, b'{}', 403)
        self.assertEqual([packet['status'] for packet in self.received], ['invalid', 'denied'])
        self.client.stop()
        self.client.watchOperations(True)
        self.assertEqual(len(self.calls), 2)


if __name__ == '__main__':
    unittest.main()
