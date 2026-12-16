"""Integrated Qt panes, guidance and motion against a synthetic server.

No real credentials, model inference, camera pixels or external requests.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'inline_workspace_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QFileDialog, QLineEdit, QTabWidget
from PySide6.QtWebEngineCore import QWebEngineScript
from photo_tasks_fixture import ROOT
from task_extensions_ui_smoke import ExtensionsFixture


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-inline-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);image=QImage(320,240,QImage.Format.Format_RGB32);image.fill(QColor('#315b6a'))
    assert image.save(str(out/'synthetic-input.jpg'),'JPEG')
    token=out/'synthetic-token';token.write_text('SMOKE_SYNTHETIC_TOKEN_NO_REAL_CREDENTIAL');token.chmod(0o600)
    fixture=ExtensionsFixture((out/'synthetic-input.jpg').read_bytes(),(out/'synthetic-input.jpg').read_bytes(),token).start()
    spec=importlib.util.spec_from_file_location('inline_workspace_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=fixture.origin,allow_search=True)
    loaded=[];window.view.loadFinished.connect(loaded.append)
    rejection=QWebEngineScript();rejection.setName('test-only-async-error-diagnostics')
    rejection.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    rejection.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    rejection.setSourceCode('globalThis.testAsyncErrors=[];addEventListener("unhandledrejection",e=>testAsyncErrors.push(String(e.reason?.stack||e.reason)));')
    window.page.scripts().insert(rejection)
    window.compatibility_client.close();window.resize(1440,960);window.show();checks=[]
    panes=window._efantas_inline_dialog_host
    def wait(predicate,seconds=15):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            QTest.qWait(35)
        raise AssertionError('condition timeout')
    def js(code):
        result=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',result.append)
        wait(lambda:bool(result),5);data=json.loads(result[0]) if result[0] else {}
        if data.get('error'):raise AssertionError(data['error'])
        return data.get('value')
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        print(name+': '+str(bool(ok)),flush=True)
        if not ok:raise AssertionError(name)
    def posts():return sum(r['method']=='POST' for r in fixture.requests)+sum(r['method']=='POST' for r in fixture.ext_requests)
    def reject_all():
        while panes.entries:panes.entries[-1]['dialog'].reject()
        QTest.qWait(60)
    try:
        wait(lambda:bool(loaded));check('local app document loads',loaded[-1])
        wait(lambda:js('return !!window.EfantasDesktop?.ready&&!!window.EfantasAssistantGuide'))
        wait(lambda:window.photo_tasks.state.get('connection')=='ready' and not window.photo_tasks.busy)
        check('guidance starts folded without auto-opening settings',not panes.entries and js('return !EfantasAssistantGuide.enabled()'))
        js('document.querySelector("#step-menu-toggle").click();document.querySelector("#step-menu [data-guide-toggle]").click();return true')
        wait(lambda:js('return !!document.querySelector("#assistant-guide")'))
        check('guided first step offers LLM connection',js('return document.querySelector("#assistant-guide [data-guide-step]").dataset.guideStep==="llm"'))
        js('document.querySelector("#assistant-guide [data-guide-step]").click();return true')
        wait(lambda:len(panes.entries)==1)
        dialog=panes.entries[-1]['dialog'];tabs=dialog.findChild(QTabWidget,'llm-connection-method')
        check('LLM connection exposes API local MCP and how-to-connect tabs',tabs is not None and tabs.count()==4 and all(word in tabs.tabText(i) for i,word in enumerate([_KO['text_001'],_KO['text_002'],'MCP'])) and tabs.widget(3).objectName()=='llm-connection-help')
        check('LLM configuration is a native child in the main window',not dialog.isWindow() and dialog.isVisible() and window.isAncestorOf(panes) and panes.currentWidget() is panes.entries[-1]['frame'])
        marker='SYNTHETIC_PASSWORD_FIELD_ONLY'
        key=dialog.findChild(QLineEdit,'chat-key');key.setText(marker)
        check('API key uses a password field',key.echoMode()==QLineEdit.EchoMode.Password)
        check('native key is absent from page text and DOM',js('return !document.documentElement.outerHTML.includes('+json.dumps(marker)+')'))
        before=posts();tabs.setCurrentIndex(1);QTest.qWait(200)
        check('local tab shows selection without starting a model',dialog.findChild(QLineEdit,'chat-key') is key and posts()==before and dialog.findChild(QTabWidget,'llm-connection-method').currentIndex()==1)
        check('local model chooser appears under LLM connection',tabs.widget(1).findChild(QComboBox,'local-connection-model') is not None)
        window.grab().save(str(out/'llm-connection-inline.png'))
        reject_all();check('cancelling returns to the same live workspace',panes.currentWidget() is panes.workspace and window.isEnabled())
        js('document.querySelector("#assistant-guide [data-guide-skip]").click();return true');QTest.qWait(100)
        check('guide can continue without an external API',js('return document.querySelector("#assistant-guide [data-guide-step]").dataset.guideStep==="input"'))
        current=js('return EfantasAssistantGuide.binding(EfantasDesktop.photoTasks.snapshot())')
        before=posts()
        js('return EfantasAssistantGuide.applyProposal('+json.dumps({'step':'input','reason':_KO['text_003'],'binding':current})+')')
        wait(lambda:js('return location.hash==="#photo-tasks"'))
        check('a guided proposal reveals input without uploading or executing',posts()==before and js('return !!document.querySelector("[data-photo-action=choose-input],[data-photo-action=choose-image]")'))
        stale=dict(current,server_instance_id='different-synthetic-server')
        check('a proposal from another server is blocked',js('return EfantasAssistantGuide.applyProposal('+json.dumps({'step':'run','reason':'stale fixture','binding':stale})+')')=='blocked' and posts()==before)
        window.open_settings()
        wait(lambda:js('return !!document.querySelector("#app-motion-enabled")'))
        check('in-app settings include an animation switch',js('return document.querySelector("#app-motion-enabled").getAttribute("role")==="switch"') and not panes.entries)
        js('const e=document.querySelector("#app-motion-enabled");e.checked=false;e.dispatchEvent(new Event("change",{bubbles:true}));return true')
        wait(lambda:js('return document.body.dataset.motion==="off"&&EfantasAppSettings.snapshot().motion===false'))
        check('saved animation preference updates renderer',js('return document.body.dataset.motion==="off"&&EfantasAppSettings.snapshot().motion===false'))
        for role in ('beginner','general','developer','researcher'):
            js('EfantasDesktop.workspace.select('+json.dumps(role)+');return true');QTest.qWait(160)
            check(role+' layout changes keep the app usable',js('return document.body.dataset.workspace==='+json.dumps(role)+'&&!!document.querySelector("#main .page-heading")&&!document.querySelector("#main").classList.contains("motion-enter")'))
        def cancel_picker():
            check('file selection is embedded too',isinstance(panes.entries[-1]['dialog'],QFileDialog) and not panes.entries[-1]['dialog'].isWindow())
            panes.entries[-1]['dialog'].reject()
        QTimer.singleShot(150,cancel_picker)
        check('file cancel returns no path',window.inline_module.get_open_file_name(window,_KO['text_004'])==('',''))
        check('only the app window remains visible',all(w is window or w.windowType().name=='ToolTip' for w in app.topLevelWidgets() if w.isVisible()))
        check('navigation and inline setup perform no POST',posts()==0)
        check('renderer reports no console errors',not window.page.console_errors)
        window.grab().save(str(out/'inline-workspace.png'))
    except Exception as exc:
        diagnostic=js('return {ready:!!globalThis.EfantasDesktop?.ready,host:globalThis.EfantasHost,platform:Object.keys(globalThis.EfantasPlatform||{}),guide:!!globalThis.EfantasAssistantGuide,transport:!!globalThis.qt?.webChannelTransport,channel:typeof globalThis.QWebChannel,asyncErrors:globalThis.testAsyncErrors}')
        checks.append({'name':'harness','ok':False,'error':str(exc),'console_errors':window.page.console_errors,'diagnostic':diagnostic});print(str(exc),window.page.console_errors,diagnostic,flush=True);window.grab().save(str(out/'failure.png'))
    finally:
        reject_all();window.close();QTest.qWait(120);fixture.close()
    result={'passed':all(c['ok'] for c in checks),'checks':checks,'post_count':posts(),'external_requests':0,'output':str(out)}
    (out/'inline-workspace-ui-smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({'passed':result['passed'],'checks':len(checks),'failures':[c for c in checks if not c['ok']]},ensure_ascii=False),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
