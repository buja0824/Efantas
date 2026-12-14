"""Native local-LLM guidance uses observed states and explicit user choices only."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "test_local_llm_guidance.json").read_text(encoding="utf-8")
)

import copy
import unittest

from PySide6.QtWidgets import QWidget

import inline_llm_connection_test as fixture


class LocalLLMGuidanceTests(fixture.InlineLLMConnectionTests):
    def panel(self, state=None, assistant_state=None):
        if state is not None:
            self.window.local_llm_client.state = copy.deepcopy(state)
        if assistant_state is not None:
            self.client.local_state = copy.deepcopy(assistant_state)
        self.client.openLocalSettings()
        return self.client.dialog.findChild(QWidget, 'local-connection-panel')

    def test_disconnected_guidance_opens_device_page_without_installing(self):
        class Page:
            def __init__(self):
                self.calls = []

            def runJavaScript(self, source):
                self.calls.append(source)

        self.window.page = Page()
        panel = self.panel()
        self.assertEqual(panel.next_title.text(), _KO["text_dbbbda7750f6"])
        self.assertIn(_KO["text_a6d68ed1d418"], panel.next_action.text())
        self.assertTrue(panel.connection.isEnabled())
        panel.connection.click()
        self.assertEqual(self.window.page.calls, ["location.hash='connections'"])
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])

    def test_model_metadata_can_be_collapsed_without_losing_catalog_choice(self):
        panel = self.panel(fixture.ready(), {'supported': False, 'state': 'no_model'})
        self.assertEqual(panel.next_title.text(), _KO["text_ece3b1de2165"])
        self.assertTrue(panel.details.isHidden())
        self.assertIn(_KO["text_aaadc1ba39b1"], panel.model_summary.text())
        selected = panel.choice.currentData()
        panel.details_toggle.click()
        self.assertFalse(panel.details.isHidden())
        self.assertIn('2,000 MB', panel.details.text())
        self.assertIn('apache-2.0', panel.details.text())
        panel.details_toggle.click()
        self.window.local_llm_client.publish()
        self.assertTrue(panel.details.isHidden())
        self.assertEqual(panel.choice.currentData(), selected)
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])

    def test_ready_model_requires_explicit_usage_choice_and_connection(self):
        panel = self.panel(fixture.ready())
        self.client.local_state = {'supported': True, 'ready': True, 'state': 'ready'}
        panel.render_assistant()
        self.assertEqual(panel.next_title.text(), _KO["text_6ad7f1f27db6"])
        self.assertFalse(panel.chat.isChecked())
        self.assertFalse(panel.analysis.isChecked())
        self.assertFalse(panel.chat_connect.isEnabled())
        self.assertFalse(self.client.local_profiles)
        configured = []

        def configure(chat, analysis):
            configured.append((chat, analysis))
            self.client.local_profiles = {scope: {} for scope, selected in
                                          (('chat', chat), ('analysis', analysis)) if selected}

        self.client.configureLocalScopes = configure
        panel.chat.click()
        self.assertTrue(panel.chat_connect.isEnabled())
        self.assertEqual(configured, [])
        panel.chat_connect.click()
        self.assertEqual(configured, [(True, False)])
        self.assertEqual(panel.next_title.text(), _KO["text_9b9ae35b745d"])
        self.assertIn(_KO["text_ed7905121d69"], panel.next_action.text())
        panel.chat.click()
        self.assertEqual(panel.chat_connect.text(), _KO["text_e010014aa916"])
        panel.chat_connect.click()
        self.assertEqual(configured[-1], (False, False))
        self.assertFalse(self.client.local_profiles)
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])

    def test_read_only_ready_model_can_be_used_without_model_install_permission(self):
        state = {**fixture.ready(), 'can_write': False}
        panel = self.panel(state)
        self.assertEqual(panel.next_title.text(), _KO["text_7b48954edb5d"])
        self.assertFalse(panel.apply.isEnabled())
        self.client.local_state = {'supported': True, 'ready': True, 'state': 'ready'}
        panel.render_assistant()
        self.assertEqual(panel.next_title.text(), _KO["text_6ad7f1f27db6"])
        self.assertTrue(panel.chat.isEnabled())
        self.assertFalse(panel.apply.isEnabled())

    def test_pending_error_and_unsupported_states_do_not_claim_connection(self):
        base = fixture.ready()
        local = {'supported': True, 'ready': True, 'state': 'ready'}
        guidance = self.connection.connection_guidance
        for patch, heading in (
            ({'busy': True}, _KO["text_b15c65d8e17c"]),
            ({'job': {'kind': 'other', 'running': True}}, _KO["text_dd2522fef30e"]),
            ({'unresolved': True}, _KO["text_76b1c0fa7a80"]),
            ({'error': {'message': _KO["text_53e6cee9eb01"]}}, _KO["text_f18456e900aa"]),
            ({'connection': 'unsupported'}, _KO["text_5c80641e7dbe"]),
            ({'connection': 'checking'}, _KO["text_a8bb5f84b6b3"]),
        ):
            with self.subTest(patch=patch):
                self.assertEqual(guidance({**base, **patch}, local, ['chat'], ['chat'])[0], heading)
        self.assertEqual(guidance(base, {'supported': False, 'state': 'unsupported',
                                       'reason': 'old_server'}, [], [])[0], _KO["text_0fc6fbeb5a87"])
        self.assertIn(_KO["text_9ea9bd59e20c"], guidance(base, {'supported': False, 'reason': 'old_server'}, [], [])[1])
        self.assertEqual(guidance(base, {'supported': True, 'state': 'stopped',
                                       'starts_on_request': True}, [], [])[0], _KO["text_6ad7f1f27db6"])


if __name__ == '__main__':
    unittest.main()
