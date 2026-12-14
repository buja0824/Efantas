"""Real Qt networking for confirmation, isolated synthetic HTTP service only."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "confirmation_http_test.json").read_text(encoding="utf-8")
)

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QBuffer,QIODevice
from PySide6.QtGui import QColor,QImage
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.photo_tasks import PhotoTasks
from confirmation_test import documents


class ConfirmationHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.info,self.run,self.task=documents();self.sid=self.info['server_instance_id'];self.posts=[];self.mode='good';fixture=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_GET(self):self.serve('GET')
            def do_POST(self):self.serve('POST')
            def serve(self,method):
                payload=self.rfile.read(int(self.headers.get('Content-Length','0')));body=json.loads(payload) if payload else None
                status,data=fixture.route(method,self.path,body,{k.lower():v for k,v in self.headers.items()})
                if isinstance(data,bytes):raw=data
                else:raw=json.dumps({'api_version':'efantas.api/v0','server_instance_id':fixture.sid,'data':data}).encode()
                self.send_response(status);self.send_header('Content-Type','image/jpeg' if isinstance(data,bytes) else 'application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers()
                try:self.wfile.write(raw)
                except (BrokenPipeError,ConnectionResetError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.temp=tempfile.TemporaryDirectory()
        self.client=PhotoTasks(SimpleNamespace(origin='http://127.0.0.1:'+str(self.server.server_port),identity='confirmation-http',transport_available=True),self.temp.name,allow_search=True)
        self.client.state.update(run=self.run,task=self.task,server_instance_id=self.sid,connection='ready',supported=True,can_write=True,confirmation=None)
        self.client.refreshConfirmation();self.wait(lambda:self.client.state['confirmation'] is not None and not self.client._requests)
    def route(self,method,path,body,headers):
        if path.endswith('/crop.jpg'):
            image=QImage(40,40,QImage.Format.Format_RGB32);image.fill(QColor('blue'));out=QBuffer();out.open(QIODevice.OpenModeFlag.WriteOnly);image.save(out,'JPEG');return 200,bytes(out.data())
        if path.endswith('/confirmation'):
            if method=='GET':return 200,{'confirmation':copy.deepcopy(self.info)}
            self.posts.append((body,headers))
            if body['method']=='user':return 200,{'confirmation':copy.deepcopy(self.info),'accepted':1,'not_accepted':[]}
            if self.mode=='missing':return 202,{}
            job={'job_id':'job_http','run_id':self.run['run_id'],'method':body['method'],'state':'running','command_id':body['command_id'],'server_instance_id':self.sid,'provider':'local',**{k:0 for k in ('total','done','yes','no','unsure','error','skipped')}}
            if self.mode=='wrong':job['command_id']='other'
            self.info['job']=copy.deepcopy(job)
            return 202,{'job':job}
        if path=='/api/v1/runs?limit=30':return 200,{'runs':[]}
        return 200,{}
    def wait(self,predicate):
        end=time.monotonic()+5
        while time.monotonic()<end:
            self.app.processEvents()
            if predicate():return
            time.sleep(.005)
        self.fail('timeout '+json.dumps(self.client.state.get('error')))
    def tearDown(self):
        self.client.close();self.app.processEvents();self.server.shutdown();self.server.server_close();self.thread.join(timeout=2);self.temp.cleanup()
    def test_local_success_releases_busy_and_bound_journal(self):
        self.client.startConfirmation(json.dumps({'method':'local_vlm'}));self.wait(lambda:self.client.state['confirmation']['job'] is not None and not self.client.busy)
        self.assertIsNone(self.client.confirmation_client.command);self.assertFalse(self.client.confirmation_client.path.exists())
        body,headers=self.posts[0];self.assertNotIn('consent',body);self.assertNotIn('x-efantas-token',headers);self.assertEqual(headers['accept-language'],'ko')
    def test_missing_receipt_preserves_uncertain_command_and_never_replays(self):
        self.mode='missing';self.client.startConfirmation(json.dumps({'method':'local_vlm'}));self.wait(lambda:self.client.state.get('error') is not None)
        self.assertIsNotNone(self.client.confirmation_client.command);self.assertTrue(self.client.confirmation_client.path.exists());self.assertEqual(len(self.posts),1)
        self.client.startConfirmation(json.dumps({'method':'local_vlm'}));self.assertEqual(len(self.posts),1)
    def test_wrong_receipt_preserves_journal_even_when_server_returns_success(self):
        self.mode='wrong';self.client.startConfirmation(json.dumps({'method':'local_vlm'}));self.wait(lambda:self.client.state.get('error') is not None)
        self.assertEqual(self.client.state['error']['code'],'invalid_response');self.assertIsNotNone(self.client.confirmation_client.command)
    def test_user_token_native_header_only_loaded_crop_and_no_inversion(self):
        t=self.info['targets'][0];self.client.confirmation_client.admin=SimpleNamespace(_admin_eligible=lambda:True,_writable=lambda:True,_with_token=lambda cb:cb('native-token-only'))
        self.client.reviewConfirmation(t['object_id'],t['condition_id'],'false');self.assertFalse(self.posts)
        self.client.loadConfirmationCrop(t['object_id'],t['condition_id']);self.wait(lambda:t['crop_uri'] in self.client.state['confirmation_images'])
        self.client.reviewConfirmation(t['object_id'],t['condition_id'],'false');self.wait(lambda:bool(self.posts) and not self.client.busy)
        body,headers=self.posts[0];self.assertEqual(headers['x-efantas-token'],'native-token-only');self.assertEqual(body['verdicts'][0]['verdict'],'false');self.assertNotIn('native-token-only',self.client.getState())
        self.client.reviewConfirmation(t['object_id'],t['condition_id'],'unset');self.wait(lambda:len(self.posts)==2 and not self.client.busy);self.assertIsNone(self.posts[-1][0]['verdicts'][0]['verdict'])
    def test_stale_write_permission_and_prepare_guard_recheck_blocks_post(self):
        self.client.mutation_guard=lambda:_KO["text_e2bc39da8cd2"]
        self.client.startConfirmation(json.dumps({'method':'local_vlm'}));self.assertFalse(self.posts);self.assertEqual(self.client.state['error']['code'],'setup_in_progress')

if __name__=='__main__':unittest.main()
