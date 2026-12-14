"""Native WebChannel ONNX registration journeys against synthetic HTTP only.

Uses the real desktop window, renderer and native bridge. No model, backend,
personal image, external provider, production token or command is executed.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'task_onnx_ui_smoke.json').read_text(encoding='utf-8'))

from qt_test_isolation import korean_profile
from copy import deepcopy
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from task_extensions_ui_smoke import ExtensionsFixture
from photo_tasks_fixture import ROOT


NOTICE = {
    'version': 'future-version', 'kind': 'unclear',
    'consent_key': 'fixture_notice_unclear', 'license': 'unknown',
    'file_license': None,
    'target': {'hf_id': 'fixture/onnx-pothole', 'revision': 'fixture-revision', 'file': 'large.onnx'},
    'text': _KO['text_001'],
    'future_metadata': {'language': 'ko', 'text_digest': 'synthetic-digest'},
}
CARD = {
    'card_id': 'hf:fixture/onnx-pothole', 'source': 'hf',
    'title': 'Synthetic two-file ONNX', 'format': 'onnx',
    'runnable': True, 'installed': False, 'runtime': 'onnxruntime',
    'license': 'unknown', 'commercial_use': 'unknown', 'labels': [],
    'license_notice_after_download': True,
    'url': 'https://huggingface.co/fixture/onnx-pothole',
    'onnx': {'file': None, 'files': [
        {'file': 'small.onnx', 'mb': 1.}, {'file': 'large.onnx', 'mb': 2.},
    ]},
}
EXPORT_CARD = {
    'card_id': 'hf:fixture/pt-model', 'source': 'hf',
    'title': 'Synthetic PT export-only candidate', 'format': 'pt',
    'runnable': False, 'installed': False,
    'export_hint': {
        'what': _KO['text_002'],
        'caution': _KO['text_003'],
        'example': _KO['text_004'],
    },
}


class ONNXFixture(ExtensionsFixture):
    def __init__(self, jpeg, face_jpeg, token_path, *, bound_notices=True):
        super().__init__(jpeg, face_jpeg, token_path)
        self.bound_notices = bound_notices
        self.model_posts = []
        self.server_posts = []
        self.async_command_kinds = ('model.install',)
        self.commands = {}
        self.command_reads = []
        self.forced_error = None

    def data(self, name):
        value = super().data(name)
        if name == 'capabilities' and self.bound_notices:
            # Keep this fixture's photo vocabulary and synthetic IDs. Only the
            # model-library contract comes from the recorded current server.
            value['model_library'] = deepcopy(self.responses['capabilities.current']['body']['data']['model_library'])
        return value

    def accepts_notice(self, value):
        if not self.bound_notices:
            return value is True  # Explicit historical server fixture only.
        rows = value if isinstance(value, list) else [value]
        return any(isinstance(row, dict) and row == bound_notice_ack() for row in rows)

    @staticmethod
    def norm_concept(value):
        value = re.sub(r'\s+', ' ', str(value or '').strip().lower())
        return value[:-1] if len(value) > 3 and value.endswith('s') and not value.endswith('ss') else value

    def model_result(self, body):
        """Pure synthetic result, ordered like the actual unknown-license ONNX flow.

        File choice comes first. Class inspection can fail before the license
        notice is known; post-download notice confirmation follows inspection.
        No server Service or model registry is imported or touched.
        """
        if self.forced_error:
            return int(self.forced_error['status']), {'error': deepcopy(self.forced_error)}
        if 'path' not in body:
            if body.get('file') != 'large.onnx':
                return 400, {'error': {'code': 'file_required', 'message': 'Choose a file explicitly',
                                      'status': 400, 'details': {'files': deepcopy(CARD['onnx']['files'])}}}
            if body.get('labels') != ['crack', 'pothole']:
                return 400, {'error': {'code': 'labels_required', 'message': 'Class names needed in model output order',
                                      'status': 400, 'details': {'class_count_candidates': [2, 3], 'output_shape': [1, 7, 8400]}}}
            if not self.accepts_notice(body.get('consent', {}).get(NOTICE['consent_key'])):
                return 400, {'error': {'code': 'consent_required', 'message': NOTICE['text'], 'status': 400,
                                      'details': {'consent_key': NOTICE['consent_key'], 'notice': deepcopy(NOTICE),
                                                  'labels': ['crack', 'pothole']}}}
            detector = {**deepcopy(CARD), 'file': 'large.onnx'}
            names = ['crack', 'pothole']
        else:
            detector = {**deepcopy(CARD), 'card_id': 'file:0123456789abcdef', 'source': 'file',
                        'name': 'server-detector.onnx', 'file': 'server-detector.onnx', 'license': 'apache-2.0'}
            # This server-only synthetic model has embedded, permissively licensed
            # names. It needs no post-download notice or external label list.
            names = ['crack', 'red pothole']
        concept = self.norm_concept(body.get('concept'))
        mapping = body.get('label_map') or {name: self.norm_concept(name) for name in names}
        mapping = {key: self.norm_concept(value) for key, value in mapping.items()}
        if concept not in mapping.values() or any(key not in names for key in mapping):
            return 400, {'error': {'code': 'bad_label_map', 'message': 'Map an actual model label to the requested target',
                                  'status': 400, 'details': {'labels': names}}}
        detector.update(classes=sorted(set(mapping.values())), labels=names, label_map=mapping, score_min=.25,
                        sha256='0' * 64, installed=True, quality=_KO['text_005'],
                        replaced={'classes_removed': ['gadget']})
        return 201, {'detector': deepcopy(detector)}

    def register_result(self, result):
        detector = result.get('detector')
        if detector:
            self.detectors = [c for c in self.detectors if c['card_id'] != detector['card_id']] + [deepcopy(detector)]

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if path.startswith('/api/v1/commands/') and method == 'GET':
            command_id = path.rsplit('/', 1)[-1]
            self.command_reads.append({'command_id': command_id, 'language': headers.get('Accept-Language')})
            record = self.commands.get(command_id)
            if record is None:
                return self.error('command_not_found', 'Synthetic command was not received', 404)
            # At least one actual GET observes started before the terminal record.
            # This covers the timer/polling bridge, not just a synchronous receipt.
            record['reads'] += 1
            if record['reads'] == 1:
                command = record['started']
            else:
                command = record['terminal']
                if command['state'] == 'succeeded':
                    self.register_result(command['receipt'])
            return 200, self.envelope({'command': deepcopy(command)})
        if path == '/api/v1/models/search':
            self.ext_requests.append({'method': method, 'path': path, 'body': {}, 'token': headers.get('X-Efantas-Token')})
            return 200, self.envelope({'concept': 'pothole', 'source': 'hf', 'candidates': [deepcopy(CARD), deepcopy(EXPORT_CARD)]})
        if path == '/api/v1/models/extra' and method == 'POST':
            body = json.loads(raw)
            self.ext_requests.append({'method': method, 'path': path, 'body': deepcopy(body), 'token': headers.get('X-Efantas-Token')})
            if body.get('expected_server_instance_id') != self.server_id:
                status, envelope = self.error('server_instance_mismatch', 'Synthetic server binding failure', 409)
                envelope['error']['details'] = {'server_instance_id': self.server_id}
                return status, envelope
            if 'path' in body:
                self.server_posts.append(deepcopy(body))
            else:
                self.model_posts.append(deepcopy(body))
            result_status, result = self.model_result(body)
            if body.get('async') is not True:
                if 'error' in result:
                    status, envelope = self.error(result['error']['code'], result['error']['message'], result_status)
                    envelope['error'].update(result['error'])
                    return status, envelope
                self.register_result(result)
                return result_status, self.envelope(result)
            command_id = body['command_id']
            started = {'command_id': command_id, 'kind': 'model.install', 'server_instance_id': self.server_id,
                       'state': 'started', 'at': '2026-10-13T00:00:00Z', 'finished_at': None}
            terminal = {**started, 'finished_at': '2026-10-13T00:00:01Z'}
            if 'error' in result:
                terminal.update(state='failed', error=deepcopy(result['error']))
            else:
                terminal.update(state='succeeded', receipt=deepcopy(result))
            self.commands[command_id] = {'started': started, 'terminal': terminal, 'reads': 0}
            return 202, self.envelope({'command': deepcopy(started), 'accepted': True})
        return super().dispatch(method, target, headers, raw)


def bound_notice_ack():
    """Independent Python oracle for the exact raw notice the renderer displays."""
    return {'version': NOTICE['version'], 'target': deepcopy(NOTICE['target']),
            'text_sha256': hashlib.sha256(NOTICE['text'].encode('utf-8')).hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    parser.add_argument('--legacy-notices', action='store_true', help='Exercise a pre-bound-ack server explicitly')
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-onnx-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    # Defence in depth: even an incidental future backend import must never use
    # the user's default extra-model registry during this synthetic journey.
    original_registry_environment = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(out / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(out / 'isolated-backend-home' / 'extra_detectors.json')
    app = QApplication([])
    picture = QImage(640, 640, QImage.Format.Format_RGB32)
    picture.fill(QColor('#123456'))
    image_path = out / 'synthetic-input.jpg'
    assert picture.save(str(image_path), 'JPEG')
    token_path = out / 'synthetic-admin.token'
    token_path.write_text('fixture_admin_token_for_tests_0123456789')
    token_path.chmod(0o600)
    fixture = ONNXFixture(image_path.read_bytes(), image_path.read_bytes(), token_path,
                          bound_notices=not args.legacy_notices).start()
    expected_ack = bound_notice_ack() if fixture.bound_notices else True
    spec = importlib.util.spec_from_file_location('onnx_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.show()
    checks = []

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('UI condition did not become ready')

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        answer = json.loads(values[0])
        if answer.get('error'):
            raise AssertionError(answer['error'])
        return answer.get('value')

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing or disabled control");e.click();return true')

    def field(selector, value, event='input'):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.' + ('checked' if isinstance(value, bool) else 'value') + '=' + json.dumps(value) + ';e.dispatchEvent(new Event(' + json.dumps(event) + ',{bubbles:true}));return true')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def state():
        return json.loads(window.task_extensions.getState())

    def settled():
        return not state()['busy'] and not window.photo_tasks.busy

    def consent():
        field('[data-extension-consent="' + CARD['card_id'] + '"]', True, 'change')

    def submit():
        consent()
        click('[data-extension-action="install-model"]')
        wait(settled)

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        click('[data-route="photo-tasks"]')
        wait(lambda: state()['supported'] and settled())
        # Seed a synthetic input through the real native upload transport. The
        # input file picker is covered by photo/capture smoke, outside this test.
        window.photo_tasks._upload_input(str(image_path))
        wait(lambda: window.photo_tasks.state.get('input') is not None and settled())
        input_id = window.photo_tasks.state['input']['input_id']
        field('#photo-request-text', _KO['text_006'])
        initial_draft = js('return EfantasDesktop.photoTasks.snapshot().draft.requestText')
        click('[data-route="task-models"]')
        wait(lambda: js('return document.querySelector("#task-extensions-panel")?.dataset.extensionView==="models"'))
        check('opening model library does not register or start analysis', not fixture.model_posts and not fixture.server_posts and fixture.post_count('/api/v1/runs') == 0)
        js('document.querySelector("#task-model-library").open=true;return true')
        field('[data-extension-field="concept"]', 'pothole')
        click('[data-extension-action="search-models"]')
        wait(lambda: len(state()['candidates']) == 2 and settled())
        check('search renders both ONNX and export-only candidates', js('return document.querySelectorAll("[data-model-card]").length===2'))
        check('registration starts blocked without download consent', js('return document.querySelector("[data-extension-action=install-model]").disabled'))
        js('const e=[...document.querySelectorAll("[data-extension-action=onnx-file]")].find(e=>JSON.parse(e.dataset.value)[1]==="large.onnx");e.click();return true')
        check('choosing one of multiple ONNX files marks exact choice', js('return [...document.querySelectorAll("[data-extension-action=onnx-file]")].some(e=>e.getAttribute("aria-pressed")==="true"&&e.textContent.includes("large.onnx"))'))
        submit()
        check('missing class names keep actual count and shape', state()['error']['details'] == {'class_count_candidates': [2, 3], 'output_shape': [1, 7, 8400]})
        first_command = fixture.commands[fixture.model_posts[0]['command_id']]['terminal']
        check('advertised async failure is polled with actual status 400', fixture.model_posts[0]['async'] is True and first_command['state'] == 'failed' and first_command['error']['status'] == 400 and fixture.commands[first_command['command_id']]['reads'] >= 2)
        check('class error tells user the actual candidate counts', js(('return document.querySelector("#task-model-library").textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')')))
        field('[data-extension-labels="' + CARD['card_id'] + '"]', 'crack\npothole')
        field('[data-extension-map="' + CARD['card_id'] + '"]', '{"crack":"crack","pothole":"pothole"}')
        selector = '[data-extension-labels="' + CARD['card_id'] + '"]'
        js('const e=document.querySelector(' + json.dumps(selector) + ');e.closest("details").open=true;e.focus();e.setSelectionRange(2,4);return true')
        window.task_extensions.refresh()
        wait(settled)
        check('periodic state keeps class editor open focused and draft intact', js('const e=document.querySelector(' + json.dumps(selector) + ');return e.closest("details").open&&e===document.activeElement&&e.value==="crack\\npothole"&&e.selectionStart===2&&e.selectionEnd===4'))
        js('document.querySelector(' + json.dumps(selector) + ').closest("details").open=false;return true')
        window.task_extensions.refresh()
        wait(settled)
        check('periodic state respects manually folded class error details', js('return !document.querySelector(' + json.dumps(selector) + ').closest("details").open'))
        js('const e=document.querySelector(' + json.dumps(selector) + ');e.closest("details").open=true;e.closest("details").scrollIntoView({block:"start"});return true')
        window.resize(850, 760)
        QTest.qWait(150)
        check('narrow notice and class editor stay inside viewport', js('return document.documentElement.scrollWidth<=document.documentElement.clientWidth'))
        window.view.grab().save(str(out / 'classes-narrow.png'))
        submit()
        check('server notice follows class inspection and stays unchanged through native bridge', state()['error']['details']['notice'] == NOTICE and state()['error']['details']['labels'] == ['crack', 'pothole'])
        check('renderer preserves original notice punctuation and newlines', js('return document.querySelector(".te-notice-original").textContent===' + json.dumps(NOTICE['text']) + ''))
        check('notice requires a fresh explicit checkbox', js('const e=document.querySelector("[data-extension-notice]");return !e.checked&&document.querySelector("[data-extension-action=install-model]").disabled'))
        post_count = len(fixture.model_posts)
        window.task_extensions.refresh()
        wait(settled)
        QTest.qWait(200)
        check('refresh never retries registration automatically', len(fixture.model_posts) == post_count)
        window.view.grab().save(str(out / 'notice-required.png'))
        field('[data-extension-notice]', True, 'change')
        submit()
        check('manual consent retry has a new command and no guessed score', len(fixture.model_posts) == 3 and fixture.model_posts[1]['command_id'] != fixture.model_posts[2]['command_id'] and fixture.model_posts[2]['consent'][NOTICE['consent_key']] == expected_ack and 'score_min' not in fixture.model_posts[2])
        check('registration sends selected file names mapping and exact notice acknowledgment', fixture.model_posts[-1]['file'] == 'large.onnx' and fixture.model_posts[-1]['labels'] == ['crack', 'pothole'] and fixture.model_posts[-1]['label_map'] == {'crack': 'crack', 'pothole': 'pothole'} and fixture.model_posts[-1]['consent'][NOTICE['consent_key']] == expected_ack)
        check('successful registration renders ONNX file record and removed classes', state()['error'] is None and state()['detectors'][0]['runtime'] == 'onnxruntime' and 'gadget' in state()['message'])
        js('const e=[...document.querySelectorAll("#task-extensions-panel a")].find(e=>e.getAttribute("href")==="#photo-tasks");e.click();return true')
        wait(lambda: js('return !!document.querySelector("#photo-request-text")'))
        check('return to analysis preserves input and user request draft', window.photo_tasks.state['input']['input_id'] == input_id and js('return EfantasDesktop.photoTasks.snapshot().draft.requestText') == initial_draft)
        click('[data-route="task-models"]')
        wait(lambda: js('return document.querySelector("#task-extensions-panel")?.dataset.extensionView==="models"'))
        js('document.querySelector("#task-model-library").open=true;document.querySelector("#task-server-model").open=true;return true')
        field('[data-extension-field="serverPath"]', '/srv/models/server-detector.onnx')
        field('[data-extension-field="serverConcept"]', 'red  potholes')
        field('[data-extension-field="serverConsent"]', True, 'change')
        uploads_before = len(fixture.uploads)
        click('[data-extension-action="register-server-model"]')
        wait(lambda: len(fixture.server_posts) == 1 and settled())
        payload = fixture.server_posts[0]
        check('server registration sends server path without upload or download', payload['path'] == '/srv/models/server-detector.onnx' and 'download' not in payload['consent'] and 'register' not in payload['consent'] and 'card_id' not in payload and len(fixture.uploads) == uploads_before)
        check('server file id is retained without replacing HF card', {c['card_id'] for c in state()['detectors']} == {CARD['card_id'], 'file:0123456789abcdef'})
        check('plural and repeated spaces normalize like server without unconfirmed write lock', payload['concept'] == 'red pothole' and state()['error'] is None and state()['can_write'] is True and 'red pothole' in state()['detectors'][1]['classes'])
        check('registered candidate no longer offers duplicate installation', js('return !document.querySelector("[data-model-card=\\"hf:fixture/onnx-pothole\\"] [data-extension-action=install-model]")'))
        test_buttons = js('return [...document.querySelectorAll("[data-extension-action=test-model]")].map(e=>e.dataset.value)')
        check('test action retains requested target when first class differs', 'red pothole' in test_buttons and 'pothole' in test_buttons)
        js('document.querySelector("[data-extension-disclosure=\\"export:hf:fixture/pt-model\\"]").open=true;return true')
        check('export example remains exact code including punctuation', js('return document.querySelector(".te-export-example").textContent===' + json.dumps(EXPORT_CARD['export_hint']['example']) + ''))
        posts_before = len(fixture.model_posts) + len(fixture.server_posts)
        click('[data-extension-action="copy-export"]')
        wait(lambda: app.clipboard().text() == EXPORT_CARD['export_hint']['example'])
        check('PT export action copies only with no registration or upload', len(fixture.model_posts) + len(fixture.server_posts) == posts_before and len(fixture.uploads) == uploads_before and js('return !document.querySelector("[data-model-card=\\"hf:fixture/pt-model\\"] [data-extension-action=install-model]")'))
        for language in ('ko', 'en'):
            writes_before_language = len(fixture.model_posts) + len(fixture.server_posts)
            window.settings_client.update(json.dumps({'language': language}))
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            check(language + ': changing app language makes no model mutation', len(fixture.model_posts) + len(fixture.server_posts) == writes_before_language)
            for code, status, message in (
                ('format_not_supported', 409, _KO['text_008']),
                ('onnx_external_data', 409, _KO['text_009']),
                ('model_too_large', 409, _KO['text_010']),
                ('registry_unreadable', 500, _KO['text_011']),
            ):
                fixture.forced_error = {'code': code, 'message': message, 'status': status,
                                        'details': {'fixture_only': True, 'observed': {'center_max': .5, 'bytes': 268435457}}}
                field('[data-extension-field="serverPath"]', '/srv/models/rejected-' + code + '.onnx')
                field('[data-extension-field="serverConcept"]', 'potholes')
                field('[data-extension-field="serverConsent"]', True, 'change')
                writes_before = len(fixture.server_posts)
                click('[data-extension-action="register-server-model"]')
                wait(lambda: len(fixture.server_posts) == writes_before + 1 and settled())
                check(language + ': exact original failed receipt remains available (' + code + ')', state()['error']['server_error'] == fixture.forced_error)
                check(language + ': rendered server explanation keeps punctuation and markup literal (' + code + ')', js('return document.querySelector(".te-server-error-message").textContent===' + json.dumps(message)))
                check(language + ': failed record stays terminal with original status (' + code + ')', fixture.commands[fixture.server_posts[-1]['command_id']]['terminal']['error']['status'] == status and state()['can_write'] is True and not state()['uncertain'])
                if language == 'en':
                    check('English app guidance is separated from untranslated server explanation (' + code + ')', not re.search(_KO['text_012'], state()['error']['message']))
                if code == 'format_not_supported':
                    check(language + ': guidance does not suggest exporting this ONNX again', _KO['text_013'] not in state()['error']['message'] and 'export' not in state()['error']['message'].lower())
                    js('document.querySelector(".te-error").scrollIntoView({block:"center"});return true')
                    QTest.qWait(100)
                    window.view.grab().save(str(out / ('server-error-' + language + '.png')))
                reads_before_refresh = len(fixture.command_reads)
                window.task_extensions.refresh()
                wait(settled)
                check(language + ': refresh does not repeat failed registration (' + code + ')', len(fixture.server_posts) == writes_before + 1 and len(fixture.command_reads) == reads_before_refresh)
        fixture.forced_error = None
        check('all model writes use advertised async unique commands exact server and no admin token', all(p['async'] is True and p['expected_server_instance_id'] == fixture.server_id for p in fixture.model_posts + fixture.server_posts) and len({p['command_id'] for p in fixture.model_posts + fixture.server_posts}) == len(fixture.model_posts + fixture.server_posts) and all(r.get('token') is None for r in fixture.ext_requests if r['path'].startswith('/api/v1/models')))
        check('both KO and EN command lookups use requested language', {r['language'] for r in fixture.command_reads} == {'ko', 'en'})
        window.resize(1280, 900)
        js('document.querySelector("#task-server-model").scrollIntoView({block:"start"});return true')
        QTest.qWait(120)
        window.view.grab().save(str(out / 'models-registered.png'))
        report = {'ok': True, 'checks': checks, 'license_contract': 'object/list' if fixture.bound_notices else 'legacy bool', 'scope': 'Real Qt/WebChannel/renderer with synthetic HTTP only. No real models, external API, personal images, model registry or executable conversion.', 'posts': fixture.model_posts + fixture.server_posts, 'command_reads': fixture.command_reads,
                  'commands': {key: value['terminal'] for key, value in fixture.commands.items()}}
        (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({'ok': True, 'checks': len(checks), 'out': str(out)}))
    except BaseException as error:
        (out / 'summary.json').write_text(json.dumps({'ok': False, 'error': str(error), 'checks': checks, 'posts': fixture.model_posts + fixture.server_posts}, ensure_ascii=False, indent=2))
        window.view.grab().save(str(out / 'failure.png'))
        raise
    finally:
        window.close()
        QTest.qWait(150)
        fixture.close()
        token_path.unlink(missing_ok=True)
        for key, previous in original_registry_environment.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous


if __name__ == '__main__':
    main()
