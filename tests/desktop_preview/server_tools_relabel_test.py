"""Server-tool tabs follow an app language change at once: the controls, the tab titles and the status line.

A notice shown in a tab (a refused request, the tab limit) stays as it was; a tab title recomputed after a later page
change uses the current language. Uses a server address nothing listens on: the tool pages do not need to load.
"""
import atexit
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from qt_test_isolation import app_language_state, isolate_qt_paths, restore_app_language

QT_ROOT = tempfile.mkdtemp(prefix='efantas-tools-relabel-qt-')
atexit.register(shutil.rmtree, QT_ROOT, True)
isolate_qt_paths(QT_ROOT)

from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'


def load(name):
    spec = importlib.util.spec_from_file_location('tools_relabel_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


APP = QApplication.instance() or QApplication([])
launch = load('launch')
text = launch._locale.text
NOWHERE = 'http://127.0.0.1:9'


def shown(widget):
    buttons = sorted(button.text() for button in widget.findChildren(QPushButton))
    labels = {label.objectName(): label.text() for label in widget.findChildren(QLabel)
              if label.objectName() in ('server-tool-mode', 'server-tool-status')}
    return buttons, labels


def expected(code, writes, failed=False):
    tool = lambda key, fallback: text('server_tools.' + key, locale=code, fallback=fallback)
    buttons = sorted([tool('back', '← Workspace'), tool('refresh', 'Refresh'), tool('close', 'Close tab'),
                      text('analysis.face_blur.settings', locale=code, fallback=tool('face_settings', 'Face blurring settings'))])
    status = (tool('load_failed', 'x') if failed else tool('llm_note', 'x') if writes else tool('readonly_note', 'x'))
    return buttons, {'server-tool-mode': tool('writable', 'x') if writes else tool('readonly', 'x'), 'server-tool-status': status}


class ServerToolsRelabelTest(unittest.TestCase):
    def window(self, **options):
        # Under QT_ROOT (removed at exit): the window's browser profile may still write its folder after the window closes.
        folder = tempfile.mkdtemp(prefix='efantas-tools-relabel-', dir=QT_ROOT)
        previous = app_language_state(launch._locale)
        with patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'en_US.UTF-8'}):
            window = launch.PreviewWindow(Path(folder), api_url=NOWHERE, **options)
        def cleanup():
            window.exit_approved = True
            window.close(); window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            # The window takes the app language from LANG (a process-wide app property): give it back.
            restore_app_language(launch._locale, previous)
        self.addCleanup(cleanup)
        return window

    def test_tool_tabs_opened_before_and_after_a_change_follow_the_language(self):
        for writes in (False, True):
            with self.subTest(writes=writes):
                window = self.window(allow_server_tools=writes)
                tools = window.server_tools
                tools.openTool('device')
                self.assertIn('device', tools.entries, tools.message)
                first = tools.entries['device']['widget']
                self.assertEqual(shown(first), expected('en', writes))
                window.settings_client.update('{"language":"ko"}')
                self.assertEqual(shown(first), expected('ko', writes))
                self.assertEqual(tools.tabs.tabText(tools.tabs.indexOf(first)), text('server_tools.device', locale='ko'))
                tools.openTool('logs')
                second = tools.entries['logs']['widget']
                self.assertEqual(shown(second), expected('ko', writes))
                window.settings_client.update('{"language":"en"}')
                for ident, widget in (('device', first), ('logs', second)):
                    self.assertEqual(shown(widget), expected('en', writes))
                    self.assertEqual(tools.tabs.tabText(tools.tabs.indexOf(widget)), text('server_tools.' + ident, locale='en'))

    def test_a_failed_tab_and_a_notice_survive_a_change(self):
        window = self.window()
        tools = window.server_tools
        tools.openTool('device')
        widget = tools.entries['device']['widget']
        tools._loaded('device', False)
        window.settings_client.update('{"language":"ko"}')
        self.assertEqual(shown(widget), expected('ko', False, failed=True))
        tools._notice('NOTICE-FROM-INTERCEPTOR')
        window.settings_client.update('{"language":"en"}')
        self.assertEqual(shown(widget)[1]['server-tool-status'], 'NOTICE-FROM-INTERCEPTOR')
        tools._loaded('device', False)                                   # a later failure replaces the notice
        window.settings_client.update('{"language":"ko"}')
        self.assertEqual(shown(widget), expected('ko', False, failed=True))

    def test_a_later_page_change_titles_the_tab_in_the_current_language(self):
        window = self.window()
        tools = window.server_tools
        tools.openTool('device')
        item = tools.entries['device']
        window.settings_client.update('{"language":"ko"}')
        item['page'].urlChanged.emit(QUrl('about:blank'))                  # a path that is not a tool page
        self.assertEqual(tools.tabs.tabText(tools.tabs.indexOf(item['widget'])), text('server_tools.device', locale='ko'))


if __name__ == '__main__':
    unittest.main()
