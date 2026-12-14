"""Approved native labels and private-free late removal notices.

UI checks use fake consent copy; receipt checks reuse the disposable loopback
server, with delayed responses and deliberately private error strings.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_terms_receipt_test.json").read_text(encoding="utf-8")
)

import copy
import json
import re
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_blur_settings_test as face_tests
import person_remove_recovery_test as recovery_tests
APP, terms, SID = face_tests.APP, face_tests.terms, recovery_tests.SID
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QLineEdit, QPushButton
import task_extensions as ext


def approved_copy(language):
    name = 'TERMS.ko.md' if language == 'ko' else 'TERMS.md'
    text = (Path(__file__).resolve().parents[2] / 'docs/public' / name).read_text()
    table = {int(index): value.strip() for index, value in re.findall(r'^\| A-([1-7]) \| ([^|]+)\|$', text.split('### A-1.', 1)[0], re.M)}
    first = text.split('### A-2.', 1)[1].split('### A-3.', 1)[0]
    cancel, agree = re.search(r'^\[([^\]]+)\] \[([^\]]+)\]$', first, re.M).groups()
    prompt = next(line for line in first.splitlines() if line.startswith((_KO["text_1644e5ed6d3b"], 'To confirm, type the confirmation phrase shown,')))
    phrase = re.search(r'\*\*(.+?)\*\*', prompt).group(1)
    prompt = prompt.replace('**', '').split('[__________]', 1)[0].rstrip()
    return {'names': table, 'cancel': cancel, 'agree': agree, 'prompt': prompt, 'phrase': phrase}


class ApprovedNativeConsentTest(unittest.TestCase):
    def setUp(self):
        self.fixture = face_tests.FaceBlurSettingsTest('test_open_and_unchanged_save_never_write_or_enable_identification')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_switch_names_match_approved_korean_and_english_appendix(self):
        fixture = self.fixture
        fields = ['identity-enabled', 'identity-realtime', 'identity-collect',
                  'identity-collected-realtime', 'identity-person-phrases']
        for language in ('ko', 'en'):
            expected = [approved_copy(language)['names'][index] for index in (1, 3, 2, 4, 5)]
            ext._locale.set_language(language)
            fixture.bridge._native_identity = lambda callback: callback('fixture-token', copy.deepcopy(fixture.current))
            fixture.bridge._request = lambda method, path, callback, **kwargs: callback({'terms': terms()})
            fixture.bridge.openIdentitySettings()
            dialog = next(iter(fixture.bridge._dialogs))
            with self.subTest(language=language):
                self.assertEqual([dialog.findChild(QCheckBox, name).text() for name in fields], expected)
                self.assertEqual(fixture.calls, [])
                self.assertFalse(fixture.current['enabled'])
            dialog.reject()

    def test_consent_buttons_prompt_and_verbatim_server_copy_keep_opening_language(self):
        for language in ('ko', 'en'):
            ext._locale.set_language(language)
            value = terms()
            value['consents']['collect']['typed'] = _KO["text_3fcac7aa34d1"]
            approved = approved_copy(language)
            expected_phrase = approved['phrase']
            expected_prompt = approved['prompt']
            def execute(dialog, owner):
                labels = [label.text() for label in dialog.findChildren(QLabel)]
                self.assertIn('SERVER INTRO', labels)
                self.assertIn('SERVER RESPONSIBILITY', labels)
                self.assertEqual(dialog.findChild(QPushButton, 'consent-accept').text(),
                                 approved['agree'])
                self.assertEqual(dialog.findChild(QPushButton, 'consent-cancel').text(),
                                 approved['cancel'])
                self.assertEqual(dialog.findChild(QLabel, 'consent-typed-prompt').text(), expected_prompt)
                self.assertEqual(dialog.findChild(QCheckBox, 'consent-checkbox').accessibleName(),
                                 value['consents']['collect']['checkbox'])
                field = dialog.findChild(QLineEdit, 'consent-typed')
                dialog.findChild(QCheckBox, 'consent-checkbox').setChecked(True)
                field.setText('i agree' if language == 'en' else _KO["text_07584e2b40c5"])
                self.assertFalse(dialog.findChild(QPushButton, 'consent-accept').isEnabled())
                field.setText(' ' + expected_phrase + ' ')
                self.assertTrue(dialog.findChild(QPushButton, 'consent-accept').isEnabled())
                ext._locale.set_language('en' if language == 'ko' else 'ko')
                self.assertEqual(dialog.findChild(QLabel, 'consent-typed-prompt').text(), expected_prompt)
                return QDialog.DialogCode.Rejected
            with self.subTest(language=language), patch.object(ext, 'bundled_terms', return_value=None), \
                    patch.object(ext._inline, 'exec_dialog', side_effect=execute):
                self.assertIsNone(ext.TaskExtensions._consent_dialog(self.fixture.parent, 'collect', value))

    def test_english_ui_cannot_substitute_english_confirmation_on_legacy_server(self):
        ext._locale.set_language('en')
        value = terms(); value.pop('typed_confirms')
        value['consents']['collect']['typed'] = _KO["text_3fcac7aa34d1"]
        def execute(dialog, owner):
            check = dialog.findChild(QCheckBox, 'consent-checkbox')
            field = dialog.findChild(QLineEdit, 'consent-typed')
            button = dialog.findChild(QPushButton, 'consent-accept')
            self.assertIn(_KO["text_3fcac7aa34d1"], dialog.findChild(QLabel, 'consent-typed-prompt').text())
            check.setChecked(True); field.setText('I agree'); self.assertFalse(button.isEnabled())
            field.setText(_KO["text_d444ac513118"]); self.assertFalse(button.isEnabled())
            field.setText(_KO["text_3fcac7aa34d1"]); self.assertTrue(button.isEnabled())
            return QDialog.DialogCode.Rejected
        with patch.object(ext, 'bundled_terms', return_value=None), patch.object(ext._inline, 'exec_dialog', side_effect=execute):
            self.assertIsNone(ext.TaskExtensions._consent_dialog(self.fixture.parent, 'collect', value))


class LateRemovalPublicNoticeTest(unittest.TestCase):
    def setUp(self):
        self.fixture = recovery_tests.PersonRemovalRecoveryTest('test_closing_before_post_failure_still_reconciles_global_state_and_receipt')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.fixture.server.error.update(message='PRIVATE PERSON NAME AND SOURCE URL',
                                         details={'runs_stopping': ['fixture-synthetic-run'],
                                                  'native_only': {'label': 'PRIVATE PERSON NAME AND SOURCE URL'}})

    def test_closed_window_failed_receipt_keeps_cleanup_and_stop_guidance_global_only(self):
        fixture = self.fixture
        dialog = fixture.open_and_remove(); dialog.reject(); APP.processEvents()
        fixture.server.post_release.set()
        fixture.wait(fixture.server.get_seen.is_set)
        fixture.complete_recovery()
        message = fixture.bridge.state['message']
        self.assertIn(_KO["text_8032fe487438"], message)
        self.assertIn(_KO["text_8191212b2b7b"], message)
        self.assertIn(_KO["text_5340fcc969bf"], message)
        self.assertNotIn(_KO["text_cb407a5e91ad"], message)
        self.assertNotIn('PRIVATE', fixture.bridge.getState())
        self.assertEqual(fixture.bridge.state['error']['code'], 'cleanup_incomplete')

    def test_restored_failed_command_without_dialog_callback_still_has_safe_global_notice(self):
        fixture = self.fixture
        command = {'command_id': 'fixture-restored-command', 'kind': 'identity.person_remove',
                   'server_instance_id': SID, 'origin_hash': fixture.bridge._identity_hash}
        fixture.server.command = {key: command[key] for key in ('command_id', 'kind', 'server_instance_id')}
        fixture.bridge._command = command; fixture.bridge._uncertain = True
        fixture.bridge._journal.write_text(json.dumps(command))
        fixture.bridge.checkCommand()
        fixture.wait(lambda: fixture.bridge._command is None and not fixture.bridge._pending)
        self.assertFalse(fixture.bridge._uncertain)
        self.assertFalse(fixture.bridge._journal.exists())
        self.assertIn(_KO["text_8032fe487438"], fixture.bridge.state['message'])
        self.assertIn(_KO["text_8191212b2b7b"], fixture.bridge.state['message'])
        self.assertNotIn('PRIVATE', fixture.bridge.getState())
        self.assertFalse(any(request[0] == 'POST' for request in fixture.server.requests))


if __name__ == '__main__':
    unittest.main()
