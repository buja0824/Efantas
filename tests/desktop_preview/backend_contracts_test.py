"""Backend contracts: approval, graph validation, cancel receipts and device-input boundaries."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "backend_contracts_test.json").read_text(encoding="utf-8")
)

import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import graph_flow_test as old


class ContractFlowTest(old.GraphFlowTest):
    def setUp(self):
        super().setUp()
        self.graph_ok = True
        self.validations = []
        original = self.chain._request
        def request(method, path, body, cb):
            if path == '/api/chain/capabilities':
                cb(200, {'revision':self.revision(), 'slots':{k:{'manifest_key':v['name'],'families':v['families'],'required':k=='detector','removable':k!='detector'} for k,v in self.flow.graph_planner.SLOTS.items() if k in self.device['layers_available']}, 'rules':['fixture supported roles']}, True); return
            if path == '/api/chain/validate':
                self.validations.append(copy.deepcopy(body))
                cb(200, {'ok':self.graph_ok, 'revision':self.revision(), 'problems':[] if self.graph_ok else [{'slot':'detector','why':'fixture unsupported'}]}, True); return
            def received(status, value, ok):
                if path == '/api/search/preview':
                    value.update(config_revision=self.revision(),llm_revision=self.caps['revision'])
                if path == '/api/search':
                    approved={'config_rev':body['expected_revision'],'llm_revision':body['expected_llm_revision'],'preview_token':body['preview_token'],'llm_profiles':body['llm'],'bound_by_client':{'config_rev':True,'llm_revision':True}}
                    value['approved']=approved
                    receipt=self.receipts[body['command_id']]
                    receipt['request_context']['approved']=copy.deepcopy(approved)
                cb(status,value,ok)
            original(method,path,body,received)
        self.chain._request=request

    def test_server_validation_failure_blocks_execution(self):
        self.graph_ok=False; self.prepare(); self.flow.start(); self.settle()
        self.assertEqual(self.posts,[]); self.assertIn('fixture unsupported',self.flow.state['message'])

    def test_approval_bound_after_reviewed_model_deployment(self):
        self.prepare(); initial=self.revision(); self.flow.start(); self.settle()
        body=self.posts[-1][1]
        self.assertEqual(body['expected_revision'],self.revision()); self.assertNotEqual(initial,self.revision())
        self.assertEqual(body['expected_llm_revision'],'profiles-1'); self.assertEqual(self.flow.state['phase'],'running')
        self.assertGreaterEqual(len(self.validations),2)
        receipt=copy.deepcopy(self.receipts[self.chain.command['command_id']])
        receipt['request_context']['approved']['llm_revision']='different'
        self.assertTrue(self.chain.searching.response(200,receipt,True,self.chain.command,True)['unresolved'])

    def test_source_id_survives_approval_and_receipt(self):
        self.flow.source_client=SimpleNamespace(selection={'source_id':'file:~/video.mp4','source':'/home/device/video.mp4','usable':True})
        self.prepare(); self.flow.start(); self.settle()
        body=self.posts[-1][1]
        self.assertEqual(body['source_id'],'file:~/video.mp4'); self.assertNotIn('source',body)
        self.assertEqual(self.flow.state['phase'],'running',self.flow.state)

    def test_cancel_only_our_deploy_and_follow_terminal_receipt(self):
        self.chain.command={'command_id':'a'*32,'action':'deploy','name':'detector','layer':'detector'}
        self.chain.action='deploy'; self.chain.unresolved=True
        sent=[]
        def request(method,path,body,cb):
            if path=='/api/device/job': cb(200,{'job':{'command_id':'b'*32,'running':True,'kind':'deploy'},'lines':[]},True)
            elif method=='POST': sent.append((path,body))
            else: cb(200,{'command_id':'a'*32,'kind':'deploy','state':'in_progress','saved':False},True)
        self.chain._request=request; self.chain.cancelDeployment(); self.assertEqual(sent,[])
        for restored in (True,_KO["text_d78dc5680cf1"]):
            result=self.chain.deployment.interpret(200,{'command_id':'a'*32,'kind':'deploy','state':'cancelled','saved':False,'partial':{'restored_previous':restored}},True,self.chain.command,True)
            self.assertFalse(result['unresolved']); self.assertEqual(result['restoration_failed'],restored is not True)


class InputAndFactsTest(unittest.TestCase):
    def test_advertised_unavailable_input_not_selectable(self):
        picker=old.existing.module('source_picker')
        rows=picker.server_sources({'source':'old'}, {}, {'inputs':[{'source_id':'camera:x','name':'cam','runner_input':'0','available':False,'type':'camera'}]})
        self.assertFalse(rows[0]['usable']); self.assertEqual(rows[0]['source_id'],'camera:x')
        self.assertEqual(picker.server_sources({'source':'old'}, {}, {'inputs':[]}),[])

    def test_runner_import_failure_disables_inference_not_remote_app(self):
        m=old.existing.module('compatibility')
        payload={'runtime':{'status':'online','host':'edge','os':'Linux','tensorrt':'10','supports':{'search':True,'deploy':True},'facts':{'runner_python_ok':False,'imports':{'pycuda':{'ok':False,'error':'missing'}},'cuda':{},'os':{'system':'Linux'}}}}
        result=m.target_check(payload,{'device':{'gpu_pct':0}}, {})
        self.assertEqual(result['state'],'unsupported');self.assertFalse(result['permissions']['start_search'])
        payload['runtime']['facts']=None
        self.assertEqual(m.target_check(payload,{'device':{'gpu_pct':0}}, {})['state'],'unknown')
        payload['runtime']['facts']={'runner_python_ok':True,'cuda':{'gpu':{'name':'edge GPU'}},'os':{'system':'Linux'}}
        self.assertTrue(m.target_check(payload,{}, {})['permissions']['start_search'])

    def test_upload_restart_looks_up_job_and_never_resends(self):
        m=old.existing.module('input_transfer')
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            reader=SimpleNamespace(identity='test',origin='http://127.0.0.1:1',running=True,transport_available=True)
            path=Path(d)/'upload.json'; path.write_text(json.dumps({'origin':'test','command_id':'a'*32,'job_id':'up_1_ab'}))
            transfer=m.InputTransfer(reader,path)
            self.addCleanup(transfer.close)
            calls=[]; completed=[]; transfer.completed.connect(completed.append)
            transfer.request=lambda method,path,body,cb: (calls.append((method,path)),cb(404,{},False))
            transfer.refresh(); self.assertTrue(transfer.busy);self.assertEqual(transfer.state['state'],'unknown')
            transfer.request=lambda method,path,body,cb: (calls.append((method,path)),cb(200,{'job_id':'up_1_ab','command_id':'a'*32,'state':'done','source_id':'file:~/u.mp4','runner_input':'/home/edge/u.mp4'},True))
            transfer.refresh();self.assertFalse(transfer.busy);self.assertEqual(len(completed),1);self.assertFalse(path.exists())
            self.assertTrue(all(method=='GET' for method,_ in calls))

    def test_unknown_upload_can_be_archived_without_claiming_cancellation(self):
        m=old.existing.module('input_transfer')
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'upload.json'
            path.write_text(json.dumps({'origin':'test','command_id':'a'*32,'job_id':'up_1_ab'}))
            reader=SimpleNamespace(identity='test',origin='http://127.0.0.1:1',running=True,transport_available=True)
            transfer=m.InputTransfer(reader,path); self.addCleanup(transfer.close)
            transfer.request=lambda *args: self.fail('abandon must not send a server command')
            transfer.abandon()
            self.assertFalse(transfer.busy);self.assertEqual(transfer.state['state'],'untracked')
            self.assertEqual(len(list(Path(d).glob('*.unresolved.json'))),1)

if __name__=='__main__': unittest.main()
