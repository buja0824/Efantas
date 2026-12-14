"""Privacy, refusal guidance, native Terms groups and bound model notices."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "identity_license_test.json").read_text(encoding="utf-8")
)

import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_blur_settings_test as face_tests
import person_remove_recovery_test as removal
import task_extensions_model_registration_test as registration
from PySide6.QtWidgets import QCheckBox, QDialog, QLineEdit, QPushButton
import task_extensions as ext

BEFORE = {'version': '2026-10-24', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
          'license': 'AGPL-3.0', 'file_license': None,
          'target': {'hf_id': 'fixture/detector', 'revision': 'fixture_v1', 'file': 'fixture.onnx'},
          'text': _KO["text_ace11ffd1dd2"]}
AFTER = {**BEFORE, 'file_license': 'AGPL-3.0+', 'text': _KO["text_abf7303fb0d9"]}


def ack(notice):
    return {'version': notice['version'], 'target': copy.deepcopy(notice['target']),
            'text_sha256': hashlib.sha256(notice['text'].encode('utf-8')).hexdigest()}


class NativeLicenseBoundaryTest(unittest.TestCase):
    def test_bound_ack_is_exact_and_keeps_both_same_key_notices(self):
        expected = [ack(BEFORE), ack(AFTER)]
        body = ext._model_options({'consent': {BEFORE['consent_key']: expected}},
                                  notices=[BEFORE, AFTER], ack_forms=['object', 'list'])
        self.assertEqual(body['consent'][BEFORE['consent_key']], expected)
        for bad in (True, expected[:1], [{**expected[0], 'text_sha256': '0' * 64}, expected[1]],
                    [{**expected[0], 'target': {'sha256': 'a' * 64}}, expected[1]],
                    [{**expected[0], 'version': 'old'}, expected[1]],
                    [{**expected[0], 'future': 'unrecognized'}, expected[1]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ext._model_options({'consent': {BEFORE['consent_key']: bad}}, notices=[BEFORE, AFTER], ack_forms=['object', 'list'])
        self.assertEqual(ext._model_options({'consent': {BEFORE['consent_key']: True}}, notices=[BEFORE])['consent'], {BEFORE['consent_key']: True})
        with self.assertRaises(ValueError):
            ext._model_options({'consent': {BEFORE['consent_key']: expected}}, notices=[BEFORE, AFTER], ack_forms=['object'])

    def test_capability_shapes_are_checked_before_get_and_emit_does_not_crash(self):
        fixture = face_tests.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification'); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for value in (None, [], 'bad', {'model_library': 'bad'}, {'model_library': ['bad']},
                      {'model_library': {'license_notice': 'bad'}}, {'model_library': {'license_notice': {'ack': []}}}):
            with self.subTest(value=value):
                self.assertEqual(ext.model_ack_forms(value), [])
                fixture.photos.state['capabilities'] = value; fixture.bridge._emit()
                self.assertEqual(fixture.bridge.state['model_ack_forms'], [])
        self.assertEqual(ext.model_ack_forms({'model_library': {'license_notice': {'ack': {'forms': ['list', 'object', 'true', 'future']}}}}), ['object', 'list'])

    def test_execution_is_validated_and_private_unknown_fields_are_not_exported(self):
        for device, provider in (('cpu', 'CPUExecutionProvider'), ('cuda', 'CUDAExecutionProvider')):
            value = {'device': device, 'provider': provider, 'basis': 'expected', 'private': 'DO NOT EXPOSE'}
            actual = ext.model_card({'card_id': 'file:fixture', 'execution': value})['execution']
            self.assertEqual(actual, {key: value[key] for key in ('device', 'provider', 'basis')})
        self.assertEqual(ext.model_card({'card_id': 'file:fixture', 'execution': {'device': None, 'provider': None, 'basis': 'unavailable'}})['execution']['basis'], 'unavailable')
        for value in ([], 'cuda', {'device': 'cuda', 'provider': 'CPUExecutionProvider', 'basis': 'expected'},
                      {'device': 'cpu', 'provider': 'CPUExecutionProvider', 'basis': 'unavailable'}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ext.model_card({'card_id': 'file:fixture', 'execution': value})

    def test_notice_version_change_discards_obsolete_copy_instead_of_requiring_both(self):
        fixture = face_tests.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification'); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.bridge._remember_model_notice(BEFORE); fixture.bridge._remember_model_notice(AFTER)
        self.assertEqual(len(fixture.bridge._model_notices), 2)
        replacement = {**BEFORE, 'version': 'updated-version'}
        fixture.bridge._remember_model_notice(replacement)
        self.assertEqual(list(fixture.bridge._model_notices.values()), [replacement])

    def test_identity_reference_and_collection_windows_pin_their_opening_language(self):
        fixture = face_tests.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification'); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.bridge._native_identity = lambda callback: callback('synthetic-token', copy.deepcopy(fixture.current))
        fixture.bridge._request = lambda *args, **kwargs: None
        for opened in (fixture.bridge.openIdentitySettings, fixture.bridge.openReferences, fixture.bridge.openCollections):
            ext._locale.set_language('en'); opened(); dialog = next(iter(fixture.bridge._dialogs))
            ext._locale.set_language('ko')
            self.assertEqual(dialog.property('efantas_language'), 'en')
            self.assertEqual(ext._inline.dialog_language(dialog), 'en')
            captured = []
            def execute(consent, owner):
                captured.append(consent.findChild(QPushButton, 'consent-accept').text())
                return QDialog.DialogCode.Rejected
            with patch.object(ext._inline, 'exec_dialog', side_effect=execute):
                self.assertIsNone(ext.TaskExtensions._consent_dialog(dialog, 'identity', face_tests.terms()))
            self.assertEqual(captured, ['Agree and turn on']); dialog.reject()


class RemovalHTTPRegressionTest(unittest.TestCase):
    def setUp(self):
        self.fixture = removal.PersonRemovalRecoveryTest('test_closing_before_post_failure_still_reconciles_global_state_and_receipt')
        self.fixture.setUp(); self.addCleanup(self.fixture.tearDown)

    def test_sync_401_and_409_refusals_keep_specific_reason_and_do_not_reconcile(self):
        fixture = self.fixture
        for status, code, phrase in ((401, 'admin_token_required', _KO["text_60e93911060f"]), (409, 'loopback_only', _KO["text_852fa472c56c"]), (409, 'command_conflict', _KO["text_c8d980e98ce1"])):
            fixture.server.post_status = status; fixture.server.error = {'code': code, 'message': 'PRIVATE NAME', 'details': {'token_file': '/PRIVATE/PATH'}}
            fixture.server.remove_from_list = False; fixture.server.post_seen.clear(); fixture.server.post_release.clear()
            dialog = fixture.open_and_remove(); fixture.server.post_release.set()
            fixture.wait(lambda: not fixture.bridge._pending and fixture.bridge._command is None)
            self.assertIn(phrase, fixture.bridge.state['message'])
            self.assertNotIn(_KO["text_b5277ec20a8e"], fixture.bridge.state['message'])
            self.assertEqual(fixture.bridge.state['error']['code'], code)
            self.assertNotIn('PRIVATE', fixture.bridge.getState())
            self.assertFalse(fixture.server.get_seen.is_set())
            dialog.reject(); fixture.server.post_seen.clear()

    def test_sync_private_4xx_and_5xx_callbacks_never_receive_message_or_unknown_fields(self):
        fixture = self.fixture
        for status in (409, 500):
            fixture.server.post_status = status; fixture.server.post_seen.clear(); fixture.server.post_release.clear()
            fixture.server.error = {'code': 'synthetic_failure', 'message': 'PRIVATE NAME', 'retryable': False,
                                    'details': {'runs_stopping': ['synthetic-run'], 'token_file': '/PRIVATE/PATH'}, 'future': 'PRIVATE'}
            failures = []
            fixture.bridge._request('POST', '/api/v1/identity/persons/' + removal.PID + '/remove', lambda _: None, {}, failed=failures.append)
            fixture.wait(fixture.server.post_seen.is_set); fixture.server.post_release.set()
            fixture.wait(lambda: not fixture.bridge._pending and fixture.bridge._command is None)
            self.assertTrue(failures)
            for error in failures:
                self.assertEqual(set(error), {'code', 'retryable', 'details'})
                self.assertEqual(error['details']['runs_stopping'], ['synthetic-run'])
            self.assertNotIn('PRIVATE', fixture.bridge.getState())

    def test_closed_404_reconciles_removed_reference_and_single_no_replay_notice(self):
        fixture = self.fixture
        fixture.server.post_status = 404; fixture.server.cleanup_files = 0
        fixture.server.error = {'code': 'identity_reference_not_found'}
        dialog = fixture.open_and_remove(); dialog.reject(); fixture.server.post_release.set()
        fixture.wait(fixture.server.get_seen.is_set); fixture.server.get_release.set()
        fixture.wait(lambda: not fixture.bridge._pending)
        self.assertEqual(fixture.bridge.state['identity']['persons'], [])
        self.assertIsNone(fixture.photos.state['task_options']['identity'])
        self.assertIn(_KO["text_0c86416814fb"], fixture.bridge.state['message'])
        self.assertEqual(fixture.bridge.state['message'].count(_KO["text_32c158db2efe"]), 1)
        self.assertFalse(fixture.bridge._uncertain)

    def test_closed_500_reconciliation_keeps_listed_person_and_global_stop_cleanup_message(self):
        fixture = self.fixture
        fixture.server.remove_from_list = False
        dialog = fixture.open_and_remove(); dialog.reject(); fixture.server.post_release.set()
        fixture.wait(fixture.server.get_seen.is_set); fixture.server.get_release.set()
        fixture.wait(lambda: fixture.bridge._command is None and not fixture.bridge._pending)
        self.assertEqual(fixture.bridge.state['identity']['persons'][0]['person_id'], removal.PID)
        self.assertEqual(fixture.photos.state['task_options']['identity'], removal.PID)
        self.assertIn(_KO["text_cef182ed1e10"], fixture.bridge.state['message'])
        self.assertIn(_KO["text_8032fe487438"], fixture.bridge.state['message'])
        self.assertIn(_KO["text_8191212b2b7b"], fixture.bridge.state['message'])
        self.assertEqual(fixture.bridge.state['message'].count(_KO["text_32c158db2efe"]), 1)
        self.assertEqual(sum(row[0] == 'POST' for row in fixture.server.requests), 1)


class BoundModelHTTPTest(unittest.TestCase):
    def test_hf_pre_and_post_file_notices_are_both_bound_on_explicit_retry(self):
        fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        fixture.photos.state['capabilities']['model_library'] = {'license_notice': {'ack': {'forms': ['object', 'list', 'true']}}}
        fixture.bridge.state.update(concept='pothole', candidates=[{'card_id': 'hf:fixture/detector', 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'revision': 'fixture_v1', 'license_notice': copy.deepcopy(BEFORE)}])
        raw = {'card_id': 'hf:fixture/detector', 'concept': 'pothole', 'file': 'fixture.onnx',
               'consent': {'download': True, BEFORE['consent_key']: ack(BEFORE)}}
        fixture.error = {'code': 'consent_required', 'message': 'SYNTHETIC POST-FILE NOTICE',
                         'details': {'consent_key': AFTER['consent_key'], 'notice': copy.deepcopy(AFTER)}}
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(len(fixture.bridge.state['model_review']['notices']), 2)
        self.assertEqual(len(fixture.posts()), 1)
        raw['consent'][BEFORE['consent_key']] = [ack(BEFORE), ack(AFTER)]
        fixture.error = None; fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.posts()[1][2]['consent'][BEFORE['consent_key']], [ack(BEFORE), ack(AFTER)])
        self.assertEqual(fixture.bridge.state['detectors'][0]['card_id'], 'hf:fixture/detector')
        self.assertFalse(fixture.bridge._uncertain)

    def test_other_onnx_file_retry_cannot_be_overwritten_by_default_file_candidate_notice(self):
        fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        fixture.photos.state['capabilities']['model_library'] = {'license_notice': {'ack': {'forms': ['object', 'list', 'true']}}}
        fixture.bridge.state.update(concept='pothole', candidates=[{'card_id': 'hf:fixture/detector', 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'revision': 'fixture_v1', 'onnx': {'file': 'fixture.onnx'}, 'license_notice': copy.deepcopy(BEFORE)}])
        selected = copy.deepcopy(AFTER); selected['target']['file'] = 'other.onnx'
        fixture.error = {'code': 'consent_required', 'message': 'SYNTHETIC SELECTED FILE NOTICE',
                         'details': {'consent_key': selected['consent_key'], 'notice': selected}}
        raw = {'card_id': 'hf:fixture/detector', 'concept': 'pothole', 'file': 'other.onnx', 'consent': {'download': True}}
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(list(fixture.bridge._model_notices.values()), [selected])
        self.assertNotIn(BEFORE['consent_key'], fixture.posts()[0][2]['consent'])
        fixture.error = None; raw['consent'][selected['consent_key']] = ack(selected)
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.posts()[1][2]['consent'][selected['consent_key']], ack(selected))
        self.assertFalse(fixture.bridge._uncertain)


if __name__ == '__main__':
    unittest.main()
