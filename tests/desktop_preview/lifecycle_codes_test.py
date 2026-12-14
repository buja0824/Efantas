"""Native/actual Qt toolbar tests for response-owned recovery codes.

Synthetic QObject snapshots only. The WebEngine case loads the real offline
catalog/locale/lifecycle renderer and uses a real QWebChannel. No HTTP, runner,
camera, provider, deployment or stop command is executed.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "lifecycle_codes_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
import json
import os
from pathlib import Path
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu --no-sandbox')
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QUrl, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from deploy.desktop_preview import lifecycle
from deploy.desktop_preview.app_locale import set_language


class Reader(QObject):
    snapshotReady = Signal(str)
    connectionChanged = Signal(str)
    identity = 'fixture-origin'
    origin = 'http://fixture.invalid'


class Chain(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.allow_stop = True
        self.busy = self.unresolved = self.journal_error = False
        self.workflow_owner = self.review = None
        self.state = {}
        self.cancel_requested = False
        self.cancel_message = ''
        self.prepared, self.submitted = [], []

    def can_cancel_deployment(self):
        return False

    def prepare(self, raw, *, owner):
        self.prepared.append((json.loads(raw), owner))

    def submit(self, token, *, owner):
        self.submitted.append((token, owner))

    def _emit(self):
        pass


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.api_client, self.chain_client = Reader(), Chain()
        self.prompt_flow = None
        self.promotion_client = self.registration_client = self.control_client = None
        self.exit_approved = False

    def connection_blocker(self):
        return ''


class LifecycleCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('ko')
        self.window = Window()
        self.reader, self.chain = self.window.api_client, self.window.chain_client
        self.client = lifecycle.LifecycleClient(self.window)
        self.client.timer.stop()
        self.state = {'search_generation': 7, 'search': {'status': 'running', 'query_id': 'fixture-query',
            'request': 'Synthetic request', 'message': _KO["text_d5a9f2657d6b"],
            'message_code': 'runner_crashed_recovering'}}
        self.receipts = []
        self.client.stateChanged.connect(lambda raw: self.receipts.append(json.loads(raw)))
        self.observe()

    def tearDown(self):
        self.client.close()
        self.window.close()
        self.app.processEvents()
        set_language('ko')

    def observe(self, reader=None):
        reader = reader or self.reader
        reader.connectionChanged.emit('{"status":"ready"}')
        reader.snapshotReady.emit(json.dumps({'state': self.state}, ensure_ascii=False))

    def no_commands(self):
        self.assertEqual(self.chain.prepared, [])
        self.assertEqual(self.chain.submitted, [])

    def test_known_codes_and_raw_messages_are_forwarded_without_reinterpretation(self):
        for code in ('runner_crashed_recovering', 'runner_restart_pending'):
            for raw in (_KO["text_feb9da5d5849"], 'Runner restarting, synthetic detail'):
                with self.subTest(code=code, message=raw):
                    self.state['search'].update(message_code=code, message=raw)
                    before = deepcopy(self.state)
                    self.observe()
                    report = self.client.snapshot()
                    self.assertEqual(report['status_message_code'], code)
                    self.assertEqual(report['status_message'], raw)
                    self.assertEqual(self.receipts[-1]['status_message_code'], code)
                    self.assertEqual(self.state, before)
        self.no_commands()

    def test_null_unknown_and_invalid_json_values_remain_distinct_from_omission(self):
        for value in (None, 'future_recovery_code', '', False, 0, [], ['runner_restart_pending'], {'code': 'runner_restart_pending'}):
            with self.subTest(value=value):
                self.state['search']['message_code'] = value
                self.observe()
                report = self.client.snapshot()
                self.assertIn('status_message_code', report)
                self.assertEqual(report['status_message_code'], value)
        del self.state['search']['message_code']
        self.observe()
        self.assertNotIn('status_message_code', self.client.snapshot())
        self.no_commands()

    def test_new_search_without_a_code_cannot_inherit_the_previous_code(self):
        self.state = {'search_generation': 8, 'search': {'status': 'running', 'query_id': 'new-query', 'message': 'A legacy status'}}
        self.observe()
        self.assertNotIn('status_message_code', self.client.snapshot())
        self.assertEqual(self.client.snapshot()['query_id'], 'new-query')
        for search in (None, {}, [], 'invalid search'):
            self.state['search'] = search
            self.observe()
            self.assertNotIn('status_message_code', self.client.snapshot())
            self.assertFalse(self.client.snapshot()['can_stop'])
        self.no_commands()

    def test_offline_then_ready_requires_a_new_observation_before_code_and_stop_return(self):
        self.reader.connectionChanged.emit('{"status":"offline"}')
        for ready in (False, True):
            if ready:
                self.reader.connectionChanged.emit('{"status":"ready"}')
            report = self.client.snapshot()
            self.assertNotIn('status_message_code', report)
            self.assertEqual(report['status'], 'unknown')
            self.assertEqual(report['status_message'], '')
            self.assertFalse(report['can_stop'])
        self.observe()
        self.assertEqual(self.client.snapshot()['status_message_code'], 'runner_crashed_recovering')
        self.no_commands()

    def test_expired_observation_never_forwards_a_recovery_code(self):
        self.client.received = time.monotonic() - 30
        report = self.client.snapshot()
        self.assertFalse(report['connected'])
        self.assertEqual(report['status_message'], '')
        self.assertNotIn('status_message_code', report)
        self.assertFalse(report['can_stop'])
        self.no_commands()

    def test_source_identity_change_cannot_restore_old_observation_by_switching_back(self):
        original = self.reader.identity
        self.reader.identity = 'other-fixture-origin'
        self.assertNotIn('status_message_code', self.client.snapshot())
        self.reader.identity = original
        self.assertFalse(self.client.snapshot()['connected'])
        self.assertNotIn('status_message_code', self.client.snapshot())
        self.observe()
        self.assertTrue(self.client.snapshot()['connected'])
        self.no_commands()

    def test_replaced_api_ignores_old_reader_signals_and_accepts_only_new_source(self):
        replacement = Reader()
        replacement.identity = 'replacement-fixture'
        self.window.api_client = replacement
        self.assertNotIn('status_message_code', self.client.snapshot())
        self.client.api = replacement
        replacement.snapshotReady.connect(self.client.observe)
        replacement.connectionChanged.connect(self.client.connection)
        self.observe(replacement)
        before = deepcopy(self.client.snapshot())
        self.reader.snapshotReady.emit(json.dumps({'state': {'search_generation': 99, 'search': None}}))
        self.reader.connectionChanged.emit('{"status":"offline"}')
        self.assertEqual(self.client.snapshot(), before)
        self.no_commands()

    def test_code_never_changes_permission_pending_busy_or_deployment_guards(self):
        for change in ('permission', 'pending', 'busy'):
            with self.subTest(change=change):
                self.chain.allow_stop = change != 'permission'
                self.chain.unresolved = change == 'pending'
                self.client.busy = change == 'busy'
                for code in ('runner_crashed_recovering', 'runner_restart_pending', None):
                    self.state['search']['message_code'] = code
                    self.observe()
                    report = self.client.snapshot()
                    self.assertFalse(report['can_stop'])
                    self.assertFalse(report['can_cancel'])
                    self.assertFalse(report['can_cancel_deploy'])
        self.no_commands()

    def test_code_and_locale_updates_preserve_open_confirmation_scope_without_commands(self):
        self.client.requestStop()
        dialog, confirmed = self.client.dialog, self.client.confirmed
        title, target = dialog.windowTitle(), self.client.detail.text()
        for language, code in (('en', None), ('ko', 'runner_restart_pending')):
            set_language(language)
            self.state['search']['message_code'] = code
            self.observe()
            self.assertIs(self.client.dialog, dialog)
            self.assertEqual(dialog.property('efantas_language'), 'ko')
            self.assertEqual(dialog.windowTitle(), title)
            self.assertEqual(self.client.detail.text(), target)
            self.assertEqual(self.client.confirmed, confirmed)
            self.assertTrue(self.client.stop_button.isEnabled())
        self.no_commands()

    def test_source_change_cannot_reuse_confirmation_even_with_same_query_and_generation(self):
        self.client.requestStop()
        self.reader.identity = 'other-fixture-origin'
        self.client.refresh()
        self.assertFalse(self.client.stop_button.isEnabled())
        self.observe()
        self.assertFalse(self.client.stop_button.isEnabled())
        self.client._stop(False)
        self.no_commands()

    def test_pending_receipt_review_cannot_reuse_confirmation_on_another_source(self):
        self.client.requestStop()
        self.client._stop(False)
        self.assertEqual(len(self.chain.prepared), 1)
        self.reader.identity = 'other-fixture-origin'
        self.observe()
        self.chain.stateChanged.emit(json.dumps({'action': 'stop_search', 'outcome': 'review',
            'review': {'token': 'synthetic-review-token', 'command': {'baseline': {'generation': 7, 'query_id': 'fixture-query'}}}}))
        self.assertEqual(self.chain.submitted, [])
        self.assertFalse(self.client.busy)

    def test_returning_to_original_source_requires_a_new_confirmation(self):
        for first_event in ('refresh', 'observe'):
            with self.subTest(first_event=first_event):
                self.client.requestStop()
                old_dialog = self.client.dialog
                original = self.reader.identity
                self.reader.identity = 'other-fixture-origin'
                if first_event == 'observe':
                    # A new source can publish before any timer/UI refresh.
                    self.reader.snapshotReady.emit(json.dumps({'state': self.state}))
                else:
                    self.client.refresh()
                self.assertIsNone(self.client.confirmed_source)
                self.reader.identity = original
                self.observe()
                self.assertIs(self.client.dialog, old_dialog)
                self.assertFalse(self.client.stop_button.isEnabled())
                self.client._stop(False)
                self.no_commands()
                old_dialog.reject()
                self.client.requestStop()
                self.assertTrue(self.client.stop_button.isEnabled())
                self.client.dialog.reject()

    def test_actual_webchannel_toolbar_receives_codes_localizes_and_clears_recovery_read_only(self):
        from PySide6.QtWebChannel import QWebChannel
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
        from PySide6.QtWebEngineWidgets import QWebEngineView

        class OfflineOnly(QWebEngineUrlRequestInterceptor):
            def __init__(self, parent):
                super().__init__(parent)
                self.blocked = []

            def interceptRequest(self, info):
                if info.requestUrl().scheme() not in ('file', 'qrc', 'data', 'about'):
                    self.blocked.append(info.requestUrl().scheme())
                    info.block(True)

        view = QWebEngineView(self.window)
        layout = QVBoxLayout(self.window)
        layout.addWidget(view)
        profile = QWebEngineProfile(view)
        interceptor = OfflineOnly(profile)
        profile.setUrlRequestInterceptor(interceptor)
        page = QWebEnginePage(profile, view)
        view.setPage(page)
        channel = QWebChannel(page)
        channel.registerObject('lifecycleApi', self.client)
        page.setWebChannel(channel)
        desktop = Path(__file__).resolve().parents[2] / 'deploy/ops_web/static/desktop'
        scripts = ''.join('<script src="' + (desktop / name).as_uri() + '"></script>'
                          for name in ('locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js', 'lifecycle.js'))
        html = '<!doctype html><html><body><header class="app-bar"></header><script>window.module={exports:{}};</script>' + scripts + '''
<script>window.lifecycleRenderer=module.exports;</script><script src="qrc:///qtwebchannel/qwebchannel.js"></script><script>
new QWebChannel(qt.webChannelTransport,channel=>{
 window.nativeSnapshots=[];window.lifeBridge=channel.objects.lifecycleApi;
 lifeBridge.stateChanged.connect(raw=>nativeSnapshots.push(JSON.parse(raw)));
 location.hash='#search';lifecycleRenderer.install({lifecycleApi:lifeBridge});window.toolbarReady=true;
});</script></body></html>'''
        view.setHtml(html, QUrl.fromLocalFile(str(desktop / 'index.html')))
        self.window.resize(1000, 400)
        self.window.show()

        def wait(predicate):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if predicate():
                    return
                QTest.qWait(20)
            self.fail('Actual offline WebChannel toolbar did not settle')

        def js(code):
            answers = []
            page.runJavaScript('JSON.stringify((()=>{' + code + '})())', answers.append)
            wait(lambda: bool(answers))
            return json.loads(answers[0] or 'null')

        wait(lambda: js('return !!window.toolbarReady&&nativeSnapshots.length>0'))
        self.assertEqual(js('return nativeSnapshots.at(-1).status_message_code'), 'runner_crashed_recovering')
        self.assertEqual(js('return document.querySelector(".lifecycle-status").textContent'), _KO["text_5edf75e3348b"])
        before = deepcopy(self.client.snapshot())
        js('EfantasLocale.setLanguage("en");return true')
        self.assertEqual(js('return document.querySelector(".lifecycle-status").textContent'), 'Recovering the search automatically')
        self.assertEqual(self.client.snapshot(), before)
        for code in (None, 'future_recovery', False, {'code': 'runner_restart_pending'}):
            self.state['search']['message_code'] = code
            self.observe()
            wait(lambda: js('return nativeSnapshots.at(-1).status_message_code') == code)
            self.assertEqual(js('return document.querySelector(".lifecycle-status").textContent'), 'Search running')
            self.assertEqual(js('return nativeSnapshots.at(-1).status_message'), self.state['search']['message'])
        self.state['search']['message_code'] = 'runner_restart_pending'
        self.chain.allow_stop = False
        self.observe()
        wait(lambda: js('return nativeSnapshots.at(-1).status_message_code') == 'runner_restart_pending')
        self.assertTrue(js('return document.querySelector("[data-lifecycle=stop]").disabled'))
        js('document.querySelector("[data-lifecycle=stop]").click();return true')
        self.no_commands()
        self.client.received = time.monotonic() - 30
        self.client.refresh()
        wait(lambda: js('return nativeSnapshots.at(-1).status') == 'unknown')
        self.assertTrue(js('return !Object.hasOwn(nativeSnapshots.at(-1),"status_message_code")'))
        self.assertEqual(js('return document.querySelector(".lifecycle-status").textContent').split(' · ')[0], 'Checking search status')
        self.assertFalse(js('return !!document.querySelector(".lifecycle-bar script")'))
        self.assertEqual(interceptor.blocked, [])
        self.no_commands()
        view.close()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(page, QEvent.Type.DeferredDelete)
        self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
