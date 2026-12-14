"""Real app interpretation wait and review guidance, using synthetic HTTP only."""
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from analysis_locale_ui_smoke import LocaleFixture
from photo_tasks_fixture import ROOT


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--out',type=Path); args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-guidance-ui-'))
    out.mkdir(parents=True,exist_ok=True); profile=out/'profile';profile.mkdir(exist_ok=True)
    app=QApplication.instance() or QApplication([])
    image=QImage(640,480,QImage.Format.Format_RGB32);image.fill(QColor('#244c42'))
    source=out/'synthetic.jpg';assert image.save(str(source),'JPEG')
    token=out/'fixture.token';token.write_text('fixture_no_real_credentials');token.chmod(0o600)
    fixture=LocaleFixture(source.read_bytes(),source.read_bytes(),token).start()
    original_dispatch=fixture.dispatch; pending_gate=[None]; gates=[]
    def controlled_dispatch(method,target,headers,raw):
        result=original_dispatch(method,target,headers,raw)
        if method=='POST' and target=='/api/v1/tasks' and pending_gate[0] is not None:
            entered,release=pending_gate[0];pending_gate[0]=None;entered.set();release.wait(30)
        return result
    fixture.dispatch=controlled_dispatch
    spec=importlib.util.spec_from_file_location('guidance_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(profile,api_url=fixture.origin,allow_search=True)
    window.compatibility_client.close();window.resize(1280,900);window.show();checks=[]

    def wait(predicate, seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            QTest.qWait(25)
        raise AssertionError('Qt guidance condition did not become ready')
    def js(code):
        result=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',result.append)
        wait(lambda:bool(result),5);value=json.loads(result[0])
        if value.get('error'):raise AssertionError(value['error'])
        return value.get('value')
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def click(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled||e.getAttribute("aria-disabled")==="true")throw Error("unavailable control");e.click();return true;')
    def field(selector,value,event='input'):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("missing field");e.'+('checked' if isinstance(value,bool) else 'value')+'='+json.dumps(value)+';e.dispatchEvent(new Event('+json.dumps(event)+',{bubbles:true}));return true;')
    def state():return json.loads(window.photo_tasks.getState())
    try:
        wait(lambda:js('return !!window.EfantasDesktop?.ready;'))
        js('location.hash="#photo-tasks";return true;')
        wait(lambda:state()['connection']=='ready' and not window.photo_tasks.busy)
        window.photo_tasks._upload_input(str(source))
        wait(lambda:state()['input'] is not None and not window.photo_tasks.busy)
        for language in ('ko','en'):
            js('EfantasLocale.setLanguage('+json.dumps(language)+');return true;')
            request='Synthetic UI request '+language
            field('#photo-request-text',request)
            entered,release=threading.Event(),threading.Event();pending_gate[0]=(entered,release);gates.append(release)
            before=fixture.post_count('/api/v1/tasks')
            click('[data-photo-action=submit-text]');wait(lambda:entered.is_set() or state()['error'] is not None)
            if not entered.is_set():raise AssertionError('Interpretation rejected: '+json.dumps(state()['error'],ensure_ascii=False))
            wait(lambda:js('return !!document.querySelector("[data-photo-action=stop-interpretation-wait]");'))
            check(language+' interpreter state reaches the live app',state()['phase']=='interpreting' and js('return EfantasDesktop.photoTasks.snapshot().state.phase==="interpreting";'))
            wait(lambda:js('return document.querySelector("#connection-label")?.dataset.connectionState==="ready";'))
            check(language+' healthy analysis wins legacy endpoint failures in every shared label',js('const label=document.querySelector("#connection-label");return label.dataset.connectionState==="ready"&&!!label.querySelector(".status-dot")&&label.querySelector("[data-connection-summary]")?.dataset.state==="ok"&&document.querySelector("#footer-status").textContent===label.textContent;'))
            elapsed_selector='.lifecycle-interpretation-elapsed'
            elapsed_before=js('const e=document.querySelector('+json.dumps(elapsed_selector)+'),r=e?.getBoundingClientRect();return e&&!e.hidden&&r.width>0&&r.height>0&&r.top>=0&&r.bottom<=innerHeight&&/[0-9]+/.test(e.textContent)?e.textContent:null;')
            check(language+' elapsed time and wait-only explanation are visible',bool(elapsed_before) and js('return document.querySelector(".pt-interpreting").textContent.includes(EfantasLocale.t("analysis.request.wait_note"));'))
            wait(lambda:js('return document.querySelector('+json.dumps(elapsed_selector)+')?.textContent!=='+json.dumps(elapsed_before)+';'),3)
            check(language+' elapsed clock advances while the response is pending',js('const e=document.querySelector('+json.dumps(elapsed_selector)+');return !!e&&e.textContent!=='+json.dumps(elapsed_before)+';'))
            check(language+' stop waiting remains visible outside the scrolling editor',js('const e=document.querySelector("[data-lifecycle=wait]"),r=e?.getBoundingClientRect();return !!e&&!e.hidden&&r.top>=0&&r.bottom<innerHeight&&r.width>0;'))
            window.view.grab().save(str(out/('interpretation-'+language+'.png')))
            js('location.hash="#settings";return true;')
            wait(lambda:js('return !!document.querySelector("#local-llm");'))
            check(language+' waiting can be stopped while checking LLM settings',js('const e=document.querySelector("[data-lifecycle=wait]");return !!e&&!e.hidden;'))
            js('location.hash="#photo-tasks";return true;')
            wait(lambda:js('return !!document.querySelector("#photo-request-text");'))
            check(language+' route changes preserve the in-flight draft without a second request',js('return EfantasDesktop.photoTasks.snapshot().draft.requestText==='+json.dumps(request)+';') and fixture.post_count('/api/v1/tasks')==before+1)
            click('[data-lifecycle=wait]')
            wait(lambda:not window.photo_tasks.busy and state()['phase']=='request')
            check(language+' stop wait preserves input and unsent request',state()['input'] is not None and js('return EfantasDesktop.photoTasks.snapshot().draft.requestText==='+json.dumps(request)+';'))
            release.set();QTest.qWait(100)
            check(language+' late reply cannot create a task or execute a run',state()['task'] is None and fixture.post_count('/api/v1/tasks')==before+1 and fixture.post_count('/api/v1/runs')==0)
            click('[data-photo-action=submit-text]')
            wait(lambda:state()['task'] is not None and not window.photo_tasks.busy)
            wait(lambda:js('return !!document.querySelector("#photo-confirm-hint");'))
            check(language+' mandatory review reason is shown beside the blocked plan action',js('const e=document.querySelector("[data-photo-action=confirm-task]");return e.getAttribute("aria-disabled")==="true"&&document.querySelector("#photo-confirm-hint").textContent===EfantasLocale.t("analysis.confirm.required_hint");'))
            check(language+' a second explicit interpretation creates no plan automatically',fixture.post_count('/api/v1/tasks')==before+2 and fixture.post_count('/api/v1/plans')==0)
            field('#photo-confirm-task',True,'change')
            wait(lambda:js('return !document.querySelector("#photo-confirm-hint");'))
            check(language+' explicit review enables the plan action without creating one',js('return document.querySelector("[data-photo-action=confirm-task]").getAttribute("aria-disabled")!=="true";') and fixture.post_count('/api/v1/plans')==0)
            # Reset remains an explicit user action; keep the same local input.
            window.photo_tasks.resetDraft();window.photo_tasks._upload_input(str(source))
            wait(lambda:state()['input'] is not None and not window.photo_tasks.busy)
        # The same real native host must dismiss the wait controls when its
        # transport closes. A stale LLM response cannot revive them afterwards.
        field('#photo-request-text','Synthetic disconnected interpretation')
        entered,release=threading.Event(),threading.Event();pending_gate[0]=(entered,release);gates.append(release)
        click('[data-photo-action=submit-text]');wait(lambda:entered.is_set())
        wait(lambda:js('return !!document.querySelector("[data-photo-action=stop-interpretation-wait]");'))
        window._transport_changed('failed','Synthetic transport closed.')
        wait(lambda:js('const button=document.querySelector("[data-lifecycle=wait]");return !!button&&button.hidden&&!document.querySelector("[data-photo-action=stop-interpretation-wait]");'))
        check('transport loss hides both the global wait button and elapsed clock',js('const elapsed=document.querySelector(".lifecycle-interpretation-elapsed");return !!elapsed&&elapsed.hidden&&!document.querySelector(".pt-interpreting");'))
        check('transport loss clears native interpretation state',state()['phase']!='interpreting' and not window.photo_tasks.busy)
        release.set();QTest.qWait(120)
        check('a response after transport loss cannot restore the task or wait controls',state()['task'] is None and js('return !document.querySelector("[data-photo-action=stop-interpretation-wait]");') and fixture.post_count('/api/v1/runs')==0)
        report={'passed':True,'checks':checks,'task_posts':fixture.post_count('/api/v1/tasks'),'plan_posts':fixture.post_count('/api/v1/plans'),'run_posts':fixture.post_count('/api/v1/runs'),'scope':'Actual PreviewWindow, shipped JS and Qt/WebChannel/native, isolated synthetic HTTP and generated JPEG. No real model, cloud, device, camera, screen capture or user settings.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':True,'checks':len(checks)}))
    except BaseException as error:
        (out/'failure-state.json').write_text(json.dumps({'state':state(),'controller':js('return window.EfantasDesktop?.photoTasks?.snapshot();'),'requests':fixture.requests},ensure_ascii=False,indent=2)+'\n');window.view.grab().save(str(out/'failure.png'))
        (out/'summary.json').write_text(json.dumps({'passed':False,'checks':checks,'error':str(error)},ensure_ascii=False,indent=2)+'\n');raise
    finally:
        for gate in gates:gate.set()
        window.exit_approved=True;window.close();QTest.qWait(100);fixture.close();token.unlink(missing_ok=True);app.processEvents()


if __name__=='__main__':main()
