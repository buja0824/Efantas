"""Bounded discovery, provider contracts, local file integrity and no deployment."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "model_discovery_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import time
from test_assistant import ProviderServer, calls
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
def load(name):
    spec=importlib.util.spec_from_file_location('discovery_test_'+name,ROOT/'deploy/desktop_preview'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
m,plan,protocol=load('model_discovery'),load('prompt_plan'),load('assistant_protocol')

class DiscoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.assistant=SimpleNamespace(profiles={'chat':None},protocol=protocol)
        self.client=m.ModelDiscovery(None,self.assistant,self.root/'files.json',plan)
        self.addCleanup(self.client.close)
    def tearDown(self):
        self.client.close()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    def file(self,name,body=b'weights-placeholder'):
        path=self.root/name;path.write_bytes(body);return path
    def test_file_shelf_is_atomic_and_never_deserializes_weights(self):
        path=self.file('cv.pt');self.client.add_files([str(path)],'detector')
        row=self.client.local[0];self.assertEqual(m.public_local(row)['status'],'local_draft')
        self.assertNotIn('path',m.public_local(row))
        self.assertEqual(row['size'],path.stat().st_size)
        with patch.object(m.os,'replace',side_effect=OSError('write failure')):
            with self.assertRaises(OSError): self.client.add_files([str(self.file('other.onnx'))],'detector')
        self.assertEqual(len(self.client.local),1)
        path.write_bytes(b'changed');self.assertEqual(m.public_local(row)['status'],'file_changed')
        self.client.remove(row['id']);self.assertTrue(path.exists());self.assertEqual(self.client.local,[])
    def test_extension_header_and_role_are_not_runtime_validation(self):
        for name,body,role in [('x.txt',b'x','detector'),('x.onnx',b'','detector'),('x.gguf',b'bad!','edge_llm'),('y.gguf',b'GGUF1234','detector')]:
            with self.assertRaises(ValueError):m.inspect_file(self.file(name,body),role)
        row=m.inspect_file(self.file('ok.gguf',b'GGUF1234'),'edge_llm')
        self.assertEqual(row['status'],'local_draft')
        with self.assertRaises(ValueError):m.inspect_file(self.root,'detector')
    def test_hf_injection_is_not_an_id_or_a_runnable_card(self):
        rows=m.hf_rows([{'id':'../../.env'},{'id':'org/model','downloads':42,'pipeline_tag':'object-detection'}])
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['status'],'needs_registration')
        self.assertNotIn('path',rows[0])
    def test_llm_cannot_change_readiness_or_introduce_models(self):
        rows=[{'id':'r','name':'registered','status':'registered'},{'id':'h','name':'hf','status':'needs_registration'}]
        ranked=m.rank_rows(rows,['invented','h','r']);self.assertEqual([r['id'] for r in ranked],['r','h'])
    def test_two_stage_discovery_and_domain_match_are_bounded(self):
        self.assistant.profiles['chat']={'provider':'openai','model':'fixture','key':'test-key'}
        self.client.add_files([str(self.file('custom.pt'))],'detector')
        calls=[];urls=[]
        def llm(instruction,data,props,callback):
            calls.append(data)
            if 'domains' in data:callback({'domain_index':0,'summary':_KO["text_95e977db9031"],'queries':[{'task':'object-detection','query':'car'}]})
            else:callback({'order':['invented','hf:org/car'],'summary':_KO["text_a084077ee0de"]})
        self.client._llm=llm
        self.client._fetch=lambda url,cb: (urls.append(url),cb([{'id':'org/car','pipeline_tag':'object-detection'}]))
        done=[];self.client.search(_KO["text_7319846ec39c"],{'domains':[{'domain':'traffic','version':'1','targets':{'car':{'display_name':{'ko':_KO["text_02cb09e20c94"]}}}}]}, {},done.append)
        self.assertEqual(done[0]['targets'],['car']);self.assertEqual(len(calls),2);self.assertEqual(len(urls),1)
        self.assertNotIn(str(self.root),json.dumps(calls));self.assertFalse(self.client.busy)
        self.assertEqual({r['id'] for r in self.client.candidates},{self.client.local[0]['id'],'hf:org/car'})
        hf=next(r for r in self.client.candidates if r['source']=='hf')
        self.assertTrue(hf['discovery']['llm_search']);self.assertTrue(hf['discovery']['llm_ranked'])
        local=next(r for r in self.client.candidates if r['source']=='local');self.assertNotIn('discovery',local)
        emitted=[];self.client.stateChanged.connect(emitted.append);self.client.refresh()
        self.assertNotIn('test-key',emitted[-1])
    def test_rank_marks_only_known_ids_and_refresh_preserves_local_provenance(self):
        self.assistant.profiles['chat']={'provider':'openai','model':'fixture','key':'secret-test-only'}
        self.client.add_files([str(self.file('chosen.gguf',b'GGUFfixture'))],'edge_llm')
        ident=self.client.local[0]['id']
        def llm(instruction,data,props,callback):
            callback({'domain_index':-1} if 'domains' in data else {'order':[ident,'invented']})
        self.client._llm=llm;self.client._fetch=lambda url,cb:cb([{'id':'org/plain'}])
        self.client.search('find',{}, {},lambda value:None)
        emitted=[];self.client.stateChanged.connect(emitted.append);self.client.refresh()
        rows=json.loads(emitted[-1])['rows']
        self.assertTrue(next(r for r in rows if r['id']==ident)['discovery']['llm_ranked'])
        self.assertNotIn('discovery',next(r for r in rows if r['id']=='hf:org/plain'))
        self.assertNotIn('invented',[r['id'] for r in rows])
        self.assertNotIn('secret-test-only',emitted[-1])

    def test_hf_failure_keeps_local_shelf_and_completes(self):
        self.client.add_files([str(self.file('custom.onnx'))],'detector')
        self.client._fetch=lambda url,cb:cb(None)
        done=[];self.client.search('unknown',{}, {},done.append)
        self.assertEqual(done,[None]);self.assertFalse(self.client.busy);self.assertEqual(len(self.client.candidates),1)
        self.assertIn(_KO["text_4ee56e1fe6df"],self.client.summary)

    def test_empty_llm_keyword_broadens_once_without_extra_llm_request(self):
        self.assistant.profiles['chat']={'provider':'openai','model':'fixture','key':'SYNTHETIC_FIXTURE'}
        calls=[];urls=[]
        def llm(instruction,data,props,callback):
            calls.append(data)
            callback({'domain_index':-1,'queries':[{'task':'object-detection','query':'person counting'}]}
                     if 'domains' in data else {'order':['hf:org/general'],'summary':_KO["text_ba262971942b"]})
        def fetch(url,callback):
            urls.append(url)
            callback([] if 'search=person+counting' in url else [{'id':'org/general','pipeline_tag':'object-detection'}])
        self.client._llm=llm;self.client._fetch=fetch
        self.client.search(_KO["text_bc08680ca8e3"],{}, {},lambda _:None)
        self.assertEqual(len(calls),2);self.assertEqual(len(urls),2)
        row=self.client.candidates[0]
        self.assertEqual(row['status'],'needs_registration')
        self.assertTrue(row['discovery']['app_search_expanded'])
        self.assertTrue(row['discovery']['llm_ranked'])
        self.assertNotIn('llm_search',row['discovery'])
        self.assertIn(_KO["text_f6bc25dafbcf"],self.client.warnings[0])

    def test_all_empty_queries_have_one_fallback_and_explicit_empty_guidance(self):
        self.assistant.profiles['chat']={'provider':'gemini','model':'fixture','key':'SYNTHETIC_FIXTURE'}
        calls=[];urls=[]
        def llm(instruction,data,props,callback):
            calls.append(data)
            callback({'domain_index':-1,'queries':[{'task':task,'query':'absent model'} for task in
                      ('object-detection','zero-shot-object-detection','text-generation')]})
        self.client._llm=llm;self.client._fetch=lambda url,cb:(urls.append(url),cb([]))
        done=[];self.client.search(_KO["text_5129123b3e1d"],{}, {},done.append)
        self.assertEqual(len(urls),4);self.assertEqual(len(calls),1)
        self.assertEqual(done,[None]);self.assertEqual(self.client.candidates,[])
        self.assertIn(_KO["text_f68858e04e81"],self.client.message)
        self.assertIn(_KO["text_b270e5dfb673"],self.client.message)
        self.assertNotIn(_KO["text_23c985443318"],self.client.message)
        self.assertFalse(self.client.busy)

    def test_network_failure_is_not_a_zero_result_fallback(self):
        self.assistant.profiles['chat']={'provider':'claude','model':'fixture','key':'SYNTHETIC_FIXTURE'}
        calls=[];urls=[]
        self.client._llm=lambda instruction,data,props,cb:(calls.append(data),cb(
            {'domain_index':-1,'queries':[{'task':'object-detection','query':'person'}]}))
        self.client._fetch=lambda url,cb:(urls.append(url),cb(None))
        self.client.search(_KO["text_389e7564ae25"],{}, {},lambda _:None)
        self.assertEqual(len(urls),1);self.assertEqual(len(calls),1)
        self.assertIn(_KO["text_4ee56e1fe6df"],self.client.summary)
        self.assertFalse(any(_KO["text_f6bc25dafbcf"] in warning for warning in self.client.warnings))
    def test_real_qt_provider_transport_and_cancel_discard_late_response(self):
        server=ProviderServer();self.addCleanup(server.close)
        old=protocol.PROVIDERS
        protocol.PROVIDERS={p:(label,server.origin+'/'+p) for p,(label,_) in old.items()}
        self.addCleanup(lambda:setattr(protocol,'PROVIDERS',old))
        states=[];self.client.stateChanged.connect(states.append)
        def wait(seconds, predicate=lambda:False):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                self.app.processEvents()
                if predicate():break
                time.sleep(.005)
        for provider in ('openai','claude'):
            self.client.profile={'provider':provider,'model':'fixture','key':'fake-private-key'}
            server.add(calls(provider,[('model_advice',{'order':['hf:org/model']})]))
            done=[];self.client._llm('rank',{}, {'order':{'type':'array','items':{'type':'string'}}},done.append)
            wait(4,lambda:bool(done));self.assertEqual(done,[{'order':['hf:org/model']}])
            headers=server.requests[-1][1]
            self.assertEqual(headers['authorization'] if provider=='openai' else headers['x-api-key'], 'Bearer fake-private-key' if provider=='openai' else 'fake-private-key')
        server.add(calls('claude',[('model_advice',{'order':[]})]),delay=.2)
        done=[];self.client._llm('rank',{}, {'order':{'type':'array','items':{'type':'string'}}},done.append)
        wait(.03);self.client.cancel();wait(.3)
        self.assertEqual(done,[]);self.assertNotIn('fake-private-key',json.dumps(states));self.assertIsNone(self.client.profile)

    def test_both_provider_schemas_and_unknown_tool_rejected(self):
        for provider in ('openai','claude'):
            self.client.profile={'provider':provider,'model':'fixture','key':'key'}
            seen=[];done=[]
            def fetch(url,cb,body,profile):
                seen.append(body)
                cb({'status':'completed','output':[{'type':'function_call','call_id':'c','name':'different_tool','arguments':'{}'}]} if provider=='openai' else {'content':[{'type':'tool_use','id':'c','name':'different_tool','input':{}}]})
            self.client._fetch=fetch
            self.client._llm('rank',{}, {'order':{'type':'array','items':{'type':'string'}}},done.append)
            self.assertEqual(done,[None]);self.assertEqual(seen[0]['tool_choice']['name'],'model_advice')

    def test_gemini_discovery_uses_native_endpoint_and_forced_advice(self):
        server=ProviderServer();self.addCleanup(server.close)
        old=protocol.PROVIDERS
        protocol.PROVIDERS={p:(label,server.origin+'/'+p) for p,(label,_) in old.items()}
        protocol.PROVIDERS['gemini']=('Gemini',server.origin+'/models/{model}:generateContent')
        self.addCleanup(lambda:setattr(protocol,'PROVIDERS',old))
        self.client.profile={'provider':'gemini','model':'gemini-fixture','key':'gemini-private-fixture-key'}
        server.add({'candidates':[{'content':{'role':'model','parts':[{
            'functionCall':{'name':'model_advice','args':{'order':['hf:org/model']}}}]},'finishReason':'STOP'}]})
        done=[]
        self.client._llm('rank only',{'request':_KO["text_d46c2a5cc166"]},
                         {'order':{'type':'array','items':{'type':'string'}}},done.append)
        until=time.monotonic()+4
        while not done and time.monotonic()<until:
            self.app.processEvents();time.sleep(.005)
        self.assertEqual(done,[{'order':['hf:org/model']}])
        path,headers,body=server.requests[-1]
        self.assertIn('gemini-fixture:generateContent',path)
        self.assertNotIn('gemini-private-fixture-key',path)
        self.assertEqual(headers['x-goog-api-key'],'gemini-private-fixture-key')
        self.assertNotIn('authorization',headers);self.assertNotIn('anthropic-version',headers)
        self.assertEqual(body['toolConfig']['functionCallingConfig'],
                         {'mode':'ANY','allowedFunctionNames':['model_advice']})
        self.assertIn('rank only',body['systemInstruction']['parts'][0]['text'])
        self.assertNotIn('tool_choice',body);self.assertNotIn('system',body)
        self.assertNotIn('gemini-private-fixture-key',json.dumps(body))

    def test_claude_discovery_transport_forced_advice_and_public_ranking(self):
        server=ProviderServer();self.addCleanup(server.close)
        old=protocol.PROVIDERS
        protocol.PROVIDERS={**old,'claude':('Claude',server.origin+'/v1/messages')}
        self.addCleanup(lambda:setattr(protocol,'PROVIDERS',old))
        secret='not-a-real-key'
        self.assistant.profiles['chat']={'provider':'claude','model':'claude-sonnet-4-6','key':secret}
        server.add(calls('claude',[('model_advice',{'domain_index':-1,'summary':_KO["text_b0c63579321a"],
                    'queries':[{'task':'object-detection','query':'car'}]})]))
        server.add(calls('claude',[('model_advice',{'order':['hf:org/relevant','hf:org/common'],
                                                 'summary':_KO["text_8bfe9868979e"]})]))
        native_fetch=self.client._fetch
        def fetch(url,callback,body=None,profile=None):
            if body is None:
                callback([{'id':'org/common','pipeline_tag':'object-detection','downloads':100},
                          {'id':'org/relevant','pipeline_tag':'object-detection','downloads':1}])
            else:
                native_fetch(url,callback,body,profile)
        self.client._fetch=fetch
        states=[];self.client.stateChanged.connect(states.append)
        done=[];self.client.search(_KO["text_16f003353f02"],{}, {},done.append)
        until=time.monotonic()+4
        while not done and time.monotonic()<until:
            self.app.processEvents();time.sleep(.005)
        self.assertEqual(done,[None]);self.assertFalse(self.client.busy)
        self.assertIsNone(self.client.profile);self.assertTrue(self.client.llm_used)
        self.assertEqual(len(server.requests),2)
        for path,headers,body in server.requests:
            self.assertEqual(path,'/v1/messages');self.assertNotIn(secret,path)
            self.assertEqual(headers['x-api-key'],secret)
            self.assertEqual(headers['anthropic-version'],'2023-06-01')
            self.assertNotIn('authorization',headers);self.assertNotIn('x-goog-api-key',headers)
            self.assertEqual(body['model'],'claude-sonnet-4-6')
            self.assertEqual(body['tool_choice'],{'type':'tool','name':'model_advice'})
            self.assertEqual(body['tools'][0]['name'],'model_advice')
            self.assertFalse(body['tools'][0]['input_schema']['additionalProperties'])
            self.assertIn('Respond using model_advice only',body['system'])
            self.assertNotIn(secret,json.dumps(body))
        public=json.loads(states[-1])
        self.assertEqual([row['id'] for row in public['rows']],['hf:org/relevant','hf:org/common'])
        self.assertTrue(all(row['discovery']['llm_ranked'] for row in public['rows']))
        self.assertTrue(all(row['discovery']['provider']=='claude' for row in public['rows']))
        self.assertTrue(all(row['status']=='needs_registration' for row in public['rows']))
        self.assertNotIn(secret,json.dumps(states));self.assertNotIn(secret,json.dumps(done))

    def test_gemini_discovery_ignores_other_tools_and_blocked_responses(self):
        self.client.profile={'provider':'gemini','model':'gemini-fixture','key':'fixture-key'}
        for value in ({'candidates':[{'content':{'role':'model','parts':[{
                            'functionCall':{'name':'not_model_advice','args':{'order':[]}}}]},'finishReason':'STOP'}]},
                      {'promptFeedback':{'blockReason':'SAFETY'}},
                      {'candidates':[{'content':{'role':'model','parts':[{'text':'not advice'}]},'finishReason':'STOP'}]}):
            with self.subTest(value=value):
                self.client._fetch=lambda url,cb,body,profile:cb(value)
                done=[]
                self.client._llm('rank',{}, {'order':{'type':'array','items':{'type':'string'}}},done.append)
                self.assertEqual(done,[None])

if __name__=='__main__':unittest.main()
