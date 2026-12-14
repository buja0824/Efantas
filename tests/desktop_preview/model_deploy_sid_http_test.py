"""Synthetic HTTP checks for the native deploy SID boundary; no real device writes."""
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import time
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QCoreApplication, QEvent

from model_deploy_test import device, mod


class DeployHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.sid='fixture_server';self.posts=[];self.receipts={};self.reject_at_post=False
        self.device=device();self.gets=[]
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def respond(self,status,value):
                encoded=json.dumps(value).encode();self.send_response(status)
                self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(encoded)))
                self.end_headers();self.wfile.write(encoded)
            def do_GET(self):
                owner.gets.append(self.path)
                if self.path=='/api/v1/capabilities':
                    value={'api_version':'efantas.api/v0','server_instance_id':owner.sid,'data':{}}
                elif self.path=='/api/device':value=owner.device
                elif self.path=='/api/device/config':value={'requested':{'revision':mod.revision(mod.source(owner.device))}}
                elif self.path=='/api/device/job':value={'job':{},'lines':[]}
                elif self.path.startswith('/api/device/command/'):
                    value=owner.receipts.get(self.path.rsplit('/',1)[-1])
                    if value is None:self.respond(404,{'known':False});return
                else:self.respond(404,{});return
                self.respond(200,value)
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));owner.posts.append((self.path,body))
                if self.path!='/api/device/deploy':self.respond(404,{});return
                if owner.reject_at_post:
                    owner.sid='replacement_server'
                if body.get('expected_server_instance_id')!=owner.sid:
                    self.respond(409,{'command_id':body['command_id'],'reason':'server_instance_mismatch',
                        'state':'rejected','saved':False,'retryable':False,'recheck':True,'server_instance_id':owner.sid});return
                owner.receipts[body['command_id']]={'command_id':body['command_id'],'kind':'deploy','known':True,
                    'server_instance_id':owner.sid,'fingerprint':'1'*12,'request':{k:v for k,v in body.items() if k!='command_id'},
                    'state':'done','saved':True,'ok':True,'saved_revision':'synthetic_revision',
                    'result':{'layer':'matcher','dry_run':False,'engine':'synthetic.engine'}}
                self.respond(202,{'command_id':body['command_id'],'kind':'deploy','state':'in_progress','saved':False})
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.stop_server)
        self.reader=SimpleNamespace(origin=f'http://127.0.0.1:{self.server.server_port}',running=True,refresh=lambda:None)
        self.path=Path(self.tmp.name)/'command.json'
        self.client=mod.ChainClient(self.reader,self.path,allow_deploy=True)
        self.clients=[self.client]
        self.addCleanup(self.stop_clients)
        self.data={'action':'deploy','layer':'matcher','card':'hf:test/new','source':mod.source(self.device),
                   'card_source':copy.deepcopy(self.device['cards'][0])}

    def stop_server(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)

    def stop_clients(self):
        # Keep native owners alive until abort/finished/deferred-delete events
        # have been handled. Otherwise Qt network objects from one test can be
        # garbage-collected while the next test pumps the same application.
        for client in self.clients:
            client.close()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        for client in self.clients:
            client.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.clients.clear()

    def settle(self,predicate):
        deadline=time.monotonic()+4
        while time.monotonic()<deadline and not predicate():
            self.app.processEvents();time.sleep(.003)
        self.assertTrue(predicate(),self.client.state)

    def review(self):
        self.client.prepare(json.dumps(self.data));self.settle(lambda: self.client.review is not None)
        self.assertEqual(self.posts,[])

    def test_real_native_transport_binds_sid_and_recovers_without_post_replay(self):
        self.review();self.client.submit(self.client.review['token'])
        self.settle(lambda:self.client.state['outcome']=='in_progress')
        self.assertEqual(len(self.posts),1)
        self.assertEqual(self.posts[0][1]['expected_server_instance_id'],self.sid)
        self.client.close();self.client=mod.ChainClient(self.reader,self.path,allow_deploy=True);self.clients.append(self.client)
        self.client.refresh();self.settle(lambda:self.client.state['outcome']=='saved')
        self.assertEqual(len(self.posts),1);self.assertFalse(self.path.exists())

    def test_same_revision_new_server_before_confirmation_has_no_post(self):
        self.review();self.sid='replacement_server';self.client.submit(self.client.review['token'])
        self.settle(lambda:not self.client.busy)
        self.assertEqual(self.client.state['outcome'],'rejected');self.assertEqual(self.posts,[])

    def test_server_changed_after_final_get_returns_non_retryable_refusal(self):
        self.review();self.reject_at_post=True;self.client.submit(self.client.review['token'])
        self.settle(lambda:not self.client.busy and self.client.state['outcome']=='rejected')
        self.assertEqual(self.client.state['reason'],'server_instance_mismatch')
        self.assertFalse(self.client.state['retryable']);self.assertEqual(self.receipts,{})
        self.client.refresh();self.app.processEvents();self.assertEqual(len(self.posts),1)


if __name__=='__main__':unittest.main()
