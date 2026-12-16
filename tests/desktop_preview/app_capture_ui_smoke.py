"""Full Qt app: inline capture, process blocks, crop (also in the enlarged view), consent and cross-page stop (synthetic only)."""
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

from PySide6.QtCore import QPoint, Qt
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
        # Process blocks: order, level and done marks follow the capture; a source, its first frame and a region are done.
        blocks = js('return [...document.querySelectorAll(".ac-panel [data-ac-step]")].map(b=>{const r=b.getBoundingClientRect();return {name:b.dataset.acStep,order:b.querySelector(".ps-order")?.textContent,level:b.dataset.psLevel,state:b.dataset.psState,current:b.dataset.psCurrent==="true",x:Math.round(r.left),top:Math.round(r.top),bottom:Math.round(r.bottom)}})')
        by = {row['name']: row for row in blocks}
        check('capture blocks show their order, level and done marks', [row['name'] for row in blocks] == ['source', 'preview', 'region', 'options', 'consent', 'start']
              and [row['order'] for row in blocks] == ['1', '2', '3', '4', '5', '6'] and [row['level'] for row in blocks] == ['required', 'recommended', 'optional', 'optional', 'required', 'required']
              and [row['state'] for row in blocks] == ['done', 'done', 'done', 'none', 'todo', 'todo'] and [row['name'] for row in blocks if row['current']] == ['consent'])
        # Block 1 sits beside blocks 2 and 3 while the panel has room for both; a panel with at most 820px of content
        # (app-capture.css) stacks them in order. Blocks 4 to 6 follow below either way. At 1440 the side panes leave
        # about 660px, at 1800 about 860px.
        def arrangement(size):
            window.resize(size, 960); QTest.qWait(300)
            row = js('const p=document.querySelector(".ac-panel"),s=getComputedStyle(p);return {width:p.clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight),'
                     'blocks:[...document.querySelectorAll(".ac-panel [data-ac-step]")].map(b=>{const r=b.getBoundingClientRect();return {name:b.dataset.acStep,x:Math.round(r.left),right:Math.round(r.right),top:Math.round(r.top),bottom:Math.round(r.bottom)}})}')
            at = {b['name']: b for b in row['blocks']}
            below = max(at['source']['bottom'], at['region']['bottom']) <= at['options']['top'] < at['consent']['top'] < at['start']['top']
            beside = (at['source']['right'] <= at['preview']['x'] == at['region']['x'] and at['source']['top'] == at['preview']['top']
                      and at['preview']['bottom'] <= at['region']['top'])
            stacked = (at['source']['x'] == at['preview']['x'] == at['region']['x'] and at['source']['bottom'] <= at['preview']['top']
                       and at['preview']['bottom'] <= at['region']['top'])
            print('capture panel at', size, json.dumps(row), flush=True)
            return {'width': row['width'], 'beside': beside and below, 'stacked': stacked and below}
        narrow, wide = arrangement(1440), arrangement(1800)
        window.resize(1440, 960); QTest.qWait(300)
        check('a narrow capture panel stacks blocks 1 to 3 in order, and blocks 4 to 6 follow below', narrow['width'] <= 820 and narrow['stacked'] and not narrow['beside'])
        check('a wide capture panel puts block 1 beside blocks 2 and 3, and blocks 4 to 6 follow below', wide['width'] > 820 and wide['beside'] and not wide['stacked'])
        receiver = window.view.focusProxy() or window.view
        def point(selector, fx=.5, fy=.5):
            # CSS pixels of the page to the view's own coordinates.
            r = js('const r=document.querySelector(' + json.dumps(selector) + ').getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}')
            zoom = window.view.zoomFactor()
            return QPoint(round((r['x'] + r['w'] * fx) * zoom), round((r['y'] + r['h'] * fy) * zoom))
        def tip_for(selector, host):
            # A real pointer over the icon; a tip still shown for another icon is put away first.
            js('EfantasProcessSteps.hide();return true')
            QTest.mouseMove(receiver, point(selector))
            shown = ('const t=document.querySelector("#process-step-tip"),i=document.querySelector(' + json.dumps(selector) + ');if(!t||t.hidden)return false;const r=t.getBoundingClientRect();'
                     'return t.textContent===i.getAttribute("data-ps-tip")&&t.textContent.length>0&&t.parentNode===document.querySelector(' + json.dumps(host) + ')&&r.width>0&&r.height>0&&r.right<=innerWidth&&r.bottom<=innerHeight')
            try: wait(lambda: js(shown), 5)
            except AssertionError: return False
            return True
        js('document.querySelector(".ac-panel [data-ac-step=region]").scrollIntoView({block:"center"});return true'); QTest.qWait(120)
        check('hovering a level icon explains it', tip_for('.ac-panel [data-ac-step=region] .ps-icon[data-ps-icon=optional]', 'body'))
        # The enlarged view chooses the region too: a real drag on the picture, measured on the picture as drawn now.
        click('#app-capture-consent')
        click('.ac-panel .ac-view-region')
        wait(lambda: js('const d=document.querySelector("#image-viewer");return !!d&&d.open&&d.querySelector(".iv-image").naturalWidth>0'))
        QTest.qWait(150)
        check('the region view opens ready to select, with the region in use and the block 3 marks', js(
            'const d=document.querySelector("#image-viewer"),b=d.querySelector(".iv-region-box");'
            'return d.querySelector("[data-iv-action=region]").getAttribute("aria-pressed")==="true"&&!d.querySelector(".iv-region-tools").hidden&&d.querySelector(".iv-stage").classList.contains("iv-region-mode")'
            '&&!b.hidden&&[b.style.left,b.style.top,b.style.width,b.style.height].join()==="0%,0%,50%,100%"&&d.querySelector(".iv-region-step .ps-order")?.textContent==="3"'
            '&&!!d.querySelector(".iv-region-step [data-ps-icon=done]")&&d.querySelector(".iv-help").hidden&&!d.querySelector(".iv-region-help").hidden'))
        check('the level icon explains itself inside the enlarged view', tip_for('#image-viewer .iv-region-step .ps-icon[data-ps-icon=optional]', '#image-viewer'))
        QTest.qWait(300); window.view.grab().save(str(out / 'region-view-tip-1440.png'))
        def drag(selector, start, end, release=True):
            QTest.mousePress(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(selector, *start))
            QTest.mouseMove(receiver, point(selector, *end), 60); QTest.qWait(60)
            if release: QTest.mouseRelease(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(selector, *end))
        def chosen(expected, revision):
            wait(lambda: capture.state['revision'] > revision and capture.state['region'] is not None)
            wait(lambda: js('return EfantasAppCapture.snapshot().revision===' + str(capture.state['revision'])))
            QTest.qWait(80)
            drawn = js('const i=document.querySelector("#image-viewer .iv-image").getBoundingClientRect(),b=document.querySelector("#image-viewer .iv-region-box"),r=b.getBoundingClientRect();'
                       'return {box:[(r.left-i.left)/i.width,(r.top-i.top)/i.height,r.width/i.width,r.height/i.height],draft:b.hasAttribute("data-iv-draft")}')
            return {'native': capture.state['region'], 'drawn': drawn, 'ok': all(abs(a - b) < .02 for a, b in zip(capture.state['region'], expected))
                    and all(abs(a - b) < .02 for a, b in zip(drawn['box'], expected)) and not drawn['draft']}
        revision = capture.state['revision']
        drag('#image-viewer .iv-image', (.3, .3), (.8, .8))
        result = chosen([.3, .3, .5, .5], revision)
        check('a drag in the enlarged view sets that region, drawn over the picture', result['ok'])
        QTest.qWait(300); window.view.grab().save(str(out / 'region-view-1440.png'))
        check('a region from the enlarged view asks for consent again', js('return !document.querySelector("#app-capture-consent").checked&&document.querySelector("[data-app-capture-action=start]").disabled&&document.querySelector(".ac-panel [data-ac-step=region]").dataset.psState==="done"'))
        # Zoomed in and scrolled: the drag still measures fractions of the whole picture and the box follows.
        QTest.keyClicks(receiver, '+'); QTest.keyClicks(receiver, '+'); QTest.qWait(120)
        js('const s=document.querySelector("#image-viewer .iv-stage");s.scrollLeft=(s.scrollWidth-s.clientWidth)/2;s.scrollTop=(s.scrollHeight-s.clientHeight)/2;return true'); QTest.qWait(120)
        revision = capture.state['revision']
        drag('#image-viewer .iv-image', (.4, .45), (.6, .65))
        result = chosen([.4, .45, .2, .2], revision)
        check('after zooming and scrolling, a drag still chooses fractions of the whole picture', result['ok'] and js('return document.querySelector("#image-viewer .iv-zoom").textContent!==""&&document.querySelector("#image-viewer [data-iv-action=fit]").getAttribute("aria-pressed")==="false"'))
        # Esc during a drag cancels only that drag; the next Esc closes the view.
        QTest.keyClicks(receiver, '0'); QTest.qWait(120)
        revision = capture.state['revision']
        drag('#image-viewer .iv-image', (.1, .1), (.9, .9), release=False)
        # The page sees the move a moment later: wait until the drag draws its own dashed rectangle.
        wait(lambda: js('const b=document.querySelector("#image-viewer .iv-region-box");return !b.hidden&&b.hasAttribute("data-iv-draft")&&Math.abs(parseFloat(b.style.left)-10)<2&&Math.abs(parseFloat(b.style.width)-80)<2'))
        release = point('#image-viewer .iv-image', .9, .9)
        QTest.keyClick(receiver, Qt.Key.Key_Escape); QTest.qWait(150)
        QTest.mouseRelease(receiver, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, release); QTest.qWait(250)
        check('Esc during a drag cancels only that drag', capture.state['revision'] == revision and js(
            'const d=document.querySelector("#image-viewer"),b=d?.querySelector(".iv-region-box");return !!d&&d.open&&!b.hidden&&!b.hasAttribute("data-iv-draft")&&Math.abs(parseFloat(b.style.left)-40)<2&&Math.abs(parseFloat(b.style.width)-20)<2'))
        QTest.keyClick(receiver, Qt.Key.Key_Escape)
        wait(lambda: js('return !document.querySelector("#image-viewer")'))
        check('the next Esc closes the view and focus returns to its button', js('return document.activeElement?.matches(".ac-panel .ac-view-region")===true'))
        js('document.querySelector(".ac-panel [data-ac-step=start]").scrollIntoView({block:"end"});return true'); QTest.qWait(120)
        window.view.grab().save(str(out / 'capture-blocks-below-1440.png'))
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
