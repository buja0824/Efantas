"""Native assistant copy follows app language without changing execution authority."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_assistant_copy_test.json").read_text(encoding="utf-8")
)

import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel, QLineEdit, QWidget
from deploy.desktop_preview import (app_locale, assistant_api, assistant_credentials, assistant_local,
                                   assistant_protocol,
                                   assistant_mcp, llm_compatibility, local_llm_client,
                                   read_api, server_llm, sllm_client)


class NativeAssistantCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        saved = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', saved)

    def test_errors_follow_language_after_module_import(self):
        calls = [lambda: assistant_credentials.read_profile('unused', 'invalid'),
                 lambda: assistant_local.capabilities({}),
                 lambda: read_api.api_origin('https://remote.invalid')]
        for language in ('ko', 'en', 'ko'):
            app_locale.set_language(language)
            for invoke in calls:
                with self.assertRaises(ValueError) as caught:
                    invoke()
                text = str(caught.exception)
                if language == 'ko': self.assertRegex(text, _KO["text_f0dae71f5626"])
                else: self.assertNotRegex(text, _KO["text_f0dae71f5626"])

    def test_static_advice_and_measurement_tables_translate_at_call_time(self):
        records = [{'provider': 'openai', 'model': 'fixture-model', 'level': 'verified'}]
        status = {'effective': {'query_compile': {'profile': 'local'}}, 'local': {'ready': False},
                  'hints': [{'kind': 'quota'}], 'credentials': {'source': {'key': {'kind': 'environment'}}}}
        original = copy.deepcopy(status)
        for language in ('ko', 'en', 'ko'):
            app_locale.set_language(language)
            texts = [sllm_client.advice({'code': 'port_in_use'})['action'],
                     llm_compatibility.model_choices(records, 'openai')[0][1],
                     server_llm.summary(status)['message'], server_llm.summary(status)['hints'][0]]
            for text in texts:
                if language == 'ko': self.assertRegex(text, _KO["text_f0dae71f5626"])
                else: self.assertNotRegex(text, _KO["text_f0dae71f5626"])
            self.assertEqual(status, original)
            self.assertEqual(sllm_client.advice({'code': 'port_in_use'})['code'], 'port_in_use')

    def test_mcp_authority_uses_state_code_not_a_translated_status(self):
        reader = assistant_mcp.McpReader()
        self.addCleanup(reader.close)
        reader.tools = {'get_status'}
        calls = []
        reader._rpc = lambda *args: calls.append(args)
        for language in ('ko', 'en'):
            app_locale.set_language(language)
            reader.state_code = 'ready'
            reader.status = app_locale.text('assistant.mcp.ready')
            reader.call('get_status', lambda _: None)
        self.assertEqual(len(calls), 2)
        reader.state_code = 'disconnected'
        reader.status = app_locale.text('assistant.mcp.ready')
        answers = []
        reader.call('get_status', answers.append)
        self.assertEqual(len(calls), 2)
        self.assertIn('error', answers[0])

    def test_english_progress_source_and_legacy_korean_both_translate(self):
        with tempfile.TemporaryDirectory() as directory:
            client = local_llm_client.LocalLLMClient(None, directory)
            self.addCleanup(client.close)
            client._request = lambda *_a, **_kw: self.fail('No request is authorized')
            # Older clients sent these Korean sentences; the catalog keeps them byte for byte to recognise them.
            legacy = _KO['legacy_progress_sources']
            prefix = 'native.local_llm.progress_source.'
            self.assertEqual({key[len(prefix):]: row['ko'] for key, row in app_locale.catalog()['messages'].items()
                              if key.startswith(prefix)}, legacy)
            for code in local_llm_client.PROGRESS_MESSAGES:
                values = {'freed_mb': 0.0} if code == 'removed' else {}
                client._progress(code, **values)
                packet = copy.deepcopy(client.state)
                self.assertEqual(packet['message_presentation']['source_language'], 'en')
                self.assertNotRegex(packet['message'], _KO["text_f0dae71f5626"])
                for source_language in ('en', 'ko', 'legacy'):
                    view = copy.deepcopy(packet['message_presentation'])
                    if source_language != 'en':
                        raw = legacy[code].format(**values)
                        packet['message'] = view['source'] = raw
                    if source_language == 'legacy': view.pop('source_language')
                    else: view['source_language'] = source_language
                    packet['message_presentation'] = view
                    before = copy.deepcopy(packet)
                    for language in ('ko', 'en'):
                        self.assertEqual(local_llm_client.progress_text(packet, language),
                                         app_locale.text('local_models.progress.' + code, values, locale=language))
                    self.assertEqual(packet, before)
            self.assertFalse(client.busy)
            self.assertIsNone(client.command)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_open_dialog_status_and_validation_keep_opening_language(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = QWidget()
            self.addCleanup(parent.close)
            client = assistant_api.AssistantClient(assistant_protocol, assistant_mcp.McpReader,
                                                  parent, setup_path=Path(directory) / 'paths.json')
            self.addCleanup(client.close)
            client.refreshServer = lambda: None
            client.refreshLocalAssistant = lambda: None
            with patch.object(assistant_api._compatibility, 'load_registry', return_value=[]), \
                 patch.object(assistant_api._inline, 'present_dialog'):
                for language, other in (('ko', 'en'), ('en', 'ko')):
                    app_locale.set_language(language)
                    client.mcp.state_code = 'ready'
                    client.mcp.status = app_locale.text('assistant.mcp.ready', locale=other)
                    client.openSettings()
                    dialog = client.dialog
                    label = dialog.findChild(QLabel, 'mcp-current-status')
                    self.assertEqual(label.text(), app_locale.text('native.llm_connection.mcp_status_connected', locale=language))
                    app_locale.set_language(other)
                    client.mcp.state_code = 'disconnected'
                    client.mcp.changed.emit()
                    self.assertEqual(label.text(), app_locale.text('native.llm_connection.mcp_status_off', locale=language))
                    client.mcp.state_code = 'error'
                    client.mcp.status = _KO["text_71e348b85b5e"]
                    client.mcp.changed.emit()
                    self.assertEqual(label.text(), _KO["text_71e348b85b5e"])
                    # A new connection starts from the provider's default model; empty it to reach the model check.
                    dialog.findChild(QLineEdit, 'chat-model').clear()
                    dialog.findChild(QDialogButtonBox).accepted.emit()
                    self.assertEqual(dialog.findChild(QLabel, 'llm-connection-error').text(),
                                     app_locale.text('native.llm_connection.invalid_profile', locale=language))
                    self.assertIs(client.dialog, dialog)
                    dialog.reject()

    def test_unknown_language_missing_legacy_data_and_changed_raw_remain_original(self):
        raw = local_llm_client.PROGRESS_MESSAGES['installing']
        good = {'message': raw, 'message_presentation': {'key': 'local_models.progress.installing',
                'source': raw, 'values': {}, 'source_language': 'en'}}
        variants = []
        for invalid in (None, '', 'ja', 'EN', 1, [], {}):
            value = copy.deepcopy(good); value['message_presentation']['source_language'] = invalid; variants.append(value)
        for field, invalid in [('source', 'different'), ('values', {'unexpected': 1}), ('key', 'local_models.progress.future')]:
            value = copy.deepcopy(good); value['message_presentation'][field] = invalid; variants.append(value)
        value = copy.deepcopy(good); value['message'] += ' changed'; variants.append(value)
        for value in variants:
            original = copy.deepcopy(value)
            self.assertEqual(local_llm_client.progress_text(value, 'ko'), value['message'])
            self.assertEqual(value, original)
        legacy = copy.deepcopy(good); legacy['message_presentation'].pop('source_language')
        with patch.object(local_llm_client._locale, 'catalog', return_value={'messages': {}}):
            self.assertEqual(local_llm_client.progress_text(legacy, 'en'), legacy['message'])


if __name__ == '__main__':
    unittest.main()
