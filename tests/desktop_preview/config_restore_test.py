import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('chain', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/chain_control.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)


class RestoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.reader = SimpleNamespace(origin='http://127.0.0.1:12345', running=True, refresh=Mock())
        self.path = Path(self.tmp.name) / 'pending.json'
        self.client = mod.ChainClient(self.reader, self.path, allow_edit=True, allow_deploy=True, allow_restore=True)
        self.addCleanup(self.client.close)
        self.calls = []; self.client._request = lambda *args: self.calls.append(args)
        current = {'card_id':'hf:current','engine':'current.engine','enabled':False}
        self.device = {'job':{'running':False},'chain':{'device':'test-edge','layers':{'stage':current},'chain_names':['stage']}}
        rev = mod.revision(mod.source(self.device))
        self.preview = {'layer':{'enabled':{'before':False,'after':True},'engine':{'before':'current.engine','after':'old.engine'}},'chain':None}
        self.config = {'requested':{'revision':rev,'layers':{'stage':current}},'applied':{'device_query':{'stale':False,'error':None,'succeeded_at':'time'}},
          'revertible':[{'layer':'stage','candidate_token':'old','expected_revision':rev,'current':current,'card_id':'hf:old','engine':'old.engine','changes':self.preview}]}
        self.data = {'action':'restore_layer','name':'stage','expected_revision':rev,'candidate_token':'old','preview':copy.deepcopy(self.preview)}
    def respond_plan(self, config=None, device=None):
        self.calls[-1][3](200, device or self.device, True)
        if self.calls[-1][1] == '/api/device/config': self.calls[-1][3](200, config or self.config, True)
    def prepare(self):
        self.client.prepare(json.dumps(self.data)); self.respond_plan()
    def send(self):
        self.prepare(); self.client.submit(self.client.review['token']); self.respond_plan()
    def receipt(self, **kw):
        return {'command_id':self.client.command['command_id'],'kind':'restore_layer','state':'done','saved':True,'ok':True,
          'layer':'stage','saved_revision':'saved','restart_needed':False,'command_tracked':True,'revision_checked':True,**kw}
    def test_plan_pins_whole_step_and_excludes_freeform_engine_from_command(self):
        self.prepare(); p = self.client.review
        self.assertEqual(p['current']['card_id'],'hf:current'); self.assertEqual(p['candidate']['card_id'],'hf:old')
        self.assertEqual(p['changes'], self.preview)
        self.assertEqual(set(p['command']),{'name','expected_revision','candidate_token'})
    def test_removed_stage_can_be_restored(self):
        self.device['chain'].update(layers={},chain_names=[])
        rev=mod.revision(mod.source(self.device))
        self.config['requested'].update(layers={},revision=rev)
        self.config['revertible'][0].update(current=None,expected_revision=rev)
        self.data['expected_revision']=rev
        self.prepare(); self.assertIsNone(self.client.review['current'])
    def test_restore_permission_is_independent_from_edit_and_deploy(self):
        for flags,body in [({'allow_edit':True,'allow_deploy':True},self.data),
                           ({'allow_edit':False,'allow_restore':True},{'action':'deploy'}),
                           ({'allow_edit':False,'allow_restore':True},{'action':'remove_layer'})]:
            client=mod.ChainClient(self.reader,Path(self.tmp.name)/'other',**flags); self.addCleanup(client.close)
            calls=[]; client._request=lambda *args:calls.append(args); client.prepare(json.dumps(body)); self.assertEqual(calls,[])
    def test_busy_device_stale_health_and_candidate_preview_changes_reject(self):
        for change in [lambda c:c['requested'].update(revision='different'),
                       lambda c:c['applied']['device_query'].update(stale=True),
                       lambda c:c['revertible'][0].update(candidate_token='different'),
                       lambda c:c['revertible'][0].update(changes=None),
                       lambda c:c['revertible'][0]['changes']['layer']['enabled'].update(before=0),
                       lambda c:c['revertible'][0].update(current={'engine':'different'})]:
            config=copy.deepcopy(self.config); change(config)
            self.client.prepare(json.dumps(self.data)); self.respond_plan(config)
            self.assertEqual(self.client.state['outcome'],'rejected')
        self.client.prepare(json.dumps(self.data)); self.respond_plan(device={**self.device,'job':{'running':True}})
        self.assertEqual(self.client.state['outcome'],'rejected'); self.assertFalse(self.path.exists())
    def test_submission_rechecks_preview_then_journals_before_one_post(self):
        self.prepare(); token=self.client.review['token']; self.client.submit(token); self.client.submit(token)
        self.assertEqual([c[0] for c in self.calls],['GET','GET','GET'])
        self.respond_plan(); body=self.calls[-1][2]
        self.assertEqual(set(body),{'name','candidate_token','expected_revision','command_id'})
        self.assertEqual(json.loads(self.path.read_text())['command']['command_id'],body['command_id'])
        self.client.prepare(json.dumps({'action':'deploy'})); self.assertEqual(sum(c[0]=='POST' for c in self.calls),1)
    def test_changed_health_or_preview_during_final_recheck_never_posts(self):
        for change in [lambda c:c['applied']['device_query'].update(error='offline'),
                       lambda c:c['revertible'][0]['changes']['layer']['enabled'].update(after=False)]:
            self.prepare(); self.client.submit(self.client.review['token'])
            config=copy.deepcopy(self.config); change(config); self.respond_plan(config)
            self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(c[0]=='POST' for c in self.calls)); self.assertFalse(self.path.exists())
    def test_journal_failure_prevents_post(self):
        self.prepare(); self.client.submit(self.client.review['token'])
        with patch.object(Path,'write_text',side_effect=OSError('full')): self.respond_plan()
        self.assertFalse(any(c[0]=='POST' for c in self.calls))
    def test_lost_response_reopens_with_shared_journal_and_reads_only(self):
        self.send(); self.calls[-1][3](502,{},False); self.client.close()
        client=mod.ChainClient(self.reader,self.path,allow_edit=False,allow_deploy=True); self.addCleanup(client.close)
        calls=[]; client._request=lambda *args:calls.append(args); client.refresh(); calls[-1][3](404,{},False)
        self.assertTrue(client.unresolved); client.prepare(json.dumps({'action':'deploy'})); self.assertEqual(len(calls),1)
        client.refresh(); calls[-1][3](200,self.receipt(),True)
        self.assertEqual(client.state['outcome'],'saved'); self.assertFalse(self.path.exists()); self.assertTrue(all(c[0]=='GET' for c in calls))
    def test_nonretryable_rejection_blocks_same_conditions_but_not_changed_candidate(self):
        self.send(); self.calls[-1][3](409,self.receipt(state='rejected',saved=False,retryable=False,error='missing engine'),False)
        n=len(self.calls); self.client.prepare(json.dumps(self.data)); self.assertEqual(len(self.calls),n)
        self.client.prepare(json.dumps({**self.data,'candidate_token':'new'})); self.assertEqual(len(self.calls),n+1)
    def test_progress_failed_and_incomplete_success_keep_command_unresolved(self):
        self.send()
        for status,extra,outcome in [(202,{'state':'in_progress','saved':False},'in_progress'),
                                    (500,{'state':'failed','saved':'unknown'},'failed'),
                                    (200,{'revision_checked':False},'unknown'),(200,{'layer':'other'},'unknown'),(200,{'kind':'deploy'},'unknown')]:
            self.client._result(status,self.receipt(**extra),status<400)
            self.assertEqual(self.client.state['outcome'],outcome); self.assertTrue(self.client.unresolved); self.assertTrue(self.path.exists())


if __name__=='__main__': unittest.main()
