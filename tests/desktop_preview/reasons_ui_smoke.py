"""Actual Qt DOM and native GET checks for stage-10 result reason rereads.

All records are synthetic. The isolated localhost fixture rejects every mutation;
no provider, model, capture, camera, server analysis or real media is used.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'reasons_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.parse import urlsplit

from PySide6 import __version__ as qt_version
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import PhotoFixture, ROOT


RAW = ' — <script>window.reasonInjected=true</script> & "literal server detail"'
UNKNOWN = 'needs_confirmation: synthetic unknown prose must not start confirmation' + RAW


class ReasonsFixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        self.reason_reads = []
        self.equal_reason = None
        self.historical = False
        self.input = self.data('inputs.register_path')['input']
        self.task = self.data('tasks.identity_photo')['task']
        self.plan = self.data('plans.identity_photo')
        self.plan['plan']['inputs'][0]['sha256'] = self.input['sha256']
        self.run = self.data('runs.identity_photo')['run']
        self.run['plan_sha256'] = self.plan['plan_sha256']
        self.run['result']['summary'] = 'Synthetic identity result; no actual identification was run.'
        self.run['result']['evidence_ids'] = []
        values = [('match', 'true', 'unverified_identity', 0.82),
                  ('no match', 'false', 'synthetic_unknown_reason', 0.21),
                  ('unsure', 'unknown', 'identity_unsure', 0.35)]
        kept = []
        for item in self.run['result']['data']['items']:
            oid = item.get('object_ref', {}).get('object_id')
            if oid and oid not in ('person_1', 'person_2', 'person_3'):
                continue
            if item['kind'] == 'attribute':
                value, truth, code, score = values[int(oid[-1]) - 1]
                item.update(value=value, truth=truth, reason_code=code, score=score, reason='Synthetic stored reason')
            elif item['kind'] == 'predicate':
                item['value'] = values[int(oid[-1]) - 1][1]
                item.update(reason_code='identity_unsure', reason='Synthetic stored predicate reason')
                for condition in item['condition_results']:
                    condition['value'] = item['value']
                    condition.update(reason_code='identity_unsure', reason='Synthetic nested stored reason')
            elif item['kind'] == 'count':
                item.update(value=1, complete=True, evidence_ids=[])
            kept.append(item)
        self.run['result']['data']['items'] = kept
        fixture = self

        def get(handler):
            handler.reply(*fixture.dispatch('GET', handler.path, handler.headers, b''))

        self.server.RequestHandlerClass.do_GET = get

    def shown_run(self, language):
        run = deepcopy(self.run)
        for item in run['result']['data']['items']:
            if 'reason_code' in item:
                if item['reason_code'] == 'synthetic_unknown_reason':
                    item['reason'] = UNKNOWN
                elif item['reason_code'] == 'unverified_identity' and self.equal_reason is not None:
                    item['reason'] = self.equal_reason
                else:
                    item['reason'] = (_KO['text_001'] if self.historical or language == 'ko' else 'Synthetic English reason') + RAW
            for condition in item.get('condition_results', []):
                condition['reason'] = (_KO['text_002'] if language == 'ko' else 'Synthetic English condition reason') + RAW
        return run

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if method != 'GET':
            self.requests.append({'method': method, 'path': path})
            return self.error('fixture_read_only', 'No command is permitted by this synthetic fixture.', 403)
        language = 'en' if headers.get('Accept-Language', '').startswith('en') else 'ko'
        if path == '/api/v1/runs' or path == '/api/v1/runs/' + self.run_id:
            self.requests.append({'method': method, 'path': path})
            self.reason_reads.append({'language': language, 'path': path})
            return 200, self.envelope({'runs': [self.shown_run(language)]} if path.endswith('/runs')
                                      else {'run': self.shown_run(language)})
        if path == '/api/v1/tasks/' + self.task_id:
            self.requests.append({'method': method, 'path': path})
            return 200, self.envelope({'task': deepcopy(self.task)})
        if path == '/api/v1/plans/' + self.plan_id:
            self.requests.append({'method': method, 'path': path})
            return 200, self.envelope(deepcopy(self.plan))
        if path.endswith('/events'):
            self.requests.append({'method': method, 'path': path})
            return 200, self.envelope({'events': [], 'last_seq': 0})
        if path.endswith('/evidence'):
            self.requests.append({'method': method, 'path': path})
            return 200, self.envelope({'evidence': [], 'total': 0, 'next_cursor': None})
        return super().dispatch(method, target, headers, raw)


def without_reason(run):
    result = deepcopy(run)
    for item in result['result']['data']['items']:
        item.pop('reason', None)
        for condition in item.get('condition_results', []):
            condition.pop('reason', None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-reasons-'))
    out.mkdir(parents=True, exist_ok=True)
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n')
    app = QApplication([])
    fixture = ReasonsFixture().start()
    stored = deepcopy(fixture.run)
    spec = importlib.util.spec_from_file_location('reasons_host', ROOT / 'deploy/desktop_preview/launch.py')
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

    def mutations():
        return sum(row['method'] != 'GET' for row in fixture.requests)

    def settle():
        window.photo_tasks.poll.stop()
        wait(lambda: not window.photo_tasks.busy and not window.photo_tasks._requests)
        QTest.qWait(70)

    def language(code):
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and js('return EfantasLocale.language()===' + json.dumps(code)))
        settle()

    def refresh():
        reads = len(fixture.reason_reads)
        window.photo_tasks.refresh()
        wait(lambda: len(fixture.reason_reads) > reads)
        settle()
        wait(lambda: state()['run'] == fixture.shown_run(window.desktop_settings.language))

    def binding():
        current = state()
        return {'server': current['server_instance_id'], 'selected': current['selected_run_id'],
                'input': current['input'], 'task': current['task'], 'plan': current['plan'],
                'run': without_reason(current['run']), 'task_confirmed': current['task_confirmed'],
                'plan_confirmed': current['plan_confirmed'], 'pending': current['pending_command'],
                'confirmation': current['confirmation'], 'quick_quote': current['quick_quote'],
                'evidence': current['evidence'], 'images': current['images']}

    def known_detail_ok(expected):
        result = js('const c=document.querySelector(".pt-attribute[data-object-ref*=person_1]");'
                  'const d=c?.querySelector("details[data-photo-disclosure=reason-unverified_identity]");'
                  'const raw=d?.querySelector("dd[data-preserve-text]");'
                  'const summary=c?.querySelector(":scope > .pt-reason")?.cloneNode(true);summary?.querySelector("code")?.remove();'
                  'return {card:!!c,detail:!!d,open:d?.open,raw:raw?.textContent,rects:raw?.getClientRects().length,'
                  'visible:raw?.checkVisibility?.(),script:!!raw?.querySelector("script"),summary:summary?.textContent.trim(),'
                  'expectedSummary:EfantasLocale.t("analysis.reason.unverified_identity")}')
        ok = (result.get('card') and result.get('detail') and result.get('open') is False
              and result.get('raw') == expected and result.get('visible') is False and not result.get('script')
              and result.get('summary') == result.get('expectedSummary'))
        if not ok:
            (out / 'detail-diagnostic.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        return ok

    try:
        window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        window.photo_tasks.app_capture.close()
        window.resize(1380, 900)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready')
             and state()['connection'] == 'ready' and len(state()['runs']) == 1)
        window.prompt_flow.timer.stop()
        settle()
        window.photo_tasks.selectRun(fixture.run_id)
        wait(lambda: state()['selected_run_id'] == fixture.run_id and state()['task'] is not None
             and state()['plan'] is not None and state()['input'] is not None)
        js('EfantasDesktop.workspace.select("general");location.hash="#analysis-results";return true')
        wait(lambda: js('return document.querySelectorAll(".pt-attribute").length===3'))
        settle()
        expected = binding()
        check('synthetic history restores through native GET without commands', state()['error'] is None and mutations() == 0)
        for code in ('ko', 'en'):
            language(code)
            fixture.equal_reason = js('return EfantasLocale.t("analysis.reason.unverified_identity")')
            refresh()
            check(code + ' identical server text remains exact and folded in real DOM', known_detail_ok(fixture.equal_reason))
            fixture.equal_reason = None
            refresh()
            detail = next(item['reason'] for item in fixture.shown_run(code)['result']['data']['items']
                          if item.get('reason_code') == 'unverified_identity')
            check(code + ' different server text remains escaped and folded in real DOM', known_detail_ok(detail))
            for role in ('beginner', 'general', 'developer', 'researcher'):
                js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
                wait(lambda: js('return document.querySelectorAll(".pt-attribute").length===3'))
                check(code + ' ' + role + ' keeps original reason detail folded', known_detail_ok(detail))
            js('EfantasDesktop.workspace.select("general");return true')
            check(code + ' identity attribute and all three comparison values use app labels',
                  js('const cards=[...document.querySelectorAll(".pt-attribute[data-photo-attribute=identity]")];'
                     'const values=["match","no match","unsure"];return cards.length===3&&cards.every((c,i)=>'
                     'c.querySelector("h5").textContent===EfantasLocale.t("analysis.attribute.identity")&&'
                     '[...c.querySelectorAll("dd")].some(d=>d.textContent===EfantasLocale.t("analysis.identity.value."+values[i])))'))
            check(code + ' unknown reason is visible original text and creates no confirmation action',
                  js('const c=document.querySelector(".pt-attribute[data-object-ref*=person_2]");'
                     'return c.querySelector(":scope > .pt-reason").firstChild.textContent===' + json.dumps(UNKNOWN) +
                     '&&!document.querySelector("#photo-confirmation")&&!EfantasPhotoTasks.needsConfirmation(EfantasDesktop.photoTasks.snapshot().state)'))
            check(code + ' reading reasons preserves structured data and the selected run', binding() == expected)

        before_draft = js('return EfantasDesktop.photoTasks.snapshot().draft')
        for index in range(10):
            code = 'ko' if index % 2 == 0 else 'en'
            before = deepcopy(state()['run'])
            language(code)
            check(str(index + 1) + ' locale-only redraw keeps the last received reasons', state()['run'] == before)
            refresh()
            check(str(index + 1) + ' native language reread preserves IDs, truth, scores, approval and evidence',
                  binding() == expected and js('return EfantasDesktop.photoTasks.snapshot().draft') == before_draft and mutations() == 0)
        fixture.historical = True
        language('en')
        refresh()
        detail = next(item['reason'] for item in fixture.shown_run('en')['result']['data']['items']
                      if item.get('reason_code') == 'unverified_identity')
        check('historical Korean detail remains exact and folded on an English screen', known_detail_ok(detail))
        check('stored synthetic run was never mutated by language presentation', fixture.run == stored)
        check('escaped reason payload never executes and there is no external traffic or capture',
              js('return typeof window.reasonInjected==="undefined"&&!document.querySelector(".pt-attribute script")')
              and not window.page.console_errors and not window.interceptor.blocked and not window.photo_tasks.app_capture.active)
        check('all fixture HTTP traffic remains GET only', mutations() == 0)
        window.view.grab().save(str(out / 'synthetic-reasons-english.png'))
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        if window:
            window.view.grab().save(str(out / 'failure.png'))
            (out / 'failure-state.json').write_text(json.dumps(state(), ensure_ascii=False, indent=2) + '\n')
            (out / 'failure-ui.html').write_text(js('return document.getElementById("photo-tasks-view")?.outerHTML') or '')
    finally:
        if window:
            window.exit_approved = True
            window.close()
            QTest.qWait(100)
        fixture.close()
    report = {'passed': bool(checks) and all(row['ok'] for row in checks), 'checks': checks,
              'mutations': mutations(), 'reason_read_languages': [row['language'] for row in fixture.reason_reads],
              'native_get_count': sum(row['method'] == 'GET' for row in fixture.requests),
              'reason_get_count': len(fixture.reason_reads),
              'roles_checked': ['beginner', 'general', 'developer', 'researcher'],
              'locale_rereads': 10,
              'qt_version': qt_version, 'scope': 'Actual Qt DOM/WebChannel; synthetic read-only localhost GET fixture and temporary profile. Consent/quote preservation with nonempty records is separately tested by reasons.test.cjs.'}
    report_file = args.report or out / 'summary.json'
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'mutations': report['mutations']}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
