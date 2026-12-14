import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "model_deploy_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication

spec=importlib.util.spec_from_file_location('chain_control',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/chain_control.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)


def device():
    return {'edge':'test-device','job':{'running':False},'layers_available':{'matcher':'matching','verifier':'verification'},
        'cards':[{'card_id':'hf:test/new','source':'hf','family':'clip','adapter':'clip','tier':'production','compat_ok':None}],
        'chain':{'chain_names':['attribute_matcher'],'layers':{'attribute_matcher':{'card_id':'hf:test/old','type':'attribute','engine':'old.engine','enabled':True}}}}


class DeployTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.reader=SimpleNamespace(origin='http://127.0.0.1:12345',running=True,refresh=Mock())
        self.path=Path(self.tmp.name)/'pending.json'
        self.client=mod.ChainClient(self.reader,self.path,allow_edit=True,allow_deploy=True);self.addCleanup(self.client.close)
        self.calls=[];self.client._request=lambda *args:self.calls.append(args)
        self.device=device();self.config={'requested':{'revision':mod.revision(mod.source(self.device))}}
        self.data={'action':'deploy','layer':'matcher','card':'hf:test/new','source':mod.source(self.device),'card_source':copy.deepcopy(self.device['cards'][0])}
        self.sid='fixture_sid'
    def plan(self,data=None,device_value=None,config=None):
        return self.client.deployment.plan(data or self.data,device_value or self.device,config or self.config,mod.source,mod.revision)
    def answer(self,path,value,status=200,ok=True):
        self.assertEqual(self.calls[-1][1],path)
        self.calls[-1][3](status,copy.deepcopy(value),ok)
    def capabilities(self,sid=None):
        self.answer('/api/v1/capabilities',{'api_version':'efantas.api/v0','server_instance_id':sid or self.sid,'data':{}})
    def setup(self,sid=None,state='incomplete'):
        return {'api_version':'efantas.api/v0','server_instance_id':sid or self.sid,'data':{'items':[{
            'id':'attribute_matcher','state':state,'model':{'card_id':'hf:test/new'},
            'how':{'kind':'deploy','method':'POST','path':'/api/device/deploy','body':{'layer':'matcher','card':'hf:test/new'}}}]}}
    def answer_plan(self,repair=False):
        self.capabilities()
        if repair:self.answer('/api/v1/setup',self.setup())
        self.answer('/api/device',self.device);self.answer('/api/device/config',self.config);self.capabilities()
    def prepare_review(self,data=None,repair=False):
        self.client.prepare(json.dumps(data or self.data));self.answer_plan(repair)
    def send(self):
        self.prepare_review();self.client.submit(self.client.review['token']);self.answer_plan()
    def receipt(self,client=None,**changes):
        command=(client or self.client).command
        return {'command_id':command['command_id'],'kind':'deploy','known':True,'server_instance_id':self.sid,
                'fingerprint':'a'*12,'request':mod.deploy_request(command),'state':'done','saved':True,'ok':True,
                'saved_revision':'new','result':{'layer':'matcher','dry_run':False,'engine':'new.engine'},**changes}
    def test_add_and_replace_use_manifest_slots_and_no_freeform_deploy_inputs(self):
        p=self.plan();self.assertEqual(p['mode'],'replace');self.assertEqual(p['command']['name'],'attribute_matcher')
        self.assertEqual(set(p['command']),{'name','layer','card','expected_revision'})
        self.assertEqual(self.plan({**self.data,'layer':'verifier'})['mode'],'add')
    def test_second_detector_preserves_existing_slot_and_requires_server_support(self):
        dev=device();dev['layers_available']['detector2']='extra detector'
        dev['cards'][0].update(family='rtdetr',adapter='rtdetr')
        data={**self.data,'layer':'detector2','card_source':copy.deepcopy(dev['cards'][0])}
        result=self.plan(data,dev)
        self.assertEqual(result['command']['name'],'detector2');self.assertEqual(result['mode'],'add')
        dev['layers_available'].pop('detector2')
        with self.assertRaises(ValueError):self.plan(data,dev)
    def test_two_owl_detectors_are_not_offered_as_supported(self):
        dev=device();dev['layers_available'].update(detector='detect',detector2='detect')
        dev['cards'][0].update(family='owlvit',adapter='owlvit')
        dev['adapters']={'supported':{'owlvit':{'roles':['attribute','detect']}}}
        dev['chain']['layers']['detector']={'type':'detect','open_vocab':True,'engine':'old.engine'}
        dev['chain']['chain_names'].insert(0,'detector')
        source=mod.source(dev)
        config={'requested':{'revision':mod.revision(source)}}
        data={**self.data,'layer':'detector2','source':source,'card_source':copy.deepcopy(dev['cards'][0])}
        with self.assertRaisesRegex(ValueError,_KO["text_73ab833d7c08"]):self.client.deployment.plan(data,dev,config,mod.source,mod.revision)
        result=self.client.deployment.plan({**data,'layer':'detector'},dev,config,mod.source,mod.revision)
        self.assertEqual(result['mode'],'replace')
    def test_owl_primary_requires_explicit_server_detection_role(self):
        dev=device();dev['layers_available'].update(detector='detection',owl_verifier='verification')
        dev['cards'][0].update(family='owlvit',adapter='owlvit')
        data={**self.data,'layer':'detector','card_source':copy.deepcopy(dev['cards'][0])}
        for advertised in ({}, {'role':'attribute'}, {'role':'attribute','roles':[]}, {'role':'attribute','roles':'detect'}, {'roles':['attribute',None]}):
            dev['adapters']={'supported':{'owlvit':advertised}}
            with self.assertRaises(ValueError):self.plan(data,dev)
        dev['adapters']['supported']['owlvit']={'role':'attribute','roles':['attribute','detect']}
        result=self.plan(data,dev)
        self.assertEqual(result['command']['layer'],'detector');self.assertEqual(result['command']['name'],'detector')
        dev['adapters']['supported']['owlvit']={'role':'attribute'}
        self.assertEqual(self.plan({**data,'layer':'owl_verifier'},dev)['command']['name'],'owl_verifier')

    def test_changed_card_or_config_and_absent_server_slot_are_rejected(self):
        for field,value in [('tier','blocked'),('compat_ok',False),('family','head'),('adapter',None)]:
            dev=device();dev['cards'][0][field]=value
            data={**self.data,'card_source':copy.deepcopy(dev['cards'][0])}
            with self.assertRaises(ValueError):self.plan(data,dev)
        with self.assertRaises(ValueError):self.plan({**self.data,'card_source':{}})
        with self.assertRaises(ValueError):self.plan(config={'requested':{'revision':'stale'}})
        with self.assertRaises(ValueError):self.plan({**self.data,'layer':'unknown'})
    def test_same_model_and_busy_worker_are_not_sent(self):
        dev=device();dev['chain']['layers']['attribute_matcher']['card_id']='hf:test/new'
        config={'requested':{'revision':mod.revision(mod.source(dev))}}
        with self.assertRaises(ValueError):self.plan({**self.data,'source':mod.source(dev)},dev,config)
        dev=device();dev['job']['running']=True
        with self.assertRaises(ValueError):self.plan(device_value=dev)
    def test_edit_permission_cannot_start_deployment_and_deploy_permission_cannot_edit(self):
        for edit,deploy,body in [(True,False,self.data),(False,True,{'action':'remove_layer','name':'attribute_matcher'})]:
            c=mod.ChainClient(self.reader,Path(self.tmp.name)/'other',allow_edit=edit,allow_deploy=deploy);self.addCleanup(c.close)
            calls=[];c._request=lambda *args:calls.append(args);c.prepare(json.dumps(body));self.assertEqual(calls,[])
    def test_one_post_and_journal_are_shared_with_chain_mutations(self):
        self.send();self.assertEqual([v[0] for v in self.calls],['GET']*8+['POST'])
        body=self.calls[-1][2];self.assertEqual(set(body),{'layer','card','expected_revision','command_id','expected_server_instance_id'})
        self.assertEqual(body['expected_server_instance_id'],self.sid)
        self.assertEqual(json.loads(self.path.read_text())['command']['command_id'],body['command_id'])
        self.client.prepare(json.dumps({'action':'remove_layer'}));self.assertEqual(len(self.calls),9)
    def test_accepted_async_job_is_not_saved_and_only_matching_job_logs_are_used(self):
        self.send();cid=self.client.command['command_id']
        self.calls[-1][3](202,{'command_id':cid,'kind':'deploy','state':'in_progress','saved':False},True)
        self.assertEqual(self.client.state['outcome'],'in_progress');self.assertTrue(self.client.unresolved)
        self.assertEqual(self.calls[-1][1],'/api/device/job')
        self.calls[-1][3](200,{'job':{'command_id':'foreign'},'lines':[{'msg':'foreign log'}]},True)
        self.assertEqual(self.client.progress,[])
        self.client._read_job();self.calls[-1][3](200,{'job':{'command_id':cid},'lines':[{'msg':'exporting','t':'12:00'}]},True)
        self.assertEqual(self.client.progress[0]['msg'],'exporting')
    def test_receipt_recovers_after_reopen_without_another_post(self):
        self.send();self.client.close();c=mod.ChainClient(self.reader,self.path,allow_edit=False,allow_deploy=True);self.addCleanup(c.close)
        calls=[];c._request=lambda *args:calls.append(args);c.refresh()
        calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':self.sid},True)
        calls[-1][3](404,{'known':False},False);self.assertTrue(c.unresolved)
        c.refresh();calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':self.sid},True)
        lookup=next(v for v in reversed(calls) if v[1].startswith('/api/device/command/'))
        receipt=self.receipt(c)
        lookup[3](200,receipt,True);self.assertEqual(c.state['outcome'],'saved');self.assertFalse(self.path.exists())
        self.assertTrue(all(v[0]=='GET' for v in calls))
    def test_wrong_layer_dry_run_or_kind_does_not_claim_saved(self):
        command={'command_id':'a'*32,'layer':'matcher'}
        receipt={'command_id':'a'*32,'kind':'deploy','state':'done','saved':True,'ok':True,'saved_revision':'new','result':{'layer':'matcher','dry_run':False,'engine':'new.engine'}}
        for changes in [{'kind':'remove_layer'},{'result':{'layer':'verifier','dry_run':False,'engine':'new'}},{'result':{'layer':'matcher','dry_run':True,'engine':'new'}}]:
            self.assertTrue(self.client.deployment.interpret(200,{**receipt,**changes},True,command)['unresolved'])
    def test_rejection_warns_of_runner_stop_and_failed_save_is_unknown(self):
        c={'command_id':'a'*32,'layer':'matcher'}
        r=self.client.deployment.interpret(200,{'command_id':c['command_id'],'kind':'deploy','state':'rejected','saved':False,'error':'stale'},True,c,True)
        self.assertFalse(r['unresolved']);self.assertIn(_KO["text_0fee6743b14c"],r['message'])
        r=self.client.deployment.interpret(200,{'command_id':c['command_id'],'kind':'deploy','state':'failed','saved':'unknown'},True,c,True)
        self.assertTrue(r['unresolved']);self.assertEqual(r['outcome'],'failed')

    def test_same_card_repair_requires_native_setup_proof_and_recheck(self):
        self.device['chain']['layers']['attribute_matcher']['card_id']='hf:test/new'
        self.config={'requested':{'revision':mod.revision(mod.source(self.device))}}
        data={**self.data,'source':mod.source(self.device),'setup_repair':True}
        self.client.setup_server_sid=lambda:'fixture_sid'
        self.prepare_review(data,repair=True)
        self.assertEqual(self.client.review['mode'],'repair')
        self.assertFalse(any(r[0]=='POST' for r in self.calls))
        self.client.submit(self.client.review['token'])
        self.capabilities()
        self.assertEqual(self.calls[-1][1],'/api/v1/setup')
        self.answer('/api/v1/setup',self.setup());self.answer('/api/device',self.device)
        self.answer('/api/device/config',self.config);self.capabilities()
        self.assertEqual(self.calls[-1][0],'POST')
        self.assertNotIn('_setup_repair_verified',self.calls[-1][2])

    def test_renderer_cannot_forge_native_repair_marker(self):
        self.device['chain']['layers']['attribute_matcher']['card_id']='hf:test/new'
        self.config={'requested':{'revision':mod.revision(mod.source(self.device))}}
        data={**self.data,'source':mod.source(self.device),'_setup_repair_verified':True}
        self.client.prepare(json.dumps(data))
        self.capabilities()
        self.calls[-1][3](200,self.device,True);self.calls[-1][3](200,self.config,True)
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_repair_rejects_ready_or_replaced_server(self):
        for sid,state in [('other_sid','incomplete'),('fixture_sid','ready')]:
            self.client.setup_server_sid=lambda:'fixture_sid'
            self.client.prepare(json.dumps({**self.data,'setup_repair':True}))
            self.capabilities()
            packet={'api_version':'efantas.api/v0','server_instance_id':sid,'data':{'items':[{
                'id':'attribute_matcher','state':state,'model':{'card_id':'hf:test/new'},
                'how':{'body':{'layer':'matcher','card':'hf:test/new'}}}]}}
            self.calls[-1][3](200,packet,True)
            self.assertEqual(self.client.state['outcome'],'rejected')
            self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_repair_malformed_setup_never_leaves_busy_or_sends(self):
        for items in ([None],[{'id':'attribute_matcher','state':'incomplete','model':None}]):
            self.client.setup_server_sid=lambda:'fixture_sid'
            self.client.prepare(json.dumps({**self.data,'setup_repair':True}))
            self.capabilities()
            packet={'api_version':'efantas.api/v0','server_instance_id':'fixture_sid','data':{'items':items}}
            self.calls[-1][3](200,packet,True)
            self.assertFalse(self.client.busy)
            self.assertEqual(self.client.state['outcome'],'rejected')
            self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_final_repair_confirmation_rejects_server_or_readiness_change(self):
        self.client.setup_server_sid=lambda:'fixture_sid'
        for sid,state in [('changed_sid','incomplete'),('fixture_sid','ready')]:
            self.device['chain']['layers']['attribute_matcher']['card_id']='hf:test/new'
            self.config={'requested':{'revision':mod.revision(mod.source(self.device))}}
            self.prepare_review({**self.data,'source':mod.source(self.device),'setup_repair':True},repair=True)
            self.client.submit(self.client.review['token']);self.capabilities()
            packet={'api_version':'efantas.api/v0','server_instance_id':sid,'data':{'items':[
                {'id':'attribute_matcher','state':state,'model':{'card_id':'hf:test/new'}}]}}
            self.calls[-1][3](200,packet,True)
            self.assertFalse(self.client.busy)
            self.assertEqual(self.client.state['outcome'],'rejected')
            self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_renderer_sid_cannot_override_native_connection(self):
        for key in ('server_instance_id','expected_server_instance_id'):
            self.client.prepare(json.dumps({**self.data,key:'different_server'}));self.capabilities()
            self.assertFalse(self.client.busy);self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_same_revision_different_server_during_prepare_or_confirmation_is_rejected(self):
        self.client.prepare(json.dumps(self.data));self.capabilities()
        self.answer('/api/device',self.device);self.answer('/api/device/config',self.config)
        self.capabilities('different_server')
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.prepare_review();self.client.submit(self.client.review['token']);self.capabilities('different_server')
        self.assertFalse(self.client.busy);self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_final_confirmation_rechecks_card_and_resource_report(self):
        self.prepare_review();self.client.submit(self.client.review['token']);self.capabilities()
        self.device['cards'][0]['tier']='blocked'
        self.answer('/api/device',self.device);self.answer('/api/device/config',self.config)
        self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_missing_or_malformed_capabilities_cannot_start_a_deployment(self):
        for status,packet in [(404,{}),(200,{'api_version':'legacy','server_instance_id':self.sid}),
                              (200,{'api_version':'efantas.api/v0','server_instance_id':''}),
                              (200,{'api_version':'efantas.api/v0','server_instance_id':['bad']})]:
            self.client.prepare(json.dumps(self.data));self.answer('/api/v1/capabilities',packet,status,status<400)
            self.assertFalse(self.client.busy);self.assertEqual(self.client.state['outcome'],'rejected')
        self.assertFalse(any(r[0]=='POST' for r in self.calls))

    def test_server_sid_refusal_is_not_retryable_or_reported_as_runner_stopped(self):
        self.send();cid=self.client.command['command_id']
        self.calls[-1][3](409,{'command_id':cid,'reason':'server_instance_mismatch','state':'rejected',
                               'saved':False,'retryable':False,'recheck':True,'server_instance_id':'new_server'},False)
        self.assertFalse(self.client.unresolved);self.assertFalse(self.client.state['retryable'])
        self.assertTrue(self.client.state['recheck']);self.assertNotIn(_KO["text_0fee6743b14c"],self.client.state['message'])
        self.client.refresh();self.assertEqual(sum(r[0]=='POST' for r in self.calls),1)
        self.assertFalse(self.path.exists())

    def test_receipt_requires_sid_request_and_pinned_fingerprint(self):
        self.send()
        for changes in [{'server_instance_id':'other'}, {'request':{**mod.deploy_request(self.client.command),'card':'other'}},
                        {'fingerprint':'bad'}, {'known':False}]:
            self.client._result(200,self.receipt(**changes),True,True)
            self.assertTrue(self.client.unresolved);self.assertEqual(self.client.state['outcome'],'unknown')
        self.client._result(200,self.receipt(state='in_progress',saved=False),True,True)
        self.assertEqual(self.client.command['server_fingerprint'],'a'*12)
        self.client._result(200,self.receipt(fingerprint='b'*12),True,True)
        self.assertTrue(self.client.unresolved);self.assertEqual(self.client.state['outcome'],'unknown')
        self.client._result(200,self.receipt(),True,True)
        self.assertFalse(self.client.unresolved);self.assertEqual(self.client.state['outcome'],'saved')

    def test_reopen_checks_current_server_before_receipt_and_never_reposts(self):
        self.send();self.client.close()
        reopened=mod.ChainClient(self.reader,self.path,allow_deploy=True);self.addCleanup(reopened.close)
        calls=[];reopened._request=lambda *args:calls.append(args);reopened.refresh()
        self.assertEqual(calls[-1][1],'/api/v1/capabilities')
        calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':'other_server'},True)
        self.assertTrue(reopened.unresolved);self.assertFalse(reopened.checking)
        self.assertEqual([r[:2] for r in calls],[('GET','/api/v1/capabilities')])

    def test_legacy_deploy_receipt_without_sid_stays_unknown_and_never_cancels(self):
        self.path.write_text(json.dumps({'origin':self.reader.origin,'command':{
            'action':'deploy','name':'attribute_matcher','layer':'matcher','card':'hf:test/new','command_id':'a'*32}}))
        reopened=mod.ChainClient(self.reader,self.path,allow_deploy=True);self.addCleanup(reopened.close)
        calls=[];reopened._request=lambda *args:calls.append(args);reopened.refresh();reopened.cancelDeployment()
        self.assertTrue(reopened.unresolved);self.assertIn(_KO["text_22dd871be3ca"],reopened.state['message'])
        self.assertEqual(calls,[]);self.assertTrue(self.path.exists())
        for invalid in ('{}','{"acknowledge_unknown":1}','{"acknowledge_unknown":false}'):
            reopened.archiveLegacyDeployment(invalid);self.assertEqual(calls,[])
        reopened.archiveLegacyDeployment(json.dumps({'acknowledge_unknown':True}))
        calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':self.sid},True)
        self.assertEqual(calls[-1][1],'/api/device/job');calls[-1][3](200,{'job':{'running':False}},True)
        calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':self.sid},True)
        self.assertFalse(reopened.unresolved);self.assertEqual(reopened.state['outcome'],'untracked')
        archived=list(self.path.parent.glob('pending.unresolved.*.json'))
        self.assertEqual(len(archived),1);self.assertIn('command',json.loads(archived[0].read_text()))
        self.assertFalse(self.path.exists());self.assertTrue(all(c[0]=='GET' for c in calls))

    def test_tampered_journal_sid_or_request_digest_does_not_restore(self):
        self.send();stored=json.loads(self.path.read_text());stored['command']['expected_server_instance_id']='forged'
        self.path.write_text(json.dumps(stored))
        reopened=mod.ChainClient(self.reader,self.path,allow_deploy=True);self.addCleanup(reopened.close)
        self.assertTrue(reopened.journal_error);self.assertIsNone(reopened.command)

    def test_changing_live_usage_does_not_invalidate_same_reviewed_resource_estimate(self):
        reports=[{'layers':[],'low_mb':200,'high_mb':400,'risk':'allowance','ram_total_mb':1000,'free_mb':600,'cpu_pct':20},
                 {'layers':[],'low_mb':200,'high_mb':400,'risk':'allowance','ram_total_mb':1000,'free_mb':590,'cpu_pct':30}]
        self.client.resource_estimator=lambda layer,card,device,ready:ready(reports.pop(0))
        self.send();self.assertEqual(sum(r[0]=='POST' for r in self.calls),1)

    def test_cancel_rechecks_bound_server_before_touching_job(self):
        self.send();self.client.busy=False;self.client.cancelDeployment()
        self.capabilities('another_server')
        self.assertFalse(self.client.cancel_busy);self.assertIn(_KO["text_5db661e081e8"],self.client.cancel_message)
        self.assertEqual(sum(r[0]=='POST' for r in self.calls),1)

    def test_current_bound_deployment_cannot_be_archived_as_a_legacy_receipt(self):
        self.send();self.client.busy=False;self.client.archiveLegacyDeployment(json.dumps({'acknowledge_unknown':True}))
        self.assertTrue(self.client.unresolved);self.assertTrue(self.path.exists())

    def test_legacy_archival_rejects_live_job_unknown_connection_and_changed_server(self):
        self.path.write_text(json.dumps({'origin':self.reader.origin,'command':{
            'action':'deploy','name':'attribute_matcher','layer':'matcher','card':'hf:test/new','command_id':'a'*32}}))
        reopened=mod.ChainClient(self.reader,self.path,allow_deploy=True);self.addCleanup(reopened.close)
        calls=[];reopened._request=lambda *args:calls.append(args)
        for packet,status,ok in [({'job':{'running':True}},200,True),({'job':{}},200,True),({},503,False)]:
            reopened.archiveLegacyDeployment(json.dumps({'acknowledge_unknown':True}))
            calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':self.sid},True)
            calls[-1][3](status,packet,ok)
            self.assertFalse(reopened.busy);self.assertTrue(reopened.unresolved);self.assertTrue(self.path.exists())
        reopened.archiveLegacyDeployment(json.dumps({'acknowledge_unknown':True}))
        calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':self.sid},True)
        calls[-1][3](200,{'job':{'running':False}},True)
        calls[-1][3](200,{'api_version':'efantas.api/v0','server_instance_id':'changed_sid'},True)
        self.assertFalse(reopened.busy);self.assertTrue(reopened.unresolved);self.assertTrue(self.path.exists())
        self.assertTrue(all(c[0]=='GET' for c in calls))


if __name__=='__main__':unittest.main()
