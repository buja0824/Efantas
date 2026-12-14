"""Real desktop shell with synthetic first-preparation responses; no downloads."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'first_setup_ui_smoke.json').read_text(encoding='utf-8'))

from qt_test_isolation import korean_profile
from copy import deepcopy
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from photo_tasks_fixture import PhotoFixture, ROOT


class SetupFixture(PhotoFixture):
    def dispatch(self, method, path, headers, body):
        if path == '/api/home':
            # Match the read-only dashboard envelope; the base photo fixture
            # omits fields that a longer shell test polls after its first render.
            self.requests.append({'method': method, 'path': path})
            return 200, {'cams': {}, 'backend': 'fixture', 'device': {}, 'search': None, 'recent_events': []}
        if path == '/api/v1/setup':
            self.requests.append({'method': method, 'path': path})
            data = deepcopy(self.responses['setup.status_fresh_install']['body']['data'])
            ocr = next(row for row in data['items'] if row['id'] == 'ocr')
            ocr.update(state='missing', how={'kind': 'command', 'command': _KO['text_001'], 'note': _KO['text_002']})
            data['items'].insert(-1, {'id': 'person_reid', 'title': _KO['text_003'],
                'required': False, 'state': 'missing', 'needed_for': _KO['text_004'],
                'note': _KO['text_005'],
                'model': {'card_id': 'omz:person-reidentification-retail-0277', 'license': 'apache-2.0',
                          'commercial_use': 'allowed', 'size_mb': 9.6, 'checked_revision': 'omz-2023.0',
                          'source': 'https://github.com/openvinotoolkit/open_model_zoo'},
                'how': {'kind': 'download', 'method': 'POST', 'path': '/api/v1/setup/prepare',
                        'body': {'item': 'person_reid', 'consent': {'download': True}}}})
            data['features']['person_relink'] = False
            return 200, self.envelope(data)
        result = super().dispatch(method, path, headers, body)
        if path == '/api/v1/capabilities' and result[0] == 200:
            result[1]['data']['setup'] = {'status': {'method': 'GET', 'path': '/api/v1/setup'}}
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    app = QApplication([])
    folder = args.out or Path(tempfile.mkdtemp(prefix='efantas-setup-ui-'))
    folder.mkdir(parents=True, exist_ok=True)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('setup_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec); spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(folder / 'profile'), api_url=fixture.origin, allow_search=True, allow_model_deploy=True)
    window.compatibility_client.close()
    window.first_setup.deploy_guard = lambda: _KO['text_006']
    window.show()
    checks = []
    def wait(predicate, seconds=15):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate(): return
            QTest.qWait(30)
        raise AssertionError('Qt preparation state timed out')
    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0] or '{}')
        if result.get('error'): raise AssertionError(result['error'])
        return result.get('value')
    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value: raise AssertionError(name)
    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready'))
        wait(lambda: window.first_setup.state['status'] == 'ready')
        check('background preparation keeps the current home page', js("return location.hash!=='#preparation'"))
        js("location.hash='preparation';return true")
        wait(lambda: js("return !!document.querySelector('.first-setup-next')"))
        check('deployment disabled while native environment check is pending', js(("return [...document.querySelectorAll('[data-first-setup=deploy]')].every(b=>b.disabled)&&document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')')))
        window.first_setup.deploy_guard = lambda: ''
        window.first_setup._emit()
        wait(lambda: js("return [...document.querySelectorAll('[data-first-setup=deploy]')].some(b=>!b.disabled)"))
        check('environment completion enables preparation without opening or sending', js("return location.hash==='#preparation'&&!document.querySelector('dialog[open]')") and not any(r.get('method') == 'POST' for r in fixture.requests))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            check(role + ' preparation navigation reachable', js("return !!document.querySelector('#navigation [data-route=preparation]:not([hidden])')"))
            check(role + ' required/optional models visible', js(("const t=document.querySelector('#main').textContent;return t.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ')')))
            check(role + ' download requires unchecked consent', js("return [...document.querySelectorAll('[data-first-setup=download]')].every(b=>b.disabled)&&[...document.querySelectorAll('[data-setup-consent]')].every(c=>!c.checked)"))
            check(role + ' optional relinking metadata and limited scope visible', js(("const t=document.querySelector('[data-key=setup-person_reid]').textContent;return t.includes('9.6 MB')&&t.includes('apache-2.0')&&t.includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
            if role in ('developer', 'researcher'):
                check(role + ' revision detail visible', js(("return document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')')))
        window.grab().save(str(folder / 'preparation.png'))
        # A queued role layout update can run after the last synchronous check.
        js("location.hash='preparation';return true")
        wait(lambda: js("return !!document.querySelector('[data-setup-consent=plate_detector]')&&!!document.querySelector('[data-key=setup-ocr] details')"))
        js("const input=document.querySelector('[data-setup-consent=plate_detector]');input.checked=true;input.dispatchEvent(new Event('change',{bubbles:true}));const detail=document.querySelector('[data-key=setup-ocr] details');detail.open=true;input.focus();return true")
        setup_reads = sum(r.get('path') == '/api/v1/setup' for r in fixture.requests)
        for language in ('en', 'ko', 'en'):
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            QTest.qWait(80)
            check(language + ' locale repaint keeps consent, open command details and keyboard focus', js("const input=document.querySelector('[data-setup-consent=plate_detector]');return input.checked&&input===document.activeElement&&document.querySelector('[data-key=setup-ocr] details').open&&!document.querySelector('[data-first-setup=download][data-item=plate_detector]').disabled"))
            check(language + ' setup heading and download labels follow the app language', js("return document.querySelector('#main h1').textContent===EfantasLocale.t('setup.heading.title')&&document.querySelector('[data-first-setup=download]').textContent===EfantasLocale.t('setup.action.download')"))
            check(language + ' existing native status message is presented in the new language without a request', js("return document.querySelector('.first-setup-status p').textContent===EfantasLocale.t('setup.native.ready')"))
            check(language + ' original command and method guidance stay intact', js(("return document.querySelector('[data-key=setup-ocr] pre').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "&&document.querySelector('[data-key=setup-how-note-ocr] p').textContent===" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '')))
        check('language changes neither reload setup nor send a model request', setup_reads == sum(r.get('path') == '/api/v1/setup' for r in fixture.requests) and not any(r.get('method') == 'POST' for r in fixture.requests))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            check('English preparation is available to ' + role, js("const t=document.querySelector('#main').textContent;return t.includes('Required')&&t.includes('Optional')&&t.includes('License')"))
        js("document.activeElement?.blur();document.querySelector('#main').scrollTop=0;return true")
        window.grab().save(str(folder / 'preparation-en.png'))
        window.resize(900, 760);QTest.qWait(120)
        check('English preparation fits a narrow desktop', js("const m=document.querySelector('#main');return m.scrollWidth<=m.clientWidth+1"))
        window.grab().save(str(folder / 'preparation-en-narrow.png'))
        js("location.hash='photo-tasks';return true")
        wait(lambda: js("return !!document.querySelector('.photo-tasks')"))
        check('preparation shortcut stays reachable without covering the input controls', js("return !!document.querySelector('#navigation [data-route=preparation]')&&!document.querySelector('#main .first-setup-summary')"))
        check('inspection sends no model mutation', not any(r.get('method') == 'POST' and '/setup/prepare' in r.get('path', '') for r in fixture.requests))
        report = {'passed': True, 'checks': checks, 'report_dir': str(folder)}
        (folder / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
    except BaseException as error:
        try:
            debug = js("return {route:location.hash,inputs:[...document.querySelectorAll('input')].map(e=>e.outerHTML),setup:EfantasDesktop.firstSetup.snapshot()} ")
            (folder / 'failure-state.json').write_text(json.dumps(debug, ensure_ascii=False, indent=2), encoding='utf-8')
            window.grab().save(str(folder / 'failure.png'))
        except Exception: pass
        (folder / 'summary.json').write_text(json.dumps({'passed': False, 'checks': checks, 'error': str(error)}, ensure_ascii=False, indent=2), encoding='utf-8')
        raise
    finally:
        window.close(); QTest.qWait(100); fixture.close()


if __name__ == '__main__': main()
