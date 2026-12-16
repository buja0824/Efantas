"""Observe or verify responsive native Qt workbench layouts with synthetic GETs.

The matrix uses four window sizes, three zoom levels and both themes/languages.
No camera, analysis job, model download, cloud request or backend import is used.
--assets can freeze an earlier tracked UI while native clients remain unchanged.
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

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


MEASURE = r"""
const rect=e=>{const r=e?.getBoundingClientRect();return r?{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom}:null;};
const selectors={main:'#main',header:'.app-bar',lifecycle:'.lifecycle-bar',footer:'.status-bar',assistant:'#assistant-panel',navigation:'#workspace-sidebar',bottom:'#workflow-progress',dock:'#workbench-dock'};
const regions=Object.fromEntries(Object.entries(selectors).map(([name,selector])=>{const e=document.querySelector(selector),s=e&&getComputedStyle(e);return [name,e?{...rect(e),scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight,overflowX:s.overflowX,overflowY:s.overflowY,hidden:e.hidden,display:s.display}:null];}));
function visibleRect(el){
  const r=el?.getBoundingClientRect();if(!r||r.width<=0||r.height<=0||getComputedStyle(el).visibility==='hidden')return false;
  let clip={left:0,top:0,right:innerWidth,bottom:innerHeight};
  for(let p=el.parentElement;p;p=p.parentElement){const s=getComputedStyle(p),a=p.getBoundingClientRect();if(['hidden','clip','auto','scroll'].includes(s.overflowX)){clip.left=Math.max(clip.left,a.left);clip.right=Math.min(clip.right,a.right);}if(['hidden','clip','auto','scroll'].includes(s.overflowY)){clip.top=Math.max(clip.top,a.top);clip.bottom=Math.min(clip.bottom,a.bottom);}}
  // Fractional zoom and native scrollbar borders can differ by roughly 1px.
  return r.left>=clip.left-2&&r.top>=clip.top-2&&r.right<=clip.right+2&&r.bottom<=clip.bottom+2;
}
function access(selector){
  const el=document.querySelector(selector);if(!el)return {reachable:false,reason:'missing'};
  const initial=rect(el);if(visibleRect(el))return {reachable:true,via:'visible',rect:initial,disabled:el.disabled===true};
  const scroll=[];for(let p=el.parentElement;p;p=p.parentElement)scroll.push({el:p,x:p.scrollLeft,y:p.scrollTop,s:getComputedStyle(p)});
  el.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
  const hiddenScroll=scroll.some(p=>(Math.abs(p.el.scrollLeft-p.x)>1&&!['auto','scroll'].includes(p.s.overflowX))||(Math.abs(p.el.scrollTop-p.y)>1&&!['auto','scroll'].includes(p.s.overflowY)));
  const reachable=visibleRect(el)&&!hiddenScroll,after=rect(el);
  for(const p of scroll){p.el.scrollLeft=p.x;p.el.scrollTop=p.y;}
  return {reachable,via:reachable?'scroll':'clipped',rect:initial,after,hiddenScroll,disabled:el.disabled===true};
}
const controls={
  find:access('#workbench-find'),layout:access('#workbench-layout'),role:access('#workspace-open'),guide:access('#step-button'),stepMenu:access('#step-menu-toggle'),
  assistantToggle:access('#assistant-toggle'),bottomPicker:access('[data-shell-command=bottom]'),
  // Idle, the lifecycle row folds away; Work > Exit app… opens the same exit control and guard.
  exit:document.querySelector('.lifecycle-bar')?.dataset.idle==='true'?access('.ide-menubar [data-workbench-menu=work]'):access('[data-lifecycle=exit]'),
  chooseInput:access('[data-photo-action=choose-input],[data-photo-action=choose-image]'),
  llmInput:access('#assistant-input'),llmConnect:access('#assistant-connect'),llmSend:access('#assistant-send')
};
return {viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},regions,controls,
  bodyOverflow:document.body.scrollWidth>innerWidth+2,
  anchorsPreserved:Object.entries(window.__smokeNodes||{}).every(([id,node])=>node===document.getElementById(id)&&node.isConnected&&document.querySelectorAll('#'+id).length===1),
  draftsPreserved:document.querySelector('#assistant-input')?.value==='Smoke unsent chat'&&EfantasDesktop.photoTasks.snapshot().draft.requestText==='Smoke unsent analysis',
  panels:EfantasWorkbenchShell.snapshot().panels,layout:EfantasPanels.snapshot().layout,
  theme:EfantasWorkbenchTheme.get(),language:EfantasLocale.language(),responsiveMode:EfantasWorkbenchShell.snapshot().responsiveMode||'wide',
  storedSizes:EfantasPlatform.preferences.get(EfantasWorkbenchShell.snapshot().layoutKey,null)?.sizes||null};
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--assets', type=Path, help='Optional frozen local desktop asset directory')
    parser.add_argument('--observe-only', action='store_true', help='Collect layout issues without failing the process for known visual failures')
    parser.add_argument('--screenshots', action='store_true', help='Capture every matrix case, including passing ones')
    parser.add_argument('--focused-state', action='store_true', help='Run only real sash, adaptive state and compact reset checks')
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-responsive-'))
    if out.exists() and any(out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    out.mkdir(parents=True, exist_ok=True)
    if args.assets and not (args.assets / 'index.html').is_file():
        parser.error('--assets must contain the bundled desktop index.html')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('responsive_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    if args.assets:
        host.ASSET_DIR = args.assets.resolve()
    window = host.PreviewWindow(out / 'profile', api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1500, 960)
    window.show()
    checks, cases = [], []
    initial = final = reset_return = None

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Responsive UI condition timed out')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        packet = json.loads(values[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, ok, detail=None):
        checks.append({'name': name, 'ok': bool(ok), **({'detail': detail} if detail is not None else {})})

    def screenshot(name):
        window.view.grab().save(str(out / name))

    def drag_left_sash(distance=45):
        rect = js('return [...document.querySelectorAll("#workbench-dock .dv-sash")].map(e=>e.getBoundingClientRect()).filter(r=>r.width>0&&r.width<=12&&r.height>100).sort((a,b)=>a.x-b.x).map(r=>({x:r.x+r.width/2,y:r.y+r.height/2}))[0]')
        if not rect:
            raise AssertionError('No visible vertical Dockview sash')
        zoom = window.view.zoomFactor()
        start = QPoint(round(rect['x'] * zoom), round(rect['y'] * zoom))
        receiver = window.view.focusProxy() or window.view

        def send(kind, point, button, buttons):
            event = QMouseEvent(kind, QPointF(point), QPointF(receiver.mapToGlobal(point)), button, buttons, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(receiver, event)
            QTest.qWait(35)

        send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        for step in range(1, 6):
            send(QEvent.Type.MouseMove, start + QPoint(round(distance * zoom * step / 5), 0), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseButtonRelease, start + QPoint(round(distance * zoom), 0), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        QTest.qWait(350)

    def matrix_checks(value, name, assistant=None, lower=None):
        start = len(checks)
        r, c = value['regions'], value['controls']
        check(name + ': document stays within viewport', not value['bodyOverflow'])
        check(name + ': central view retains working space', r['main']['width'] >= 260 and r['main']['height'] >= 160, r['main'])
        check(name + ': central content has no horizontal overflow', r['main']['scrollWidth'] <= r['main']['clientWidth'] + 2)
        for key in ('find', 'layout', 'role', 'guide', 'stepMenu', 'assistantToggle', 'exit', 'bottomPicker', 'chooseInput'):
            check(name + ': ' + key + ' is visible or reachable by a real scroll container', c[key]['reachable'], c[key])
        assistant = assistant or value
        ar, ac = assistant['regions']['assistant'], assistant['controls']
        assistant_open = ar['width'] > 0 and ar['height'] > 0 and not ar['hidden'] and ar['display'] != 'none'
        if assistant_open:
            for key in ('llmInput', 'llmConnect', 'llmSend'):
                check(name + ': ' + key + ' remains reachable in the open assistant', ac[key]['reachable'], ac[key])
        else:
            check(name + ': collapsed assistant has a usable reopen control', c['assistantToggle']['reachable'])
        check(name + ': anchors and unsent drafts survive', value['anchorsPreserved'] and value['draftsPreserved'])
        if lower is not None:
            check(name + ': bottom connection details are readable through their tab', lower['visible'] and lower['width'] >= 260 and lower['height'] >= 65 and lower['scrollWidth'] <= lower['clientWidth'] + 2, lower)
        return [row for row in checks[start:] if not row['ok']]

    error = None
    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready===true'))
        QTest.qWait(350)
        js('EfantasWorkbenchShell.open("photo-tasks");return true')
        wait(lambda: js('return location.hash==="#photo-tasks"&&!!document.querySelector("[data-photo-action=choose-input],[data-photo-action=choose-image]")'))
        if js('return document.querySelector("#assistant-panel").hidden'):
            js('document.querySelector("#assistant-toggle").click();return true')
        js('window.__smokeNodes=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));EfantasDesktop.photoTasks.setDraft("requestText","Smoke unsent analysis");return true')
        QTest.qWait(80)
        js('document.querySelector("#assistant-input").focus({preventScroll:true});return true')
        QTest.keyClicks(window.view.focusProxy() or window.view,'Smoke unsent chat')
        QTest.qWait(80)
        if not args.observe_only:
            before_drag = js('return document.querySelector("#workspace-sidebar").clientWidth')
            drag_left_sash()
            check('real pointer drag customizes the initial wide navigation width', js('return document.querySelector("#workspace-sidebar").clientWidth') >= before_drag + 25)
        initial = js(MEASURE)
        screenshot('initial-1500.png')
        for language in (() if args.focused_state else ('ko', 'en')):
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            for theme in ('light', 'dark'):
                js('EfantasWorkbenchTheme.set(' + json.dumps(theme) + ');return true')
                for width, height in ((1500, 960), (1280, 720), (1024, 700), (850, 600)):
                    for zoom in (1, 1.25, 1.5):
                        window.resize(width, height)
                        window.view.setZoomFactor(zoom)
                        QTest.qWait(220)
                        js('EfantasWorkbenchShell.open("photo-tasks");return true')
                        QTest.qWait(60)
                        name = f'{language}-{theme}-{width}x{height}-{int(zoom * 100)}'
                        value = js(MEASURE)
                        assistant = lower = None
                        toolbar_selects_assistant = None
                        if not args.observe_only:
                            if value['responsiveMode'] != 'wide':
                                js('document.querySelector("#assistant-toggle").click();return true')
                                QTest.qWait(60)
                                toolbar_selects_assistant = js('const e=document.querySelector("#assistant-panel"),r=e.getBoundingClientRect();return !e.hidden&&r.width>0&&r.height>0&&getComputedStyle(e).visibility!=="hidden"')
                            js('EfantasWorkbenchShell.show("assistant",true);return true')
                            QTest.qWait(60)
                            assistant = js(MEASURE)
                            js('EfantasWorkbenchShell.show("connections",true);return true')
                            QTest.qWait(60)
                            lower = js('const e=document.querySelector("#workbench-connections"),r=e.getBoundingClientRect();return {visible:r.width>0&&r.height>0&&getComputedStyle(e).visibility!=="hidden",width:r.width,height:r.height,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight}')
                            js('EfantasWorkbenchShell.open("photo-tasks");return true')
                            QTest.qWait(60)
                        failures = matrix_checks(value, name, assistant, lower)
                        if toolbar_selects_assistant is not None:
                            check(name + ': LLM toolbar selects an inactive shared tab', toolbar_selects_assistant)
                            if not toolbar_selects_assistant:
                                failures.append(checks[-1])
                        cases.append({'name': name, 'requested_window': [width, height], 'actual_window': [window.width(), window.height()], 'zoom': zoom, 'failures': [row['name'] for row in failures], 'assistantActive': assistant, 'bottomActive': lower, **value})
                        if failures or args.screenshots:
                            screenshot(name + '.png')
                        print(json.dumps({'case': name, 'viewport': value['viewport'], 'main': [value['regions']['main']['width'], value['regions']['main']['height']], 'issues': len(failures)}, ensure_ascii=False), flush=True)
        if args.focused_state:
            for width, height, zoom in ((1280, 720, 1.5), (1024, 700, 1), (850, 600, 1), (850, 600, 1.5)):
                window.resize(width, height)
                window.view.setZoomFactor(zoom)
                QTest.qWait(350)
        window.resize(1500, 960)
        window.view.setZoomFactor(1)
        QTest.qWait(450)
        final = js(MEASURE)
        screenshot('returned-1500.png')
        check('returning to a larger window preserves original nodes and unsent drafts', final['anchorsPreserved'] and final['draftsPreserved'])
        check('returning to a larger window restores existing panels', set(initial['panels']).issubset(final['panels']))
        check('returning to a larger window keeps the explorer left and assistant right', final['regions']['navigation']['right'] <= final['regions']['main']['x'] + 2 and final['regions']['assistant']['x'] >= final['regions']['main']['right'] - 2)
        if not args.observe_only:
            check('wide-stacked-unified transitions restore the user-dragged panel widths', abs(initial['regions']['navigation']['width'] - final['regions']['navigation']['width']) <= 3 and abs(initial['regions']['assistant']['width'] - final['regions']['assistant']['width']) <= 3, {'before': initial['regions'], 'after': final['regions']})
            window.resize(850, 600)
            window.view.setZoomFactor(1.5)
            QTest.qWait(350)
            js('EfantasWorkbenchShell.reset();return true')
            QTest.qWait(350)
            window.resize(1500, 960)
            window.view.setZoomFactor(1)
            QTest.qWait(500)
            js('EfantasWorkbenchShell.open("photo-tasks");return true')
            QTest.qWait(80)
            reset_return = js(MEASURE)
            expected_nav = max(168, min(600, round(reset_return['regions']['dock']['width'] * .17)))
            expected_right = max(260, min(900, round(reset_return['regions']['dock']['width'] * .266)))
            check('resetting a compact layout returns to fresh wide proportions', abs(reset_return['regions']['navigation']['width'] - expected_nav) <= 3 and abs(reset_return['regions']['assistant']['width'] - expected_right) <= 3, reset_return['regions'])
            check('compact reset keeps original app nodes and unsent requests', reset_return['anchorsPreserved'] and reset_return['draftsPreserved'])
            screenshot('reset-returned-1500.png')
            # Moving the original main renderer into temporary tab groups must
            # preserve explicit user consent as well as unsent text fields.
            js('EfantasWorkbenchShell.open("preparation");return true')
            wait(lambda: js('return !!document.querySelector("[data-setup-consent=plate_detector]")'))
            js('const e=document.querySelector("[data-setup-consent=plate_detector]");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));window.__smokeConsent=e;return true')
            QTest.qWait(80)
            for width, height, zoom in ((850, 600, 1), (850, 600, 1.5), (1500, 960, 1)):
                window.resize(width, height)
                window.view.setZoomFactor(zoom)
                QTest.qWait(350)
            check('adaptive reparenting preserves the actual model consent checkbox and selection', js('const e=document.querySelector("[data-setup-consent=plate_detector]");return e===window.__smokeConsent&&e.isConnected&&e.checked'))
            check('preserving download consent does not approve analysis or capture', js('const s=EfantasDesktop.photoTasks.snapshot();return !s.state.task_confirmed&&!s.state.plan_confirmed&&!s.draft.captureConsent&&!s.draft.quickConsent'))
            check('adaptive consent transitions keep canonical anchors and unsent requests', js(MEASURE)['anchorsPreserved'] and js(MEASURE)['draftsPreserved'])
            screenshot('consent-returned-1500.png')
        check('all responsive changes perform no POST requests', not any(row['method'] == 'POST' for row in fixture.requests))
        check('the renderer has no JavaScript errors', not window.page.console_errors)
        check('no external UI assets were requested', not window.interceptor.blocked)
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        check('harness', False, error)
        try:
            screenshot('harness-failure.png')
        except Exception:
            pass
    finally:
        window.close()
        QTest.qWait(120)
        fixture.close()
    report = {'passed': error is None and all(row['ok'] for row in checks), 'observe_only': args.observe_only,
              'assets': str(host.ASSET_DIR), 'native_minimum_window': [window.minimumWidth(), window.minimumHeight()],
              'checks': checks, 'cases': cases, 'wide_initial': initial, 'wide_returned': final, 'compact_reset_returned': reset_return,
              'error': error, 'console_errors': window.page.console_errors,
              'blocked_requests': window.interceptor.blocked, 'post_count': sum(row['method'] == 'POST' for row in fixture.requests),
              'scope': 'Real Qt/WebChannel with synthetic localhost reads; no cloud, camera, model download or inference.'}
    (out / 'responsive-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'observe_only': args.observe_only, 'cases': len(cases), 'checks': len(checks), 'failures': sum(not row['ok'] for row in checks), 'error': error, 'out': str(out)}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] or (args.observe_only and error is None) else 1


if __name__ == '__main__':
    raise SystemExit(main())
