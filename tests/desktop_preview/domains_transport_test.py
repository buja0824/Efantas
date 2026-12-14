"""Optional domain reads stay isolated across navigation, errors and shutdown."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('read_api', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/read_api.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class DomainsTransportTest(unittest.TestCase):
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
        self.client.domainsReady.connect(lambda value: self.received.append(json.loads(value)))
        self.client.connectionChanged.connect(self.connections.append)
        self.addCleanup(self.client.stop)

    def test_reads_only_when_visible_and_coalesces_refreshes(self):
        self.client.refresh()
        self.assertEqual([c[0] for c in self.calls], ['/api/home', '/api/state'])
        self.client.watchDomains(True)
        self.client._read_domains()
        self.assertEqual([c[0] for c in self.calls[2:]], ['/api/domains'])

    def test_navigation_aborts_old_read_and_old_callback_cannot_clear_new_read(self):
        self.client.watchDomains(True)
        _, callback, reply = self.calls[-1]
        self.client.watchDomains(False)
        self.client.watchDomains(True)
        new_reply = self.calls[-1][2]
        callback(True, b'{"domains": []}', 200)
        reply.abort.assert_called_once()
        self.assertEqual(self.received, [])
        self.assertIs(self.client.domains_reply, new_reply)
        self.calls[-1][1](True, b'{"domains": []}', 200)
        self.assertEqual(self.received[-1]['status'], 'ready')

    def test_optional_errors_leave_base_connection_untouched(self):
        self.client.watchDomains(True)
        for ok, body, status, expected in [(False, b'{}', 404, 'unsupported'), (False, b'{}', 403, 'denied'),
            (False, b'{}', 503, 'offline'), (True, b'[]', 200, 'invalid'), (True, b'{bad', 200, 'invalid')]:
            self.calls[-1][1](ok, body, status)
            self.assertEqual(self.received[-1]['status'], expected)
            self.client._read_domains()
        self.assertEqual(self.connections, [])

    def test_close_suppresses_pending_callback_and_further_network_reads(self):
        self.client.watchDomains(True)
        callback = self.calls[-1][1]
        self.client.stop()
        callback(True, b'{"domains": []}', 200)
        self.client.watchDomains(True)
        self.assertEqual(self.received, [])
        self.assertEqual(len(self.calls), 1)


if __name__ == '__main__':
    unittest.main()
