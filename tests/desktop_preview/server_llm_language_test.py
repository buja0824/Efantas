"""Native server forms: opening language, consent and untouched request values.

All metadata, replies, tokens and API keys are synthetic. No sockets, files with
credentials, backend modules or real providers are used.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "server_llm_language_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtNetwork import QNetworkRequest
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('server_llm_x', ROOT / 'deploy/desktop_preview/server_llm.py')
llm = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(llm)
INLINE_SPEC = importlib.util.spec_from_file_location('inline_x', ROOT / 'deploy/desktop_preview/inline_dialogs.py')
inline = importlib.util.module_from_spec(INLINE_SPEC)
INLINE_SPEC.loader.exec_module(inline)


class CredentialFixture(llm.CredentialDialog):
    def __init__(self, assistant):
        self.calls = []
        super().__init__(assistant, None)

    def request(self, method, path, body, token, done):
        self.calls.append((method, path, body, token, done))


class RoutingFixture(llm.RoutingDialog):
    def __init__(self, assistant, changed):
        self.calls = []
        super().__init__(assistant, None, changed)

    def request(self, method, path, body, token, done):
        self.calls.append((method, path, body, token, done))


class PendingReply(QObject):
    readyRead = Signal()
    finished = Signal()

    def abort(self):
        pass


class RecordingNetwork:
    def __init__(self):
        self.calls = []
        self.reply = PendingReply()

    def sendCustomRequest(self, request, method, body):
        self.calls.append((request, bytes(method), bytes(body)))
        return self.reply


class ServerFormLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.app.setProperty('efantas_app_language', 'ko')
        self.parent = QWidget()
        self.parent.connection_profile = {'method': 'local'}
        self.parent.connection_blocker = lambda: ''
        self.refreshed = []
        self.assistant = SimpleNamespace(
            dialog=None, parent=lambda: self.parent, origin='http://127.0.0.1:19876',
            profiles={'chat': {'provider': 'claude', 'model': 'claude-fixture', 'key': 'synthetic-secret-key'}},
            refreshServer=lambda: self.refreshed.append(True),
        )
        self.forms = []

    def tearDown(self):
        for form in self.forms:
            form.shutdown()
        self.parent.close()
        self.app.processEvents()
        self.app.setProperty('efantas_app_language', 'ko')

    def credential(self, language='en'):
        self.app.setProperty('efantas_app_language', language)
        form = CredentialFixture(self.assistant)
        self.forms.append(form)
        self.app.processEvents()
        return form

    def routing(self, language='en'):
        self.app.setProperty('efantas_app_language', language)
        changes = []
        form = RoutingFixture(self.assistant, lambda: changes.append(True))
        self.forms.append(form)
        self.app.processEvents()
        form.changes = changes
        return form

    def metadata(self, form, provider='anthropic'):
        self.assertEqual(len(form.calls), 1)
        self.assertEqual(form.calls[0][:4], ('GET', '/api/llm/credentials', None, None))
        form.calls[0][-1](True, 200, {
            'auth': {'header': 'X-Efantas-Token', 'token_file': '/synthetic/admin.token'},
            'providers': {name: {'default_model': name + '-fixture'} for name in llm.PROVIDER_LABELS},
            'provider': provider, 'model': _KO["text_ede969c447fd"],
            'user_file': {'path': _KO["text_cd43f7314d44"]}, 'how': {'import': 'supported'},
        })

    def routing_rows(self, form, revision='r1'):
        self.metadata(form)
        self.assertEqual(form.calls[-1][:4], ('GET', '/api/llm/routing', None, None))
        form.calls[-1][-1](True, 200, {
            'purposes': {'report': _KO["text_7d86b407b122"], 'summary': 'Server original summary'},
            'routing': {
                'report': {'configured': 'base', 'model': _KO["text_b95597812921"], 'source': _KO["text_9ff38590f386"]},
                'summary': {'configured': 'env-model', 'model': 'env-model', 'source': 'env LLM_MODEL_SUMMARY'},
            }, 'revision': revision,
        })

    def test_open_form_and_delayed_metadata_stay_in_opening_language(self):
        for language, other in (('ko', 'en'), ('en', 'ko')):
            with self.subTest(language=language):
                form = self.credential(language)
                title, consent = form.windowTitle(), form.consent.text()
                self.app.setProperty('efantas_app_language', other)
                self.metadata(form)
                self.assertEqual(form.locale, language)
                self.assertEqual((form.windowTitle(), form.consent.text()), (title, consent))
                expected = 'Saved in:' if language == 'en' else _KO["text_f91c8b3a79c5"]
                self.assertIn(expected, form.result.text())
                self.assertIn(_KO["text_cd43f7314d44"], form.result.text())
                self.assertEqual(form.model.text(), _KO["text_ede969c447fd"])
                self.assertFalse(form.consent.isChecked())
                self.assertEqual(len(form.calls), 1)
                form.shutdown()

    def test_reuse_does_not_send_and_provider_change_still_clears_consent(self):
        form = self.credential()
        self.metadata(form)
        form.consent.setChecked(True)
        form.reuse()
        self.assertEqual(form.provider.currentData(), 'anthropic')
        self.assertEqual(form.model.text(), 'claude-fixture')
        self.assertEqual(form.key.text(), 'synthetic-secret-key')
        self.assertFalse(form.consent.isChecked())
        self.assertEqual(len(form.calls), 1)
        form.save()
        self.assertEqual(len(form.calls), 1)
        self.assertIn('Agree', form.result.text())
        form.consent.setChecked(True)
        form.provider.setCurrentIndex(form.provider.findData('gemini'))
        self.assertFalse(form.key.text())
        self.assertFalse(form.consent.isChecked())
        self.assertNotIn('synthetic-secret-key', form.result.text())

    def test_delayed_save_preserves_body_and_opening_language_and_clears_key(self):
        form = self.credential()
        self.metadata(form)
        form.reuse()
        waiting = []
        form.token = waiting.append
        form.consent.setChecked(True)
        form.save()
        self.app.setProperty('efantas_app_language', 'ko')
        waiting[0]('synthetic-secret-token')
        self.assertEqual(form.calls[-1][:4], (
            'PUT', '/api/llm/credentials', {
                'api_key': 'synthetic-secret-key', 'api_url': llm.CHAT_COMPLETION_URLS['anthropic'],
                'model': 'claude-fixture', 'provider': 'anthropic', 'test': True, 'require_test_ok': True,
            }, 'synthetic-secret-token',
        ))
        form.calls[-1][-1](True, 200, {
            'ok': True, 'credentials': {'provider': 'anthropic', 'env_override': ['fixture']}, 'test': {},
        })
        self.assertIn('Server settings applied.', form.result.text())
        self.assertIn('Authentication remains unverified.', form.result.text())
        self.assertIn('environment values override', form.result.text())
        self.assertFalse(form.key.text())
        self.assertFalse(form.consent.isChecked())
        self.assertFalse(form.reload_consent.isChecked())
        self.assertEqual(self.refreshed, [True])
        self.assertNotIn('synthetic-secret-', form.result.text())

    def test_withdrawn_consent_after_language_switch_still_blocks_write(self):
        form = self.credential()
        self.metadata(form)
        form.reuse()
        waiting = []
        form.token = waiting.append
        form.consent.setChecked(True)
        form.save()
        form.consent.setChecked(False)
        self.app.setProperty('efantas_app_language', 'ko')
        waiting[0]('synthetic-secret-token')
        self.assertEqual(len(form.calls), 1)
        self.assertFalse(form.busy)
        self.assertIn('Consent was withdrawn', form.result.text())

    def test_import_and_reload_keep_separate_consent_and_request_bodies(self):
        form = self.credential()
        self.metadata(form, provider='gemini')
        form.token = lambda done: done('synthetic-secret-token')
        form.import_path.setText('/synthetic/settings.env')
        form.import_credentials()
        form.reload()
        self.assertEqual(len(form.calls), 1)
        form.consent.setChecked(True)
        form.import_credentials()
        self.assertEqual(form.calls[-1][0:3], ('POST', '/api/llm/credentials/import', {
            'path': '/synthetic/settings.env', 'provider': 'gemini', 'test': True, 'require_test_ok': True,
        }))
        form.calls[-1][-1](False, 422, {'error': _KO["text_8229d3d36416"]})
        self.assertIn('not saved', form.result.text())
        self.assertFalse(form.success)
        form.reload_consent.setChecked(True)
        form.reload()
        self.assertEqual(form.calls[-1][0:3], ('POST', '/api/llm/reload', {}))
        self.assertFalse(form.consent.isChecked())

    def test_request_header_uses_form_language_without_network(self):
        form = self.credential()
        self.app.setProperty('efantas_app_language', 'ko')
        network = RecordingNetwork()
        form.network = network
        llm.CredentialDialog.request(form, 'PUT', '/synthetic', {'model': 'source-model'},
                                     'synthetic-token', lambda *_: None)
        request, method, body = network.calls[0]
        self.assertEqual(bytes(request.rawHeader('Accept-Language')), b'en')
        self.assertEqual(bytes(request.rawHeader('X-Efantas-Token')), b'synthetic-token')
        self.assertEqual(method, b'PUT')
        self.assertEqual(json.loads(body), {'model': 'source-model'})
        self.assertEqual(request.attribute(QNetworkRequest.Attribute.RedirectPolicyAttribute),
                         QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)

    def test_routing_preserves_server_labels_models_sources_and_env_locks(self):
        form = self.routing()
        self.app.setProperty('efantas_app_language', 'ko')
        self.routing_rows(form)
        self.assertEqual(form.locale, 'en')
        labels = [label.text() for label in form.findChildren(QLabel)]
        self.assertIn(_KO["text_7d86b407b122"], labels)
        self.assertEqual(form.form.labelForField(form.fields['report']).textFormat(), Qt.TextFormat.PlainText)
        self.assertIn(_KO["text_d4d696941a3e"], form.fields['report'].toolTip())
        self.assertIn(_KO["text_82ca34e30fad"], form.fields['report'].toolTip())
        self.assertTrue(form.fields['summary'].isReadOnly())
        self.assertEqual(form.fields['summary'].text(), 'env-model')
        self.assertIn('Current server:', form.result.text())
        self.assertEqual(len(form.calls), 2)

    def test_routing_language_switch_does_not_bypass_revision_or_consent(self):
        form = self.routing()
        self.routing_rows(form)
        tokens = []
        form.token = lambda done: (tokens.append(True), done('synthetic-token'))
        form.fields['report'].setText('new-model')
        form.save()
        self.assertEqual(len(form.calls), 2)
        form.consent.setChecked(True)
        form.save()
        self.app.setProperty('efantas_app_language', 'ko')
        form.calls[-1][-1](True, 200, {'revision': 'newer'})
        self.assertFalse(tokens)
        self.assertIn('assignments changed', form.result.text())
        form.save()
        form.calls[-1][-1](True, 200, {'revision': 'r1'})
        self.assertEqual(form.calls[-1][0:4], ('PUT', '/api/llm/routing', {'report': 'new-model'}, 'synthetic-token'))
        form.calls[-1][-1](True, 200, {'ok': True, 'revision': 'r2'})
        self.assertIn('Model assignments saved.', form.result.text())
        self.assertEqual(form.changes, [True])
        self.assertFalse(form.consent.isChecked())
        self.assertEqual(form.original['report'], 'new-model')

    def test_english_credentials_fit_narrow_inline_pane_without_horizontal_scroll(self):
        form = self.credential()
        self.metadata(form)
        host = inline.InlineDialogHost(self.parent, QWidget())
        QVBoxLayout(self.parent).addWidget(host)
        self.parent.resize(480, 800)
        self.parent.show()
        host.present(form)
        for _ in range(5):
            self.app.processEvents()
        scroll = host.entries[0]['scroll']
        self.assertLess(scroll.viewport().width(), 440)
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        self.assertLessEqual(form.width(), scroll.viewport().width())
        self.assertTrue(form.save_button.isEnabled())
        self.assertFalse(form.consent.isChecked())
        self.assertFalse(form.reload_consent.isChecked())
        self.assertEqual(len(form.calls), 1)
        self.parent.resize(900, 800)
        for _ in range(5):
            self.app.processEvents()
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        self.assertFalse(form.consent.isChecked())
        self.assertEqual(len(form.calls), 1)

    def test_explicit_raw_failure_text_is_plain_and_not_guessed_or_rewritten(self):
        for form in (self.credential(), self.routing()):
            with self.subTest(form=type(form).__name__):
                source = _KO["text_07f81540dd9e"]
                form.failed(source)
                self.assertEqual(form.result.text(), source)
                self.assertEqual(form.result.textFormat(), Qt.TextFormat.PlainText)
                self.assertFalse(form.busy)


if __name__ == '__main__':
    unittest.main()
