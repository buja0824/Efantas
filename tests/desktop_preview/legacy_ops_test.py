"""Legacy operations pages retain Korean content and actions with an English source."""
from __future__ import annotations
import base64
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.parse import urlsplit

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_OPENGL', 'software')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu --no-sandbox --disable-dev-shm-usage')
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / 'deploy/ops_web/static'
_KO = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'ko' / 'legacy_ops_test.json').read_text())
APP = QApplication.instance() or QApplication([])
PAGES = ('home', 'index', 'device', 'logs', 'monitor', 'offline')


def payload(path, empty=False):
    device = None if empty else {'device':'fixture-device', 'received_at':time.time(), 'ram_used_mb':1024,
        'ram_total_mb':4096, 'gpu_pct':25, 'cpu_pct':12, 'power_w':6, 'temp_gpu':40,
        'temp_cpu':35, 'sllm':True, 'runner':'fixture-runner', 'agent_uptime_s':60}
    search = None if empty else {'status':'running', 'request':'Fixture request', 'description':'Fixture description',
        'query_id':'fixture-query', 'targets':{'color':'red'}, 'channels':[{'id':'cam1','source':'fixture.mp4'}],
        'rule':{'min_groups':1,'min_prob':0.8}, 'deployed_at':'2026-11-08T00:00:00Z',
        'relation':{'type':'near','description':'Fixture relation'},'edge':{'scene':'Fixture scene','report_style':''}}
    pipeline = {'camera':'cam1','device':'fixture-device','query_id':'fixture-query','fps':5,'ms_a':10,'ms_clip':20,
        'detected':2,'persons':2,'fresh':1,'tracks':2,'matched':1,'matches_total':3,'rx_fps':5,'frame_kb':3,
        'ms_verify':4,'verify_rejected':1,'verify_runs':2}
    event = {'id':'event1','timestamp':'2026-11-08T00:00:00Z','camera':'cam1','device':'fixture-device',
        'position':'fixture','score':0.9,'query_id':'fixture-query','matched_groups':1,
        'attributes':{'color':{'hit':True,'label':'red','prob':0.9}},'report_status':'stale','context_entries':2,'ms':5}
    result = {'finished_at':'2026-11-08T00:00:00Z','source':'fixture.mp4','request':'Fixture request',
        'description':'Fixture description','query_id':'fixture-query','report':'Fixture report','elapsed_s':5,'speed_x':2,
        'matches':[{'video_time':'00:01','score':0.9,'attributes':event['attributes'],'relation':{'type':'near'}}]}
    job = None if empty else {'kind':'offline','running':False,'started':'2026-11-08T00:00:00Z',
        'finished':'2026-11-08T00:00:05Z','title':'Fixture job','result':{'hf_id':'fixture/model','reason':'Fixture reason',
        'engine':'fixture.engine','verified':{'ok':True},'n_matches':1,'elapsed_s':5,'speed_x':2}}
    if path == '/api/state': return {'search':search,'events':[] if empty else [event], 'backend':'fixture','edge':'fixture-edge','source':'fixture.mp4','max_persons':2}
    if path == '/api/home': return {'search':search,'device':device or {},'device_age':1,'backend':'fixture','edge':'fixture-edge','now':'fixture-now',
        'today':{'date':'2026-11-08','matches':2,'reports_done':1,'by_camera':{'cam1':2},'by_query':{'query1':2}},
        'chain':[],'cams':{} if empty else {'cam1':{'pipeline':pipeline}},'job':job,'edge_sync':{},'options':{},
        'manifest_synced':False,'offline':[] if empty else [result],'recent_events':[] if empty else [event]}
    if path == '/api/device': return {'device':device,'chain':{'chain':[] if empty else [{'name':'fixture-layer','type':'attribute',
        'engine':'fixture.engine','model':'fixture/model','when':'match','tier':'production','enabled':False,'verified':{'det_agreement':0.9},
        'compat':{'ok':False,'date':'fixture-date','warnings':'fixture-warning'},'target_types':['person']}],
        'chain_names':['fixture-layer'],'updated_at':'fixture-date','history':[]},'remote':{'engines':[] if empty else [{'name':'fixture.engine','mb':3,'date':'fixture-date'}],
        'disk':{'avail_mb':1024,'used_pct':'25%'}},'manifest_synced':True,'remote_error':None,'job':job,'lines':[],
        'edge':'fixture-edge','layers_available':{'detect':'Detector'},'cards':[]}
    if path == '/api/logs': return {'rows':[] if empty else [event]}
    if path == '/api/monitor': return {'device':device,'pipeline':pipeline,'search':search,'history':[],
        'cams':{} if empty else {'cam1':{'pipeline':pipeline,'frame_age':0}},'edge':'fixture-edge'}
    if path == '/api/offline': return {'results':[] if empty else [result],'job':job,'lines':[],'edge':'fixture-edge'}
    return {'ok':True}


class FixtureServer:
    def __init__(self, baseline=None):
        self.baseline = baseline
        self.empty = False
        self.posts = []
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                path = urlsplit(self.path).path
                if path == '/api/stream': return self.send('text/event-stream', b'')
                if path.startswith('/api/monitor/'):
                    return self.send('image/png', base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aetkAAAAASUVORK5CYII='))
                if path.startswith('/api/'): return self.send('application/json',json.dumps(payload(path,owner.empty)).encode())
                if path.startswith('/page/'):
                    name=path.rsplit('/',1)[-1]+'.html';folder=owner.baseline or STATIC
                    return self.send('text/html',(folder/name).read_bytes())
                if path.startswith('/static/'):
                    name=path[len('/static/'):];folder=owner.baseline if owner.baseline and '/' not in name else STATIC
                    target=folder/name
                    if target.is_file():
                        body=target.read_bytes()
                        if name in ('home.js','app.js','device.js','logs.js','monitor.js','offline.js'):
                            body=body.replace(b'load(); connect();',b'load().then(() => { globalThis.__fixtureReady=true; }); connect();')
                        return self.send('text/css' if name.endswith('.css') else 'text/javascript',body)
                self.send_error(404)
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))) or b'{}')
                owner.posts.append((urlsplit(self.path).path,body));self.send('application/json',b'{"ok":true}')
            def send(self,content_type,body):
                self.send_response(200);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(body)));self.end_headers()
                try: self.wfile.write(body)
                except (BrokenPipeError,ConnectionResetError): pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.origin='http://127.0.0.1:'+str(self.server.server_port)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def close(self): self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)


class LocalOnly(QWebEngineUrlRequestInterceptor):
    def __init__(self,port,parent=None):super().__init__(parent);self.port=port;self.blocked=[];self.block_paths=set()
    def interceptRequest(self,info):
        url=info.requestUrl()
        if url.scheme() in ('http','https') and not (url.host()=='127.0.0.1' and url.port()==self.port):
            self.blocked.append(url.toString());info.block(True)
        elif url.path() in self.block_paths:                  # a tab that does not let these through (an older app's server tools tab)
            self.blocked.append(url.toString());info.block(True)


class Page(QWebEnginePage):
    def __init__(self,profile):super().__init__(profile);self.errors=[]
    def javaScriptConsoleMessage(self,level,message,line,source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:self.errors.append(message)


SNAPSHOT = r'''(()=>{
const control=document.getElementById('ops-language');const display=control?.style.display;if(control)control.style.display='none';
const visible=document.body.innerText.replace(/\s+/g,' ').trim();if(control)control.style.display=display;
const attributes=[...document.querySelectorAll('[title],[placeholder],[alt]')].filter(el=>el.id!=='ops-language').map(el=>[el.tagName,el.id,...['title','placeholder','alt'].map(a=>el.getAttribute(a))]);
return JSON.stringify({title:document.title,visible,attributes});})()'''


class LegacyOpsTest(unittest.TestCase):
    def setUp(self):
        self.fixture=FixtureServer();self.addCleanup(self.fixture.close)
        self.profile=QWebEngineProfile();self.interceptor=LocalOnly(self.fixture.server.server_port,self.profile)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.page=Page(self.profile)
        self.addCleanup(self.close_page)
    def close_page(self):
        self.page.setUrl(QUrl('about:blank'));self.page.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.profile.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);APP.processEvents()
    def js(self,source):
        result=[];loop=QEventLoop();timer=QTimer();timer.setSingleShot(True);timer.timeout.connect(loop.quit)
        self.page.runJavaScript(source,lambda value:(result.append(value),loop.quit()));timer.start(5000);loop.exec();timer.stop()
        self.assertTrue(result,'JavaScript did not return within the deadline');return result[0]
    def load(self,name,language='ko',empty=False,blocked_ok=False):
        self.fixture.empty=empty;self.page.errors.clear()
        loop=QEventLoop();timer=QTimer();timer.setSingleShot(True);timer.timeout.connect(loop.quit)
        def done(_):loop.quit()
        self.page.loadFinished.connect(done);self.page.setUrl(QUrl(self.fixture.origin+'/page/'+name));timer.start(8000);loop.exec();timer.stop();self.page.loadFinished.disconnect(done)
        end=time.monotonic()+4
        while time.monotonic()<end:
            APP.processEvents();time.sleep(.01)
            if self.js('globalThis.__fixtureReady===true'):break
        self.assertTrue(self.js('globalThis.__fixtureReady===true'), 'The initial fixture render did not complete')
        self.js("globalThis.EfantasOpsLocale?.choose("+json.dumps(language)+")")
        APP.processEvents()
        errors=[e for e in self.page.errors if not (blocked_ok and 'ERR_BLOCKED_BY_CLIENT' in e)]   # a blocked script is reported, not thrown
        self.assertFalse(errors,errors)
        return json.loads(self.js(SNAPSHOT))
    def test_korean_existing_content_and_attributes_are_unchanged_on_all_six_pages(self):
        for empty in (False,True):
            for name in PAGES:
                with self.subTest(page=name,empty=empty):
                    self.assertEqual(self.load(name,'ko',empty),json.loads(_KO[name+('_empty' if empty else '')]))
        self.assertFalse(self.interceptor.blocked)
    def test_english_selection_translates_all_pages_and_preserves_drafts(self):
        for name in PAGES:
            with self.subTest(page=name):
                data=self.load(name,'en');self.assertFalse(any('\uac00'<=c<='\ud7a3' for c in json.dumps(data)))
                self.assertEqual(self.js('document.documentElement.lang'),'en')
                self.assertEqual(self.js("document.getElementById('ops-language').value"),'en')
        self.load('index','ko');self.js("document.getElementById('req').value='Unsaved fixture request';EfantasOpsLocale.choose('en')")
        self.assertEqual(self.js("document.getElementById('req').value"),'Unsaved fixture request')
        self.assertFalse(self.interceptor.blocked)
    def test_pages_keep_their_english_source_when_the_language_scripts_cannot_load(self):
        """An older app whose server tools tab blocks the five language scripts, or a tab where only the language engine is
        missing, still gets working pages: every render completes without a JavaScript error and the text stays the pages' English source
        (instead of every render throwing "Cannot read properties of undefined (reading 'text')")."""
        scripts={'/static/desktop/locales/en.js','/static/desktop/locales/ko.js','/static/desktop/locales/catalog.js','/static/desktop/locale.js','/static/legacy-locale.js'}
        for blocked in (scripts,{'/static/desktop/locale.js'}):
            self.interceptor.block_paths=set(blocked);self.interceptor.blocked.clear()
            for name in PAGES:
                with self.subTest(page=name,blocked=len(blocked)):
                    data=self.load(name,'ko',blocked_ok=True)     # Korean is asked for, but nothing can translate: the English source stays
                    self.assertFalse(any('\uac00'<=c<='\ud7a3' for c in json.dumps(data)))
                    self.assertTrue(data['visible'])
            self.assertTrue(self.interceptor.blocked)
        self.interceptor.block_paths=set()
    def test_search_submission_and_stop_keep_the_existing_request_contract(self):
        self.load('index','en');self.js("document.getElementById('req').value='Find a red car';document.getElementById('form').dispatchEvent(new Event('submit',{cancelable:true}))")
        # Stop only after the search reached the server: two requests sent in the same tick can arrive in either order under load.
        end=time.monotonic()+3
        while not self.fixture.posts and time.monotonic()<end:APP.processEvents();time.sleep(.01)
        self.js("document.getElementById('btn-stop').click()")
        end=time.monotonic()+3
        while len(self.fixture.posts)<2 and time.monotonic()<end:APP.processEvents();time.sleep(.01)
        self.assertEqual([x[0] for x in self.fixture.posts],['/api/search','/api/search/stop'])
        self.assertEqual(self.fixture.posts[0][1]['request'],'Find a red car')
        self.assertEqual(self.fixture.posts[0][1]['source'],'fixture.mp4')
        self.assertFalse(self.interceptor.blocked)


if __name__=='__main__':unittest.main()
