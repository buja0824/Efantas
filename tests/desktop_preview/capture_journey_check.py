"""Opt-in real Qt UI capture → local interpretation → CV/track → evidence → stop.

Camera pixels go only to the explicitly selected local analysis server. Window
capture uses a dedicated CC0 canvas, never another user's window. No ingest token
or preview pixel is written to the audit report. Server evidence is test output.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'capture_journey_check.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default='http://127.0.0.1:8790')
    parser.add_argument('--kind', choices=['camera', 'window'], required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--preview-only', action='store_true',
                        help='Check native-to-UI preview, consent and release without frame uploads or analysis.')
    parser.add_argument('--crop', action='store_true',
                        help='Also check real CC0 window crop and source changes (window preview-only).')
    args = parser.parse_args()
    if args.crop and (args.kind != 'window' or not args.preview_only):
        parser.error('--crop requires --kind window --preview-only')
    args.out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    canvas = None; second_canvas = None
    if args.kind == 'window':
        canvas = QLabel()
        canvas.setWindowTitle('EFANTAS AUDIT CC0 CANVAS')
        canvas.setPixmap(QPixmap(str(ROOT / 'deploy/pc_tools/assets/ref_street.jpg')))
        canvas.resize(1100, 720)
        canvas.move(2200, 200)
        canvas.show()
        if args.crop:
            second_canvas = QLabel()
            second_canvas.setWindowTitle('EFANTAS AUDIT CC0 CANVAS SECOND')
            second_canvas.setPixmap(canvas.pixmap())
            second_canvas.resize(700, 480)
            second_canvas.move(2200, 1100)
            second_canvas.show()
    spec = importlib.util.spec_from_file_location('capture_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=args.api, allow_search=True)
    loaded = []
    window.view.loadFinished.connect(loaded.append)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks = []
    capture = window.photo_tasks.app_capture
    timings = {}

    def state():
        return json.loads(window.photo_tasks.getState())

    def wait(pred, label, seconds=40):
        start = time.monotonic()
        while time.monotonic() - start < seconds:
            if pred():
                timings[label] = round((time.monotonic() - start) * 1000, 1)
                return
            QTest.qWait(50)
        raise AssertionError(label + ' timed out')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 'JS response', 10)
        record = json.loads(values[0]) if values[0] else {}
        if record.get('error'):
            raise AssertionError(record['error'])
        return record.get('value')

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("control missing or disabled: " + ' + json.dumps(selector) + ');e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("input missing");e.value=' + json.dumps(str(value)) + ';e.dispatchEvent(new Event("input",{bubbles:true}));e.dispatchEvent(new Event("change",{bubbles:true}));return true')

    def check(name, ok, **detail):
        checks.append({'name': name, 'ok': bool(ok), **detail})
        (args.out / 'checks.json').write_text(json.dumps({'checks': checks, 'timings_ms': timings}, ensure_ascii=False, indent=2))
        print(json.dumps(checks[-1], ensure_ascii=False), flush=True)
        if not ok:
            raise AssertionError(name)

    def crop_and_change_source(source):
        revision = capture.state['revision']
        click('[data-app-capture-action="crop-toggle"]')
        js('document.querySelector(".ac-image-frame").scrollIntoView({block:"center"});return true')
        QTest.qWait(100)
        rect = js('const r=document.querySelector(".ac-image-frame").getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height}')
        start = QPoint(round(rect['x'] + rect['width'] * .2), round(rect['y'] + rect['height'] * .15))
        end = QPoint(round(rect['x'] + rect['width'] * .8), round(rect['y'] + rect['height'] * .75))
        receiver = window.view.focusProxy() or window.view
        QTest.mousePress(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(receiver, end, 100)
        QTest.mouseRelease(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        wait(lambda: capture.state['revision'] > revision and capture.state['region'] is not None,
             'real pointer crop response', 10)
        region = capture.state['region']
        check('native pointer selects the visible CC0 window area',
              all(abs(a - b) < .02 for a, b in zip(region, [.2, .15, .6, .6])), region=region)
        wait(lambda: js('return EfantasAppCapture.snapshot().revision===' + str(capture.state['revision'])),
             'crop revision reaches UI')
        check('changing crop revokes prior consent', js('return !document.querySelector("#app-capture-consent").checked&&document.querySelector("[data-app-capture-action=start]").disabled&&!document.querySelector(".ac-crop-box").hidden'))
        # Numeric adjustment uses the same visible controls as the user. Process
        # one real frame in memory to check crop dimensions without any upload.
        revision = capture.state['revision']
        for key, value in [('x', 10), ('y', 10), ('w', 60), ('h', 60)]:
            fill('[data-app-capture-region="' + key + '"]', value)
        click('[data-app-capture-action="crop-apply"]')
        wait(lambda: capture.state['revision'] > revision and capture.state['region'] == [.1, .1, .6, .6],
             'numeric crop response')
        wait(lambda: not capture._latest.isNull(), 'fresh CC0 frame for crop')
        frame = capture._latest.copy()
        encoded = capture._sample.__globals__['encode_frame'](frame, capture.state['region'])
        expected = (round(.7 * frame.width()) - round(.1 * frame.width()),
                    round(.7 * frame.height()) - round(.1 * frame.height()))
        check('real window frame crops to the selected dimensions in memory', tuple(encoded[2:4]) == expected,
              full_size=[frame.width(), frame.height()], cropped_size=list(encoded[2:4]))
        del encoded, frame
        wait(lambda: js('return EfantasAppCapture.snapshot().revision===' + str(capture.state['revision'])),
             'numeric crop revision reaches UI')
        click('#app-capture-consent')
        check('crop needs and accepts fresh consent', js('return !document.querySelector("[data-app-capture-action=start]").disabled'))
        target = next((r for r in capture.state['sources'] if r.get('label') == 'EFANTAS AUDIT CC0 CANVAS SECOND'), None)
        check('second dedicated CC0 source is available', target is not None)
        revision = capture.state['revision']
        click('[data-app-capture-action="select"][data-value="' + target['id'] + '"]')
        wait(lambda: capture.state['revision'] > revision and bool(capture.state['preview'])
             and js('return EfantasAppCapture.snapshot().revision===' + str(capture.state['revision'])),
             'second CC0 source preview')
        check('changing window resets crop and prior consent', capture.state['selection']['id'] == target['id']
              and capture.state['region'] is None
              and js('return !document.querySelector("#app-capture-consent").checked&&document.querySelector("[data-app-capture-action=start]").disabled'),
              revision=capture.state['revision'], selected_kind=capture.state['selection']['kind'], region=capture.state['region'])
        revision = capture.state['revision']
        click('[data-app-capture-action="select"][data-value="' + source['id'] + '"]')
        wait(lambda: capture.state['revision'] > revision and bool(capture.state['preview'])
             and js('return EfantasAppCapture.snapshot().revision===' + str(capture.state['revision'])),
             'original CC0 source reselected')
        check('original source can be reselected without transfer', capture.state['selection']['id'] == source['id']
              and capture.state['frames_sent'] == 0 and capture._binding is None
              and js('return !document.querySelector("#app-capture-consent").checked&&document.querySelector("[data-app-capture-action=start]").disabled'))
        click('#app-capture-consent')

    def analyse(question, name):
        fill('#photo-request-text', question)
        click('[data-photo-action="llm-profile"][data-value="local"]')
        click('[data-photo-action="submit-text"]')
        wait(lambda: not state()['busy'], name + ' interpretation', 180)
        check(name + ' local interpretation', bool(state().get('task')), error=(state().get('error') or {}).get('code'))
        click('#photo-confirm-task')
        click('[data-photo-action="confirm-task"]')
        wait(lambda: not state()['busy'], name + ' plan', 60)
        plan = state().get('plan') or {}
        check(name + ' plan ready', (plan.get('readiness') or {}).get('state') == 'ready')
        check(name + ' explicit run approval required', state().get('run') is None)
        click('[data-photo-action="start-run"]')
        wait(lambda: (state().get('run') or {}).get('state') in ('succeeded', 'failed', 'cancelled', 'interrupted'), name + ' CV run', 180)
        run = state()['run']
        items = ((run.get('result') or {}).get('data') or {}).get('items') or []
        check(name + ' actual inference', run['state'] == 'succeeded', run_id=run['run_id'], items=len(items), error=(run.get('error') or {}).get('code'))
        js("location.hash='analysis-results';return true")
        wait(lambda: js("return !!document.querySelector('#photo-results-view')||!!document.querySelector('[data-photo-action=select-run]')"), name + ' results')
        QTest.qWait(250)
        check(name + ' answer screen', js(('return document.body.textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
        js("location.hash='photo-tasks';return true")
        QTest.qWait(250)

    try:
        wait(lambda: bool(loaded) and loaded[-1], 'document load')
        wait(lambda: state()['connection'] == 'ready', 'real server capabilities')
        js("location.hash='photo-tasks';return true")
        wait(lambda: js("return !!document.querySelector('[data-photo-action=input-mode][data-value=live]')"), 'input mode')
        click('[data-photo-action="input-mode"][data-value="live"]')
        capture.refreshSources()
        source = next((r for r in capture.state['sources'] if r['kind'] == 'camera' if args.kind == 'camera'), None) if args.kind == 'camera' else next((r for r in capture.state['sources'] if r.get('label') == 'EFANTAS AUDIT CC0 CANVAS'), None)
        check('source found on app PC', source is not None, kind=args.kind)
        wait(lambda: js('return !!document.querySelector(' + json.dumps('[data-app-capture-action="select"][data-value="' + source['id'] + '"]') + ')'), 'source choice')
        capture_method_count = capture.metaObject().methodCount()
        click('[data-app-capture-action="select"][data-value="' + source['id'] + '"]')
        wait(lambda: bool(capture.state['preview']), 'real capture preview', 20)
        wait(lambda: js("return !!document.querySelector('.ac-preview:not([hidden])')&&!document.querySelector('#app-capture-consent').disabled"), 'usable preview and consent', 15)
        check('preview stays local before consent', capture.state['frames_sent'] == 0 and capture._binding is None, size=capture.state['preview_size'])
        check('source callbacks leave WebChannel meta-object stable',
              capture.metaObject().methodCount() == capture_method_count)
        check('native state reaches the visible preview', js('const s=EfantasAppCapture.snapshot(),image=document.querySelector(".ac-preview");return s.status==="preview"&&s.revision===' + str(capture.state['revision']) + '&&!!s.selection&&image.complete&&image.naturalWidth>0'))
        check('start disabled before consent', js("return document.querySelector('[data-app-capture-action=start]').disabled"))
        fill('#app-capture-fps', 3)
        fill('#app-capture-buffer', 15)
        click('#app-capture-consent')
        check('consent enables explicit start', js("return !document.querySelector('[data-app-capture-action=start]').disabled"))
        if args.preview_only:
            if args.crop:
                crop_and_change_source(source)
            click('#app-capture-consent')
            check('revoking consent disables start again', js("return document.querySelector('[data-app-capture-action=start]').disabled"))
            click('[data-app-capture-action="preview-stop"]')
            wait(lambda: not capture.active and js('return EfantasAppCapture.snapshot().status==="idle"'), 'local preview release')
            check('preview stop releases device without transmission', capture.state['frames_sent'] == 0 and capture._binding is None and not capture.timer.isActive())
            check('capture UI reports no renderer error', not window.page.console_errors)
            return 0
        click('[data-app-capture-action="start"]')
        wait(lambda: capture.state['frames_sent'] >= 5, 'actual server frame POST', 30)
        check('capture sending and receipt count', capture.state['status'] == 'sending', acknowledged_frames=capture.state['frames_sent'])
        click('[data-photo-action="session-refresh"]')
        wait(lambda: (state().get('session') or {}).get('frames', 0) >= 3, 'server session frames')
        sess = state()['session']
        check('server gets real image dimensions', sess['width'] > 0 and sess['height'] > 0, width=sess['width'], height=sess['height'], frames=sess['frames'])
        js("location.hash='settings';return true")
        QTest.qWait(300)
        check('capture status survives navigation', js("return !!document.querySelector('#app-capture-global:not([hidden])')"))
        js("location.hash='photo-tasks';return true")
        QTest.qWait(300)
        click('[data-photo-action="session-capture"]')
        wait(lambda: (state().get('input') or {}).get('kind') == 'image' and not state()['busy'], 'snapshot from session')
        check('snapshot becomes common image input', state()['input']['kind'] == 'image')
        analyse(_KO['text_002'], 'snapshot')
        fill('#photo-session-clip', 3)
        click('[data-photo-action="session-clip"]')
        wait(lambda: (state().get('input') or {}).get('kind') == 'video' and not state()['busy'], 'recent clip from buffer')
        check('recent clip becomes common video input', state()['input']['kind'] == 'video')
        analyse(_KO['text_003'], 'clip tracking')
        click('[data-app-capture-action="stop"]')
        wait(lambda: (state().get('session') or {}).get('state') == 'stopped', 'stop receipt')
        check('explicit stop releases device', not capture.active and not capture.timer.isActive())
    except Exception as exc:
        public_ui = js("const s=EfantasAppCapture.snapshot(),c=document.querySelector('#app-capture-consent'),i=document.querySelector('.ac-preview');return {status:s.status,revision:s.revision,selected:!!s.selection,preview_bytes:(s.preview||'').length,sources:s.sources.length,checkbox:!!c,disabled:c?.disabled,image_hidden:i?.hidden}")
        native_meta = {k: capture.state.get(k) for k in ('status', 'revision')}
        native_meta.update(preview_bytes=len(capture.state.get('preview') or ''), sources=len(capture.state['sources']))
        checks.append({'name': 'journey failed', 'ok': False, 'error': str(exc)[:500], 'capture_error': (capture.state.get('error') or {}).get('code'), 'task_error': (state().get('error') or {}).get('code'), 'public_ui': public_ui, 'native_meta': native_meta})
        print(json.dumps(checks[-1], ensure_ascii=False), flush=True)
    finally:
        if capture.active:
            capture.stopCapture()
            try:
                wait(lambda: (state().get('session') or {}).get('state') in ('stopped', 'failed', None), 'cleanup stop receipt', 30)
            except AssertionError:
                pass
        window.close()
        if canvas:
            canvas.close()
        if second_canvas:
            second_canvas.close()
        app.processEvents()
        report = {'schema_version': 1, 'kind': args.kind, 'api': args.api, 'qt': __import__('PySide6').__version__,
                  'preview_only': args.preview_only,
                  'crop_checked': args.crop,
                  'checks': checks, 'timings_ms': timings, 'released': not capture.active, 'passed': all(c['ok'] for c in checks)}
        (args.out / 'checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'released': report['released']}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
