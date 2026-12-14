"""The app's first run follows the system language: Korean on a Korean system, English otherwise.

The window passes the language to the renderer before its first paint (window.EfantasHost.language) and installs that
script again when the language changes, so a page that reloads later starts in the new language.
"""
import atexit
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qt_test_isolation import isolate_qt_paths

# Every folder of this test lives under QT_ROOT, removed at exit: the windows' browser profiles may still write
# their folders after a window closes.
QT_ROOT = tempfile.mkdtemp(prefix='efantas-first-run-qt-')
atexit.register(shutil.rmtree, QT_ROOT, True)
isolate_qt_paths(QT_ROOT)

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'


def load(name):
    spec = importlib.util.spec_from_file_location('first_run_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


APP = QApplication.instance() or QApplication([])
launch = load('launch')
MARKER = '\nwindow.EfantasHost = '


class FirstRunLanguageTest(unittest.TestCase):
    def window(self, environment, directory=None):
        directory = directory or Path(tempfile.mkdtemp(dir=QT_ROOT, prefix='efantas-first-run-'))
        with patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': '', **environment}):
            window = launch.PreviewWindow(directory)
        self.addCleanup(window.close)
        return window

    def host(self, window):
        scripts = window.page.scripts().find('efantas-read-api')
        self.assertEqual(len(scripts), 1)
        source = scripts[0].sourceCode()
        self.assertEqual(source.count(MARKER), 1)
        return json.loads(source[source.index(MARKER) + len(MARKER):].rstrip().rstrip(';'))

    def test_first_run_follows_the_system_language_and_reaches_the_renderer_first(self):
        for environment, expected in (({'LANG': 'en_US.UTF-8'}, 'en'), ({'LANG': 'C.UTF-8'}, 'en'), ({}, 'en'),
                                      ({'LANG': 'ko_KR.UTF-8'}, 'ko'), ({'LC_ALL': 'ko_KR.UTF-8', 'LANG': 'en_US.UTF-8'}, 'ko')):
            with self.subTest(environment=environment):
                window = self.window(environment)
                self.assertEqual(window.desktop_settings.language, expected)
                self.assertEqual(launch._locale.language(), expected)
                host = self.host(window)
                self.assertEqual(host['language'], expected)
                self.assertEqual(host['mode'], 'preview')

    def test_a_saved_language_wins_over_the_system_language(self):
        directory = Path(tempfile.mkdtemp(dir=QT_ROOT, prefix='efantas-first-run-saved-'))
        (directory / 'desktop.json').write_text('{"version":1,"language":"ko"}\n', encoding='utf-8')
        window = self.window({'LANG': 'en_US.UTF-8'}, directory)
        self.assertEqual((window.desktop_settings.language, self.host(window)['language']), ('ko', 'ko'))

    def test_a_profile_it_cannot_read_gives_the_installer_choice_or_the_system_language_at_startup(self):
        # launch.main sets this language before the splash; a deeply nested desktop.json raises RecursionError, and the
        # startup flow reports the profile later as before, so this must not raise.
        directory = Path(tempfile.mkdtemp(dir=QT_ROOT, prefix='efantas-first-run-broken-'))
        (directory / 'desktop.json').write_text('[' * 100000, encoding='utf-8')
        for environment, expected in (({'LANG': 'en_US.UTF-8'}, 'en'), ({'LANG': 'ko_KR.UTF-8'}, 'ko')):
            with self.subTest(environment=environment), \
                    patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': '', **environment}):
                self.assertEqual(launch.startup_language(directory), expected)
        (directory / 'installer-language.json').write_text('{"version":1,"language":"en"}\n', encoding='utf-8')
        with patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'ko_KR.UTF-8'}):
            self.assertEqual(launch.startup_language(directory), 'en')       # the installer's choice before the system's
        (directory / 'desktop.json').write_text('{"version":1,"language":"ko"}\n', encoding='utf-8')
        with patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'en_US.UTF-8'}):
            self.assertEqual(launch.startup_language(directory), 'ko')

    def test_startup_language_survives_a_settings_module_it_cannot_load(self):
        # A damaged app folder (settings.py missing) must not raise before the splash; the startup flow reports it.
        original = launch.local_module
        def broken(name):
            if name == 'settings':
                raise FileNotFoundError('settings.py')
            return original(name)
        for system, expected in (('en_US.UTF-8', 'en'), ('ko_KR.UTF-8', 'ko')):
            with self.subTest(system=system), patch.object(launch, 'local_module', side_effect=broken), \
                    patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': system}):
                self.assertEqual(launch.startup_language(Path(tempfile.mkdtemp(dir=QT_ROOT, prefix='efantas-first-run-nosettings-'))), expected)

    def test_launch_reports_an_unreadable_profile_in_the_installer_choice(self):
        # launch.main itself: no traceback before the splash, and the startup error uses the installer's choice
        # (English) although the system is Korean and desktop.json cannot be read.
        directory = Path(tempfile.mkdtemp(dir=QT_ROOT, prefix='efantas-first-run-main-'))
        (directory / 'desktop.json').write_text('[' * 100000, encoding='utf-8')
        (directory / 'installer-language.json').write_text('{"version":1,"language":"en"}\n', encoding='utf-8')
        env = {**os.environ, 'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'ko_KR.UTF-8'}
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'launch.py'), '--data-dir', str(directory), '--check-bundle',
                                 str(directory / 'bundle-check.json')], capture_output=True, text=True, env=env, timeout=240)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('Traceback', result.stderr)
        expected = launch._locale.text('p2.native.shell.startup.could_not_open_the_workspace_check_the_connection_options_dfc1f8', locale='en')
        self.assertIn(expected, result.stderr)

    def test_native_labels_follow_a_language_change(self):
        # The window title, the app menu and the server-tool tab are relabelled at once, not after a restart.
        window = self.window({'LANG': 'en_US.UTF-8'})
        text = launch._locale.text
        def expected(code):
            return (text('native.launch.preview_title', locale=code, fallback='Efantas | Desktop preview'),
                    text('workflow.log.app', locale=code, fallback='App'),
                    [text(key, locale=code, fallback=fallback) for _action, key, fallback in window._native_labels],
                    text('server_tools.workspace', locale=code, fallback='Workspace'))
        def shown():
            return (window.windowTitle(), window._menu.title(), [action.text() for action, _key, _fallback in window._native_labels],
                    window.server_tools.tabs.tabText(0))
        self.assertEqual(shown(), expected('en'))
        self.assertNotEqual(expected('en'), expected('ko'))
        window.settings_client.update('{"language":"ko"}')
        self.assertEqual(shown(), expected('ko'))
        window.settings_client.update('{"language":"en"}')
        self.assertEqual(shown(), expected('en'))

    def test_a_language_change_installs_the_host_script_again(self):
        window = self.window({'LANG': 'en_US.UTF-8'})
        self.assertEqual(self.host(window)['language'], 'en')
        window.settings_client.update('{"language":"ko"}')
        self.assertEqual(self.host(window)['language'], 'ko')
        self.assertEqual(json.loads(window.desktop_settings.path.read_text(encoding='utf-8'))['language'], 'ko')
        window.settings_client.update('{"language":"en"}')
        self.assertEqual(self.host(window)['language'], 'en')
        window.settings_client.update('{"language":"ja"}')
        self.assertEqual(self.host(window)['language'], 'en')


if __name__ == '__main__':
    unittest.main()
