"""Actual pointer/keyboard camera disclosures and first-run spacing.

Uses advertised synthetic A/B sources. Local capture selection is recorded by a
renderer stub; no physical camera, screen, frame upload or model is opened.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from photo_tasks_fixture import ROOT
from sources_chrome_ui_smoke import CameraFixture


class InputFixture(CameraFixture):
    def dispatch(self,method,path,headers,body):
        status,response=super().dispatch(method,path,headers,body)
        if path=='/api/v1/capabilities' and status==200:
            response['data']['sessions']={'kinds':['camera','screen'],'screen_modes':['full','window','region'],
                                           'app_capture':{'supported':True}}
        return status,response


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=False)
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    spec=importlib.util.spec_from_file_location('input_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    fixture=InputFixture(b'').start()
    window=host.PreviewWindow(args.out/'profile',api_url=fixture.origin,allow_search=True)
    window.compatibility_client.close();window.resize(1440,960);window.show()
    welcome=None;checks=[];failure=None
    def wait(test,seconds=12):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if test():return
            QTest.qWait(25)
        raise AssertionError('Input disclosure UI timed out')
    def js(code,target=None):
        values=[];(target or window).page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',values.append)
        wait(lambda:bool(values),5);data=json.loads(values[0] or '{}')
        if data.get('error'):raise AssertionError(data['error'])
        return data.get('value')
    def check(name,ok,observed=None):
        checks.append({'name':name,'ok':bool(ok),'observed':observed})
        if not ok:raise AssertionError(name)
    def click(selector,target=None):
        target=target or window
        locate=('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled)throw Error("Missing/disabled input control");'
            'EfantasPaneNavigation.reveal(e,{highlight:false,block:"center"});'
            'const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=document.elementFromPoint(x,y);'
            'if(!r.width||!r.height||!h||!(h===e||e.contains(h)))throw Error("Input control unreachable");return {x,y}')
        # A language or theme change redraws the page a moment later. Press only once the control has stopped moving,
        # or the press lands on whatever took its place.
        p=js(locate,target)
        for _ in range(10):
            QTest.qWait(120)
            q=js(locate,target)
            if abs(q['x']-p['x'])<1 and abs(q['y']-p['y'])<1:break
            p=q
        else:raise AssertionError('Input control kept moving: '+selector)
        z=target.view.zoomFactor()
        QTest.mouseClick(target.view.focusProxy() or target.view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(p['x']*z),round(p['y']*z)))
        QTest.qWait(100)
    def open_device_source():
        # The device camera chooser sits in the folded section for device search; a person opens that first.
        if not js('return document.querySelector("[data-key=legacy-device-source]").open'):
            click('[data-key="legacy-device-source"] > summary')
            wait(lambda:js('return document.querySelector("[data-key=legacy-device-source]").open'))
    def route(name):
        js('EfantasWorkbenchShell.open('+json.dumps(name)+');return true')
        wait(lambda:js('return location.hash==='+json.dumps('#'+name)));QTest.qWait(120)
    try:
        wait(lambda:js('return !!globalThis.EfantasWorkbenchShell?.snapshot().ready'))
        wait(lambda:window.source_client.inline_phase=='ready')
        for language in ('ko','en'):
            js('EfantasLocale.setLanguage('+json.dumps(language)+');return true')
            for theme in ('light','dark'):
                js('EfantasWorkbenchTheme.set('+json.dumps(theme)+');return true')
                route('connections')
                check(language+' '+theme+' camera menu starts compact with an explicit chevron',js('const d=document.querySelector(".source-camera-dropdown");return !!d&&!d.open&&d.querySelector(".input-dropdown-chevron").textContent==="▼"&&d.querySelectorAll("[data-source-select]").length===3'))
                before=window.source_client.selection
                open_device_source()
                click('.source-camera-dropdown > summary')
                check(language+' '+theme+' opening camera menu changes no input',window.source_client.selection==before and js('return document.querySelector(".source-camera-dropdown").open'))
                check(language+' '+theme+' unavailable camera remains disabled',js('return document.querySelector("[data-source-select=\\"2\\"]").disabled'))
                click('[data-source-select="1"]')
                wait(lambda:window.source_client.selection and window.source_client.selection['source_id']=='camera:B')
                check(language+' '+theme+' chosen camera appears in collapsed selector',js('const d=document.querySelector(".source-camera-dropdown");return !d.open&&d.querySelector("summary").textContent.includes("Camera B <USB>")'))
                check(language+' '+theme+' selection keeps focus on the chooser',js('return document.activeElement===document.querySelector(".source-camera-dropdown summary")'))
                QTest.keyClick(window.view.focusProxy() or window.view,Qt.Key.Key_Space)
                wait(lambda:js('return document.querySelector(".source-camera-dropdown").open'))
                check(language+' '+theme+' keyboard can reopen the selector',True)
                click('.source-camera-dropdown > summary')
        route('progress')
        # The input list fills in after the page itself; judge the menu once all four inputs are listed.
        wait(lambda:js('return document.querySelectorAll(".prompt-inputs [data-prompt-input]").length===4'))
        menu=js('return {open:document.querySelector(".prompt-inputs").open,inputs:document.querySelectorAll("[data-prompt-input]").length}')
        check('request input menu is compact rather than showing four large rows',not menu['open'] and menu['inputs']==4,menu)
        click('#prompt-request');QTest.keyClicks(window.view.focusProxy() or window.view,'Keep this camera request')
        click('.prompt-inputs > summary');click('[data-prompt-input="0"]')
        wait(lambda:window.source_client.selection['source_id']=='camera:A')
        check('request chooser changes camera B to A and retains request draft',js('return !document.querySelector(".prompt-inputs").open&&document.querySelector("#prompt-request").value==="Keep this camera request"&&document.querySelector(".prompt-inputs summary").textContent.includes("Camera A")'))
        window.source_client.publish_inline();QTest.qWait(160)
        check('input updates keep the chooser closed',js('return !document.querySelector(".prompt-inputs").open'))
        # App-PC capture has its own IDs and permissions; do not reuse server indices.
        route('photo-tasks')
        click('[data-photo-action="input-mode"][data-value="live"]')
        wait(lambda:js('return !!document.querySelector(".ac-panel")'))
        cameras=[{'id':'camera:app-a','kind':'camera','label':'App Camera A'}, {'id':'camera:app-b','kind':'camera','label':'App Camera B'}]
        capture=window.photo_tasks.app_capture
        capture.state.update(status='idle',revision=1,selection=None,preview=None,sources=cameras,error=None)
        capture._emit()
        wait(lambda:js('return document.querySelectorAll(".ac-camera-list .ac-source-choice").length===2'))
        js('window.__cameraSelections=[];EfantasPlatform.appCapture.selectSource=id=>__cameraSelections.push(id);return true')
        click('.ac-camera-list > summary')
        check('app-PC chooser opens without starting preview or sending',js('return __cameraSelections.length===0&&document.querySelector(".ac-camera-list").open'))
        click('.ac-camera-list [data-value="camera:app-b"]')
        check('app-PC chooser sends the selected exact device ID once',js('return __cameraSelections.length===1&&__cameraSelections[0]==="camera:app-b"&&!document.querySelector(".ac-camera-list").open'))
        capture.state.update(selection=cameras[1],revision=2);capture._emit();QTest.qWait(100)
        check('app-PC camera name is visible without preview or consent',js('return document.querySelector(".ac-camera-list summary").textContent.includes("App Camera B")&&!document.querySelector("#app-capture-consent").checked&&document.querySelector("[data-app-capture-action=start]").disabled'))
        check('chooser uses no native popup or input grab',not app.activePopupWidget() and not QWidget.mouseGrabber() and not QWidget.keyboardGrabber())
        check('camera selection UI has no renderer errors',not window.page.console_errors,window.page.console_errors)
        welcome=host.PreviewWindow(args.out/'welcome-profile',welcome=True)
        welcome.compatibility_client.close();welcome.resize(1440,960);welcome.show()
        wait(lambda:js('return !!globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!document.querySelector(".welcome-start")',welcome))
        for language in ('ko','en'):
            js('EfantasLocale.setLanguage('+json.dumps(language)+');return true',welcome)
            for theme in ('light','dark'):
                js('EfantasWorkbenchTheme.set('+json.dumps(theme)+');return true',welcome)
                click('.welcome-start h2',welcome)
                spacing=js('const c=document.querySelector(".welcome-start"),h=c.querySelector("h2"),p=c.querySelector("p"),r=c.getBoundingClientRect(),a=h.getBoundingClientRect(),b=p.getBoundingClientRect(),s=getComputedStyle(c);return {left:a.left-r.left,top:a.top-r.top,paragraphLeft:b.left-r.left,gap:b.top-a.bottom,padding:s.padding}',welcome)
                check(language+' '+theme+' first-run connection card has breathing room',spacing['left']>=18 and spacing['top']>=18 and spacing['paragraphLeft']>=18 and spacing['gap']>=8,spacing)
                if language=='ko':welcome.view.grab().save(str(args.out/('welcome-spacing-'+theme+'.png')))
        route('connections');open_device_source();click('.source-camera-dropdown > summary')
        window.view.grab().save(str(args.out/'camera-list-open.png'))
        check('read-only UI exercise sent no POST request',not any(r['method']=='POST' for r in fixture.requests))
    except Exception as error:failure=str(error)
    finally:
        report={'checks':checks,'failure':failure,'passed':sum(c['ok'] for c in checks),'total':len(checks),'synthetic':True,'physical_capture':False,'requests':fixture.requests}
        (args.out/'inputs-spacing-ui.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        if welcome:welcome.close();welcome.deleteLater()
        window.close();window.deleteLater();QTest.qWait(120);fixture.close()
    print(json.dumps({'passed':report['passed'],'total':report['total'],'failure':failure,'out':str(args.out)}))
    return int(bool(failure) or not all(c['ok'] for c in checks))


if __name__=='__main__':raise SystemExit(main())
