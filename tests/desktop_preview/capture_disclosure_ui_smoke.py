"""Keep capture disclosures and edits stable through real Qt snapshot updates.

All sources and preview pixels are synthetic. The bridge source picker is a
recording stub, so no camera, desktop window, frame upload or model is opened.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'capture_disclosure_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import time

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app_capture_ui_smoke import CaptureFixture
from photo_tasks_fixture import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--real-focus', action='store_true', help='Diagnose timing-field focus with real pointer/keyboard input.')
    parser.add_argument('--capture-script', type=Path, help='Optional prior app-capture.js for a disposable asset-only comparison.')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    image = QImage(320, 240, QImage.Format.Format_RGB32)
    image.fill(QColor('#315c70'))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'JPEG', 70)
    fixture = CaptureFixture(bytes(data)).start()
    spec = importlib.util.spec_from_file_location('capture_disclosure_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    if args.capture_script:
        assets=args.out/'comparison-assets'
        # The real page rejects assets resolving outside its allowed root, so
        # use ordinary disposable copies instead of symlinks to the worktree.
        shutil.copytree(host.ASSET_DIR,assets)
        (assets/'app-capture.js').write_text(args.capture_script.read_text())
        host.ASSET_DIR=assets.resolve()
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    window.raise_()
    window.activateWindow()
    capture = window.photo_tasks.app_capture
    checks, observations = [], []

    def wait(condition, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return
            QTest.qWait(30)
        raise AssertionError('capture disclosure UI did not become ready')

    def js(code):
        rows = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())', rows.append)
        wait(lambda: bool(rows), 5)
        result = json.loads(rows[0]) if rows[0] else {}
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        print(name + ': ' + str(bool(value)), flush=True)
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const node=document.querySelector('+json.dumps(selector)+');if(!node||node.disabled)throw Error("control missing/disabled");node.click();return true')

    def pulse():
        window.photo_tasks._emit()
        QTest.qWait(250)

    def observe(stage):
        value=js('const a=document.activeElement,f=document.getElementById("app-capture-fps");'
            'return {active:{id:a?.id,tag:a?.tagName,connected:a?.isConnected,isFps:a===f},'
            'sameFps:!window.captureSavedFps||window.captureSavedFps===f,'
            'disclosures:Object.fromEntries([".ac-camera-list",".ac-window-list",".ac-options",".ac-region-fields"].map(s=>[s,{exists:!!document.querySelector(s),open:document.querySelector(s)?.open}])),'
            'values:Object.fromEntries(["app-capture-fps","app-capture-buffer"].map(id=>[id,document.getElementById(id)?.value])),'
            'region:[...document.querySelectorAll("[data-app-capture-region]")].map(e=>({name:e.dataset.appCaptureRegion,value:e.value})),'
            'rows:document.querySelectorAll(".ac-window-list [data-app-capture-action=select]").length,'
            'focusEvents:window.captureFocusEvents||[],removedFocus:window.captureRemovedFocus||[],'
            'outer:[...document.querySelectorAll(".ide-work-area,.app-body,html,body")].map(e=>({id:e.id,tag:e.tagName,className:e.className,top:e.scrollTop,left:e.scrollLeft})),'
            'hiddenMoves:window.captureHiddenMoves||[],'
            'capture:{revision:EfantasAppCapture.snapshot().revision,status:EfantasAppCapture.snapshot().status}}')
        observations.append({'stage':stage,**value})
        (args.out/'focus-observations.json').write_text(json.dumps({'real_focus':args.real_focus,'capture_script':str(args.capture_script) if args.capture_script else None,'observations':observations},ensure_ascii=False,indent=2)+'\n')
        return value

    def real_fps_focus():
        point=js('const e=document.getElementById("app-capture-fps");EfantasPaneNavigation.reveal(e,{highlight:false,block:"center"});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=document.elementFromPoint(x,y);if(!h||!(h===e||e.contains(h)))throw Error("Timing input not reachable");return {x,y}')
        proxy=window.view.focusProxy() or window.view
        zoom=window.view.zoomFactor()
        QTest.mouseClick(proxy,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                         QPoint(round(point['x']*zoom),round(point['y']*zoom)))
        QTest.keyClick(proxy,Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(proxy,'7')
        QTest.qWait(60)

    windows = [{'id': 'window:synthetic-a', 'kind': 'screen', 'mode': 'window', 'label': _KO['text_001']},
               {'id': 'window:synthetic-b', 'kind': 'screen', 'mode': 'window', 'label': _KO['text_002']}]
    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        wait(lambda: window.photo_tasks.state['connection'] == 'ready')
        js("location.hash='photo-tasks';return true")
        wait(lambda: js("return !!document.querySelector('#photo-tasks-view')"))
        click('[data-photo-action="input-mode"][data-value="live"]')
        wait(lambda: js('return !!document.querySelector(".ac-panel")'))
        capture.state.update(status='idle', revision=1, selection=None, preview=None,
                             sources=windows, preview_size=None, error=None)
        capture._emit()
        wait(lambda: js('return !!document.querySelector(".ac-window-list")'))
        js('window.captureTestCalls=[];EfantasPlatform.appCapture.selectSource=id=>captureTestCalls.push(id);return true')

        click('.ac-window-list > summary')
        check('window list opens on the first click', js('return document.querySelector(".ac-window-list").open'))
        pulse()
        check('window list stays open through server snapshot redraw', js('return document.querySelector(".ac-window-list").open'))

        click('.ac-options > summary')
        js('for(const [id,value] of [["app-capture-fps","7"],["app-capture-buffer","25"]]){const node=document.getElementById(id);node.value=value;node.dispatchEvent(new Event("input",{bubbles:true}));}window.savedWindowList=document.querySelector(".ac-window-list");document.querySelector(".ac-window-list summary").focus();return true')
        # The first frame changes the panel structure; no source actually opens.
        capture.state.update(status='preview', selection=windows[0],
                             preview='data:image/jpeg;base64,' + data.toBase64().data().decode(),
                             preview_size={'width': 320, 'height': 240})
        capture._emit()
        wait(lambda: js('return !document.querySelector(".ac-preview").hidden'))
        check('first preview frame preserves window/options disclosures and node identity', js('return document.querySelector(".ac-window-list")===savedWindowList&&savedWindowList.open&&document.querySelector(".ac-options").open'))
        check('first preview frame preserves the focused disclosure and edited timing values', js('return document.activeElement===savedWindowList.querySelector("summary")&&document.getElementById("app-capture-fps").value==="7"&&document.getElementById("app-capture-buffer").value==="25"'))

        click('.ac-region-fields > summary')
        js('window.captureFocusEvents=[];window.captureRemovedFocus=[];window.captureHiddenMoves=[];window.captureSavedFps=document.getElementById("app-capture-fps");'
           'document.addEventListener("scroll",e=>{if(e.target.matches?.(".ide-work-area,.app-body,html,body")&&(e.target.scrollTop||e.target.scrollLeft))captureHiddenMoves.push({tag:e.target.tagName,className:e.target.className,top:e.target.scrollTop,left:e.target.scrollLeft})},true);'
           'for(const kind of ["focusin","focusout"])document.addEventListener(kind,e=>captureFocusEvents.push({kind,id:e.target.id,tag:e.target.tagName,related:e.relatedTarget?.id}),true);'
           'new MutationObserver(rows=>{for(const row of rows)for(const node of row.removedNodes)if(node===captureSavedFps||node.contains?.(captureSavedFps))captureRemovedFocus.push({tag:node.nodeName,id:node.id,active:document.activeElement?.id})}).observe(document.querySelector("#main"),{childList:true,subtree:true});'
           'for(const [name,value] of [["x","5"],["w","80"]]){const node=document.querySelector("[data-app-capture-region="+name+"]");node.value=value;node.dispatchEvent(new Event("input",{bubbles:true}));}'+
           ('' if args.real_focus else 'document.getElementById("app-capture-fps").focus();')+'return true')
        if args.real_focus: real_fps_focus()
        observe('edited-region-and-focused-timing-before-pulse')
        pulse()
        observe('after-server-snapshot-pulse')
        check('unapplied region edits stay visible when another control has focus', js('return document.querySelector(".ac-region-fields").open&&document.querySelector("[data-app-capture-region=x]").value==="5"&&document.querySelector("[data-app-capture-region=w]").value==="80"'))
        capture.state.update(sources=windows + [{'id': 'window:synthetic-c', 'kind': 'screen', 'mode': 'window', 'label': _KO['text_003']}])
        capture._emit()
        QTest.qWait(250)
        observe('after-source-rows-update')
        check('refreshed source rows preserve disclosure state, form drafts and focus', js('return savedWindowList.open&&document.querySelector(".ac-options").open&&document.querySelector(".ac-region-fields").open&&document.activeElement.id==="app-capture-fps"&&document.querySelector("[data-app-capture-region=x]").value==="5"&&document.querySelector("[data-app-capture-region=w]").value==="80"'))

        click('.ac-window-list > summary')
        pulse()
        check('explicitly collapsed window list stays collapsed', js('return !document.querySelector(".ac-window-list").open'))
        click('.ac-window-list > summary')
        click('[data-app-capture-action="select"][data-value="window:synthetic-b"]')
        check('window selection still requires one explicit click and invokes exactly one picker', js('return captureTestCalls.length===1&&captureTestCalls[0]==="window:synthetic-b"'))
        js('document.querySelector("[data-app-capture-region=x]").focus();return true')
        capture.state.update(revision=2, selection=windows[1], region=None)
        capture._emit()
        wait(lambda: js('return EfantasAppCapture.snapshot().revision===2'))
        check('source revision preserves disclosures but clears region drafts and capture consent', js('return document.querySelector(".ac-window-list").open&&document.querySelector(".ac-options").open&&document.querySelector(".ac-region-fields").open&&document.querySelector("[data-app-capture-region=x]").value==="0"&&document.querySelector("[data-app-capture-region=w]").value==="100"&&!document.querySelector("#app-capture-consent").checked&&document.querySelector("[data-app-capture-action=start]").disabled'))
        check('source change rebases the active region field without stealing focus', js('return document.activeElement===document.querySelector("[data-app-capture-region=x]")&&document.activeElement.value==="0"'))

        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select('+json.dumps(role)+');return true')
            QTest.qWait(250)
            check(role+' keeps expanded capture controls during snapshot updates', js('return EfantasDesktop.workspace.snapshot().mode==='+json.dumps(role)+'&&document.querySelector(".ac-window-list").open&&document.querySelector(".ac-options").open'))
            pulse()
            check(role+' refresh keeps the options editable without activating capture', js('return document.querySelector(".ac-options").open&&document.querySelector("#app-capture-fps").value==="7"&&document.querySelector("#app-capture-buffer").value==="25"&&document.querySelector("[data-app-capture-action=start]").disabled'))
        check('no native pane or renderer error', not window._efantas_inline_dialog_host.entries and not window.page.console_errors)
        check('capture redraw never shifts hidden workbench ancestors',js('return !captureHiddenMoves.length&&[...document.querySelectorAll(".ide-work-area,.app-body,html,body")].every(e=>!e.scrollTop&&!e.scrollLeft)'))
        check('no camera/window capture or frame upload starts', not capture.active and fixture.sent == 0 and all(r['method'] != 'POST' for r in fixture.requests))
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        window.grab().save(str(args.out / 'failure.png'))
    finally:
        window.exit_approved = True
        window.close()
        QTest.qWait(100)
        fixture.close()
    report = {'passed': all(check['ok'] for check in checks), 'checks': checks,
              'focus_driver':'actual Qt pointer and keyboard for timing input' if args.real_focus else 'DOM focus for timing input',
              'diagnostics':'focus-observations.json',
              'comparison_capture_script':str(args.capture_script) if args.capture_script else None,
              'limits':'Synthetic source updates and generated JPEG. Other form drafts are set by DOM input events; this is not a physical capture or full end-user journey. Hidden ancestor scroll is observed, never reset.',
              'input': 'synthetic source rows and image only', 'physical_capture': False,
              'external_transmission': False, 'real_model_inference': False}
    (args.out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
