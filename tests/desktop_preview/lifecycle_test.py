"""Native stop, close, minimize and restore use one command owner and receipt."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "lifecycle_test.json").read_text(encoding="utf-8")
)

import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

ROOT=Path(__file__).resolve().parents[2]/'deploy/desktop_preview'
def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/(name+'.py'))
    obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj


def proc_address(text):
    """An address as the kernel prints it in /proc/net/tcp and tcp6: 32-bit words in this machine's byte order, in hex."""
    raw=ipaddress.ip_address(text).packed
    return ''.join('%08X'%struct.unpack('=I',raw[at:at+4])[0] for at in range(0,len(raw),4))


def user_cgroup(unit,uid=None):
    uid=os.getuid() if uid is None else uid
    return '0::/user.slice/user-%d.slice/user@%d.service/app.slice/%s\n'%(uid,uid,unit)


class FakeProc:
    """A /proc tree with only what listening_user_unit reads: net/tcp, net/tcp6, <pid>/cgroup and <pid>/fd links."""
    HEADER='  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n'
    def __init__(self,root):
        self.root=Path(root);(self.root/'net').mkdir(parents=True);self.rows={'tcp':[],'tcp6':[]};self.locked=[];self.write()
    def write(self):
        for table,rows in self.rows.items():(self.root/'net'/table).write_text(self.HEADER+''.join(row+'\n' for row in rows))
    def listen(self,address,port,inode,uid=None,state='0A'):
        table='tcp6' if ':' in address else 'tcp';rows=self.rows[table];local=proc_address(address)
        rows.append('%4d: %s:%04X %s:0000 %s 00000000:00000000 00:00000000 00000000 %5d        0 %d 1 0000000000000000 100 0 0 10 0'
                    %(len(rows),local,port,'0'*len(local),state,os.getuid() if uid is None else uid,inode));self.write()
    def process(self,pid,cgroup,sockets=(),readable=True):
        base=self.root/str(pid);(base/'fd').mkdir(parents=True);(base/'cgroup').write_text(cgroup)
        os.symlink('/dev/null',base/'fd'/'0')
        for number,inode in enumerate(sockets,3):os.symlink('socket:[%d]'%inode,base/'fd'/str(number))
        if not readable:(base/'fd').chmod(0);self.locked.append(base/'fd')  # another user's process: its fd folder is not readable
    def unlock(self):
        for path in self.locked:path.chmod(0o700)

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

    def _close_settings(self,action=''):
        saved=[];self.win.desktop_settings=SimpleNamespace(close_action=action,save=lambda **value:saved.append(value));return saved
    def settle(self,done,seconds=10):
        # The server stop answers from a worker thread: let the event loop run until done() or the deadline.
        end=time.monotonic()+seconds
        while not done() and time.monotonic()<end:self.app.processEvents();time.sleep(0.01)
        self.app.processEvents();return done()
    def _server_choice(self,run):
        from PySide6.QtWidgets import QCheckBox,QLabel,QPushButton
        receipts=[{'root':'/opt/efantas-fixture','servers':{'local':{'status':'installed','port':18790}}}]
        self.reader.origin='http://127.0.0.1:18790';self.state['search']['status']='stopped';self.observe();self._close_settings()
        self.life.receipts=lambda:receipts;self.life.run_command=run
        self.life.requestClose();dialog=self.life.close_dialog
        choices=[dialog.findChild(QPushButton,'close-choice-minimize'),dialog.findChild(QPushButton,'close-choice-app'),
                 dialog.findChild(QPushButton,'close-choice-server'),dialog.findChild(QCheckBox,'close-choice-remember')]
        return dialog,choices,dialog.findChild(QLabel,'close-choice-status')
    def test_close_button_asks_when_idle_and_remembers_only_minimize_or_close(self):
        from PySide6.QtWidgets import QCheckBox,QPushButton
        self.state['search']['status']='stopped';self.observe();saved=self._close_settings();self.life.receipts=lambda:[]
        signatures_before=signatures(self.life)
        self.life.requestClose();dialog=self.life.close_dialog
        self.assertIsNotNone(dialog);self.assertEqual(self.win.exits,0)
        names={button.objectName() for button in dialog.findChildren(QPushButton)}
        self.assertTrue({'close-choice-minimize','close-choice-app','close-choice-server'}<=names,'stopping the server is always offered')
        self.assertFalse(dialog.findChild(QPushButton,'close-choice-server').isEnabled(),'a server on another device is not stopped from here')
        self.win.show();dialog.findChild(QPushButton,'close-choice-minimize').click();self.app.processEvents()
        self.assertTrue(self.win.isMinimized());self.assertEqual(self.win.exits,0);self.assertEqual(saved,[]);self.assertIsNone(self.life.close_dialog)
        self.life.requestClose();dialog=self.life.close_dialog
        dialog.findChild(QCheckBox,'close-choice-remember').setChecked(True);dialog.findChild(QPushButton,'close-choice-app').click();self.app.processEvents()
        self.assertEqual(saved,[{'close_action':'quit'}]);self.assertEqual(self.win.exits,1);self.assertTrue(self.win.exit_approved)
        self.assertEqual(signatures(self.life),signatures_before)
    def test_saved_close_choice_skips_the_question_but_running_work_is_reviewed_first(self):
        self._close_settings('minimize');self.life.receipts=lambda:[]
        self.life.requestClose();self.assertIsNotNone(self.life.dialog);self.assertIsNone(self.life.close_dialog);self.assertFalse(self.win.isMinimized())
        self.life.dialog.reject();self.app.processEvents()
        self.state['search']['status']='stopped';self.observe();self.win.show()
        self.life.requestClose();self.app.processEvents()
        self.assertIsNone(self.life.close_dialog);self.assertTrue(self.win.isMinimized());self.assertEqual(self.win.exits,0)
        self.win.desktop_settings.close_action='quit';self.life.requestClose();self.app.processEvents();self.assertEqual(self.win.exits,1)
    def test_this_pc_server_can_be_stopped_only_for_its_own_installed_unit(self):
        from PySide6.QtWidgets import QCheckBox,QLabel,QPushButton
        lifecycle=module('lifecycle');root='/opt/efantas-fixture'
        receipts=[{'root':root,'servers':{'local':{'status':'installed','port':18790},'remote':{'status':'removed','port':18791}}}]
        unit=lifecycle.local_server_unit('http://127.0.0.1:18790',receipts)
        self.assertEqual(unit['unit'],'efantas-desktop-'+__import__('hashlib').sha256(root.encode()).hexdigest()[:12]+'-local.service')
        for origin,tunnel in [('http://127.0.0.1:18791',None),('http://127.0.0.1:18790','http://127.0.0.1:18790'),('http://fixture.invalid',None),(None,None),('http://192.0.2.1:18790',None)]:
            self.assertIsNone(lifecycle.local_server_unit(origin,receipts,tunnel),origin)
        self.assertIsNone(lifecycle.local_server_unit('http://127.0.0.1:18790',[{'root':'relative/root','servers':{'local':{'status':'installed','port':18790}}}]))
        self.reader.origin='http://127.0.0.1:18790';self.state['search']['status']='stopped';self.observe();saved=self._close_settings()
        self.life.receipts=lambda:receipts
        calls=[];results={'show':'loaded','stop':0}
        def run(args):
            calls.append(args);return SimpleNamespace(returncode=results['stop'] if args[2]=='stop' else 0,stdout=results['show']+'\n' if args[2]=='show' else '')
        self.life.run_command=run
        self.life.requestClose();dialog=self.life.close_dialog;stop=dialog.findChild(QPushButton,'close-choice-server')
        self.assertIsNotNone(stop);self.assertTrue(stop.toolTip())
        self.assertEqual(stop.toolTip(),lifecycle._ui('close_with_server_tip',''),'the installed server starts again at sign-in: the tooltip says so')
        self.assertIsNone(dialog.findChild(QLabel,'close-choice-server-reason'))
        remember=dialog.findChild(QCheckBox,'close-choice-remember');remember.setChecked(True);self.assertFalse(stop.isEnabled());remember.setChecked(False);self.assertTrue(stop.isEnabled())
        results['stop']=1;stop.click();self.assertTrue(self.settle(stop.isEnabled))
        self.assertEqual(self.win.exits,0);self.assertIn(_KO["text_1db7e5e02bf7"],dialog.findChild(QLabel,'close-choice-status').text());self.assertTrue(stop.isEnabled())
        self.assertEqual(calls,[['systemctl','--user','show',unit['unit'],'--property=LoadState','--value'],['systemctl','--user','stop',unit['unit']]])
        calls.clear();results['show']='not-found';stop.click();self.assertTrue(self.settle(stop.isEnabled))
        self.assertEqual([c[2] for c in calls],['show']);self.assertEqual(self.win.exits,0)
        calls.clear();results.update(show='loaded',stop=0);stop.click();self.assertTrue(self.settle(lambda:self.win.exits==1))
        self.assertEqual([c[2] for c in calls],['show','stop']);self.assertEqual(self.win.exits,1);self.assertEqual(saved,[])
    def test_stopping_this_pc_server_waits_off_the_gui_thread_and_says_so(self):
        from PySide6.QtCore import QTimer
        release=threading.Event()
        def run(args):
            if args[2]=='stop':release.wait(5)  # systemctl stop waits for the server's shutdown
            return SimpleNamespace(returncode=0,stdout='loaded\n' if args[2]=='show' else '')
        dialog,choices,status=self._server_choice(run)
        seen=[];timer=QTimer();timer.setInterval(10);self.addCleanup(timer.stop)
        timer.timeout.connect(lambda:seen.append((status.isVisible(),status.text(),[c.isEnabled() for c in choices])));timer.start()
        started=time.monotonic();choices[2].click();clicked=time.monotonic()-started
        self.settle(lambda:len(seen)>=5,2);timer.stop()
        self.assertLess(clicked,1,'the click does not wait for systemctl')
        self.assertGreaterEqual(len(seen),5,'the window keeps drawing and taking input while systemctl waits')
        visible,text,enabled=seen[-1]
        self.assertTrue(visible);self.assertIn(_KO["text_fbd1a3614bc5"],text);self.assertEqual(enabled,[False]*4,'the choices wait as well')
        self.assertEqual(self.win.exits,0)
        release.set();self.assertTrue(self.settle(lambda:self.win.exits==1),'a confirmed stop closes the app')
    def test_a_stop_that_outlasts_systemctl_says_it_is_still_stopping_and_keeps_the_app(self):
        def run(args):
            if args[2]=='stop':raise subprocess.TimeoutExpired(args,20)  # systemd keeps the stop job
            return SimpleNamespace(returncode=0,stdout='loaded\n')
        dialog,choices,status=self._server_choice(run)
        choices[2].click();self.assertTrue(self.settle(choices[2].isEnabled))
        self.assertIn(_KO["text_f9933766586d"],status.text());self.assertNotIn(_KO["text_1db7e5e02bf7"],status.text())
        self.assertEqual(self.win.exits,0);self.assertIs(self.life.close_dialog,dialog);self.assertTrue(all(c.isEnabled() for c in choices))
        def unanswered(args):raise subprocess.TimeoutExpired(args,20)
        self.life.run_command=unanswered  # no stop was sent when the unit check itself gives up
        choices[2].click();self.assertTrue(self.settle(choices[2].isEnabled))
        self.assertIn(_KO["text_1db7e5e02bf7"],status.text());self.assertEqual(self.win.exits,0)
    def test_going_back_while_the_server_stops_does_not_close_the_app_later(self):
        release,done=threading.Event(),threading.Event()
        def run(args):
            if args[2]=='stop':release.wait(3);done.set()
            return SimpleNamespace(returncode=0,stdout='loaded\n' if args[2]=='show' else '')
        dialog,choices,status=self._server_choice(run)
        choices[2].click();dialog.reject();self.app.processEvents()
        release.set();self.assertTrue(done.wait(3));self.settle(lambda:False,0.4)
        self.assertEqual(self.win.exits,0);self.assertIsNone(self.life.close_dialog)
    def test_a_close_while_minimized_brings_the_window_back_to_the_question(self):
        self.state['search']['status']='stopped';self.observe();self._close_settings();self.life.receipts=lambda:[]
        self.win.show();self.win.showMinimized();self.app.processEvents();self.assertTrue(self.win.isMinimized())
        self.life.requestClose();self.app.processEvents()
        self.assertIsNotNone(self.life.close_dialog);self.assertFalse(self.win.isMinimized(),'a taskbar or dock close shows the question')
        self.win.showMinimized();self.app.processEvents();self.life.requestClose();self.app.processEvents()
        self.assertFalse(self.win.isMinimized(),'a repeated close brings back the question already open')
        self.life.close_dialog.reject();self.app.processEvents()
        self.state['search']['status']='running';self.observe()
        self.win.showMaximized();self.win.showMinimized();self.app.processEvents();self.life.requestClose();self.app.processEvents()
        self.assertIsNotNone(self.life.dialog);self.assertFalse(self.win.isMinimized(),'the work review is brought back too')
        self.assertTrue(self.win.isMaximized(),'a maximized window comes back maximized')
    def test_screen_forwarding_is_named_in_the_close_question(self):
        from PySide6.QtWidgets import QLabel
        self.state['search']['status']='stopped';self.observe();self._close_settings();self.life.receipts=lambda:[]
        self.win.source_client=SimpleNamespace(transfer=SimpleNamespace(busy=False),node_busy=False,capture=SimpleNamespace(active=True))
        self.life.requestClose();dialog=self.life.close_dialog
        self.assertIsNotNone(dialog,'forwarding alone is not reviewed as running work: the question is asked')
        note=dialog.findChild(QLabel,'close-choice-capture-note')
        self.assertNotIn(_KO["text_4bc73d426d7d"],dialog.findChild(QLabel,'close-choice-detail').text(),'not "No work is running"')
        self.assertIsNotNone(note);self.assertIn(_KO["text_39e0edf4e084"],note.text())
        dialog.reject();self.app.processEvents();self.win.source_client.capture.active=False
        self.life.requestClose();dialog=self.life.close_dialog
        self.assertIn(_KO["text_4bc73d426d7d"],dialog.findChild(QLabel,'close-choice-detail').text())
        self.assertIsNone(dialog.findChild(QLabel,'close-choice-capture-note'))

    def fake_proc(self):
        proc=FakeProc(Path(self.tmp.name)/'proc');self.addCleanup(proc.unlock);return proc
    def close_choice(self):
        from PySide6.QtWidgets import QLabel,QPushButton
        self.life.requestClose();dialog=self.life.close_dialog
        return dialog,dialog.findChild(QPushButton,'close-choice-server'),dialog.findChild(QLabel,'close-choice-server-reason')
    def test_the_close_question_is_a_small_window_over_the_app(self):
        from PySide6.QtWidgets import QPushButton
        self.state['search']['status']='stopped';self.observe();self._close_settings();self.life.receipts=lambda:[]
        self.win.resize(760,560);self.win.show();self.app.processEvents()
        self.life.requestClose();dialog=self.life.close_dialog;self.app.processEvents()
        back=dialog.findChild(QPushButton,'close-choice-back')
        self.assertTrue(dialog.isWindow());self.assertTrue(dialog.isVisible());self.assertIs(dialog.parentWidget(),self.win)
        self.assertEqual(dialog.windowModality(),Qt.WindowModality.WindowModal,'modal to the app window only')
        self.assertIs(dialog.focusWidget(),back);self.assertTrue(back.isDefault(),'Enter and the focus are on Go back')
        self.assertTrue(420<=dialog.width()<=520,dialog.width())
        self.assertGreaterEqual(dialog.height(),dialog.layout().totalHeightForWidth(dialog.width()),'no text is cut off')
        self.life.requestClose();self.app.processEvents()
        self.assertIs(self.life.close_dialog,dialog,'a second close brings back the same question')
        self.assertEqual([w for w in QApplication.topLevelWidgets() if isinstance(w,QDialog) and w.isVisible()],[dialog])
        QTest.keyClick(back,Qt.Key.Key_Escape);self.app.processEvents()
        self.assertIsNone(self.life.close_dialog,'Esc is Go back');self.assertEqual(self.win.exits,0);self.assertTrue(self.win.isVisible())
    def test_exit_reviews_are_small_windows_with_go_back_as_the_safe_default(self):
        from PySide6.QtWidgets import QPushButton
        self.life.requestExit();review=self.life.dialog  # a search is running
        self.assertTrue(review.isWindow());self.assertEqual(review.windowModality(),Qt.WindowModality.WindowModal)
        back=review.findChild(QPushButton,'lifecycle-back');self.assertIs(review.focusWidget(),back);self.assertTrue(back.isDefault())
        self.assertGreaterEqual(review.height(),review.layout().totalHeightForWidth(review.width()))
        self.life.requestExit();self.assertIs(self.life.dialog,review)
        QTest.keyClick(back,Qt.Key.Key_Escape);self.app.processEvents();self.assertIsNone(self.life.dialog);self.assertEqual(self.posts,[])
        self.win.local_llm_client=SimpleNamespace(blocker=lambda:'fixture-pending')
        self.life.requestExit();review=self.life.local_llm_dialog
        self.assertTrue(review.isWindow());self.assertEqual(review.windowModality(),Qt.WindowModality.WindowModal)
        back=review.findChild(QPushButton,'local-llm-exit-back');self.assertIs(review.focusWidget(),back);self.assertTrue(back.isDefault())
        review.reject();self.app.processEvents();self.assertEqual(self.win.exits,0)
    def test_stopping_this_pcs_server_is_always_offered_and_says_why_when_it_cannot(self):
        lifecycle=module('lifecycle');proc=self.fake_proc()
        self.state['search']['status']='stopped';self.observe();self._close_settings()
        self.life.receipts=lambda:[];self.life.proc_root=proc.root
        def offered():
            dialog,stop,why=self.close_choice()
            result=(stop.isEnabled(),why.text() if why else None,stop.toolTip(),stop.accessibleDescription())
            dialog.reject();self.app.processEvents();return result
        remote,unknown,none=(lifecycle._ui('close_with_server_'+key,'') for key in ('remote','unknown','none'))
        self.assertEqual(len({remote,unknown,none}),3)
        self.assertEqual(offered(),(False,remote,remote,remote),'a server on another device')
        self.reader.origin='http://127.0.0.1:18790';self.observe()
        self.assertEqual(offered()[:2],(False,unknown),'an address of this PC, but no server the app may stop')
        self.win.connection_transport=SimpleNamespace(origin='http://127.0.0.1:18790')
        self.assertEqual(offered()[:2],(False,remote),'an SSH tunnel leads to another device')
        del self.win.connection_transport
        for method,expected in (('ssh',remote),('forwarded',remote),('local',unknown)):
            self.win.connection_profile={'method':method}
            self.assertEqual(offered()[:2],(False,expected),method)
        del self.win.connection_profile
        self.life.api=None
        self.assertEqual(offered()[:2],(False,none),'no server connection')
        self.assertEqual(self.win.exits,0)
    def test_remembering_a_choice_never_turns_on_an_unavailable_server_stop(self):
        from PySide6.QtWidgets import QCheckBox
        self.state['search']['status']='stopped';self.observe();self._close_settings();self.life.receipts=lambda:[]
        dialog,stop,why=self.close_choice();remember=dialog.findChild(QCheckBox,'close-choice-remember')
        remember.setChecked(True);remember.setChecked(False)
        self.assertFalse(stop.isEnabled());self.assertIsNotNone(why)
        stop.click();self.app.processEvents();self.assertEqual(self.win.exits,0);self.assertIs(self.life.close_dialog,dialog)
    def test_a_server_found_by_its_port_is_stopped_through_its_own_user_service(self):
        from PySide6.QtWidgets import QLabel
        lifecycle=module('lifecycle');proc=self.fake_proc()
        proc.listen('127.0.0.1',18790,7001);proc.process(4100,user_cgroup('efantas-ops.service'),[7001])
        self.reader.origin='http://127.0.0.1:18790';self.state['search']['status']='stopped';self.observe();saved=self._close_settings()
        self.life.receipts=lambda:[];self.life.proc_root=proc.root
        calls=[]
        def run(args):
            calls.append(args);return SimpleNamespace(returncode=0,stdout='loaded\n' if args[2]=='show' else '')
        self.life.run_command=run
        dialog,stop,why=self.close_choice()
        self.assertTrue(stop.isEnabled());self.assertIsNone(why)
        self.assertEqual(dialog.findChild(QLabel,'close-choice-detail').text(),lifecycle._ui('close_detail_local',''))
        self.assertIn('efantas-ops.service',stop.toolTip())
        self.assertNotEqual(stop.toolTip(),lifecycle._ui('close_with_server_tip',''),'whether a found service starts again at sign-in is not known')
        stop.click();self.assertTrue(self.settle(lambda:self.win.exits==1))
        self.assertEqual(calls,[['systemctl','--user','show','efantas-ops.service','--property=LoadState','--value'],['systemctl','--user','stop','efantas-ops.service']])
        self.assertEqual(saved,[])


class ServerDetectionTest(unittest.TestCase):
    """listening_user_unit on a fake /proc: only this user's Efantas service that listens on the connection's port."""
    @classmethod
    def setUpClass(cls):cls.lifecycle=module('lifecycle')
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name);self.proc=self.new_proc('proc')
    def new_proc(self,name):
        proc=FakeProc(self.base/name);self.addCleanup(proc.unlock);return proc
    def find(self,origin='http://127.0.0.1:18790',tunnel=None,proc=None):
        return self.lifecycle.listening_user_unit(origin,tunnel,(proc or self.proc).root)
    def unit(self,origin='http://127.0.0.1:18790',proc=None):
        found=self.find(origin,proc=proc);return found and found['unit']

    def test_this_users_efantas_service_listening_on_the_port_is_found(self):
        self.proc.listen('127.0.0.1',18790,5001);self.proc.listen('127.0.0.1',22,5002)
        self.proc.process(4100,user_cgroup('efantas-ops.service'),[5001])
        self.proc.process(4200,user_cgroup('snap.code.code-fixture.scope'),[5002])
        self.assertEqual(self.find(),{'unit':'efantas-ops.service','origin':'http://127.0.0.1:18790'})
        self.assertEqual(self.unit('http://localhost:18790/'),'efantas-ops.service')
        self.proc.process(4101,user_cgroup('efantas-ops.service'),[5001])  # a worker of the same service holds the socket too
        self.assertEqual(self.unit(),'efantas-ops.service')

    def test_another_port_the_tunnel_and_origins_off_this_pc_find_nothing(self):
        self.proc.listen('127.0.0.1',18790,5001);self.proc.process(4100,user_cgroup('efantas-ops.service'),[5001])
        self.assertEqual(self.unit(),'efantas-ops.service')
        for origin,tunnel in (('http://127.0.0.1:18791',None),                       # another port
                              ('http://127.0.0.1:18790','http://127.0.0.1:18790/'),  # the SSH tunnel's local end
                              ('http://192.0.2.1:18790',None),('http://fixture.invalid:18790',None),  # not this PC
                              ('https://127.0.0.1:18790',None),('http://127.0.0.1',None),('http://127.0.0.1:018790',None),
                              ('http://127.0.0.1:99999',None),(None,None)):
            with self.subTest(origin=origin,tunnel=tunnel):self.assertIsNone(self.find(origin,tunnel))

    def test_ipv6_loopback_and_any_address_listeners_count(self):
        self.proc.listen('::1',18795,6001);self.proc.listen('::',18796,6002)
        self.proc.listen('::ffff:127.0.0.1',18797,6003);self.proc.listen('0.0.0.0',18798,6004)
        self.proc.process(4300,user_cgroup('efantas-ops.service'),[6001,6002,6003,6004])
        for origin in ('http://localhost:18795','http://[::1]:18795','http://127.0.0.1:18796','http://127.0.0.1:18797','http://127.0.0.1:18798'):
            with self.subTest(origin=origin):self.assertEqual(self.unit(origin),'efantas-ops.service')

    def test_sockets_that_do_not_listen_here_for_this_user_are_ignored(self):
        self.proc.listen('192.0.2.5',18790,5101)                    # bound to another address only
        self.proc.listen('::ffff:192.0.2.5',18790,5104)
        self.proc.listen('127.0.0.1',18790,5102,state='01')         # an established connection, not a listener
        self.proc.listen('127.0.0.1',18790,5103,uid=os.getuid()+1)  # another user's socket
        self.proc.process(4100,user_cgroup('efantas-ops.service'),[5101,5102,5103,5104])
        self.assertIsNone(self.find())

    def test_only_this_users_efantas_user_service_counts(self):
        uid=os.getuid()
        for name,cgroup in {'not efantas':user_cgroup('other-server.service'),
                            'system service':'0::/system.slice/efantas-ops.service\n',
                            'another user':user_cgroup('efantas-ops.service',uid+1),
                            'scope':user_cgroup('efantas-ops.scope'),
                            'login session':'0::/user.slice/user-%d.slice/session-2.scope\n'%uid,
                            'escaped name':user_cgroup('efantas\\x2dops.service')}.items():
            with self.subTest(name):
                proc=self.new_proc(name);proc.listen('127.0.0.1',18790,5001);proc.process(4100,cgroup,[5001])
                self.assertIsNone(self.find(proc=proc))
        proc=self.new_proc('hybrid')  # cgroup v1 next to v2
        proc.listen('127.0.0.1',18790,5001)
        proc.process(4100,'12:pids:/user.slice/user-%d.slice/user@%d.service\n1:name=systemd:/user.slice/user-%d.slice/user@%d.service/efantas-ops.service\n'%((uid,)*4),[5001])
        self.assertEqual(self.unit(proc=proc),'efantas-ops.service')
        proc=self.new_proc('installed')  # the installation manager's own unit name is an Efantas one too
        proc.listen('127.0.0.1',18790,5001);proc.process(4100,user_cgroup('efantas-desktop-0123456789ab-local.service'),[5001])
        self.assertEqual(self.unit(proc=proc),'efantas-desktop-0123456789ab-local.service')

    def test_another_users_process_and_two_services_on_one_socket_find_nothing(self):
        self.proc.listen('127.0.0.1',18790,5001)
        self.proc.process(4100,user_cgroup('efantas-ops.service'),[5001],readable=False)
        if os.geteuid()!=0:  # root reads every process
            self.assertIsNone(self.find(),'a process whose descriptors cannot be read is not counted')
        self.proc.process(4200,user_cgroup('efantas-a.service'),[5001]);self.proc.process(4300,user_cgroup('efantas-b.service'),[5001])
        self.assertIsNone(self.find(),'two services hold the socket: which one serves the app is not known')

    def test_a_missing_or_unreadable_process_table_finds_nothing(self):
        self.assertIsNone(self.lifecycle.listening_user_unit('http://127.0.0.1:18790',None,self.base/'absent'))
        (self.proc.root/'net'/'tcp').write_text(FakeProc.HEADER+'garbage\n   0: ZZZZ:%04X 00000000:0000 0A 0:0 0:0 0 %d 0 5001\n'%(18790,os.getuid()))
        self.proc.process(4100,user_cgroup('efantas-ops.service'),[5001])
        self.assertIsNone(self.find())
        from unittest import mock
        with mock.patch.object(self.lifecycle.sys,'platform','win32'):
            self.assertIsNone(self.lifecycle.listening_user_unit('http://127.0.0.1:18790'),'no /proc outside Linux')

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
