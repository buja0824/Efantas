"""Embedded face-blur controls and consent against synthetic HTTP, without models."""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'face_blur_settings_ui_smoke.json').read_text(encoding='utf-8'))


from qt_test_isolation import korean_profile
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QLabel, QLineEdit, QMessageBox, QPushButton

from qt_test_isolation import isolate_qt_paths
from task_extensions_ui_smoke import ExtensionsFixture, ROOT


CATEGORIES = ('app_others', 'app_target', 'app_general', 'out_identity', 'out_general')
CONSENTS = {key: 'face_unblur_identity_out' if key == 'out_identity' else 'face_unblur'
            for key in CATEGORIES if key != 'app_target'}


class FaceBlurFixture(ExtensionsFixture):
    def __init__(self, token_path):
        super().__init__(b'', b'', token_path)
        self.revision = 1
        self.identity['settings_revision'] = 'face-revision-1'
        self.identity['face_blur'] = {
            'categories': {key: {'blur': key != 'app_target', 'stored_blur': key != 'app_target',
                'pending': False, 'default': key != 'app_target', 'typed': key == 'out_identity',
                'consent_key': CONSENTS.get(key), 'consented_version': None} for key in CATEGORIES},
            'needs_reconsent': False, 'detector_ready': False,
            'scope': 'Synthetic server face-blur scope', 'not_covered': 'Synthetic preview exclusions'}
        self.terms['typed_confirms'] = {'ko': _KO['text_001'], 'en': 'I agree'}
        for key, title in (('face_unblur', 'A6 SYNTHETIC FACE BLUR'),
                           ('face_unblur_identity_out', 'A7 SYNTHETIC OUTBOUND FACE BLUR')):
            self.terms['consents'][key] = {'consent_key': key, 'title': title,
                'intro': 'SYNTHETIC CONSENT INTRO', 'points': ['SYNTHETIC CONSENT POINT'],
                'responsibility': ['SYNTHETIC RESPONSIBILITY'], 'checkbox': 'SYNTHETIC CONSENT CHECK',
                'typed': _KO['text_001'] if key.endswith('_out') else None}

    def bump(self):
        self.revision += 1
        self.identity['settings_revision'] = 'face-revision-' + str(self.revision)

    def dispatch(self, method, path, headers, raw):
        parsed = urlsplit(path)
        if parsed.path == '/api/home':
            return 200, {'cams': {}, 'backend': 'fixture', 'device': {}, 'search': None, 'recent_events': []}
        if method == 'POST' and parsed.path in ('/api/v1/identity/settings', '/api/v1/identity/models'):
            body = json.loads(raw)
            self.ext_requests.append({'method': method, 'path': parsed.path, 'body': deepcopy(body),
                                      'token': headers.get('X-Efantas-Token')})
            if headers.get('X-Efantas-Token') != self.token:
                return self.error('admin_token_required', 'Synthetic token required', 401)
            if body.get('expected_server_instance_id') != self.server_id or not isinstance(body.get('command_id'), str):
                return self.error('bad_request', 'Synthetic command binding required', 400)
            body = {key: value for key, value in body.items() if key not in ('expected_server_instance_id', 'command_id')}
            if parsed.path.endswith('/models'):
                if body != {'consent': {'download': True}, 'only': 'detector'}:
                    return self.error('bad_request', 'Only the synthetic detector may be prepared', 400)
                self.identity['face_blur']['detector_ready'] = True
                return 200, self.envelope({'models': {'detector': {'verified': True}}})
            if set(body) - {'face_blur', 'consent', 'expected_settings_revision'}:
                return self.error('bad_request', 'Only face-blur settings are permitted', 400)
            if body.get('expected_settings_revision') != self.identity['settings_revision']:
                return self.error('settings_conflict', 'Synthetic revision mismatch', 409)
            changes, consent = body.get('face_blur'), body.get('consent') or {}
            if not isinstance(changes, dict) or not changes or any(key not in CATEGORIES or type(value) is not bool for key, value in changes.items()):
                return self.error('bad_request', 'Synthetic categories required', 400)
            for key, value in changes.items():
                if not value and key in CONSENTS:
                    kind = CONSENTS[key]
                    if consent.get(kind) is not True or consent.get('terms_version') != self.terms['terms_version']:
                        return self.error('consent_required', 'Synthetic consent required', 409)
                    if key == 'out_identity' and consent.get('typed') not in self.terms['typed_confirms'].values():
                        return self.error('consent_required', 'Exact synthetic typed confirmation required', 409)
            for key, value in changes.items():
                self.identity['face_blur']['categories'][key].update(
                    blur=value, stored_blur=value, pending=False,
                    consented_version=None if value or key == 'app_target' else self.terms['terms_version'])
            self.identity['blur_target'] = self.identity['face_blur']['categories']['app_target']['blur']
            self.identity['face_blur']['needs_reconsent'] = any(row['pending'] for row in self.identity['face_blur']['categories'].values())
            self.bump()
            return 200, self.envelope({'identity': deepcopy(self.identity)})
        return super().dispatch(method, path, headers, raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    isolate_qt_paths(args.out / 'qt-isolation')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    token_path = args.out / 'admin.token'
    token_path.write_text('synthetic_face_blur_admin_token_0123456789')
    token_path.chmod(0o600)
    fixture = FaceBlurFixture(token_path).start()
    spec = importlib.util.spec_from_file_location('face_blur_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 950)
    window.show()
    checks, driver_errors, error = [], [], None

    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if driver_errors:
                raise AssertionError(driver_errors[0])
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Embedded face-blur condition timed out')

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        value = json.loads(values[0] or '{}')
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, condition):
        checks.append({'name': name, 'ok': bool(condition)})
        if not condition:
            raise AssertionError(name)

    def field(parent, cls, name):
        value = parent.findChild(cls, name)
        if value is None:
            raise AssertionError('Missing native control: ' + name)
        return value

    def posts(path='/api/v1/identity/settings'):
        return [row for row in fixture.ext_requests if row['method'] == 'POST' and row['path'] == path]

    def payload(request):
        return {key: value for key, value in request['body'].items() if key not in ('expected_server_instance_id', 'command_id')}

    def active_dialog():
        return next((dialog for dialog in window.task_extensions._dialogs
                     if dialog.objectName() == 'face-blur-settings-dialog'), None)

    def open_card():
        js('location.hash="settings";return true')
        wait(lambda: js('const e=document.querySelector("[data-face-blur-settings-card] [data-extension-action=face-blur-settings]");return !!e&&!e.disabled'))
        js('document.querySelector("[data-face-blur-settings-card] [data-extension-action=face-blur-settings]").click();return true')
        wait(lambda: active_dialog() is not None and active_dialog().isVisible())
        dialog = active_dialog()
        wait(lambda: not window.task_extensions._pending)
        QTest.qWait(100)
        return dialog

    def changed(dialog, key, value):
        control = field(dialog, QCheckBox, 'face-blur-' + key)
        if control.isChecked() != value:
            control.click()

    def save(dialog):
        field(dialog, QPushButton, 'face-blur-save').click()

    def consent_driver(kind, *, cancel=False, typed=None):
        def drive():
            dialog = next((item for item in window.findChildren(QDialog)
                           if item.isVisible() and item.findChild(QCheckBox, 'consent-checkbox')), None)
            try:
                if dialog is None:
                    raise AssertionError('Consent dialog was not embedded')
                check(kind + ' consent is embedded', not dialog.isWindow())
                check(kind + ' server text is preserved',
                      'SYNTHETIC CONSENT INTRO' in [label.text() for label in dialog.findChildren(QLabel)])
                apply = next(button for button in dialog.findChildren(QPushButton)
                             if button.text() in (_KO['text_002'], 'Agree and turn off blurring'))
                check(kind + ' consent starts disabled', not apply.isEnabled())
                field(dialog, QCheckBox, 'consent-checkbox').click()
                if kind == 'A7':
                    value = field(dialog, QLineEdit, 'consent-typed')
                    value.setText('i agree' if typed == 'I agree' else _KO['text_003'])
                    check(kind + ' rejects an inexact confirmation', not apply.isEnabled())
                    value.setText(typed)
                check(kind + ' enables only after explicit confirmation', apply.isEnabled())
                if cancel:
                    dialog.reject()
                else:
                    apply.click()
            except Exception as exc:
                driver_errors.append(str(exc))
                if dialog:
                    dialog.reject()
        QTimer.singleShot(120, drive)

    def download_driver(accept):
        def drive():
            dialog = next((item for item in window.findChildren(QMessageBox) if item.isVisible()), None)
            try:
                if dialog is None:
                    raise AssertionError('Detector confirmation missing')
                check('detector download confirmation is embedded', not dialog.isWindow())
                dialog.button(QMessageBox.StandardButton.Yes if accept else QMessageBox.StandardButton.No).click()
            except Exception as exc:
                driver_errors.append(str(exc))
                if dialog:
                    dialog.reject()
        QTimer.singleShot(120, drive)

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready'))
        dialog = open_card()
        check('settings card opens native controls inside the app', not dialog.isWindow())
        check('opening the settings card performs no write', not posts() and not posts('/api/v1/identity/models'))
        check('all five category controls are present', all(dialog.findChild(QCheckBox, 'face-blur-' + key) is not None for key in CATEGORIES))
        save(dialog)
        check('unchanged settings perform no write', not posts())

        changed(dialog, 'app_general', False)
        consent_driver('A6', cancel=True)
        save(dialog)
        check('cancelled A6 performs no partial write', not posts())
        window.photo_tasks.state['images'] = {'synthetic-old-evidence': 'synthetic-old-image'}
        window.photo_tasks.state['confirmation_images'] = {'synthetic-old-crop': 'synthetic-old-image'}
        consent_driver('A6')
        save(dialog)
        wait(lambda: len(posts()) == 1 and not window.task_extensions._pending)
        body = payload(posts()[-1])
        check('A6 writes only its selected face category and current revision',
              body == {'face_blur': {'app_general': False}, 'expected_settings_revision': 'face-revision-1',
                       'consent': {'terms_version': fixture.terms['terms_version'], 'face_unblur': True}})
        check('face policy change invalidates prior evidence and crop caches',
              not window.photo_tasks.state['images'] and not window.photo_tasks.state['confirmation_images'])

        changed(dialog, 'out_identity', False)
        consent_driver('A7', cancel=True, typed=_KO['text_001'])
        save(dialog)
        check('cancelled A7 performs no partial write', len(posts()) == 1)
        consent_driver('A7', typed=_KO['text_001'])
        save(dialog)
        wait(lambda: len(posts()) == 2 and not window.task_extensions._pending)
        check('Korean A7 writes the exact advertised confirmation', posts()[-1]['body']['consent']['typed'] == _KO['text_001'])

        window.photo_tasks.state['run'] = {'run_id': 'synthetic-running', 'state': 'running'}
        changed(dialog, 'app_general', True)
        save(dialog)
        wait(lambda: len(posts()) == 3 and not window.task_extensions._pending)
        check('running analysis permits only re-enabling blur without consent',
              posts()[-1]['body']['face_blur'] == {'app_general': True} and 'consent' not in posts()[-1]['body'])
        changed(dialog, 'app_general', False)
        save(dialog)
        check('running analysis blocks disabling blur before asking for consent', len(posts()) == 3)
        changed(dialog, 'app_general', True)
        window.photo_tasks.state['run'] = None
        changed(dialog, 'out_identity', True)
        save(dialog)
        wait(lambda: len(posts()) == 4 and not window.task_extensions._pending)
        check('re-enabling outbound blur requires no consent', 'consent' not in posts()[-1]['body'])

        row = fixture.identity['face_blur']['categories']['app_general']
        row.update(blur=True, stored_blur=False, pending=True, consented_version='old-terms')
        fixture.identity['face_blur']['needs_reconsent'] = True
        fixture.bump()
        field(dialog, QPushButton, 'face-blur-refresh').click()
        wait(lambda: not window.task_extensions._pending and field(dialog, QPushButton, 'face-blur-reconfirm-app_general').isVisible())
        check('pending unblur preserves unchecked stored choice and displays its effective blur',
              not field(dialog, QCheckBox, 'face-blur-app_general').isChecked()
              and _KO['text_004'] in field(dialog, QLabel, 'face-blur-state-app_general').text())
        save(dialog)
        check('unchanged pending choice does not silently consent', len(posts()) == 4)
        consent_driver('A6')
        field(dialog, QPushButton, 'face-blur-reconfirm-app_general').click()
        wait(lambda: len(posts()) == 5 and not window.task_extensions._pending)
        check('explicit pending reconsent writes one category',
              posts()[-1]['body']['face_blur'] == {'app_general': False} and not fixture.identity['face_blur']['needs_reconsent'])

        download_driver(False)
        field(dialog, QPushButton, 'face-blur-download').click()
        check('cancelled detector preparation performs no write', not posts('/api/v1/identity/models'))
        download_driver(True)
        field(dialog, QPushButton, 'face-blur-download').click()
        wait(lambda: len(posts('/api/v1/identity/models')) == 1 and not window.task_extensions._pending and field(dialog, QPushButton, 'face-blur-download').isHidden())
        check('detector preparation sends only explicit detector consent',
              payload(posts('/api/v1/identity/models')[0]) == {'consent': {'download': True}, 'only': 'detector'})
        check('detector preparation keeps identity recognition disabled and unprepared',
              fixture.identity['enabled'] is False and fixture.identity['models']['ready'] is False)
        dialog.reject()
        wait(lambda: not window.task_extensions._dialogs)

        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:"en"}));return true')
        wait(lambda: js('return EfantasLocale.language()==="en"'))
        dialog = open_card()
        check('reopened native controls follow the app language', dialog.property('efantas_language') == 'en')
        changed(dialog, 'out_identity', False)
        consent_driver('A7', typed='I agree')
        save(dialog)
        wait(lambda: len(posts()) == 6 and not window.task_extensions._pending)
        check('English A7 writes exact case-sensitive I agree', posts()[-1]['body']['consent']['typed'] == 'I agree')
        dialog.reject()
        wait(lambda: not window.task_extensions._dialogs)
        check('standalone settings card refreshes the last saved server state',
              js('const s=EfantasTaskExtensions.snapshot().state.identity.face_blur;return s.detector_ready&&s.categories.out_identity.blur===false&&document.querySelector("[data-face-blur-settings-card]").textContent.includes("Blurring off")'))
        check('every write authenticates only to the synthetic server',
              all(row['token'] == fixture.token for row in fixture.ext_requests if row['method'] == 'POST'))
        mutations = [row for row in fixture.ext_requests if row['method'] == 'POST']
        check('every privacy write has a unique command bound to the same synthetic server',
              all(row['body'].get('expected_server_instance_id') == fixture.server_id for row in mutations)
              and len({row['body'].get('command_id') for row in mutations}) == len(mutations))
        check('terms are requested without an admin token',
              all(row['token'] is None for row in fixture.ext_requests if row['path'] == '/api/v1/identity/terms'))
        check('no unrelated model, identity enable or analysis write occurred',
              all(row['path'] in ('/api/v1/identity/settings', '/api/v1/identity/models') for row in fixture.ext_requests if row['method'] == 'POST'))
        window.view.grab().save(str(args.out / 'settings-card.png'))
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        checks.append({'name': 'harness', 'ok': False, 'error': error})
        window.grab().save(str(args.out / 'failure.png'))
    finally:
        for dialog in list(window.task_extensions._dialogs):
            dialog.reject()
        window.close()
        QTest.qWait(100)
        fixture.close()
    report = {'passed': error is None and all(row['ok'] for row in checks), 'checks': checks,
              'error': error, 'settings_posts': len(posts()), 'detector_posts': len(posts('/api/v1/identity/models')),
              'scope': 'Isolated Qt profile, synthetic terms/status/HTTP writes only; no cloud, production server, camera, model files or personal images.'}
    (args.out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'error': error, 'out': str(args.out)}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
