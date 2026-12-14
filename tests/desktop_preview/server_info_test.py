"""Server information keeps unknown observations distinct from healthy operation."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "server_info_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

spec=importlib.util.spec_from_file_location('info',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/server_info.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class Client(QObject):
    healthReady=Signal(str)
    origin='http://localhost:8792'


class ServerInfoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.client=Client();self.client.watchHealth=Mock();self.client.refreshHealth=Mock()
        self.dialog=module.ServerInfoDialog(self.client);self.addCleanup(self.dialog.close)
    def emit(self,status,data=None):
        self.client.healthReady.emit(json.dumps({'status':status,'data':data,'receivedAt':'received-time'}))
    def test_null_observation_is_not_a_disconnection_and_zero_is_preserved(self):
        fields=module.facts({'mode':'edge','uptime_s':0,'device':{'last_ok_at':None,'last_error':None},'commands':{'evicted':0}})
        self.assertEqual(fields[_KO["text_cdd314b35142"]],_KO["text_de430e298c07"]);self.assertEqual(fields[_KO["text_903eca1b4ea3"]],_KO["text_7716cde0520e"]);self.assertEqual(fields[_KO["text_67402c2c0920"]],'0')
        self.assertEqual(module.facts({})[_KO["text_c785daad4b21"]],_KO["text_dd0480003fa3"])
    def test_errors_keep_last_data_and_receipt_time_then_recovery_replaces_them(self):
        self.emit('ready',{'code':'old','device':{'last_error':'error'}})
        for status in ('offline','denied','unsupported','invalid'):
            self.emit(status);self.assertEqual(self.dialog.fields['code'].text(),'old');self.assertIn(_KO["text_e545230b56fc"],self.dialog.status.text())
        self.emit('ready',{'code':'new'});self.assertEqual(self.dialog.fields['code'].text(),'new');self.assertEqual(self.dialog.fields['last_error'].text(),_KO["text_dd0480003fa3"])
    def test_sample_mode_does_not_publish_fake_device_observation(self):
        self.emit('ready',{'mode':'sample','device':{'last_ok_at':'fiction'}})
        self.assertIn(_KO["text_de430e298c07"],self.dialog.fields['last_contact'].text())
    def test_close_detaches_and_late_data_does_not_repaint(self):
        self.emit('ready',{'code':'old'});self.dialog.reject();self.emit('ready',{'code':'late'})
        self.assertEqual(self.dialog.fields['code'].text(),'old');self.client.watchHealth.assert_called_with(False)
        self.dialog.detach();self.assertEqual(self.client.watchHealth.call_count,2)


if __name__=='__main__':unittest.main()
