"""Actual app connection facts, busy input shortcuts and transport loss; synthetic only."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'connection_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
from PySide6.QtGui import QColor,QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from photo_tasks_fixture import PhotoFixture,ROOT


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-connection-ui-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([])
    image=QImage(320,240,QImage.Format.Format_RGB32);image.fill(QColor('#326257'))
    source=out/'synthetic.jpg';assert image.save(str(source),'JPEG')
    fixture=PhotoFixture(source.read_bytes()).start();original=fixture.dispatch;gate=threading.Event();entered=threading.Event()
    holding=[False]
    def dispatch(method,target,headers,raw):
        result=original(method,target,headers,raw)
        if method=='GET' and target in ('/api/home','/api/state'):
            return fixture.error('not_found','Synthetic v1-only server; no legacy endpoint.')
        if method=='POST' and target=='/api/v1/tasks' and holding[0]:
            entered.set();gate.wait(20)
        return result
    fixture.dispatch=dispatch
    spec=importlib.util.spec_from_file_location('connection_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=fixture.origin,allow_search=True)
    window.compatibility_client.close();window.resize(1440,900);window.show();checks=[];closed=False
    def wait(predicate,seconds=18):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if predicate():return
            QTest.qWait(30)
        raise AssertionError('condition timed out')
    def js(code):
        result=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',result.append)
        wait(lambda:bool(result),5);value=json.loads(result[0])
        if value.get('error'):raise AssertionError(value['error'])
        return value.get('value')
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def state():return json.loads(window.photo_tasks.getState())
    def settled(code,seconds=5):
        # The page value once it holds (or at the deadline), so a failing check keeps its own name.
        try:wait(lambda:js(code),seconds)
        except AssertionError:pass
        return js(code)
    def route(name):
        js('location.hash='+json.dumps('#'+name)+';return true;');QTest.qWait(90)
    try:
        wait(lambda:js('return !!window.EfantasDesktop?.ready;'))
        wait(lambda:state()['connection']=='ready' and not window.photo_tasks.busy)
        wait(lambda:js('return EfantasDesktop.provider.snapshot().connectionReason==="unsupported_endpoint";'))
        for language in ('ko','en'):
            js('EfantasLocale.setLanguage('+json.dumps(language)+');return true;');route('connections')
            check(language+' v1-only server remains connected on the device page',js('const p=document.querySelector(".setup-connected");return !!p&&document.querySelector("#connection-label").dataset.connectionState==="ready"&&document.querySelector(".setup-analysis-next [role=status]").textContent===document.querySelector("#footer-status").textContent;'))
            window.photo_tasks.allow_search=False;window.photo_tasks._emit();QTest.qWait(100)
            check(language+' analysis permission change does not promise starting analysis',js('return !!document.querySelector(".setup-analysis-next")&&document.querySelector(".setup-analysis-next h2").textContent===EfantasLocale.t("workbench.next_permission_title");'))
            # The blocked input button names the fix; its notice action opens Device connection with the permission
            # step focused, and that step offers the reconnect and the connection options. Nothing is clicked there.
            route('photo-tasks')
            js('document.querySelector("[data-photo-action=choose-input],[data-photo-action=choose-image]").click();return true;')
            wait(lambda:js('return !document.querySelector("#action-notice").hidden;'))
            check(language+' a missing permission names its fix',js('return document.querySelector("#action-notice-message").textContent===EfantasLocale.t("analysis.guard.permission")&&document.querySelector("#action-notice-action").textContent===EfantasLocale.t("analysis.guard.permission_action");'))
            js('document.querySelector("#action-notice-action").click();return true;')
            check(language+' the fix opens Device connection with the permission step focused',settled('return location.hash==="#connections"&&document.activeElement?.id==="connection-permission";'))
            check(language+' the permission step offers the reconnect and the connection options',js('const b=document.querySelector("#connection-permission");return b.dataset.psState==="todo"&&b.dataset.psCurrent==="true"&&!!b.querySelector("[data-connection-permission=reconnect]")&&!!b.querySelector("[data-connection-action=advanced]")&&document.querySelector("#connection-step-device").dataset.psState==="done";'))
            window.photo_tasks.allow_search=True;window.photo_tasks._emit();QTest.qWait(60)
            check(language+' the permission step is done once analysis requests are allowed',settled('const b=document.querySelector("#connection-permission");return !!b&&b.dataset.psState==="done"&&!b.hasAttribute("data-ps-current")&&!b.querySelector("[data-connection-permission]");'))
            window.connection_client.received(True,'Synthetic health diagnostic',{'mode':'edge','device':{'last_error':_KO['text_001']}})
            js('document.querySelectorAll(".setup-advanced").forEach(e=>e.open=true);return true;');QTest.qWait(60)
            check(language+' app-created health fallbacks follow the UI language and raw error stays intact',js(('const e=document.querySelector(".connection-health");return !!e&&e.textContent.includes(EfantasLocale.t("connection_view.health_unknown"))&&e.textContent.includes(EfantasLocale.t("connection_view.health_no_record"))&&e.textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ');')))
            route('home')
            check(language+' home card shares the toolbar observation',js('return document.querySelector("[data-key=workbench-connection]").textContent.includes(document.querySelector("#footer-status").textContent);'))
        route('photo-tasks');window.photo_tasks._upload_input(str(source));wait(lambda:state()['input'] and not window.photo_tasks.busy)
        js('const e=document.querySelector("#photo-request-text");e.value="Keep my synthetic request";e.dispatchEvent(new Event("input",{bubbles:true}));return true;')
        holding[0]=True;js('document.querySelector("[data-photo-action=submit-text]").click();return true;');wait(entered.is_set)
        before_input=state()['input']['input_id'];before_kind=js('const d=EfantasDesktop.photoTasks.snapshot().draft;return [d.inputMode,d.sessionKind,d.requestText];')
        route('home');js('document.querySelector("[data-workbench-input=camera]").click();return true;')
        wait(lambda:js('return location.hash==="#photo-tasks"&&!document.querySelector("#toast").hidden;'))
        check('busy Home shortcut opens the active analysis and shows a reason',js('return document.querySelector("#toast").textContent===EfantasLocale.t("workbench.input_busy");'))
        check('busy shortcut preserves original input kind, file and draft',state()['input']['input_id']==before_input and js('const d=EfantasDesktop.photoTasks.snapshot().draft;return JSON.stringify([d.inputMode,d.sessionKind,d.requestText])===JSON.stringify('+json.dumps(before_kind)+');'))
        window.photo_tasks.stopWaitingForInterpretation();gate.set();holding[0]=False;wait(lambda:not window.photo_tasks.busy)
        check('no shortcut starts a capture, plan or run',fixture.post_count('/api/v1/sessions')==0 and fixture.post_count('/api/v1/plans')==0 and fixture.post_count('/api/v1/runs')==0)
        route('settings');fixture.close();closed=True;window.api_client.refresh()
        wait(lambda:js('return EfantasDesktop.provider.snapshot().connectionReason==="transport_error"&&document.querySelector("#connection-label").dataset.connectionState==="off";'))
        for name in ('settings','connections','home'):
            route(name)
            check(name+' does not show stale ready after the server socket closes',js('return document.querySelector("#connection-label").dataset.connectionState==="off"&&document.querySelector("#footer-status").textContent===EfantasLocale.t("connection.summary.off");'))
        check('disconnected home card agrees with the footer',js('return document.querySelector("[data-key=workbench-connection]").textContent.includes(EfantasLocale.t("connection.summary.off"));'))
        window.view.grab().save(str(out/'connection-lost.png'))
        report={'passed':True,'checks':checks,'requests':fixture.requests,'scope':'Actual PreviewWindow, ephemeral loopback PhotoFixture, generated image, temporary app settings. No real LLM/model/cloud/camera/capture/production server.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':True,'checks':len(checks)}))
    except BaseException as error:
        window.view.grab().save(str(out/'failure.png'));(out/'summary.json').write_text(json.dumps({'passed':False,'checks':checks,'error':str(error),'photo':state(),'provider':js('return window.EfantasDesktop?.provider.snapshot();')},ensure_ascii=False,indent=2)+'\n');raise
    finally:
        gate.set();window.exit_approved=True;window.close();QTest.qWait(80)
        if not closed:fixture.close()
        app.processEvents()

if __name__=='__main__':main()
