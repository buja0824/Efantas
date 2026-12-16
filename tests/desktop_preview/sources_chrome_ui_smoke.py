"""Actual app camera selection and window controls with a synthetic read-only API.

No physical capture, provider request, model, deployment or backend file is used.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLineEdit
from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


class CameraFixture(SetupFixture):
    def dispatch(self, method, path, headers, body):
        if path == '/api/device/inputs?refresh=1':
            self.requests.append({'method': method, 'path': path})
            return 200, {'inputs': [
                {'source_id': 'camera:A', 'name': 'Camera A (built-in)', 'type': 'camera', 'runner_input': '2', 'available': True},
                {'source_id': 'camera:B', 'name': 'Camera B <USB>', 'type': 'camera', 'runner_input': '7', 'available': True},
                {'source_id': 'camera:C', 'name': 'Camera C unavailable', 'type': 'camera', 'available': False},
                {'source_id': 'file:sample', 'name': 'Sample clip', 'type': 'file', 'runner_input': 'synthetic.mp4', 'available': True}]}
        return super().dispatch(method, path, headers, body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = CameraFixture(b'').start()
    spec = importlib.util.spec_from_file_location('controls_host', ROOT/'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(args.out/'profile', api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks, failure = [], None

    def wait(test, seconds=12):
        end = time.monotonic()+seconds
        while time.monotonic()<end:
            if test(): return
            QTest.qWait(30)
        raise AssertionError('Timed out waiting for source and chrome UI')

    def js(code):
        values=[]
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda:bool(values), 5)
        result=json.loads(values[0] or '{}')
        if result.get('error'): raise AssertionError(result['error'])
        return result.get('value')

    def check(name, ok, observed=None):
        checks.append({'name':name,'ok':bool(ok),'observed':observed})
        if not ok: raise AssertionError(name)

    def click(selector):
        locate=('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("Missing source control");'
            'EfantasPaneNavigation.reveal(e,{highlight:false,block:"center"});'
            'const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=document.elementFromPoint(x,y);'
            'if(!r.width||!r.height||!h||!(h===e||e.contains(h)))throw Error("Source control unreachable");return {x,y}')
        # A redraw can still move the control just after it is found. Press only once it has stopped moving.
        point=js(locate)
        for _ in range(10):
            QTest.qWait(120)
            again=js(locate)
            if abs(again['x']-point['x'])<1 and abs(again['y']-point['y'])<1:
                break
            point=again
        else:
            raise AssertionError('Source control kept moving: '+selector)
        z=window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                         QPoint(round(point['x']*z),round(point['y']*z)))
        QTest.qWait(100)

    def route(name):
        js('EfantasWorkbenchShell.open('+json.dumps(name)+');return true')
        wait(lambda:js('return location.hash==='+json.dumps('#'+name)))
        QTest.qWait(120)

    try:
        wait(lambda:js('return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready'))
        wait(lambda:window.source_client.inline_phase=='ready')
        check('main window uses app-owned platform controls',bool(window.windowFlags()&Qt.WindowType.FramelessWindowHint)
              and set(window.window_chrome.buttons)=={'theme','minimize','maximize','close'})
        check('window controls stay above the web/native workspace',window.window_chrome.bar.geometry().bottom()<window.inline_host.geometry().top())
        for role in ('beginner','general','developer','researcher'):
            js('EfantasDesktop.workspace.select('+json.dumps(role)+');return true')
            route('connections')
            check(role+' lists all three advertised cameras',js('return document.querySelectorAll("[data-source-select]").length===3'))
            check(role+' keeps unavailable camera disabled',js('return document.querySelector("[data-source-select=\\"2\\"]").disabled'))
        # The device camera chooser sits in the folded section for device search; a person opens that first.
        if not js('return document.querySelector("[data-key=legacy-device-source]").open'):
            click('[data-key="legacy-device-source"] > summary')
            wait(lambda:js('return document.querySelector("[data-key=legacy-device-source]").open'))
        click('.source-camera-dropdown > summary')
        click('[data-source-select="1"]')
        check('selecting Camera B retains its advertised ID and runner input',window.source_client.selection['source_id']=='camera:B' and window.source_client.selection['source']=='7')
        check('camera B has a visible selected state',js('return document.querySelector("[data-source-select=\\"1\\"]").getAttribute("aria-pressed")==="true"'))
        check('camera names remain literal text',js('return document.querySelector("[data-source-select=\\"1\\"]").textContent.includes("Camera B <USB>")&&!document.querySelector("[data-source-select=\\"1\\"] USB")'))
        route('progress')
        wait(lambda:js('return document.querySelectorAll("[data-prompt-input]").length===4'))
        click('#prompt-request')
        QTest.keyClicks(window.view.focusProxy() or window.view,'Unsent request, keep this')
        click('.prompt-inputs > summary')
        click('[data-prompt-input="0"]')
        check('prompt can switch Camera B to A without leaving the request',window.source_client.selection['source_id']=='camera:A' and js('return location.hash==="#progress"&&document.querySelector("#prompt-request").value==="Unsent request, keep this"'))
        check('input chooser closes after selection',js('return !document.querySelector(".prompt-inputs").open'))
        window.source_client.publish_inline()
        QTest.qWait(160)
        check('input chooser stays collapsed when source state refreshes',js('return !document.querySelector(".prompt-inputs").open'))
        click('.prompt-inputs > summary')
        for language in ('ko','en'):
            js('EfantasLocale.setLanguage('+json.dumps(language)+');return true')
            QTest.qWait(150)
            for theme in ('light','dark'):
                js('EfantasWorkbenchTheme.set('+json.dumps(theme)+');return true')
                wait(lambda:window.window_chrome.theme==theme)
                check(language+' '+theme+' native and renderer themes agree',window.property('efantasNativeTheme')==theme and js('return document.body.dataset.workbenchTheme==='+json.dumps(theme)))
                check(language+' '+theme+' all source controls remain readable choices',js('return document.querySelectorAll("[data-prompt-input]").length===4&&document.querySelector("[data-prompt-input=\\"0\\"]").getAttribute("aria-pressed")==="true"'))
                if language=='ko':
                    js('EfantasPaneNavigation.reveal(document.querySelector(".prompt-video"),{highlight:false});return true')
                    window.grab().save(str(args.out/('sources-'+theme+'.png')))
        theme_events=[]
        window.window_chrome.themeChanged.connect(theme_events.append)
        js('for(let i=0;i<20;i++)EfantasWorkbenchTheme.set(i%2?"light":"dark");return true')
        QTest.qWait(500)
        check('rapid renderer theme changes do not echo native signals',theme_events==[] and window.window_chrome.theme=='light' and js('return EfantasWorkbenchTheme.get()==="light"'))
        # Native forms are on the same window. Theme/control clicks cannot save a key.
        window.assistant_client.openSettings()
        form=window.assistant_client.dialog
        key=form.findChild(QLineEdit,'chat-key')
        key.setText('SYNTHETIC_UNSAVED_VALUE')
        check('the title bar keeps only the theme toggle and the window controls',sorted(window.window_chrome.buttons)==['close','maximize','minimize','theme'])
        QTest.mouseClick(window.window_chrome.buttons['theme'],Qt.MouseButton.LeftButton)
        QTest.qWait(160)
        check('native theme action updates and persists renderer without an echo loop',theme_events==['dark'] and js('return EfantasWorkbenchTheme.get()==="dark"&&EfantasPlatform.preferences.get("workbench-theme-v1")==="dark"'))
        check('title-bar theme follows into the live form without saving values',key.text()=='SYNTHETIC_UNSAVED_VALUE' and window.assistant_client.key!='SYNTHETIC_UNSAVED_VALUE' and form.property('efantasNativeTheme') in (None,window.window_chrome.theme))
        form.reject()
        wait(lambda:window.assistant_client.dialog is None)
        check('return from native form clears its unsaved key',key.text()=='')
        js('document.querySelector("#workbench-layout").click();return true')
        wait(lambda:js('return !!document.querySelector(".ide-layout-popup:not([hidden])")'))
        check('the single layout control in the toolbar opens the layout menu',js('return document.querySelectorAll(".ide-layout-popup").length===1'))
        js('document.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true}));return true')
        QTest.mouseClick(window.window_chrome.buttons['maximize'],Qt.MouseButton.LeftButton)
        wait(window.isMaximized)
        check('maximize hides custom resize grips',all(not edge.isVisible() for edge in window.window_chrome.edges))
        QTest.mouseClick(window.window_chrome.buttons['maximize'],Qt.MouseButton.LeftButton)
        wait(lambda:not window.isMaximized())
        QTest.mouseClick(window.window_chrome.buttons['minimize'],Qt.MouseButton.LeftButton)
        wait(window.isMinimized)
        check('minimize keeps the app and request alive',not window.closed)
        window.showNormal()
        QTest.qWait(180)
        check('window state changes preserve the unsent request',js('return document.querySelector("#prompt-request").value==="Unsent request, keep this"'))
        calls=[]
        window.interactive_exit=True
        window.lifecycle.requestExit=lambda:calls.append('request-exit')
        window.lifecycle.requestClose=lambda:calls.append('request-close')
        QTest.mouseClick(window.window_chrome.buttons['close'],Qt.MouseButton.LeftButton)
        check('app-owned close asks through the close decision instead of bypassing it',calls==['request-close'] and not window.closed and window.isVisible() and window.user_close is False)
        check('source changes and window controls send no POST requests',not any(r['method']=='POST' for r in fixture.requests))
        check('renderer has no JavaScript errors',not window.page.console_errors,window.page.console_errors)
    except Exception as error:
        failure=str(error)
    finally:
        result={'checks':checks,'failure':failure,'passed':sum(c['ok'] for c in checks),'total':len(checks),
                'requests':[{'method':r['method'],'path':r['path']} for r in fixture.requests],
                'js_errors':window.page.console_errors,'synthetic':True,'physical_capture':False}
        (args.out/'sources-chrome-ui-smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        window.interactive_exit=False
        window.close()
        app.processEvents()
        window.deleteLater()
        QTest.qWait(120)
        fixture.close()
    print(json.dumps({'out':str(args.out),'failure':failure,'passed':result['passed'],'total':result['total']}))
    return int(bool(failure) or not all(c['ok'] for c in checks))


if __name__=='__main__':
    raise SystemExit(main())
