"""Native stop, close, minimize and restore use one command owner and receipt."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "lifecycle_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

ROOT=Path(__file__).resolve().parents[2]/'deploy/desktop_preview'
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/(name+'.py'))
    obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj

class Reader(QObject):
    snapshotReady=Signal(str);connectionChanged=Signal(str)
    origin=identity='http://fixture.invalid';running=True
    def refresh(self): pass

class Window(QWidget):
    def __init__(self):
        super().__init__();self.exits=0;self.exit_approved=False
    def connection_blocker(self): return ''
    def closeEvent(self,event): self.exits+=1;event.accept()

def signatures(o):
    # the methods of a published object's meta-object: wiring a plain method after the page has subscribed adds one, and the page then stops getting its signals (bridge_slot_signature_test)
    meta=o.metaObject();return [meta.method(i).methodSignature().data().decode() for i in range(meta.methodCount())]


class LifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.win=Window();self.reader=Reader()
        self.chain=module('chain_control').ChainClient(self.reader,Path(self.tmp.name)/'commands.json',allow_stop=True)
        self.win.api_client=self.reader;self.win.chain_client=self.chain
        self.win.promotion_client=self.win.registration_client=self.win.control_client=self.win.prompt_flow=None
        self.life=module('lifecycle').LifecycleClient(self.win)
        self.state={'search_generation':2,'search':{'status':'running','query_id':'q1','request':_KO["text_fb5c87aed6ff"]}}
        self.posts=[];self.stop_mode='ok';self.receipt=None
        self.chain._request=self.request
        self.addCleanup(self.cleanup)
        self.observe()
    def cleanup(self):
        self.life.close();self.chain.close();self.win.close();self.app.processEvents()
    def observe(self):
        self.reader.connectionChanged.emit(json.dumps({'status':'ready'}))
        self.reader.snapshotReady.emit(json.dumps({'state':self.state}))
    def request(self,method,path,body,cb):
        if method=='GET':
            cb(200,self.state if path=='/api/state' else {'job':{'running':False}} if path=='/api/device' else self.receipt or {},True);return
        self.posts.append((path,body))
        cid=body['command_id']
        self.receipt={'command_id':cid,'known':True,'kind':'search_stop','state':'done','saved':True,'generation':3,'stopped_query_id':'q1','runners_left':[]}
        if self.stop_mode=='unknown':cb(None,None,False)
        elif self.stop_mode=='fail':cb(200,{'command_id':cid,'command_tracked':True,'state':'failed','ok':False,'error':'runner still alive'},True)
        else:cb(200,{'command_id':cid,'command_tracked':True,'state':'stopped','ok':True,'generation':3,'stopped_query_id':'q1','runners_left':[]},True)
    def test_minimize_restore_keeps_clients_and_sends_nothing(self):
        self.win.show();self.life.requestExit();self.life.minimize();self.app.processEvents()
        self.assertTrue(self.win.isMinimized());self.assertFalse(self.life.closed);self.assertEqual(self.win.exits,0)
        self.win.showNormal();self.app.processEvents();self.assertEqual(self.posts,[]);self.assertTrue(self.reader.running)
    def test_stop_and_exit_only_after_confirmed_receipt(self):
        self.life.requestExit();self.life._stop(True);self.app.processEvents()
        self.assertEqual(len(self.posts),1);self.assertEqual(self.win.exits,1);self.assertTrue(self.win.exit_approved)
    def test_unknown_stop_does_not_exit_or_reissue(self):
        self.stop_mode='unknown';self.life.requestExit();self.life._stop(True);self.life._stop(True)
        self.app.processEvents();self.assertEqual(self.win.exits,0);self.assertTrue(self.chain.unresolved)
        self.chain.refresh();self.app.processEvents();self.assertEqual(self.win.exits,1);self.assertEqual(len(self.posts),1)
    def test_failed_stop_stays_open(self):
        self.stop_mode='fail';self.life.requestExit();self.life._stop(True);self.app.processEvents()
        self.assertEqual(self.win.exits,0);self.assertIn(_KO["text_2743911f83e1"],self.life.message);self.assertFalse(self.life.busy)
    def test_other_query_during_confirmation_is_not_stopped(self):
        self.life.requestExit();self.state['search_generation']=3;self.state['search']['query_id']='q2';self.observe()
        self.life._stop(True);self.assertEqual(self.posts,[]);self.assertFalse(self.life.stop_button.isEnabled())
    def test_other_query_in_native_preflight_is_not_stopped(self):
        self.life.requestExit();self.state={**self.state,'search_generation':3}
        self.life._stop(True);self.assertEqual(self.posts,[]);self.assertFalse(self.life.busy)
    def test_back_while_receipt_pending_cancels_exit_intent(self):
        before=signatures(self.life)
        self.stop_mode='unknown';self.life.requestExit();self.life._stop(True);self.life.dialog.reject()
        self.chain.refresh();self.app.processEvents();self.assertEqual(self.win.exits,0)
        self.assertEqual(signatures(self.life),before,'the exit dialog adds no method, so the status bar keeps updating after Go back')
    def test_stale_connection_readonly_and_pending_disable_stop(self):
        for change in [lambda:setattr(self.life,'received',time.monotonic()-100),lambda:setattr(self.chain,'allow_stop',False),lambda:setattr(self.chain,'unresolved',True)]:
            change();self.assertFalse(self.life.snapshot()['can_stop'])
            self.chain.allow_stop=True;self.chain.unresolved=False;self.observe()
    def test_idle_close_without_prompt(self):
        self.state['search']['status']='stopped';self.observe();self.life.requestExit()
        self.assertIsNone(self.life.dialog);self.assertEqual(self.win.exits,1)
    def test_cancel_preparation_can_exit_without_stopping_other_services(self):
        self.state['search']['status']='stopped';self.observe()
        flow=SimpleNamespace(active=True,loading=False,state={'phase':'working'})
        def cancel():flow.active=False;flow.state={'phase':'cancelled'}
        flow.cancel=cancel;self.win.prompt_flow=flow
        self.life.requestExit();self.life.cancelPreparation(True);self.app.processEvents()
        self.assertFalse(flow.active);self.assertEqual(self.win.exits,1);self.assertEqual(self.posts,[])

class PhotoClient(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.cancels = 0
        self.refreshes = 0
        self.value = {'server_instance_id': 'photo-server', 'can_write': True, 'busy': False,
                      'pending_command': None, 'run': {'run_id': 'photo-run', 'state': 'running'}}

    def getState(self):
        return json.dumps(self.value)

    def publish(self):
        self.stateChanged.emit(self.getState())

    def cancelRun(self):
        self.cancels += 1
        self.value['run']['state'] = 'cancelling'
        self.publish()

    def refresh(self):
        self.refreshes += 1


class PhotoLifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = Window()
        self.win.api_client = self.win.chain_client = self.win.prompt_flow = None
        self.win.promotion_client = self.win.registration_client = self.win.control_client = None
        self.photo = self.win.photo_tasks = PhotoClient()
        self.life = module('lifecycle').LifecycleClient(self.win)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.life.close()
        self.win.close()
        self.app.processEvents()

    def test_capture_exit_targets_only_confirmed_session_and_keeps_run_separate(self):
        self.photo.value.update(run=None, session={'session_id': 'capture-1', 'state': 'active'})
        stopped = []
        self.photo.stopSession = lambda: stopped.append(self.photo.value['session']['session_id'])
        self.life.requestExit()
        self.assertFalse(self.life.photo_stop.isEnabled())
        self.assertTrue(self.life.photo_session_stop.isEnabled())
        self.life._stop_capture_for_exit()
        self.assertEqual(stopped, ['capture-1'])
        self.assertEqual(self.photo.cancels, 0)
        self.assertEqual(self.win.exits, 0)
        self.photo.value['session']['session_id'] = 'capture-2'
        self.photo.publish()
        self.life._stop_capture_for_exit()
        self.assertEqual(stopped, ['capture-1'])
        self.assertFalse(self.life.photo_session_stop.isEnabled())

    def test_quick_answer_exit_explains_external_job_cannot_be_cancelled(self):
        self.photo.value.update(run=None, quick_answer={'state': 'running'})
        self.life.requestExit()
        self.assertIsNotNone(self.life.photo_dialog)
        self.assertIn(_KO["text_6c4add29193a"], self.life.photo_detail.text())
        self.assertFalse(self.life.photo_stop.isEnabled())
        self.assertEqual(self.photo.cancels, 0)

    def test_photo_stop_waits_for_terminal_confirmation(self):
        self.life.requestExit()
        self.life._stop_photo_for_exit()
        self.app.processEvents()
        self.assertEqual(self.photo.cancels, 1)
        self.assertEqual(self.win.exits, 0)
        self.assertTrue(self.life.photo_exit_pending)
        self.life.refresh()
        self.assertGreater(self.photo.refreshes, 0)
        self.photo.value['run']['state'] = 'cancelled'
        self.photo.publish()
        self.app.processEvents()
        self.assertEqual(self.win.exits, 1)

    def test_returning_clears_photo_exit_intent(self):
        before=signatures(self.life)
        self.life.requestExit()
        self.life._stop_photo_for_exit()
        self.life.photo_dialog.reject()
        self.photo.value['run']['state'] = 'cancelled'
        self.photo.publish()
        self.app.processEvents()
        self.assertEqual(self.win.exits, 0)
        self.assertEqual(signatures(self.life), before, 'the photo exit dialog adds no method')

    def test_another_photo_run_is_not_cancelled_from_old_dialog(self):
        self.life.requestExit()
        self.photo.value['run']['run_id'] = 'other-run'
        self.photo.publish()
        self.life._stop_photo_for_exit()
        self.assertEqual(self.photo.cancels, 0)
        self.assertFalse(self.life.photo_stop.isEnabled())

    def test_minimize_keeps_photo_analysis_and_app_alive(self):
        from PySide6.QtWidgets import QPushButton
        self.win.show()
        self.life.requestExit()
        self.life.photo_dialog.findChild(QPushButton, 'photo-exit-minimize').click()
        self.app.processEvents()
        self.assertTrue(self.win.isMinimized())
        self.assertEqual(self.photo.cancels, 0)
        self.assertEqual(self.win.exits, 0)

    def test_uncertain_start_cannot_cancel_an_unidentified_run(self):
        self.photo.value.update(run=None, pending_command={'kind': 'start', 'uncertain': True})
        self.life.requestExit()
        self.life._stop_photo_for_exit()
        self.assertFalse(self.life.photo_stop.isEnabled())
        self.assertEqual(self.photo.cancels, 0)
        self.assertEqual(self.win.exits, 0)

    def test_unselected_active_history_requires_exit_choice_without_cancelling(self):
        self.photo.value.update(run=None, runs=[{'run_id': 'mcp-run', 'server_instance_id': 'photo-server', 'state': 'running'}])
        self.life.requestExit()
        self.assertIsNotNone(self.life.photo_dialog)
        self.assertIn(_KO["text_b2a4f19e40fa"], self.life.photo_detail.text())
        self.life._stop_photo_for_exit()
        self.assertFalse(self.life.photo_stop.isEnabled())
        self.assertEqual(self.photo.cancels, 0)
        self.assertEqual(self.win.exits, 0)

    def test_completed_selection_does_not_hide_another_active_run(self):
        self.photo.value['run']['state'] = 'succeeded'
        self.photo.value['runs'] = [{'run_id': 'other-run', 'server_instance_id': 'photo-server', 'state': 'queued'}]
        self.life.requestExit()
        self.assertIsNotNone(self.life.photo_dialog)
        self.assertFalse(self.life.photo_stop.isEnabled())
        self.assertEqual(self.win.exits, 0)

    def test_old_active_list_entry_does_not_override_selected_terminal_run(self):
        self.photo.value['runs'] = [{'run_id': 'photo-run', 'server_instance_id': 'photo-server', 'state': 'running'}]
        self.life.requestExit()
        self.life._stop_photo_for_exit()
        self.photo.value['run']['state'] = 'cancelled'
        self.photo.publish()
        self.app.processEvents()
        self.assertEqual(self.win.exits, 1)

    def test_other_server_history_cannot_block_exit_or_be_cancelled(self):
        self.photo.value.update(run=None, runs=[{'run_id': 'foreign-run', 'server_instance_id': 'other-server', 'state': 'running'}])
        self.life.requestExit()
        self.assertIsNone(self.life.photo_dialog)
        self.assertEqual(self.photo.cancels, 0)
        self.assertEqual(self.win.exits, 1)


if __name__=='__main__':unittest.main()
