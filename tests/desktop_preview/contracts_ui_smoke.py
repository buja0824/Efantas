"""Actual Qt/WebChannel checks for clarification IDs and revision-bound facts.

Only the isolated localhost fixture accepts POST /tasks, returning canned data.
It rejects every other mutation. No provider, model, media, camera, deployment,
download or execution is used. Reports contain checks and request counts only.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'contracts_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.parse import urlsplit

from PySide6 import __version__ as qt_binding_version
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import PhotoFixture, ROOT


CLARIFICATION = 'clar_' + 'a' * 24
OPTION = 'opt_' + 'b' * 12
REQUEST = 'Synthetic ambiguous target request'
EXTRA = 'Synthetic user addition <kept as text>'


class ContractsFixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        self.interpretation_capability['clarification'] = {'version': 1, 'choices': True}
        self.input = self.data('inputs.register_path')['input']
        self.stored_task = self.data('sample.tasks.interpret_people')['task']
        self.plan = self.data('plans.ready')
        self.plan['plan']['inputs'][0]['sha256'] = self.input['sha256']
        self.run = self.data('runs.succeeded_zero')['run']
        self.run['plan_sha256'] = self.plan['plan_sha256']
        self.run['result']['evidence_ids'] = []
        self.expire_next = False
        self.fact_mode = 'positive'
        self.plan_reads = 0
        self.unexpected_mutations = 0
        fixture = self

        def get(handler):
            handler.reply(*fixture.dispatch('GET', handler.path, handler.headers, b''))

        self.server.RequestHandlerClass.do_GET = get

    @staticmethod
    def clarification(language):
        return {'question': _KO['text_001'] if language == 'ko' else 'Choose the target',
                'origin': 'server', 'reason': 'unused_role', 'clarification_id': CLARIFICATION,
                'choices': [{'option_id': OPTION,
                             'label': _KO['text_002'] if language == 'ko' else 'Count bicycles only'}],
                'options': ['Legacy original option']}

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        body = json.loads(raw) if raw else {}
        language = 'en' if headers.get('Accept-Language', '').startswith('en') else 'ko'
        custom = (method != 'GET' or path in ('/api/v1/runs', '/api/v1/runs/' + self.run_id,
                  '/api/v1/tasks/' + self.task_id, '/api/v1/plans/' + self.plan_id,
                  '/api/v1/models/sources', '/api/v1/models/extra')
                  or path.endswith(('/events', '/evidence')))
        if custom:
            self.requests.append({'method': method, 'path': path, 'body': body})
        if method != 'GET':
            if method != 'POST' or path != '/api/v1/tasks' or 'text' not in body:
                self.unexpected_mutations += 1
                return self.error('fixture_read_only', 'Only canned interpretation replies are allowed.', 403)
            if self.expire_next:
                self.expire_next = False
                return self.error('clarification_expired', 'Synthetic expired clarification.', 409)
            if 'clarification_id' not in body:
                data = self.data('sample.tasks.interpret_clarify')
                data['clarification'] = self.clarification(language)
                return 200, self.envelope(data)
            data = self.data('sample.tasks.interpret_people')
            data['task']['request'] = body['text']
            data['interpretation']['reply'] = {'text': body.get('reply', ''), 'label': 'Canonical fixture choice'}
            return 200, self.envelope(data)
        if path == '/api/v1/runs':
            return 200, self.envelope({'runs': [deepcopy(self.run)]})
        if path == '/api/v1/runs/' + self.run_id:
            return 200, self.envelope({'run': deepcopy(self.run)})
        if path == '/api/v1/tasks/' + self.task_id:
            return 200, self.envelope({'task': deepcopy(self.stored_task)})
        if path == '/api/v1/plans/' + self.plan_id:
            self.plan_reads += 1
            data = deepcopy(self.plan)
            data['plan']['quality']['scope'] = ('Synthetic English scope without an exclusion count.'
                if self.fact_mode == 'positive' else _KO['text_003'])
            if self.fact_mode != 'legacy':
                data['plan_facts'] = {'plan_id': self.plan_id,
                    'plan_revision': data['plan']['plan_revision'] + (1 if self.fact_mode == 'mismatch' else 0),
                    'excluded_references': 0 if self.fact_mode == 'zero' else 3}
            return 200, self.envelope(data)
        if path.endswith('/events'):
            return 200, self.envelope({'events': [], 'last_seq': 0})
        if path.endswith('/evidence'):
            return 200, self.envelope({'evidence': [], 'total': 0, 'next_cursor': None})
        if path == '/api/v1/models/sources':
            return 200, self.envelope({'sources': [{'source': 'hf', 'name': 'Synthetic catalog',
                                                    'search': True, 'install': True}]})
        if path == '/api/v1/models/extra':
            return 200, self.envelope({'detectors': []})
        return super().dispatch(method, target, headers, raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-contracts-'))
    out.mkdir(parents=True, exist_ok=True)
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n')
    app = QApplication([])
    fixture = ContractsFixture().start()
    spec = importlib.util.spec_from_file_location('contracts_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks, window = [], None

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Fixture condition at line ' + str(sys._getframe(1).f_lineno) + ' did not become ready')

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

    def state():
        return json.loads(window.photo_tasks.getState())

    def posts():
        return [row for row in fixture.requests if row['method'] == 'POST']

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) +
           ');if(!e||e.disabled)throw Error("Missing/disabled fixture control: " + ' +
           json.dumps(selector) + ');e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) +
           ');if(!e)throw Error("Missing fixture field");e.value=' + json.dumps(value) +
           ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def language(code):
        before = len(posts())
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and
             js('return EfantasLocale.language()===' + json.dumps(code)))
        window.photo_tasks.poll.stop()
        QTest.qWait(80)
        check(code + ' locale redraw never sends a command', len(posts()) == before)

    def selected_input():
        def received(data):
            window.photo_tasks._checked_input(data['input'])
            window.photo_tasks.state['input'] = data['input']
            window.photo_tasks._emit()
        window.photo_tasks._request('GET', '/api/v1/inputs/' + fixture.input_id, received,
                                    key='synthetic-contracts-input')
        wait(lambda: state()['input'] is not None and not window.photo_tasks.busy)

    def initial_clarification():
        js('EfantasDesktop.photoTasks.action("reset");return true')
        wait(lambda: state()['input'] is None and not window.photo_tasks.busy)
        selected_input()
        js('EfantasDesktop.photoTasks.revealSection("request");return true')
        wait(lambda: js('return !!document.querySelector("#photo-request-text")'))
        click('[data-photo-action=llm-profile][data-value=local]')
        fill('#photo-request-text', REQUEST)
        before = len(posts())
        click('[data-photo-action=submit-text]')
        wait(lambda: len(posts()) == before + 1 and state()['clarification'] is not None
             and not window.photo_tasks.busy)
        wait(lambda: js('return !!document.querySelector("[data-photo-action=clarification-option]")'))
        check('canned interpretation alone creates clarification and no plan or execution',
              state()['task'] is None and state()['plan'] is None and state()['run'] is None)

    try:
        window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        window.photo_tasks.app_capture.close()
        window.resize(1380, 900)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready')
             and state()['connection'] == 'ready' and bool(state()['runs']))
        window.prompt_flow.timer.stop()
        window.photo_tasks.poll.stop()
        js('EfantasDesktop.workspace.select("general");location.hash="#photo-tasks";return true')
        wait(lambda: js('return !!document.querySelector("#photo-input")'))
        check('real WebChannel advertises the stable-choice native slot',
              js('return typeof EfantasPlatform.photoTasks.submitClarificationChoiceWithProfile==="function"'))
        initial_clarification()
        click('[data-photo-action=clarification-option][data-value="' + OPTION + '"]')
        fill('#photo-clarification-reply', EXTRA)
        before = len(posts())
        for code in ('en', 'ko', 'en'):
            language(code)
            # Clarification has no GET endpoint. Emit the same received IDs with
            # translated display text through the real native WebChannel signal.
            window.photo_tasks.state['clarification'] = fixture.clarification(code)
            window.photo_tasks._emit()
            label = fixture.clarification(code)['choices'][0]['label']
            wait(lambda: js('return document.querySelector("[data-photo-action=clarification-option]")?.textContent===' + json.dumps(label)))
            check(code + ' translated label keeps the selected stable ID and user explanation',
                  js('const s=EfantasDesktop.photoTasks.snapshot();return s.draft.clarificationOption===' +
                     json.dumps(OPTION) + '&&s.draft.clarificationReply===' + json.dumps(EXTRA) +
                     '&&document.querySelector("[data-photo-action=clarification-option]").getAttribute("aria-pressed")==="true"'))
        check('choosing and translating an option does not submit it', len(posts()) == before)
        click('[data-photo-action=clarification-submit]')
        wait(lambda: len(posts()) == before + 1 and state()['task'] is not None and not window.photo_tasks.busy)
        body = posts()[-1]['body']
        check('actual POST binds IDs, original request, selected profile and only the typed explanation',
              body.get('clarification_id') == CLARIFICATION and body.get('option_id') == OPTION
              and body.get('reply') == EXTRA and body.get('text') == REQUEST and body.get('llm') == 'local'
              and body.get('input_id') == fixture.input_id
              and set(body) == {'text', 'input_id', 'llm', 'clarification_id', 'option_id', 'reply'})
        check('answer submission still leaves plan and execution unapproved',
              state()['plan'] is None and state()['run'] is None and state()['task_confirmed'] is False)

        initial_clarification()
        click('[data-photo-action=clarification-option][data-value="' + OPTION + '"]')
        fixture.expire_next = True
        before = len(posts())
        click('[data-photo-action=clarification-submit]')
        wait(lambda: len(posts()) == before + 1 and state().get('clarification_resubmit_required')
             and not window.photo_tasks.busy)
        check('409 expires the native clarification and exposes explicit original-request resubmit',
              state()['clarification'] is None and state()['error']['code'] == 'clarification_expired'
              and js('return !!document.querySelector("[data-photo-action=clarification-resubmit]")'))
        QTest.qWait(250)
        language('ko')
        check('expired clarification never automatically resends after idle or locale redraw',
              len(posts()) == before + 1 and not state()['pending_command'])
        click('[data-photo-action=clarification-resubmit]')
        wait(lambda: len(posts()) == before + 2 and state()['clarification'] is not None
             and not window.photo_tasks.busy)
        check('explicit resubmit sends original context without stale choice IDs or reply',
              posts()[-1]['body'] == {'text': REQUEST, 'input_id': fixture.input_id, 'llm': 'local'})

        before = len(posts())
        for mode in ('positive', 'zero', 'mismatch', 'legacy'):
            fixture.fact_mode = mode
            reads = fixture.plan_reads
            js('EfantasDesktop.photoTasks.action("select-run",' + json.dumps(fixture.run_id) + ');return true')
            wait(lambda: fixture.plan_reads > reads and state()['plan'] is not None
                 and state()['task'] is not None and state()['input'] is not None
                 and not window.photo_tasks._requests)
            window.photo_tasks.poll.stop()
            js('EfantasDesktop.photoTasks.revealSection("plan");return true')
            wait(lambda: js('return !!document.querySelector("#photo-plan")'))
            current = state()
            check(mode + ' history restoration uses native plan GET and preserves execution boundaries',
                  current['run']['run_id'] == fixture.run_id and current['run']['state'] == 'succeeded'
                  and current['error'] is None and len(posts()) == before
                  and current['plan_confirmed'] is False and current['pending_command'] is None)
            if mode == 'positive':
                check('matching plan facts restore their numeric count from the GET envelope',
                      current['plan_facts']['excluded_references'] == 3)
                for code in ('en', 'ko'):
                    language(code)
                    wait(lambda: js('return !!document.querySelector(".pt-collected-exclusion")'))
                    check(code + ' positive facts render a translated count despite English scope without that count',
                          js('const e=document.querySelector(".pt-collected-exclusion");return e.querySelector("p").textContent===EfantasLocale.t("analysis.identity.exclusion_count",{count:3})&&e.getClientRects().length>0'))
            elif mode == 'zero':
                check('explicit zero suppresses contradictory legacy prose',
                      current['plan_facts']['excluded_references'] == 0 and
                      js('return !document.querySelector(".pt-collected-exclusion")'))
            elif mode == 'mismatch':
                check('revision mismatch stays present-null and cannot revive the prose fallback',
                      'plan_facts' in current and current['plan_facts'] is None and
                      js('return !document.querySelector(".pt-collected-exclusion")'))
            else:
                check('absent plan facts alone preserve old-server prose fallback',
                      'plan_facts' not in current and
                      js('return document.querySelector(".pt-collected-exclusion p")?.textContent.includes("7")'))

        # One stage-6 path: emit synthetic native model snapshots; only the
        # displayed prose changes, while explicit UI checkboxes retain consent.
        js('location.hash="#task-models";return true')
        wait(lambda: js('return !!document.querySelector("#task-extensions-panel")'))
        wait(lambda: not window.task_extensions.busy)
        card = {'card_id': 'hf:fixture/detector', 'source': 'hf', 'revision': 'fixture-revision',
                'title': 'Synthetic detector', 'license': 'AGPL-3.0', 'commercial_use': 'conditional',
                'runnable': True, 'format': 'onnx', 'runtime': 'onnxruntime', 'weights_mb': 2,
                'why_not': _KO['text_004'], 'label_map_basis': _KO['text_005'], 'quality': _KO['text_006'],
                'license_note': _KO['text_007'], 'obligations': [_KO['text_008'], _KO['text_009']],
                'onnx': {'file': 'fixture.onnx', 'files': [{'file': 'fixture.onnx', 'mb': 2}], 'check': _KO['text_010']},
                'export_hint': {'what': _KO['text_011'], 'caution': _KO['text_012'], 'example': 'fixture export --onnx'},
                'license_notice': {'version': 'fixture-notice-v1', 'kind': 'copyleft',
                    'consent_key': 'license_notice_copyleft', 'license': 'AGPL-3.0',
                    'file_license': 'AGPL-3.0', 'text': _KO['text_013']}}
        window.task_extensions.state.update(supported=True, concept='pothole', candidates=[card])
        window.task_extensions._emit()
        wait(lambda: js('return !!document.querySelector("[data-extension-notice]")'))
        js('document.querySelector("#task-model-library").open=true;return true')
        click('[data-extension-consent]')
        click('[data-extension-notice]')
        check('explicit real DOM checkboxes record model and notice consent without a download',
              js('return document.querySelector("[data-extension-consent]").checked&&document.querySelector("[data-extension-notice]").checked')
              and len(posts()) == before)
        translated = deepcopy(card)
        translated.update(why_not='Server guidance', label_map_basis='from class names', quality='Not measured',
                          license_note='Terms guidance', obligations=['Keep notices', 'Share alike'])
        translated['onnx']['check'] = 'Check after downloading'
        translated['export_hint'].update(what='Preparation method', caution='Check before running')
        translated['license_notice']['text'] = 'Please read the model terms.'
        language('en')
        window.task_extensions.state['candidates'] = [translated]
        window.task_extensions._emit()
        wait(lambda: js('return document.querySelector(".te-notice-original")?.textContent==="Please read the model terms."'))
        check('translated stage-6 notice preserves both explicit consents and starts no model operation',
              js('return document.querySelector("[data-extension-consent]").checked&&document.querySelector("[data-extension-notice]").checked')
              and len(posts()) == before)
        check('renderer has no console errors or blocked external traffic',
              not window.page.console_errors and not window.interceptor.blocked)
        check('fixture saw only the five explicit canned task requests and no media or other mutations',
              len(posts()) == 5 and fixture.unexpected_mutations == 0 and not window.photo_tasks.app_capture.active
              and all(row['path'] == '/api/v1/tasks' for row in posts()))
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        if window:
            current = state()
            print(json.dumps({'fixture_connection': current.get('connection'),
                              'error_code': (current.get('error') or {}).get('code'),
                              'listed_runs': len(current.get('runs') or []),
                              'console_errors': len(window.page.console_errors),
                              'request_count': len(fixture.requests)}))
    finally:
        if window:
            window.exit_approved = True
            window.close()
            QTest.qWait(100)
        fixture.close()
    report = {'passed': bool(checks) and all(row['ok'] for row in checks), 'checks': checks,
              'qt_binding_version': qt_binding_version,
              'synthetic_interpretation_posts': len(posts()), 'plan_gets': fixture.plan_reads,
              'unexpected_mutations': fixture.unexpected_mutations,
              'scope': 'Actual Qt/WebChannel with temporary profile and synthetic localhost only. '
                       'Five explicit POST /tasks return canned clarification or task data; all other mutations are rejected. '
                       'No live API, provider, model, camera, execution, deployment or download.'}
    report_file = args.report or out / 'summary.json'
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks),
                      'synthetic_interpretation_posts': len(posts()), 'plan_gets': fixture.plan_reads}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
