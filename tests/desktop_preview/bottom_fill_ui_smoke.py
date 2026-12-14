"""Disconnected welcome window: resized bottom panels fill their real dock area.

No fixture server, camera, model, cloud, connection or analysis job is used.
The earlier tracked desktop assets can be supplied to reproduce a CSS failure.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


ROOT = Path(__file__).resolve().parents[2]
BOTTOM_IDS = ('activity', 'problems', 'output', 'debug', 'connections')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--assets', type=Path)
    parser.add_argument('--observe-only', action='store_true')
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-bottom-'))
    if out.exists() and any(out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    spec = importlib.util.spec_from_file_location('bottom_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    if args.assets:
        if not (args.assets / 'index.html').is_file():
            parser.error('--assets must contain desktop index.html')
        host.ASSET_DIR = args.assets.resolve()
    window = host.PreviewWindow(out / 'profile', welcome=True)
    window.compatibility_client.close()
    window.resize(1500, 960)
    window.show()
    checks, observations = [], []
    error = None

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Condition timed out')

    def js(code):
        results = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', results.append)
        wait(lambda: bool(results), 6)
        packet = json.loads(results[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, ok, detail=None):
        checks.append({'name': name, 'ok': bool(ok), **({'detail': detail} if detail is not None else {})})

    def screenshot(name):
        window.view.grab().save(str(out / name))

    def measure(panel, name):
        node_id = 'workflow-progress' if panel == 'activity' else 'workbench-' + panel
        value = js('const e=document.getElementById(' + json.dumps(node_id) + '),p=e.parentElement,f=document.querySelector(".status-bar"),r=e.getBoundingClientRect(),a=p.getBoundingClientRect(),b=f.getBoundingClientRect(),s=getComputedStyle(e),probe=document.elementFromPoint(a.x+a.width/2,a.bottom-6);const rect=v=>({x:v.x,y:v.y,width:v.width,height:v.height,bottom:v.bottom,right:v.right});return {panel:' + json.dumps(panel) + ',viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},node:rect(r),container:rect(a),footer:rect(b),maxHeight:s.maxHeight,display:s.display,visibility:s.visibility,hidden:e.hidden,background:s.backgroundColor,containerBackground:getComputedStyle(p).backgroundColor,unfilled:Math.max(0,a.bottom-r.bottom),footerGap:b.top-a.bottom,probeInside:!!probe&&e.contains(probe),text:e.textContent.trim(),observation:e.dataset.observation||null,anchors:Object.entries(window.__smokeNodes).every(([id,node])=>node===document.getElementById(id)&&node.isConnected&&document.querySelectorAll("#"+id).length===1),drafts:document.querySelector("#assistant-input").value==="Smoke unsent chat"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke unsent analysis"}')
        observations.append({'name': name, 'theme': js('return EfantasWorkbenchTheme.get()'), **value})
        check(name + ': panel fills its active dock content to the footer', abs(value['node']['height'] - value['container']['height']) <= 2 and abs(value['node']['bottom'] - value['footer']['y']) <= 2, value)
        check(name + ': the final panel pixels belong to the real content', value['probeInside'], value)
        check(name + ': original nodes and unsent text remain intact', value['anchors'] and value['drafts'])
        check(name + ': current panel remains visibly displayed', not value['hidden'] and value['display'] != 'none' and value['visibility'] == 'visible')
        if panel == 'activity':
            check(name + ': disconnected empty-state copy is unchanged', value['text'] == js('return window.__smokeWelcomeText') and js('return !!document.querySelector("#workflow-progress .welcome-progress")'))
        else:
            check(name + ': unobserved state is not misreported as completed analysis', value['observation'] == 'unknown' and js('return EfantasDesktop.photoTasks.snapshot().state.run===null'))
        return value

    def drag_bottom_sash(distance):
        point = js('return [...document.querySelectorAll("#workbench-dock .dv-sash")].map(e=>e.getBoundingClientRect()).filter(r=>r.height>0&&r.height<=12&&r.width>200).sort((a,b)=>b.width-a.width).map(r=>({x:r.x+r.width/2,y:r.y+r.height/2}))[0]')
        if not point:
            raise AssertionError('No horizontal bottom Dockview sash')
        zoom = window.view.zoomFactor()
        start = QPoint(round(point['x'] * zoom), round(point['y'] * zoom))
        receiver = window.view.focusProxy() or window.view

        def send(kind, position, button, buttons):
            event = QMouseEvent(kind, QPointF(position), QPointF(receiver.mapToGlobal(position)), button, buttons, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(receiver, event)
            QTest.qWait(35)

        send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        for step in range(1, 6):
            send(QEvent.Type.MouseMove, start + QPoint(0, round(distance * zoom * step / 5)), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseButtonRelease, start + QPoint(0, round(distance * zoom)), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        QTest.qWait(350)

    try:
        wait(lambda: js('return globalThis.EfantasWorkbenchShell?.snapshot().ready===true&&globalThis.EfantasDesktop?.ready&&!!document.querySelector("#workflow-progress .welcome-progress")'))
        QTest.qWait(350)
        js('window.__smokeNodes=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));document.querySelector("#assistant-input").value="Smoke unsent chat";EfantasDesktop.photoTasks.setDraft("requestText","Smoke unsent analysis");window.__smokeWelcomeText=document.querySelector("#workflow-progress").textContent.trim();EfantasWorkbenchShell.show("activity",true);return true')
        check('this is the disconnected real welcome app with no API client', window.api_client is None and js('return EfantasHost.mode==="welcome"&&location.hash!=="#photo-tasks"'))
        initial = measure('activity', 'initial-light')
        screenshot('initial-light.png')
        drag_bottom_sash(-270)
        enlarged = measure('activity', 'expanded-light')
        check('real Qt sash drag enlarges the bottom dock area', enlarged['container']['height'] >= initial['container']['height'] + 180, {'before': initial['container'], 'after': enlarged['container']})
        screenshot('expanded-light.png')
        for theme in ('light', 'dark'):
            js('EfantasWorkbenchTheme.set(' + json.dumps(theme) + ');return true')
            for panel in BOTTOM_IDS:
                js('EfantasWorkbenchShell.show(' + json.dumps(panel) + ',true);return true')
                QTest.qWait(70)
                measure(panel, 'expanded-' + theme + '-' + panel)
                if panel in ('activity', 'connections'):
                    screenshot('expanded-' + theme + '-' + panel + '.png')
        js('EfantasWorkbenchShell.show("activity",true);return true')
        drag_bottom_sash(190)
        reduced = measure('activity', 'reduced-dark')
        check('real Qt sash drag also reduces the content area', reduced['container']['height'] <= enlarged['container']['height'] - 120)
        screenshot('reduced-dark.png')
        js('EfantasWorkbenchTheme.set("light");return true')
        measure('activity', 'reduced-light')
        window.resize(1280, 800)
        window.view.setZoomFactor(1.25)
        QTest.qWait(350)
        js('EfantasWorkbenchShell.show("activity",true);return true')
        measure('activity', 'scaled-shorter-window')
        screenshot('scaled-shorter-window.png')
        window.resize(1500, 960)
        window.view.setZoomFactor(1)
        QTest.qWait(350)
        js('EfantasWorkbenchShell.show("activity",false);return true')
        check('closing the activity view retains the original hidden anchor', js('return document.querySelector("#workflow-progress")===window.__smokeNodes["workflow-progress"]&&document.querySelector("#workflow-progress").hidden'))
        js('EfantasWorkbenchShell.show("activity",true);return true')
        QTest.qWait(100)
        measure('activity', 'restored-activity')
        check('the task and capture approvals remain unset', js('const s=EfantasDesktop.photoTasks.snapshot();return !s.state.task_confirmed&&!s.state.plan_confirmed&&!s.draft.captureConsent&&!s.draft.quickConsent'))
        check('the renderer reports no JavaScript errors', not window.page.console_errors)
        check('the disconnected screen loads no external UI resources', not window.interceptor.blocked)
        screenshot('final-restored-light.png')
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        check('harness', False, error)
        try:
            screenshot('harness-failure.png')
        except Exception:
            pass
    finally:
        window.close()
        QTest.qWait(100)
    report = {'passed': error is None and all(row['ok'] for row in checks), 'assets': str(host.ASSET_DIR),
              'checks': checks, 'observations': observations, 'error': error,
              'console_errors': window.page.console_errors, 'blocked_requests': window.interceptor.blocked,
              'scope': 'Real disconnected native welcome window; no API client, fixture server, camera, model or analysis.'}
    (out / 'bottom-fill-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'failures': sum(not row['ok'] for row in checks), 'error': error, 'out': str(out)}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] or (args.observe_only and error is None) else 1


if __name__ == '__main__':
    raise SystemExit(main())
