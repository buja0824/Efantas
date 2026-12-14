"""Real Qt preparation detours in Korean and English, using synthetic HTTP only.

No backend service, model, camera, provider, personal input or registry is used.
The ordinary photo smoke covers the embedded file picker separately.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'preparation_flow_smoke.json').read_text(encoding='utf-8'))

from copy import deepcopy
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


class PreparationFlowFixture(SetupFixture):
    def __init__(self, picture):
        super().__init__(picture)
        self.prepared = False
        self.plan_sequence = 0

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        status, response = super().dispatch(method, target, headers, raw)
        if path == '/api/v1/setup' and status == 200:
            detector = next(row for row in response['data']['items'] if row['id'] == 'detector')
            detector['state'] = 'ready' if self.prepared else 'missing'
            response['data']['next'] = next((row['id'] for row in response['data']['items']
                                           if row['required'] and row['state'] != 'ready'), None)
            response['data']['features']['count_and_find'] = self.prepared
        if path == '/api/v1/plans' and method == 'POST' and status == 201:
            self.plan_sequence += 1
            self.plan_id = 'fixture-detour-plan-' + str(self.plan_sequence)
            plan = response['data']['plan']
            plan['plan_id'] = self.plan_id
            if not self.prepared:
                readiness = deepcopy(self.responses['plans.needs_setup_detector_not_deployed']['body']['data']['readiness'])
                readiness['reasons'][0]['message'] = 'SYNTHETIC detector not prepared; this is not a real model.'
                plan['readiness'] = readiness
                response['data']['readiness'] = deepcopy(readiness)
            response['data']['plan_sha256'] = hashlib.sha256(json.dumps(plan, ensure_ascii=False).encode()).hexdigest()
            self.plan = deepcopy(response['data'])
        return status, response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    folder = args.out or Path(tempfile.mkdtemp(prefix='efantas-preparation-flow-ui-'))
    folder.mkdir(parents=True, exist_ok=True)
    original_environment = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(folder / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(folder / 'isolated-backend-home' / 'extra_detectors.json')
    app = QApplication([])
    image = QImage(640, 640, QImage.Format.Format_RGB32)
    image.fill(QColor('#234567'))
    picture = folder / 'synthetic-input.jpg'
    assert image.save(str(picture), 'JPEG')
    spec = importlib.util.spec_from_file_location('flow_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks = []
    request_records = {}

    for language in ('ko', 'en'):
        fixture = PreparationFlowFixture(picture.read_bytes()).start()
        window = host.PreviewWindow(korean_profile(folder / ('profile-' + language)), api_url=fixture.origin,
                                    allow_search=True, allow_model_deploy=True)
        window.compatibility_client.close()
        window.first_setup.deploy_guard = lambda: 'Synthetic deployment is deliberately unavailable'
        window.resize(1280, 720)
        window.show()

        def wait(predicate, seconds=12):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if predicate():
                    return
                QTest.qWait(35)
            raise AssertionError('Preparation flow UI condition did not become ready')

        def js(source):
            values = []
            window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
            wait(lambda: bool(values), 5)
            value = json.loads(values[0] or '{}')
            if value.get('error'):
                raise AssertionError(value['error'])
            return value.get('value')

        def check(name, value, *, fatal=True):
            checks.append({'language': language, 'name': name, 'ok': bool(value)})
            if not value and fatal:
                raise AssertionError(language + ': ' + name)

        def click(selector):
            js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing or disabled action");e.click();return true')

        def state():
            return json.loads(window.photo_tasks.getState())

        def counts():
            return {path: fixture.post_count(path) for path in ('/api/v1/tasks', '/api/v1/plans', '/api/v1/runs')}

        def field(selector, value):
            js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

        try:
            wait(lambda: js('return !!globalThis.EfantasDesktop?.ready'))
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            js('EfantasDesktop.workspace.select("general");location.hash="#photo-tasks";return true')
            wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView==="compose"'))
            wait(lambda: state()['can_write'] and not state()['busy'])
            window.photo_tasks._upload_input(str(picture))
            wait(lambda: bool(state()['input']) and not state()['busy'])
            request = _KO['text_001'] if language == 'ko' else 'How many people are in this photo?'
            field('#photo-request-text', request)
            click('[data-photo-action="submit-text"]')
            wait(lambda: bool(state()['task']) and not state()['busy'])
            click('#photo-confirm-task')
            click('[data-photo-action="confirm-task"]')
            wait(lambda: bool(state()['plan']) and not state()['busy'])
            check('missing detector produces a blocked plan', state()['plan']['readiness']['state'] == 'needs_setup')
            check('blocked plan cannot start analysis', js('const e=document.querySelector("[data-photo-action=start-run]");return e&&(e.disabled||e.getAttribute("aria-disabled")==="true")'))
            binding = {key: deepcopy(state()[key]) for key in ('input', 'request_text', 'task', 'plan')}
            writes = counts()
            check('only input request and explicit plan have been sent', writes == {'/api/v1/tasks': 1, '/api/v1/plans': 1, '/api/v1/runs': 0})
            js('const e=[...document.querySelectorAll("[data-photo-action=open-preparation]")].find(e=>{try{return JSON.parse(e.dataset.value).route==="preparation"}catch(_){return false}});if(!e||e.disabled)throw Error("missing preparation detour action");e.click();return true')
            wait(lambda: js('return location.hash==="#preparation"&&!!document.querySelector("[data-photo-action=return-analysis],[data-analysis-preparation=return]")'))
            check('preparation detour displays a return action', js('return !!document.querySelector("[data-photo-action=return-analysis],[data-analysis-preparation=return]")?.getClientRects().length'))
            check('return banner and action use the selected language', js('const e=document.querySelector(".pt-preparation-return");return e?.querySelector("strong").textContent===EfantasLocale.t("analysis.prepare.continue")&&e.querySelector("button").textContent===EfantasLocale.t("analysis.prepare.back")'))
            check('detour keeps the exact input request task and plan', all(state()[key] == value for key, value in binding.items()))
            check('detour does not interpret replan deploy or run automatically', counts() == writes and not any(row.get('method') == 'POST' and row.get('path', '').startswith('/api/device/') for row in fixture.requests))
            check('preparation download consent stays unchecked', js('return [...document.querySelectorAll("[data-setup-consent]")].every(e=>!e.checked)'))
            window.view.grab().save(str(folder / ('preparation-detour-' + language + '.png')))
            wait(lambda: window.first_setup.state['status'] == 'ready' and not window.first_setup._loading)
            check('required detector remains highlighted after the preparation response', js('return document.querySelector("[data-key=setup-detector]")?.classList.contains("analysis-preparation-highlight")'), fatal=False)
            check('current-request requirement is marked beside the target setting', js('return !!document.querySelector("[data-key=setup-detector] [data-required-for-request=true]")'), fatal=False)
            fixture.prepared = True
            window.first_setup.refresh()
            wait(lambda: any(row['id'] == 'detector' and row['state'] == 'ready' for row in window.first_setup.state['items']))
            check('read-only setup refresh sends no task plan or run', counts() == writes)
            click('[data-photo-action="return-analysis"],[data-analysis-preparation="return"]')
            wait(lambda: js('return location.hash==="#photo-tasks"&&document.querySelector("#photo-tasks-view")?.dataset.analysisView==="compose"'))
            check('return preserves the request instead of restarting it', state()['input'] == binding['input'] and state()['task'] == binding['task'] and js('return EfantasDesktop.photoTasks.snapshot().draft.requestText===' + json.dumps(request)))
            check('return does not reuse stale blocked readiness', state()['plan'] == binding['plan'] and js('const e=document.querySelector("[data-photo-action=start-run]");return e&&(e.disabled||e.getAttribute("aria-disabled")==="true")') and counts() == writes)
            window.view.grab().save(str(folder / ('analysis-return-' + language + '.png')))
            js('EfantasDesktop.photoTasks.revealSection("interpretation");return true')
            wait(lambda: js('return !!document.querySelector("#photo-confirm-task")'))
            if not js('return document.querySelector("#photo-confirm-task").checked'):
                click('#photo-confirm-task')
            click('[data-photo-action="confirm-task"]')
            wait(lambda: bool(state()['plan']) and state()['plan']['plan_id'] != binding['plan']['plan_id'] and not state()['busy'])
            check('explicit replan obtains ready state and a new plan identifier', state()['plan']['readiness']['state'] == 'ready' and counts() == {'/api/v1/tasks': 1, '/api/v1/plans': 2, '/api/v1/runs': 0})
            if js('return document.querySelector("[data-photo-action=confirm-plan]")!==null'):
                click('[data-photo-action="confirm-plan"]')
            click('[data-photo-action="start-run"]')
            wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', 20)
            check('only explicit execution creates a run', counts() == {'/api/v1/tasks': 1, '/api/v1/plans': 2, '/api/v1/runs': 1})
            check('zero result is complete success after the preparation detour', state()['run']['result']['complete'] is True and state()['run']['result']['data']['items'][0]['value'] == 0)
            check('renderer has no JavaScript errors', not window.page.console_errors)
            check('renderer makes no external network request', not window.interceptor.blocked)
        except BaseException as error:
            checks.append({'language': language, 'name': 'harness', 'ok': False, 'error': str(error),
                           'setup_status': window.first_setup.state['status'],
                           'setup_message': window.first_setup.state['message']})
            window.view.grab().save(str(folder / ('failure-' + language + '.png')))
        finally:
            request_records[language] = deepcopy(fixture.requests)
            window.exit_approved = True
            window.close()
            app.processEvents()
            fixture.close()
    for key, previous in original_environment.items():
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous
    result = {'ok': all(row['ok'] for row in checks), 'checks': checks,
              'scope': 'Synthetic HTTP and real Qt app only; no backend, models, camera or external API.'}
    (folder / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    (folder / 'requests.json').write_text(json.dumps(request_records, ensure_ascii=False, indent=2))
    print(json.dumps({'ok': result['ok'], 'checks': len(checks), 'out': str(folder)}))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
