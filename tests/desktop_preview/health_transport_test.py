"""Health is optional, bounded to one GET and detached when the dialog closes."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication

spec=importlib.util.spec_from_file_location('read',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/read_api.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class HealthTransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.client=module.ReadApiClient('http://127.0.0.1:12345');self.client.running=True
        self.calls=[];self.messages=[];self.connections=[]
        def get(path,cb=None,**kw):
            reply=Mock();self.calls.append((path,cb,reply,kw));return reply
        self.client._get=get
        self.client.healthReady.connect(lambda raw:self.messages.append(json.loads(raw)))
        self.client.connectionChanged.connect(self.connections.append)
        self.addCleanup(self.client.stop)
    def test_hidden_dialog_never_queries_health_and_visible_refresh_is_one_get(self):
        self.client.refreshHealth();self.assertEqual(self.calls,[])
        self.client.watchHealth(True);self.client.refreshHealth()
        self.assertEqual([c[0] for c in self.calls],['/api/health'])
        self.assertEqual(self.calls[0][3]['limit'],256*1024)
    def test_closed_and_reopened_dialog_ignores_old_response(self):
        self.client.watchHealth(True);old=self.calls[-1]
        self.client.watchHealth(False);self.client.watchHealth(True);new=self.calls[-1]
        old[1](True,b'{"ok":true,"service":"efantas-ops-web"}',200)
        old[2].abort.assert_called_once();self.assertFalse(self.messages);self.assertIs(self.client.health_reply,new[2])
    def test_optional_errors_and_wrong_service_do_not_change_base_connection(self):
        for code,body,ok,expected in [(404,b'{}',False,'unsupported'),(403,b'{}',False,'denied'),(500,b'{}',False,'offline'),
                                      (200,b'[]',True,'invalid'),(200,b'{"ok":true,"service":"other"}',True,'invalid')]:
            self.client.watchHealth(True);self.calls[-1][1](ok,body,code)
            self.assertEqual(self.messages[-1]['status'],expected);self.client.watchHealth(False)
        self.assertEqual(self.connections,[])
    def test_success_preserves_server_nulls_and_zero(self):
        self.client.watchHealth(True);self.calls[-1][1](True,b'{"ok":true,"service":"efantas-ops-web","uptime_s":0,"device":{"last_ok_at":null}}',200)
        self.assertEqual(self.messages[-1]['data']['uptime_s'],0);self.assertIsNone(self.messages[-1]['data']['device']['last_ok_at'])
    def test_stopping_client_suppresses_late_reply_and_repoll(self):
        self.client.watchHealth(True);old=self.calls[-1];self.client.stop();old[1](True,b'{}',200);self.client.refreshHealth()
        self.assertEqual(len(self.calls),1);self.assertEqual(self.messages,[])


if __name__=='__main__':unittest.main()
