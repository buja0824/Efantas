"""Real XCB navigation/readability audit with disposable app data.

The local fixture uses the real read API but fences model execution and external
network calls. No user profile, physical camera, API key or running server is
used. Controls are inventoried even when their operation belongs to another
live-integration audit; unavailable controls are never counted as exercised.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'ui_journey_check.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import sys
import time

from PySide6.QtCore import QPoint, Qt, QTimer, qVersion
from PySide6.QtGui import QCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QDialogButtonBox, QLineEdit, QPushButton, QTabWidget, QWidget
from PySide6.QtWebEngineCore import QWebEngineScript

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/desktop_preview'))
from qt_test_isolation import korean_profile   # after the path setup above
from sample_server import SampleServer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--details-role', choices=('beginner', 'general', 'developer', 'researcher', 'all'), default='beginner')
    parser.add_argument('--roles', nargs='+', choices=('beginner', 'general', 'developer', 'researcher'), default=['beginner', 'general', 'developer', 'researcher'])
    parser.add_argument('--routes', nargs='+')
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(Path('/tmp')):
        raise ValueError('audit output must be under /tmp')
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SampleServer(out / 'read-fixture')
    fixture.seed_configuration()
    fixture.seed_tasks()
    fixture.seed_models()
    fixture.seed_domains()
    fixture.seed_operations()
    fixture.start()
    spec = importlib.util.spec_from_file_location('journey_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'app-profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    window.compatibility_client.close()
    window.resize(1440, 960)
    loaded = []
    window.view.loadFinished.connect(loaded.append)
    error_script = QWebEngineScript()
    error_script.setName('audit-async-errors')
    error_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    error_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    error_script.setSourceCode('globalThis.auditAsyncErrors=[];addEventListener("unhandledrejection",e=>auditAsyncErrors.push(String(e.reason?.stack||e.reason)));')
    window.page.scripts().insert(error_script)
    window.show()
    checks, inventories, heartbeat_gaps = [], [], []
    previous = time.monotonic()
    heartbeat = QTimer()
    heartbeat.setInterval(50)

    def beat():
        nonlocal previous
        now = time.monotonic()
        heartbeat_gaps.append(now - previous)
        previous = now
    heartbeat.timeout.connect(beat)
    heartbeat.start()

    def wait(pred, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if pred():
                return
            QTest.qWait(30)
        raise TimeoutError(f'UI condition timeout after {seconds}s')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        result = json.loads(values[0]) if values[0] else {}
        if result.get('error'):
            raise ValueError(result['error'])
        return result.get('value')

    def check(name, ok, **detail):
        item = {'name': name, 'status': 'passed' if ok else 'failed', **detail}
        checks.append(item)
        (out / 'partial.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2))
        print(json.dumps(item, ensure_ascii=False), flush=True)

    def click(selector=None, *, locator=None):
        selection = locator or 'const e=document.querySelector(' + json.dumps(selector) + ');'
        js(selection + 'if(!e)throw Error("missing element");e.scrollIntoView({block:"center"});return true;')
        QTest.qWait(100)
        position = js(selection + 'if(!e)throw Error("missing element");const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,disabled:!!e.disabled,w:r.width,h:r.height};')
        if position['disabled'] or not position['w'] or not position['h']:
            raise ValueError('unavailable element: ' + selector)
        zoom = window.view.zoomFactor()
        target = window.view.focusProxy() or window.view
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(position['x'] * zoom), round(position['y'] * zoom)))
        QTest.qWait(90)

    def route(name):
        js('for(const e of document.querySelectorAll("#navigation details"))e.open=true;return true;')
        selector = '#navigation [data-route=' + name + ']' if name != 'settings' else '#app-settings-link'
        click(selector)
        wait(lambda: js('return location.hash===' + json.dumps('#' + name) + '&&!!document.querySelector("#main .page-heading")'))

    def inventory(role, route_name, size):
        data = js('''const m=document.querySelector('#main');const visible=e=>!!(e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden'&&!e.classList.contains('sr-only'));
          return {heading:m.querySelector('h1')?.innerText||'',text:m.innerText.slice(0,1400),main_width:m.clientWidth,main_scroll_width:m.scrollWidth,
          controls:[...m.querySelectorAll('button,input,select,textarea,a,summary')].filter(visible).map(e=>({tag:e.tagName,id:e.id,type:e.type||'',text:(e.innerText||e.getAttribute('aria-label')||e.getAttribute('title')||'').trim().slice(0,150),name:e.getAttribute('name')||'',labels:[...(e.labels||[])].map(l=>l.textContent.trim().slice(0,160)),disabled:!!e.disabled,data:{...e.dataset},width:Math.round(e.getBoundingClientRect().width),height:Math.round(e.getBoundingClientRect().height)})),
          main_height:Math.round(m.getBoundingClientRect().height),viewport_height:innerHeight,document_scroll_y:scrollY,body_scroll_y:document.body.scrollTop,body_top:document.body.getBoundingClientRect().top,
          overflowing:[...m.querySelectorAll('h1,h2,h3,p,label,button,summary,article,section')].filter(visible).filter(e=>e.scrollWidth>e.clientWidth+2&&getComputedStyle(e).overflowX!=='auto'&&getComputedStyle(e).overflowX!=='scroll').map(e=>({tag:e.tagName,id:e.id,class:e.className,text:e.textContent.trim().slice(0,180),width:e.clientWidth,scroll:e.scrollWidth})).slice(0,20)};''')
        inventories.append({'role': role, 'route': route_name, 'size': size, **data})
        check(f'{role}/{route_name}/{size}: page and controls', bool(data['heading']) and bool(data['controls']), heading=data['heading'], controls=len(data['controls']))
        check(f'{role}/{route_name}/{size}: main width', data['main_scroll_width'] <= data['main_width'] + 2, width=data['main_width'], scroll_width=data['main_scroll_width'], overflowing=data['overflowing'])
        check(f'{role}/{route_name}/{size}: fixed app shell', data['document_scroll_y'] == 0 and data['body_scroll_y'] == 0 and abs(data['body_top']) < 1, document_scroll_y=data['document_scroll_y'], body_scroll_y=data['body_scroll_y'], body_top=data['body_top'])
        return data

    panes = window._efantas_inline_dialog_host
    def reject_all():
        while panes.entries:
            panes.entries[-1]['dialog'].reject()
        QTest.qWait(100)

    def timed_native(open_fn, handle_fn):
        def handle():
            try:
                if not panes.entries:
                    check('native pane opened', False)
                    return
                handle_fn(panes.entries[-1]['dialog'])
            except Exception as error:
                check('native pane interaction', False, error=str(error))
                reject_all()
        QTimer.singleShot(180, handle)
        open_fn()
        QTest.qWait(250)

    try:
        wait(lambda: bool(loaded), 25)
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&!!window.EfantasPanels'), 25)
        check('XCB real window ready', app.platformName() == 'xcb' and loaded[-1], platform=app.platformName())
        for role in args.roles:
            click('#workspace-open')
            began = time.monotonic()
            click('#workspace-mode input[value=' + role + ']')
            wait(lambda: js('return document.body.dataset.workspace===' + json.dumps(role) + '&&document.querySelector("#workspace-switch-overlay").hidden'))
            check(role + ': actual pointer switch completes', True, elapsed_ms=round((time.monotonic() - began) * 1000, 1))
            js('const b=document.querySelector("#workspace-more");if(b&&b.getAttribute("aria-expanded")==="false")b.click();for(const e of document.querySelectorAll("#navigation details"))e.open=true;return true;')
            routes = args.routes or (js('return [...document.querySelectorAll("#navigation [data-route]")].map(e=>e.dataset.route)') + ['settings'])
            for name in routes:
                began = time.monotonic()
                try:
                    route(name)
                    data = inventory(role, name, '1440x960')
                    if role in ('beginner', 'developer') and name in ('photo-tasks', 'settings', 'connections', 'progress', 'chain', 'models'):
                        window.grab().save(str(out / f'{role}-{name}.png'))
                    check(role + '/' + name + ': route time', time.monotonic() - began < 2, elapsed_ms=round((time.monotonic() - began) * 1000, 1))
                    details = js('const list=[...document.querySelectorAll("#main details")].filter(e=>e.getClientRects().length&&!e.matches(".pt-stage")).slice(0,8);return list.map((e,i)=>({i,id:e.id,open:e.open,key:e.getAttribute("data-key"),text:e.querySelector("summary")?.textContent.trim()||"",occurrence:list.slice(0,i).filter(p=>p.querySelector("summary")?.textContent.trim()===e.querySelector("summary")?.textContent.trim()).length}))') if args.details_role in ('all', role) else []
                    for detail in details:
                        find = ('const d=document.getElementById(' + json.dumps(detail['id']) + ');const s=d?.querySelector(":scope>summary");') if detail['id'] else ('const d=[...document.querySelectorAll("#main details")].find(e=>e.getAttribute("data-key")===' + json.dumps(detail['key']) + ');const s=d?.querySelector(":scope>summary");') if detail['key'] else ('const s=[...document.querySelectorAll("#main details>summary")].filter(e=>e.textContent.trim()===' + json.dumps(detail['text']) + ')[' + str(detail['occurrence']) + '];')
                        click(locator=find + 'const e=s;')
                        first = js(find + 'return s?s.parentElement.open:null;')
                        QTest.qWait(380)
                        remained = js(find + 'return s?s.parentElement.open:null;')
                        check(role + '/' + name + ': details ' + detail['text'][:45], first != detail['open'] and remained == first, before=detail['open'], first=first, remained=remained)
                        click(locator=find + 'const e=s;')
                except Exception as error:
                    check(role + '/' + name + ': interaction', False, error=str(error))
                    window.grab().save(str(out / f'failure-{role}-{name}.png'))

        route('settings')
        window.raise_()
        window.activateWindow()
        QTest.qWait(160)
        term = '.term-help-demo .term-help-word'
        js('document.querySelector(' + json.dumps(term) + ').scrollIntoView({block:"center"});return true;')
        QTest.qWait(200)
        pos = js('const r=document.querySelector(' + json.dumps(term) + ').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};')
        started = time.monotonic()
        receiver = window.view.focusProxy() or window.view
        QTest.mouseMove(receiver, QPoint(10, 10))
        QTest.qWait(80)
        point = QPoint(round(pos['x']), round(pos['y']))
        QCursor.setPos(receiver.mapToGlobal(point))
        QTest.mouseMove(receiver, point)
        QTest.qWait(120)
        check('hover targets the actual visible label', js('return document.querySelector(' + json.dumps(term) + ').matches(":hover")'), position=pos, receiver=receiver.metaObject().className(), active=window.isActiveWindow())
        QTest.qWait(900)
        check('help does not open before 1.5 seconds', js('return document.querySelector("#term-help-tooltip").hidden'))
        wait(lambda: js('return !document.querySelector("#term-help-tooltip").hidden'), 3)
        check('real hover reveals meaning', True, elapsed_ms=round((time.monotonic() - started) * 1000, 1), text=js('return document.querySelector("#term-help-tooltip").innerText'))
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Escape)
        check('help Escape dismisses', js('return document.querySelector("#term-help-tooltip").hidden'))
        click('#term-help-enabled')
        check('help toggle updates native preference', window.desktop_settings.term_help is False and js('return document.body.dataset.termHelp==="off"'))
        click('#term-help-enabled')
        js('const e=document.querySelector("#term-help-delay");e.value="0.8";e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
        QTest.qWait(200)
        check('custom help delay saved', window.desktop_settings.term_help_delay == 800)
        click('#app-motion-enabled')
        check('motion off updates native preference and CSS', not window.desktop_settings.motion and js('return document.body.dataset.motion==="off"'))
        click('#app-motion-enabled')
        for ident, key in (('sidebar', Qt.Key.Key_Right), ('workflow', Qt.Key.Key_Up)):
            if ident == 'workflow':
                click('#workflow-toggle')
            before = js('return EfantasPanels.snapshot().preferred.' + ident)
            click('#' + ident + '-resizer')
            QTest.keyClick(window.view.focusProxy() or window.view, key)
            QTest.qWait(120)
            after = js('return EfantasPanels.snapshot().preferred.' + ident)
            check(ident + ' panel real keyboard resizes', after != before, before=before, after=after)
        click('#assistant-toggle')
        wait(lambda: js('return !document.querySelector("#assistant-panel").hidden'))
        click('#assistant-resizer')
        before = js('return EfantasPanels.snapshot().preferred.assistant')
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Left)
        QTest.qWait(150)
        check('assistant panel real keyboard resizes', js('return EfantasPanels.snapshot().preferred.assistant') != before)
        window.grab().save(str(out / 'three-panels.png'))
        window.resize(760, 650)
        window.view.setZoomFactor(1.5)
        QTest.qWait(250)
        for name in ('home', 'photo-tasks', 'activity', 'analysis-results', 'connections', 'preparation', 'settings'):
            try:
                route(name)
                inventory(args.roles[-1], name, '760x650 zoom150')
                window.grab().save(str(out / f'narrow-{name}.png'))
            except Exception as error:
                check('narrow/' + name, False, error=str(error))
        window.view.setZoomFactor(1)
        window.resize(1440, 960)
        QTest.qWait(200)
        def settings_cancel(dialog):
            check('settings is embedded native pane', not dialog.isWindow() and panes.currentWidget() is not panes.workspace)
            old = window.desktop_settings.zoom
            dialog.zoom.setValue(130)
            QTest.mouseClick(panes.entries[-1]['frame'].findChild(QPushButton, 'inline-native-back'), Qt.MouseButton.LeftButton)
            check('native settings back cancels edits', window.desktop_settings.zoom == old)
        timed_native(window.open_settings, settings_cancel)
        timed_native(window.assistant_client.openSettings, lambda dialog: inspect_llm(dialog))
        check('all three native LLM tabs open and cancel without applying', not panes.entries)
        def inspect_file(dialog):
            check('file chooser is embedded and cancelable', not dialog.isWindow() and dialog.isVisible())
            dialog.reject()
        timed_native(lambda: window.inline_module.get_open_file_name(window, _KO['text_001']), inspect_file)
        timed_native(window.show_about, lambda dialog: (check('about is embedded', not dialog.isWindow()), dialog.reject()))
        def exit_back(dialog):
            check('exit offers continued-search minimize and app-only exit', dialog.findChild(QPushButton, 'lifecycle-minimize') is not None and dialog.findChild(QPushButton, 'lifecycle-exit-only') is not None)
            QTest.mouseClick(dialog.findChild(QPushButton, 'lifecycle-back'), Qt.MouseButton.LeftButton)
        # The exit review is a small window of its own over the workspace, not a pane in it.
        window.lifecycle.requestExit()
        QTest.qWait(250)
        review = window.lifecycle.dialog
        check('exit review opens as a small window over the workspace', review is not None and review.isWindow() and not panes.entries)
        if review is not None:
            exit_back(review)
            QTest.qWait(100)
        check('exit confirmation back retains the app', not window.closed and not panes.entries and window.lifecycle.dialog is None)
        check('native cancel restores workspace without retained grab', panes.currentWidget() is panes.workspace and app.activePopupWidget() is None and QWidget.mouseGrabber() is None and QWidget.keyboardGrabber() is None)
        window.view.reload()
        QTest.qWait(1500)
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        check('help delay and role survive reload', js('return EfantasTermHelp.delay===800&&document.body.dataset.workspace===' + json.dumps(args.roles[-1])))
        check('no renderer errors or unhandled promises', not window.page.console_errors and not js('return globalThis.auditAsyncErrors'), console_errors=window.page.console_errors, async_errors=js('return globalThis.auditAsyncErrors'))
    except Exception as error:
        check('audit harness', False, error=str(error))
        window.grab().save(str(out / 'harness-failure.png'))
    finally:
        reject_all()
        heartbeat.stop()
        check('Qt event loop stays responsive', max(heartbeat_gaps, default=0) < 2, max_gap_ms=round(max(heartbeat_gaps, default=0) * 1000, 1))
        check('read-only fixture receives no write/model/external operation', all(method == 'GET' for method, _ in fixture.requests) and not fixture.blocked, blocked=fixture.blocked, requests=len(fixture.requests))
        window.close()
        QTest.qWait(180)
        fixture.stop()
        report = {'platform': app.platformName(), 'qt_version': qVersion(), 'checks': checks, 'inventory': inventories, 'not_exercised': ['real inference and capture: separate live audit', 'external API and local model install: separate provider audit', 'backend mutation buttons: read-only UI audit'], 'external_calls': 0, 'physical_capture': 0}
        (out / 'ui-journey.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({'checks': len(checks), 'failed': sum(c['status'] == 'failed' for c in checks), 'inventory': len(inventories), 'out': str(out)}), flush=True)
    return 0 if checks and all(c['status'] == 'passed' for c in checks) else 1

    # Kept local so dialogs share the same disposition and never save secrets.


def inspect_llm(dialog):
    tabs = dialog.findChild(QTabWidget, 'llm-connection-method')
    if tabs is None:
        raise AssertionError('LLM tabs missing')
    for i in range(tabs.count()):
        tabs.setCurrentIndex(i)
        QTest.qWait(120)
        if not tabs.widget(i).isVisible():
            raise AssertionError('LLM tab did not become visible')
    key = dialog.findChild(QLineEdit, 'chat-key')
    if key is None or key.echoMode() != QLineEdit.EchoMode.Password:
        raise AssertionError('API password field missing')
    dialog.reject()


if __name__ == '__main__':
    raise SystemExit(main())
