import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('chain_control', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/chain_control.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def device():
    return {'job': {'running': False}, 'chain': {'chain_names': ['detect', 'match', 'check', 'other'], 'layers': {
        'detect': {'type': 'detect', 'base': True, 'engine': 'd.engine'},
        'match': {'type': 'attribute', 'engine': 'm.engine'},
        'check': {'type': 'attribute', 'enabled': True, 'when': 'matched', 'engine': 'c.engine'},
        'other': {'type': 'detect', 'engine': 'o.engine'}}}}


def data(**kw):
    return {'source': mod.source(device()), 'name': 'check', 'action': 'set_layer', 'enabled': False, 'base': False, 'target_types': ['parcel'], **kw}


class TestChain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.reader = SimpleNamespace(origin='http://127.0.0.1:12345', running=True, refresh=Mock())
        self.path = Path(self.tmp.name) / 'pending.json'
        self.client = mod.ChainClient(self.reader, self.path); self.addCleanup(self.client.close)
        self.calls = []
        self.client._request = lambda *args: self.calls.append(args)
        self.config = {'requested': {'revision': mod.revision(mod.source(device()))}}

    def prepare(self):
        self.client.prepare(json.dumps(data()))
        self.calls[-1][3](200, device(), True)
        self.calls[-1][3](200, self.config, True)

    def test_plan_preserves_unedited_fields_and_changes_one_step(self):
        p = mod.plan(data(), device(), self.config)
        self.assertEqual(p['command'], {'name': 'check', 'enabled': False, 'target_types': ['parcel'], 'expected_revision': self.config['requested']['revision']})
        self.assertEqual([c['field'] for c in p['changes']], ['enabled', 'target_types'])
        self.assertEqual(p['chain']['before'], p['chain']['after'])

    def test_base_change_lists_both_affected_detectors(self):
        p = mod.plan(data(name='other', enabled=True, base=True, target_types=[]), device(), self.config)
        self.assertEqual([c['name'] for c in p['changes']], ['detect', 'other'])
        implicit = device(); implicit['chain']['layers']['detect'].pop('base')
        config = {'requested': {'revision': mod.revision(mod.source(implicit))}}
        p = mod.plan(data(source=mod.source(implicit), name='other', enabled=True, base=True, target_types=[]), implicit, config)
        self.assertEqual([(c['name'], c['before'], c['after']) for c in p['changes']], [('detect', True, False), ('other', False, True)])

    def test_core_disable_remove_and_non_detector_base_are_rejected(self):
        for n in ['detect', 'match']:
            for action in ['remove_layer', 'set_layer']:
                with self.assertRaises(ValueError): mod.plan(data(name=n, action=action), device(), self.config)
        with self.assertRaises(ValueError): mod.plan(data(name='check', enabled=True, base=True), device(), self.config)

    def test_secondary_removal_leaves_model_file_untouched(self):
        p = mod.plan(data(action='remove_layer'), device(), self.config)
        self.assertNotIn('check', p['chain']['after'])
        self.assertEqual(set(p['command']), {'name', 'expected_revision'})
        self.assertEqual(p['changes'][0]['before']['engine'], 'c.engine')

    def test_stale_source_split_snapshot_busy_and_invalid_targets_are_rejected(self):
        changed = device(); changed['chain']['layers']['check']['engine'] = 'new.engine'
        with self.assertRaises(ValueError): mod.plan(data(), changed, self.config)
        with self.assertRaises(ValueError): mod.plan(data(), device(), {'requested': {'revision': 'other'}})
        for targets in [['x','x'], ['../../a'], [True]]:
            with self.assertRaises(ValueError): mod.plan(data(target_types=targets), device(), self.config)
        changed=device();changed['job']['running']=True
        with self.assertRaises(ValueError): mod.plan(data(), changed, self.config)

    def test_review_requires_explicit_matching_token_and_journal_before_one_post(self):
        self.prepare()
        self.assertEqual([c[0] for c in self.calls], ['GET','GET'])
        self.client.submit('wrong');self.assertEqual(len(self.calls),2)
        token=self.client.review['token'];self.client.submit(token);self.client.submit(token)
        self.assertEqual([c[0] for c in self.calls], ['GET','GET','POST'])
        stored=json.loads(self.path.read_text())['command']
        self.assertEqual(stored['command_id'],self.calls[-1][2]['command_id'])
        self.assertNotIn('action',self.calls[-1][2])

    def test_journal_failure_prevents_mutation(self):
        self.prepare()
        with patch.object(Path,'write_text',side_effect=OSError('full')):self.client.submit(self.client.review['token'])
        self.assertEqual([c[0] for c in self.calls], ['GET','GET'])
        self.assertEqual(self.client.state['outcome'],'rejected')

    def test_lost_reply_reopens_with_get_and_resolves_without_resend(self):
        self.prepare();self.client.submit(self.client.review['token']);self.calls[-1][3](502,{},False)
        self.client.close()
        reopened=mod.ChainClient(self.reader,self.path);self.addCleanup(reopened.close)
        calls=[];reopened._request=lambda *args:calls.append(args)
        reopened.refresh();calls[-1][3](404,{'state':'unknown'},False)
        reopened.prepare(json.dumps(data()));self.assertEqual(len(calls),1)
        reopened.refresh()
        c=reopened.command
        receipt={'command_id':c['command_id'],'kind':'set_layer','state':'done','saved':True,'ok':True,'layer':{'enabled':False},'saved_revision':'new','restart_needed':True,'command_tracked':True,'revision_checked':True}
        calls[-1][3](200,receipt,True)
        self.assertEqual(reopened.state['outcome'],'saved');self.assertFalse(self.path.exists())
        self.assertTrue(all(c[0]=='GET' for c in calls))

    def test_foreign_receipts_cannot_resolve_and_failures_keep_uncertainty(self):
        c={'command_id':'a'*32,'action':'remove_layer','name':'check'}
        receipt={'command_id':c['command_id'],'kind':'remove_layer','ok':True,'layer':'other','saved_revision':'new','restart_needed':True,'command_tracked':True,'revision_checked':True}
        self.assertTrue(mod.interpret(200,receipt,True,c)['unresolved'])
        for status,fields,outcome,unknown in [(409,{'state':'rejected','saved':False},'rejected',False),(500,{'state':'failed','saved':'unknown'},'failed',True),(202,{'state':'in_progress','saved':False},'in_progress',True)]:
            r=mod.interpret(status,{'command_id':c['command_id'],**fields},status<400,c)
            self.assertEqual((r['outcome'],r['unresolved']),(outcome,unknown))


if __name__ == '__main__': unittest.main()
