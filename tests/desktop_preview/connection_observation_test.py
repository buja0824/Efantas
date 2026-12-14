"""Legacy endpoint observations distinguish host loss from missing APIs; no sockets."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_observation_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import unittest
from PySide6.QtCore import QCoreApplication,QObject,Signal

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('read_api_x',ROOT/'deploy/desktop_preview/read_api.py')
api=importlib.util.module_from_spec(spec);spec.loader.exec_module(api)

class ObservationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QCoreApplication.instance() or QCoreApplication([])

    def observe(self,status,*,good=False):
        client=api.ReadApiClient('http://127.0.0.1:1')
        client.running=True;pending={};packets=[]
        client.connectionChanged.connect(lambda raw:packets.append(json.loads(raw)))
        def get(path,callback,**_):pending[path]=callback
        client._get=get
        client.refresh()
        for path in ('/api/home','/api/state'):
            body={'search':None,'cams':{},'recent_events':[]} if path=='/api/home' else {'search':None,'events':[]}
            pending[path](good,json.dumps(body).encode() if good else b'{}',status)
        return client,packets

    def test_missing_routes_are_not_transport_errors(self):
        for status in (404,405,501):
            client,packets=self.observe(status)
            self.assertEqual(packets[-1]['reason'],'unsupported_endpoint')
            self.assertEqual(packets[-1]['status'],'offline')
            self.assertIn('+00:00',packets[-1]['observedAt'])
            client.deleteLater()

    def test_failed_legacy_requests_do_not_revoke_transport_availability(self):
        client,packets=self.observe(None)
        self.assertEqual(packets[-1]['reason'],'transport_error')
        self.assertIsNone(client.last_success)
        self.assertTrue(client.transport_available)
        client.deleteLater()

    def test_other_server_failures_remain_distinguishable(self):
        for status,reason in ((503,'server_error'),(403,'denied'),(200,'invalid_response')):
            client,packets=self.observe(status)
            self.assertEqual(packets[-1]['reason'],reason)
            client.deleteLater()

    def test_stream_status_emits_do_not_refresh_the_last_connection_observation(self):
        client,packets=self.observe(200,good=True)
        original=packets[-1]
        self.assertEqual(original['reason'],'ready')
        client.stream_status='retrying';client._status()
        self.assertEqual(packets[-1]['observedAt'],original['observedAt'])
        self.assertEqual(packets[-1]['reason'],'ready')
        self.assertEqual(packets[-1]['lastSuccess'],client.last_success)
        client.deleteLater()

class Probe(QObject):
    finished=Signal(bool,str,object)
    def start(self,_origin):pass
    def cancel(self):pass

class HealthCopyTest(unittest.TestCase):
    def test_only_app_owned_missing_values_and_probe_sentences_have_translation_keys(self):
        spec=importlib.util.spec_from_file_location('connection_api_x',ROOT/'deploy/desktop_preview/connection_api.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        probe=Probe();client=module.ConnectionClient(None,'http://127.0.0.1:1',probe);packets=[]
        client.stateChanged.connect(lambda raw:packets.append(json.loads(raw)))
        client.received(True,'Synthetic server diagnostic',{'mode':'edge','device':{'last_error':_KO["text_aaf1ea7413e8"]}})
        self.assertEqual(packets[-1]['message_key'],'connection.native.dialog.probe_ok')
        self.assertEqual(packets[-1]['message'],'Synthetic server diagnostic')
        self.assertEqual(packets[-1]['health_keys'],{'device_host':'connection_view.health_unknown','last_ok_at':'connection_view.health_no_record'})
        self.assertEqual(packets[-1]['health']['last_error'],_KO["text_aaf1ea7413e8"])
        client.check();self.assertEqual(packets[-1]['message_key'],'connection_view.health_checking')
        transport_spec=importlib.util.spec_from_file_location('observation_transport',ROOT/'deploy/desktop_preview/connection_transport.py')
        transport=importlib.util.module_from_spec(transport_spec);transport_spec.loader.exec_module(transport)
        for language in ('ko','en'):
            message=transport._locale.text('connection.native.dialog.probe_ok',locale=language)
            probe.finished.emit(True,message,{})
            self.assertEqual(packets[-1]['message_key'],'connection.native.dialog.probe_ok')
            self.assertEqual(packets[-1]['message'],message)
        message=transport._locale.text('connection.native.dialog.probe_failed',locale='en')
        probe.finished.emit(False,message,{})
        self.assertEqual(packets[-1]['message_key'],'connection.native.dialog.probe_failed')
        self.assertIsNone(packets[-1]['health'])
        client.deleteLater();probe.deleteLater()

if __name__=='__main__':unittest.main()
