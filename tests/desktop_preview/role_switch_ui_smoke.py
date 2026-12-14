"""Real Qt pointer/keyboard role switching, with no native popup and GET-only API.

Use an external process timeout as well: a blocked Qt event loop cannot run its
own timeout. Environment selects offscreen, nested X11, or the user desktop.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'role_switch_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
import platform
platform.processor()  # Resolve host metadata before the fixture blocks subprocesses.
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-role-switch-'))
    if args.out:
        out.mkdir(parents=True, exist_ok=False)
    app = QApplication(sys.argv[:1])
    fixture = None
    options = {}
    if not args.offline:
        fixture = SampleServer(out / 'server')
        fixture.seed_configuration()
        fixture.seed_tasks()
        fixture.start()
        options['api_url'] = f'http://127.0.0.1:{fixture.port}'
    window = host.PreviewWindow(korean_profile(out / 'profile'), **options)
    checks, steps, gaps = [], [], []
    started = finished = False
    previous = time.monotonic()

    def tick():
        nonlocal previous
        now = time.monotonic()
        gaps.append(now - previous)
        previous = now
    heartbeat = QTimer()
    heartbeat.timeout.connect(tick)
    heartbeat.start(100)

    def record(name, ok, **details):
        checks.append({'name': name, 'ok': bool(ok), **details})
        (out / 'role-switch-partial.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2))

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        heartbeat.stop()
        if error:
            record('harness', False, error=str(error))
        record('Qt event loop remains responsive', bool(gaps) and max(gaps) < 2, max_gap_seconds=round(max(gaps, default=0), 3))
        record('no Qt popup or retained input grab', app.activePopupWidget() is None and QWidget.mouseGrabber() is None and QWidget.keyboardGrabber() is None)
        record('no renderer errors', not window.page.console_errors, errors=window.page.console_errors)
        if fixture:
            record('all requests are GET with no device or model calls', all(m == 'GET' for m, p in fixture.requests) and not fixture.blocked)
        window.view.grab().save(str(out / 'role-selector.png'))
        window.close()
        events = [json.loads(line) for line in window.diagnostics.path.read_text().splitlines()]
        begins = [e for e in events if e['event'] == 'workspace_begin']
        ends = [e for e in events if e['event'] == 'workspace_end']
        record('every role change has a persisted completion trace', len(begins) >= 10 and [e['mode'] for e in begins] == [e['mode'] for e in ends])
        if fixture:
            fixture.stop()
        report = {'passed': all(c['ok'] for c in checks), 'checks': checks, 'platform': app.platformName(),
                  'offline': args.offline, 'role_changes': len(ends),
                  'max_switch_ms': max((e.get('elapsed_ms', 0) for e in ends), default=0), 'output': str(out)}
        (out / 'role-switch.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({k: v for k, v in report.items() if k != 'checks'}, ensure_ascii=False), flush=True)
        app.exit(0 if report['passed'] else 1)

    def js(source, ready):
        def done(raw):
            if finished:
                return
            try:
                value = json.loads(raw)
                if value.get('error'):
                    raise ValueError(value['error'])
                ready(value)
            except (TypeError, ValueError, KeyError) as error:
                finish(error)
        window.page.runJavaScript('JSON.stringify((()=>{try{' + source + '}catch(e){return {error:e.message}}})())', done)

    def check_mode(name, expected, then):
        def verified(value):
            record(name, value['mode'] == expected and value['checked'] == expected and value['draft'] == _KO['text_001'] and value['noSelect'] and value['fits'] and value['visibleDraft'] in (None, _KO['text_001']), observed=value)
            record(name + ': no popup after input', app.activePopupWidget() is None)
            if value['mode'] != expected:
                finish('role not applied')
            else:
                then()
        QTimer.singleShot(380, lambda: js("return {mode:EfantasDesktop.workspace.snapshot().mode,checked:document.querySelector('#workspace-mode input:checked').value,draft:EfantasPlatform.preferences.get('prompt-draft:'+(globalThis.EfantasHost?.origin||'offline'),{}).request,visibleDraft:document.querySelector('#prompt-request')?.value??null,noSelect:!document.querySelector('select#workspace-mode'),fits:document.querySelector('#workspace-mode').scrollWidth<=document.querySelector('#workspace-mode').clientWidth+1}", verified))

    def click_mode(route, mode):
        def position(value):
            receiver = window.view.focusProxy() or window.view
            zoom = window.view.zoomFactor()
            point = QPoint(round(value['x'] * zoom), round(value['y'] * zoom))
            QTest.mousePress(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            record(route + '/' + mode + ': press opens no native popup', app.activePopupWidget() is None)
            QTest.mouseRelease(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            check_mode(route + '/' + mode + ': pointer selection and preserved draft', mode, next_step)
        def located(_):
            QTimer.singleShot(240, lambda: js("document.querySelector('#workspace-open').click();const el=document.querySelector('#workspace-mode input[value=" + mode + "]');el.closest('label').scrollIntoView({block:'nearest'});const r=el.closest('label').getBoundingClientRect();return {x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)}", position))
        js('location.hash=' + json.dumps(route) + ';return {}', located)

    routes = ['home', 'search', 'results', 'progress'] if args.offline else ['home', 'configuration', 'tasks', 'search', 'results', 'progress']
    for route in routes:
        for mode in ('beginner', 'developer', 'researcher', 'general'):
            steps.append(lambda route=route, mode=mode: click_mode(route, mode))

    def keyboard():
        def focused(_):
            receiver = window.view.focusProxy() or window.view
            QTest.keyClick(receiver, Qt.Key.Key_Right)
            check_mode('arrow key changes the radio choice', 'developer', keyboard_space)
        js("location.hash='home';return {}", lambda _: QTimer.singleShot(240, lambda: js(
            "document.querySelector('#workspace-open').click();document.querySelector('#workspace-mode input[value=general]').focus();return {}", focused)))
    def keyboard_space():
        def focused(_):
            QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Space)
            check_mode('space selects the focused choice', 'researcher', small_window)
        js("document.querySelector('#workspace-open').click();document.querySelector('#workspace-mode input[value=researcher]').focus();return {}", focused)
    def small_window():
        window.view.grab().save(str(out / 'role-selector-normal.png'))
        window.resize(760, 650)
        window.view.setZoomFactor(1.5)
        QTimer.singleShot(400, lambda: click_mode('home', 'beginner'))
    def reload():
        window.view.reload()
        QTimer.singleShot(1800, lambda: check_mode('reload retains role and request at narrow zoom', 'beginner', finish))
    steps.extend([keyboard, reload])

    def next_step():
        if not finished:
            steps.pop(0)() if steps else finish()

    def loaded(ok):
        nonlocal started
        if started:
            return
        started = True
        if not ok:
            finish('page load failed')
            return
        def prepared(_):
            next_step()
        def open_legacy_input():
            js("location.hash='progress';return {}", lambda _: QTimer.singleShot(300, lambda: js(("const el=document.querySelector('#prompt-request');el.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ";el.dispatchEvent(new Event('input',{bubbles:true}));return {}"), prepared)))
        QTimer.singleShot(1600, open_legacy_input)
    window.view.loadFinished.connect(loaded)
    window.show()
    window.activateWindow()
    QTimer.singleShot(55000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
