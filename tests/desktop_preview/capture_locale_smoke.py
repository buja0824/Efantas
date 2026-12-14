"""Actual Qt/WebChannel capture-consent checks against a synthetic HTTP server.

Only fixture source descriptions are read. No camera, screen preview, session,
model, external provider, production settings, or server mutation is started.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import traceback
from urllib.parse import urlsplit

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import PhotoFixture, ROOT
from qt_test_isolation import isolate_qt_paths


class CaptureLocaleFixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        self.source_reads = []
        self.sources = self.data('sessions.sources')
        self.sources['screen'] = {'available': False, 'type': 'wayland',
                                  'reason_code': 'wayland', 'modes': ['full', 'window', 'region']}
        self.sources['camera'] = {'available': True, 'devices': [
            {'device': 0, 'path': '/dev/video0', 'name': 'Synthetic USB camera'}]}
        self.messages = {lang: json.loads((ROOT / 'deploy/pc_tools/i18n' / (lang + '.json')).read_text())['messages']
                         for lang in ('ko', 'en')}
        fixture = self

        def do_get(handler):
            handler.reply(*fixture.dispatch('GET', handler.path, handler.headers, b''))

        self.server.RequestHandlerClass.do_GET = do_get

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if path in ('/api/v1/sessions/sources', '/api/v1/sessions'):
            self.requests.append({'method': method, 'path': path})
            if method != 'GET':
                return self.error('fixture_read_only', 'This fixture never starts capture.', 403)
            if path == '/api/v1/sessions':
                return 200, self.envelope({'sessions': []})
            language = 'en' if headers.get('Accept-Language', '').startswith('en') else 'ko'
            sources = deepcopy(self.sources)
            code = sources['screen'].get('reason_code')
            if code in ('wayland', 'no_display', 'no_xcb', 'pillow_unusable'):
                sources['screen']['reason'] = self.messages[language]['session.capture.' + code].replace('{error}', 'ImportError')
            self.source_reads.append({'language': language, 'screen': deepcopy(sources['screen']), 'sources': deepcopy(sources)})
            # The server has observed a GET before Qt receives the response.
            # Deliberately separate those events so the harness cannot pass by
            # comparing the previous renderer snapshot after a fixed sleep.
            time.sleep(0.15)
            return 200, self.envelope(sources)
        status, response = super().dispatch(method, target, headers, raw)
        if path == '/api/v1/capabilities' and status == 200:
            response['data']['sessions'] = self.data('capabilities.stage5')['sessions']
            response['data']['quick_answer'] = {'available': True}
        return status, response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-capture-'))
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n')
    app = QApplication([])
    fixture = CaptureLocaleFixture().start()
    spec = importlib.util.spec_from_file_location('capture_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window, checks = None, []
    diagnostics = []

    def wait(predicate, seconds=15, reason='capture UI state'):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Capture condition did not become ready: ' + reason)

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code +
            '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0] or '{}')
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) +
           ');if(!e||e.disabled)throw Error("Missing/disabled control");e.click();return true')

    def choose(name, value):
        js('const e=[...document.querySelectorAll("[data-photo-action=session-choice]")].find(e=>{const p=JSON.parse(e.dataset.value);return p.name===' +
           json.dumps(name) + '&&p.value===' + json.dumps(value) +
           '});if(!e||e.disabled)throw Error("Missing/disabled source choice");e.click();return true')

    def consent():
        return js('const e=document.querySelector("#photo-capture-consent");return e?{checked:e.checked,disabled:e.disabled}:null')

    def grant():
        check('capture consent remains an explicit enabled checkbox', consent() == {'checked': False, 'disabled': False})
        click('#photo-capture-consent')
        wait(lambda: consent() == {'checked': True, 'disabled': False})

    def mutations():
        return sum(row['method'] == 'POST' for row in fixture.requests)

    def refresh():
        wait(lambda: 'session-sources' not in window.photo_tasks._requests,
             reason='previous source GET finished')
        wait(lambda: not window.photo_tasks.busy and js('const s=EfantasDesktop.photoTasks.snapshot().state,e=document.querySelector("[data-photo-action=session-sources]");return !s.busy&&s.connection==="ready"&&e&&!e.disabled&&e.getAttribute("aria-disabled")!=="true"'),
             reason='source refresh action ready in native and renderer')
        count = len(fixture.source_reads)
        click('[data-photo-action=session-sources]')
        wait(lambda: len(fixture.source_reads) > count, reason='new source GET')
        # Identical replies can match the previous snapshot while the new GET
        # is still in flight. Read completion is separate from native busy.
        wait(lambda: 'session-sources' not in window.photo_tasks._requests,
             reason='new source GET finished')
        received = deepcopy(fixture.source_reads[-1]['sources'])
        wait(lambda: window.photo_tasks.state.get('session_sources') == received and not window.photo_tasks.busy,
             reason='complete source response in native')
        # Compare JSON values, not Python/JS spelling (1.0 vs 1) or map order.
        wait(lambda: js('const canonical=v=>Array.isArray(v)?v.map(canonical):v&&typeof v==="object"?'
                        'Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v;'
                        'const s=EfantasDesktop.photoTasks.snapshot().state;return !s.busy&&JSON.stringify(canonical(s.session_sources))==='
                        'JSON.stringify(canonical(' + json.dumps(received, ensure_ascii=False) + '))'),
             reason='complete source response in renderer')
        # State acceptance and DOM painting are separate events; check the
        # actual checked/disabled controls as well as the accepted snapshot.
        wait(lambda: js('const p=EfantasDesktop.photoTasks.snapshot(),e=document.querySelector("[data-photo-action=session-sources]"),c=document.querySelector("#photo-capture-consent");return e&&!e.disabled&&e.getAttribute("aria-disabled")!=="true"&&c&&c.checked===p.draft.captureConsent'),
             reason='source controls painted from the received state')

    def language(code, focus_source=False):
        count, posts = len(fixture.source_reads), mutations()
        if focus_source:
            js('const e=[...document.querySelectorAll("[data-photo-action=session-choice]")].find(e=>JSON.parse(e.dataset.value).name==="sessionDevice"&&e.getAttribute("aria-pressed")==="true");if(!e)throw Error("Selected camera missing");e.focus();window.fixtureFocusedChoice=e;return true')
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and js('return EfantasLocale.language()===' + json.dumps(code)))
        QTest.qWait(100)
        check(code + ' locale switch sends no capture command or source request', mutations() == posts and len(fixture.source_reads) == count)
        if focus_source:
            check(code + ' source selection retains focus and the selected camera', js('const s=EfantasDesktop.photoTasks.snapshot();return s.draft.sessionKind==="camera"&&s.draft.sessionDevice==="0"&&document.activeElement===window.fixtureFocusedChoice&&document.activeElement.getAttribute("aria-pressed")==="true"'))

    try:
        window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        # Enumeration may occur in construction; no source is selected/opened.
        window.photo_tasks.app_capture.close()
        window.photo_tasks.app_capture.state.update(sources=[], selection=None, preview=None)
        window.resize(1440, 960)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready'))
        wait(lambda: window.photo_tasks.state.get('supported') is True)
        js('EfantasDesktop.workspace.select("researcher");location.hash="#photo-tasks";return true')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisRole==="researcher"'))
        window.photo_tasks.poll.stop()
        click('[data-photo-action=input-mode][data-value=live]')
        wait(lambda: js('return !!document.querySelector("[data-photo-disclosure=server-capture-advanced]")'))
        js('document.querySelector("[data-photo-disclosure=server-capture-advanced]").open=true;return true')
        refresh()
        check('initial Korean source list is read over the real native HTTP bridge', fixture.source_reads[-1]['language'] == 'ko' and consent() == {'checked': False, 'disabled': False})
        choose('sessionKind', 'camera')
        choose('sessionDevice', '0')
        grant()
        language('en', focus_source=True)
        check('locale redraw preserves explicit capture consent', consent() == {'checked': True, 'disabled': False})
        before_reason = fixture.source_reads[-1]['screen']['reason']
        refresh()
        check('fresh English source reason differs from Korean without revoking consent', fixture.source_reads[-1]['language'] == 'en' and fixture.source_reads[-1]['screen']['reason'] != before_reason and consent() == {'checked': True, 'disabled': False})
        check('English refresh keeps source selection and the expanded advanced panel', js('const s=EfantasDesktop.photoTasks.snapshot();return s.draft.sessionKind==="camera"&&s.draft.sessionDevice==="0"&&document.querySelector("[data-photo-disclosure=server-capture-advanced]").open'))
        window.view.grab().save(str(out / 'capture-consent-english.png'))

        for name, mutate in (
            ('unknown source field', lambda: fixture.sources.update(future_permission={'granted': False})),
            ('camera identity', lambda: fixture.sources['camera']['devices'][0].update(path='/dev/video2')),
            ('camera availability', lambda: fixture.sources['camera'].update(available=False)),
        ):
            mutate()
            refresh()
            check(name + ' change revokes consent and keeps capture stopped', consent() == {'checked': False, 'disabled': False} and not window.photo_tasks.app_capture.active and mutations() == 0)
            grant()
        fixture.sources['camera']['available'] = True
        fixture.sources['screen'] = deepcopy(fixture.data('sessions.sources')['screen'])
        refresh()
        check('a different source environment never restores old consent', consent() == {'checked': False, 'disabled': False})
        choose('sessionKind', 'screen')
        choose('screenMode', 'window')
        window_id = fixture.sources['screen']['windows'][0]['window_id']
        choose('sessionWindow', window_id)
        grant()
        language('ko')
        refresh()
        check('window ID selection and consent survive an identical screen source refresh', consent() == {'checked': True, 'disabled': False} and js('return EfantasDesktop.photoTasks.snapshot().draft.sessionWindow===' + json.dumps(window_id)))
        fixture.sources['screen']['windows'][0]['rect'][0] += 1
        refresh()
        check('window geometry change revokes consent without capturing a frame', consent() == {'checked': False, 'disabled': False} and not window.photo_tasks.app_capture.active and mutations() == 0)
        grant()
        window.photo_tasks.state['capabilities']['sessions']['preview'] = not window.photo_tasks.state['capabilities']['sessions'].get('preview', False)
        window.photo_tasks._emit()
        wait(lambda: consent() == {'checked': False, 'disabled': False})
        check('session capability change revokes consent via the real native state signal', mutations() == 0)
        check('renderer has no console errors or browser network requests', not window.page.console_errors and not window.interceptor.blocked)
        check('no capture/session/model operation or external send was started', mutations() == 0 and not window.photo_tasks.app_capture.active and not window.photo_tasks.state.get('session'))
        window.view.grab().save(str(out / 'capture-geometry-revoked-korean.png'))
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error), 'traceback': traceback.format_exc()})
        if window:
            diagnostics.append({'native_requests': list(window.photo_tasks._requests),
                'native_error': window.photo_tasks.state.get('error'),
                'renderer': js('const p=EfantasDesktop.photoTasks.snapshot();return {connection:p.state.connection,busy:p.state.busy,supported:p.state.supported,error:p.state.error,guard:EfantasPhotoTasks.photoActionBlock(p.state,p.draft,"session-sources"),buttons:[...document.querySelectorAll("[data-photo-action=session-sources]")].map(e=>({connected:e.isConnected,disabled:e.disabled,ariaDisabled:e.getAttribute("aria-disabled"),blockedMessage:e.dataset.blockedMessage,container:e.closest("#photo-tasks-view")?.dataset}))}')})
            window.view.grab().save(str(out / 'failure.png'))
    finally:
        if window:
            window.exit_approved = True
            window.photo_tasks.close()
            window.close()
            QTest.qWait(100)
        fixture.close()
    report = {'passed': bool(checks) and all(row['ok'] for row in checks), 'checks': checks,
              'source_reads': fixture.source_reads, 'server_mutations': mutations(), 'diagnostics': diagnostics,
              'scope': 'Actual Qt/WebChannel and synthetic localhost GET responses/profile. No camera or screen capture, provider, model, production settings, or server POST.',
              'output': str(out)}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'output': str(out)}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
