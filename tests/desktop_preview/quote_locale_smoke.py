"""Actual Qt/WebChannel quote-consent regression with synthetic localhost data.

The generated picture, temporary profile and fake confirmation service never
contact a model/provider or use production settings. Language changes use the
native settings bridge; fresh confirmation copy arrives through real HTTP GETs.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'quote_locale_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from confirmation_ui_smoke import ConfirmationFixture
from photo_tasks_fixture import ROOT


class QuoteLocaleFixture(ConfirmationFixture):
    """Only display fields vary by language; the fixture owns every fake quote."""

    def __init__(self, jpeg):
        super().__init__(jpeg)
        self.confirmation_reads = []
        self.display_revision = 0
        fixture = self

        # PhotoFixture intentionally ignores GET headers for its historical
        # tests. This private handler forwards the real native request headers.
        def do_get(handler):
            handler.reply(*fixture.dispatch('GET', handler.path, handler.headers, b''))

        self.server.RequestHandlerClass.do_GET = do_get

    def dispatch(self, method, path, headers, raw):
        confirmation_path = f'/api/v1/runs/{self.run_id}/confirmation'
        if method == 'GET' and path == confirmation_path:
            language = 'en' if headers.get('Accept-Language', '').startswith('en') else 'ko'
            self.confirmation_reads.append({'language': language, 'run_id': self.run_id,
                                            'server_instance_id': self.server_id})
            status, response = super().dispatch(method, path, headers, raw)
            info = response['data']['confirmation']
            prefix = f'Fixture English {self.display_revision}' if language == 'en' else f"{_KO['text_001']}{self.display_revision}"
            info['summary'] = prefix + ' confirmation summary'
            for option in info['methods']:
                for key in ('title', 'what_is_sent', 'effect', 'evidence_note'):
                    if key in option:
                        option[key] = prefix + ' ' + key
                if isinstance(option.get('estimate'), dict) and 'basis' in option['estimate']:
                    option['estimate']['basis'] = prefix + ' estimate basis'
                if option.get('why_unavailable'):
                    option['why_unavailable'] = prefix + ' unavailable'
            if info.get('blocked'):
                info['blocked']['message'] = prefix + ' blocked message'
            return status, response
        status, response = super().dispatch(method, path, headers, raw)
        if method == 'POST' and path == confirmation_path and status == 202:
            # End the synthetic job immediately: there is no provider call or
            # background model operation behind this receipt.
            self.info['job']['state'] = 'succeeded'
            self.info['job']['done'] = self.info['job']['total']
            response['data']['job'] = deepcopy(self.info['job'])
        return status, response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-quote-'))
    out.mkdir(parents=True, exist_ok=True)
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n', encoding='utf-8')
    app = QApplication([])
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor('#164654'))
    source = out / 'synthetic.jpg'
    assert image.save(str(source), 'JPEG')
    fixture = QuoteLocaleFixture(source.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('quote_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks = []
    window = None

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Quote UI condition did not become ready')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code +
            '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        value = json.loads(values[0]) if values[0] else {}
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing/disabled: "+' + json.dumps(selector) + ');e.click();return true')

    def consent():
        return js('const e=document.querySelector("#photo-confirmation-consent");return e?{checked:e.checked,disabled:e.disabled}:null')

    def grant():
        check('consent can be explicitly selected while send is available', consent() == {'checked': False, 'disabled': False})
        click('#photo-confirmation-consent')
        wait(lambda: consent() == {'checked': True, 'disabled': False})

    def mutations():
        return sum(row['method'] == 'POST' for row in fixture.requests)

    def refresh():
        count = len(fixture.confirmation_reads)
        fixture.display_revision += 1
        click('[data-photo-action=confirmation-refresh]')
        wait(lambda: len(fixture.confirmation_reads) > count and not window.photo_tasks.busy)
        expected = f'Fixture English {fixture.display_revision}' if window.desktop_settings.language == 'en' else f"{_KO['text_001']}{fixture.display_revision}"
        wait(lambda: js('return document.querySelector("#photo-confirmation")?.textContent.includes(' + json.dumps(expected + ' what_is_sent') + ')'))

    def language(code):
        count = len(fixture.confirmation_reads)
        before = mutations()
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and js('return EfantasLocale.language()===' + json.dumps(code)))
        QTest.qWait(90)
        check(code + ' native language change does not send or automatically re-fetch confirmation', mutations() == before and len(fixture.confirmation_reads) == count)

    try:
        window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        window.resize(1440, 960)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready'))
        wait(lambda: window.photo_tasks.state.get('supported') is True)
        photos = window.photo_tasks
        photos.state.update(run=deepcopy(fixture.bound_run), task=deepcopy(fixture.bound_task),
            selected_run_id=fixture.run_id, supported=True, connection='ready',
            server_instance_id=fixture.server_id, error=None, confirmation=None)
        photos._emit()
        wait(lambda: photos.state.get('confirmation') is not None)
        js(('EfantasDesktop.photoTasks.setDraft("requestText",' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ');location.hash="#analysis-results";return true'))
        wait(lambda: consent() is not None)
        original_run = deepcopy(photos.state['run'])
        quote = next(m for m in fixture.info['methods'] if m['method'] == 'external_vlm')
        initial_quote = quote['quote_id']
        check('actual native confirmation GET is initially Korean', fixture.confirmation_reads[-1]['language'] == 'ko')
        check('first view needs explicit consent and makes no POST', consent() == {'checked': False, 'disabled': False} and mutations() == 0)
        grant()
        for code in ('en', 'ko', 'en'):
            language(code)
            check(code + ' keeps checked consent before fresh server copy arrives', consent() == {'checked': True, 'disabled': False})
            refresh()
            check(code + ' fresh localized method copy keeps the exact quote and consent', fixture.confirmation_reads[-1]['language'] == code and consent() == {'checked': True, 'disabled': False} and photos.state['confirmation']['methods'][-1]['quote_id'] == initial_quote)
            check(code + ' GET and language changes preserve the original run and unsent draft', photos.state['run'] == original_run and js(('return EfantasDesktop.photoTasks.snapshot().draft.requestText===' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '')) and mutations() == 0)
        window.view.grab().save(str(out / 'same-quote-english.png'))

        quote['quote_id'] = 'b' * 64
        refresh()
        check('a different quote ID clears consent and disables external send', consent() == {'checked': False, 'disabled': False} and js('return document.querySelector("[data-photo-action=confirmation-external]").disabled'))
        grant()
        quote['available'] = False
        refresh()
        check('availability loss clears consent and disables its checkbox', consent() == {'checked': False, 'disabled': True})
        quote['available'] = True
        refresh()
        check('restoring availability never restores old consent', consent() == {'checked': False, 'disabled': False})
        grant()
        fixture.info['blocked'] = {'code': 'fixture_guard_one', 'message': 'fixture initial guard', 'retryable': False}
        refresh()
        check('new blocked code clears consent and disables sending', consent() == {'checked': False, 'disabled': True})
        language('ko')
        refresh()
        check('same blocked code gets fresh Korean copy while remaining disabled', photos.state['confirmation']['blocked']['code'] == 'fixture_guard_one' and _KO['text_003'] in photos.state['confirmation']['blocked']['message'] and consent() == {'checked': False, 'disabled': True})
        fixture.info['blocked']['code'] = 'fixture_guard_two'
        refresh()
        check('different blocked code cannot restore consent', photos.state['confirmation']['blocked']['code'] == 'fixture_guard_two' and consent() == {'checked': False, 'disabled': True})
        fixture.info['blocked'] = None
        refresh()
        check('removing a block still needs fresh explicit consent', consent() == {'checked': False, 'disabled': False})
        grant()

        # Selection changes are injected as native state, as in the existing
        # confirmation smoke. Each new scope is then read over real HTTP.
        fixture.server_id = 'fixture-new-server'
        fixture.info['server_instance_id'] = fixture.server_id
        photos._epoch += 1
        photos.state.update(server_instance_id=fixture.server_id, confirmation=deepcopy(fixture.info))
        photos._emit()
        wait(lambda: fixture.confirmation_reads[-1]['server_instance_id'] == fixture.server_id)
        check('same quote on a different server requires fresh consent', consent() == {'checked': False, 'disabled': False})
        grant()
        fixture.run_id = 'fixture-new-run'
        fixture.info['run_id'] = fixture.run_id
        for target in fixture.info['targets']:
            target['crop_uri'] = f'/api/v1/runs/{fixture.run_id}/objects/{target["object_id"]}/crop.jpg'
        photos._epoch += 1
        photos.state['run'] = {**deepcopy(original_run), 'run_id': fixture.run_id}
        photos.state.update(selected_run_id=fixture.run_id, confirmation=deepcopy(fixture.info))
        photos._emit()
        wait(lambda: fixture.confirmation_reads[-1]['run_id'] == fixture.run_id)
        check('same quote on a different run requires fresh consent', consent() == {'checked': False, 'disabled': False})
        check('all quote scope changes are read-only until explicit send', mutations() == 0 and not fixture.posts)
        grant()
        click('[data-photo-action=confirmation-external]')
        wait(lambda: len(fixture.posts) == 1 and not photos.busy and not photos.confirmation_client.command)
        sent = fixture.posts[0]
        check('explicit fake send uses only the current bound quote and server', sent.get('expected_quote_id') == quote['quote_id'] and sent.get('expected_server_instance_id') == fixture.server_id and sent.get('consent') == {'external_send': True} and sent.get('method') == 'external_vlm' and bool(sent.get('command_id')) and mutations() == 1)
        QTest.qWait(150)
        check('a completed fake job is not automatically replayed', len(fixture.posts) == 1 and not photos.confirmation_client.command)
        check('no renderer console errors or blocked browser traffic', not window.page.console_errors and not window.interceptor.blocked)
        window.view.grab().save(str(out / 'explicit-fake-receipt.png'))
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        if window:
            window.view.grab().save(str(out / 'failure.png'))
            try:
                (out / 'failure-state.json').write_text(json.dumps({'state': window.photo_tasks.state, 'consent': consent()}, ensure_ascii=False, indent=2), encoding='utf-8')
            except Exception:
                pass
    finally:
        if window:
            window.exit_approved = True
            window.photo_tasks.close()
            window.close()
            QTest.qWait(100)
        fixture.close()
    report = {'passed': bool(checks) and all(row['ok'] for row in checks), 'checks': checks,
              'confirmation_reads': fixture.confirmation_reads, 'server_mutations': mutations(),
              'scope': 'Actual Qt/WebChannel and synthetic localhost HTTP/image/profile. Confirmation quote/consent only; no actual model, API, camera or production setting. A blocked checkbox cannot be checked by a user, so blocked-copy refresh is tested while disabled.',
              'output': str(out)}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'output': str(out)}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
