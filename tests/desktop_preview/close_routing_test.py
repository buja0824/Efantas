"""The user's close button asks what to do (minimize, close, or also stop this PC's server) even when nothing runs;
closes the app makes itself (the start-up screen giving up, an approved exit) keep the exit review only."""
import atexit
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from qt_test_isolation import isolate_qt_paths

QT_ROOT = tempfile.mkdtemp(prefix='efantas-close-routing-qt-')
atexit.register(shutil.rmtree, QT_ROOT, True)
isolate_qt_paths(QT_ROOT)

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QMessageBox, QPushButton, QWidget

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
APP = QApplication.instance() or QApplication([])
_spec = importlib.util.spec_from_file_location('close_routing_launch', ROOT / 'launch.py')
launch = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(launch)


def load(name):
    spec = importlib.util.spec_from_file_location('close_routing_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class FakeClose:
    """A close event with a chosen spontaneous(): Qt marks a window manager's close (the system title bar, Alt+F4, the
    taskbar or dock) spontaneous, and a test cannot build such a QCloseEvent."""
    def __init__(self, spontaneous):
        self.value, self.accepted = spontaneous, True

    def spontaneous(self):
        return self.value

    def ignore(self):
        self.accepted = False

    def accept(self):
        self.accepted = True


class CloseRoutingTest(unittest.TestCase):
    def window(self, **values):
        calls = []
        lifecycle = SimpleNamespace(requestClose=lambda: calls.append('ask'), requestExit=lambda: calls.append('review'))
        return SimpleNamespace(**{'interactive_exit': True, 'exit_approved': False, 'closed': False, 'user_close': False, 'lifecycle': lifecycle, **values}), calls

    def test_own_title_bar_close_asks_and_other_closes_keep_the_review(self):
        window, calls = self.window(user_close=True)
        event = QCloseEvent()
        launch.PreviewWindow.closeEvent(window, event)
        self.assertEqual(calls, ['ask']); self.assertFalse(event.isAccepted()); self.assertFalse(window.user_close)
        launch.PreviewWindow.closeEvent(window, QCloseEvent())
        self.assertEqual(calls, ['ask', 'review'], 'a programmatic close (not the user) is reviewed, not asked')

    def test_every_kind_of_close_goes_to_the_question_or_to_the_review(self):
        # (spontaneous, user_close, saving_session): asks
        table = {(True, False, False): True,    # the window manager: the system title bar, Alt+F4, the taskbar or dock
                 (False, True, False): True,    # the app's own close button
                 (True, True, False): True,
                 (False, False, False): False,  # a close the app makes itself (the start-up screen giving up)
                 (True, False, True): False,    # the desktop session is ending
                 (False, True, True): False,
                 (True, True, True): False,
                 (False, False, True): False}
        for (spontaneous, user_close, saving), asks in table.items():
            with self.subTest(spontaneous=spontaneous, user_close=user_close, saving_session=saving):
                self.assertIs(launch.close_asks(spontaneous, user_close, saving), asks)
                calls = []
                lifecycle = SimpleNamespace(in_close_event=False)
                lifecycle.requestClose = lambda: calls.append(('ask', lifecycle.in_close_event))
                lifecycle.requestExit = lambda: calls.append(('review', lifecycle.in_close_event))
                window = SimpleNamespace(interactive_exit=True, exit_approved=False, closed=False, user_close=user_close, lifecycle=lifecycle)
                event = FakeClose(spontaneous)
                session = SimpleNamespace(instance=lambda: SimpleNamespace(isSavingSession=lambda: saving))
                with mock.patch.object(launch, 'QApplication', session):
                    launch.PreviewWindow.closeEvent(window, event)
                self.assertEqual(calls, [('ask' if asks else 'review', True)], 'routed while the close event is marked')
                self.assertFalse(event.accepted); self.assertFalse(window.user_close); self.assertFalse(lifecycle.in_close_event)

    def test_window_chrome_close_marks_the_close_as_the_users(self):
        chrome = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location('close_routing_chrome', ROOT / 'window_chrome.py'))
        spec.loader.exec_module(chrome)
        seen = []
        target = SimpleNamespace(user_close=False)
        target.close = lambda: seen.append(target.user_close)
        chrome.WindowChrome.close(SimpleNamespace(window=target))
        self.assertEqual(seen, [True])


class Photo(QObject):
    stateChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.value = {'server_instance_id': 'fixture-server', 'can_write': True, 'busy': False, 'pending_command': None, 'run': None}

    def getState(self):
        return json.dumps(self.value)

    def refresh(self):
        pass


class Window(QMainWindow):
    """The smallest window for a real close: PreviewWindow.closeEvent makes the decision and a stand-in replaces the
    app's teardown (the decision branch never reaches it)."""
    def __init__(self):
        super().__init__()
        self.interactive_exit, self.exit_approved, self.closed, self.user_close = True, False, False, False
        self.api_client = self.chain_client = self.prompt_flow = None
        self.promotion_client = self.registration_client = self.control_client = None
        self.photo_tasks = Photo()
        self.teardowns = 0

    def connection_blocker(self):
        return ''

    def closeEvent(self, event):
        if self.interactive_exit and not self.exit_approved and not self.closed:
            launch.PreviewWindow.closeEvent(self, event)
            return
        self.teardowns += 1
        self.closed = True
        event.accept()


class RealCloseTest(unittest.TestCase):
    """A real close of a shown window: WindowChrome.close -> window.close() -> PreviewWindow.closeEvent -> the real
    LifecycleClient and inline host. The window is checked after the first click."""
    @classmethod
    def setUpClass(cls):
        cls.lifecycle, cls.inline, cls.chrome = load('lifecycle'), load('inline_dialogs'), load('window_chrome')

    def open(self, close_action):
        window = Window()
        window.inline_host = self.inline.InlineDialogHost(window, QWidget())
        window.setCentralWidget(window.inline_host)
        window.lifecycle = self.lifecycle.LifecycleClient(window)
        window.lifecycle.receipts = lambda: []  # no analysis server of this PC: nothing to stop
        window.desktop_settings = SimpleNamespace(close_action=close_action, save=lambda **value: None)
        self.addCleanup(self.cleanup, window)
        window.show()
        APP.processEvents()
        return window

    @staticmethod
    def cleanup(window):
        window.lifecycle.close()
        window.inline_host.shutdown()
        window.interactive_exit = False
        window.close()
        APP.processEvents()

    def click_close(self, window):
        self.chrome.WindowChrome.close(SimpleNamespace(window=window))  # the app's own title-bar close button
        QTest.qWait(50)

    def test_a_remembered_close_the_app_only_closes_on_the_first_click(self):
        window = self.open('quit')
        self.click_close(window)
        self.assertTrue(window.closed); self.assertFalse(window.isVisible()); self.assertEqual(window.teardowns, 1)

    def test_a_remembered_minimize_minimizes_on_the_first_click(self):
        window = self.open('minimize')
        self.click_close(window)
        self.assertTrue(window.isMinimized()); self.assertFalse(window.closed); self.assertFalse(window.exit_approved)
        self.assertIsNone(window.lifecycle.close_dialog)

    def test_ask_each_time_asks_on_the_first_click_and_close_the_app_only_closes(self):
        window = self.open('')
        self.click_close(window)
        dialog = window.lifecycle.close_dialog
        self.assertIsNotNone(dialog); self.assertTrue(window.isVisible()); self.assertFalse(window.closed); self.assertFalse(window.exit_approved)
        dialog.findChild(QPushButton, 'close-choice-app').click()
        QTest.qWait(50)
        self.assertTrue(window.closed); self.assertEqual(window.teardowns, 1)

    def test_the_close_question_opens_as_a_small_window_over_the_workspace(self):
        window = self.open('')
        window.resize(760, 560); APP.processEvents()
        self.click_close(window)
        dialog, host = window.lifecycle.close_dialog, window.inline_host
        back = dialog.findChild(QPushButton, 'close-choice-back')
        self.assertTrue(dialog.isWindow()); self.assertTrue(dialog.isVisible())
        self.assertEqual(host.entries, [], 'not a pane in place of the workspace')
        self.assertIs(host.currentWidget(), host.workspace); self.assertTrue(host.workspace.isVisible())
        self.assertIsNone(self.inline.host_for(dialog))
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.WindowModal)
        self.assertIs(dialog.focusWidget(), back)
        centre, middle = dialog.frameGeometry().center(), window.frameGeometry().center()
        self.assertLessEqual(abs(centre.x() - middle.x()), 12, (centre, middle))
        self.assertLessEqual(abs(centre.y() - middle.y()), 45, (centre, middle))
        self.assertFalse(dialog.findChild(QPushButton, 'close-choice-server').isEnabled(), 'no server connection: nothing to stop')
        self.click_close(window)
        self.assertIs(window.lifecycle.close_dialog, dialog, 'a second close click raises the same window')
        self.assertEqual([w for w in APP.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()], [dialog])
        QTest.keyClick(back, Qt.Key.Key_Escape); QTest.qWait(20)
        self.assertIsNone(window.lifecycle.close_dialog); self.assertFalse(window.closed); self.assertTrue(window.isVisible())

    def test_exit_reviews_open_as_small_windows_and_stopping_a_search_stays_in_the_workspace(self):
        window = self.open('')
        host = window.inline_host
        window.connection_blocker = lambda: 'fixture connection step'  # work to review: the exit review opens
        window.lifecycle.requestExit()
        review = window.lifecycle.dialog
        self.assertTrue(review.isWindow()); self.assertEqual(host.entries, []); self.assertIs(host.currentWidget(), host.workspace)
        self.assertEqual(review.windowModality(), Qt.WindowModality.WindowModal)
        review.reject(); QTest.qWait(20)
        window.lifecycle.requestStop()
        stop = window.lifecycle.dialog
        self.assertFalse(stop.isWindow(), 'stopping a search is not an exit: it stays a pane in the workspace')
        self.assertIs(host.entries[-1]['dialog'], stop)
        stop.reject(); QTest.qWait(20)
        window.connection_blocker = lambda: ''
        window.photo_tasks.value['run'] = {'run_id': 'fixture-run', 'state': 'running'}
        window.lifecycle.requestExit()
        photo = window.lifecycle.photo_dialog
        back = photo.findChild(QPushButton, 'photo-exit-back')
        self.assertTrue(photo.isWindow()); self.assertEqual(host.entries, [])
        self.assertIs(photo.focusWidget(), back); self.assertTrue(back.isDefault())
        self.assertFalse(photo.findChild(QPushButton, 'photo-exit-stop').isDefault(), 'Enter never stops the analysis')
        photo.reject(); QTest.qWait(20)
        window.photo_tasks.value['run'] = None
        window.local_llm_client = SimpleNamespace(blocker=lambda: 'fixture-pending')
        window.lifecycle.requestExit()
        llm = window.lifecycle.local_llm_dialog
        self.assertTrue(llm.isWindow()); self.assertEqual(host.entries, [])
        llm.reject(); QTest.qWait(20)
        self.assertFalse(window.closed)

    def test_exit_only_asks_over_the_small_window_not_in_the_blocked_workspace(self):
        window = self.open('')
        window.connection_blocker = lambda: 'fixture connection step'
        window.lifecycle.requestExit()
        review = window.lifecycle.dialog
        seen, timers = {}, []
        def answer():
            box = APP.activeModalWidget()
            seen.update(message=isinstance(box, QMessageBox), over_review=box is not None and box.parentWidget() is review,
                        window=box is not None and box.isWindow(), panes=len(window.inline_host.entries))
            if isinstance(box, QMessageBox):
                seen['default'] = box.standardButton(box.defaultButton())
                box.button(QMessageBox.StandardButton.No).click()
        def expire():
            # A question asked in the workspace the small window blocks could never be answered: end it.
            seen['timed_out'] = True
            for entry in list(window.inline_host.entries):
                entry['dialog'].reject()
            for widget in APP.topLevelWidgets():
                if isinstance(widget, QMessageBox) and widget.isVisible():
                    widget.reject()
        for delay, action in ((60, answer), (3000, expire)):
            timer = QTimer(); timer.setSingleShot(True); timer.timeout.connect(action); timer.start(delay); timers.append(timer)
        try:
            review.findChild(QPushButton, 'lifecycle-exit-only').click()
        finally:
            for timer in timers:
                timer.stop()
        self.assertNotIn('timed_out', seen, seen)
        self.assertTrue(seen.get('message'), seen); self.assertTrue(seen['over_review'], seen); self.assertTrue(seen['window'], seen)
        self.assertEqual(seen['panes'], 0); self.assertEqual(seen['default'], QMessageBox.StandardButton.No)
        self.assertFalse(window.closed); self.assertIs(window.lifecycle.dialog, review)

    def test_a_close_the_app_makes_itself_closes_when_nothing_runs(self):
        window = self.open('')
        window.close()  # not the user's close: the exit review, which finds nothing running
        QTest.qWait(50)
        self.assertTrue(window.closed); self.assertIsNone(window.lifecycle.close_dialog)

    def test_an_exit_approved_inside_the_close_event_is_never_left_behind(self):
        # A path that finishes the exit inside the close event without waiting a turn: Qt ignores that close(), and
        # the approval must not stay, or the next close would skip the review of running work.
        window = self.open('')
        def unmarked():
            window.lifecycle.in_close_event = False
            window.lifecycle.finish_exit()
        window.lifecycle.requestClose = unmarked
        self.click_close(window)
        self.assertFalse(window.exit_approved); self.assertFalse(window.closed); self.assertTrue(window.isVisible())


if __name__ == '__main__':
    unittest.main()
