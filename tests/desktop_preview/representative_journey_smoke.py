"""Four-role KO/EN journeys through the real Qt app and synthetic HTTP only.

Uses generated JPEGs, fresh profiles and SetupFixture (no backend import). The
real in-app file picker is driven with Qt; the rendered controls use DOM clicks,
not a physical desktop pointer. A natural-language task is canned, not an LLM
request. The current contract confirms an initial plan with the explicit Start
action; edited-plan reapproval is covered by video_tasks_ui_smoke separately.

Run in a disposable source snapshot with no user environment files mounted:
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
    timeout 240 python -B tests/desktop_preview/representative_journey_smoke.py \
      --out /tmp/efantas-journey --screenshots
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'representative_journey_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLineEdit
from shiboken6 import isValid

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


ROLES = ('beginner', 'general', 'developer', 'researcher')
REQUESTS = {
    'ko': _KO['text_001'],
    'en': 'How many people are in this photo?',
}


class Journey:
    def __init__(self, app, host, fixture, folder, language, role, source, *, writable, screenshots):
        self.app, self.fixture, self.folder = app, fixture, folder
        self.language, self.role = language, role
        self.source = source
        self.writable, self.screenshots = writable, screenshots
        self.stage = 'startup'
        self.checks, self.pickers, self.picker_errors = [], [], []
        self.pending_pickers = set()
        profile = folder / 'profile'
        profile.mkdir(parents=True)
        (profile / 'installer-language.json').write_text(
            json.dumps({'version': 1, 'language': language}) + '\n', encoding='utf-8')
        self.window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=writable)
        self.window.compatibility_client.close()
        self.window.resize(1280, 800)
        self.picker = QTimer(self.window)
        self.picker.setInterval(40)
        self.picker.timeout.connect(self._select_generated_file)
        self.picker.start()
        self.window.show()

    def _select_generated_file(self):
        for dialog in self.window.findChildren(QFileDialog):
            if not dialog.isVisible() or dialog in self.pending_pickers:
                continue
            self.pending_pickers.add(dialog)
            self.pickers.append({'embedded': not dialog.isWindow(), 'language': self.language})
            dialog.setDirectory(str(self.source.parent))

            def choose(dialog=dialog):
                if not isValid(dialog) or not dialog.isVisible():
                    return
                try:
                    dialog.selectFile(self.source.name)
                    filename = dialog.findChild(QLineEdit, 'fileNameEdit')
                    buttons = dialog.findChild(QDialogButtonBox)
                    if filename is None or buttons is None:
                        raise AssertionError('The real file picker has no filename/Open controls')
                    filename.setText(self.source.name)
                    button = buttons.button(QDialogButtonBox.StandardButton.Open)
                    if button is None or not button.isEnabled():
                        raise AssertionError('The real file picker did not enable Open')
                    button.click()
                except Exception as error:
                    self.picker_errors.append(type(error).__name__ + ': ' + str(error))
                    dialog.reject()

            QTimer.singleShot(120, choose)

    def wait(self, predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.picker_errors:
                raise AssertionError(self.picker_errors[0])
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Qt condition timed out at ' + self.stage)

    def js(self, code):
        values = []
        wrapped = ('JSON.stringify((()=>{try{return {value:(()=>{' + code
                   + '})()}}catch(e){return {error:e.message}}})())')
        self.window.page.runJavaScript(wrapped, values.append)
        self.wait(lambda: bool(values), 5)
        result = json.loads(values[0] or '{}')
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(self, name, valid, **details):
        self.checks.append({'name': name, 'ok': bool(valid), 'stage': self.stage, **details})
        if not valid:
            raise AssertionError(name)

    def state(self):
        return json.loads(self.window.photo_tasks.getState())

    def posts(self):
        return [row for row in self.fixture.requests if row['method'] == 'POST']

    def counts(self):
        return {path: self.fixture.post_count(path) for path in (
            '/api/v1/inputs', '/api/v1/tasks', '/api/v1/plans', '/api/v1/runs')}

    def click(self, selector, *, repeat=1, blocked=False):
        return self.js('const e=document.querySelector(' + json.dumps(selector) + ');'
                       'if(!e)throw Error("missing control: "+' + json.dumps(selector) + ');'
                       + ('' if blocked else 'if(e.disabled)throw Error("disabled control");')
                       + 'for(let i=0;i<' + str(repeat) + ';i++)e.click();return true')

    def field(self, selector, value):
        self.js('const e=document.querySelector(' + json.dumps(selector) + ');'
                'if(!e||e.disabled)throw Error("missing or disabled field");'
                'e.value=' + json.dumps(value) + ';'
                'e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def route(self, name, view):
        self.js('location.hash=' + json.dumps('#' + name) + ';return true')
        self.wait(lambda: self.js('return document.querySelector("#photo-tasks-view")'
                                 '?.dataset.analysisView===' + json.dumps(view)))

    def screenshot(self, name):
        if self.screenshots:
            self.window.view.grab().save(str(self.folder / (name + '.png')))

    def ready(self):
        self.wait(lambda: self.js('return !!globalThis.EfantasDesktop?.ready'
                                 '&&EfantasDesktop.photoTasks.snapshot().state.connection==="ready"'))
        self.check('installer language reaches the real renderer',
                   self.window.desktop_settings.language == self.language
                   and self.js('return EfantasLocale.language()===' + json.dumps(self.language)))
        self.js('EfantasDesktop.workspace.select(' + json.dumps(self.role) + ');return true')
        self.wait(lambda: self.js('return EfantasDesktop.workspace.snapshot().mode==='
                                 + json.dumps(self.role)
                                 + '&&document.querySelector("#workspace-switch-overlay").hidden'))
        self.check('shared analysis route is reachable in the selected role',
                   self.js('return !!document.querySelector("[data-route=photo-tasks]")?.getClientRects().length'))
        self.route('photo-tasks', 'compose')
        self.check('native write permission matches the connection',
                   self.state()['can_write'] is self.writable)

    def writable_journey(self):
        self.ready()
        self.check('opening the app and selecting a role send no mutations', not self.posts())
        self.stage = 'input'
        self.click('[data-photo-action=choose-image],[data-photo-action=choose-input]')
        self.wait(lambda: bool(self.state()['input']) and not self.state()['busy'])
        self.check('the real embedded picker uploads exactly the generated JPEG',
                   len(self.pickers) == 1 and self.pickers[0]['embedded']
                   and self.fixture.uploads == [self.source.read_bytes()])
        self.check('input registration alone creates no task plan or run',
                   self.counts() == {'/api/v1/inputs': 1, '/api/v1/tasks': 0,
                                     '/api/v1/plans': 0, '/api/v1/runs': 0})

        self.stage = 'request'
        self.js('EfantasDesktop.photoTasks.revealSection("request");return true')
        self.wait(lambda: self.js('return !!document.querySelector("#photo-request-text")'))
        self.click('[data-photo-action=llm-profile][data-value=local]')
        self.field('#photo-request-text', REQUESTS[self.language])
        before = self.counts()
        other = 'developer' if self.role != 'developer' else 'general'
        self.js('EfantasDesktop.workspace.select(' + json.dumps(other) + ');return true')
        self.wait(lambda: self.js('return EfantasDesktop.workspace.snapshot().mode==='
                                 + json.dumps(other)
                                 + '&&document.querySelector("#workspace-switch-overlay").hidden'))
        self.js('EfantasDesktop.workspace.select(' + json.dumps(self.role) + ');return true')
        self.wait(lambda: self.js('return EfantasDesktop.workspace.snapshot().mode==='
                                 + json.dumps(self.role)
                                 + '&&document.querySelector("#workspace-switch-overlay").hidden'))
        self.check('role round trip keeps the unsent request input and LLM choice',
                   self.js('const s=EfantasDesktop.photoTasks.snapshot();return s.draft.requestText==='
                           + json.dumps(REQUESTS[self.language])
                           + '&&s.draft.llmProfile==="local"&&!!s.state.input')
                   and self.counts() == before)
        self.click('[data-photo-action=submit-text]')
        self.wait(lambda: bool(self.state()['task']) and not self.state()['busy'])
        task_post = next(row for row in self.posts() if row['path'] == '/api/v1/tasks')
        self.check('only explicit interpretation sends the exact request input and profile',
                   task_post['body']['text'] == REQUESTS[self.language]
                   and task_post['body']['input_id'] == self.state()['input']['input_id']
                   and task_post['body']['llm'] == 'local'
                   and self.counts()['/api/v1/tasks'] == 1
                   and self.counts()['/api/v1/plans'] == self.counts()['/api/v1/runs'] == 0)

        self.stage = 'request confirmation'
        self.click('[data-photo-action=confirm-task]', blocked=True)
        self.wait(lambda: self.js('return !document.querySelector("#action-notice").hidden'))
        self.check('unconfirmed interpretation explains the missing step and sends no plan',
                   self.js('return document.querySelector("#action-notice-message").textContent==='
                           'EfantasLocale.t("analysis.guard.task_unconfirmed")')
                   and self.counts()['/api/v1/plans'] == self.counts()['/api/v1/runs'] == 0)
        self.click('#photo-confirm-task')
        self.click('[data-photo-action=confirm-task]')
        self.wait(lambda: bool(self.state()['plan']) and not self.state()['busy'])
        self.check('explicit request confirmation prepares one ready plan without starting it',
                   self.counts()['/api/v1/plans'] == 1 and self.counts()['/api/v1/runs'] == 0
                   and self.state()['plan']['readiness']['state'] == 'ready')
        self.js('EfantasDesktop.photoTasks.revealSection("plan");return true')
        self.check('the plan is rendered for review before the explicit start action',
                   self.js('return !!document.querySelector("#photo-plan .pt-node")'
                           '&&document.querySelectorAll("#photo-plan .pt-node").length>0'))
        self.screenshot('plan-before-start')

        self.stage = 'start and results'
        self.js('EfantasDesktop.photoTasks.revealSection("run");return true')
        self.click('[data-photo-action=start-run]', repeat=2)
        self.route('analysis-results', 'results')
        self.wait(lambda: (self.state()['run'] or {}).get('state') == 'succeeded', 25)
        self.wait(lambda: bool(self.state()['images']))
        self.wait(lambda: self.js('return !!document.querySelector(".pt-primary-evidence img")?.naturalWidth'))
        run = self.state()['run']
        self.check('two immediate start clicks create exactly one bound execution',
                   self.counts()['/api/v1/runs'] == 1
                   and next(row for row in self.posts() if row['path'] == '/api/v1/runs')['body']
                   ['expected_plan_revision'] == self.state()['plan']['plan_revision'])
        counts = [item for item in run['result']['data']['items'] if item['kind'] == 'count']
        self.check('zero is a complete succeeded result rather than a failure',
                   run['state'] == 'succeeded' and run['result']['complete'] is True
                   and bool(counts) and all(item['value'] == 0 for item in counts)
                   and self.js('return document.querySelector(".pt-count strong")?.textContent==="0"'
                               '&&!!document.querySelector("[data-answer-summary]")'))
        self.check('the displayed evidence is decoded via the real native HTTP bridge',
                   any(row['path'].startswith('/api/v1/evidence/') for row in self.fixture.requests)
                   and self.js('return document.querySelector(".pt-primary-evidence img").src.startsWith("data:image/")'))
        self.screenshot('zero-result')

        self.stage = 'history restoration'
        binding = {key: self.state()[key][key + '_id'] for key in ('input', 'task', 'plan', 'run')}
        before = self.counts()
        self.route('photo-tasks', 'compose')
        self.click('[data-photo-action=reset]')
        self.wait(lambda: self.state()['task'] is None and not self.state()['busy'])
        self.route('analysis-results', 'results')
        self.click('[data-photo-action=refresh]')
        self.wait(lambda: bool(self.state()['runs']) and not self.state()['busy'])
        self.js('const d=document.querySelector("#photo-history");if(d)d.open=true;return true')
        self.click('[data-photo-action=select-run][data-value="' + binding['run'] + '"]')
        self.wait(lambda: all(self.state()[key] is not None for key in binding)
                  and not self.state()['busy'])
        self.check('history restores the exact input task plan and run without another POST',
                   {key: self.state()[key][key + '_id'] for key in binding} == binding
                   and self.counts() == before)
        self.route('photo-tasks', 'compose')
        self.js('EfantasDesktop.photoTasks.revealSection("run");return true')
        self.click('[data-photo-action=start-run]', repeat=2, blocked=True)
        QTest.qWait(80)
        self.check('a restored run cannot execute again without fresh request review',
                   self.counts() == before and self.state()['plan_confirmed'] is False)
        self.screenshot('history-restored')
        self.common_checks()

    def readonly_journey(self):
        baseline = len(self.posts())
        self.ready()
        self.stage = 'read-only history'
        self.route('analysis-results', 'results')
        self.click('[data-photo-action=refresh]')
        self.wait(lambda: bool(self.state()['runs']) and not self.state()['busy'])
        self.js('const d=document.querySelector("#photo-history");if(d)d.open=true;return true')
        self.click('[data-photo-action=select-run][data-value="' + self.fixture.run_id + '"]')
        self.wait(lambda: bool(self.state()['task']) and bool(self.state()['plan'])
                  and bool(self.state()['run']) and not self.state()['busy'])
        for role in ROLES:
            self.stage = 'read-only ' + role
            self.js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            self.wait(lambda: self.js('return EfantasDesktop.workspace.snapshot().mode==='
                                     + json.dumps(role)
                                     + '&&document.querySelector("#workspace-switch-overlay").hidden'))
            self.route('photo-tasks', 'compose')
            self.js('EfantasDesktop.photoTasks.revealSection("run");return true')
            self.click('[data-photo-action=start-run]', blocked=True)
            self.wait(lambda: self.js('return !document.querySelector("#action-notice").hidden'))
            self.check(role + ' sees the current read-only permission and cannot start',
                       self.state()['can_write'] is False
                       and self.js('return document.querySelector("#action-notice-message").textContent==='
                                   'EfantasLocale.t("analysis.guard.permission")')
                       and len(self.posts()) == baseline)
            self.js('EfantasDesktop.photoTasks.revealSection("interpretation");return true')
            self.click('[data-photo-action=confirm-task]', blocked=True)
            # These public slots must enforce the same permission even when a
            # UI client calls them directly. No native fields are rewritten.
            self.window.photo_tasks.confirmTask()
            self.window.photo_tasks.confirmPlan()
            self.window.photo_tasks.startRun()
            QTest.qWait(40)
            self.check(role + ' UI and native guards reject plan and execution writes',
                       self.state()['can_write'] is False and len(self.posts()) == baseline
                       and self.state()['error']['code'] == 'write_unavailable')
        self.screenshot('read-only-history')
        self.common_checks()

    def common_checks(self):
        self.check('no JavaScript console errors', not self.window.page.console_errors,
                   errors=self.window.page.console_errors)
        self.check('the renderer sends no external network request', not self.window.interceptor.blocked,
                   blocked=self.window.interceptor.blocked)

    def close(self):
        self.picker.stop()
        for dialog in self.window.findChildren(QFileDialog):
            if dialog.isVisible():
                dialog.reject()
        self.window.exit_approved = True
        self.window.close()
        self.app.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--screenshots', action='store_true')
    args = parser.parse_args()
    out = (args.out or Path(tempfile.mkdtemp(prefix='efantas-journey-'))).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    previous = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(out / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(out / 'isolated-backend-home' / 'extra_detectors.json')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    source = out / 'synthetic-input.jpg'
    picture = QImage(640, 480, QImage.Format.Format_RGB32)
    picture.fill(QColor('#183848'))
    painter = QPainter(picture)
    painter.setPen(QColor('white'))
    painter.drawText(30, 240, 'SYNTHETIC UI JOURNEY / NO INFERENCE')
    painter.end()
    if not picture.save(str(source), 'JPEG'):
        raise AssertionError('Could not save the generated test image')
    spec = importlib.util.spec_from_file_location('representative_journey_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    started = time.monotonic()
    cases, requests = [], {}
    try:
        for language in REQUESTS:
            for role in ROLES:
                if time.monotonic() - started > 210:
                    raise TimeoutError('The representative journey matrix exceeded its 210-second budget')
                fixture = SetupFixture(source.read_bytes()).start()
                try:
                    scenarios = [('write', True)]
                    if role == ROLES[-1]:
                        scenarios.append(('read-only', False))
                    for scenario, writable in scenarios:
                        name = language + '-' + role + '-' + scenario
                        folder = out / name
                        folder.mkdir()
                        journey = None
                        try:
                            journey = Journey(app, host, fixture, folder, language, role, source,
                                              writable=writable, screenshots=args.screenshots)
                            if writable:
                                journey.writable_journey()
                            else:
                                journey.readonly_journey()
                        except Exception as error:
                            checks = journey.checks if journey else []
                            checks.append({'name': 'harness', 'ok': False,
                                           'stage': journey.stage if journey else 'construct',
                                           'error': type(error).__name__ + ': ' + str(error)})
                            if journey:
                                journey.screenshot('failure')
                        finally:
                            if journey:
                                result = {'name': name, 'language': language, 'role': role,
                                          'writable': writable, 'checks': journey.checks,
                                          'pickers': journey.pickers, 'post_counts': journey.counts()}
                                journey.close()
                            else:
                                result = {'name': name, 'language': language, 'role': role,
                                          'writable': writable, 'checks': checks}
                            result['passed'] = all(item['ok'] for item in result['checks'])
                            cases.append(result)
                            (folder / 'summary.json').write_text(
                                json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                            print(json.dumps({'case': name, 'passed': result['passed'],
                                              'checks': len(result['checks'])}), flush=True)
                            if not result['passed']:
                                break
                finally:
                    requests[language + '-' + role] = deepcopy(fixture.requests)
                    fixture.close()
    except Exception as error:
        cases.append({'name': 'matrix', 'passed': False, 'checks': [
            {'name': 'harness', 'ok': False, 'error': type(error).__name__ + ': ' + str(error)}]})
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    matrix = [{'language': case['language'], 'role': case['role'], 'passed': case['passed']}
              for case in cases if case.get('writable') is True]
    result = {
        'passed': len(matrix) == 8 and len(cases) == 10 and all(case['passed'] for case in cases),
        'scope': 'Real Qt app, WebChannel, embedded QFileDialog and native HTTP; synthetic localhost only. '
                 'DOM clicks, not physical pointer input. No model, provider, camera, desktop capture or real backend.',
        'initial_plan_confirmation': 'The current contract uses the explicit Start action after showing the initial plan. '
                                     'Edited-plan reapproval is verified by the separate video UI smoke.',
        'matrix': matrix, 'cases': cases,
        'checks': sum(len(case['checks']) for case in cases),
        'elapsed_seconds': round(time.monotonic() - started, 2),
        'generated_input_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
    }
    (out / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (out / 'requests.json').write_text(json.dumps(requests, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': result['passed'], 'matrix_cells': len(matrix),
                      'cases': len(cases), 'checks': result['checks'], 'out': str(out)}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
