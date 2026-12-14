"""Native preflight, command correlation, and journal recovery without network writes."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "search_restart_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import QCoreApplication

spec=importlib.util.spec_from_file_location('chain',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/chain_control.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)


class SearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'pending.json'
        self.reader=SimpleNamespace(origin='http://127.0.0.1:12345',running=True,refresh=Mock())
        self.client=mod.ChainClient(self.reader,self.path,allow_restart=True,allow_search=True,allow_deploy=True)
        self.addCleanup(self.client.close);self.calls=[];self.client._request=lambda *a:self.calls.append(a)
        self.options={'source':'front=0','max_persons':4,'conf_a':.6,'min_person_h':90,'max_fps':5.5,'idle_fps':None,'riding_aux':'auto'}
        self.ctx={'request':'find leaves','domain':'leaves','domain_version':'1','options':copy.deepcopy(self.options)}
        self.state={**self.options,'search_generation':7,'search':{'request':'find leaves','query_id':'old','status':'stopped','request_context':self.ctx,'generation':7}}
        self.device={'job':{'running':False},'chain':{'layers':{},'chain_names':[]}}
        rev=mod.revision(mod.source(self.device))
        self.config={'requested':{'revision':rev,'query_id':'old','aux_mode':'auto'},'applied':{'revision':rev,'manifest_synced':True,'device_query':{'stale':False,'error':None,'succeeded_at':'time'}}}
        self.catalog={'domains':[{'domain':'leaves','version':'1'},{'domain':'plate','version':'2'}]}
        self.data={'action':'restart_search','expected_revision':rev}
        self.preview_profiles={'query_compile':'local','report':'local','server_chat':'local','revision':'llm-r1'}
        self.preview_warnings=[{'keyword':_KO["text_94be61a73763"],'group':'taxi'}]
        self.caps={'revision':'llm-r1','profiles':{'local':{'model':'fixture'}},'defaults':{}}
    def reply_reads(self,state=None,config=None,last_state=None,device=None,catalog=None):
        for value in (catalog or self.catalog,state or self.state,device or self.device,config or self.config,last_state or state or self.state):
            self.calls[-1][3](200,value,True)
        if self.calls[-1][:2] == ('POST','/api/search/preview') and self.client.busy:
            body=self.calls[-1][2]
            self.calls[-1][3](200,{'ok':True,'request':body['request'],'domain':{'name':body['domain'],'version':body['domain_version']},
                'config_revision':self.config['requested']['revision'],'llm_revision':self.caps['revision'],
                'llm_profiles':copy.deepcopy(self.preview_profiles),
                'preview_token':'reviewed-token','preview_ttl_s':300,'executable':True,'blockers':[],'questions':[],
                'interpretation':{'query_id':'new','summary':_KO["text_f0b14ccddfe2"],'coverage_warnings':copy.deepcopy(self.preview_warnings)}},True)
        elif self.calls[-1][:2] == ('GET','/api/llm/capabilities') and self.client.busy:
            self.calls[-1][3](200,self.caps,True)
    def prepare(self):self.client.prepare(json.dumps(self.data));self.reply_reads()
    def send(self):self.prepare();self.client.submit(self.client.review['token']);self.reply_reads()
    def receipt(self,**updates):
        ctx=copy.deepcopy(self.ctx)
        ctx.update(preview_token='reviewed-token',llm={'query_compile':'local','report':'local','server_chat':'local','revision':'llm-r1'},
                   approved=self.approved())
        return {'command_id':self.client.command['command_id'],'kind':'search_start','known':True,'state':'done','saved':True,
                'generation':8,'query_id':'new','status':'running','request_context':ctx,**updates}
    def approved(self):
        b=self.client.command['body']
        return {'config_rev':b['expected_revision'],'llm_revision':b['expected_llm_revision'],'preview_token':b['preview_token'],
                'llm_profiles':b.get('llm',self.preview_profiles),'bound_by_client':{'config_rev':True,'llm_revision':True}}
    def lookup(self,value,status=200):
        self.client.refresh();self.calls[-1][3](status,value,status==200)
    def test_restart_uses_original_context_even_when_live_options_differ(self):
        self.state['max_persons']=2;self.send();body=self.calls[-1][2]
        self.assertEqual(body['max_persons'],4);self.assertEqual(body['expected_generation'],7)
        self.assertEqual(body['command_id'],self.client.command['command_id']);self.assertEqual(body['expected_revision'], self.client.command['baseline']['revision'])
        self.assertTrue(self.path.exists())
    def test_first_search_with_explicit_domain_and_new_source(self):
        self.state['search']=None;self.data.update(action='start_search',request='plate request',source='side=0',domain='plate',domain_version='2')
        self.send();body=self.calls[-1][2];self.assertEqual(body['domain'],'plate');self.assertEqual(body['source'],'side=0')
        self.assertEqual(body['max_persons'],4)
    def test_capabilities_are_independent_and_no_prepare_writes(self):
        self.client.allow_restart=False;self.client.prepare(json.dumps(self.data));self.assertEqual(self.calls,[])
        self.client.allow_search=False;self.data['action']='start_search';self.client.prepare(json.dumps(self.data));self.assertEqual(self.calls,[])
    def test_missing_original_context_and_different_aux_require_new_search(self):
        self.ctx['options']['riding_aux']='off';self.prepare();self.assertEqual(self.client.state['outcome'],'rejected')
        self.state['search'].pop('request_context');self.prepare();self.assertEqual(self.client.state['outcome'],'rejected')
    def test_invalid_options_domain_or_unstored_config_prevent_prepare(self):
        for change in [lambda s,c:s['search']['request_context']['options'].pop('conf_a'),lambda s,c:s['search']['request_context']['options'].update(max_fps=40),
                       lambda s,c:s['search']['request_context'].update(domain_version='old'),lambda s,c:s['search'].update(status='deploying'),
                       lambda s,c:c['applied'].update(manifest_synced=False),lambda s,c:c['applied']['device_query'].update(stale=True),
                       lambda s,c:s.pop('search_generation')]:
            state,config=copy.deepcopy(self.state),copy.deepcopy(self.config);change(state,config)
            self.client.prepare(json.dumps(self.data));self.reply_reads(state,config);self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(self.path.exists())
    def test_final_preflight_detects_stop_same_text_and_option_changes(self):
        for key,value in [('search_generation',8),('source','other=0'),('max_persons',2)]:
            self.prepare();self.client.submit(self.client.review['token']);state=copy.deepcopy(self.state);state[key]=value
            self.reply_reads(state);self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))
    def test_bracketed_snapshot_and_changed_domain_catalog_reject(self):
        state=copy.deepcopy(self.state);state['search_generation']=8
        self.client.prepare(json.dumps(self.data));self.reply_reads(last_state=state);self.assertEqual(self.client.state['outcome'],'rejected')
        self.prepare();self.client.submit(self.client.review['token']);self.reply_reads(catalog={'domains':[]});self.assertEqual(self.client.state['outcome'],'rejected')
    def test_journal_failure_and_duplicate_click_never_post_twice(self):
        self.prepare();token=self.client.review['token'];self.client.submit(token);self.client.submit(token)
        with patch.object(Path,'write_text',side_effect=OSError('full')):self.reply_reads()
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))
        self.send();self.client.submit(token);self.assertEqual(sum(c[:2]==('POST','/api/search') for c in self.calls),1)
    def test_ack_is_not_completion_and_receipt_does_not_claim_live_device(self):
        self.send();cid=self.client.command['command_id'];self.calls[-1][3](200,{'command_id':cid,'generation':8,'state':'accepted','command_tracked':True,'ok':True,'approved':self.approved()},True)
        self.assertEqual(self.client.state['outcome'],'accepted');self.assertTrue(self.client.unresolved)
        self.lookup(self.receipt());self.assertEqual(self.client.state['outcome'],'started');self.assertFalse(self.client.unresolved)
        self.assertNotIn('observation',self.client.state);self.assertFalse(self.path.exists())
    def test_mismatched_id_kind_generation_context_and_missing_receipt_stay_unknown(self):
        self.send();self.calls[-1][3](502,{},False)
        for fields in [{'command_id':'0'*32},{'kind':'deploy'},{'generation':9},{'request_context':{**self.ctx,'domain':'other'}},{'known':False}]:
            self.lookup(self.receipt(**fields));self.assertTrue(self.client.unresolved);self.assertEqual(self.client.state['outcome'],'unknown')
        self.lookup({'known':False,'state':'unknown'},404);self.assertTrue(self.path.exists())
        self.assertEqual(sum(c[:2]==('POST','/api/search') for c in self.calls),1)
    def test_lost_ack_reopens_with_get_only_even_when_only_deploy_enabled(self):
        self.send();self.calls[-1][3](502,{},False);receipt=self.receipt();self.client.close()
        client=mod.ChainClient(self.reader,self.path,allow_deploy=True);self.addCleanup(client.close)
        calls=[];client._request=lambda *a:calls.append(a);client.refresh();client.prepare(json.dumps({'action':'deploy'}))
        self.assertEqual(len(calls),1);self.assertEqual(calls[0][:2],('GET','/api/device/command/'+receipt['command_id']))
        calls[-1][3](200,receipt,True);self.assertEqual(client.state['outcome'],'started');self.assertFalse(self.path.exists())
    def test_rejection_compile_failure_and_cancellation_are_terminal_without_retry(self):
        for state,saved in [('rejected',False),('failed',False),('failed','unknown')]:
            self.send();self.calls[-1][3](502,{},False);self.lookup(self.receipt(state=state,saved=saved,error='stopped or failed'))
            self.assertFalse(self.client.unresolved);self.assertIn('stopped or failed',self.client.state['message'])
        self.send();self.calls[-1][3](409,{'error':'domain changed'},False);self.assertFalse(self.client.unresolved)
    def test_manual_warning_review_binds_one_preview_and_never_recompiles_on_submit(self):
        self.prepare()
        self.assertEqual(self.client.review['preview']['interpretation']['coverage_warnings'],self.preview_warnings)
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))
        self.client.refresh()  # Polling does not replace the reviewed interpretation.
        self.assertEqual(self.client.review['preview']['interpretation']['coverage_warnings'],self.preview_warnings)
        self.client.submit(self.client.review['token']);self.reply_reads()
        self.assertEqual(sum(c[:2]==('POST','/api/search/preview') for c in self.calls),1)
        body=self.calls[-1][2]
        self.assertEqual(body['preview_token'],'reviewed-token')
        self.assertEqual(body['expected_llm_revision'],'llm-r1')
        self.assertEqual(body['expected_revision'],self.config['requested']['revision'])

    def test_sample_review_uses_defaults_without_losing_approval_or_recompiling(self):
        self.preview_profiles.update(query_compile='sample',report='sample',server_chat='sample')
        self.send()
        body=self.calls[-1][2]
        self.assertEqual(self.calls[-1][:2],('POST','/api/search'))
        self.assertNotIn('llm',body)
        self.assertEqual(body['preview_token'],'reviewed-token')
        self.assertEqual(body['expected_llm_revision'],'llm-r1')
        self.assertEqual(sum(c[:2]==('POST','/api/search/preview') for c in self.calls),1)
        self.calls[-1][3](200,{'command_id':body['command_id'],'generation':8,'state':'accepted',
            'command_tracked':True,'ok':True,'approved':self.approved()},True)
        self.assertEqual(self.client.state['outcome'],'accepted')

    def test_mixed_sample_and_live_profiles_cannot_submit(self):
        self.preview_profiles['query_compile']='sample'
        self.prepare()
        self.assertIsNone(self.client.review)
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))

    def test_expired_or_changed_llm_review_requires_explicit_recheck_without_execution(self):
        self.prepare();self.client.review['intent']['preview_expires']=0
        self.client.submit(self.client.review['token']);self.reply_reads()
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertIn(_KO["text_c64674dc5592"],self.client.state['message'])
        self.prepare();self.caps['revision']='llm-changed'
        self.client.submit(self.client.review['token']);self.reply_reads()
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertIn(_KO["text_b920ee6aaccb"],self.client.state['message'])
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))

    def test_nonexecutable_manual_preview_cannot_start_even_with_direct_native_submit(self):
        for patch in ({'executable':False},{'blockers':[{'why':_KO["text_6b3365f70d5e"]}]},{'executable':None}):
            self.prepare();self.client.review['intent']['query_preview'].update(patch)
            self.client.submit(self.client.review['token']);self.reply_reads()
            self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))

    def test_mismatched_preview_is_not_approved(self):
        self.client.prepare(json.dumps(self.data))
        for value in (self.catalog,self.state,self.device,self.config,self.state):self.calls[-1][3](200,value,True)
        self.assertEqual(self.calls[-1][:2],('POST','/api/search/preview'))
        self.calls[-1][3](200,{'ok':True,'request':'another request'},True)
        self.assertIsNone(self.client.review)
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(c[:2]==('POST','/api/search') for c in self.calls))

    def test_legacy_journal_keeps_observation_only_recovery(self):
        old={'action':'restart_search','name':'search','command_id':'a'*32,'body':{'request':'legacy'},'baseline':{'runner':{'generation':0}},'acknowledged':False}
        self.path.write_text(json.dumps({'origin':self.reader.origin,'command':old}))
        client=mod.ChainClient(self.reader,self.path);self.addCleanup(client.close);calls=[];client._request=lambda *a:calls.append(a)
        client.refresh();self.assertEqual(calls[0][:2],('GET','/api/state'));self.assertTrue(client.unresolved)
    def test_invalid_new_journal_blocks_writes(self):
        self.path.write_text(json.dumps({'origin':self.reader.origin,'command':{'action':'start_search','name':'search','command_id':'a'*32,'body':{}}}))
        client=mod.ChainClient(self.reader,self.path,allow_search=True);self.addCleanup(client.close)
        self.assertTrue(client.journal_error)

if __name__=='__main__':unittest.main()
