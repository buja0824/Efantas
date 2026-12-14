"""Native restore exercises pin input and never retry an uncertain mutation."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication

spec=importlib.util.spec_from_file_location('control',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/sample_control.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class RestoreControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='efantas-restore-native-');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.descriptor=self.root/'session.json';self.token='a'*64
        self.descriptor.write_text(json.dumps({'protocol':module.PROTOCOL,'origin':'http://127.0.0.1:12345','token':self.token}))
        self.journal=self.root/'pending.json'
        self.preview={'layer':{'enabled':{'before':False,'after':True}},'chain':None}
        self.command={'name':'detector','expected_revision':'current','candidate_token':'previous','preview':self.preview}
        self.client,self.calls=self.make_client()
    def make_client(self):
        c=module.RestoreControlClient(self.descriptor,Mock(origin='http://127.0.0.1:12345'),self.journal)
        calls=[];c._request=lambda *args:calls.append(args)
        self.addCleanup(c.close)
        return c,calls
    def handshake(self,c=None,calls=None):
        c=c or self.client;calls=calls if calls is not None else self.calls
        c.refresh();calls[-1][3](200,{'protocol':module.PROTOCOL,'sample':True,'capability':'restore','instance':hashlib.sha256(self.token.encode()).hexdigest()},True)
    def config(self,revision='current'):
        return {'requested':{'revision':revision,'layers':{'detector':{'engine':'current.engine'}}},'applied':{'device_query':{'stale':False,'error':None,'succeeded_at':'time'}},'revertible':[{'layer':'detector','candidate_token':'previous','expected_revision':revision,'changes':self.preview,'current':{'engine':'current.engine'}}]}
    def send(self):
        self.handshake();self.client.submit(json.dumps(self.command));self.calls[-1][3](200,self.config(),True)
    def receipt(self,c=None):
        c=c or self.client
        return {'ok':True,'command_id':c.command['command_id'],'layer':'detector','saved_revision':'saved','restart_needed':True}
    def test_preflight_mismatch_never_posts(self):
        self.handshake();self.client.submit(json.dumps(self.command));self.calls[-1][3](200,self.config('changed'),True)
        self.assertEqual(self.client.outcome,'rejected');self.assertFalse(any(c[0]=='POST' for c in self.calls));self.assertFalse(self.journal.exists())
    def test_double_submit_is_one_post_with_durable_pin(self):
        self.send();self.client.submit(json.dumps(self.command));posts=[c for c in self.calls if c[0]=='POST']
        self.assertEqual(len(posts),1);self.assertEqual(posts[0][2]['candidate_token'],'previous');self.assertTrue(self.journal.exists())
        posts[0][3](200,self.receipt(),True);self.assertEqual(self.client.outcome,'saved');self.assertFalse(self.journal.exists())
    def test_lost_ack_and_404_remain_unknown_without_reposting(self):
        self.send();self.calls[-1][3](None,None,False);self.assertEqual(self.client.outcome,'unknown')
        self.handshake();self.assertIn('/api/device/command/',self.calls[-1][1]);self.calls[-1][3](404,{'error':'not found'},False)
        self.client.submit(json.dumps(self.command));self.assertEqual(sum(c[0]=='POST' for c in self.calls),1);self.assertTrue(self.client.unresolved)
        self.handshake();self.calls[-1][3](200,self.receipt(),True);self.assertEqual(self.client.outcome,'saved')
    def test_reopen_preserves_unresolved_command_and_only_reads_receipt(self):
        self.send();old=self.client.command['command_id'];self.client.close()
        c,calls=self.make_client();self.assertEqual(c.unresolved,old);self.handshake(c,calls)
        self.assertEqual(calls[-1][1],'/api/device/command/'+old);calls[-1][3](200,self.receipt(c),True)
        self.assertEqual(c.outcome,'saved');self.assertFalse(any(call[0]=='POST' for call in calls))
    def test_rejection_is_not_the_same_as_500_or_mismatched_receipt(self):
        self.send();self.calls[-1][3](409,{'error':'candidate changed','recheck':True},False);self.assertEqual(self.client.outcome,'rejected');self.assertFalse(self.client.unresolved)
        self.client.submit(json.dumps(self.command));self.calls[-1][3](200,self.config(),True);self.calls[-1][3](500,{'error':'partial write possible'},False)
        self.assertEqual(self.client.outcome,'unknown');self.assertTrue(self.journal.exists())
        self.handshake();self.calls[-1][3](200,{**self.receipt(),'command_id':'wrong'},True);self.assertEqual(self.client.outcome,'unknown')
    def test_other_sample_capability_never_enables_restore(self):
        self.client.refresh();self.calls[-1][3](200,{'protocol':module.PROTOCOL,'sample':True,'cameras':[{'id':'fixture'}]},True)
        self.client.submit(json.dumps(self.command));self.assertFalse(self.client.available);self.assertFalse(any(c[0]=='POST' for c in self.calls))
    def test_unknown_journal_is_not_silently_discarded(self):
        self.journal.write_text('{bad');c,calls=self.make_client();self.handshake(c,calls);c.submit(json.dumps(self.command))
        self.assertTrue(c.journal_error);self.assertFalse(any(call[0]=='POST' for call in calls))
    def test_in_progress_and_failed_keep_journal_and_never_repost(self):
        self.send();cid=self.client.command['command_id']
        self.calls[-1][3](202,{'command_id':cid,'kind':'restore_layer','state':'in_progress','saved':False},True)
        self.assertEqual(self.client.outcome,'in_progress');self.assertTrue(self.journal.exists())
        self.handshake();self.calls[-1][3](200,{'command_id':cid,'kind':'restore_layer','state':'failed','saved':'unknown','retryable':False},True)
        self.assertEqual(self.client.outcome,'failed');self.assertTrue(self.journal.exists())
        self.client.submit(json.dumps(self.command));self.assertEqual(sum(c[0]=='POST' for c in self.calls),1)
    def test_lookup_rejection_resolves_lost_ack_and_blocks_same_nonretryable_input(self):
        self.send();cid=self.client.command['command_id'];self.calls[-1][3](None,None,False)
        self.handshake();self.calls[-1][3](200,{'command_id':cid,'kind':'restore_layer','state':'rejected','saved':False,'retryable':False,'error':'engine absent'},True)
        self.assertEqual(self.client.outcome,'rejected');self.assertFalse(self.client.unresolved);self.assertFalse(self.journal.exists())
        before=len(self.calls);self.client.submit(json.dumps(self.command));self.assertEqual(len(self.calls),before)
        self.client.submit(json.dumps({**self.command,'candidate_token':'different'}));self.assertEqual(self.calls[-1][0],'GET')
        self.assertNotEqual(self.client.command['command_id'],cid)
    def test_retryable_rejection_requires_new_confirmation_and_command_id(self):
        self.send();cid=self.client.command['command_id']
        self.calls[-1][3](409,{'command_id':cid,'state':'rejected','saved':False,'retryable':True,'error':'changed'},False)
        self.assertEqual(sum(c[0]=='POST' for c in self.calls),1)
        self.client.submit(json.dumps(self.command));self.assertNotEqual(self.client.command['command_id'],cid)
        self.assertEqual(self.calls[-1][0],'GET')
    def test_missing_or_invalid_acknowledged_preview_never_posts(self):
        self.handshake()
        for preview in (None, [], {'layer':{},'chain':{'before':'bad','after':[]}}):
            self.client.submit(json.dumps({**self.command,'preview':preview}))
            self.assertEqual(self.client.outcome,'rejected')
        self.assertFalse(any(call[0]=='POST' for call in self.calls))
    def test_changed_preview_same_ids_and_mixed_current_snapshot_never_post(self):
        import copy
        self.handshake()
        for mutate in (lambda c:c['revertible'][0].update(expected_revision='other'),
                       lambda c:c['revertible'][0].update(changes=None),
                       lambda c:c['revertible'][0]['changes']['layer']['enabled'].update(before=0),
                       lambda c:c['revertible'][0]['current'].update(engine='other.engine')):
            self.client.submit(json.dumps(self.command))
            config=copy.deepcopy(self.config());mutate(config);self.calls[-1][3](200,config,True)
            self.assertEqual(self.client.outcome,'rejected')
        self.assertFalse(any(call[0]=='POST' for call in self.calls));self.assertFalse(self.journal.exists())
    def test_preview_is_checked_locally_and_does_not_change_server_command_identity(self):
        self.send();post=next(call for call in self.calls if call[0]=='POST')
        self.assertEqual(set(post[2]),{'name','candidate_token','expected_revision','command_id'})

if __name__=='__main__': unittest.main()
