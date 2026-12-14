"""Stop preflight, correlated receipts, and native one-POST recovery without devices."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "search_stop_test.json").read_text(encoding="utf-8")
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
spec=importlib.util.spec_from_file_location('chain',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/chain_control.py')
chain=importlib.util.module_from_spec(spec);spec.loader.exec_module(chain)
mod=chain.local_module('search_stop')

class StopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.state={'search_generation':3,'search':{'query_id':'q1','request':_KO["text_02cb09e20c94"],'status':'running'}}
        self.device={'job':{'running':False},'edge':'synthetic-device'}
        self.data={'action':'stop_search','expected_generation':3}
        self.command={**mod.plan(self.data,self.state,self.device)['command'],'command_id':'a'*32,'action':'stop_search'}
        self.done={'command_id':'a'*32,'state':'stopped','command_tracked':True,'ok':True,'generation':4,'stopped_query_id':'q1','runners_left':[]}
    def test_stop_needs_no_manifest_or_model_sync(self):
        self.assertEqual(mod.plan(self.data,self.state,self.device)['command']['expected_generation'],3)
        self.state['search']['status']='deploying'
        self.assertEqual(mod.plan(self.data,self.state,self.device)['action'],'stop_search')
    def test_missing_or_changed_generation_search_and_jobs_reject(self):
        for value in (None,True,-1,'3',4):
            with self.subTest(value=value),self.assertRaises(ValueError):mod.plan(self.data,{**self.state,'search_generation':value},self.device)
        for status in ('stopped','ended','unknown'):
            with self.subTest(status=status),self.assertRaises(ValueError):mod.plan(self.data,{**self.state,'search':{**self.state['search'],'status':status}},self.device)
        with self.assertRaises(ValueError):mod.plan(self.data,self.state,{'job':{'running':True}})
    def test_confirmation_detects_changed_query_even_at_same_generation(self):
        intent=mod.plan(self.data,self.state,self.device)['intent']
        self.state['search']['query_id']='different'
        with self.assertRaises(ValueError):mod.plan(intent,self.state,self.device)
    def test_both_real_response_shapes_and_failed_stop(self):
        self.assertEqual(mod.response(200,self.done,True,self.command)['outcome'],'stopped')
        receipt={k:v for k,v in self.done.items() if k not in ('ok','command_tracked')}
        receipt.update(state='done',kind='search_stop',known=True,saved=True)
        self.assertEqual(mod.response(200,receipt,True,self.command,True)['outcome'],'stopped')
        self.assertEqual(mod.response(200,{**self.done,'state':'failed','ok':False,'runners_left':['123']},True,self.command)['outcome'],'stop_failed')
        receipt.update(state='failed',saved=False,error=_KO["text_dc317b9e4e41"])
        self.assertIn('123',mod.response(200,receipt,True,self.command,True)['message'])
    def test_wrong_id_generation_untracked_and_remaining_runners_never_succeed(self):
        for changes in ({'command_id':'b'*32},{'generation':5},{'stopped_query_id':'other'}, {'command_tracked':False},{'runners_left':['123']}):
            self.assertTrue(mod.response(200,{**self.done,**changes},True,self.command)['unresolved'])
        self.assertTrue(mod.response(404,{'known':False},False,self.command,True)['unresolved'])
    def test_rejection_is_terminal_without_claiming_stop(self):
        response={'command_id':'a'*32,'state':'rejected','saved':False,'error':_KO["text_e2355696c47c"]}
        self.assertEqual(mod.response(409,response,False,self.command)['outcome'],'rejected')
    def test_native_submit_rechecks_then_writes_once_and_reopens_get_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            reader=SimpleNamespace(origin='http://127.0.0.1:12345',running=True,refresh=Mock())
            path=Path(tmp)/'pending.json';calls=[]
            c=chain.ChainClient(reader,path,allow_edit=False,allow_stop=True);self.addCleanup(c.close)
            def request(method,url,body,callback):
                calls.append((method,url,body))
                if method=='GET' and url in ('/api/state','/api/device'):
                    callback(200,copy.deepcopy(self.state if url=='/api/state' else self.device),True)
                elif method=='POST':callback(502,{},False)
            c._request=request;c.prepare(json.dumps(self.data));token=c.review['token']
            c.submit(token);c.submit(token)
            self.assertEqual([p for m,p,b in calls if m=='POST'],['/api/search/stop'])
            self.assertEqual(set(next(b for m,p,b in calls if m=='POST')),{'command_id','expected_generation'})
            self.assertTrue(path.exists());self.assertTrue(c.unresolved);c.close()
            recovered=chain.ChainClient(reader,path,allow_edit=False);self.addCleanup(recovered.close)
            reads=[];recovered._request=lambda *args:reads.append(args);recovered.refresh()
            self.assertEqual(reads[0][0],'GET');self.assertIn('/command/',reads[0][1])
            receipt={**self.done,'command_id':recovered.command['command_id'],'state':'done','kind':'search_stop','known':True,'saved':True};receipt.pop('ok')
            reads[0][3](200,receipt,True)
            self.assertEqual(recovered.state['outcome'],'stopped');self.assertFalse(path.exists())
    def test_stop_permission_and_native_pre_submit_race(self):
        with tempfile.TemporaryDirectory() as tmp:
            reader=SimpleNamespace(origin='http://127.0.0.1:12345',running=True,refresh=Mock())
            c=chain.ChainClient(reader,Path(tmp)/'p.json',allow_edit=False);self.addCleanup(c.close)
            c._request=Mock();c.prepare(json.dumps(self.data));c._request.assert_not_called()
            c.allow_stop=True
            def get(method,path,body,cb):
                self.assertEqual(method,'GET');cb(200,self.state if path=='/api/state' else self.device,True)
            c._request=get;c.prepare(json.dumps(self.data));token=c.review['token'];self.state['search_generation']=4;c.submit(token)
            self.assertEqual(c.state['outcome'],'rejected');self.assertFalse(c.journal_path.exists())

if __name__=='__main__':unittest.main()
