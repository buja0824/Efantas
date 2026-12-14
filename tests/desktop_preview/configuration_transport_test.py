"""Configuration reads refresh device cache first and retain its failure separately."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('read_api', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/read_api.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ConfigurationTransportTest(unittest.TestCase):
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
        self.client.configReady.connect(lambda value: self.received.append(json.loads(value)))
        self.client.connectionChanged.connect(self.connections.append)
        self.addCleanup(self.client.stop)

    def device_done(self, ok=True, body=b'{"remote_error": null}', status=200):
        self.calls[-1][1](ok, body, status)

    def test_reads_only_when_visible_and_serializes_device_then_config(self):
        self.client.refresh()
        self.assertEqual([c[0] for c in self.calls], ['/api/home', '/api/state'])
        self.client.watchConfig(True)
        self.client._read_config()
        self.assertEqual([c[0] for c in self.calls[2:]], ['/api/device'])
        self.device_done()
        self.assertEqual(self.calls[-1][0], '/api/device/config')
        self.client._read_config()
        self.calls[-1][1](True, b'{}', 200)
        self.assertEqual(self.received[-1]['deviceStatus'], 'ready')
        self.assertEqual(len(self.calls),4)

    def test_navigation_aborts_either_stage_and_ignores_late_callbacks(self):
        for stage in ('device', 'config'):
            self.client.watchConfig(True)
            if stage == 'config':
                self.device_done()
            _, callback, reply = self.calls[-1]
            self.client.watchConfig(False)
            self.client.watchConfig(True)
            new_reply = self.calls[-1][2]
            calls = len(self.calls)
            callback(True, b'{}', 200)
            reply.abort.assert_called_once()
            self.assertEqual(self.received, [])
            self.assertIs(self.client.config_reply, new_reply)
            self.assertEqual(len(self.calls),calls)
            self.client.watchConfig(False)

    def test_failed_device_refresh_cannot_be_hidden_by_successful_config_cache(self):
        for ok, body, status in [(True,b'{"remote_error":"failed"}',200), (False,b'{}',503), (True,b'{}',200)]:
            self.client.watchConfig(True)
            self.device_done(ok,body,status)
            self.calls[-1][1](True,b'{}',200)
            self.assertEqual(self.received[-1]['status'],'ready')
            self.assertEqual(self.received[-1]['deviceStatus'],'unavailable')
            self.client.watchConfig(False)
        self.assertEqual(self.connections,[])

    def test_optional_config_errors_leave_base_connection_untouched(self):
        self.client.watchConfig(True)
        for ok, body, status, expected in [(False,b'{}',404,'unsupported'),(False,b'{}',403,'denied'),
                (False,b'{}',503,'offline'),(True,b'[]',200,'invalid'),(True,b'{bad',200,'invalid')]:
            self.device_done()
            self.calls[-1][1](ok,body,status)
            self.assertEqual(self.received[-1]['status'],expected)
            self.client._read_config()
        self.assertEqual(self.connections,[])

    def test_close_suppresses_both_stages_and_further_reads(self):
        self.client.watchConfig(True)
        callback=self.calls[-1][1]
        self.client.stop()
        callback(True,b'{}',200)
        self.client.watchConfig(True)
        self.assertEqual(self.received,[])
        self.assertEqual(len(self.calls),1)


if __name__ == '__main__':
    unittest.main()
