"""App-only local-model progress: provenance, original errors and narrow forms."""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "local_progress_test.json").read_text(encoding="utf-8")
)

import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QBoxLayout, QDialog, QMessageBox, QWidget

from deploy.desktop_preview import app_locale, llm_connection, local_llm_client


class FixtureClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, state, parent):
        super().__init__(parent)
        self.state, self.calls = state, []

    def getState(self):
        return json.dumps(self.state)

    def message_text(self, state, locale):
        return local_llm_client.progress_text(state, locale)


class FixtureAssistant(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.local_state = {'supported': False, 'state': 'unconnected'}
        self.local_profiles, self.busy, self.calls = {}, False, []

    def refreshLocalAssistant(self):
        self.calls.append('refresh')


def packet(code, **values):
    raw = local_llm_client.PROGRESS_MESSAGES[code].format(**values)
    return {'connection': 'ready', 'message': raw, 'message_presentation': {
        'key': 'local_models.progress.' + code, 'values': values, 'source': raw, 'source_language': 'en'}}


class LocalProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        previous = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', previous)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.client = local_llm_client.LocalLLMClient(None, self.directory.name)
        self.addCleanup(self.client.close)
        self.client._request = lambda *_args, **_kwargs: self.fail('Progress must not make a request')

    def test_all_app_progress_translates_without_changing_raw_or_starting_work(self):
        for code in local_llm_client.PROGRESS_MESSAGES:
            with self.subTest(code=code):
                values = {'freed_mb': 0.0} if code == 'removed' else {}
                self.client._progress(code, **values)
                original = copy.deepcopy(self.client.state)
                for locale in ('ko', 'en'):
                    text = self.client.message_text(self.client.state, locale)
                    self.assertNotEqual(text, 'local_models.progress.' + code)
                    self.assertTrue(text)
                    self.assertEqual(text, app_locale.text('local_models.progress.' + code, values, locale=locale))
                    if locale == 'ko':
                        self.assertRegex(text, _KO["text_f0dae71f5626"])
                    if locale == 'en':
                        self.assertNotRegex(text, _KO["text_f0dae71f5626"])
                self.assertEqual(self.client.state, original)
        self.assertEqual(list(Path(self.directory.name).iterdir()), [])
        self.assertIsNone(self.client.command)
        self.assertFalse(self.client.busy)

    def test_only_matching_known_metadata_translates(self):
        good = packet('installing')
        malformed = [
            {**good, 'message_presentation': None},
            {**good, 'message_presentation': {**good['message_presentation'], 'source': 'different'}},
            {**good, 'message_presentation': {**good['message_presentation'], 'key': 'unknown'}},
            {**good, 'message_presentation': {**good['message_presentation'], 'values': {'unexpected': 1}}},
            {**good, 'message': _KO["text_5343667b64f8"]},
            {**good, 'error': {'message': _KO["text_b71f5cfbf0e0"]}},
        ]
        for state in malformed:
            original = copy.deepcopy(state)
            self.assertEqual(local_llm_client.progress_text(state, 'ko'), state['message'])
            self.assertEqual(state, original)

    def test_removal_requires_finite_nonnegative_number_and_exact_raw(self):
        for value in (0, 0.0, 1.25, 1e-7, 1000000):
            state = packet('removed', freed_mb=value)
            self.assertIn(_KO["text_49bbb55cd32d"], local_llm_client.progress_text(state, 'ko'))
        for value in (True, '3', -1, float('inf'), float('nan'), None):
            state = packet('removed', freed_mb=3)
            state['message_presentation']['values']['freed_mb'] = value
            self.assertEqual(local_llm_client.progress_text(state, 'ko'), state['message'])
        state = packet('removed', freed_mb=3)
        state['message_presentation']['values']['freed_mb'] = 4
        self.assertEqual(local_llm_client.progress_text(state, 'ko'), state['message'])

    def test_error_clears_prior_progress_and_keeps_original_text_and_details(self):
        self.client._progress('installing')
        original = _KO["text_b8d91862fc70"]
        details = {'reason': _KO["text_95eaca370ba9"], 'target': 'request_server'}
        self.client._error('original_code', original, details)
        self.assertIsNone(self.client.state['message_presentation'])
        self.assertEqual(self.client.state['message'], original)
        self.assertEqual(self.client.state['error'], {'code': 'original_code', 'message': original, 'details': details})
        self.assertEqual(self.client.message_text(self.client.state, 'en'), original)

    def panel(self):
        app_locale.set_language('en')
        window = QWidget()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.local_llm_client = FixtureClient(packet('installing'), window)
        assistant = FixtureAssistant(window)
        dialog = QDialog(window)
        self.addCleanup(dialog.close)
        panel = llm_connection.LocalModelPanel(assistant, dialog)
        return panel, window.local_llm_client, assistant

    def test_native_async_updates_keep_opening_language_and_error_original(self):
        panel, client, assistant = self.panel()
        self.assertIn('The server is installing the model.', panel.status.text())
        app_locale.set_language('ko')
        state = packet('removed', freed_mb=1.25)
        panel.render(state)
        self.assertIn('Actual space freed: 1.25 MB.', panel.status.text())
        state['error'] = {'message': _KO["text_b16e81102c22"]}
        panel.render(state)
        self.assertEqual(panel.status.text(), state['error']['message'])
        state = {'connection': 'ready', 'message': _KO["text_2af86310e58d"]}
        panel.render(state)
        self.assertEqual(panel.status.text(), state['message'])
        self.assertEqual(client.calls, [])
        self.assertEqual(assistant.calls, [])

    def test_native_rows_stack_on_narrow_width_without_changing_selection(self):
        panel, client, assistant = self.panel()
        client.parent().show()
        panel.parentWidget().show()
        panel.show()
        panel.resize(350, 1000)
        self.app.processEvents()
        self.assertEqual([row.direction() for row, _ in panel._adaptive_rows], [QBoxLayout.Direction.TopToBottom] * 4)
        panel.resize(1600, 1000)
        self.app.processEvents()
        self.assertEqual([row.direction() for row, _ in panel._adaptive_rows], [QBoxLayout.Direction.LeftToRight] * 4)
        self.assertEqual(client.calls, [])
        self.assertEqual(assistant.calls, [])
        panel.hide()


    def confirmation_overview(self, *, remove=False):
        return {'server': {'instance_id': 'fixture_server'}, 'mode': 'remote_device', 'install_supported': True,
                'runtime': {'installed': None, 'variant': 'fixture-cpu', 'download_mb': 123, 'license': 'MIT — exact'},
                'models': [{'id': 'fixture-model', 'title': _KO["text_507a69ca5ac6"], 'size_mb': 456.5,
                            'license': 'Apache-custom — exact', 'installed': remove, 'active': False,
                            'fit': {'verdict': 'cpu', 'disk_ok': True, 'label': _KO["text_0c1bb6b8e2f5"]},
                            'vision': {'supported': True, 'installed': False, 'size_mb': 78.25}}]}

    def prepare_confirmation(self, overview):
        self.client.api = SimpleNamespace(transport_available=True)
        self.client.allow_deploy = True
        self.client._server_id = 'fixture_server'
        self.client.state.update(connection='ready', overview=overview, error=None)
        callbacks, requests = [], []
        self.client._overview = lambda callback, key='overview': callbacks.append((key, callback))
        self.client._request = lambda *args, **kwargs: requests.append((args, kwargs))
        return callbacks, requests

    def test_cancelled_action_confirmations_keep_details_language_and_default_no(self):
        for language in ('ko', 'en'):
            for action in ('install', 'remove', 'vision'):
                with self.subTest(language=language, action=action):
                    overview = self.confirmation_overview(remove=action == 'remove')
                    callbacks, requests = self.prepare_confirmation(overview)
                    app_locale.set_language(language)
                    seen = []
                    def decline(box, _parent):
                        seen.append((box.windowTitle(), box.text()))
                        self.assertEqual(box.property('efantas_language'), language)
                        self.assertEqual(box.defaultButton(), box.button(QMessageBox.StandardButton.No))
                        self.assertEqual(box.button(QMessageBox.StandardButton.Yes).text(), 'Yes' if language == 'en' else _KO["text_2eb73fba696e"])
                        self.assertEqual(box.button(QMessageBox.StandardButton.No).text(), 'No' if language == 'en' else _KO["text_4c490f1ca1d7"])
                        return QMessageBox.StandardButton.No
                    with patch.object(local_llm_client._inline, 'exec_dialog', side_effect=decline):
                        self.client._begin('fixture-model', action == 'remove', vision=action == 'vision')
                        self.assertEqual(seen, [])
                        app_locale.set_language('ko' if language == 'en' else 'en')
                        callbacks.pop()[1](overview)
                    self.assertEqual(len(seen), 1)
                    title, body = seen[0]
                    for original in (_KO["text_507a69ca5ac6"], 'fixture_server', '456.5', 'Apache-custom — exact'):
                        self.assertIn(original, body)
                    if action == 'install':
                        for detail in ('123', 'MIT — exact', _KO["text_0c1bb6b8e2f5"]):
                            self.assertIn(detail, body)
                        for detail in (('three sentences', 'memory and disk', "embedded device's LLM will not change") if language == 'en' else (_KO["text_0472ca90bc79"], _KO["text_3ba9a5cfa746"], _KO["text_40d0d3820e05"])):
                            self.assertIn(detail, body)
                    elif action == 'remove':
                        self.assertIn('fixture-model', body)
                        self.assertIn('Linked files in the runtime folder' if language == 'en' else _KO["text_9fa01a9d0a77"], body)
                    else:
                        self.assertIn('78.25', body)
                        self.assertIn('The current interpretation model will not change.' if language == 'en' else _KO["text_91685a5da104"], body)
                        self.assertIn('Disk space and memory are required.' if language == 'en' else _KO["text_3c216c9a6533"], body)
                    self.assertIn({'install': 'Install local LLM', 'remove': 'Remove local LLM', 'vision': 'Prepare image-analysis model'}[action] if language == 'en' else {'install': _KO["text_2cac5972fc5c"], 'remove': _KO["text_f991276865e6"], 'vision': _KO["text_b0dad626b538"]}[action], title)
                    self.assertEqual(callbacks, [])
                    self.assertEqual(requests, [])
                    self.assertIsNone(self.client.command)
                    self.assertFalse(self.client.busy)
                    self.assertEqual(list(Path(self.directory.name).iterdir()), [])

    def test_accepted_localized_confirmation_still_rechecks_changed_server_details(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language):
                overview = self.confirmation_overview()
                callbacks, requests = self.prepare_confirmation(overview)
                app_locale.set_language(language)
                with patch.object(local_llm_client._inline, 'exec_dialog', return_value=QMessageBox.StandardButton.Yes):
                    self.client._begin('fixture-model', False)
                    app_locale.set_language('ko' if language == 'en' else 'en')
                    callbacks.pop()[1](overview)
                self.assertEqual(callbacks[0][0], 'confirm-overview')
                changed = copy.deepcopy(overview)
                changed['models'][0]['license'] = 'Changed license'
                callbacks.pop()[1](changed)
                self.assertEqual(self.client.state['error']['code'], 'selection_changed')
                self.assertEqual(requests, [])
                self.assertIsNone(self.client.command)
                self.assertEqual(list(Path(self.directory.name).iterdir()), [])

    def test_unconfirmed_record_dialog_localizes_without_retry_or_claiming_success(self):
        for language in ('ko', 'en'):
            for answer in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
                with self.subTest(language=language, answer=answer):
                    app_locale.set_language(language)
                    self.client.api = None
                    self.client.state.update(connection='ready', job={'running': False}, error=None)
                    self.client.unresolved = True
                    self.client.command = {'kind': 'install', 'command_id': 'fixture', 'model': 'fixture-model',
                                           'server_instance_id': 'fixture_server', 'outcome': 'unknown'}
                    seen = []
                    def confirm(box, _parent):
                        seen.append(box.text())
                        self.assertEqual(box.defaultButton(), box.button(QMessageBox.StandardButton.No))
                        return answer
                    with patch.object(local_llm_client._inline, 'exec_dialog', side_effect=confirm):
                        self.client.acknowledgeUnknown()
                    self.assertEqual(len(seen), 1)
                    for detail in (('unconfirmed', 'only this unresolved record', 'does not run installation or removal again') if language == 'en' else (_KO["text_65cbc236c40c"], _KO["text_e9a328ba2cd2"], _KO["text_fa17a0aa523d"])):
                        self.assertIn(detail, seen[0])
                    self.assertEqual(self.client.command['outcome'], 'unknown_acknowledged' if answer == QMessageBox.StandardButton.Yes else 'unknown')
                    self.assertEqual(self.client.unresolved, answer != QMessageBox.StandardButton.Yes)
                    self.assertEqual(list(Path(self.directory.name).iterdir()), [])
        self.client.command = None


if __name__ == '__main__':
    unittest.main()
