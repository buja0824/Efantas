"""App-owned progress copy; no server, inference, account, or model is used."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_photo_copy_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.app_locale import set_language
from deploy.desktop_preview.photo_tasks import PhotoTasks, _ui

ROOT = Path(__file__).resolve().parents[2]


class NativePhotoCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.input = json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']['inputs.register_path']['body']['data']['input']

    def tearDown(self):
        set_language('ko')

    def test_native_copy_uses_current_app_language_and_formats_values(self):
        for language in ('ko', 'en', 'ko', 'en'):
            set_language(language)
            title = _ui('file_picker', _KO["text_8f907b3e50b0"])
            self.assertEqual(title, 'Choose a file to analyze' if language == 'en' else _KO["text_8f907b3e50b0"])
            text = _ui('input_registered', _KO["text_3ef9cc2607af"], {'kind': 'fixture-kind'})
            self.assertIn('fixture-kind', text)
            self.assertNotIn('{kind}', text)

    def test_received_input_copy_changes_language_without_changing_input_or_approval(self):
        for language in ('ko', 'en'):
            set_language(language)
            with tempfile.TemporaryDirectory() as folder:
                client = PhotoTasks(None, folder)
                try:
                    client._request = lambda *args, **kwargs: self.fail('Unexpected network request')
                    sentinels = {'task': {'task_id': 'kept-task'}, 'plan': {'plan_id': 'kept-plan', 'plan_revision': 1},
                                 'run': {'run_id': 'kept-run'}, 'task_confirmed': True, 'plan_confirmed': True}
                    client.state.update(deepcopy(sentinels))
                    client._approval = ('kept-task', 'kept-plan', 1, client.state['server_instance_id'], client._epoch)
                    incoming = deepcopy(self.input)
                    client._input_received({'input': incoming})
                    self.assertEqual(client.state['input'], self.input)
                    self.assertEqual(incoming, self.input)
                    self.assertEqual({key: client.state[key] for key in sentinels}, sentinels)
                    self.assertEqual(client.state['phase'], 'request')
                    self.assertIn('registered. Enter a request.' if language == 'en' else _KO["text_b9c297de5b08"], client.state['message'])
                    self.assertIsNone(client.state['pending_command'])
                finally:
                    client.close()

    def test_error_received_from_a_server_is_never_translated_by_content(self):
        set_language('en')
        with tempfile.TemporaryDirectory() as folder:
            client = PhotoTasks(None, folder)
            try:
                original = _KO["text_a2873a909778"]
                details = {'provider': 'fixture', 'path': _KO["text_cd5e58e7f1f1"], 'code': 'keep-raw'}
                client._error('fixture_server_error', original, details=details)
                self.assertEqual(client.state['error']['message'], original)
                self.assertEqual(client.state['error']['details'], details)
                self.assertEqual(client.state['message'], original)
            finally:
                client.close()


if __name__ == '__main__':
    unittest.main()
