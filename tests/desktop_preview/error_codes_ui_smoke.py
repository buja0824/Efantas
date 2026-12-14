"""Actual Qt/WebChannel preview-error and auxiliary-code presentation checks.

Native error/source snapshots and read-only HTTP responses are synthetic. No
prompt is submitted; no provider, camera, model, deployment or real server runs.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'error_codes_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import PhotoFixture, ROOT


class ErrorCodeFixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        self.aux_reads = []
        fixture = self

        def do_get(handler):
            handler.reply(*fixture.dispatch('GET', handler.path, handler.headers, b''))

        self.server.RequestHandlerClass.do_GET = do_get

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if method != 'GET':
            self.requests.append({'method': method, 'path': path})
            return self.error('fixture_read_only', 'This fixture never submits a command.', 403)
        if path == '/api/home':
            self.requests.append({'method': method, 'path': path})
            return 200, {'cams': {}, 'recent_events': [], 'search': None, 'backend': 'fixture', 'device': {}}
        if path in ('/api/search/aux', '/api/search/policy'):
            self.requests.append({'method': method, 'path': path})
            if path.endswith('/policy'):
                return 200, {'active': False, 'query_id': None, 'policy': None, 'keys': {},
                             'default': {'priority': [], 'object_class_order': []}}
            language = 'en' if headers.get('Accept-Language', '').startswith('en') else 'ko'
            self.aux_reads.append(language)
            error = ('FileNotFoundError: ' if language == 'en' else _KO['text_001']) + '/private-do-not-store/candidate.json'
            return 200, {'configured': True, 'enabled': True, 'compound': True, 'runner_mode': 'auto',
                'query_id': 'fixture-query', 'generation': 0, 'search_status': 'stopped', 'at': 'fixture-time',
                'attached': None, 'candidate': {'configured': True, 'ok': False,
                    'error_code': 'candidate_invalid', 'error': error}}
        return super().dispatch(method, target, headers, raw)


def synthetic_plan():
    return {'request': 'Synthetic target request', 'revision': 'fixture-revision', 'source': 'fixture://selected-video',
        'selection': {'context': 'Synthetic context', 'label': 'Synthetic target'}, 'models': [], 'steps': [],
        'llm': {'query_compile': 'fixture-local', 'report': 'fixture-local'},
        'llm_profiles': {'fixture-local': {'available': True, 'model': 'fixture-model'}},
        'preview': {'preview_token': 'fixture-preview-token', 'interpretation': {
            'summary': 'Synthetic interpretation', 'groups': [], 'coverage_warnings': []}, 'blockers': [], 'questions': []}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-error-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n')
    app = QApplication([])
    fixture = ErrorCodeFixture().start()
    spec = importlib.util.spec_from_file_location('error_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window, checks = None, []
    raw_message = 'Synthetic original error <script>window.fixtureInjected=true</script> & literal details'
    request = _KO['text_002']
    plan = synthetic_plan()

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Error-code condition did not become ready')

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

    def mutations():
        return sum(row['method'] == 'POST' for row in fixture.requests)

    def language(code):
        before = mutations()
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and js('return EfantasLocale.language()===' + json.dumps(code)))
        QTest.qWait(90)
        check(code + ' language change sends no command', mutations() == before == 0)

    def publish(phase, **extra):
        window.prompt_flow.state = {'phase': phase, 'title': 'Synthetic state', 'message': 'Synthetic app fallback',
            'plan': deepcopy(plan), 'history': [], 'request': request, **extra}
        window.prompt_flow.publish()
        wait(lambda: js('return EfantasDesktop.flow.snapshot().phase===' + json.dumps(phase)))
        QTest.qWait(60)

    def auxiliary_candidate():
        return js('return EfantasDesktop.operations.snapshot().aux.value?.candidate')

    try:
        window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        window.photo_tasks.app_capture.close()
        window.resize(1440, 960)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready&&EfantasDesktop.provider.snapshot().connected'))
        window.prompt_flow.timer.stop()
        window.photo_tasks.poll.stop()
        js('EfantasDesktop.workspace.select("researcher");location.hash="#progress";return true')
        wait(lambda: js('return !!document.querySelector("#prompt-request")'))
        window.source_client.selection = {'label': 'Synthetic selected video', 'source': plan['source'], 'kind': 'server', 'usable': True}
        window.source_client.refresh()
        js('const e=document.querySelector("#prompt-request");e.value=' + json.dumps(request) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
        publish('review')
        wait(lambda: js('return !!document.querySelector("#prompt-accept-interpretation")'))
        js('const e=document.querySelector("[data-prompt-llm=query_compile]");e.value="fixture-local";e.dispatchEvent(new Event("change",{bubbles:true}));return true')
        if js('return !!document.querySelector("#prompt-discover")'):
            click('#prompt-discover')
        click('#prompt-accept-interpretation')
        check('synthetic review requires an explicit interpretation checkbox and performs no POST', js('return document.querySelector("#prompt-accept-interpretation").checked') and mutations() == 0)
        error = {'http_status': 502, 'code': 'llm_unreachable', 'code_present': True, 'message': raw_message}
        publish('error', preview_error=error, preview_message_key='prompt.native.preview_llm_unreachable', llm_connection_error=True)
        wait(lambda: js('return !!document.querySelector("#prompt-server-error")'))
        check('real native signal preserves the complete typed preview error', js('return EfantasDesktop.flow.snapshot().preview_error') == error)
        check('Korean primary error uses the app message key', js('return document.querySelector(".prompt-now p").textContent===EfantasLocale.t("prompt.native.preview_llm_unreachable")'))
        click('#prompt-server-error > summary')
        check('original error is escaped text with its HTTP status and stable code', js('const e=document.querySelector("#prompt-server-error");return e.open&&e.querySelector("pre").textContent===' + json.dumps(raw_message) + '&&e.textContent.includes("502")&&e.textContent.includes("llm_unreachable")&&!e.querySelector("script")&&typeof window.fixtureInjected==="undefined"'))
        check('LLM failure provides the existing settings navigation action', js('return !!document.querySelector("[data-guide-go=llm]")&&typeof EfantasPlatform.assistantApi.openSettings==="function"'))
        for code in ('en', 'ko'):
            language(code)
            check(code + ' error notice and source details redraw without rewriting the native packet', js('return document.querySelector(".prompt-now p").textContent===EfantasLocale.t("prompt.native.preview_llm_unreachable")&&document.querySelector("#prompt-server-error").open&&document.querySelector("#prompt-server-error summary").textContent===EfantasLocale.t("prompt.preview.server_details")&&document.querySelector("#prompt-server-error pre").textContent===' + json.dumps(raw_message)) and js('return EfantasDesktop.flow.snapshot().preview_error') == error)
            check(code + ' keeps the unsent request, selected video, LLM choice and discovery opt-out', js('return document.querySelector("#prompt-request").value===' + json.dumps(request) + '&&document.querySelector(".prompt-video strong").textContent==="Synthetic selected video"&&document.querySelector("[data-prompt-llm=query_compile]").value==="fixture-local"&&(!document.querySelector("#prompt-discover")||!document.querySelector("#prompt-discover").checked)'))
        window.view.grab().save(str(out / 'preview-error-original-korean.png'))
        publish('review')
        check('the same preview identity retains prior explicit interpretation consent', js('return document.querySelector("#prompt-accept-interpretation").checked'))
        publish('error', preview_error={**error, 'code': 'future_error'}, preview_message_key='prompt.native.preview_failed')
        check('generic typed failure cannot inherit the special LLM settings guidance', js('return document.querySelector(".prompt-now p").textContent===EfantasLocale.t("prompt.native.preview_failed")&&!document.querySelector("[data-guide-go=llm]")'))

        js('location.hash="#operations";return true')
        wait(lambda: auxiliary_candidate() is not None)
        before = auxiliary_candidate()
        check('real auxiliary GET uses candidate_invalid despite conflicting exception words', before['appReasonKey'] == 'device_operations.check_the_candidate_file_format_or_contents' and before['errorCode'] == 'candidate_invalid' and before['ok'] is False)
        check('private exception paths do not enter the actual renderer state or UI', js('return !JSON.stringify(EfantasDesktop.operations.snapshot()).includes("private-do-not-store")&&!document.querySelector("[data-key=operation-aux]").textContent.includes("private-do-not-store")'))
        language('en')
        reads = len(fixture.aux_reads)
        click('[data-action=refresh]')
        # The fixture sees the English read before the page applies the answer, so also wait for the reworded candidate.
        wait(lambda: len(fixture.aux_reads) > reads and fixture.aux_reads[-1] == 'en' and (auxiliary_candidate() or {}).get('reason') not in (None, before['reason']))
        # The server words the reason in the language of the read; the code, reason key and approval stay the same.
        after = auxiliary_candidate()
        unworded = lambda value: {k: v for k, v in value.items() if k != 'reason'}
        check('fresh English auxiliary exception keeps the same code reason and approval status', unworded(after) == unworded(before) and after['reason'] == 'Check the candidate file format or contents.' and js('return document.querySelector("[data-key=operation-aux]").textContent.includes("Check the candidate file format or contents.")&&!document.querySelector("[data-key=operation-aux]").textContent.includes("Candidate file not found.")'))
        check('rendered failures never submitted analysis, deployment, external-send or retry commands', mutations() == 0 and not window.photo_tasks.app_capture.active)
        check('actual renderer has no script injection, console errors or browser network traffic', js('return typeof window.fixtureInjected==="undefined"') and not window.page.console_errors and not window.interceptor.blocked)
        window.view.grab().save(str(out / 'auxiliary-coded-error-english.png'))
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        if window:
            window.view.grab().save(str(out / 'failure.png'))
    finally:
        if window:
            window.exit_approved = True
            window.close()
            QTest.qWait(100)
        fixture.close()
    report = {'passed': bool(checks) and all(row['ok'] for row in checks), 'checks': checks,
        'server_mutations': mutations(), 'auxiliary_read_languages': fixture.aux_reads,
        'scope': 'Whole Qt desktop app with actual native WebChannel snapshots and synthetic localhost auxiliary GETs. Presentation/selection/consent preservation only; no actual preview POST, provider, inference, camera or deployment.',
        'output': str(out)}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'output': str(out)}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
