"""Actual Qt WebEngine confirmation controls against an isolated synthetic service.

No model, API key, production server or paid request is used. Run with the complete
app Qt distribution and --out; screenshots and machine-readable checks are saved.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'confirmation_ui_smoke.json').read_text(encoding='utf-8'))


from qt_test_isolation import korean_profile
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from photo_tasks_fixture import PhotoFixture, ROOT
sys.path.insert(0, str(ROOT))
from confirmation_test import documents
from qt_test_isolation import isolate_qt_paths


class ConfirmationFixture(PhotoFixture):
    def __init__(self, jpeg):
        super().__init__(jpeg)
        self.info, self.bound_run, self.bound_task = documents()
        self.server_id = self.info['server_instance_id']
        self.run_id = self.info['run_id']
        self.task_id = self.bound_task['task_id']
        self.input_id = self.bound_run['input_ids'][0]
        self.bound_run.update(server_instance_id=self.server_id, plan_id=self.plan_id,
                              plan_revision=1, created_at='2026-10-12T00:00:00Z')
        self.bound_run['result'].update(summary=_KO['text_001'], complete=False,
                                       evidence_ids=[])
        self.bound_run['result']['data']['items'].append(
            {'kind': 'count', 'role_id': 'vehicle', 'scope': 'frame', 'value': 0, 'complete': False})
        self.posts = []
        # Make the isolated fixture advertise a sendable external quote. It only
        # records requests in this local test service; it never contacts a provider.
        external = next(m for m in self.info['methods'] if m['method'] == 'external_vlm')
        external.update(available=True, targets=len(self.info['targets']))
        external['face_blur'] = {'applied': True, 'note': 'SYNTHETIC EXTERNAL BLUR NOTE'}
        next(m for m in self.info['methods'] if m['method'] == 'user')['face_blur'] = {
            'applied': True, 'note': 'SYNTHETIC USER REVIEW: HEADWEAR MAY BE HIDDEN'}
        self.crop_blur = 'partial'
        self.crop_error = None

    def response_headers(self, path, status, data):
        if path.endswith('/crop.jpg') and status == 200:
            return {'X-Efantas-Face-Blur': self.crop_blur, 'X-Efantas-Face-Blur-Rule': 'app_identity',
                    'Cache-Control': 'no-store'}
        return {}

    def dispatch(self, method, path, headers, raw):
        if path.endswith('/crop.jpg'):
            self.requests.append({'method': method, 'path': path})
            if self.crop_error:
                status, error = self.error('face_safe_unavailable', 'SYNTHETIC BLUR FAILURE', 409)
                error['error']['details'] = {'reason': self.crop_error, 'original_returned': False}
                return status, error
            return 200, self.jpeg
        if path == f'/api/v1/runs/{self.run_id}/confirmation':
            self.requests.append({'method': method, 'path': path})
            if method == 'POST':
                body = json.loads(raw)
                self.posts.append(body)
                if body['method'] == 'cancel':
                    self.info['job']['state'] = 'cancelled'
                else:
                    self.info['job'] = dict(job_id='fixture-confirmation-job', run_id=self.run_id,
                        server_instance_id=self.server_id, command_id=body['command_id'],
                        method=body['method'], state='running', provider='local',
                        provider_model='synthetic-vision', total=len(self.info['targets']), done=0,
                        yes=0, no=0, unsure=0, error=0, skipped=0)
                return 202, self.envelope({'job': deepcopy(self.info['job'])})
            return 200, self.envelope({'confirmation': deepcopy(self.info)})
        return super().dispatch(method, path, headers, raw)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-confirmation-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([])
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor('#14232d'))
    painter = QPainter(image)
    painter.setPen(QColor('#e9fbff'))
    painter.drawText(40, 240, 'SYNTHETIC CONFIRMATION / NO MODEL OR EXTERNAL SEND')
    painter.end()
    path = out / 'synthetic.jpg'
    assert image.save(str(path), 'JPEG')
    fixture = ConfirmationFixture(path.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('confirmation_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks = []
    window = None

    def wait(predicate, seconds=12):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate(): return
            QTest.qWait(40)
        raise AssertionError('confirmation UI timeout')

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source +
            '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0]) if values[0] else {}
        if result.get('error'): raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value, **details):
        checks.append(dict(name=name, ok=bool(value), **details))
        if not value: raise AssertionError(name)

    def click(action):
        js('const e=document.querySelector(' + json.dumps('[data-photo-action="' + action + '"]') +
           ');if(!e||e.disabled)throw Error("missing/disabled '+action+'");e.click();return true')

    try:
        window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
        window.compatibility_client.close()
        window.resize(1440, 960)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        wait(lambda: window.photo_tasks.state.get('supported') is True)
        photos = window.photo_tasks
        photos.state.update(run=deepcopy(fixture.bound_run), task=deepcopy(fixture.bound_task),
            selected_run_id=fixture.run_id, supported=True, connection='ready',
            server_instance_id=fixture.server_id, error=None, confirmation=None)
        photos._emit()
        wait(lambda: photos.state['confirmation'] is not None)
        js(('EfantasDesktop.photoTasks.setDraft("requestText",' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ');location.hash="#analysis-results";return true'))
        wait(lambda: js('return !!document.querySelector("#photo-confirmation")'))
        original_run = deepcopy(photos.state['run'])
        check('Qt constructor and native confirmation GET succeeded', True)
        check('unconfirmed candidates do not display a final zero', js(('return document.querySelector(".pt-count").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
        check('external send starts disabled before explicit consent', js('return document.querySelector("[data-photo-action=confirmation-external]").disabled'))
        check('initial view never automatically posts a confirmation', not fixture.posts)
        check('user and external blur notes are visible before sending or choosing a verdict', js('return document.querySelector("#photo-confirmation").textContent.includes("SYNTHETIC EXTERNAL BLUR NOTE")&&document.querySelector("#photo-confirmation").textContent.includes("HEADWEAR MAY BE HIDDEN")'))
        click('confirmation-crop')
        wait(lambda: js('return !!document.querySelector(".pt-confirmation-crop")'))
        check('explicit candidate click fetches and decodes its crop', bool(photos.state['confirmation_images']))
        check('partial blur is labeled from actual response headers without claiming full anonymization', js(('return !!document.querySelector("#photo-confirmation [data-face-blur=partial]")&&document.querySelector("#photo-confirmation [data-face-blur=partial]").textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        first = fixture.info['targets'][0]
        for reason in ('models_missing', 'anonymized_copy_missing', 'processing_failed'):
            fixture.crop_error = reason
            photos.loadConfirmationCrop(first['object_id'], first['condition_id'])
            wait(lambda: (photos.state.get('confirmation_error') or {}).get('details', {}).get('reason') == reason)
            check('crop 409 '+reason+' displays its reason and a settings action without a replacement image', js('return !!document.querySelector("#photo-confirmation .pt-face-blur-error [data-photo-action=face-blur-settings]")') and first['crop_uri'] not in photos.state['confirmation_images'] and not fixture.posts)
        fixture.crop_error = None
        photos.loadConfirmationCrop(first['object_id'], first['condition_id'])
        wait(lambda: first['crop_uri'] in photos.state['confirmation_images'])
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return EfantasDesktop.workspace.snapshot().mode===' + json.dumps(role)))
            check(role + ' preserves run, unsent draft and write permission',
                  photos.state['run'] == original_run and js(('return EfantasDesktop.photoTasks.snapshot().draft.requestText===' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '&&EfantasDesktop.photoTasks.snapshot().state.can_write===true')))
            check(role + ' shows local and external methods without automatically sending',
                  js('return !!document.querySelector("[data-photo-action=confirmation-local]")&&!!document.querySelector("[data-photo-action=confirmation-external]")') and not fixture.posts)
            js('document.querySelector("#photo-confirmation").scrollIntoView({block:"start"});return true')
            QTest.qWait(120)
            window.view.grab().save(str(out / (role + '.png')))
        js('document.querySelector("#photo-confirmation-consent").click();return true')
        wait(lambda: js('return !document.querySelector("[data-photo-action=confirmation-external]").disabled'))
        check('explicit external consent enables send without posting by itself', not fixture.posts)
        click('confirmation-local')
        wait(lambda: bool((photos.state.get('confirmation') or {}).get('job')) and not photos.busy)
        check('local action sends exactly one bound command without external consent', len(fixture.posts) == 1 and fixture.posts[0]['method'] == 'local_vlm' and 'consent' not in fixture.posts[0] and 'expected_quote_id' not in fixture.posts[0])
        wait(lambda: js('return !!document.querySelector(".pt-confirmation-job progress")'))
        check('actual native job progress and explicit cancel are visible', js('return !document.querySelector("[data-photo-action=confirmation-cancel]").disabled'))
        click('confirmation-cancel')
        wait(lambda: photos.state['confirmation']['job']['state'] == 'cancelled' and not photos.busy)
        check('cancel never changes original run or silently restarts', photos.state['run'] == original_run and len(fixture.posts) == 2 and fixture.posts[-1]['method'] == 'cancel')
        photos.allow_search = False
        photos._emit()
        wait(lambda: js('return document.querySelector("[data-photo-action=confirmation-local]").disabled'))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            QTest.qWait(80)
            check(role + ' keeps read-only permission and draft after role change', not photos.state['can_write'] and js(('return EfantasDesktop.photoTasks.snapshot().draft.requestText===' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '&&document.querySelector("[data-photo-action=confirmation-local]").disabled')))
        check('no uncertain command remains and no automatic replay occurred', not photos.confirmation_client.command and len(fixture.posts) == 2)
    finally:
        (out / 'checks.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2))
        if window:
            window.photo_tasks.close()
            window.close()
        fixture.close()
    print(json.dumps({'ok': True, 'checks': len(checks), 'out': str(out)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
