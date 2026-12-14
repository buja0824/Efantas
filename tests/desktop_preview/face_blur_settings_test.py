"""Native face policy, explicit consent and narrowly bounded safety writes."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "face_blur_settings_test.json").read_text(encoding="utf-8")
)

import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview')]
from qt_test_isolation import isolate_qt_paths
_storage = tempfile.TemporaryDirectory(prefix='efantas-face-blur-native-')
isolate_qt_paths(_storage.name)
from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import QApplication, QWidget, QCheckBox, QPushButton, QLabel, QLineEdit
import task_extensions as ext

APP = QApplication.instance() or QApplication([])


def status():
    categories = {}
    for key in ext.FACE_BLUR_CATEGORIES:
        categories[key] = {'blur': key != 'app_target', 'stored_blur': key != 'app_target', 'pending': False,
                           'default': key != 'app_target', 'consented_version': None,
                           'consent_key': ext.FACE_BLUR_CONSENTS.get(key), 'typed': key == 'out_identity'}
    return {'enabled': False, 'models': {'ready': False}, 'persons': [], 'settings_revision': 'revision-1',
            'blur_target': False, 'face_blur': {'categories': categories, 'needs_reconsent': False,
                                              'detector_ready': False, 'scope': 'Server scope', 'not_covered': 'Server exclusions'}}


def terms():
    return {'terms_version': 'v0.3', 'typed_confirms': {'ko': _KO["text_3fcac7aa34d1"], 'en': 'I agree'},
            'consents': {key: {'consent_key': key, 'title': 'SERVER TITLE ' + key, 'intro': 'SERVER INTRO',
                               'points': ['SERVER POINT'], 'responsibility': ['SERVER RESPONSIBILITY'],
                               'checkbox': 'SERVER CONSENT CHECK', 'typed': _KO["text_3fcac7aa34d1"] if key == 'face_unblur_identity_out' else None}
                         for key in ('identity', 'collect', 'realtime', 'face_unblur', 'face_unblur_identity_out')}}


class Photos(QObject):
    stateChanged = Signal(str)
    busy = False
    unresolved = False
    def __init__(self):
        super().__init__(); self.state = {'connection': 'ready', 'server_instance_id': 'fixture-server', 'run': None}
        self.invalidations = 0
    def invalidateFaceBlurImages(self): self.invalidations += 1


class FaceBlurSettingsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.parent = QWidget(); self.parent.connection_profile = {'method': 'local'}; self.parent.connection_transport = None
        self.photos = Photos(); self.api = SimpleNamespace(origin='http://127.0.0.1:1234', transport_available=True, identity='fixture')
        self.bridge = ext.TaskExtensions(self.api, self.photos, self.temp.name, self.parent, allow_write=True)
        self.addCleanup(self.bridge.close); self.addCleanup(self.parent.close)
        self.addCleanup(ext._locale.set_language, 'ko'); ext._locale.set_language('ko')
        self.current = status(); self.calls = []; self.consents = []

    def open(self, *, server_terms=None):
        self.bridge._native_identity = lambda callback: callback('fixture-token', copy.deepcopy(self.current))
        self.bridge._consent_dialog = self.agree
        def request(method, path, callback, body=None, **kwargs):
            self.calls.append((method, path, copy.deepcopy(body), kwargs))
            if path == '/api/v1/identity/terms': callback({'terms': server_terms or terms()})
            elif method == 'GET': callback({'identity': copy.deepcopy(self.current)})
            elif path == '/api/v1/identity/settings':
                self.current.update({key: body[key] for key in ('enabled', 'realtime_enabled', 'collect_enabled', 'person_phrases_enabled') if key in body})
                for key, value in body.get('face_blur', {}).items():
                    row = self.current['face_blur']['categories'][key]
                    row.update(blur=value, stored_blur=value, pending=False)
                self.current['face_blur']['needs_reconsent'] = any(row['pending'] for row in self.current['face_blur']['categories'].values())
                callback({'identity': copy.deepcopy(self.current)})
            else:
                self.current['face_blur']['detector_ready'] = True
                if body.get('only') != 'detector': self.current['models']['ready'] = True
                callback({'models': {'detector': {'verified': True}}})
        self.bridge._request = request; self.bridge.openFaceBlurSettings()
        return next(dialog for dialog in self.bridge._dialogs if dialog.objectName() == 'face-blur-settings-dialog')

    def agree(self, parent, kind, value, **kwargs):
        self.consents.append((kind, kwargs.get('scope_note')))
        return {'terms_version': value['terms_version'], kind: True, **({'typed': _KO["text_3fcac7aa34d1"]} if kind == 'face_unblur_identity_out' else {})}

    def checkbox(self, dialog, key): return dialog.findChild(QCheckBox, 'face-blur-' + key)
    def save(self, dialog): dialog.findChild(QPushButton, 'face-blur-save').click()
    def posts(self): return [(path, body) for method, path, body, _ in self.calls if method == 'POST']

    def test_open_and_unchanged_save_never_write_or_enable_identification(self):
        dialog = self.open(); self.save(dialog)
        for key in ext.FACE_BLUR_CATEGORIES: self.assertEqual(self.checkbox(dialog, key).isChecked(), key != 'app_target')
        self.assertEqual(self.posts(), []); self.assertFalse(self.current['enabled'])
        self.assertEqual(self.consents, [])

    def test_anonymous_policy_ignores_private_extras_and_rejects_inconsistent_effective_permissions(self):
        value = status(); value['face_blur']['private_path'] = 'DO NOT EXPOSE'
        value['face_blur']['categories']['app_general']['secret'] = 'DO NOT EXPOSE'
        self.assertNotIn('DO NOT EXPOSE', json.dumps(ext.anonymous_status(value)))
        for field, bad in [('blur', 'true'), ('default', False), ('typed', True), ('consent_key', 'identity')]:
            broken = status(); broken['face_blur']['categories']['app_general'][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError): ext.face_blur_status(broken)
        broken = status(); broken['face_blur']['categories']['app_general']['stored_blur'] = False
        with self.assertRaises(ValueError): ext.face_blur_status(broken)
        self.assertIsNone(ext.face_blur_status({}))

    def test_terms_keep_both_new_consents_verbatim_and_require_typed_a7(self):
        value = terms(); self.assertEqual(ext.server_terms(value), value)
        value['consents']['face_unblur_identity_out']['typed'] = None
        with self.assertRaises(ValueError): ext.server_terms(value)

    def test_unblur_groups_a6_and_a7_with_scope_revision_and_typed_consent(self):
        dialog = self.open()
        for key in ('app_others', 'app_general', 'out_general', 'out_identity'): self.checkbox(dialog, key).setChecked(False)
        self.save(dialog)
        body = self.posts()[0][1]
        self.assertEqual(body['face_blur'], {'app_others': False, 'app_general': False, 'out_identity': False, 'out_general': False})
        self.assertEqual([row[0] for row in self.consents], ['face_unblur', 'face_unblur_identity_out'])
        self.assertIn(_KO["text_d88495505218"], self.consents[0][1]); self.assertIn(_KO["text_b0bdd4425528"], self.consents[1][1])
        self.assertEqual(body['consent'], {'terms_version': 'v0.3', 'face_unblur': True, 'face_unblur_identity_out': True, 'typed': _KO["text_3fcac7aa34d1"]})
        self.assertEqual(body['expected_settings_revision'], 'revision-1'); self.assertNotIn('enabled', body)
        self.assertEqual(self.photos.invalidations, 1)

    def test_cancel_last_consent_sends_no_partial_settings(self):
        dialog = self.open()
        self.checkbox(dialog, 'app_general').setChecked(False); self.checkbox(dialog, 'out_identity').setChecked(False)
        self.bridge._consent_dialog = lambda parent, kind, value, **kwargs: None if kind == 'face_unblur_identity_out' else {'terms_version': 'v0.3', kind: True}
        self.save(dialog); self.assertEqual(self.posts(), [])

    def test_target_toggle_is_independent_and_never_sends_legacy_conflicting_field(self):
        dialog = self.open(); self.checkbox(dialog, 'app_target').setChecked(True); self.save(dialog)
        self.assertEqual(self.posts()[0][1], {'face_blur': {'app_target': True}, 'expected_settings_revision': 'revision-1'})
        self.assertEqual(self.consents, [])

    def test_pending_unblur_is_preserved_on_other_change_without_consent(self):
        row = self.current['face_blur']['categories']['app_general']; row.update(stored_blur=False, pending=True, consented_version='old')
        self.current['face_blur']['needs_reconsent'] = True
        dialog = self.open(); self.assertFalse(self.checkbox(dialog, 'app_general').isChecked())
        self.assertIn(_KO["text_9c6e9d3f231e"], dialog.findChild(QLabel, 'face-blur-state-app_general').text())
        self.checkbox(dialog, 'app_target').setChecked(True); self.save(dialog)
        self.assertEqual(self.posts()[0][1]['face_blur'], {'app_target': True}); self.assertEqual(self.consents, [])

    def test_pending_reconsent_is_explicit_and_bound_to_one_category(self):
        row = self.current['face_blur']['categories']['out_identity']; row.update(stored_blur=False, pending=True, consented_version='old')
        self.current['face_blur']['needs_reconsent'] = True
        dialog = self.open(); dialog.findChild(QPushButton, 'face-blur-reconfirm-out_identity').click()
        self.assertEqual(self.posts()[0][1]['face_blur'], {'out_identity': False})
        self.assertEqual(self.posts()[0][1]['consent']['typed'], _KO["text_3fcac7aa34d1"])

    def test_restoring_blur_requires_no_consent_even_when_terms_are_missing(self):
        row = self.current['face_blur']['categories']['app_general']; row.update(blur=False, stored_blur=False)
        old_terms = terms(); old_terms['consents'].pop('face_unblur'); old_terms['consents'].pop('face_unblur_identity_out')
        dialog = self.open(server_terms=old_terms); self.checkbox(dialog, 'app_general').setChecked(True); self.save(dialog)
        self.assertEqual(self.posts()[0][1]['face_blur'], {'app_general': True}); self.assertNotIn('consent', self.posts()[0][1])

    def test_revision_conflict_reads_current_state_and_does_not_retry_write(self):
        dialog = self.open(); self.checkbox(dialog, 'app_target').setChecked(True)
        def request(method, path, callback, body=None, **kwargs):
            self.calls.append((method, path, body, kwargs))
            if method == 'POST': kwargs['failed']({'code': 'settings_conflict'})
            else: callback({'identity': {**copy.deepcopy(self.current), 'settings_revision': 'revision-2'}})
        self.bridge._request = request; self.save(dialog)
        self.assertEqual(len(self.posts()), 1); self.assertFalse(self.checkbox(dialog, 'app_target').isChecked())
        self.assertIn(_KO["text_c05ec569e1dc"], dialog.findChild(QLabel, 'face-blur-feedback').text())

    def test_detector_download_is_explicit_only_detector_and_never_enables_any_feature(self):
        dialog = self.open(); button = dialog.findChild(QPushButton, 'face-blur-download')
        with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.No): button.click()
        self.assertEqual(self.posts(), [])
        with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.Yes): button.click()
        self.assertEqual(self.posts(), [('/api/v1/identity/models', {'consent': {'download': True}, 'only': 'detector'})])
        self.assertFalse(self.current['enabled']); self.assertFalse(self.current['models']['ready']); self.assertTrue(button.isHidden())

    def test_late_save_response_after_closing_dialog_updates_policy_and_clears_images(self):
        dialog = self.open(); self.checkbox(dialog, 'app_target').setChecked(True)
        callbacks = []
        self.bridge._request = lambda method, path, callback, body=None, **kwargs: callbacks.append(callback)
        self.save(dialog); dialog.reject()
        incoming = copy.deepcopy(self.current)
        incoming['face_blur']['categories']['app_target'].update(blur=True, stored_blur=True)
        incoming['blur_target'] = True
        callbacks[0]({'identity': incoming})
        self.assertTrue(self.bridge.state['identity']['face_blur']['categories']['app_target']['blur'])
        self.assertEqual(self.photos.invalidations, 1)

    def test_late_closed_dialog_response_from_previous_server_cannot_change_current_policy(self):
        dialog = self.open(); self.checkbox(dialog, 'app_target').setChecked(True)
        callbacks = []
        self.bridge._request = lambda method, path, callback, body=None, **kwargs: callbacks.append(callback)
        self.save(dialog); dialog.reject(); self.photos.state['server_instance_id'] = 'different-server'
        incoming = copy.deepcopy(self.current); incoming['face_blur']['categories']['app_target'].update(blur=True, stored_blur=True)
        callbacks[0]({'identity': incoming})
        self.assertFalse(self.bridge.state['identity']['face_blur']['categories']['app_target']['blur'])
        self.assertEqual(self.photos.invalidations, 0)

    def test_language_or_consent_metadata_does_not_invalidate_images_but_effective_categories_do(self):
        original = status(); self.bridge._identity({'identity': original})
        translated = copy.deepcopy(original); translated['face_blur'].update(scope=_KO["text_2281025b69a4"], not_covered=_KO["text_31f743d21461"])
        translated['face_blur']['categories']['app_general']['consented_version'] = 'new-description-version'
        self.bridge._identity({'identity': translated}); self.assertEqual(self.photos.invalidations, 0)
        changed = copy.deepcopy(translated)
        changed['face_blur']['categories']['app_general'].update(blur=False, stored_blur=False)
        self.bridge._identity({'identity': changed}); self.assertEqual(self.photos.invalidations, 1)

    def test_open_eligibility_matches_native_pending_and_unresolved_guards(self):
        self.bridge._emit(); self.assertTrue(self.bridge.state['can_open_face_blur'])
        self.photos.busy = True; self.bridge._emit()
        self.assertFalse(self.bridge.state['can_open_face_blur']); self.assertEqual(self.bridge.state['face_blur_open_blocker'], 'request_pending')
        self.photos.busy = False; self.photos.unresolved = True; self.bridge._emit()
        self.assertFalse(self.bridge.state['can_open_face_blur']); self.assertEqual(self.bridge.state['face_blur_open_blocker'], 'unresolved')
        self.photos.unresolved = False; self.photos.state['run'] = {'state': 'running'}; self.bridge._emit()
        self.assertTrue(self.bridge.state['can_open_face_blur'])

    def test_pending_reconciliation_get_keeps_receipt_recovery_scheduled_and_preserves_stop_details(self):
        command = {'command_id': 'fixture-command', 'kind': 'identity.person_remove', 'server_instance_id': 'fixture-server',
                   'origin_hash': self.bridge._identity_hash}
        self.bridge._command = command; self.bridge._uncertain = True
        marker = object(); self.bridge._pending.add(marker)
        self.bridge.checkCommand(); self.assertTrue(self.bridge._command_timer.isActive())
        self.bridge._pending.discard(marker); received = []
        self.bridge._command_failed = lambda error: received.append(error)
        def request(method, path, callback, body=None, **kwargs):
            self.assertEqual(method, 'GET'); self.assertIn('/commands/', path)
            callback({'command': {**command, 'state': 'failed', 'error': {'code': 'cleanup_incomplete', 'details': {'runs_stopping': ['run-fixture']}}}})
        self.bridge._request = request; self.bridge.checkCommand()
        self.assertIsNone(self.bridge._command); self.assertFalse(self.bridge._uncertain); self.assertFalse(self.bridge._command_timer.isActive())
        self.assertEqual(received[0]['details']['runs_stopping'], ['run-fixture'])

    def test_a7_real_english_consent_preserves_copy_case_and_confirm_button(self):
        ext._locale.set_language('en'); observed = []
        def interact():
            dialog = APP.activeModalWidget()
            check = dialog.findChild(QCheckBox, 'consent-checkbox'); field = dialog.findChild(QLineEdit, 'consent-typed')
            button = next(b for b in dialog.findChildren(QPushButton) if b.text() == 'Agree and turn off blurring')
            labels = [label.text() for label in dialog.findChildren(QLabel)]
            observed.extend(['SERVER INTRO' in labels, 'SERVER RESPONSIBILITY' in labels, 'SCOPE' in labels])
            check.setChecked(True); field.setText('i agree'); observed.append(not button.isEnabled())
            field.setText(' I agree '); observed.append(button.isEnabled()); button.click()
        QTimer.singleShot(0, interact)
        result = ext.TaskExtensions._consent_dialog(self.parent, 'face_unblur_identity_out', terms(), scope_note='SCOPE')
        self.assertEqual(result['typed'], 'I agree'); self.assertTrue(all(observed))

    def test_live_analysis_can_strengthen_blur_but_not_disable_it(self):
        row = self.current['face_blur']['categories']['app_general']; row.update(blur=False, stored_blur=False)
        self.photos.state['run'] = {'state': 'running'}
        dialog = self.open(); self.checkbox(dialog, 'app_general').setChecked(True); self.save(dialog)
        self.assertEqual(self.posts()[0][1]['face_blur'], {'app_general': True})
        self.calls.clear(); self.checkbox(dialog, 'app_general').setChecked(False); self.save(dialog)
        self.assertEqual(self.posts(), []); self.assertEqual(self.consents, [])

    def test_safety_transport_bypass_is_restricted_to_true_categories_and_current_connection(self):
        self.photos.state['run'] = {'state': 'running'}
        valid = {'face_blur': {'app_target': True, 'out_general': True}, 'expected_settings_revision': 'revision-1'}
        self.assertTrue(self.bridge._face_blur_safety_write('/api/v1/identity/settings', valid))
        for body in ({'face_blur': {}}, {'face_blur': {'out_general': False}}, {'face_blur': {'out_general': 1}},
                     {'face_blur': {'unknown': True}}, {**valid, 'enabled': True}, {**valid, 'consent': {}},
                     {**valid, 'blur_target': False}, {**valid, 'expected_settings_revision': ''}):
            self.assertFalse(self.bridge._face_blur_safety_write('/api/v1/identity/settings', body), body)
        self.bridge._uncertain = True
        self.assertFalse(self.bridge._face_blur_safety_write('/api/v1/identity/settings', valid))
        self.bridge._uncertain = False; self.api.origin = 'http://127.0.0.1:9999'
        self.assertFalse(self.bridge._face_blur_safety_write('/api/v1/identity/settings', valid))

    def test_real_request_gate_allows_only_live_strengthening_and_keeps_analysis_approval(self):
        self.photos.state['run'] = {'state': 'running'}
        self.photos.invalidatePlanning = lambda: self.fail('Privacy-only updates must not alter the execution plan')
        class RequestReached(Exception): pass
        with patch.object(self.bridge.network, 'sendCustomRequest', side_effect=RequestReached) as network:
            self.bridge._request('POST', '/api/v1/identity/settings', lambda data: None,
                                 {'face_blur': {'app_general': False}}, token='fixture-token')
            network.assert_not_called()
            with self.assertRaises(RequestReached):
                self.bridge._request('POST', '/api/v1/identity/settings', lambda data: None,
                                     {'face_blur': {'app_general': True}, 'expected_settings_revision': 'revision-1'}, token='fixture-token')
            self.assertEqual(network.call_count, 1)
            request, method, raw = network.call_args.args
            self.assertEqual(method, b'POST')
            body = json.loads(bytes(raw))
            self.assertEqual(body['face_blur'], {'app_general': True})
            self.assertEqual(body['expected_server_instance_id'], 'fixture-server')
            self.assertTrue(body['command_id'])


if __name__ == '__main__': unittest.main()
