"""Real sLLM HTTP contract, simulated runtimes and no external process/network."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "sllm_client_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT


def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'deploy/desktop_preview'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

client_mod=load('sllm_client');settings_mod=load('settings');read_mod=load('read_api')


class RuntimeContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The app needs PySide6, while this HTTP contract fixture deliberately
        # imports the real ops server. Do not pull server dependencies into an
        # app-only build or hide import failures once those dependencies exist.
        missing = [name for name in ('fastapi', 'uvicorn', 'numpy', 'requests', 'python_multipart')
                   if importlib.util.find_spec(name) is None]
        if missing:
            raise unittest.SkipTest('Optional backend HTTP fixture dependencies missing: '
                                    + ', '.join(missing)
                                    + '; install tests/desktop_preview/requirements.txt to run this integration test')
        cls.app=QApplication.instance() or QApplication([])
        cls.temp=tempfile.TemporaryDirectory(prefix='efantas-sllm-contract-')
        cls.fixture=SampleServer(Path(cls.temp.name)/'server');cls.fixture.sllm_enabled=True;cls.fixture.start()
        cls.origin=f'http://127.0.0.1:{cls.fixture.port}'
    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop();cls.temp.cleanup()
    def setUp(self):
        self.fixture.ops._sllm_setup();self.fixture.ops._sllm_policy_path().unlink(missing_ok=True)
        self.fixture.requests.clear();self.fixture.sllm_drop=''
        self.folder=tempfile.TemporaryDirectory(dir=self.temp.name);self.addCleanup(self.folder.cleanup)
        self.api=read_mod.ReadApiClient(self.origin)
        self.settings=settings_mod.DesktopSettings(self.folder.name)
        self.client=client_mod.SllmClient(self.api,self.settings,self.folder.name,allow_policy=True,allow_prepare=True)
        self.states=[];self.client.stateChanged.connect(lambda raw:self.states.append(json.loads(raw)))
        self.client.refresh();self.wait(lambda:not self.client.checking)
        self.assertTrue(self.client.supported);self.assertEqual(self.client.phase,'ready')
    def tearDown(self):
        self.client.close();self.app.processEvents()
        manager=self.fixture.ops.SLLM
        for jid,j in list(manager.jobs.items()):
            if j['state'] in client_mod.ACTIVE:
                j['subscribers']=1;manager.cancel(jid)
        self.wait(lambda:all(j['state'] not in client_mod.ACTIVE for j in manager.jobs.values()))
    def wait(self,predicate,seconds=8):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.app.processEvents()
            if predicate():return
            time.sleep(.01)
        self.fail('client timeout')
    def idle(self):self.wait(lambda:not self.client.checking and not self.client.busy)
    def writes(self):return [(m,p) for m,p in self.fixture.requests if m!='GET']
    def test_interpretation_watches_state_without_preparing(self):
        self.client.watchWorkflow(True);self.idle()
        self.assertEqual(self.client.timer.interval(),2000);self.assertEqual(self.writes(),[])
        self.client.watchWorkflow(False)
        self.assertEqual(self.client.timer.interval(),15000)

    def test_open_and_preference_changes_never_apply_automatically(self):
        self.settings.save(sllm_preferences={'request_server':'on_connect','analysis_device':'manual','idle_minutes':0})
        self.client.refresh();self.idle();self.assertEqual(self.writes(),[])
        self.assertNotEqual(self.client.snapshot['policy'],client_mod.desired(self.settings))
    def test_review_confirm_persist_and_reconnect_compare_server_revision(self):
        self.settings.save(sllm_preferences={'request_server':'manual','analysis_device':'on_demand','idle_minutes':0})
        self.client.reviewPolicy();self.idle();self.assertTrue(self.client.review);self.assertEqual(self.writes(),[])
        self.client.applyPolicy();self.idle()
        self.assertEqual(self.writes(),[('PUT','/api/sllm/policy')]);self.assertTrue(self.states[-1]['applied'])
        self.client.close()
        self.client=client_mod.SllmClient(self.api,self.settings,self.folder.name,allow_policy=True,allow_prepare=True)
        self.client.stateChanged.connect(lambda raw:self.states.append(json.loads(raw)))
        self.client.refresh();self.idle();self.assertTrue(self.states[-1]['applied'])
        self.assertEqual(len(self.writes()),1)
        old=self.fixture.ops.SERVER_INFO['instance_id']
        try:
            self.fixture.ops.SERVER_INFO['instance_id']='different-instance'
            self.client.refresh();self.idle();self.assertFalse(self.states[-1]['applied'])
        finally:self.fixture.ops.SERVER_INFO['instance_id']=old
    def test_changed_preferences_invalidate_confirmation(self):
        self.client.reviewPolicy();self.idle()
        self.settings.save(sllm_preferences={'request_server':'manual','analysis_device':'manual','idle_minutes':0})
        self.client.applyPolicy();self.idle();self.assertEqual(self.writes(),[])
    def test_server_change_between_review_and_apply_never_writes(self):
        self.client.reviewPolicy();self.idle();old=self.fixture.ops.SERVER_INFO['instance_id']
        try:
            self.fixture.ops.SERVER_INFO['instance_id']='different-instance'
            self.client.applyPolicy();self.idle();self.assertEqual(self.writes(),[])
        finally:self.fixture.ops.SERVER_INFO['instance_id']=old
    def test_changed_revision_before_apply_never_writes(self):
        self.client.reviewPolicy();self.idle()
        self.fixture.ops._sllm_policy_path().write_text(json.dumps({'request_server':{'mode':'manual','idle_minutes':0}}))
        self.client.applyPolicy();self.idle();self.assertEqual(self.writes(),[])
    def test_read_only_connection_cannot_prepare_or_apply(self):
        self.client.allow_policy=False;self.client.allow_prepare=False
        self.client.reviewPolicy();self.client.applyPolicy();self.client.prepare('request_server')
        self.assertEqual(self.writes(),[])
    def test_prepare_progress_and_reuse(self):
        self.client.prepare('request_server');self.idle();self.assertTrue(self.client.pending)
        self.client.prepare('request_server')
        self.wait(lambda:self.client.pending is None)
        self.assertEqual(self.writes(),[('POST','/api/sllm/prepare')])
        self.client.refresh();self.idle();self.assertEqual(self.client.snapshot['targets']['request_server']['state'],'ready')
        self.client.prepare('request_server');self.idle();self.wait(lambda:self.client.pending is None)
        self.assertEqual(len(self.writes()),2)
    def test_failed_prepare_returns_action_and_allows_explicit_retry(self):
        m=self.fixture.ops.SLLM;m.sample_fail[m.target_rt['request_server']]='model_missing'
        self.client.prepare('request_server');self.idle();self.wait(lambda:self.client.pending is None)
        self.assertIn('GGUF',self.client.message);self.assertEqual(len(self.writes()),1)
        m.sample_fail.clear();self.client.prepare('request_server');self.idle();self.wait(lambda:self.client.pending is None)
        self.assertEqual(len(self.writes()),2)
    def test_lost_prepare_receipt_recovers_by_get_without_retransmission(self):
        self.fixture.sllm_drop='/api/sllm/prepare'
        self.client.prepare('request_server');self.idle();self.wait(lambda:self.client.pending is None)
        self.assertEqual(self.writes(),[('POST','/api/sllm/prepare')])
        self.assertTrue(any('/api/device/command/' in p for m,p in self.fixture.requests))
    def test_journal_failure_prevents_prepare(self):
        with patch.object(client_mod.os,'replace',side_effect=OSError('read only')):
            self.client.prepare('request_server');self.idle()
        self.assertEqual(self.writes(),[]);self.assertIsNone(self.client.pending)
    def test_cancel_once_even_if_response_lost_and_after_reopen(self):
        m=self.fixture.ops.SLLM;m.sample_delay=.8
        self.client.prepare('request_server');self.idle()
        jid=self.client.pending['job_id'];m.prepare('request_server','other')
        self.fixture.sllm_drop='/api/sllm/jobs/'+jid+'/cancel'
        self.client.cancel();self.client.cancel();self.idle()
        self.assertTrue(self.client.pending['cancel_sent'])
        self.client.close();self.client=client_mod.SllmClient(self.api,self.settings,self.folder.name,allow_policy=True,allow_prepare=True)
        self.client.refresh();self.idle();self.client.cancel();self.idle()
        self.assertEqual(sum(p.endswith('/cancel') for m,p in self.writes()),1)
        self.wait(lambda:self.client.pending is None)
    def test_shared_preparation_cancellation_keeps_other_subscriber(self):
        m=self.fixture.ops.SLLM;m.sample_delay=.7
        self.client.prepare('analysis_device');self.idle();jid=self.client.pending['job_id']
        m.prepare('analysis_device','other')
        self.client.cancel();self.idle()
        self.assertIsNone(self.client.pending);self.assertIn(_KO["text_47a7f13d634b"],self.client.message)
        self.assertEqual(m.jobs[jid]['subscribers'],1)
    def test_offline_read_clears_fresh_status_and_does_not_write(self):
        self.api.transport_available=False;self.client.refresh();self.idle()
        self.assertFalse(self.states[-1]['fresh']);self.client.prepare('request_server');self.assertEqual(self.writes(),[])

if __name__=='__main__':unittest.main()
