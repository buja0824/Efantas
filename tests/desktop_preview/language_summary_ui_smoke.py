"""Actual Qt/WebChannel language guidance and result-summary checks.

Every server response and stored record is synthetic. The isolated localhost
fixture refuses all mutations. No LLM/provider, model, camera or run is started.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'language_summary_ui_smoke.json').read_text(encoding='utf-8'))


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

RAW = 'Original <script>window.fixtureInjected=true</script> & quoted text'


class LanguageSummaryFixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        self.summary_reads = []
        self.capability_reads = []
        self.interpretation_capability['generated_text_language'] = 'request'
        self.input = self.data('inputs.register_path')['input']
        self.task = self.data('sample.tasks.interpret_people')['task']
        self.plan = self.data('plans.ready')
        self.plan['plan']['inputs'][0]['sha256'] = self.input['sha256']
        self.run = self.data('runs.succeeded_zero')['run']
        self.run['plan_sha256'] = self.plan['plan_sha256']
        self.run['result']['evidence_ids'] = []
        self.finished = False
        fixture = self

        def do_get(handler):
            handler.reply(*fixture.dispatch('GET', handler.path, handler.headers, b''))

        self.server.RequestHandlerClass.do_GET = do_get

    @staticmethod
    def language(headers):
        return 'en' if headers.get('Accept-Language', '').startswith('en') else 'ko'

    def shown_run(self, language):
        result = deepcopy(self.run)
        # Deliberately conflicting display-only numbers must never replace the
        # structured zero count or become an operational result.
        result['result']['summary'] = ('Synthetic display text: 999 objects (not the structured count). ' if language == 'en'
                                       else _KO['text_001']) + RAW
        return result

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if method != 'GET':
            self.requests.append({'method': method, 'path': path})
            return self.error('fixture_read_only', 'No commands are allowed in this fixture.', 403)
        language = self.language(headers)
        if path == '/api/v1/capabilities':
            self.capability_reads.append(language)
        if path == '/api/v1/runs' or path == '/api/v1/runs/' + self.run_id:
            self.requests.append({'method': method, 'path': path})
            self.summary_reads.append({'language': language, 'path': 'list' if path.endswith('/runs') else 'detail'})
            return 200, self.envelope({'runs': [self.shown_run(language)]} if path.endswith('/runs')
                                      else {'run': self.shown_run(language)})
        if path.endswith('/events'):
            self.requests.append({'method': method, 'path': path})
            return 200, self.envelope({'events': [], 'last_seq': 0})
        if path.endswith('/evidence'):
            self.requests.append({'method': method, 'path': path})
            return 200, self.envelope({'evidence': [], 'total': 0, 'next_cursor': None})
        return super().dispatch(method, target, headers, raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-language-summary-'))
    out.mkdir(parents=True, exist_ok=True)
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n')
    app = QApplication([])
    fixture = LanguageSummaryFixture().start()
    spec = importlib.util.spec_from_file_location('language_summary_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks, window = [], None

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Language-summary condition did not become ready')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code +
            '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        value = json.loads(values[0] or '{}')
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def mutations():
        return sum(row['method'] != 'GET' for row in fixture.requests)

    def state():
        return json.loads(window.photo_tasks.getState())

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) +
           ');if(!e||e.disabled)throw Error("Missing/disabled control");e.click();return true')

    def language(code):
        window.photo_tasks.poll.stop()
        wait(lambda: not window.photo_tasks._requests)
        reads = len(fixture.summary_reads)
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and
             js('return EfantasLocale.language()===' + json.dumps(code)))
        window.photo_tasks.poll.stop()
        QTest.qWait(100)
        check(code + ' locale redraw sends no mutations or summary regeneration request',
              mutations() == 0 and len(fixture.summary_reads) == reads)

    def refresh_capability():
        count = len(fixture.capability_reads)
        window.photo_tasks.refreshCapabilities()
        wait(lambda: len(fixture.capability_reads) > count and not window.photo_tasks.busy and
             state()['capabilities']['interpretation'].get('generated_text_language') ==
             fixture.interpretation_capability.get('generated_text_language'))
        window.photo_tasks.poll.stop()
        wait(lambda: not window.photo_tasks._requests)
        QTest.qWait(80)

    def binding():
        current = state()
        run = deepcopy(current['run'])
        run['result'].pop('summary')
        return {'server': current['server_instance_id'], 'selected': current['selected_run_id'],
                'input': current['input'], 'task': current['task'], 'plan': current['plan'],
                'run_without_display_summary': run, 'plan_confirmed': current['plan_confirmed'],
                'pending': current['pending_command']}

    def summary_text():
        return js('return document.querySelector("[data-answer-summary]")?.textContent')

    try:
        window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        window.photo_tasks.app_capture.close()
        window.resize(1380, 900)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready') and
             state()['connection'] == 'ready' and len(state()['runs']) == 1)
        window.prompt_flow.timer.stop()
        window.photo_tasks.poll.stop()
        def selected_input(data):
            item = data['input']
            window.photo_tasks._checked_input(item)
            window.photo_tasks.state['input'] = item
            window.photo_tasks._emit()
        window.photo_tasks._request('GET', '/api/v1/inputs/' + fixture.input_id, selected_input,
                                    key='synthetic-selected-input')
        wait(lambda: state()['input'] is not None and not window.photo_tasks.busy)
        js('EfantasDesktop.workspace.select("general");location.hash="#photo-tasks";return true')
        wait(lambda: js('return !!document.querySelector(".pt-generated-language")'))
        window.photo_tasks.poll.stop()
        check('request-language guidance appears once beside the interpretation profile picker',
              js('return document.querySelectorAll(".pt-generated-language").length===1&&document.querySelector(".pt-llm-picker .pt-generated-language")?.dataset.generatedTextLanguage==="request"'))
        check('Korean policy uses the app catalog without promising model compliance',
              js('return document.querySelector(".pt-generated-language > p").textContent===EfantasLocale.t("analysis.llm.generated_language.request")'))
        click('[data-photo-action=llm-profile][data-value=local]')
        request = _KO['text_002']
        js('const e=document.querySelector("#photo-request-text");e.value=' + json.dumps(request) +
           ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
        click('[data-photo-disclosure=generated-text-language] > summary')
        for code in ('en', 'ko'):
            language(code)
            check(code + ' guidance and limits redraw once while preserving the request, profile and disclosure',
                  js('return document.querySelectorAll(".pt-generated-language").length===1&&document.querySelector(".pt-generated-language > p").textContent===EfantasLocale.t("analysis.llm.generated_language.request")&&document.querySelector("[data-photo-disclosure=generated-text-language]").open&&document.querySelector("#photo-request-text").value===' + json.dumps(request) + '&&EfantasDesktop.photoTasks.snapshot().draft.llmProfile==="local"'))
        fixture.interpretation_capability['generated_text_language'] = 'source'
        refresh_capability()
        check('explicit source-language capability changes only its guidance',
              js('return document.querySelectorAll(".pt-generated-language").length===1&&document.querySelector(".pt-generated-language").dataset.generatedTextLanguage==="source"&&document.querySelector(".pt-generated-language > p").textContent===EfantasLocale.t("analysis.llm.generated_language.source")&&EfantasDesktop.photoTasks.snapshot().draft.llmProfile==="local"&&document.querySelector("#photo-request-text").value===' + json.dumps(request)))
        language('en')
        check('English source-language notice remains capability-backed',
              js('return document.querySelector(".pt-generated-language > p").textContent===EfantasLocale.t("analysis.llm.generated_language.source")'))
        fixture.interpretation_capability['generated_text_language'] = 'future-policy'
        refresh_capability()
        check('unknown language policy makes no promise and does not disable a prepared profile',
              js('return !document.querySelector(".pt-generated-language")&&EfantasDesktop.photoTasks.snapshot().draft.llmProfile==="local"&&!document.querySelector("[data-photo-action=llm-profile][data-value=local]").disabled'))
        fixture.interpretation_capability['generated_text_language'] = 'request'
        refresh_capability()
        check('capability refresh never interpreted or executed the unsent request', mutations() == 0)

        window.photo_tasks.selectRun(fixture.run_id)
        wait(lambda: state()['selected_run_id'] == fixture.run_id and state()['run'] is not None and
             state()['task'] is not None and state()['plan'] is not None and state()['input'] is not None and
             not window.photo_tasks.busy)
        js('location.hash="#analysis-results";return true')
        wait(lambda: summary_text() is not None)
        window.photo_tasks.poll.stop()
        wait(lambda: not window.photo_tasks._requests)
        expected = binding()
        check('history restores the selected synthetic record entirely through GET requests',
              mutations() == 0 and expected['selected'] == fixture.run_id and state()['error'] is None)
        check('English summary is escaped text and retains its original payload',
              summary_text() == fixture.shown_run('en')['result']['summary'] and
              js('return !document.querySelector("[data-answer-summary] script")&&typeof window.fixtureInjected==="undefined"'))
        for code in ('ko', 'en'):
            previous_summary = summary_text()
            language(code)
            check(code + ' locale-only redraw keeps the received summary and selected record',
                  summary_text() == previous_summary and binding() == expected)
            reads = len(fixture.summary_reads)
            window.photo_tasks.refresh()
            wait(lambda: len(fixture.summary_reads) > reads and not window.photo_tasks.busy and
                 summary_text() == fixture.shown_run(code)['result']['summary'])
            check(code + ' native GET refresh changes summary language without changing IDs, states, numbers or approval',
                  binding() == expected and state()['error'] is None and mutations() == 0)
            check(code + ' structured zero count remains zero instead of being parsed from summary wording',
                  [row['value'] for row in state()['run']['result']['data']['items'] if row['kind'] == 'count'] == [0]
                  and js('return document.querySelector(".pt-count strong")?.textContent==="0"'))
        check('summary payload is never executed as markup or script',
              js('return typeof window.fixtureInjected==="undefined"&&!document.querySelector("[data-answer-summary] script")'))
        check('real renderer reports no console errors or blocked external traffic',
              not window.page.console_errors and not window.interceptor.blocked)
        check('all HTTP activity remained read-only and capture never started',
              mutations() == 0 and not window.photo_tasks.app_capture.active)
        window.view.grab().save(str(out / 'synthetic-summary-english.png'))
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        if window:
            window.view.grab().save(str(out / 'failure.png'))
            (out / 'failure-state.json').write_text(json.dumps(state(), ensure_ascii=False, indent=2) + '\n')
    finally:
        if window:
            window.exit_approved = True
            window.close()
            QTest.qWait(100)
        fixture.close()
    report = {'passed': bool(checks) and all(row['ok'] for row in checks), 'checks': checks,
              'mutations': mutations(), 'summary_read_languages': [row['language'] for row in fixture.summary_reads],
              'summary_numbers': 'Display-only text intentionally says 777/999 while the structured count remains zero.',
              'scope': 'Actual Qt/WebChannel, temporary profile, pre-seeded synthetic records and read-only localhost GETs. No model/provider/camera, interpretation, plan, analysis, deployment, download or command started.'}
    report_file = args.report or out / 'summary.json'
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'mutations': report['mutations']}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
