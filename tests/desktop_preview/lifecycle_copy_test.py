"""Real native confirmations with synthetic clients; no server or model is used."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "lifecycle_copy_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
import json
import os
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QInputDialog, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QWidget)

from deploy.desktop_preview import lifecycle
from deploy.desktop_preview.app_locale import catalog, set_language


class Reader(QObject):
    snapshotReady = Signal(str)
    connectionChanged = Signal(str)
    identity = 'fixture.example'


class Chain(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.allow_stop = True
        self.workflow_owner = self.review = None
        self.busy = self.unresolved = self.journal_error = False
        self.state = {}
        self.cancel_requested = False
        self.cancel_message = ''
        self.prepared = []
        self.submitted = []
        self.cancelled = 0
        self.deploy_available = False

    def can_cancel_deployment(self):
        return self.deploy_available

    def prepare(self, raw, *, owner):
        self.prepared.append((json.loads(raw), owner))

    def submit(self, token, *, owner):
        self.submitted.append((token, owner))

    def cancelDeployment(self):
        self.cancelled += 1

    def _emit(self):
        pass

    def publish(self, **value):
        self.state = value
        self.stateChanged.emit(json.dumps(value, ensure_ascii=False))


class Photo(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.value = {'server_instance_id': 'fixture-server', 'can_write': True, 'busy': False,
                      'run': {'run_id': 'run-1', 'state': 'running'}, 'pending_command': None}
        self.cancels = self.refreshes = self.stops = 0

    def getState(self):
        return json.dumps(self.value, ensure_ascii=False)

    def publish(self):
        self.stateChanged.emit(self.getState())

    def cancelRun(self):
        self.cancels += 1

    def stopSession(self):
        self.stops += 1

    def refresh(self):
        self.refreshes += 1


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.api_client = Reader()
        self.chain_client = Chain()
        self.prompt_flow = None
        self.promotion_client = self.registration_client = self.control_client = None
        self.exit_approved = False
        self.exits = 0

    def connection_blocker(self):
        return ''

    def closeEvent(self, event):
        self.exits += 1
        event.accept()


class LifecycleCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('ko')
        self.window = Window()
        self.chain = self.window.chain_client
        self.client = lifecycle.LifecycleClient(self.window)
        self.state = {'search_generation': 12, 'search': {'status': 'running', 'query_id': 'q-1',
                      'request': _KO["text_671b840efba3"], 'message': _KO["text_13f0ca53d208"]}}
        self.observe()

    def tearDown(self):
        self.client.close()
        self.window.close()
        self.app.processEvents()
        set_language('ko')

    def observe(self):
        self.window.api_client.connectionChanged.emit(json.dumps({'status': 'ready'}))
        self.window.api_client.snapshotReady.emit(json.dumps({'state': self.state}, ensure_ascii=False))

    def use_photo(self):
        self.window.photo_tasks = Photo()
        self.window.photo_tasks.stateChanged.connect(self.client.photo_changed)
        return self.window.photo_tasks

    def labels(self, dialog):
        return '\n'.join(item.text() for item in dialog.findChildren(QLabel))

    def test_all_native_messages_have_two_languages_and_formal_korean(self):
        rows = {key: row for key, row in catalog()['messages'].items() if key.startswith('lifecycle.native.')}
        self.assertEqual(len(rows), 69)
        for key, row in rows.items():
            with self.subTest(key=key):
                self.assertEqual(set(row), {'ko', 'en'})
                self.assertFalse(re.search(_KO["text_974c661cac98"], row['ko']))
                self.assertNotIn('—', row['ko'])
                self.assertEqual(set(re.findall(r'\{(\w+)\}', row['ko'])),
                                 set(re.findall(r'\{(\w+)\}', row['en'])))

    def test_current_language_and_placeholder_values_are_used(self):
        for language in ('ko', 'en'):
            set_language(language)
            text = lifecycle._ui('target', '', {'connection': _KO["text_9c69c88332df"], 'request': _KO["text_4ee908c1f48f"]})
            self.assertIn(_KO["text_9c69c88332df"], text)
            self.assertIn(_KO["text_4ee908c1f48f"], text)
            self.assertIn('Connection:' if language == 'en' else _KO["text_ee1b961ac104"], text)

    def test_search_confirmation_pins_language_and_preserves_user_request(self):
        set_language('en')
        self.client.requestExit()
        dialog = self.client.dialog
        self.assertEqual(dialog.windowTitle(), 'Exit app')
        self.assertEqual(dialog.property('efantas_language'), 'en')
        self.assertIn(_KO["text_671b840efba3"], self.labels(dialog))
        self.assertEqual(self.client.stop_button.text(), 'Stop search and exit')
        set_language('ko')
        self.state['search_generation'] = 13
        self.observe()
        self.assertIn('The search has changed.', self.client.detail.text())
        self.assertEqual(dialog.windowTitle(), 'Exit app')
        self.assertEqual(self.chain.prepared, [])

    def test_app_sidecars_translate_but_server_status_and_cancel_messages_stay_raw(self):
        self.chain.allow_stop = False
        self.chain.cancel_message = _KO["text_d15eb599bb49"]
        original_state = deepcopy(self.state)
        self.client.cancelPreparation()
        ko = self.client.snapshot()
        set_language('en')
        en = self.client.snapshot()
        self.assertEqual(en['app_reason_key'], 'lifecycle.native.stop_unavailable')
        self.assertEqual(en['app_message_key'], 'lifecycle.native.flow_cancelled')
        self.assertNotEqual(ko['reason'], en['reason'])
        self.assertNotEqual(ko['message'], en['message'])
        self.assertEqual(en['status_message'], original_state['search']['message'])
        self.assertEqual(en['deploy_cancel_message'], self.chain.cancel_message)
        self.assertEqual(self.state, original_state)

    def test_received_chain_text_that_matches_app_copy_has_no_translation_key(self):
        set_language('en')
        self.client.requestStop()
        self.client._stop(False)
        raw = _KO["text_ca76b038a75d"]
        self.chain.publish(action='stop_search', outcome='checking', message=raw)
        report = self.client.snapshot()
        self.assertEqual(report['message'], raw)
        self.assertEqual(report['app_message_key'], '')
        self.assertEqual(self.client.detail.text(), raw)

    def test_opening_confirmation_does_not_start_work_or_replace_pending_dialog(self):
        self.client.requestExit()
        original = self.client.dialog
        self.client.requestStop()
        self.assertIs(self.client.dialog, original)
        self.assertEqual(self.chain.prepared, [])
        self.assertEqual(self.window.exits, 0)

    def test_search_minimize_keeps_work_and_connection(self):
        self.window.show()
        self.client.requestExit()
        self.client.dialog.findChild(QPushButton, 'lifecycle-minimize').click()
        self.app.processEvents()
        self.assertTrue(self.window.isMinimized())
        self.assertTrue(self.client.connected)
        self.assertFalse(self.client.closed)
        self.assertEqual(self.chain.prepared, [])
        self.assertEqual(self.window.exits, 0)

    def test_stop_waits_for_acknowledgement_and_preserves_confirmed_target(self):
        set_language('en')
        self.client.requestExit()
        self.client._stop(True)
        self.client._stop(True)
        self.assertEqual(len(self.chain.prepared), 1)
        self.assertEqual(self.chain.prepared[0][0], {'action': 'stop_search', 'expected_generation': 12})
        self.assertIs(self.chain.prepared[0][1], self.client)
        self.assertEqual(self.window.exits, 0)
        self.chain.publish(action='stop_search', outcome='review',
                           review={'token': 'fixture-token', 'command': {'baseline': {'generation': 12, 'query_id': 'q-1'}}})
        self.assertEqual(self.chain.submitted, [('fixture-token', self.client)])
        self.chain.publish(action='stop_search', outcome='stopped', unresolved=True)
        self.app.processEvents()
        self.assertEqual(self.window.exits, 0)
        self.chain.publish(action='stop_search', outcome='stopped', unresolved=False)
        self.app.processEvents()
        self.assertEqual(self.window.exits, 1)
        self.assertTrue(self.window.exit_approved)

    def test_changed_query_and_disconnected_target_refuse_old_stop(self):
        self.client.requestExit()
        self.state['search']['query_id'] = 'q-2'
        self.observe()
        self.client._stop(True)
        self.assertFalse(self.client.stop_button.isEnabled())
        self.assertEqual(self.chain.prepared, [])
        self.client.dialog.reject()
        self.client.requestExit()
        self.window.api_client.connectionChanged.emit(json.dumps({'status': 'offline'}))
        self.client._stop(True)
        self.assertFalse(self.client.stop_button.isEnabled())
        self.assertEqual(self.chain.prepared, [])

    def test_preflight_changed_target_is_not_submitted(self):
        self.client.requestExit()
        self.client._stop(True)
        self.chain.publish(action='stop_search', outcome='review',
                           review={'token': 'fixture-token', 'command': {'baseline': {'generation': 12, 'query_id': 'q-2'}}})
        self.assertEqual(self.chain.submitted, [])
        self.assertFalse(self.client.busy)
        self.assertIn(_KO["text_e0263c9ad4b6"], self.client.message)
        self.assertEqual(self.window.exits, 0)

    def test_back_clears_later_exit_intent(self):
        self.client.requestExit()
        self.client._stop(True)
        self.client.dialog.reject()
        self.chain.publish(action='stop_search', outcome='stopped', unresolved=False)
        self.app.processEvents()
        self.assertEqual(self.window.exits, 0)

    def test_cancel_preparation_does_not_stop_server_work(self):
        cancelled = []
        self.window.prompt_flow = SimpleNamespace(active=True, loading=False, state={'phase': 'review'},
                                                  cancel=lambda: cancelled.append(True))
        set_language('en')
        self.client.cancelPreparation()
        self.assertEqual(cancelled, [True])
        self.assertEqual(self.chain.prepared, [])
        self.assertEqual(self.chain.cancelled, 0)
        self.assertIn('next steps were cancelled', self.client.snapshot()['message'])

    def test_photo_language_is_pinned_and_backend_error_is_preserved(self):
        photo = self.use_photo()
        photo.value['error'] = {'message': _KO["text_3d17cb81569d"]}
        photo.value['quick_answer'] = {'state': 'running'}
        set_language('en')
        self.client.requestExit()
        self.assertEqual(self.client.photo_dialog.windowTitle(), 'Analysis, capture and app exit')
        before = deepcopy(photo.value)
        set_language('ko')
        photo.publish()
        self.assertIn('Analysis is running on the server.', self.client.photo_detail.text())
        self.assertIn(_KO["text_3d17cb81569d"], self.client.photo_detail.text())
        self.assertIn('does not cancel the transfer or charges', self.client.photo_detail.text())
        self.assertEqual(photo.value, before)

    def test_photo_stop_waits_for_terminal_state_without_automatic_retry(self):
        photo = self.use_photo()
        self.state['search']['status'] = 'stopped'
        self.observe()
        self.client.requestExit()
        self.client._stop_photo_for_exit()
        self.client._stop_photo_for_exit()
        self.assertEqual(photo.cancels, 1)
        self.assertEqual(self.window.exits, 0)
        self.client.refresh()
        self.assertGreater(photo.refreshes, 0)
        photo.value['run']['state'] = 'cancelled'
        photo.publish()
        self.app.processEvents()
        self.assertEqual(self.window.exits, 1)

    def test_changed_photo_run_or_server_refuses_stale_cancel(self):
        photo = self.use_photo()
        self.client.requestExit()
        photo.value['server_instance_id'] = 'other-server'
        photo.publish()
        self.client._stop_photo_for_exit()
        self.assertEqual(photo.cancels, 0)
        self.assertFalse(self.client.photo_stop.isEnabled())
        self.assertIn(_KO["text_7a79851d183a"], self.client.photo_detail.text())

    def test_capture_target_is_separate_and_changed_session_refuses_stale_stop(self):
        photo = self.use_photo()
        photo.value.update(run=None, session={'session_id': 'session-1', 'state': 'active'})
        set_language('en')
        self.client.requestExit()
        self.assertFalse(self.client.photo_stop.isEnabled())
        self.assertTrue(self.client.photo_session_stop.isEnabled())
        self.assertIn('separate from stopping analysis', self.client.photo_detail.text())
        self.client._stop_capture_for_exit()
        self.assertEqual(photo.stops, 1)
        photo.value['session']['session_id'] = 'session-2'
        photo.publish()
        self.client._stop_capture_for_exit()
        self.assertEqual(photo.stops, 1)
        self.assertEqual(photo.cancels, 0)

    def test_photo_minimize_keeps_analysis_running(self):
        photo = self.use_photo()
        self.window.show()
        self.client.requestExit()
        self.client.photo_dialog.findChild(QPushButton, 'photo-exit-minimize').click()
        self.app.processEvents()
        self.assertTrue(self.window.isMinimized())
        self.assertEqual(photo.cancels, 0)
        self.assertEqual(photo.stops, 0)
        self.assertEqual(self.window.exits, 0)

    def test_local_model_installation_exit_keeps_work_on_minimize(self):
        self.window.local_llm_client = SimpleNamespace(blocker=lambda: 'fixture-pending')
        set_language('en')
        self.window.show()
        self.client.requestExit()
        dialog = self.client.local_llm_dialog
        self.assertEqual(dialog.windowTitle(), 'Model installation and app exit')
        self.assertIn('may continue after the app exits', self.labels(dialog))
        set_language('ko')
        self.client.refresh()
        self.assertEqual(dialog.property('efantas_language'), 'en')
        dialog.findChild(QPushButton, 'local-llm-exit-minimize').click()
        self.app.processEvents()
        self.assertTrue(self.window.isMinimized())
        self.assertEqual(self.window.exits, 0)
        self.assertEqual(self.chain.cancelled, 0)

    def test_app_only_exit_confirmation_uses_opening_language_and_requires_yes(self):
        set_language('en')
        self.client.requestExit()
        set_language('ko')
        with patch.object(lifecycle._inline, 'question', return_value=QMessageBox.StandardButton.No) as question:
            self.client._exit_only()
        self.assertEqual(question.call_args.args[1], 'Exit app only')
        self.assertIn('without checking', question.call_args.args[2])
        self.assertEqual(question.call_args.args[-1], QMessageBox.StandardButton.No)
        self.assertEqual(self.window.exits, 0)
        with patch.object(lifecycle._inline, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.client._exit_only()
        self.assertEqual(self.window.exits, 1)
        self.assertEqual(self.chain.prepared, [])

    def test_active_environment_preparation_prevents_exit(self):
        self.window.setup_client = SimpleNamespace(phase='installing')
        set_language('en')
        self.client.finish_exit()
        self.assertEqual(self.window.exits, 0)
        self.assertEqual(self.client.snapshot()['app_message_key'], 'lifecycle.native.setup_installing')
        self.assertIn('when preparation is complete', self.client.snapshot()['message'])


class Capture(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.active = False
        self.status = 'idle'
        self.stops = 0

    def getState(self):
        return json.dumps({'status': self.status})

    def publish(self, status):
        self.active = status != 'idle'
        self.status = status
        self.stateChanged.emit(self.getState())

    def endPreview(self):
        self.stops += 1
        self.publish('idle')


class NativePaneCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('en')
        self.inline = lifecycle._inline
        self.window = QMainWindow()
        self.capture = Capture()
        self.window.photo_tasks = SimpleNamespace(app_capture=self.capture)
        self.host = self.inline.InlineDialogHost(self.window, QWidget())
        self.window.setCentralWidget(self.host)
        self.window.resize(850, 650)
        self.window.show()

    def tearDown(self):
        self.host.shutdown()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        set_language('ko')

    def parent(self, title=_KO["text_ec19e640a665"]):
        dialog = QDialog(self.window)
        dialog.setWindowTitle(title)
        self.inline.present_dialog(dialog)
        return dialog

    def test_nested_question_inherits_opening_language_and_keeps_default_no(self):
        parent = self.parent()
        set_language('ko')
        checks = []

        def answer():
            box = self.host.entries[-1]['dialog']
            entry = self.host.entries[-1]
            checks.extend([
                isinstance(box, QMessageBox),
                box.property('efantas_language') == 'en',
                box.button(QMessageBox.StandardButton.Yes).text() == 'Continue',
                box.button(QMessageBox.StandardButton.No).text() == 'Cancel',
                box.standardButton(box.defaultButton()) == QMessageBox.StandardButton.No,
                box.textFormat() == Qt.TextFormat.PlainText,
                box.text() == _KO["text_f5d446e9f6a0"],
                box.windowTitle() == _KO["text_82e16c6ed36a"],
                entry['frame'].findChild(QPushButton, 'inline-native-back').text() == 'Back',
            ])
            box.button(QMessageBox.StandardButton.No).click()

        QTimer.singleShot(20, answer)
        result = self.inline.question(parent, _KO["text_82e16c6ed36a"], _KO["text_f5d446e9f6a0"])
        self.assertEqual(result, QMessageBox.StandardButton.No)
        self.assertTrue(all(checks), checks)
        self.assertEqual(len(self.host.entries), 1)
        self.assertEqual(parent.windowTitle(), _KO["text_ec19e640a665"])

    def test_capture_status_and_stop_use_each_panes_opening_language(self):
        parent = self.parent()
        set_language('ko')
        child = QDialog(parent)
        child.setProperty('efantas_language', 'ko')
        self.inline.present_dialog(child)
        self.capture.publish('preview')
        first, second = self.host.entries
        self.assertEqual(first['capture_label'].text(), 'Previewing input from this PC')
        self.assertEqual(first['capture_stop'].text(), 'Stop preview')
        self.assertEqual(second['capture_label'].text(), _KO["text_51cbd0024e78"])
        self.assertEqual(second['capture_stop'].text(), _KO["text_084a37f3bbb4"])
        set_language('en')
        self.capture.publish('sending')
        self.assertEqual(first['capture_label'].text(), 'Sending input from this PC')
        self.assertEqual(second['capture_label'].text(), _KO["text_296f2e6c568f"])
        self.assertEqual(first['capture_stop'].text(), 'Stop capture')
        second['capture_stop'].click()
        self.assertEqual(self.capture.stops, 1)
        self.assertFalse(first['capture_stop'].isVisible())
        self.assertFalse(second['capture_stop'].isVisible())

    def test_child_pane_inherits_parent_locale_before_reparenting(self):
        parent = self.parent()
        set_language('ko')
        child = QDialog(parent)
        self.inline.present_dialog(child)
        self.assertEqual(child.property('efantas_language'), 'en')
        self.assertEqual(self.host.entries[-1]['language'], 'en')
        heading = self.host.entries[-1]['frame'].findChild(QLabel, 'inline-native-title')
        self.assertEqual(heading.text(), 'Settings')
        self.assertEqual(heading.textFormat(), Qt.TextFormat.PlainText)

    def test_item_picker_controls_inherit_locale_and_cancellation_is_unchanged(self):
        parent = self.parent()
        set_language('ko')
        checks = []

        def cancel():
            dialog = self.host.entries[-1]['dialog']
            checks.extend([isinstance(dialog, QInputDialog), dialog.okButtonText() == 'Select',
                           dialog.cancelButtonText() == 'Cancel', dialog.textValue() == _KO["text_e462fd0bb6ea"]])
            dialog.reject()

        QTimer.singleShot(20, cancel)
        result = self.inline.get_item(parent, 'Raw title', 'Raw label', [_KO["text_e462fd0bb6ea"], 'Other'], 0, False)
        self.assertEqual(result, ('', False))
        self.assertTrue(all(checks), checks)
        self.assertEqual(len(self.host.entries), 1)

    def test_standalone_qt_fallback_preserves_text_buttons_and_safe_default(self):
        with patch.object(self.inline.QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as question:
            result = self.inline.question(None, 'Raw title', _KO["text_37887764da0e"])
        self.assertEqual(result, QMessageBox.StandardButton.No)
        self.assertEqual(question.call_args.args, (None, 'Raw title', _KO["text_37887764da0e"],
                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                         QMessageBox.StandardButton.No))
        self.assertEqual(self.host.entries, [])


if __name__ == '__main__':
    unittest.main()
