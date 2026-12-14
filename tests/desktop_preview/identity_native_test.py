"""Required native model acknowledgments and recoverable face-model guidance."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "identity_native_test.json").read_text(encoding="utf-8")
)

import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_blur_settings_test as face
import task_extensions_model_registration_test as registration
from PySide6.QtWidgets import QLabel, QPushButton
import task_extensions as ext


def notice(kind='copyleft', *, file_license=None):
    return {'version': 'fixture-v1', 'kind': kind, 'consent_key': 'license_notice_' + kind,
            'license': 'AGPL-3.0' if kind == 'copyleft' else 'unknown', 'file_license': file_license,
            'target': {'hf_id': 'fixture/identity-notice', 'revision': 'fixture-revision', 'file': 'fixture.onnx'},
            'text': _KO["text_79b74be7fcb3"] + str(file_license)}


def ack(value):
    return {'version': value['version'], 'target': copy.deepcopy(value['target']),
            'text_sha256': hashlib.sha256(value['text'].encode('utf-8')).hexdigest()}


class RequiredModelAckTest(unittest.TestCase):
    def fixture(self):
        value = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
        value.setUp(); self.addCleanup(value.doCleanups)
        value.photos.state['capabilities']['model_library'] = {'license_notice': {'ack': {'forms': ['object', 'list']}}}
        return value

    def test_every_stored_key_is_required_and_each_same_key_notice_stays_bound(self):
        before, after, other = notice(), notice(file_license='AGPL-3.0+'), notice('unclear')
        notices = [before, after, other]
        complete = {'download': True, before['consent_key']: [ack(before), ack(after)], other['consent_key']: ack(other)}
        for missing in ({'download': True}, {k: v for k, v in complete.items() if k != other['consent_key']},
                        {k: v for k, v in complete.items() if k != before['consent_key']}):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                ext._model_options({'consent': missing}, notices=notices, download=True, ack_forms=['object', 'list'])
        body = ext._model_options({'consent': complete}, notices=notices, download=True, ack_forms=['object', 'list'])
        self.assertEqual(body['consent'], complete)
        with self.assertRaises(ValueError):
            ext._model_options({'consent': {**complete, before['consent_key']: ack(before)}},
                               notices=notices, download=True, ack_forms=['object', 'list'])

    def test_direct_native_install_without_known_card_notice_never_posts(self):
        for format in ('onnx', 'safetensors'):
            with self.subTest(format=format):
                fixture = self.fixture(); original = notice()
                if format == 'safetensors': original['target']['file'] = 'model.safetensors'
                card = {'card_id': 'hf:fixture/identity-notice', 'source': 'hf', 'format': format,
                        'runnable': True, 'license_notice': copy.deepcopy(original),
                        'labels': ['LABEL_0'], 'label_map_suggestion': {'LABEL_0': 'pothole'}}
                if format == 'onnx': card['onnx'] = {'file': 'fixture.onnx'}
                fixture.bridge.state.update(candidates=[card], concept='pothole')
                raw = {'card_id': card['card_id'], 'concept': 'pothole', 'consent': {'download': True}}
                if format == 'onnx': raw['file'] = 'fixture.onnx'
                fixture.bridge.installModel(json.dumps(raw)); face.APP.processEvents()
                self.assertEqual(fixture.posts(), [])
                self.assertEqual((fixture.bridge.state.get('error') or {}).get('code'), 'invalid_install')
                raw['consent'][original['consent_key']] = ack(original)
                fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
                self.assertEqual(len(fixture.posts()), 1)
                self.assertEqual(fixture.posts()[0][2]['consent'][original['consent_key']], ack(original))

    def test_server_file_retry_requires_its_stored_notice_without_auto_replay(self):
        fixture = self.fixture(); original = notice()
        original['target'] = {'sha256': 'a' * 64}
        fixture.error = {'code': 'consent_required', 'message': original['text'],
                         'details': {'consent_key': original['consent_key'], 'notice': copy.deepcopy(original)}}
        fixture.register(); fixture.finish()
        self.assertEqual(len(fixture.posts()), 1)
        fixture.error = None
        fixture.register(); face.APP.processEvents()
        self.assertEqual((fixture.bridge.state.get('error') or {}).get('code'), 'invalid_install')
        self.assertEqual(len(fixture.posts()), 1)
        fixture.register(consent={'register': True, original['consent_key']: ack(original)}); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.posts()[1][2]['consent'][original['consent_key']], ack(original))

    def test_unadvertised_legacy_contract_preserves_optional_boolean_notice_behavior(self):
        self.assertEqual(ext._model_options({'consent': {'download': True}}, notices=[notice()]),
                         {'consent': {'download': True}})
        self.assertEqual(ext._model_options({'consent': {'download': True, 'license_notice_copyleft': True}},
                                          notices=[notice()])['consent']['license_notice_copyleft'], True)


class MissingFaceModelTest(unittest.TestCase):
    def fixture(self):
        fixture = face.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        fixture.photos.state['reference_input'] = {'input_id': 'reference-input', 'kind': 'image'}
        return fixture

    def test_missing_face_models_disable_only_reference_add_controls(self):
        for readiness in (False, True, None):
            for language in ('ko', 'en'):
                with self.subTest(readiness=readiness, language=language):
                    fixture = self.fixture(); ext._locale.set_language(language)
                    status = copy.deepcopy(fixture.current)
                    status.update(enabled=True, persons=[{'person_id': 'person-a', 'references': []}])
                    status['models'] = {} if readiness is None else {'ready': readiness}
                    status['face_blur']['detector_ready'] = True  # A blur-only detector is insufficient.
                    calls = []
                    fixture.bridge._request = lambda method, path, callback, **kwargs: calls.append((method, path))
                    fixture.bridge._native_identity = lambda callback: callback('synthetic-token', copy.deepcopy(status))
                    fixture.bridge.openReferences(); dialog = next(iter(fixture.bridge._dialogs))
                    card = dialog.findChild(ext.QWidget, 'identity-reference-person-a')
                    add = dialog.findChild(QPushButton, 'identity-reference-add-person-a') or card.findChildren(QPushButton)[1]
                    add_new = dialog.findChild(QPushButton, 'identity-reference-add-new') or next(b for b in dialog.findChildren(QPushButton) if not card.isAncestorOf(b))
                    self.assertEqual(add.isEnabled(), readiness is not False)
                    self.assertEqual(add_new.isEnabled(), readiness is not False)
                    feedback = dialog.findChild(QLabel, 'identity-reference-feedback').text()
                    if readiness is False:
                        expected = ext.identity_error_text({'code': 'model_artifact_missing'}, locale=language)
                        self.assertEqual(feedback, expected)
                        self.assertEqual(add.toolTip(), expected); self.assertEqual(add_new.toolTip(), expected)
                    else: self.assertEqual(feedback, '')
                    fixture.bridge._reference_add(dialog, 'synthetic-token')
                    self.assertEqual(len(calls), int(readiness is not False))
                    if calls: self.assertTrue(calls[0][1].startswith('/api/v1/identity/faces?'))
                    self.assertTrue(card.findChildren(QPushButton)[-1].isEnabled())  # Removal is still available.
                    dialog.reject()

    def test_actual_face_query_409_is_safe_and_localized_even_when_model_disappears_after_open(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language):
                fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
                fixture.setUp(); self.addCleanup(fixture.doCleanups)
                ext._locale.set_language(language)
                fixture.photos.state['reference_input'] = {'input_id': 'reference-input', 'kind': 'image'}
                status = {'enabled': True, 'models': {'ready': True}, 'persons': []}
                fixture.bridge._native_identity = lambda callback: callback('synthetic-token', copy.deepcopy(status))
                def do_get(handler):
                    fixture.requests.append(('GET', handler.path, None))
                    handler.reply(409, error={'code': 'model_artifact_missing', 'message': 'PRIVATE /MODEL/PATH'})
                fixture.server.RequestHandlerClass.do_GET = do_get
                fixture.bridge.openReferences(); dialog = next(iter(fixture.bridge._dialogs))
                add = dialog.findChild(QPushButton, 'identity-reference-add-new') or dialog.findChildren(QPushButton)[0]
                self.assertTrue(add.isEnabled()); add.click()
                fixture.wait(lambda: any(row[1].startswith('/api/v1/identity/faces?') for row in fixture.requests))
                fixture.wait(lambda: not fixture.bridge._pending)
                expected = ext.identity_error_text({'code': 'model_artifact_missing'}, locale=language)
                self.assertIn(_KO["text_eb44c2b3323d"] if language == 'ko' else 'face model', expected)
                self.assertEqual(fixture.bridge.state['error']['message'], expected)
                self.assertEqual(dialog.findChild(QLabel, 'identity-reference-feedback').text(), expected)
                self.assertFalse(add.isEnabled())
                self.assertNotIn('PRIVATE', fixture.bridge.getState())
                reads = len(fixture.requests)
                fixture.bridge._reference_add(dialog, 'synthetic-token'); face.APP.processEvents()
                self.assertEqual(len(fixture.requests), reads)
                self.assertFalse(fixture.posts()); dialog.reject()

    def test_only_actual_source_key_error_is_registered(self):
        self.assertIn('source_needs_key', ext.IDENTITY_ERROR_TEXT)
        self.assertNotIn('model_source_needs_key', ext.IDENTITY_ERROR_TEXT)


if __name__ == '__main__': unittest.main()
