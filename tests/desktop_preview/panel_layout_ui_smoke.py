"""Resize the current Dockview panes and preserve drafts and saved layout.

Uses a disposable GET-only sample server and isolated app profile. No inference,
model download, physical camera/screen input or existing user window is used.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, QEvent, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from sample_server import ROOT, SampleServer

spec=importlib.util.spec_from_file_location('panel_layout_host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-dock-panels-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    fixture=SampleServer(out/'server');fixture.seed_configuration();fixture.seed_domains();fixture.seed_tasks();fixture.start()
    window=host.PreviewWindow(out/'profile',api_url=f'http://127.0.0.1:{fixture.port}')
    window.compatibility_client.close();window.resize(1500,1000);window.show();checks=[]

    def wait(predicate,seconds=15):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            QTest.qWait(30)
        raise AssertionError('Dockview pane condition timed out')

    def js(source):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+source+'})()}}catch(e){return {error:e.message}}})())',values.append)
        wait(lambda:bool(values),6);result=json.loads(values[0] or '{}')
        if result.get('error'):raise AssertionError(result['error'])
        return result.get('value')

    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        print(name+': '+str(bool(value)),flush=True)
        if not value:raise AssertionError(name)

    def state():return js('return EfantasPanels.snapshot();')
    def stored():return js('return EfantasPlatform.preferences.get(EfantasWorkbenchShell.snapshot().layoutKey);')
    def ready():return js('return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready;')
    def same_drafts():return js('return document.querySelector("#assistant-input").value==="PANEL_TEST_CHAT"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="PANEL_TEST_REQUEST";')

    def drag(pane,dx=0,dy=0):
        # Use the sash next to the actual live node, not removed legacy resizers.
        position=js('const pane='+json.dumps(pane)+';const selector={sidebar:"#workspace-sidebar",assistant:"#assistant-panel",workflow:"#workflow-progress"}[pane];const p=document.querySelector(selector).getBoundingClientRect();const rows=[...document.querySelectorAll("#workbench-dock .dv-sash")].map(e=>e.getBoundingClientRect()).filter(r=>r.width>0&&r.height>0&&((pane==="workflow"&&r.height<=12&&r.width>100)||(pane!=="workflow"&&r.width<=12&&r.height>100)));rows.sort((a,b)=>pane==="workflow"?Math.abs(a.y-p.top)-Math.abs(b.y-p.top):Math.abs(a.x-(pane==="sidebar"?p.right:p.left))-Math.abs(b.x-(pane==="sidebar"?p.right:p.left)));const r=rows[0];if(!r)throw Error("Visible Dockview sash missing");return {x:r.x+r.width/2,y:r.y+r.height/2};')
        zoom=window.view.zoomFactor();start=QPoint(round(position['x']*zoom),round(position['y']*zoom))
        receiver=window.view.focusProxy() or window.view
        def send(kind,point,button,buttons):
            QApplication.sendEvent(receiver,QMouseEvent(kind,QPointF(point),QPointF(receiver.mapToGlobal(point)),button,buttons,Qt.KeyboardModifier.NoModifier));QTest.qWait(40)
        send(QEvent.Type.MouseButtonPress,start,Qt.MouseButton.LeftButton,Qt.MouseButton.LeftButton)
        for i in range(1,6):send(QEvent.Type.MouseMove,start+QPoint(round(dx*i/5),round(dy*i/5)),Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseButtonRelease,start+QPoint(dx,dy),Qt.MouseButton.LeftButton,Qt.MouseButton.NoButton)
        QTest.qWait(400)

    def navigate(route):
        js('location.hash='+json.dumps(route)+';return true;');QTest.qWait(300)
        wait(lambda:js('return EfantasWorkbenchShell.snapshot().route==='+json.dumps(route)+';'))

    def dispose_window():
        # Match WorkspaceController._replace: closing destroys the page, but the
        # persistent profile belongs to the window and must also be released
        # before a new window opens the same storage path.
        window.exit_approved=True;window.close();window.deleteLater()
        QCoreApplication.sendPostedEvents(window,QEvent.Type.DeferredDelete)
        QTest.qWait(120)

    try:
        wait(ready)
        # A fresh layout starts with the lower pane closed; the fixture's running search opens it once its state arrives.
        wait(lambda: js('return document.querySelector(".lifecycle-bar")?.dataset.idle==="false"&&!document.querySelector("#workflow-progress").hidden;'))
        check('current wide layout uses Dockview with visible assistant and the execution pane a running search opened',state()['engine']=='dockview' and js('return !document.querySelector("#assistant-panel").hidden&&!document.querySelector("#workflow-progress").hidden;'))
        js('EfantasDesktop.photoTasks.setDraft("requestText","PANEL_TEST_REQUEST");const e=document.querySelector("#assistant-input");e.value="PANEL_TEST_CHAT";e.dispatchEvent(new Event("input",{bubbles:true}));return true;')
        initial=state()['actual'];before=initial['sidebar'];drag('sidebar',dx=70)
        check('pointer drag grows the live navigation pane',state()['actual']['sidebar']>before+40)
        before=state()['actual']['assistant'];drag('assistant',dx=-70)
        check('pointer drag grows the live assistant pane',state()['actual']['assistant']>before+40)
        before=state()['actual']['workflow'];drag('workflow',dy=-80)
        check('pointer drag grows the live execution pane',state()['actual']['workflow']>before+45)
        check('resizing preserves request and chat drafts',same_drafts())
        saved=stored();resized_actual=state()['actual']
        check('wide pane sizes are saved in the current versioned layout',saved.get('version')==2 and all(saved.get('sizes',{}).get(k,0)>0 for k in ('sidebar','assistant','activity')))
        check('saved layout excludes request text, chat and credentials',not any(value in json.dumps(saved) for value in ('PANEL_TEST_REQUEST','PANEL_TEST_CHAT','api_key','consent','password')))
        window.view.grab().save(str(out/'dockview-expanded.png'))
        js('document.querySelector("#workflow-toggle").click();return true;');QTest.qWait(120)
        check('lower pane can be folded with an accurate accessible state',js('return document.querySelector("#workflow-progress").hidden&&document.querySelector("#workflow-toggle").getAttribute("aria-expanded")==="false";'))
        js('document.querySelector("#workflow-toggle").click();return true;');QTest.qWait(120)
        check('reopening preserves the manually resized lower pane height',abs(state()['actual']['workflow']-resized_actual['workflow'])<=4)
        check('lower pane can be reopened with an accurate accessible state',js('return !document.querySelector("#workflow-progress").hidden&&document.querySelector("#workflow-toggle").getAttribute("aria-expanded")==="true";'))
        QTest.qWait(350);before_compact=stored();before_compact_actual=state()['actual'];window.resize(900,720);QTest.qWait(450)
        wait(lambda:js('return EfantasWorkbenchShell.snapshot().responsiveMode!=="wide";'))
        check('small window uses the current tab layout without horizontal overflow',js('return EfantasWorkbenchShell.snapshot().responsiveMode!=="wide"&&document.body.scrollWidth<=innerWidth+2;'))
        check('automatic compact fit preserves saved wide geometry',stored()==before_compact)
        js('EfantasWorkbenchShell.show("assistant",true);return true;');QTest.qWait(150)
        check('assistant remains explicitly accessible as a small-window panel',js('const e=document.querySelector("#assistant-panel"),r=e.getBoundingClientRect();return EfantasWorkbenchShell.snapshot().panels.includes("assistant")&&!e.hidden&&r.width>0&&r.height>0;'))
        check('responsive layout preserves drafts',same_drafts())
        window.resize(1500,1000);QTest.qWait(450);wait(lambda:js('return EfantasWorkbenchShell.snapshot().responsiveMode==="wide";'))
        check('wide return restores saved pane sizes',all(abs(state()['actual'][k]-before_compact_actual[k])<=4 for k in ('sidebar','assistant','workflow')))
        saved=stored();window.view.reload();QTest.qWait(500);wait(ready)
        check('pane layout survives reload',stored()==saved)
        dispose_window()
        window=host.PreviewWindow(out/'profile',api_url=f'http://127.0.0.1:{fixture.port}');window.compatibility_client.close();window.resize(1500,1000);window.show();wait(ready)
        check('pane layout survives closing and reopening the app',stored()==saved)
        for route in ('home','models','chain','configuration','search','monitor','results','tools','experiments','settings','progress'):
            navigate(route)
            check('no horizontal overflow in '+route,js('const m=document.querySelector("#main");return m.scrollWidth<=m.clientWidth+2&&document.body.scrollWidth<=innerWidth+2;'))
        navigate('settings');js('document.querySelector("[data-reset-panel-layout]").click();return true;');QTest.qWait(350)
        check('settings restores the current basic preset without losing live page nodes',js('return EfantasWorkbenchShell.snapshot().layoutPreset==="basic"&&document.querySelectorAll("#main").length===1&&document.querySelectorAll("#assistant-panel").length===1;'))
        check('reset restores proportional rather than legacy fixed pane sizes',abs(state()['actual']['sidebar']-initial['sidebar'])<=4 and abs(state()['actual']['workflow']-initial['workflow'])<=4)
        window.view.setZoomFactor(1.5);QTest.qWait(350)
        check('zoom keeps viewport boundaries intact',js('return document.body.scrollWidth<=innerWidth+2&&document.querySelector("#workbench-dock").getBoundingClientRect().bottom<=innerHeight+2;'))
        check('renderer has no errors',not window.page.console_errors)
        check('layout never sends a model or device command',not fixture.blocked and all(method=='GET' for method,path in fixture.requests))
    except Exception as error:
        diagnostic={}
        try:diagnostic=js('return {ready:!!globalThis.EfantasDesktop?.ready,shell:globalThis.EfantasWorkbenchShell?.snapshot(),url:location.href};')
        except Exception as diagnostic_error:diagnostic={'error':str(diagnostic_error)}
        checks.append({'name':'harness','ok':False,'error':str(error),'diagnostic':diagnostic,'console_errors':window.page.console_errors});window.view.grab().save(str(out/'failure.png'))
    finally:
        dispose_window();fixture.stop()
    report={'passed':all(row['ok'] for row in checks),'checks':checks,'scope':'Current Dockview, synthetic sample GET endpoints, isolated temporary profile; no external model/capture/device work.'}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':report['passed'],'checks':len(checks),'failures':[row for row in checks if not row['ok']]},ensure_ascii=False));return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
