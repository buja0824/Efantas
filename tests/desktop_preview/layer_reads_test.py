"""Optional graph reads: request identity, escaping, cancellation and old servers."""
import importlib.util
import json
from pathlib import Path
import unittest
from PySide6.QtCore import QCoreApplication

spec=importlib.util.spec_from_file_location('read_api',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/read_api.py')
api=importlib.util.module_from_spec(spec);spec.loader.exec_module(api)

class Reply:
    def __init__(self):self.aborted=False
    def abort(self):self.aborted=True

class GraphReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.client=api.ReadApiClient('http://127.0.0.1:8792');self.client.running=True
        self.calls=[];self.messages=[]
        def get(path,finished=None,**kwargs):
            reply=Reply();self.calls.append((path,finished,reply));return reply
        self.client._get=get;self.client.layerEvidenceReady.connect(lambda raw:self.messages.append(json.loads(raw)))
    def tearDown(self):self.client.stop()
    def respond(self,path,value,status=200):
        next(fn for p,fn,r in reversed(self.calls) if p==path)(status==200,json.dumps(value).encode(),status)
    def test_current_run_identity_and_arbitrary_path_rejected(self):
        self.client.watchLayers(True)
        self.respond('/api/runs',{'runs':[], 'current':'../../private'})
        self.assertEqual(self.messages[-1]['status'],'invalid')
        self.assertEqual([p for p,_,_ in self.calls],['/api/monitor','/api/llm/capabilities','/api/runs'])
        self.client._read_layers();self.respond('/api/runs',{'runs':[], 'current':'run-1'})
        self.respond('/api/runs/run-1',{'run_id':'other'})
        self.assertEqual(self.messages[-1]['status'],'invalid')
    def test_inspection_encodes_card_and_discards_late_previous_card(self):
        self.client.watchLayers(True);self.client.inspectLayer('hf:a/b?x=1')
        old=self.calls[-1];self.assertEqual(old[0],'/api/models/io?card_id=hf%3Aa%2Fb%3Fx%3D1')
        self.client.inspectLayer('hf:new/model');self.assertTrue(old[2].aborted)
        old[1](True,json.dumps({'card_id':'hf:a/b?x=1'}).encode(),200)
        self.assertFalse(any(m['name']=='io' for m in self.messages))
        self.respond('/api/models/io?card_id=hf%3Anew%2Fmodel',{'card_id':'hf:new/model'})
        self.assertEqual(self.messages[-1]['cardId'],'hf:new/model')
    def test_hidden_epoch_discards_responses_and_no_new_reads(self):
        self.client.watchLayers(True);old=self.calls[-1];self.client.watchLayers(False)
        old[1](True,b'{"current": "run-1"}',200)
        n=len(self.calls);self.client._read_layers();self.assertEqual(len(self.calls),n)
        self.assertEqual(self.messages,[]);self.assertTrue(old[2].aborted)
    def test_unsupported_is_optional_and_empty_current_clears_run(self):
        self.client.watchLayers(True);self.respond('/api/llm/capabilities',{},404)
        self.assertEqual(self.messages[-1]['status'],'unsupported')
        self.respond('/api/runs',{'runs':[], 'current':None})
        self.assertEqual(self.messages[-1]['status'],'empty')
    def test_missing_current_is_not_an_explicit_empty_run(self):
        self.client.watchLayers(True);self.respond('/api/runs',{})
        self.assertEqual(self.messages[-1]['status'],'invalid')

if __name__=='__main__':unittest.main()
