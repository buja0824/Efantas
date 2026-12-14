"""Full native/WebChannel task extensions smoke, synthetic HTTP and fake admin token.

No production API, model, personal image or credential is used. All output goes
to the requested temporary artifact directory.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'task_extensions_ui_smoke.json').read_text(encoding='utf-8'))

from qt_test_isolation import korean_profile
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTextEdit, QWidget
from shiboken6 import isValid

from photo_tasks_fixture import PhotoFixture, ROOT
from qt_test_isolation import isolate_qt_paths


class ExtensionsFixture(PhotoFixture):
    def __init__(self, jpeg, face_jpeg, token_path):
        super().__init__(jpeg)
        self.server.server_close()
        self.face_jpeg=face_jpeg;self.token_path=token_path
        self.token=token_path.read_text().strip()
        self.ext_requests=[];self.detectors=[];self.inputs={};self.input_seq=0
        examples=json.loads((ROOT/'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']
        self.terms=deepcopy(examples['identity.terms']['body']['data']['terms'])
        assert isinstance(self.terms['terms_version'], str) and self.terms['terms_version'].strip(), 'example terms version must be present'
        self.collect_info=deepcopy(examples['identity.collect_info_enabled']['body']['data'])
        # Cover an unprepared provider without relying on host API keys.
        for provider in self.collect_info['providers']:
            if provider['provider']=='brave':provider.update(ready=False,verified=False,needs='SYNTHETIC_BRAVE_KEY_ONLY',note=_KO['text_001'])
        self.collections={};self.collection_seq=0;self.audit=[]
        self.identity={'enabled':False,'realtime_enabled':False,'collect_enabled':False,'collected_realtime_enabled':False,'needs_reconsent':False,'terms_version':self.terms['terms_version'],
                       'retention_days':7,'blur_target':False,'blur_others':True,'audit':'always_on',
                       'models':{'ready':False},'persons':[]}
        self.candidate={'card_id':'hf:fixture/pothole','source':'hf','title':'Synthetic pothole model','hf_id':'fixture/pothole',
                        'license':'apache-2.0','commercial_use':'allowed','runnable':True,'installed':False,
                        'labels':['LABEL_0'],'generic_labels':True,'label_map_suggestion':{'LABEL_0':'pothole'},
                        'label_map_basis':_KO['text_002'],'url':'https://huggingface.co/fixture/pothole'}
        fixture=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_GET(self):self.reply(*fixture.dispatch('GET',self.path,self.headers,b''))
            def do_POST(self):self.reply(*fixture.dispatch('POST',self.path,self.headers,self.rfile.read(int(self.headers.get('Content-Length','0')))))
            def reply(self,status,value):
                raw=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
                self.send_response(status);self.send_header('Content-Type','image/jpeg' if isinstance(value,bytes) else 'application/json')
                self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.end_headers()
                try:self.wfile.write(raw)
                except (BrokenPipeError,ConnectionResetError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)

    def dispatch(self,method,path,headers,raw):
        parsed=urlsplit(path);query=parse_qs(parsed.query);path=parsed.path
        try:body=json.loads(raw) if raw and 'application/json' in headers.get('Content-Type','') else {}
        except ValueError:body={}
        if path.startswith(('/api/v1/models','/api/v1/identity')) or path=='/api/llm/credentials':
            self.ext_requests.append({'method':method,'path':path,'query':query,'body':deepcopy(body),'token':headers.get('X-Efantas-Token')})
        if path=='/api/llm/credentials':
            return 200,{'auth':{'header':'X-Efantas-Token','token_file':str(self.token_path)}}
        if path=='/api/v1/models/sources':
            return 200,self.envelope({'sources':[{'source':'hf','name':'Hugging Face','search':True,'install':True},{'source':'kaggle','name':'Kaggle','search':True,'install':False},{'source':'roboflow','name':'Roboflow','search':False,'install':False,'needs':_KO['text_003']}]})
        if path=='/api/v1/models/search':
            return 200,self.envelope({'concept':query.get('concept',[''])[0],'source':query.get('source',['hf'])[0],'candidates':[deepcopy(self.candidate)]})
        if path=='/api/v1/models/extra':
            if method=='GET':return 200,self.envelope({'detectors':deepcopy(self.detectors)})
            if body.get('expected_server_instance_id')!=self.server_id or (body.get('consent') or {}).get('download') is not True:return self.error('consent_required','Synthetic consent boundary',409)
            detector=dict(self.candidate,classes=[body['concept']],label_map=body['label_map'],score_min=body.get('score_min',.5),quality=_KO['text_004'])
            self.detectors=[detector];return 201,self.envelope({'detector':detector})
        if path=='/api/v1/models/extra/remove':
            self.detectors=[];return 200,self.envelope({'removed':body['card_id']})
        if path=='/api/v1/identity/terms':return 200,self.envelope({'terms':deepcopy(self.terms)})
        if path=='/api/v1/identity/collect':
            info=deepcopy(self.collect_info);info.update(enabled=self.identity['collect_enabled'],identity_enabled=self.identity['enabled'])
            info['limits']['collections_last_24h']=self.collection_seq
            return 200,self.envelope(info)
        if path=='/api/v1/identity':
            public=query.get('view')==['public'] or headers.get('X-Efantas-Token')!=self.token
            status=deepcopy(self.identity)
            if public:
                for person in status['persons']:
                    person.pop('label',None)
                    for ref in person['references']:
                        for key in ('source_note','source_url','image_sha256','collection_id'):ref.pop(key,None)
            return 200,self.envelope({'identity':status,'view':'public' if public else 'private'})
        if path=='/api/v1/identity/models':
            if (body.get('consent') or {}).get('download') is not True:return self.error('consent_required','Synthetic download consent',409)
            self.identity['models']={'ready':True};return 200,self.envelope({'models':{'ready':True}})
        if path.startswith('/api/v1/identity/') and headers.get('X-Efantas-Token')!=self.token:return self.error('admin_token_required','Synthetic token required',401)
        if path=='/api/v1/identity/audit':return 200,self.envelope({'audit':deepcopy(self.audit),'view':'private'})
        if path=='/api/v1/identity/settings':
            consent=body.get('consent') or {}
            if body.get('collected_realtime_enabled') is True and not body.get('realtime_enabled',self.identity['realtime_enabled']):return self.error('policy_identity_realtime_disabled','Synthetic realtime prerequisite',409)
            for key,consent_key in [('enabled','identity'),('realtime_enabled','realtime'),('collect_enabled','collect'),('collected_realtime_enabled','collected_realtime')]:
                if body.get(key) is True and (consent.get(consent_key) is not True or consent.get('terms_version')!=self.terms['terms_version'] or
                                            (self.terms['consents'][consent_key]['typed'] and consent.get('typed')!=self.terms['consents'][consent_key]['typed'])):
                    return self.error('consent_required','Synthetic terms consent',409)
            if (body.get('collect_enabled') or body.get('realtime_enabled')) and not body.get('enabled',self.identity['enabled']):return self.error('identity_disabled','Synthetic identity disabled',409)
            before=deepcopy(self.identity)
            self.identity.update({k:v for k,v in body.items() if k!='consent'})
            if body.get('enabled') is True:self.audit.append({'at':'2026-10-10T00:00:00Z','event':'fixture_identity_enabled','person_id':'person_fixture'})
            if body.get('collect_enabled') is True:self.audit.append({'at':'2026-10-10T00:00:00Z','event':'identity_collect_enabled'})
            if body.get('collected_realtime_enabled') is True:self.audit.append({'at':'2026-10-10T00:00:00Z','event':'identity_collected_realtime_enabled'})
            if body.get('realtime_enabled') is False:self.identity['collected_realtime_enabled']=False
            removed={}
            if body.get('collect_enabled') is False or body.get('enabled') is False:
                removed={'collections_removed':len(self.collections),'collected_references_removed':sum(r.get('origin')=='collected' for p in before['persons'] for r in p['references']),
                         'collected_persons_removed':sum(all(r.get('origin')=='collected' for r in p['references']) for p in before['persons'])}
                self.collections.clear()
                self.identity['collect_enabled']=False
                for person in self.identity['persons']:person['references']=[r for r in person['references'] if r.get('origin')!='collected']
                self.identity['persons']=[p for p in self.identity['persons'] if p['references']]
            if body.get('enabled') is False:self.identity.update(persons=[],realtime_enabled=False,collect_enabled=False,collected_realtime_enabled=False)
            response={'identity':deepcopy(self.identity)}
            if removed:response['collected_removed']=removed
            return 200,self.envelope(response)
        if path=='/api/v1/identity/faces':return 200,self.envelope({'input_id':query['input_id'][0],'faces':[{'face_index':0,'bbox':[20,20,120,120],'px':100,'score':.9,'clipped':False,'usable':True},{'face_index':1,'bbox':[200,20,220,40],'px':20,'score':.9,'clipped':False,'usable':False}]})
        if path=='/api/v1/identity/persons':
            if len(body.get('source_note',''))<3:return self.error('source_note_required','Synthetic source note required',400)
            person={'person_id':body.get('person_id') or 'person_fixture','label':body.get('label') or 'PRIVATE FIXTURE NAME','created_at':'2026-10-10T00:00:00Z','expires_at':'2026-10-17T00:00:00Z',
                    'references':[{'ref_id':'ref_fixture','origin':'user','source_note':body['source_note']}]}
            self.identity['persons']=[person];return 201,self.envelope({'person':person,'input_removed':True})
        if '/references/' in path and path.endswith('.jpg'):return 200,self.face_jpeg
        if path=='/api/v1/identity/persons/person_fixture/remove':self.identity['persons']=[];return 200,self.envelope({'removed':'person_fixture'})
        if path=='/api/v1/identity/collections':
            if method=='GET':return 200,self.envelope({'collections':[{k:deepcopy(c[k]) for k in ('collection_id','query','state','expires_at')} for c in self.collections.values()]})
            if not self.identity['collect_enabled']:return self.error('collect_disabled','Synthetic collection disabled',409)
            if not body.get('providers') or not 2<=len(body.get('query',''))<=80:return self.error('bad_collection','Synthetic selection required',400)
            self.collection_seq+=1;cid='col_fixture_'+str(self.collection_seq)
            collection={'collection_id':cid,'query':body['query'],'providers':body['providers'],'state':'running','created_at':'2026-10-10T00:00:00Z',
                        'expires_at':'2026-10-11T00:00:00Z','progress':{'wikidata':{'found':0,'fetched':0,'with_face':0,'error':None}},
                        'candidate_count':0,'suggested_count':0,'candidates':[]}
            self.collections[cid]=deepcopy(collection)
            self.audit.append({'at':'2026-10-10T00:00:00Z','event':'collection_started','query':body['query'],'collection_id':cid})
            return 202,self.envelope({'collection':collection})
        if path.startswith('/api/v1/identity/collections/'):
            tail=path[len('/api/v1/identity/collections/'):].split('/');cid=tail[0]
            collection=self.collections.get(cid)
            if not collection:return self.error('collection_not_found','Synthetic removed collection',404)
            if len(tail)==1:
                if collection['state']=='running':
                    collection.update(state='ready',candidate_count=2,suggested_count=1,
                                      progress={'wikidata':{'found':2,'fetched':2,'with_face':2,'error':None}})
                    faces=[{'face_index':0,'bbox':[30,40,130,150],'px':110,'score':.9,'usable':True,'support':2,'in_main_group':True},
                           {'face_index':1,'bbox':[200,40,300,150],'px':110,'score':.91,'usable':True,'support':0,'in_main_group':False}]
                    collection['candidates']=[{'candidate_id':'c_fixture_1','provider':'wikidata','title':'PRIVATE FIXTURE CANDIDATE TITLE',
                        'page_url':'https://example.invalid/PRIVATE-SOURCE-PAGE','image_url':'https://example.invalid/PRIVATE-SOURCE-IMAGE.jpg','source_host':'example.invalid',
                        'license':'CC BY 4.0','creator':'PRIVATE FIXTURE CREATOR','width':640,'height':640,'thumb_size':[640,640],'image_sha256':'0'*64,
                        'faces':faces,'suggested_face_index':0,'thumbnail':f'/api/v1/identity/collections/{cid}/candidates/c_fixture_1.jpg'},
                        {'candidate_id':'c_fixture_2','provider':'wikidata','title':'PRIVATE FIXTURE UNUSABLE CANDIDATE',
                        'page_url':'https://example.invalid/PRIVATE-SOURCE-PAGE-2','image_url':'https://example.invalid/PRIVATE-SOURCE-IMAGE-2.jpg','source_host':'example.invalid',
                        'license':'Public domain','creator':'PRIVATE FIXTURE CREATOR','width':640,'height':640,'thumb_size':[640,640],'image_sha256':'1'*64,
                        'faces':[{'face_index':0,'bbox':[20,20,40,40],'px':20,'score':.9,'usable':False}],
                        'suggested_face_index':None,'near_duplicate_of':'c_fixture_1','thumbnail':f'/api/v1/identity/collections/{cid}/candidates/c_fixture_2.jpg'}]
                    self.audit.append({'at':'2026-10-10T00:00:00Z','event':'collection_finished','collection_id':cid})
                return 200,self.envelope({'collection':deepcopy(collection)})
            if len(tail)==3 and tail[1]=='candidates' and tail[2].endswith('.jpg'):return 200,self.jpeg
            if tail[1]=='confirm':
                selected=body.get('select') or []
                if not selected:return self.error('selection_required','Synthetic explicit selection required',400)
                for selected_face in selected:
                    candidate=next((c for c in collection['candidates'] if c['candidate_id']==selected_face.get('candidate_id')),None)
                    if not candidate or not any(f['face_index']==selected_face.get('face_index') and f['usable'] for f in candidate['faces']):return self.error('ambiguous_face','Synthetic face choice required',409)
                pid=body.get('person_id') or 'person_collected_fixture'
                refs=[{'ref_id':'ref_collected_fixture','origin':'collected','source_note':'PRIVATE FIXTURE COLLECTED SOURCE: '+collection['query'],
                       'provider':'wikidata','source_url':'https://example.invalid/PRIVATE-SOURCE-PAGE','collection_id':cid}]
                person=next((p for p in self.identity['persons'] if p['person_id']==pid),None)
                if person:person['references'].extend(refs)
                else:
                    person={'person_id':pid,'label':body['label'],'created_at':'2026-10-10T00:00:00Z','expires_at':'2026-10-17T00:00:00Z','references':refs}
                    self.identity['persons'].append(person)
                self.collections.pop(cid)
                self.audit.append({'at':'2026-10-10T00:00:00Z','event':'collection_confirmed','collection_id':cid,'selected':len(selected)})
                return 201,self.envelope({'person':deepcopy(person),'selected':len(selected),'collection_removed':False})
            if tail[1]=='discard':
                self.collections.pop(cid);self.audit.append({'at':'2026-10-10T00:00:00Z','event':'collection_discarded','collection_id':cid})
                return 200,self.envelope({'discarded':cid})
        if path=='/api/v1/inputs' and method=='POST':
            self.input_seq+=1;self.input_id='fixture-input-'+str(self.input_seq)
            status,response=super().dispatch(method,path,headers,raw)
            self.inputs[self.input_id]=deepcopy(self.input)
            return status,response
        if path.startswith('/api/v1/inputs/') and path.rsplit('/',1)[-1] in self.inputs:
            return 200,self.envelope({'input':self.inputs[path.rsplit('/',1)[-1]]})
        return super().dispatch(method,parsed.path+('?' + parsed.query if parsed.query else ''),headers,raw)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);parser.add_argument('--trace',action='store_true');args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-task-extension-ui-'));out.mkdir(parents=True,exist_ok=True)
    isolate_qt_paths(out/'qt-isolation')
    previous_environment={key:os.environ.get(key) for key in ('EFANTAS_HOME','EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME']=str(out/'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS']=str(out/'isolated-backend-home'/'extra_detectors.json')
    app=QApplication([])
    image=QImage(640,640,QImage.Format.Format_RGB32);image.fill(QColor('#123456'));path=out/'synthetic-reference.jpg';assert image.save(str(path),'JPEG')
    face=QImage(112,112,QImage.Format.Format_RGB32);face.fill(QColor('#345678'));face_path=out/'synthetic-face.jpg';assert face.save(str(face_path),'JPEG')
    token_path=out/'admin.token';token_path.write_text('fixture_admin_token_for_tests_0123456789');token_path.chmod(0o600)
    fixture=ExtensionsFixture(path.read_bytes(),face_path.read_bytes(),token_path).start()
    spec=importlib.util.spec_from_file_location('task_extension_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=fixture.origin,allow_search=True);window.compatibility_client.close();window.show()
    checks=[];selected_files=[];answered_questions=[];dialog_errors=[];pending_file_dialogs=set()
    approved_questions={_KO['text_005'],_KO['text_006'],_KO['text_007'],_KO['text_008'],_KO['text_009'],_KO['text_010']}
    native_driver=QTimer(window);native_driver.setInterval(35)
    def drive_inline_choices():
        # Exercise real embedded forms; the old static QMessageBox/QFileDialog
        # mocks no longer intercept the in-workspace helpers.
        for current in window.findChildren(QFileDialog):
            if current.isVisible() and current.windowTitle()==_KO['text_011'] and current not in pending_file_dialogs:
                pending_file_dialogs.add(current)
                if args.trace:print('PICK '+current.windowTitle(),flush=True)
                selected_files.append({'title':current.windowTitle(),'embedded':not current.isWindow()})
                current.setDirectory(str(path.parent))
                def open_file(current=current):
                    if not isValid(current) or not current.isVisible():return
                    current.selectFile(path.name)
                    field(current,QLineEdit,'fileNameEdit').setText(path.name)
                    buttons=current.findChild(QDialogButtonBox)
                    selected=buttons.button(QDialogButtonBox.StandardButton.Open)
                    if not selected or not selected.isEnabled():
                        dialog_errors.append('Inline file picker did not enable Open');current.reject();return
                    selected.click()
                QTimer.singleShot(120,open_file)
        for current in window.findChildren(QMessageBox):
            if not current.isVisible():continue
            title=current.windowTitle()
            if title in approved_questions and current.button(QMessageBox.StandardButton.Yes):
                if args.trace:print('CONFIRM '+title,flush=True)
                answered_questions.append({'title':title,'embedded':not current.isWindow()})
                current.button(QMessageBox.StandardButton.Yes).click()
            else:
                dialog_errors.append('Unexpected native confirmation: '+title)
                current.reject()
    native_driver.timeout.connect(drive_inline_choices);native_driver.start()
    def wait(predicate,seconds=15):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if dialog_errors:raise AssertionError(dialog_errors[0])
            if predicate():return
            QTest.qWait(35)
        raise AssertionError('UI condition did not become ready')
    def js(source):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+source+'})()}}catch(e){return {error:e.message}}})())',values.append)
        wait(lambda:bool(values),5);value=json.loads(values[0])
        if value.get('error'):raise AssertionError(value['error'])
        return value.get('value')
    def click(selector):
        if args.trace:print('CLICK '+selector,flush=True)
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled)throw Error("missing/disabled '+selector.replace('"','')+'");e.click();return true')
    def identity_click(selector):
        # The app refuses identity windows (with only a page message) while a request is in flight, and the page's button
        # follows the app's busy state a little late in both directions. After a write the app starts its refresh on the
        # next event-loop pass, which can fall between the idle check here and the click reaching the app. So click only an
        # enabled button, see which followed (the identity read, or the refusal) and try again until the window opens.
        extensions=window.task_extensions
        idle=lambda:not extensions._pending and not extensions.photos.busy and not extensions.photos.unresolved
        reads=lambda:sum(r['method']=='GET' and r['path']=='/api/v1/identity' and bool(r['token']) for r in fixture.ext_requests)
        until=time.monotonic()+15
        while time.monotonic()<until:
            wait(idle);error,count=extensions.state.get('error'),reads()
            if args.trace:print('CLICK '+selector,flush=True)
            if js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("missing '+selector.replace('"','')+'");if(e.disabled)return false;e.click();return true'):
                refused=lambda:extensions.state.get('error') is not error and (extensions.state.get('error') or {}).get('code')=='write_unavailable'
                wait(lambda:refused() or reads()>count)
                if not refused():return
                # Clear the refusal the way the panel's refresh does, so the message does not stay for later checks.
                wait(idle);extensions.refresh()
            QTest.qWait(35)
        raise AssertionError('identity window did not open: '+selector)
    def route(name,view):
        js('location.hash='+json.dumps('#'+name)+';return true')
        wait(lambda:js('return document.querySelector("#task-extensions-panel")?.dataset.extensionView==='+json.dumps(view)))
    def check(name,value):
        if args.trace:print(('PASS ' if value else 'FAIL ')+name,flush=True)
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def dialog(title):return next((d for d in window.task_extensions._dialogs if d.windowTitle()==title),None)
    def button(parent,text):return next(b for b in parent.findChildren(QPushButton) if b.text()==text)
    def field(parent,cls,name):
        value=parent.findChild(cls,name)
        assert value is not None,name
        return value
    def extension_state():return json.loads(window.task_extensions.getState())
    def native_privacy(name):
        markers=(fixture.token,str(token_path),'PRIVATE FIXTURE','PRIVATE-SOURCE','image_sha256','collection_started')
        state=window.task_extensions.getState()
        renderer=js('return JSON.stringify({photo:EfantasDesktop.photoTasks.assistantSnapshot(),extension:EfantasTaskExtensions.snapshot().state,html:document.querySelector("#task-extensions-panel").textContent})')
        check(name,all(marker not in state and marker not in renderer for marker in markers))
    def native_images(parent):return [w for w in parent.findChildren(QWidget) if type(w).__name__=='ReferenceRegion' and not w.image.isNull()]
    def images_cleared(images):return all(not isValid(w) or w.image.isNull() for w in images)
    def save_consents(settings,kinds):
        pending=list(kinds);errors=[]
        def accept_next():
            kind=pending.pop(0);item=fixture.terms['consents'][kind]
            consent=next((d for d in window.findChildren(QDialog) if d.windowTitle()==item['title'] and d.isVisible()),None)
            try:
                assert consent is not None,item['title']
                checkbox=field(consent,QCheckBox,'consent-checkbox');apply=button(consent,_KO['text_012'])
                labels=consent.findChildren(QLabel)
                check(kind+' server copy and bold responsibility preserved',checkbox.accessibleName()==item['checkbox'] and
                      all(any(label.text()==text for label in labels) for text in [item['intro'],*item['points']]) and
                      all(any(label.text()==text and label.font().bold() for label in labels) for text in item['responsibility']))
                check(kind+' starts without checked consent',not checkbox.isChecked() and not apply.isEnabled())
                checkbox.setChecked(True)
                if item['typed']:
                    typed=field(consent,QLineEdit,'consent-typed')
                    typed.setText(_KO['text_013']);check('collection wrong typed wording stays disabled',not apply.isEnabled())
                    typed.setText(' '+item['typed']+' ')
                    if 'typed_confirms' in fixture.terms:
                        check('advertised typed wording ignores leading and trailing whitespace',apply.isEnabled())
                    else:
                        check('legacy typed wording must match exactly',not apply.isEnabled())
                        typed.setText(item['typed'])
                check(kind+' explicit consent enables apply',apply.isEnabled())
                consent.grab().save(str(out/(kind+'-terms.png')))
                if pending:QTimer.singleShot(50,accept_next)
                apply.click()
            except BaseException as error:
                errors.append(error)
                if consent is not None:consent.reject()
        QTimer.singleShot(50,accept_next);button(settings,_KO['text_014']).click()
        if errors:raise errors[0]
        assert not pending,'Consent prompts were not shown'
    try:
        wait(lambda:js('return !!window.EfantasDesktop?.ready'))
        check('no model/identity calls before route opens',not fixture.ext_requests)
        route('task-models','models')
        wait(lambda:extension_state()['supported'] and not extension_state()['busy'])
        check('native bridge loaded and plugin mounted',js('return !!EfantasPlatform.taskExtensions&&!!document.querySelector("#task-extensions-panel")'))
        check('route open never enables identity or installs model',not any(r['method']=='POST' for r in fixture.ext_requests))
        js('document.querySelector("#task-model-library").open=true;const e=document.querySelector("[data-extension-field=concept]");e.value="pothole";e.dispatchEvent(new Event("input",{bubbles:true}));return true')
        click('[data-extension-action="search-models"]');wait(lambda:len(extension_state()['candidates'])==1 and not extension_state()['busy'])
        check('candidate labels/license/commercial use rendered',js(('const t=document.querySelector("#task-model-library").textContent;return t.includes("Synthetic pothole")&&t.includes("apache-2.0")&&t.includes(' + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + ')')))
        check('install disabled without checked consent',js('return document.querySelector("[data-extension-action=install-model]").disabled'))
        js('const e=document.querySelector("[data-extension-consent]");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true')
        click('[data-extension-action="install-model"]');wait(lambda:len(fixture.detectors)==1 and not extension_state()['busy'])
        install=next(r for r in fixture.ext_requests if r['method']=='POST' and r['path']=='/api/v1/models/extra')
        check('explicit native install binds model/map/consent/server',install['body']['label_map']=={'LABEL_0':'pothole'} and install['body']['consent']['download'] and install['body']['expected_server_instance_id']==fixture.server_id)
        check('model candidate calls never carry admin token',all(r['token'] is None for r in fixture.ext_requests if r['path'].startswith('/api/v1/models')))
        route('references','references')
        click('[data-extension-action="choose-reference"]');wait(lambda:bool(window.photo_tasks.state.get('reference_input')) and not window.photo_tasks.busy)
        reference_id=window.photo_tasks.state['reference_input']['input_id']
        check('reference picker retains input separately',window.photo_tasks.state['input'] is None and reference_id in fixture.inputs)
        check('reference file is chosen inside the workspace',len(selected_files)==1 and selected_files[0]['embedded'])
        click('[data-extension-action="crop-reference"]');wait(lambda:dialog(_KO['text_016']) is not None)
        crop=dialog(_KO['text_016']);crop.grab().save(str(out/'reference-region.png'));crop.reject()
        fixture.identity['retention_incomplete']={'persons':2,'runs':3,'collections':4,'check_failed':1,'future_count':99}
        route('identity','identity')
        wait(lambda:not extension_state()['busy'])
        window.task_extensions.refresh()
        wait(lambda:not extension_state()['busy'] and js('return !!document.querySelector("#task-extensions-panel .te-retention")'))
        check('identity workspace shows retained-expiry warning before opening settings',js(
            ('const n=document.querySelector("#task-extensions-panel .te-retention");return !!n&&n.getAttribute("role")==="status"&&[' + _ko_json.dumps(_KO['text_017'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_019'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_020'], ensure_ascii=False) + '].every(t=>n.textContent.includes(t))&&!n.textContent.includes("99")')))
        identity_click('[data-extension-action="identity-settings"]');wait(lambda:dialog(_KO['text_021']) is not None and not extension_state()['busy'])
        settings=dialog(_KO['text_021']);settings.grab().save(str(out/'identity-settings-disabled.png'))
        retained=field(settings,QLabel,'identity-retention-status')
        check('native identity settings show advertised expired data counts without unknown fields',retained.isVisible() and
              all(part in retained.text() for part in (_KO['text_017'],_KO['text_018'],_KO['text_019'],_KO['text_020'])) and '99' not in retained.text())
        settings.grab().save(str(out/'identity-retention-pending.png'))
        before_refresh_posts=sum(r['method']=='POST' for r in fixture.ext_requests)
        fixture.identity['retention_incomplete']=None
        field(settings,QPushButton,'identity-check-cleanup').click()
        wait(lambda:not extension_state()['busy'] and not retained.isVisible())
        check('retention refresh clears the warning only after a fresh read without changing permissions',
              sum(r['method']=='POST' for r in fixture.ext_requests)==before_refresh_posts and fixture.identity['enabled'] is False)
        wait(lambda:not js('return !!document.querySelector("#task-extensions-panel .te-retention")'))
        check('fresh native retention status also clears the shared workspace warning',not js(
            'return !!document.querySelector("#task-extensions-panel .te-retention")'))
        check('fourth switch starts unchecked and disabled until realtime is enabled',not field(settings,QCheckBox,'identity-collected-realtime').isChecked() and not field(settings,QCheckBox,'identity-collected-realtime').isEnabled())
        button(settings,_KO['text_005']).click();wait(lambda:fixture.identity['models']['ready'] and not extension_state()['busy'])
        check('face model download explicit and never enables identity',any(r['path']=='/api/v1/identity/models' and r['body'].get('consent',{}).get('download') for r in fixture.ext_requests) and fixture.identity['enabled'] is False)
        enabled=settings.findChild(QCheckBox,'identity-enabled');wait(enabled.isEnabled);enabled.setChecked(True)
        save_consents(settings,['identity']);wait(lambda:fixture.identity['enabled'] and not extension_state()['busy'])
        enable=next(r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings' and r['body'].get('enabled'))
        check('identity enable uses local token and the fixture server consent version',enable['token']==fixture.token and enable['body']['consent']=={'terms_version':fixture.terms['terms_version'],'identity':True})
        check('terms public GET never carries admin token',all(r['token'] is None for r in fixture.ext_requests if r['path']=='/api/v1/identity/terms'))
        check('token/paths/private labels do not enter WebChannel state',all(word not in window.task_extensions.getState() for word in (fixture.token,str(token_path),'PRIVATE FIXTURE NAME','X-Efantas-Token')))
        settings.reject();identity_click('[data-extension-action="identity-references"]')
        def reference_action_ready(text):
            refs=dialog(_KO['text_022'])
            return refs is not None and not extension_state()['busy'] and any(
                b.text()==text and b.isVisible() and b.isEnabled() for b in refs.findChildren(QPushButton))
        # Opening this manager starts identity/terms/limits reads. Its frame can
        # exist well before the controls for the resolved identity are rendered.
        wait(lambda:reference_action_ready(_KO['text_023']))
        refs=dialog(_KO['text_022']);button(refs,_KO['text_023']).click();wait(lambda:dialog(_KO['text_024']) is not None)
        choose=dialog(_KO['text_024']);combo=choose.findChildren(QComboBox)[0]
        check('unusable small face is disabled and usable face selected',not combo.model().item(1).isEnabled() and combo.currentData()==0)
        button(choose,_KO['text_025']).click();QTest.qWait(60)
        check('empty source cannot register',not any(r['path']=='/api/v1/identity/persons' and r['method']=='POST' for r in fixture.ext_requests))
        choose.findChildren(QLineEdit)[0].setText('PRIVATE FIXTURE NAME');choose.findChildren(QTextEdit)[0].setPlainText('PRIVATE FIXTURE SOURCE: synthetic only')
        choose.grab().save(str(out/'identity-face-choice.png'));button(choose,_KO['text_025']).click()
        wait(lambda:len(fixture.identity['persons'])==1 and not extension_state()['busy'])
        check('reference add binds chosen face/source and clears removed input',window.photo_tasks.state.get('reference_input') is None and window.photo_tasks.state['task_options'].get('identity')=='person_fixture')
        check('reference source/name stay native, public status anonymous',all(word not in window.task_extensions.getState() for word in ('PRIVATE FIXTURE NAME','PRIVATE FIXTURE SOURCE')))
        identity_click('[data-extension-action="identity-references"]');wait(lambda:reference_action_ready(_KO['text_026']))
        refs=dialog(_KO['text_022']);button(refs,_KO['text_026']).click();wait(lambda:any(label.pixmap() and not label.pixmap().isNull() for label in refs.findChildren(QLabel)))
        refs.grab().save(str(out/'identity-references.png'));ref_labels=[label for label in refs.findChildren(QLabel) if label.pixmap() and not label.pixmap().isNull()]
        refs.reject();check('uncached face pixmaps cleared when native window closes',all(not label.pixmap() or label.pixmap().isNull() for label in ref_labels))
        route('references','references')
        identity_click('[data-extension-action="identity-collections"]')
        wait(lambda:dialog(_KO['text_027']) is not None and dialog(_KO['text_027']).findChild(QCheckBox,'collection-provider-wikidata') is not None and not extension_state()['busy'])
        collection=dialog(_KO['text_027']);collection_info_reads=len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collect'])
        check('disabled collection stays inspectable without a start command',not field(collection,QPushButton,'collection-start').isEnabled() and
              any(_KO['text_028'] in label.text() for label in collection.findChildren(QLabel)))
        collection.grab().save(str(out/'collection-disabled.png'));button(collection,_KO['text_029']).click()
        wait(lambda:dialog(_KO['text_021']) is not None and not extension_state()['busy'])
        settings=dialog(_KO['text_021'])
        collect=settings.findChild(QCheckBox,'identity-collect')
        realtime=settings.findChild(QCheckBox,'identity-realtime')
        wait(collect.isEnabled);check('collection and realtime start disabled independently',not collect.isChecked() and not realtime.isChecked())
        collect.setChecked(True);before_settings=len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings'])
        cancel_errors=[]
        def cancel_collection_terms():
            consent=next((d for d in window.findChildren(QDialog) if d.windowTitle()==fixture.terms['consents']['collect']['title'] and d.isVisible()),None)
            try:
                assert consent is not None
                field(consent,QCheckBox,'consent-checkbox').setChecked(True)
                field(consent,QLineEdit,'consent-typed').setText(_KO['text_030'])
                check('cancelled collection wording cannot submit',not button(consent,_KO['text_012']).isEnabled())
                consent.reject()
            except BaseException as error:
                cancel_errors.append(error)
                if consent is not None:consent.reject()
        QTimer.singleShot(50,cancel_collection_terms);button(settings,_KO['text_014']).click()
        if cancel_errors:raise cancel_errors[0]
        check('cancelled collection consent performs no POST',not fixture.identity['collect_enabled'] and before_settings==len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings']))
        realtime.setChecked(True);save_consents(settings,['realtime','collect'])
        wait(lambda:fixture.identity['collect_enabled'] and fixture.identity['realtime_enabled'] and not extension_state()['busy'])
        collect_enable=next(r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings' and r['body'].get('collect_enabled'))
        check('collection and realtime bind exact typed version with admin token',collect_enable['token']==fixture.token and collect_enable['body']['consent']=={'terms_version':fixture.terms['terms_version'],'realtime':True,'collect':True,'typed':_KO['text_031']})
        fourth=field(settings,QCheckBox,'identity-collected-realtime')
        check('enabling realtime does not enable collected references implicitly',fourth.isEnabled() and not fourth.isChecked() and not fixture.identity['collected_realtime_enabled'])
        fourth.setChecked(True);before_fourth=len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings'])
        fourth_errors=[]
        def cancel_fourth_terms():
            consent=next((d for d in window.findChildren(QDialog) if d.windowTitle()==fixture.terms['consents']['collected_realtime']['title'] and d.isVisible()),None)
            try:
                assert consent is not None
                field(consent,QCheckBox,'consent-checkbox').setChecked(True)
                typed=field(consent,QLineEdit,'consent-typed')
                typed.setText(_KO['text_032'])
                check('fourth consent whitespace follows advertised server contract',button(consent,_KO['text_012']).isEnabled() == ('typed_confirms' in fixture.terms))
                typed.setText(_KO['text_033'])
                check('fourth consent cannot submit mistyped confirmation',not button(consent,_KO['text_012']).isEnabled())
                consent.reject()
            except BaseException as error:
                fourth_errors.append(error)
                if consent is not None:consent.reject()
        QTimer.singleShot(50,cancel_fourth_terms);button(settings,_KO['text_014']).click()
        if fourth_errors:raise fourth_errors[0]
        check('cancelled fourth consent performs no POST',not fixture.identity['collected_realtime_enabled'] and before_fourth==len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings']))
        save_consents(settings,['collected_realtime']);wait(lambda:fixture.identity['collected_realtime_enabled'] and not extension_state()['busy'])
        fourth_enable=next(r for r in fixture.ext_requests if r['path']=='/api/v1/identity/settings' and r['body'].get('collected_realtime_enabled'))
        check('fourth enable binds A4 checkbox typed version and native token',fourth_enable['token']==fixture.token and fourth_enable['body']['consent']=={'terms_version':fixture.terms['terms_version'],'collected_realtime':True,'typed':_KO['text_031']} and
              extension_state()['identity']['collected_realtime_enabled'] is True)
        settings.grab().save(str(out/'identity-four-switches.png'));native_privacy('fourth switch adds no private reference metadata to public state')
        realtime.setChecked(False)
        check('turning off realtime clears and disables collected realtime locally',not fourth.isChecked() and not fourth.isEnabled())
        button(settings,_KO['text_014']).click();wait(lambda:not fixture.identity['realtime_enabled'] and not extension_state()['busy'])
        cascade=next(r for r in reversed(fixture.ext_requests) if r['path']=='/api/v1/identity/settings' and r['method']=='POST')
        check('saved realtime cascade turns both off and keeps collection independent',cascade['body'].get('realtime_enabled') is False and cascade['body'].get('collected_realtime_enabled') is False and
              not fixture.identity['collected_realtime_enabled'] and fixture.identity['collect_enabled'] and 'consent' not in cascade['body'])
        realtime.setChecked(True);save_consents(settings,['realtime']);wait(lambda:fixture.identity['realtime_enabled'] and not extension_state()['busy'])
        check('re-enabling realtime keeps fourth switch off until a new explicit choice',fourth.isEnabled() and not fourth.isChecked() and not fixture.identity['collected_realtime_enabled'])
        settings.reject();wait(lambda:field(collection,QPushButton,'collection-start').isEnabled() and not extension_state()['busy'])
        check('same disabled collection window refreshes automatically after enable',dialog(_KO['text_027']) is collection and
              len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collect'])>collection_info_reads and
              any(_KO['text_034'] in label.text() for label in collection.findChildren(QLabel)))
        provider=field(collection,QCheckBox,'collection-provider-wikidata');urls_provider=field(collection,QCheckBox,'collection-provider-urls');brave=field(collection,QCheckBox,'collection-provider-brave')
        check('collection providers require explicit selections and show key requirement',not provider.isChecked() and not urls_provider.isChecked() and not brave.isEnabled() and
              any('SYNTHETIC_BRAVE_KEY_ONLY' in label.text() for label in collection.findChildren(QLabel)))
        note='\n'.join(label.text() for label in collection.findChildren(QLabel))
        check('native collection shows quota TTL and unsupported provider reasons',_KO['text_035'] in note and _KO['text_036'] in note and _KO['text_037'] in note)
        query=field(collection,QLineEdit,'collection-query');query.setText('PRIVATE FIXTURE QUERY ONE')
        urls=field(collection,QTextEdit,'collection-urls');urls.setPlainText('https://example.invalid/PRIVATE-SOURCE-IMAGE.jpg')
        before_start=len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collections' and r['method']=='POST'])
        field(collection,QPushButton,'collection-start').click();QTest.qWait(50)
        check('no collection POST without selected provider',before_start==len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collections' and r['method']=='POST']))
        provider.setChecked(True);field(collection,QPushButton,'collection-start').click();QTest.qWait(50)
        check('typed URLs require direct URL provider selection',before_start==len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collections' and r['method']=='POST']))
        urls_provider.setChecked(True);field(collection,QPushButton,'collection-start').click()
        wait(lambda:fixture.collection_seq==1 and not extension_state()['busy'])
        started=next(r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collections' and r['method']=='POST')
        check('only manually selected query providers and URLs leave native dialog',started['token']==fixture.token and {k:v for k,v in started['body'].items() if k!='command_id'}=={'query':'PRIVATE FIXTURE QUERY ONE','providers':['wikidata','urls'],'urls':['https://example.invalid/PRIVATE-SOURCE-IMAGE.jpg'],'expected_server_instance_id':fixture.server_id})
        check('running candidate collection exposes observed counts without percentage',any(_KO['text_038'] in label.text() and _KO['text_039'] in label.text() for label in collection.findChildren(QLabel)))
        wait(lambda:collection.findChild(QComboBox,'candidate-face-c_fixture_1') is not None and not extension_state()['busy'])
        native_privacy('collection query names URLs scores and audit remain native only')
        candidate_select=field(collection,QCheckBox,'candidate-select-c_fixture_1');candidate_face=field(collection,QComboBox,'candidate-face-c_fixture_1')
        confirm=field(collection,QPushButton,'collection-confirm')
        check('recommended candidate never selects image or face automatically',not candidate_select.isChecked() and not candidate_select.isEnabled() and candidate_face.currentData() is None and not confirm.isEnabled())
        check('candidate thumbnails never fetched automatically',not any('/candidates/' in r['path'] for r in fixture.ext_requests))
        field(collection,QPushButton,'candidate-image-c_fixture_1').click();wait(lambda:candidate_select.isEnabled() and not extension_state()['busy'])
        viewed_images=native_images(collection)
        check('manual thumbnail request bound to collection and candidate with token',bool(viewed_images) and any(r['path']=='/api/v1/identity/collections/col_fixture_1/candidates/c_fixture_1.jpg' and r['token']==fixture.token for r in fixture.ext_requests))
        check('viewing image never implies consent selection',not candidate_select.isChecked() and candidate_face.currentData() is None)
        candidate_select.setChecked(True);check('image checkbox alone cannot approve ambiguous faces',not confirm.isEnabled())
        candidate_face.setCurrentIndex(candidate_face.findData(1));wait(confirm.isEnabled)
        field(collection,QLineEdit,'collection-label').setText('PRIVATE FIXTURE COLLECTED NAME')
        unusable_face=field(collection,QComboBox,'candidate-face-c_fixture_2')
        field(collection,QPushButton,'candidate-image-c_fixture_2').click();wait(lambda:not extension_state()['busy'])
        check('unusable candidate stays disabled after explicit image review',not field(collection,QCheckBox,'candidate-select-c_fixture_2').isEnabled() and not unusable_face.model().item(1).isEnabled())
        collection.grab().save(str(out/'collection-candidates-reviewed.png'));viewed_images=native_images(collection)
        confirm.click();wait(lambda:any(p['person_id']=='person_collected_fixture' for p in fixture.identity['persons']) and not extension_state()['busy'])
        approved=next(r for r in fixture.ext_requests if r['path'].endswith('/confirm'))
        check('approval sends exact manually chosen second face and finalizes registration despite cleanup pending',{k:v for k,v in approved['body'].items() if k!='command_id'}=={'select':[{'candidate_id':'c_fixture_1','face_index':1}],'label':'PRIVATE FIXTURE COLLECTED NAME','expected_server_instance_id':fixture.server_id} and
              approved['token']==fixture.token and not fixture.collections and window.photo_tasks.state['task_options'].get('identity')=='person_collected_fixture')
        check('incomplete collection cleanup does not make successful registration uncertain',extension_state()['error'] is None and _KO['text_040'] in field(collection,QLabel,'collection-progress').text())
        check('approval clears native candidate images',images_cleared(viewed_images))
        native_privacy('collected person source query and face image never enter assistant state')
        wait(lambda:not extension_state()['busy']);query.setText('PRIVATE FIXTURE QUERY TWO');urls.clear();urls_provider.setChecked(False)
        field(collection,QPushButton,'collection-start').click();wait(lambda:fixture.collection_seq==2 and field(collection,QPushButton,'collection-discard').isEnabled() and not extension_state()['busy'])
        check('second collection requires a new explicit POST',len([r for r in fixture.ext_requests if r['path']=='/api/v1/identity/collections' and r['method']=='POST'])==2)
        field(collection,QPushButton,'collection-discard').click();wait(lambda:not fixture.collections and not extension_state()['busy'])
        check('discard removes pending collection without adding person',len(fixture.identity['persons'])==2 and any(r['path']=='/api/v1/identity/collections/col_fixture_2/discard' and r['token']==fixture.token for r in fixture.ext_requests))
        query.setText('PRIVATE FIXTURE QUERY THREE');field(collection,QPushButton,'collection-start').click()
        wait(lambda:fixture.collection_seq==3 and collection.findChild(QComboBox,'candidate-face-c_fixture_1') is not None and not extension_state()['busy'])
        field(collection,QPushButton,'candidate-image-c_fixture_1').click();wait(lambda:field(collection,QCheckBox,'candidate-select-c_fixture_1').isEnabled() and not extension_state()['busy'])
        closing_images=native_images(collection);collection.reject()
        check('closing collection clears photos without approving candidates',images_cleared(closing_images) and 'col_fixture_3' in fixture.collections and len(fixture.identity['persons'])==2)
        wait(lambda:not extension_state()['busy']);identity_click('[data-extension-action="identity-collections"]')
        wait(lambda:dialog(_KO['text_027']) is not None and dialog(_KO['text_027']).findChild(QComboBox,'collection-list').findData('col_fixture_3')>=0 and not extension_state()['busy'])
        collection=dialog(_KO['text_027']);listed=field(collection,QComboBox,'collection-list')
        listed.setCurrentIndex(listed.findData('col_fixture_3'));wait(lambda:button(collection,_KO['text_041']).isEnabled());button(collection,_KO['text_041']).click()
        wait(lambda:collection.findChild(QComboBox,'candidate-face-c_fixture_1') is not None and not extension_state()['busy'])
        check('remaining collections reopen read-only with no selected face',field(collection,QComboBox,'candidate-face-c_fixture_1').currentData() is None and
              not field(collection,QCheckBox,'candidate-select-c_fixture_1').isChecked() and not field(collection,QPushButton,'collection-confirm').isEnabled())
        field(collection,QPushButton,'collection-discard').click();wait(lambda:not fixture.collections and not extension_state()['busy']);collection.reject()
        route('identity','identity')
        identity_click('[data-extension-action="identity-references"]');wait(lambda:dialog(_KO['text_022']) is not None and not extension_state()['busy'])
        refs=dialog(_KO['text_022']);labels='\n'.join(label.text() for label in refs.findChildren(QLabel))
        check('private reference manager distinguishes user and collected sources',_KO['text_042'] in labels and _KO['text_043'] in labels and 'PRIVATE FIXTURE COLLECTED NAME' in labels and 'https://example.invalid/PRIVATE-SOURCE-PAGE' in labels)
        refs.grab().save(str(out/'collected-reference-sources.png'));refs.reject()
        identity_click('[data-extension-action="identity-audit"]');wait(lambda:dialog(_KO['text_044']) is not None)
        audit=dialog(_KO['text_044']);audit_text=audit.findChildren(QTextEdit)[0].toPlainText()
        check('audit shows original and collection events with private query only native',all(event in audit_text for event in ('fixture_identity_enabled','identity_collect_enabled','collection_started','collection_finished','collection_confirmed','collection_discarded','PRIVATE FIXTURE QUERY ONE')))
        native_privacy('private audit contents stay outside public state and assistant');audit.grab().save(str(out/'collection-audit.png'));audit.reject()
        identity_click('[data-extension-action="identity-settings"]');wait(lambda:dialog(_KO['text_021']) is not None and not extension_state()['busy'])
        settings=dialog(_KO['text_021']);settings.findChild(QCheckBox,'identity-collect').setChecked(False);button(settings,_KO['text_014']).click()
        wait(lambda:not fixture.identity['collect_enabled'] and not extension_state()['busy'])
        check('collection disable removes collected references while retaining user reference',fixture.identity['enabled'] and [p['person_id'] for p in fixture.identity['persons']]==['person_fixture'] and window.photo_tasks.state['task_options'].get('identity') is None and
              any(_KO['text_045'] in label.text() for label in settings.findChildren(QLabel)))
        settings.reject()
        identity_click('[data-extension-action="identity-settings"]');wait(lambda:dialog(_KO['text_021']) is not None and not extension_state()['busy'])
        settings=dialog(_KO['text_021']);settings.findChild(QCheckBox,'identity-enabled').setChecked(False);button(settings,_KO['text_014']).click()
        wait(lambda:not fixture.identity['enabled'] and not extension_state()['busy']);check('confirmed disable removes all registered persons and all dependent features',fixture.identity['persons']==[] and not fixture.identity['collect_enabled'] and not fixture.identity['realtime_enabled'] and not fixture.identity['collected_realtime_enabled']);settings.reject()
        window.task_extensions.removeModel(json.dumps({'card_id':fixture.candidate['card_id'],'confirmed':True}));wait(lambda:not fixture.detectors and not extension_state()['busy'])
        check('registration removal distinguishes ONNX copy from retained original and download cache',
              _KO['text_046'] in extension_state()['message'] and _KO['text_047'] in extension_state()['message'])
        check('admin token only goes to loopback identity admin endpoints',all(r['token'] is None or r['path'].startswith('/api/v1/identity') for r in fixture.ext_requests))
        check('all collection mutation state and thumbnail requests carry native token',all(r['token']==fixture.token for r in fixture.ext_requests if r['path'].startswith('/api/v1/identity/collections')))
        check('native confirmations stay embedded and are individually reviewed',len(answered_questions)>=7 and all(row['embedded'] for row in answered_questions))
        mutations=[r for r in fixture.ext_requests if r['method']=='POST']
        check('all model and identity changes bind unique commands to the server',all(r['body'].get('expected_server_instance_id')==fixture.server_id and isinstance(r['body'].get('command_id'),str) for r in mutations) and len({r['body']['command_id'] for r in mutations})==len(mutations))
        window.resize(850,760);js('document.querySelector("#task-extensions-panel").scrollIntoView({block:"start"});return true');QTest.qWait(120)
        window.view.grab().save(str(out/'extensions-narrow.png'))
        check('narrow layout stays inside horizontal viewport',js('return document.documentElement.scrollWidth<=document.documentElement.clientWidth'))
        summary={'ok':True,'checks':checks,'requests':[{k:v for k,v in r.items() if k!='token'} for r in fixture.ext_requests],
                 'scope':'Synthetic HTTP/native UI only. No models, real faces, external LLM or production credentials.'}
        (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps({'ok':True,'checks':len(checks),'out':str(out)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'ok':False,'error':str(error),'checks':checks,
                  'requests':[{k:v for k,v in r.items() if k!='token'} for r in fixture.ext_requests]},ensure_ascii=False,indent=2))
        window.grab().save(str(out/'failure-window.png'))
        for index,d in enumerate(window.task_extensions._dialogs):
            if isValid(d):d.grab().save(str(out/('failure-dialog-'+str(index)+'.png')))
        raise
    finally:
        native_driver.stop();window.exit_approved=True
        window.close();QTest.qWait(150);fixture.close();token_path.unlink(missing_ok=True)
        for key,previous in previous_environment.items():
            if previous is None:os.environ.pop(key,None)
            else:os.environ[key]=previous


if __name__=='__main__':main()
