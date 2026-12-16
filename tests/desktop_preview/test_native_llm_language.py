"""KO/EN native LLM forms keep explicit actions and original server content."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "test_native_llm_language.json").read_text(encoding="utf-8")
)

import copy
import unittest

from PySide6.QtWidgets import QComboBox, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QTabWidget, QWidget

import inline_llm_connection_test as fixture


class NativeLLMLanguageTests(fixture.InlineLLMConnectionTests):
    def setUp(self):
        super().setUp()
        self.previous_language = self.connection._locale.language()
        self.connection._locale.set_language('ko')

    def tearDown(self):
        self.connection._locale.set_language(self.previous_language)
        super().tearDown()

    def english_panel(self, state=None, assistant_state=None):
        self.connection._locale.set_language('en')
        if state is not None:
            self.window.local_llm_client.state = copy.deepcopy(state)
        self.client.openLocalSettings()
        panel = self.client.dialog.findChild(QWidget, 'local-connection-panel')
        if assistant_state is not None:
            # Opening the real form begins a status refresh; publish the synthetic
            # response afterward rather than treating the pre-refresh state as ready.
            self.client.local_state = copy.deepcopy(assistant_state)
            panel.render_assistant()
        return panel

    def test_english_form_exposes_external_local_and_mcp_without_starting_models(self):
        panel = self.english_panel()
        dialog = self.client.dialog
        tabs = dialog.findChild(QTabWidget, 'llm-connection-method')
        self.assertEqual(dialog.windowTitle(), 'LLM connection')
        back = self.host.findChild(QPushButton, 'inline-native-back')
        self.assertEqual(back.text(), 'Back')
        self.assertEqual(back.accessibleName(), 'Cancel this form and go back')
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ['External API', 'Local LLM', 'App status (MCP)', 'How to connect'])
        self.assertEqual(panel.next_title.text(), '1. Connect a device')
        self.assertIn('this PC or another device', panel.next_action.text())
        self.assertEqual(panel.connection.text(), 'Open Device connection')
        self.assertEqual(panel.chat.text(), 'Chat')
        self.assertEqual(panel.analysis.text(), 'Result explanation')
        self.assertEqual(dialog.findChild(QLineEdit, 'chat-model').placeholderText(), 'Model ID')
        self.assertEqual(dialog.findChild(QLineEdit, 'chat-key').placeholderText(), 'Enter API key')
        self.assertEqual(dialog.findChild(QComboBox, 'chat-known-models').itemText(0),
                         'Enter a model ID or choose a tested model')
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])

    def test_both_languages_explain_the_observed_next_step_and_keep_errors_original(self):
        base = fixture.ready()
        cases = [
            ({'connection': 'unavailable'}, {}, [], [], _KO["text_dbbbda7750f6"], '1. Connect a device'),
            (base, {'supported': False, 'state': 'no_model'}, [], [], _KO["text_ece3b1de2165"], '2. Prepare a model'),
            (base, {'supported': True, 'ready': True}, [], [], _KO["text_6ad7f1f27db6"], '3. Connect the assistant'),
            (base, {'supported': True, 'ready': True}, ['chat'], ['chat'], _KO["text_9b9ae35b745d"], 'Local LLM connected'),
            ({**base, 'unresolved': True}, {}, [], [], _KO["text_76b1c0fa7a80"], '2. Check the preparation result'),
            ({**base, 'can_write': False}, {}, [], [], _KO["text_7b48954edb5d"], '2. Model preparation needs permission'),
        ]
        for state, local, selected, configured, ko, en in cases:
            for locale, heading in (('ko', ko), ('en', en)):
                with self.subTest(locale=locale, heading=heading):
                    result = self.connection.connection_guidance(state, local, selected, configured, locale)
                    self.assertEqual(result[0], heading)
                    self.assertTrue(result[1])
        original = _KO["text_201848392856"]
        for locale in ('ko', 'en'):
            self.assertEqual(self.connection.connection_guidance(
                {**base, 'error': {'message': original}}, {}, [], [], locale)[1], original)

    def test_english_metadata_labels_preserve_server_titles_license_and_fit(self):
        state = fixture.ready()
        model = state['overview']['models'][0]
        model.update(title=_KO["text_5484a39ea302"], license=_KO["text_98ade8e2fe86"])
        original_fit = model['fit']['label']
        panel = self.english_panel(state)
        self.assertEqual(panel.choice.currentText(), model['title'])
        self.assertIn('Model: ' + model['title'], panel.details.text())
        self.assertIn('File size: 2,000 MB', panel.details.text())
        self.assertIn('License: ' + model['license'], panel.details.text())
        self.assertIn('Compatibility: ' + original_fit, panel.details.text())
        self.assertEqual(panel.model_summary.text(), original_fit)
        self.assertEqual(panel.details_toggle.text(), 'Show model details')
        panel.details_toggle.click()
        self.assertEqual(panel.details_toggle.text(), 'Hide model details')
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])

    def test_async_updates_keep_open_form_language_and_selected_model(self):
        panel = self.english_panel(fixture.ready())
        panel.choice.setCurrentIndex(panel.choice.findData('fixture-large'))
        self.connection._locale.set_language('ko')
        self.window.local_llm_client.publish()
        self.assertEqual(panel.locale, 'en')
        self.assertEqual(panel.next_title.text(), '2. Prepare a model')
        self.assertEqual(panel.choice.currentData(), 'fixture-large')
        self.assertFalse(panel.apply.isEnabled())
        self.client.local_profiles = {'chat': {}}
        self.client.local_state = {'supported': True, 'state': 'loading', 'starts_on_request': True}
        panel.render_assistant()
        self.assertIn('The local model is loading', panel.assistant_status.text())
        panel.details_toggle.click()
        self.assertEqual(panel.details_toggle.text(), 'Hide model details')
        tabs = self.client.dialog.findChild(QTabWidget, 'llm-connection-method')
        tabs.setCurrentIndex(0)
        buttons = self.client.dialog.findChild(QDialogButtonBox)
        self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Ok).text(), 'Prepare connection')
        self.client.dialog.reject()
        self.client.openLocalSettings()
        self.assertEqual(self.client.dialog.windowTitle(), _KO["text_9ef4fc019ae3"])
        self.assertEqual(self.client.dialog.findChild(QWidget, 'local-connection-panel').locale, 'ko')

    def test_english_explicit_scope_actions_never_install_or_add_external_fallback(self):
        panel = self.english_panel(fixture.ready(), {'supported': True, 'ready': True, 'state': 'ready'})
        self.assertFalse(panel.chat_connect.isEnabled())
        configured = []

        def configure(chat, analysis):
            configured.append((chat, analysis))
            self.client.local_profiles = {scope: {} for scope, chosen in
                                          (('chat', chat), ('analysis', analysis)) if chosen}

        self.client.configureLocalScopes = configure
        panel.chat.click()
        self.assertTrue(panel.chat_connect.isEnabled())
        self.assertFalse(configured)
        panel.chat_connect.click()
        self.assertEqual(configured, [(True, False)])
        self.assertEqual(panel.next_title.text(), 'Local LLM connected')
        self.assertIn('Start a new conversation', panel.assistant_status.text())
        self.assertIn('never sent to an external API', panel.privacy.text())
        panel.chat.click()
        self.assertEqual(panel.chat_connect.text(), 'Disconnect local LLM')
        panel.chat_connect.click()
        self.assertEqual(configured[-1], (False, False))
        self.assertFalse(self.client.key)
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])

    def test_english_form_validation_keeps_key_native_and_does_not_configure(self):
        self.english_panel()
        dialog = self.client.dialog
        dialog.findChild(QTabWidget, 'llm-connection-method').setCurrentIndex(0)
        key = dialog.findChild(QLineEdit, 'chat-key')
        self.assertEqual(key.echoMode(), QLineEdit.EchoMode.Password)
        accept = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        # A new connection starts from the provider's default model; an emptied field is still refused.
        self.assertEqual(dialog.findChild(QLineEdit, 'chat-model').text(), 'gpt-6-luna')
        dialog.findChild(QLineEdit, 'chat-model').clear()
        accept.click()
        self.assertIn('Check the provider and model ID.', [label.text() for label in dialog.findChildren(QLabel)])
        dialog.findChild(QLineEdit, 'chat-model').setText('fixture-model')
        accept.click()
        self.assertIn('Enter a valid API key.', [label.text() for label in dialog.findChildren(QLabel)])
        self.assertIs(self.client.dialog, dialog)
        self.assertFalse(self.client.key)

    def test_english_progress_and_cancellation_follow_observed_job_permissions(self):
        state = {**fixture.ready(), 'can_cancel': True, 'job': {
            'kind': 'local_llm', 'running': True, 'stage': 'download', 'progress': {'pct': 27}}}
        panel = self.english_panel(state)
        self.assertEqual(panel.progress.format(), 'Current file: %p%')
        self.assertEqual(panel.progress.value(), 27)
        self.assertEqual(panel.cancel.text(), 'Cancel installation')
        panel.cancel.click()
        self.assertEqual(self.window.local_llm_client.calls[-1], ('cancel',))
        self.window.local_llm_client.state['cancel_requested'] = True
        self.window.local_llm_client.publish()
        self.assertEqual(panel.cancel.text(), 'Checking cancellation')
        self.assertFalse(panel.cancel.isEnabled())


if __name__ == '__main__':
    unittest.main()
