"""KO/EN guided re-selection in real Qt, using generated input and pure HTTP only.

Seeds one discovery row to avoid scanning unrelated ports; the rendered device
button still calls the real connectDevice and loopback health probe. No backend,
credentials, actual LLM, camera, model, installer or external API is used.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'workspace_reuse_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


class ReuseFixture(SetupFixture):
    def dispatch(self, method, path, headers, body):
        if path == '/api/health':
            self.requests.append({'method': method, 'path': path})
            return 200, {'ok': True, 'service': 'efantas-ops-web', 'mode': 'edge', 'device': {'host': 'local'}}
        return super().dispatch(method, path, headers, body)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    folder = args.out or Path(tempfile.mkdtemp(prefix='efantas-workspace-reuse-ui-'))
    folder.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(640, 640, QImage.Format.Format_RGB32)
    image.fill(QColor('#245065'))
    picture = folder / 'synthetic-workspace-input.jpg'
    assert image.save(str(picture), 'JPEG')
    spec = importlib.util.spec_from_file_location('reuse_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks, records = [], {}

    for language in ('ko', 'en'):
        profile_dir = folder / ('profile-' + language)
        profile_dir.mkdir(parents=True, exist_ok=True)
        (profile_dir / 'installer-language.json').write_text(json.dumps({'version': 1, 'language': language}))
        fixture = ReuseFixture(picture.read_bytes()).start()
        controller = host.WorkspaceController(app, profile_dir)
        profile = {'name': 'Synthetic local connection', 'method': 'local', 'origin': fixture.origin,
                   'device': 'desktop', 'work_target': 'local', 'usage': 'run', 'wording': 'simple'}
        permissions = dict.fromkeys(('allow_registration', 'allow_configuration', 'allow_model_deploy',
                                     'allow_search', 'allow_stop', 'allow_feedback'), True)
        window = controller.open({'api_url': fixture.origin, 'connection_profile': profile, **permissions})
        window.compatibility_client.close()
        window.resize(1280, 800)
        stage = 'startup'

        def wait(predicate, seconds=12):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if predicate():
                    return
                QTest.qWait(30)
            raise AssertionError('Workspace reuse UI timed out: ' + stage)

        def js(source):
            values = []
            window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source +
                                     '})()}}catch(e){return {error:e.message}}})())', values.append)
            wait(lambda: bool(values), 5)
            value = json.loads(values[0] or '{}')
            if value.get('error'):
                raise AssertionError(value['error'])
            return value.get('value')

        def check(name, value):
            checks.append({'language': language, 'name': name, 'ok': bool(value)})
            if not value:
                raise AssertionError(name)

        def click(selector):
            js('const e=document.querySelector(' + json.dumps(selector) + ');'
               'if(!e||e.disabled)throw Error("missing or disabled control");e.click();return true')

        def state():
            return json.loads(window.photo_tasks.getState())

        def posts():
            return deepcopy([row for row in fixture.requests if row['method'] == 'POST'])

        def request_stage():
            # Hash navigation is asynchronous; reveal only after the compose
            # view has mounted, otherwise the preceding view can consume it.
            js('location.hash="#photo-tasks";return true')
            wait(lambda: js('return location.hash==="#photo-tasks"&&document.querySelector("#photo-tasks-view")?.dataset.analysisView==="compose"'))
            js('EfantasDesktop.photoTasks.revealSection("request");return true')
            wait(lambda: js('return !!document.querySelector("#photo-request-text")'))

        try:
            wait(lambda: js('return !!globalThis.EfantasDesktop?.ready'))
            wait(lambda: window.connection_client.state == 'ready' and not window.connection_blocker())
            stage = 'upload-input'
            js('location.hash="#photo-tasks";return true')
            wait(lambda: state()['can_write'] and not state()['busy'])
            window.photo_tasks._upload_input(str(picture))
            wait(lambda: bool(state()['input']) and not state()['busy'])
            request = _KO['text_001'] if language == 'ko' else 'How many people are in this photo?'
            js('const e=document.querySelector("#photo-request-text");e.value=' + json.dumps(request) +
               ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
            stage = 'initial-local-interpretation'
            click('[data-photo-action="llm-profile"][data-value="local"]')
            click('[data-photo-action="submit-text"]')
            wait(lambda: bool(state()['task']) and not state()['busy'])
            stage = 'create-initial-plan'
            click('#photo-confirm-task')
            click('[data-photo-action="confirm-task"]')
            wait(lambda: bool(state()['plan']) and not state()['busy'])
            stage = 'select-download-consent'
            js('location.hash="#preparation";return true')
            wait(lambda: js('return !!document.querySelector("[data-setup-consent=plate_detector]")'))
            click('[data-setup-consent="plate_detector"]')
            stage = 'return-to-edit-unsent-request'
            request_stage()
            draft_request = request + (_KO['text_002'] if language == 'ko' else ' Please check again.')
            js('const e=document.querySelector("#photo-request-text");e.value=' + json.dumps(draft_request) +
               ';e.dispatchEvent(new Event("input",{bubbles:true}));globalThis.__reusePhoto=EfantasDesktop.photoTasks;return true')
            before_native = {key: deepcopy(state()[key]) for key in ('input', 'task', 'plan', 'task_confirmed', 'plan_confirmed')}
            before_draft = js('return EfantasDesktop.photoTasks.snapshot().draft')
            before_objects = (window.page, window.profile, window.api_client, window.photo_tasks, window.source_client)
            before_permissions, before_posts = dict(window.connection_permissions), posts()
            health_before = sum(row['path'] == '/api/health' for row in fixture.requests)
            setup = window.setup_client
            setup.target, setup.phase = 'local', 'ready'
            setup.rows = [{'id': fixture.origin, 'profile': profile, 'title': 'Synthetic local connection',
                           'name': 'Synthetic local connection', 'address': fixture.origin, 'previous': True}]
            setup.refresh()
            stage = 'open-device-reselection'
            js('location.hash="#connections";return true')
            wait(lambda: js('return !!document.querySelector("[data-setup-change]")'))
            click('[data-setup-change]')
            wait(lambda: js('return !!document.querySelector("[data-setup-connect]")') and not window.connection_blocker())
            stage = 'guided-health-recheck'
            click('[data-setup-connect]')
            wait(lambda: not controller.changing and sum(row['path'] == '/api/health' for row in fixture.requests) > health_before and setup.phase == 'ready')
            check('guided health recheck keeps the exact window and native clients', controller.window is window and
                  all(a is b for a, b in zip(before_objects, (window.page, window.profile, window.api_client, window.photo_tasks, window.source_client))))
            check('same renderer object and exact unsent draft survive', js('return globalThis.__reusePhoto===EfantasDesktop.photoTasks') and js('return EfantasDesktop.photoTasks.snapshot().draft') == before_draft)
            check('input task approved plan and permissions survive', all(state()[key] == value for key, value in before_native.items()) and window.connection_permissions == before_permissions)
            check('reselection sends no extra POST', posts() == before_posts)
            stage = 'verify-preserved-download-consent'
            js('location.hash="#preparation";return true')
            wait(lambda: js('return !!document.querySelector("[data-setup-consent=plate_detector]")'))
            check('model download consent remains checked without a download', js('return document.querySelector("[data-setup-consent=plate_detector]").checked'))
            stage = 'return-to-preserved-request'
            request_stage()
            check('request and local LLM choice remain visible in the selected language', js('return document.querySelector("#photo-request-text").value===' + json.dumps(draft_request) + '&&EfantasLocale.language()===' + json.dumps(language) + '&&EfantasDesktop.photoTasks.snapshot().draft.llmProfile==="local"'))
            window.view.grab().save(str(folder / ('reuse-' + language + '.png')))
            stage = 'explicit-interpretation-continuation'
            click('[data-photo-action="submit-text"]')
            wait(lambda: state()['task'] and state()['task']['task_id'] != before_native['task']['task_id'] and not state()['busy'])
            added = posts()[len(before_posts):]
            check('explicit continuation sends exactly one local interpretation and no plan or run', len(added) == 1 and added[0]['path'] == '/api/v1/tasks' and added[0]['body'].get('llm') == 'local' and added[0]['body'].get('text') == draft_request)
            check('no renderer errors or external renderer requests', not window.page.console_errors and not window.interceptor.blocked)
        except BaseException as error:
            diagnostics = {'console_errors': list(window.page.console_errors), 'same_window': controller.window is window,
                'health_reads': sum(row['path'] == '/api/health' for row in fixture.requests)}
            try:
                diagnostics.update(connection=window.connection_client.state, setup_phase=window.setup_client.phase,
                    photo_busy=state()['busy'], first_setup_busy=window.first_setup.busy,
                    blocked=bool(window.connection_blocker()))
            except RuntimeError:
                diagnostics['native_unavailable'] = True
            try:
                diagnostics['renderer'] = js('return {ready:!!globalThis.EfantasDesktop?.ready,route:location.hash,view:document.querySelector("#photo-tasks-view")?.dataset.analysisView||null,heading:document.querySelector("#main h1")?.textContent,main_text:document.querySelector("#main")?.textContent.slice(0,600),request:!!document.querySelector("#photo-request-text"),consent:!!document.querySelector("[data-setup-consent=plate_detector]"),change:!!document.querySelector("[data-setup-change]"),connect:!!document.querySelector("[data-setup-connect]")}')
            except BaseException:
                diagnostics['renderer'] = {'unavailable': True}
            checks.append({'language': language, 'name': 'harness', 'stage': stage,
                           'ok': False, 'error': str(error), 'diagnostics': diagnostics})
        finally:
            records[language] = deepcopy(fixture.requests)
            if controller.window:
                controller.window.exit_approved = True
                controller.window.close()
                controller.window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
            fixture.close()
    result = {'ok': all(row['ok'] for row in checks), 'checks': checks,
              'scope': 'Real Qt and synthetic HTTP; seeded discovery row, actual connectDevice health recheck, no actual model.'}
    (folder / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    (folder / 'requests.json').write_text(json.dumps(records, ensure_ascii=False, indent=2))
    print(json.dumps({'ok': result['ok'], 'checks': len(checks), 'out': str(folder)}))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
