"""Current notice revisions, explicit safetensors consent and native UI refusals."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "identity_license_2_test.json").read_text(encoding="utf-8")
)

import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_blur_settings_test as face
import task_extensions_model_registration_test as registration
import person_remove_recovery_test as removal
from PySide6.QtCore import QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QSpinBox, QWidget
import task_extensions as ext


def notice(format='onnx', kind='copyleft', revision='before'):
    return {'version': '2026-10-24', 'kind': kind, 'consent_key': 'license_notice_' + kind,
            'license': 'AGPL-3.0' if kind == 'copyleft' else 'unknown', 'file_license': None,
            'target': {'hf_id': 'fixture/detector', 'revision': revision,
                       'file': 'fixture.onnx' if format == 'onnx' else 'model.safetensors'},
            'text': 'Original license: ' + kind + '\n  Verbatim 🧪'}


def ack(value):
    return {'version': value['version'], 'target': copy.deepcopy(value.get('target')),
            'text_sha256': hashlib.sha256(value['text'].encode('utf-8')).hexdigest()}


class CurrentNoticeHTTPTest(unittest.TestCase):
    def fixture(self, format, before):
        fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        fixture.photos.state['capabilities']['model_library'] = {'license_notice': {'ack': {'forms': ['object', 'list']}}}
        card = {'card_id': 'hf:fixture/detector', 'source': 'hf', 'format': format, 'runnable': True,
                'revision': 'before', 'license_notice': copy.deepcopy(before),
                'labels': ['LABEL_0'], 'label_map_suggestion': {'LABEL_0': 'pothole'}}
        if format == 'onnx': card['onnx'] = {'file': 'fixture.onnx'}
        fixture.bridge.state.update(concept='pothole', candidates=[card])
        raw = {'card_id': card['card_id'], 'concept': 'pothole',
               'consent': {'download': True, before['consent_key']: ack(before)}}
        if format == 'onnx': raw['file'] = 'fixture.onnx'
        return fixture, raw

    def test_current_server_revision_notice_survives_explicit_retry_for_both_formats(self):
        for format, new_kind in (('onnx', 'copyleft'), ('onnx', 'unclear'), ('safetensors', 'copyleft'), ('safetensors', 'unclear')):
            with self.subTest(format=format, new_kind=new_kind):
                before, after = notice(format), notice(format, kind=new_kind, revision='after')
                fixture, raw = self.fixture(format, before)
                fixture.error = {'code': 'consent_required', 'message': 'Current synthetic repository revision',
                                 'details': {'consent_key': after['consent_key'], 'notice': after}}
                fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
                self.assertEqual(len(fixture.posts()), 1)
                self.assertEqual(fixture.posts()[0][2]['consent'][before['consent_key']], ack(before))
                self.assertEqual(list(fixture.bridge._model_notices.values()), [after])
                raw['consent'] = {'download': True, after['consent_key']: ack(after)}; fixture.error = None
                fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
                self.assertEqual(len(fixture.posts()), 2)
                self.assertEqual(fixture.posts()[1][2]['consent'][after['consent_key']], ack(after))
                self.assertEqual(fixture.bridge.state['detectors'][0]['card_id'], 'hf:fixture/detector')
                self.assertFalse(fixture.bridge._uncertain)

    def test_safetensors_card_notice_is_known_on_first_post_for_both_license_kinds_and_languages(self):
        for kind in ('copyleft', 'unclear'):
            for language in ('ko', 'en'):
                with self.subTest(kind=kind, language=language):
                    before = notice('safetensors', kind)
                    fixture, raw = self.fixture('safetensors', before); ext._locale.set_language(language)
                    fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
                    self.assertEqual(len(fixture.posts()), 1)
                    self.assertEqual(fixture.posts()[0][2]['consent'][before['consent_key']], ack(before))
                    self.assertNotIn('file', fixture.posts()[0][2])
                    self.assertEqual(fixture.headers[0], language)
                    self.assertIsNone(fixture.bridge.state['error'])

    def test_new_notice_version_replaces_a_previous_kind_even_for_the_same_file_target(self):
        fixture = face.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        before, after = notice(), notice(kind='unclear')
        after['version'] = 'updated-notice-version'
        fixture.bridge._remember_model_notice(before); fixture.bridge._remember_model_notice(after)
        self.assertEqual(list(fixture.bridge._model_notices.values()), [after])

    def test_targetless_card_notice_is_replaced_by_the_bound_same_text_notice(self):
        before = notice(); del before['target']; after = notice()
        fixture, raw = self.fixture('onnx', before)
        fixture.error = {'code': 'consent_required', 'message': 'Synthetic chosen file notice',
                         'details': {'consent_key': after['consent_key'], 'notice': after}}
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(list(fixture.bridge._model_notices.values()), [after])
        raw['consent'][before['consent_key']] = ack(after); fixture.error = None
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.posts()[1][2]['consent'][after['consent_key']], ack(after))


class IdentityRefusalHTTPTest(unittest.TestCase):
    def setUp(self):
        self.fixture = removal.PersonRemovalRecoveryTest('test_closing_before_post_failure_still_reconciles_global_state_and_receipt')
        self.fixture.setUp(); self.addCleanup(self.fixture.tearDown)

    def test_refusal_global_and_open_window_use_requested_and_opening_languages(self):
        f = self.fixture
        for status, code in ((401, 'admin_token_required'), (403, 'loopback_only'), (409, 'command_conflict')):
            with self.subTest(status=status, code=code):
                ext._locale.set_language('en'); f.server.post_status = status
                f.server.error = {'code': code, 'message': 'PRIVATE NAME', 'details': {'token_file': '/PRIVATE/LOCAL/PATH'}}
                f.server.remove_from_list = False; f.server.post_seen.clear(); f.server.post_release.clear()
                f.bridge.openReferences(); f.wait(lambda: bool(f.bridge._dialogs)); dialog = next(iter(f.bridge._dialogs))
                card = dialog.findChild(QWidget, 'identity-reference-' + removal.PID)
                remove = card.findChildren(QPushButton)[-1]
                with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.Yes): remove.click()
                f.wait(f.server.post_seen.is_set)
                ext._locale.set_language('ko'); f.server.post_release.set()
                f.wait(lambda: not f.bridge._pending and f.bridge._command is None)
                expected = ext.identity_error_text({'code': code}, locale='en')
                self.assertEqual(dialog.findChild(QLabel, 'identity-reference-feedback').text(), expected)
                self.assertEqual(f.bridge.state['message'], expected)
                self.assertNotIn(_KO["text_1dc6bf20f697"], expected); self.assertNotIn('PRIVATE', f.bridge.getState())
                self.assertFalse(f.server.get_seen.is_set()); dialog.reject()

    def test_invalid_server_error_code_is_sanitized_before_callback_and_state(self):
        f = self.fixture; f.server.post_status = 409
        f.server.error = {'code': '../PRIVATE NAME', 'message': 'PRIVATE NAME', 'retryable': True}
        seen = []; f.bridge._request('POST', '/api/v1/identity/persons/' + removal.PID + '/remove', lambda _: None, {}, failed=seen.append)
        f.wait(f.server.post_seen.is_set); f.server.post_release.set()
        f.wait(lambda: not f.bridge._pending and f.bridge._command is None)
        self.assertEqual(seen, [{'code': 'command_failed', 'retryable': True}])
        self.assertEqual(f.bridge.state['error']['code'], 'command_failed'); self.assertNotIn('PRIVATE', f.bridge.getState())

    def test_unconfirmed_removal_without_list_or_cleanup_counts_has_one_no_replay_sentence(self):
        f = self.fixture
        for language, phrase in (('ko', _KO["text_32c158db2efe"]), ('en', 'The removal request will not be sent again automatically.')):
            with self.subTest(language=language):
                f.bridge._removal_failure_notice({'code': 'response_unconfirmed'}, locale=language)
                message = f.bridge.state['message']
                self.assertEqual(message.count(phrase), 1, message)


class NativeSettingsRefusalTest(unittest.TestCase):
    def test_identity_and_face_settings_distinguish_definite_refusal_from_uncertain_outcome(self):
        for face_mode in (False, True):
            for definitive in (False, True):
                with self.subTest(face_mode=face_mode, definitive=definitive):
                    f = face.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification')
                    f.setUp(); self.addCleanup(f.doCleanups)
                    ext._locale.set_language('en'); f.bridge._native_identity = lambda callback: callback('synthetic-token', copy.deepcopy(f.current))
                    failed = []
                    def request(method, path, callback, body=None, **kwargs):
                        if method == 'GET' and path.endswith('/terms'): callback({'terms': face.terms()})
                        elif method == 'POST': failed.append(kwargs['failed'])
                    f.bridge._request = request
                    if face_mode:
                        f.bridge.openFaceBlurSettings(); dialog = next(iter(f.bridge._dialogs))
                        dialog.findChild(QCheckBox, 'face-blur-app_target').setChecked(True)
                        dialog.findChild(QPushButton, 'face-blur-save').click()
                        feedback = dialog.findChild(QLabel, 'face-blur-feedback')
                    else:
                        f.bridge.openIdentitySettings(); dialog = next(iter(f.bridge._dialogs))
                        dialog.findChild(QSpinBox).setValue(8)
                        next(b for b in dialog.findChildren(QPushButton) if b.text() in (_KO["text_59aa86cd78a3"], 'Save settings')).click()
                        feedback = dialog.findChild(QLabel, 'identity-settings-feedback')
                    self.assertEqual(len(failed), 1)
                    ext._locale.set_language('ko'); f.bridge._failure_status = 401 if definitive else None
                    failed[0]({'code': 'admin_token_required'}); f.bridge._failure_status = None
                    if definitive: self.assertEqual(feedback.text(), ext.identity_error_text({'code': 'admin_token_required'}, locale='en'))
                    else: self.assertIn('not', feedback.text().lower())
                    dialog.reject()


class CollectionOpeningLanguageTest(unittest.TestCase):
    def test_collection_confirm_and_result_messages_keep_the_opening_language(self):
        for removed in (True, False):
            with self.subTest(removed=removed):
                f = face.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification')
                f.setUp(); self.addCleanup(f.doCleanups); ext._locale.set_language('en')
                identity = copy.deepcopy(f.current); identity.update(enabled=True, collect_enabled=True, persons=[])
                f.bridge._native_identity = lambda callback: callback('synthetic-token', identity)
                f.photos.setTaskOptions = lambda raw: None; f.bridge._identity_refresh = lambda: None
                image = QImage(32, 32, QImage.Format.Format_RGB32); image.fill(QColor('blue'))
                raw = QByteArray(); buffer = QBuffer(raw); buffer.open(QIODevice.OpenModeFlag.WriteOnly); image.save(buffer, 'JPEG'); buffer.close()
                candidate = {'candidate_id': 'candidate-a', 'faces': [{'face_index': 0, 'usable': True, 'px': 32}]}
                current = {'collection_id': 'collection-a', 'state': 'ready', 'candidates': [candidate]}
                def request(method, path, callback, body=None, **kwargs):
                    if path.endswith('/collect'): callback({'enabled': True, 'identity_enabled': True, 'limits': {}, 'providers': []})
                    elif path.endswith('/collections'): callback({'collections': [current]})
                    elif path.endswith('/candidates/candidate-a.jpg'): callback(bytes(raw))
                    elif path.endswith('/confirm'): callback({'person': {'person_id': 'person-a', 'references': []}, 'selected': 1, 'collection_removed': removed})
                    elif path.endswith('/discard'): callback({'discarded': 'collection-a', 'removal_incomplete': True})
                    else: callback({'collection': copy.deepcopy(current)})
                f.bridge._request = request; f.bridge.openCollections(); dialog = next(iter(f.bridge._dialogs))
                face.APP.processEvents(); listing = dialog.findChild(QComboBox, 'collection-list'); listing.setCurrentIndex(1)
                next(b for b in dialog.findChildren(QPushButton) if b.text() in (_KO["text_2bb2d631b210"], 'Review selected collection')).click()
                dialog.findChild(QPushButton, 'candidate-image-candidate-a').click()
                dialog.findChild(QComboBox, 'candidate-face-candidate-a').setCurrentIndex(1)
                dialog.findChild(QCheckBox, 'candidate-select-candidate-a').setChecked(True)
                dialog.findChild(QLineEdit, 'collection-label').setText('SYNTHETIC')
                ext._locale.set_language('ko'); questions = []
                def question(parent, title, body): questions.append(body); return ext.QMessageBox.StandardButton.Yes
                with patch.object(ext._inline, 'question', side_effect=question): dialog.findChild(QPushButton, 'collection-confirm').click()
                self.assertEqual(questions, [ext._locale.text('native.identity.confirm_selected', {'count': 1}, locale='en')])
                key = 'collection_registered' if removed else 'collection_remaining'
                self.assertEqual(dialog.findChild(QLabel, 'collection-progress').text(), ext._locale.text('native.identity.' + key, locale='en'))
                # Restore a selected collection and exercise its remaining-data message too.
                ext._locale.set_language('en'); listing.setCurrentIndex(1)
                next(b for b in dialog.findChildren(QPushButton) if b.text() in (_KO["text_2bb2d631b210"], 'Review selected collection')).click()
                ext._locale.set_language('ko')
                with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.Yes): dialog.findChild(QPushButton, 'collection-discard').click()
                self.assertEqual(dialog.findChild(QLabel, 'collection-progress').text(), ext._locale.text('native.identity.discard_remaining', locale='en'))
                dialog.reject()


if __name__ == '__main__': unittest.main()
