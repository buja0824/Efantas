"""Guarded app commands, explicit options and native token routing, no model calls."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "search_insights_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget, QMessageBox
ROOT=Path(__file__).resolve().parents[2]/'deploy/desktop_preview'
def load(n):
 s=importlib.util.spec_from_file_location('insights_'+n,ROOT/(n+'.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
native=load('search_insights');options=load('search_request');llm=load('server_llm')
class Reader(QObject):
 snapshotReady=Signal(str);connectionChanged=Signal(str)
 def __init__(self):super().__init__();self.origin='http://127.0.0.1:9876';self.running=True;self.transport_available=True
 def refresh(self):pass
class InsightsTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def setUp(self):
  self.parent=QWidget();self.parent.connection_blocker=lambda:'';self.reader=Reader();self.client=native.SearchInsights(self.reader,self.parent,allow_search=True,allow_configuration=True);self.addCleanup(self.client.close);self.addCleanup(self.parent.close)
  self.state={'search_generation':7,'search':{'generation':6,'status':'running'}};self.cal={'generation':6,'calibration':{'status':'proposed','changes':['test']}};self.calls=[];self.post=(True,200,{'ok':True});self.device={'job':{'running':False}};self.hold=False;self.held=None
  def request(method,path,body,done):
   self.calls.append((method,path,body))
   if method=='POST':done(*self.post)
   elif path=='/api/state':done(True,200,copy.deepcopy(self.state))
   elif path=='/api/device':done(True,200,self.device)
   elif path==native.READS['calibration']:
    if self.hold:self.held=done
    else:done(True,200,copy.deepcopy(self.cal))
   else:done(True,200,{'generation':6,'summaries':[]})
  self.client.request=request;self.reader.snapshotReady.emit(json.dumps({'state':self.state}));self.reader.connectionChanged.emit('{"status":"ready"}');self.client.values['calibration']={'status':'ready','value':copy.deepcopy(self.cal)}
 def posts(self):return [r for r in self.calls if r[0]=='POST']
 def test_active_generation_is_not_mutation_counter(self):
  self.assertEqual(self.client.generation,6);self.client.command('summary');self.assertEqual(self.posts(),[('POST','/api/search/summary',{})])
 def test_apply_rechecks_state_device_and_proposal_before_one_post(self):
  with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):self.client.command('apply')
  self.assertEqual([p for _,p,_ in self.calls],['/api/state','/api/device',native.READS['calibration'],native.READS['calibration']]);self.assertEqual(self.posts()[0][2],{'action':'apply'})
 def test_stale_proposal_does_not_write(self):
  self.cal['calibration']['changes']=['other'];self.client.command('off');self.assertFalse(self.posts());self.assertIn(_KO["text_80ab834dc109"],self.client.message)
 def test_generation_device_job_permissions_and_staleness_block(self):
  for mode in ('generation','job','permission','stale'):
   with self.subTest(mode=mode):
    self.calls=[];self.state['search']['generation']=99 if mode=='generation' else 6;self.device['job']['running']=mode=='job';self.client.allow_configuration=mode!='permission';self.client.received=0 if mode=='stale' else time.monotonic();self.client.command('off');self.assertFalse(self.posts())
 def test_lost_response_never_reposts(self):
  self.post=(False,None,None);self.client.command('summary');self.assertTrue(self.client.unresolved);self.client.command('summary');self.assertEqual(len(self.posts()),1);self.client.acknowledgeUnknown();self.assertFalse(self.client.unresolved);self.assertEqual(len(self.posts()),1)
 def test_off_and_apply_are_only_proposal_actions(self):
  self.client.values['calibration']['value']['calibration']['status']='judging'
  for a in ('run','apply','off','revert'):self.client.command(a)
  self.assertEqual(self.calls,[])
 def test_old_generation_response_is_discarded(self):
  self.hold=True;self.client.route='progress';self.client.refresh();self.reader.snapshotReady.emit(json.dumps({'state':{'search':{'generation':8,'status':'running'}}}));self.held(True,200,self.cal);self.assertIsNone(self.client.values['calibration']['value'])
 def test_summary_no_new_events_is_not_success(self):
  self.post=(True,200,{'ok':False,'why':_KO["text_ec7dc87ba7d4"]});self.client.command('summary');self.assertIn(_KO["text_ec7dc87ba7d4"],self.client.message);self.assertFalse(self.client.unresolved)
class OptionTest(unittest.TestCase):
 def test_boundaries_and_zero_preserved(self):
  v={'report_max_per_hour':0,'summary_every_min':0,'calibrate':'off','exclude_self_body':None};self.assertEqual(options.search_options(v,True),v)
  for k,v in [('report_max_per_hour',1.2),('report_max_per_hour',True),('summary_every_min',241),('exclude_self_body',0),('calibrate','bad'),('summary_every_min',float('nan'))]:
   with self.subTest(k=k,v=v),self.assertRaises(ValueError):options.search_options({k:v})
 def test_minutes_are_normalized_before_json_receipt_comparison(self):
  self.assertEqual(options.canonical(options.search_options({'summary_every_min':15})),options.canonical({'summary_every_min':15.0}))
 def test_context_round_trip_preserves_receipt_options(self):
  extra={'report_max_per_hour':0,'summary_every_min':10,'calibrate':'propose','exclude_self_body':.1}
  ctx={'request':'test','domain':'test','domain_version':'1','options':{'source':'cam=0','max_persons':5,'conf_a':None,'min_person_h':None,'max_fps':None,'idle_fps':None,**extra}}
  body=options.context_body(ctx);self.assertEqual({k:body[k] for k in extra},extra)
class RoutingTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_token_stays_native_and_revision_race_blocks(self):
  parent=QWidget();parent.connection_profile={'method':'local'};parent.connection_blocker=lambda:''
  assistant=SimpleNamespace(origin='http://127.0.0.1:9876',parent=lambda:parent);changes=[];d=llm.RoutingDialog(assistant,None,lambda:changes.append(True));self.addCleanup(d.shutdown);self.addCleanup(parent.close)
  calls=[];revision=['r1'];tokens=[]
  def req(method,path,body,token,done):
   calls.append((method,path,body,token));value={'auth':{'header':'X-Efantas-Token','token_file':'/tmp/admin.token'}} if path.endswith('credentials') else {'routing':{'report':{'configured':'base','model':'fixture','source':'default'},'summary':{'configured':'env-model','model':'env-model','source':'env LLM_MODEL_SUMMARY'}},'purposes':{'report':_KO["text_162d0cd6a04a"],'summary':_KO["text_e62176be2802"]},'revision':revision[0],'ok':True};done(True,200,value)
  d.request=req;d.token=lambda callback:(tokens.append(True),callback('test-token'));d.discover();self.assertTrue(d.fields['summary'].isReadOnly());d.fields['report'].setText('new-model');d.consent.setChecked(True);revision[0]='changed';d.save();self.assertFalse(tokens);self.assertFalse(changes)
  revision[0]='r1';d.save();self.assertEqual(calls[-1][0],'PUT');self.assertEqual(calls[-1][2],{'report':'new-model'});self.assertEqual(calls[-1][3],'test-token');self.assertEqual(changes,[True]);self.assertNotIn('test-token',d.result.text())
if __name__=='__main__':unittest.main()
