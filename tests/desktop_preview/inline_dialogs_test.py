"""Exercise actual native panes and cancellation, without secrets or servers."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "inline_dialogs_test.json").read_text(encoding="utf-8")
)

import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFileSystemModel, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QVBoxLayout, QWidget)


def load(name):
    spec = importlib.util.spec_from_file_location('inline_test_' + name,
        Path(__file__).resolve().parents[2] / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


inline = load('inline_dialogs')
settings = load('settings')


class Capture(QObject):
    stateChanged = Signal(str)
    def __init__(self, parent):
        super().__init__(parent)
        self.active = False
        self.status = 'idle'
        self.stops = 0
    def getState(self):
        import json
        return json.dumps({'status': self.status})
    def set_status(self, status):
        self.status = status
        self.active = status != 'idle'
        self.stateChanged.emit(self.getState())
    def endPreview(self):
        self.stops += 1
        self.set_status('idle')


class InlineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QMainWindow()
        self.capture = Capture(self.window)
        self.window.photo_tasks = SimpleNamespace(app_capture=self.capture)
        self.workspace = QWidget()
        self.host = inline.InlineDialogHost(self.window, self.workspace)
        self.window.setCentralWidget(self.host)
        self.window.resize(900, 700)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.host.shutdown()
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def dialog(self, parent=None):
        result = QDialog(parent or self.window)
        result.setWindowTitle(_KO["text_425cd68b04f0"])
        QVBoxLayout(result).addWidget(QLineEdit('example', result))
        return result

    def observe_modal(self, invoke, observe, close):
        """Capture callback observations, then fail outside Qt's nested loop."""
        observed = {}
        def complete():
            try:
                dialog = self.host.entries[-1]['dialog']
                observed['callback_ran'] = True
                observed.update(observe(dialog))
                close(dialog)
            except Exception as error:
                observed['callback_error'] = repr(error)
                self.host.shutdown()

        def expire():
            observed['timed_out'] = True
            self.host.shutdown()
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QDialog):
                    QDialog.reject(widget)

        action, deadline = QTimer(self.window), QTimer(self.window)
        action.setSingleShot(True); action.timeout.connect(complete)
        deadline.setSingleShot(True); deadline.timeout.connect(expire)
        action.start(20); deadline.start(2000)
        try:
            result = invoke()
        finally:
            action.stop(); deadline.stop()
            action.deleteLater(); deadline.deleteLater()
        self.assertNotIn('callback_error', observed, observed)
        self.assertNotIn('timed_out', observed, observed)
        self.assertTrue(observed.get('callback_ran'), observed)
        return result, observed

    def test_async_form_is_child_in_main_display_and_back_cancels(self):
        dialog = self.dialog()
        finished = []
        dialog.finished.connect(finished.append)
        inline.present_dialog(dialog)
        self.app.processEvents()
        self.assertIs(inline.host_for(dialog), self.host)
        self.assertFalse(dialog.isWindow())
        self.assertFalse(self.workspace.isVisible())
        self.assertTrue(dialog.isVisible())
        self.assertEqual([w for w in self.app.topLevelWidgets() if w.isVisible()], [self.window])
        from PySide6.QtWidgets import QPushButton
        self.host.entries[-1]['frame'].findChild(QPushButton, 'inline-native-back').click()
        self.assertEqual(finished, [QDialog.DialogCode.Rejected])
        self.assertIs(self.host.currentWidget(), self.workspace)
        self.assertTrue(self.window.isEnabled())

    def test_execute_keeps_event_loop_responsive_and_returns_accept(self):
        dialog = self.dialog()
        ticks = []
        timer = QTimer(self.window)
        timer.setInterval(5)
        timer.timeout.connect(lambda: ticks.append(True))
        timer.start()
        QTimer.singleShot(40, dialog.accept)
        self.assertEqual(inline.exec_dialog(dialog), QDialog.DialogCode.Accepted)
        timer.stop()
        self.assertGreater(len(ticks), 1)
        self.assertEqual(self.host.entries, [])
        self.assertIs(self.host.currentWidget(), self.workspace)

    def test_explicit_safe_focus_survives_deferred_initial_focus(self):
        dialog = QDialog(self.window)
        layout = QVBoxLayout(dialog)
        stop = QPushButton(_KO["text_ab79879f88e5"], dialog)
        back = QPushButton(_KO["text_f090ebd52713"], dialog)
        back.setDefault(True)
        layout.addWidget(stop)
        layout.addWidget(back)
        inline.present_dialog(dialog)
        back.setFocus()
        self.app.processEvents()
        # QWidget also remembers focus while a compositor has not activated
        # the main window yet (as on an Xvfb display without a window manager).
        self.assertIs(dialog.focusWidget(), back)

    def test_nested_confirmation_returns_to_form_and_default_is_no(self):
        parent = self.dialog()
        inline.present_dialog(parent)
        def observe(box):
            return {'message_box': isinstance(box, QMessageBox),
                    'default': box.standardButton(box.defaultButton()),
                    'window': box.isWindow(), 'format': box.textFormat()}
        answer, observed = self.observe_modal(
            lambda: inline.question(parent, _KO["text_1aa5857311b6"], _KO["text_a595899088b5"]),
            observe, lambda box: box.button(QMessageBox.StandardButton.No).click())
        self.assertTrue(observed['message_box'])
        self.assertEqual(observed['default'], QMessageBox.StandardButton.No)
        self.assertFalse(observed['window'])
        self.assertEqual(observed['format'], Qt.TextFormat.PlainText)
        self.assertEqual(answer, QMessageBox.StandardButton.No)
        self.assertEqual(len(self.host.entries), 1)
        self.assertTrue(parent.isVisible())
        parent.reject()

    def test_remote_title_is_literal_text(self):
        dialog = self.dialog()
        dialog.setWindowTitle(_KO["text_8b74d4119919"])
        inline.present_dialog(dialog)
        heading = self.host.entries[-1]['frame'].findChild(QLabel, 'inline-native-title')
        self.assertEqual(heading.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(heading.text(), dialog.windowTitle())

    def test_capture_status_and_stop_remain_available_in_nested_native_pane(self):
        parent = self.dialog()
        inline.present_dialog(parent)
        self.capture.set_status('preview')
        first = self.host.entries[-1]
        self.assertTrue(first['capture_stop'].isVisible())
        self.assertEqual(first['capture_stop'].text(), _KO["text_084a37f3bbb4"])
        child = self.dialog(parent)
        inline.present_dialog(child)
        self.capture.set_status('sending')
        top = self.host.entries[-1]
        self.assertFalse(self.workspace.isVisible())
        self.assertTrue(top['capture_stop'].isVisible())
        self.assertEqual(top['capture_label'].text(), _KO["text_296f2e6c568f"])
        top['capture_stop'].click()
        self.assertEqual(self.capture.stops, 1)
        self.assertFalse(top['capture_stop'].isVisible())
        child.reject()
        self.assertFalse(first['capture_stop'].isVisible())

    def test_parent_rejection_closes_nested_form(self):
        parent = self.dialog()
        child = self.dialog(parent)
        inline.present_dialog(parent)
        inline.present_dialog(child)
        parent.reject()
        self.assertEqual(self.host.entries, [])
        self.assertEqual(child.result(), QDialog.DialogCode.Rejected)
        self.assertIs(self.host.currentWidget(), self.workspace)

    def test_shutdown_releases_blocking_wait_and_never_disables_window(self):
        dialog = self.dialog()
        result, observed = self.observe_modal(
            lambda: inline.exec_dialog(dialog),
            lambda shown: {'expected': shown is dialog, 'window': shown.isWindow()},
            lambda shown: self.host.shutdown())
        self.assertTrue(observed['expected']); self.assertFalse(observed['window'])
        self.assertEqual(result, QDialog.DialogCode.Rejected)
        self.assertEqual(self.host.entries, [])
        self.assertTrue(self.window.isEnabled())

    def test_final_teardown_releases_form_that_refuses_ordinary_cancel(self):
        class BusyDialog(QDialog):
            def reject(self):
                pass
        dialog = BusyDialog(self.window)
        result, observed = self.observe_modal(
            lambda: inline.exec_dialog(dialog),
            lambda shown: {'expected': shown is dialog, 'window': shown.isWindow()},
            lambda shown: self.host.shutdown())
        self.assertTrue(observed['expected']); self.assertFalse(observed['window'])
        self.assertEqual(result, QDialog.DialogCode.Rejected)
        self.assertEqual(self.host.entries, [])

    def test_resizing_does_not_add_windows_or_lose_form(self):
        dialog = self.dialog()
        inline.present_dialog(dialog)
        for width, height in ((760, 600), (1280, 720), (1440, 960)):
            self.window.resize(width, height)
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertLessEqual(dialog.width(), self.host.width())
            self.assertFalse(dialog.isWindow())

    def test_file_picker_cancellation_is_empty_and_does_not_expose_path(self):
        def observe(dialog):
            return {'file_dialog': isinstance(dialog, QFileDialog),
                    'non_native': dialog.testOption(QFileDialog.Option.DontUseNativeDialog),
                    'window': dialog.isWindow()}
        result, observed = self.observe_modal(
            lambda: inline.get_open_file_name(self.window, _KO["text_3195f5e62186"]),
            observe, lambda dialog: dialog.reject())
        self.assertTrue(observed['file_dialog'])
        self.assertTrue(observed['non_native'])
        self.assertFalse(observed['window'])
        self.assertEqual(result, ('', ''))
        self.assertEqual(self.host.entries, [])

    def test_explicit_file_picker_selection_returns_selected_file(self):
        with tempfile.TemporaryDirectory(prefix='efantas-inline-file-') as directory:
            chosen = Path(directory) / 'model.onnx'
            chosen.write_bytes(b'synthetic')
            observed = {}
            def finish_unexpected_dialogs():
                self.host.shutdown()
                for widget in QApplication.topLevelWidgets():
                    if isinstance(widget, QDialog):
                        widget.reject()

            def accept():
                try:
                    dialog = self.host.entries[-1]['dialog']
                    model = dialog.findChild(QFileSystemModel)
                    if model is None or not model.index(str(chosen)).isValid():
                        return
                    # The embedded offscreen picker needs explicit filename input.
                    filename = dialog.findChild(QLineEdit, 'fileNameEdit')
                    if filename is None:
                        return
                    filename.setText(chosen.name)
                    if dialog.selectedFiles() != [str(chosen)]:
                        return
                    dialog.accept()
                except Exception as error:
                    observed['callback_error'] = repr(error)
                    finish_unexpected_dialogs()

            def expire():
                observed['timed_out'] = True
                finish_unexpected_dialogs()

            # QFileSystemModel is asynchronous; both callbacks must close even
            # a regressed standalone picker, then report failure outside Qt.
            choose, deadline = QTimer(self.window), QTimer(self.window)
            choose.setInterval(50); choose.timeout.connect(accept)
            deadline.setSingleShot(True); deadline.timeout.connect(expire)
            choose.start(); deadline.start(3000)
            try:
                filename, chosen_filter = inline.get_open_file_name(self.window, _KO["text_3195f5e62186"], directory, _KO["text_c63f413549ca"])
            finally:
                choose.stop(); deadline.stop()
                choose.deleteLater(); deadline.deleteLater()
            self.assertNotIn('callback_error', observed, observed)
            self.assertNotIn('timed_out', observed, observed)
            self.assertEqual(Path(filename), chosen)
            self.assertEqual(chosen_filter, _KO["text_c63f413549ca"])

    def test_multifile_save_folder_and_role_cancellations(self):
        for function, expected in (
                (lambda: inline.get_open_file_names(self.window, _KO["text_017e7d474789"]), ([], '')),
                (lambda: inline.get_save_file_name(self.window, _KO["text_d50bf49aba72"]), ('', '')),
                (lambda: inline.get_existing_directory(self.window, _KO["text_ab437c2c5679"]), ''),
                (lambda: inline.get_item(self.window, _KO["text_f97a2941030c"], _KO["text_7258c1713292"], ['CV', 'sLLM'], 1, False), ('', False))):
            result, observed = self.observe_modal(
                function, lambda dialog: {'hosted': inline.host_for(dialog) is self.host,
                                          'visible': dialog.isVisible(), 'window': dialog.isWindow()},
                lambda dialog: dialog.reject())
            self.assertTrue(observed['hosted']); self.assertTrue(observed['visible'])
            self.assertFalse(observed['window'])
            self.assertEqual(result, expected)
            self.assertIs(self.host.currentWidget(), self.workspace)

    def question_window(self):
        """A close-style question: a long wrapped line, a check box and a risky button first, Go back last. (With a
        push button first, QDialog itself would move the focus to a default Go back.)"""
        dialog = QDialog(self.window)
        dialog.setWindowTitle('Close the app')
        dialog.setProperty('efantas_language', 'en')
        layout = QVBoxLayout(dialog)
        label = QLabel('Closing the app does not stop the analysis server. It keeps running for other connections. ' * 2)
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addWidget(QCheckBox('Do not ask again', dialog))
        stop = QPushButton('Stop the server and close', dialog)
        layout.addWidget(stop)
        status = QLabel(dialog)
        status.setWordWrap(True)
        status.hide()
        layout.addWidget(status)
        back = QPushButton('Go back', dialog)
        back.clicked.connect(dialog.reject)
        layout.addWidget(back)
        return dialog, stop, status, back

    def test_window_question_is_a_small_modal_window_over_the_workspace(self):
        self.window.resize(760, 560)
        self.app.processEvents()
        dialog, stop, _status, back = self.question_window()
        finished = []
        dialog.finished.connect(finished.append)
        self.assertIs(inline.present_window(dialog, self.window, focus=back), dialog)
        self.app.processEvents()
        self.assertTrue(dialog.isWindow())
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.host.entries, [])
        self.assertIs(self.host.currentWidget(), self.workspace)
        self.assertTrue(self.workspace.isVisible(), 'the workspace stays in view behind it')
        self.assertIsNone(inline.host_for(dialog))
        self.assertIs(dialog.parentWidget(), self.window)
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.WindowModal)
        self.assertIs(QApplication.activeModalWidget(), dialog)
        self.assertIs(dialog.focusWidget(), back)
        self.assertTrue(back.isDefault())
        self.assertFalse(stop.isDefault(), 'Enter never presses the risky first button')
        self.assertTrue(dialog.property('efantasNativeSurface'), 'themed like a standalone form')
        self.assertTrue(420 <= dialog.width() <= 520, dialog.width())
        self.assertGreaterEqual(dialog.height(), dialog.layout().totalHeightForWidth(dialog.width()))
        centre, middle = dialog.frameGeometry().center(), self.window.frameGeometry().center()
        self.assertLessEqual(abs(centre.x() - middle.x()), 12, (centre, middle))
        self.assertLessEqual(abs(centre.y() - middle.y()), 45, (centre, middle))
        self.assertIs(inline.present_window(dialog, self.window, focus=back), dialog)
        self.assertEqual([w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()], [dialog],
                         'presenting it again raises the same window')
        QTest.keyClick(back, Qt.Key.Key_Escape)
        self.assertEqual(finished, [QDialog.DialogCode.Rejected], 'Esc is Go back')
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.host.entries, [])
        dialog.deleteLater()

    def test_window_question_grows_and_shrinks_with_its_text(self):
        dialog, _stop, status, back = self.question_window()
        inline.present_window(dialog, self.window, focus=back)
        self.app.processEvents()
        width, height = dialog.width(), dialog.height()
        status.setText('Stopping the analysis server on this PC. The app stays open until it has stopped. ' * 3)
        status.show()
        self.app.processEvents()
        self.app.processEvents()
        self.assertEqual(dialog.width(), width, 'one width')
        self.assertGreater(dialog.height(), height)
        self.assertGreaterEqual(dialog.height(), dialog.layout().totalHeightForWidth(width), 'the new line is not cut off')
        self.assertLessEqual(back.geometry().bottom(), dialog.contentsRect().bottom())
        status.hide()
        self.app.processEvents()
        self.app.processEvents()
        self.assertEqual(dialog.height(), height)
        dialog.reject()
        dialog.deleteLater()

    def test_question_from_a_small_window_opens_over_it_not_in_the_workspace(self):
        dialog, _stop, _status, back = self.question_window()
        inline.present_window(dialog, self.window, focus=back)
        self.app.processEvents()
        observed = {}

        def answer():
            box = QApplication.activeModalWidget()
            observed.update(message_box=isinstance(box, QMessageBox), panes=len(self.host.entries),
                            over=box is not None and box.parentWidget() is dialog, window=box is not None and box.isWindow())
            if isinstance(box, QMessageBox):
                observed.update(default=box.standardButton(box.defaultButton()),
                                labels=(box.button(QMessageBox.StandardButton.Yes).text(), box.button(QMessageBox.StandardButton.No).text()),
                                themed=bool(box.property('efantasNativeSurface')), language=box.property('efantas_language'))
                box.button(QMessageBox.StandardButton.No).click()

        def expire():
            # A question asked in the workspace the small window blocks could never be answered: end it.
            observed['timed_out'] = True
            for entry in list(self.host.entries):
                entry['dialog'].reject()
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QMessageBox) and widget.isVisible():
                    widget.reject()

        action, deadline = QTimer(self.window), QTimer(self.window)
        action.setSingleShot(True); action.timeout.connect(answer)
        deadline.setSingleShot(True); deadline.timeout.connect(expire)
        action.start(30); deadline.start(2000)
        try:
            result = inline.question(dialog, 'Exit app only', 'Exit only the app?')
        finally:
            action.stop(); deadline.stop()
            action.deleteLater(); deadline.deleteLater()
        self.assertNotIn('timed_out', observed, observed)
        self.assertTrue(observed.get('message_box'), observed)
        self.assertEqual(observed['panes'], 0)
        self.assertTrue(observed['over'])
        self.assertTrue(observed['window'])
        self.assertEqual(observed['default'], QMessageBox.StandardButton.No)
        self.assertEqual(observed['labels'], ('Continue', 'Cancel'), 'the app\'s own button names, as in the workspace')
        self.assertTrue(observed['themed'])
        self.assertEqual(observed['language'], 'en')
        self.assertEqual(result, QMessageBox.StandardButton.No)
        self.assertTrue(dialog.isVisible(), 'the small window stays open for its next choice')
        dialog.reject()
        dialog.deleteLater()

    def test_standalone_dialog_preserves_regular_qt_contract(self):
        dialog = QDialog()
        self.assertIsNone(inline.host_for(dialog))
        QTimer.singleShot(20, dialog.accept)
        self.assertEqual(inline.exec_dialog(dialog), QDialog.DialogCode.Accepted)
        with patch.object(inline.QFileDialog, 'getOpenFileName', return_value=('sample.onnx', 'model')) as picker:
            self.assertEqual(inline.get_open_file_name(None, _KO["text_8827e651f500"]), ('sample.onnx', 'model'))
            picker.assert_called_once()
        with patch.object(inline.QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as question:
            self.assertEqual(inline.question(None, _KO["text_8827e651f500"], _KO["text_a595899088b5"]), QMessageBox.StandardButton.No)
            question.assert_called_once()
        dialog.deleteLater()

    def test_option_id_picker_accepts_and_cancels_inside_workspace(self):
        choices = [('detector', 'Same label'), ('matcher', 'Same label')]
        observed = {}

        def invoke(accept):
            # Qt callbacks swallow assertion exceptions. Capture observations,
            # always close the pane, and assert after the nested event loop exits.
            def complete():
                dialog = None
                try:
                    dialog = self.host.entries[-1]['dialog']
                    if accept:
                        options = dialog.findChild(QComboBox)
                        observed['selected'] = options.currentData()
                        observed['buddy'] = any(label.buddy() is options for label in dialog.findChildren(QLabel))
                        observed['accessible_name'] = options.accessibleName()
                        options.setCurrentIndex(options.findData('detector'))
                except Exception as error:
                    observed['callback_error'] = repr(error)
                finally:
                    if dialog is not None:
                        dialog.accept() if accept else dialog.reject()

            def expire():
                observed['timed_out'] = True
                for entry in list(self.host.entries):
                    entry['dialog'].reject()
                for widget in QApplication.topLevelWidgets():
                    if isinstance(widget, QDialog):
                        widget.reject()

            action = QTimer(self.window)
            action.setSingleShot(True)
            action.timeout.connect(complete)
            deadline = QTimer(self.window)
            deadline.setSingleShot(True)
            deadline.timeout.connect(expire)
            action.start(20)
            deadline.start(2000)
            try:
                return inline.get_item_id(self.window, 'Role', 'Select role', choices, 'matcher' if accept else None)
            finally:
                action.stop()
                deadline.stop()
                action.deleteLater()
                deadline.deleteLater()

        result = invoke(True)
        self.assertNotIn('timed_out', observed, observed)
        self.assertNotIn('callback_error', observed, observed)
        self.assertEqual(observed['selected'], 'matcher')
        self.assertTrue(observed['buddy'])
        self.assertEqual(observed['accessible_name'], 'Select role')
        self.assertEqual(result, ('detector', True))
        self.assertIs(self.host.currentWidget(), self.workspace)
        self.assertEqual(invoke(False), (None, False))
        self.assertNotIn('timed_out', observed, observed)
        self.assertNotIn('callback_error', observed, observed)
        self.assertIs(self.host.currentWidget(), self.workspace)


class MotionPreferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_animation_preference_persists_and_rejects_non_bool(self):
        with tempfile.TemporaryDirectory(prefix='efantas-motion-') as directory:
            prefs = settings.DesktopSettings(directory)
            self.assertTrue(prefs.motion)
            prefs.save(motion=False)
            self.assertFalse(settings.DesktopSettings(directory).motion)
            before = prefs.path.read_bytes()
            with self.assertRaises(ValueError):
                prefs.save(motion=1)
            self.assertEqual(before, prefs.path.read_bytes())
            self.assertFalse(prefs.motion)

    def test_native_switch_matches_published_state(self):
        import json
        with tempfile.TemporaryDirectory(prefix='efantas-motion-') as directory:
            prefs = settings.DesktopSettings(directory)
            client = settings.SettingsClient(prefs, lambda _factor: None)
            published = []
            client.stateChanged.connect(lambda raw: published.append(json.loads(raw)))
            dialog = settings.SettingsDialog(prefs, _KO["text_13600491df18"])
            dialog.motion.setChecked(False)
            dialog.accept()
            client.refresh()
            self.assertFalse(published[-1]['motion'])
            client.update('{"motion": true}')
            self.assertTrue(published[-1]['motion'])
            client.update('{"motion": "yes"}')
            self.assertTrue(prefs.motion)
            self.assertTrue(published[-1]['error'])
            dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()
