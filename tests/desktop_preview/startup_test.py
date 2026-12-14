"""Startup handoff/cancellation without WebEngine, external processes or services."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "startup_test.json").read_text(encoding="utf-8")
)

import importlib.util
from pathlib import Path
import time
import unittest
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog, QWidget

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('startup', ROOT / 'deploy/desktop_preview/startup.py')
startup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)
LOGO = ROOT / 'deploy/ops_web/static/desktop/assets/mark.svg'


class Application(QApplication):
    exit_codes = []
    def exit(self, code=0):
        self.exit_codes.append(code)


class View(QObject):
    loadFinished = Signal(bool)


class Page:
    def __init__(self): self.ready = False
    def runJavaScript(self, _source, callback):
        QTimer.singleShot(0, lambda: callback(self.ready))


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.view = View(self)
        self.page = Page()
        self.closed = False
    def closeEvent(self, event):
        self.closed = True
        event.accept()


class Controller:
    def __init__(self): self.window = None
    def open(self, _options, *, show=True):
        self.window = Window()
        if show: self.window.show()
        return self.window


class StartupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or Application([])

    def setUp(self):
        self.app.exit_codes.clear()
        self.app.setQuitOnLastWindowClosed(True)
        self.controller = Controller()
        self.flow = startup.StartupFlow(self.app, self.controller, LOGO, 'test', minimum_ms=240, timeout_ms=1000)
        self.ready = []
        self.errors = []
        self.flow.ready.connect(self.ready.append)
        self.flow.failed.connect(self.errors.append)

    def tearDown(self):
        self.flow.cancel()
        if self.controller.window:
            self.controller.window.close()
            self.controller.window.deleteLater()
        self.flow.splash.hide()
        self.flow.splash.deleteLater()
        self.flow.deleteLater()
        self.app.processEvents()

    def wait(self, predicate, seconds=2):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate(): return
            time.sleep(.005)
        self.fail('condition timed out')

    def test_logo_then_ready_window_without_waiting_for_backend(self):
        self.flow.start({})
        self.assertTrue(self.flow.splash.isVisible())
        self.assertIsNone(self.controller.window)
        self.wait(lambda: self.controller.window is not None)
        window = self.controller.window
        self.assertFalse(window.isVisible())
        window.view.loadFinished.emit(True)
        self.wait(lambda: self.flow.clock.elapsed() > 260)
        self.assertEqual(self.ready, [])  # Document load alone is not UI readiness.
        self.assertTrue(self.flow.splash.isVisible())
        window.page.ready = True
        self.wait(lambda: bool(self.ready))
        self.assertFalse(self.flow.splash.isVisible())
        self.assertTrue(window.isVisible())
        self.assertTrue(self.app.quitOnLastWindowClosed())

    def test_fast_load_still_shows_brand_briefly(self):
        self.flow.minimum_ms = 450
        self.flow.start({})
        self.wait(lambda: self.controller.window is not None)
        self.controller.window.view.loadFinished.emit(True)
        self.controller.window.page.ready = True
        self.wait(lambda: self.flow.clock.elapsed() > 220)
        self.assertFalse(self.ready)
        self.wait(lambda: bool(self.ready))
        self.assertGreaterEqual(self.flow.clock.elapsed(), 450)

    def test_close_during_logo_does_not_open_late_window(self):
        self.flow.start({})
        self.flow.splash.close()
        self.wait(lambda: self.flow.clock.elapsed() > 160)
        self.assertIsNone(self.controller.window)
        self.assertEqual(self.app.exit_codes, [0])

    def test_chooser_cancel_exits_without_creating_webengine_window(self):
        self.flow.start({}, lambda: QDialog())
        self.wait(lambda: self.flow.phase == 'choosing')
        self.assertFalse(self.flow.splash.isVisible())
        self.flow.dialog.reject()
        self.assertIsNone(self.controller.window)
        self.assertEqual(self.app.exit_codes, [0])

    def test_chooser_accept_continues_to_hidden_loading_window(self):
        dialog = QDialog()
        dialog.options = {}
        self.flow.start({}, lambda: dialog)
        self.wait(lambda: self.flow.phase == 'choosing')
        dialog.accept()
        self.wait(lambda: self.controller.window is not None)
        self.assertTrue(self.flow.splash.isVisible())
        self.assertFalse(self.controller.window.isVisible())
        self.flow.cancel()
        self.assertTrue(self.controller.window.closed)

    def test_load_failure_and_timeout_close_hidden_window(self):
        self.flow.start({})
        self.wait(lambda: self.controller.window is not None)
        self.controller.window.view.loadFinished.emit(False)
        self.assertEqual(len(self.errors), 1)
        self.assertTrue(self.controller.window.closed)
        self.assertFalse(self.flow.splash.isVisible())
        self.flow._inspected(True)  # A late renderer callback cannot reopen the app.
        self.assertFalse(self.ready)

    def test_unresponsive_renderer_has_a_deadline(self):
        self.flow.timeout_ms = 150
        self.flow.start({})
        self.wait(lambda: self.flow.phase == 'failed')
        self.assertIn(_KO["text_af86b02281f7"], self.errors[0])
        self.assertTrue(self.controller.window.closed)


if __name__ == '__main__':
    unittest.main()
