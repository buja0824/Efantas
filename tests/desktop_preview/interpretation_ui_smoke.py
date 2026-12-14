"""Keep a real app interpretation alive across a failed legacy background poll."""
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from analysis_locale_ui_smoke import LocaleFixture
from photo_tasks_fixture import ROOT


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=(args.out or Path(tempfile.mkdtemp(prefix='efantas-interpretation-'))).resolve();out.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([])
    image=QImage(64,48,QImage.Format.Format_RGB32);image.fill(QColor('#244c42'))
    source=out/'synthetic.jpg';assert image.save(str(source),'JPEG')
    token=out/'fixture.token';token.write_text('synthetic_only');token.chmod(0o600)
    fixture=LocaleFixture(source.read_bytes(),source.read_bytes(),token).start()
    original=fixture.dispatch;entered=threading.Event();release=threading.Event();poll_release=threading.Event();fail_polls=[False]
    common_release=threading.Event();fail_common=[False]
    def dispatch(method,target,headers,raw):
        if fail_polls[0] and method=='GET' and target in ('/api/home','/api/state'):
            poll_release.wait(20)
        if fail_common[0] and method=='GET' and target.startswith('/api/v1/runs'):
            common_release.wait(20)
        result=original(method,target,headers,raw)
        if method=='POST' and target=='/api/v1/tasks':
            entered.set();release.wait(20)
        return result
    fixture.dispatch=dispatch
    spec=importlib.util.spec_from_file_location('interpretation_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(out/'profile',api_url=fixture.origin,allow_search=True)
    window.compatibility_client.close();window.resize(1280,900);window.show();checks=[];statuses=[]
    window.api_client.connectionChanged.connect(lambda raw:statuses.append(json.loads(raw)))
    def wait(predicate,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            QTest.qWait(30)
        raise AssertionError('Interpretation UI condition did not become ready')
    def js(code):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',values.append)
        wait(lambda:bool(values),5);value=json.loads(values[0])
        if value.get('error'):raise AssertionError(value['error'])
        return value.get('value')
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def click(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled||e.getAttribute("aria-disabled")==="true")throw Error("unavailable control");e.click();return true;')
    try:
        wait(lambda:js('return !!window.EfantasDesktop?.ready;'))
        js('location.hash="#photo-tasks";EfantasLocale.setLanguage("en");return true;')
        wait(lambda:window.photo_tasks.state['connection']=='ready' and not window.photo_tasks.busy)
        window.photo_tasks._upload_input(str(source));wait(lambda:window.photo_tasks.state['input'] is not None and not window.photo_tasks.busy)
        wait(lambda:js('return !!document.querySelector("#photo-request-text");'))
        js('const e=document.querySelector("#photo-request-text");e.value="Count people in this photo";e.dispatchEvent(new Event("input",{bubbles:true}));return true;')
        click('[data-photo-action=submit-text]');wait(entered.is_set)
        epoch=window.photo_tasks._epoch;input_id=window.photo_tasks.state['input']['input_id']
        check('one explicit request is pending without an automatic plan',fixture.post_count('/api/v1/tasks')==1 and fixture.post_count('/api/v1/plans')==0)
        wait(lambda:window.api_client.batch is None)
        fail_polls[0]=True;original_get=window.api_client.network.get
        def short_poll(request):
            if request.url().path() in ('/api/home','/api/state'):request.setTransferTimeout(100)
            return original_get(request)
        with patch.object(window.api_client.network,'get',side_effect=short_poll):
            window.api_client.refresh()
            wait(lambda:any(value.get('reason')=='transport_error' for value in statuses))
        check('real legacy timeout leaves the transport available',window.api_client.transport_available and not window.transport_failed)
        check('interpretation and callback epoch survive the failed poll',window.photo_tasks.state['phase']=='interpreting' and window.photo_tasks.busy and window.photo_tasks._epoch==epoch)
        check('the existing input and request remain unchanged',window.photo_tasks.state['input']['input_id']==input_id and window.photo_tasks.state['request_text']=='Count people in this photo')
        check('the app retains a working wait-only stop control',js('const e=document.querySelector("[data-lifecycle=wait]");return !!e&&!e.hidden&&!!document.querySelector("[data-photo-action=stop-interpretation-wait]");'))
        wait(lambda:'runs' not in window.photo_tasks._requests)
        fail_common[0]=True;original_common_get=window.photo_tasks.network.get
        def short_common_poll(request):
            if request.url().path()=='/api/v1/runs':request.setTransferTimeout(100)
            return original_common_get(request)
        with patch.object(window.photo_tasks.network,'get',side_effect=short_common_poll):
            window.photo_tasks.refresh()
            wait(lambda:(window.photo_tasks.state.get('error') or {}).get('code')=='connection_failed')
        check('a real common-API poll timeout also keeps the same interpretation',window.photo_tasks.state['phase']=='interpreting' and window.photo_tasks.busy and window.photo_tasks._epoch==epoch)
        check('common-API poll failure leaves the wait-only stop usable',js('const e=document.querySelector("[data-lifecycle=wait]");return !!e&&!e.hidden&&!!document.querySelector("[data-photo-action=stop-interpretation-wait]");'))
        before=js('return document.querySelector(".pt-interpreting [data-photo-interpretation-elapsed]")?.textContent;')
        check('elapsed value is still visible',bool(before))
        wait(lambda:js('return document.querySelector(".pt-interpreting [data-photo-interpretation-elapsed]")?.textContent!=='+json.dumps(before)+';'),3)
        check('elapsed value advances without resubmitting',fixture.post_count('/api/v1/tasks')==1)
        fail_polls[0]=False;fail_common[0]=False;poll_release.set();common_release.set();release.set()
        wait(lambda:window.photo_tasks.state['task'] is not None and not window.photo_tasks.busy)
        wait(lambda:js('return EfantasDesktop.photoTasks.snapshot().state.phase==="confirm";'))
        check('the original delayed answer reaches request review',window.photo_tasks.state['phase']=='confirm' and not window.photo_tasks.state['task_confirmed'])
        check('the task is not retried, planned or run automatically',fixture.post_count('/api/v1/tasks')==1 and fixture.post_count('/api/v1/plans')==0 and fixture.post_count('/api/v1/runs')==0)
        check('the wait-only controls disappear after the answer',js('return !document.querySelector("[data-photo-action=stop-interpretation-wait]")&&document.querySelector("[data-lifecycle=wait]").hidden;'))
        window.view.grab().save(str(out/'completed-request-review.png'))
        result={'passed':True,'checks':checks,'task_posts':1,'plan_posts':0,'run_posts':0,'scope':'Actual Qt/WebChannel app, generated JPEG, real QNetworkReply background timeout and synthetic local interpretation only. No external LLM, camera, capture or production connection.'}
        (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':True,'checks':len(checks)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed':False,'checks':checks,'error':str(error)},ensure_ascii=False,indent=2)+'\n');raise
    finally:
        release.set();poll_release.set();common_release.set();window.exit_approved=True;window.close();QTest.qWait(80);fixture.close();token.unlink(missing_ok=True)


if __name__=='__main__':main()
