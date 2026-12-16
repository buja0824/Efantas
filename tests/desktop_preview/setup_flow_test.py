"""Onboarding discovery/target validation and inline sources; no device commands."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "setup_flow_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import time
from PySide6.QtTest import QTest
from unittest.mock import patch
from PySide6.QtCore import QObject, Signal, QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
ROOT=Path(__file__).resolve().parents[2]
def load(name):
 s=importlib.util.spec_from_file_location(name,ROOT/'deploy/desktop_preview'/f'{name}.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
setup=load('setup_flow');picker=load('source_picker');help_module=load('connection_help')
def signatures(o):
 # the methods of a published object's meta-object: wiring a plain method after the page has subscribed adds one, and the page then stops getting its signals (bridge_slot_signature_test)
 meta=o.metaObject();return [meta.method(i).methodSignature().data().decode() for i in range(meta.methodCount())]
class Probe(QObject):
 finished=Signal(bool,str,dict)
 instances=[]
 def __init__(self,parent=None):super().__init__(parent);self.instances.append(self)
 def start(self,origin):self.origin=origin
 def cancel(self):pass
class SetupTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def setUp(self):
  self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);Probe.instances=[]
  self.flow=setup.SetupFlow(Path(self.tmp.name));self.flow.transport=SimpleNamespace(HealthProbe=Probe)
  self.flow.installation=SimpleNamespace(local_candidates=lambda:[{'origin':'http://127.0.0.1:18000','name':_KO["text_fe0c66b12751"]}],receipts=lambda:[])
 def tearDown(self):
  self.flow.close();self.flow.deleteLater()
  QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
  self.app.processEvents()

 def reply(self,host='local',mode='edge'):
  for probe in list(Probe.instances):
   probe.finished.emit(probe.origin.endswith(':18000'),'ok',{'mode':mode,'device':{'host':host}})
 def test_target_selection_excludes_other_runtime_and_sample(self):
  self.flow.discover('remote');self.reply('local');self.assertFalse(self.flow.rows)
  self.flow.discover('remote');self.reply('edge-user@box');self.assertEqual(len(self.flow.rows),1)
  self.flow.discover('local');self.reply('local','sample');self.assertFalse(self.flow.rows)
 def test_forwarded_remote_local_runtime_is_not_mistaken_for_this_pc(self):
  self.flow.profiles.ProfileStore(self.flow.directory).save({'method':'forwarded','origin':'http://127.0.0.1:18000'})
  self.flow.discover('local');self.reply('local');self.assertFalse(self.flow.rows)
  self.flow.discover('remote');self.reply('local');self.assertEqual(len(self.flow.rows),1)
  self.assertEqual(self.flow.rows[0]['profile']['method'],'forwarded')

 def test_late_reply_cannot_restore_previous_device_list(self):
  self.flow.discover('local');old=list(Probe.instances);self.flow.discover('remote')
  for p in old:p.finished.emit(True,'',{'mode':'edge','device':{'host':'local'}})
  self.assertFalse(self.flow.rows);self.assertEqual(self.flow.target,'remote')
 def test_connect_rechecks_target_before_saving_and_enabling_features(self):
  self.flow.discover('remote');self.reply('user@box');options=[];self.flow.connectRequested.connect(options.append)
  self.flow.connectDevice('http://127.0.0.1:18000')
  Probe.instances[-1].finished.emit(True,'',{'mode':'edge','device':{'host':'local'}})
  self.assertFalse(options);self.assertFalse((Path(self.tmp.name)/'connections.json').exists())
  self.flow.discover('remote');self.reply('user@box');self.flow.connectDevice('http://127.0.0.1:18000')
  Probe.instances[-1].finished.emit(True,'',{'mode':'edge','device':{'host':'user@box'}})
  self.assertTrue(options[0]['setup_route']);self.assertTrue(options[0]['allow_search']);self.assertNotIn('allow_server_tools',options[0])
  self.assertEqual(json.loads((Path(self.tmp.name)/'connections.json').read_text())['selected'],'http://127.0.0.1:18000')
 def test_single_discovered_device_connects_only_after_explicit_begin(self):
  self.flow.discover('local');self.reply();self.app.processEvents();self.assertEqual(self.flow.phase,'ready')
  self.flow.begin('local');self.reply();self.app.processEvents();self.assertEqual(self.flow.phase,'connecting')
 def test_unverified_lan_card_never_enters_existing_auto_connect_path(self):
  self.flow.lan_found([{'id':'candidate','supported':True}], 'found')
  self.flow.connectDevice('candidate');self.assertEqual(self.flow.phase,'idle')
  self.assertIsNone(self.flow.process)
 def test_lan_results_are_not_page_calls(self):
  # As meta-object methods the page could report a forged SSH check or crash the app with a wrong argument type.
  names={signature.split('(')[0] for signature in signatures(self.flow)}
  self.assertFalse(names&{'lan_found','lan_verified','read_progress','prepared','process_error'})
  self.flow.lan_client.found.emit([{'id':'candidate','supported':True}],'found')
  self.assertEqual([row['id'] for row in self.flow.lan['rows']],['candidate'])
 def test_closing_cuts_a_running_installer_off_the_flow(self):
  root=Path(self.tmp.name);script=root/'install_manager.py'
  self.flow.available_install=lambda:{'root':str(root),'servers':{}}
  script.write_text('import json,time\nprint(json.dumps({"step":1,"message":"working"}),flush=True)\ntime.sleep(30)\n')
  self.flow.prepare('local','')
  deadline=time.monotonic()+5
  while self.flow.message!='working' and time.monotonic()<deadline:QTest.qWait(20)
  self.assertEqual(self.flow.message,'working')
  calls=[];self.flow.read_progress=lambda:calls.append('read');self.flow.prepared=lambda code,*_:calls.append(code)
  self.flow.close();QTest.qWait(50)
  self.assertEqual(calls,[],'the stopped installer reports nothing to a closed flow')
  self.assertIsNone(self.flow.process)
 def test_prepared_remote_only_reuses_the_selected_device(self):
  self.flow.auto_connect=True;self.flow.expected_remote='tester@chosen'
  self.flow.discover('remote');self.reply('tester@different');self.app.processEvents()
  self.assertEqual(self.flow.phase,'ready')
  self.flow.discover('remote');self.reply('tester@chosen');self.app.processEvents()
  self.assertEqual(self.flow.phase,'connecting')
 def test_discovery_cancellation_does_not_keep_old_lan_candidates(self):
  self.flow.lan_found([{'id':'candidate','supported':True}], 'found')
  self.flow.discover('local');self.assertFalse(self.flow.lan['rows'])
 def test_no_installation_never_starts_installer(self):
  self.flow.prepare('remote','user@host');self.assertIsNone(self.flow.process);self.assertIn(_KO["text_22e72acce78c"],self.flow.message)
 def test_real_setup_process_reports_failure_then_can_retry(self):
  root=Path(self.tmp.name);script=root/'install_manager.py'
  self.flow.available_install=lambda:{'root':str(root),'servers':{}}
  script.write_text('import json,sys\nprint(json.dumps({"step":2,"message":"preparing"}),flush=True)\nprint(json.dumps({"step":0,"error":True,"message":"fixture dependency missing"}),flush=True)\nsys.exit(1)\n')
  def wait():
   deadline=time.monotonic()+5
   while self.flow.process is not None and time.monotonic()<deadline:QTest.qWait(20)
   self.assertIsNone(self.flow.process)
  before=signatures(self.flow)
  self.flow.prepare('local','');wait()
  self.assertEqual(self.flow.phase,'error');self.assertIn('fixture dependency missing',self.flow.message)
  self.assertEqual(signatures(self.flow),before,'the installer run adds no method, so the connections page keeps getting its state')
  script.write_text('import json\nprint(json.dumps({"step":4,"message":"ready"}),flush=True)\n')
  self.flow.prepare('local','');wait()
  self.assertEqual(self.flow.phase,'scanning');self.reply();self.app.processEvents()
  self.assertEqual(self.flow.phase,'connecting')

 def test_setup_progress_follows_the_app_language_without_rewriting_the_marker(self):
  root=Path(self.tmp.name);script=root/'install_manager.py'
  self.flow.available_install=lambda:{'root':str(root),'servers':{}}
  script.write_text('import json,os,sys\nprint(json.dumps({"step":0,"error":True,"message":"lang=%s args=%s"%(os.environ.get("EFANTAS_INSTALLER_LANGUAGE"),"|".join(sys.argv[1:]))}),flush=True)\nsys.exit(1)\n')
  self.addCleanup(self.flow._locale.set_language,'ko')
  for language in ('en','ko'):
   self.flow._locale.set_language(language)
   self.flow.prepare('local','')
   deadline=time.monotonic()+5
   while self.flow.process is not None and time.monotonic()<deadline:QTest.qWait(20)
   self.assertIsNone(self.flow.process)
   self.assertIn('lang='+language+' ',self.flow.message)
   self.assertNotIn('--language',self.flow.message)
 def test_inline_catalog_error_never_invents_a_camera_from_raw_nodes(self):
  replies={}
  api=SimpleNamespace(identity='fixture',running=True,transport_available=True,origin='http://127.0.0.1:1',_get=lambda path,cb,**_:replies.setdefault(path,cb))
  c=picker.SourceClient(api,Path(self.tmp.name)/'source.json',help_module,None);c.capture_allowed=lambda rt:False
  # Replace reply handles with harmless abort objects before close.
  try:
   c.loadInline()
   for path,cb in replies.items():
    body={'inputs':[],'error':'JSONDecodeError'} if 'inputs' in path else {'runtime':{'host':'box','cameras':['/dev/video0']}}
    cb(True,json.dumps(body).encode(),200)
   self.assertFalse(c.inline_rows);self.assertEqual(c.inline_phase,'error');self.assertFalse(c.busy)
   c.selectInline('0');self.assertIsNone(c.selection)
  finally:c.replies=[];c.close()
class Window(QObject):
 """The app window as the setup flow sees it: its own connection for the permission fix, and no blocker."""
 def __init__(self,profile):super().__init__();self.profile=profile;self.blocker=''
 def permission_reconnect_profile(self):return self.profile
 def connection_blocker(self):return self.blocker
class ReconnectTest(unittest.TestCase):
 """Device connection's fix for a missing analysis permission connects again to the window's own server only."""
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def setUp(self):
  self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);Probe.instances=[]
  self.window=Window({'name':'Current server','method':'local','device':'other','wording':'simple','origin':'http://127.0.0.1:8795'})
  self.flow=setup.SetupFlow(Path(self.tmp.name),self.window);self.flow.transport=SimpleNamespace(HealthProbe=Probe)
  self.flow.installation=SimpleNamespace(local_candidates=lambda:[{'origin':'http://127.0.0.1:18000','name':'fixture'}],receipts=lambda:[])
  self.options=[];self.flow.connectRequested.connect(self.options.append)
  self.states=[];self.flow.stateChanged.connect(lambda raw:self.states.append(json.loads(raw)))
 def tearDown(self):
  self.flow.close();self.flow.deleteLater();self.window.deleteLater()
  QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
  self.app.processEvents()
 def answer(self,host='local',mode='edge',ok=True):
  Probe.instances[-1].finished.emit(ok,'ok',{'mode':mode,'device':{'host':host}})
 def saved(self):return json.loads((Path(self.tmp.name)/'connections.json').read_text())
 def test_the_page_learns_whether_this_connection_can_be_reconnected_here(self):
  self.flow.refresh();self.assertIs(self.states[-1]['reconnect_available'],True)
  self.window.profile=None;self.flow.refresh();self.assertIs(self.states[-1]['reconnect_available'],False)
 def test_only_the_current_address_is_checked_even_with_another_saved_choice(self):
  # Another server on this PC is the saved choice, and the current one is on a port discovery never tries.
  self.flow.profiles.ProfileStore(self.flow.directory).save({'name':'Other','method':'local','origin':'http://127.0.0.1:8792'})
  self.flow.reconnectCurrent()
  self.assertEqual([probe.origin for probe in Probe.instances],['http://127.0.0.1:8795'])
  self.assertEqual(self.flow.phase,'connecting');self.assertFalse(self.flow.rows)
  self.answer('local')
  self.assertEqual(len(self.options),1);option=self.options[0]
  self.assertEqual(option['api_url'],'http://127.0.0.1:8795')
  self.assertTrue(all(option[key] for key in ('allow_search','allow_registration','allow_configuration','allow_model_deploy','allow_stop','allow_feedback','setup_route')))
  self.assertNotIn('allow_server_tools',option)
  profile=option['connection_profile']
  self.assertEqual([profile[key] for key in ('origin','method','work_target','usage','device','name')],['http://127.0.0.1:8795','local','local','run','desktop','Current server'])
  self.assertEqual(self.saved()['selected'],'http://127.0.0.1:8795')
 def test_a_server_on_this_pc_that_analyzes_elsewhere_keeps_its_address(self):
  self.flow.reconnectCurrent();self.answer('jetson-01')
  profile=self.options[0]['connection_profile']
  self.assertEqual([profile[key] for key in ('origin','work_target','device')],['http://127.0.0.1:8795','remote','embedded'])
 def test_no_answer_or_a_practice_server_connects_nothing(self):
  for kwargs in ({'ok':False},{'mode':'sample'},{'host':''}):
   self.flow.phase='idle';self.flow.reconnectCurrent();self.answer(**kwargs)
   self.assertEqual(self.options,[],kwargs);self.assertEqual(self.flow.phase,'error')
   self.assertEqual(self.flow._message_key,'connection.native.setup.connection_changed')
  self.assertFalse((Path(self.tmp.name)/'connections.json').exists())
 def test_a_connection_the_window_does_not_offer_is_left_alone(self):
  self.window.profile=None;self.flow.reconnectCurrent()
  self.assertEqual(Probe.instances,[]);self.assertEqual(self.flow.phase,'error')
  self.assertEqual(self.flow._message_key,'connection.native.setup.reconnect_unavailable')
 def test_busy_or_blocked_windows_and_late_answers_change_nothing(self):
  for phase in ('scanning','connecting','installing'):
   self.flow.phase=phase;self.flow.reconnectCurrent();self.assertEqual(Probe.instances,[],phase)
  self.flow.phase='idle';self.window.blocker='Synthetic work';self.flow.reconnectCurrent()
  self.assertEqual(Probe.instances,[]);self.assertEqual(self.flow.message,'Synthetic work')
  self.window.blocker='';self.flow.phase='idle';self.flow.reconnectCurrent();late=Probe.instances[-1]
  self.flow.phase='idle';self.flow.discover('local')
  late.finished.emit(True,'ok',{'mode':'edge','device':{'host':'local'}})
  self.assertEqual(self.options,[],'an answer from before the next action is ignored')
 def test_the_page_can_call_it_and_nothing_else_was_published(self):
  names={signature.split('(')[0] for signature in signatures(self.flow)}
  self.assertIn('reconnectCurrent',names)
  self.assertFalse(names&{'current_connection','_request'})
if __name__=='__main__':unittest.main()
