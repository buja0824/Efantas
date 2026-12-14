"""Full Qt app: inline capture, crop, consent and cross-page stop (synthetic only)."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'app_capture_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QScreenCapture
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from photo_tasks_fixture import PhotoFixture, ROOT


class CaptureFixture(PhotoFixture):
    def __init__(self, jpeg):
        super().__init__(jpeg); self.session = None; self.sent = 0; self.commands = {}
        self.token = 'SYNTHETIC_CAPTURE_TOKEN_NO_CREDENTIAL_1234'

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if path == '/api/v1/capabilities':
            status, envelope = super().dispatch(method, target, headers, raw)
            envelope['data']['sessions'] = {'kinds': ['camera', 'screen'], 'screen_modes': ['full', 'window', 'region'],
                'app_capture': {'supported': True}}
            envelope['data']['commands'] = {'kinds': ['session.start', 'session.stop']}
            return status, envelope
        if path.startswith('/api/v1/sessions'):
            self.requests.append({'method': method, 'path': path, 'body': {'jpeg_bytes': len(raw)} if path.endswith('/frames') else json.loads(raw) if raw else {}})
            if path.endswith('/frames'):
                if headers.get('X-Efantas-Session-Token') != self.token:
                    return self.error('session_token_invalid', 'synthetic token rejection', 403)
                self.sent += 1; self.session.update(state='active', frames=self.sent, buffered=self.sent)
                return 200, self.envelope({'accepted': True, 'seq': self.sent, 'width': 320, 'height': 240})
            if path == '/api/v1/sessions' and method == 'POST':
                body = json.loads(raw)
                self.session = self.session or {'session_id': 'capture-ui-session', 'input_id': 'capture-ui-input',
                    'server_instance_id': self.server_id, 'kind': body['kind'], 'state': 'starting',
                    'frames': 0, 'buffered': 0, 'width': 320, 'height': 240, 'buffer_s': 15}
                command = self.commands.setdefault(body['command_id'], {'command_id': body['command_id'],
                    'kind': 'session.start', 'server_instance_id': self.server_id, 'state': 'succeeded',
                    'receipt': {'session_id': 'capture-ui-session', 'input_id': 'capture-ui-input'}})
                return 200, self.envelope({'session': self.session, 'command': command, 'ingest': {
                    'method': 'POST', 'path': '/api/v1/sessions/capture-ui-session/frames', 'content_type': 'image/jpeg',
                    'token_header': 'X-Efantas-Session-Token', 'token': self.token,
                    'max_bytes': 4194304, 'max_side': 1920, 'max_fps': 5.0}})
            if path.endswith('/stop'):
                body = json.loads(raw); self.session['state'] = 'stopped'
                command = {'command_id': body['command_id'], 'kind': 'session.stop', 'server_instance_id': self.server_id,
                    'state': 'succeeded', 'target': 'capture-ui-session', 'receipt': {'session_id': 'capture-ui-session'}}
                return 200, self.envelope({'session': self.session, 'command': command})
            if path == '/api/v1/sessions/capture-ui-session': return 200, self.envelope({'session': self.session})
            if path == '/api/v1/sessions': return 200, self.envelope({'sessions': [self.session] if self.session else []})
            if path == '/api/v1/sessions/sources': return 200, self.envelope({'app': {'available': True},
                'screen': {'available': False}, 'camera': {'available': False, 'devices': []}})
            if path.endswith('/frame.jpg'): return 200, self.jpeg
            return self.error('unused_capture_route', 'synthetic capture route unavailable')
        return super().dispatch(method, target, headers, raw)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--out', type=Path)
    args = parser.parse_args(); out = args.out or Path(tempfile.mkdtemp(prefix='efantas-app-capture-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([]); image = QImage(640, 480, QImage.Format.Format_RGB32); image.fill(QColor('#315c70'))
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    data = QByteArray(); buf = QBuffer(data); buf.open(QIODevice.OpenModeFlag.WriteOnly); image.save(buf, 'JPEG', 70)
    fixture = CaptureFixture(bytes(data)).start()
    spec = importlib.util.spec_from_file_location('capture_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec); spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    loaded = []; window.view.loadFinished.connect(loaded.append)
    window.compatibility_client.close(); window.resize(1440, 960); window.show(); checks = []
    capture = window.photo_tasks.app_capture
    def wait(condition, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition(): return
            QTest.qWait(30)
        raise AssertionError('capture UI did not become ready')
    def js(code):
        values = []; window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5); row = json.loads(values[0]) if values[0] else {}
        if row.get('error'): raise AssertionError(row['error'])
        return row.get('value')
    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        print(name + ': ' + str(bool(value)), flush=True)
        if not value: raise AssertionError(name)
    def click(selector):
        js('const node=document.querySelector('+json.dumps(selector)+');if(!node||node.disabled)throw Error("control missing/disabled");node.click();return true')
    try:
        wait(lambda: bool(loaded) and loaded[-1], 20)
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        wait(lambda: window.photo_tasks.state['connection'] == 'ready')
        js("location.hash='photo-tasks';return true")
        wait(lambda: js("return !!document.querySelector('#photo-tasks-view')"))
        click('[data-photo-action="input-mode"][data-value="live"]')
        wait(lambda: js('return !!document.querySelector(".ac-panel")'))
        check('camera and screen are inside app display', js('return !!document.querySelector(".ac-panel")&&!document.querySelector(".ac-panel dialog")'))
        check('server input stays in collapsed advanced section', js('const node=document.querySelector("details[data-photo-disclosure=server-capture-advanced]");return !!node&&!node.open'))
        # Seed a fake Qt source and synthetic image; no physical camera is opened.
        capture._source = SimpleNamespace(stop=lambda: None, deleteLater=lambda: None)
        capture.state.update(status='preview', revision=1, selection={'id': 'camera:synthetic', 'kind': 'camera', 'label': _KO['text_001']},
            sources=[{'id': 'camera:synthetic', 'kind': 'camera', 'label': _KO['text_001']}])
        # A real source emits its selection before the first asynchronous frame.
        # The checkbox must become usable when that frame arrives without a crop,
        # role switch, or page navigation forcing an unrelated full redraw.
        capture._emit()
        wait(lambda: js('return EfantasAppCapture.snapshot().revision===1'))
        check('consent disabled while waiting for first frame', js('return document.querySelector("#app-capture-consent").disabled'))
        capture._latest = image; capture._sample()
        wait(lambda: js('return !document.querySelector(".ac-preview").hidden'))
        check('first frame enables consent without another operation', js('return !document.querySelector("#app-capture-consent").disabled'))
        check('first frame enables crop controls without another operation', js('return !document.querySelector("[data-app-capture-action=crop-toggle]").disabled&&document.querySelectorAll("[data-app-capture-region]").length===4'))
        check('local preview starts no frame upload', fixture.sent == 0 and not any(r['method']=='POST' for r in fixture.requests))
        check('local preview is marked across pages', js(('return !document.querySelector("#app-capture-global").hidden&&document.querySelector("#app-capture-global").textContent.includes(' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ')')))
        check('start disabled before consent', js('return document.querySelector("[data-app-capture-action=start]").disabled'))
        capture.setRegion('[0,0,0.5,1]')
        wait(lambda: js('return EfantasAppCapture.snapshot().revision===2'))
        check('crop reflected in preview without extra window', js('return !document.querySelector(".ac-crop-box").hidden') and not window._efantas_inline_dialog_host.entries)
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select('+json.dumps(role)+');return true')
            QTest.qWait(120)
            check(role + ' capture pane stays in viewport', js('const panel=document.querySelector(".ac-panel"),r=panel.getBoundingClientRect();return EfantasDesktop.workspace.snapshot().mode==='+json.dumps(role)+'&&!!panel&&r.right<=innerWidth+1&&document.body.scrollWidth<=innerWidth+1'))
        js('document.querySelector(".ac-panel").scrollIntoView({block:"start"});return true')
        QTest.qWait(80); window.view.grab().save(str(out / 'synthetic-local-preview-1440.png'))
        click('#app-capture-consent')
        check('fresh consent enables capture', js('return !document.querySelector("[data-app-capture-action=start]").disabled'))
        click('[data-app-capture-action="start"]')
        wait(lambda: capture._binding is not None)
        capture._latest = image; capture._sample(); wait(lambda: fixture.sent > 0)
        check('native POST sends JPEG only to selected synthetic server', all(r['path']=='/api/v1/sessions/capture-ui-session/frames' for r in fixture.requests if 'jpeg_bytes' in r['body']))
        wait(lambda: js(('return document.querySelector("#app-capture-global").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
        js("location.hash='settings';return true"); QTest.qWait(150)
        check('global capture stop remains available in settings', js('return !document.querySelector("#app-capture-global").hidden&&!!document.querySelector("#app-capture-global [data-app-capture-action=stop]")'))
        click('#app-capture-global [data-app-capture-action="stop"]')
        wait(lambda: window.photo_tasks.state['session']['state'] == 'stopped')
        check('global stop releases source and hides status after confirmation', not capture.active and js('return document.querySelector("#app-capture-global").hidden'))
        # The app wires its multimedia receivers through lambdas (app_capture._open_source): a bound method would become a
        # method of the published object, one the page can call (a non-frame argument crashed the app) and, wired after the
        # page has subscribed, one that silently stops capture state delivery. Open a screen source the app's way, with
        # start() patched out so no screen is read, and see the page still follow the capture.
        def signatures():
            meta = capture.metaObject(); return [meta.method(i).methodSignature().data().decode() for i in range(meta.methodCount())]
        before = signatures()
        with patch.object(QScreenCapture, 'start', lambda self: None):
            capture._open_source({'kind': 'screen', 'mode': 'region'}, QGuiApplication.primaryScreen())
        opened = isinstance(capture._source, QScreenCapture) and capture._sink is not None
        wait(lambda: js('return EfantasAppCapture.snapshot().status==="preview"'))
        capture.halt(); wait(lambda: js('return EfantasAppCapture.snapshot().status==="idle"'))
        names = {name.split('(')[0] for name in signatures()}
        check('real multimedia receivers keep WebChannel meta-object stable and off the page',
              opened and signatures() == before and not names & {'_received', '_source_error', '_encoded', '_sample'})
        check('no native popup or renderer error', not window._efantas_inline_dialog_host.entries and not window.page.console_errors)
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
    finally:
        window.exit_approved = True; window.close(); QTest.qWait(100); fixture.close()
    report = {'passed': all(c['ok'] for c in checks), 'checks': checks,
              'input': 'synthetic frames only', 'external_transmission': False, 'real_model_inference': False}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False)); return 0 if report['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
