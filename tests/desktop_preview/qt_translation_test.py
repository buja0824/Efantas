"""Qt's own dialogs follow the app language, whichever copy of app_locale switched it.

The app loads app_locale.py under several module names (launch.py and settings.py each have their own copy, with their
own globals). Before, the Qt translator the window's copy installed for Korean stayed when Settings' copy switched to
English, so Qt's own file dialogs kept Korean labels until a restart. A switch takes out only the translator app_locale
installed, and the window tests' cleanup (restore_app_language) gives the language back as it was.
"""
import atexit
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest

from qt_test_isolation import app_language_state, isolate_qt_paths, restore_app_language

QT_ROOT = tempfile.mkdtemp(prefix='efantas-qt-translation-')
atexit.register(shutil.rmtree, QT_ROOT, True)
isolate_qt_paths(QT_ROOT)

from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo, QTranslator

APP = QCoreApplication.instance() or QCoreApplication([])
LOCALE = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/app_locale.py'


def locale_copy(name):
    spec = importlib.util.spec_from_file_location(name, LOCALE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def qt_cancel():
    return QCoreApplication.translate('QPlatformTheme', 'Cancel')


class QtTranslationTest(unittest.TestCase):
    def setUp(self):
        # As in the app: the window's copy (launch.py) and the Settings copy (settings.py).
        self.window_copy, self.settings_copy = locale_copy('efantas_desktop_app_locale'), locale_copy('app_locale')
        self.window_copy.set_language('ko')
        if qt_cancel() == 'Cancel':
            self.skipTest("this Qt has no Korean qtbase translation")

    def tearDown(self):
        self.window_copy._apply_qt_translation('en')
        self.settings_copy._apply_qt_translation('en')
        APP.setProperty('efantas_app_language', None)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_english_from_another_copy_removes_the_korean_translator(self):
        self.settings_copy.set_language('ko')
        self.settings_copy.set_language('en')
        self.assertEqual(qt_cancel(), 'Cancel', "Qt's own text is English after Settings switched to English")
        self.settings_copy.set_language('ko')
        self.assertNotEqual(qt_cancel(), 'Cancel')
        self.window_copy.set_language('en')
        self.assertEqual(qt_cancel(), 'Cancel', 'and the other way round')

    def test_switching_back_and_forth_keeps_one_translator(self):
        for module in (self.window_copy, self.settings_copy) * 3:
            module.set_language('en')
            module.set_language('ko')
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(len(APP.findChildren(QTranslator)), 1, 'the translators taken out are gone, one is in use')
        self.assertNotEqual(qt_cancel(), 'Cancel')

    def test_a_translator_other_code_installed_stays(self):
        other = QTranslator(APP)                     # no object name: not app_locale's
        self.assertTrue(other.load('qtbase_ko', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)))
        APP.installTranslator(other)
        def cleanup():
            APP.removeTranslator(other); other.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.addCleanup(cleanup)
        self.window_copy.set_language('en'); self.settings_copy.set_language('en')
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIn(other, APP.findChildren(QTranslator),
                      'a switch takes out only the translator app_locale installed')
        self.assertNotEqual(qt_cancel(), 'Cancel', 'and the other one still translates')

    def test_the_window_tests_give_the_language_back_as_it_was(self):
        # The property and app_locale's translator are given back apart: a start where they do not match stays so.
        self.window_copy._apply_qt_translation('en')
        APP.setProperty('efantas_app_language', 'ko')             # the property, with no translator
        before = app_language_state(self.window_copy)
        self.window_copy.set_language('ko')                        # what a window does
        restore_app_language(self.settings_copy, before)
        self.assertEqual((APP.property('efantas_app_language'), qt_cancel()), ('ko', 'Cancel'),
                         'no translator, as before')
        self.window_copy.set_language('ko')
        before = app_language_state(self.window_copy)             # the property and the translator
        self.settings_copy.set_language('en')
        restore_app_language(self.window_copy, before)
        self.assertEqual(APP.property('efantas_app_language'), 'ko')
        self.assertNotEqual(qt_cancel(), 'Cancel', 'the translator is back')
        self.assertEqual(len(APP.findChildren(QTranslator)), 1, 'one, and the ones taken out are gone')

    def test_a_translation_that_does_not_load_again_changes_nothing(self):
        before = (APP.property('efantas_app_language'), qt_cancel(), APP.findChildren(QTranslator))
        loads = str(Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)) / 'qtbase_ko.qm')
        for recorded in (('en', ('',)), ('en', (loads, str(Path(QT_ROOT) / 'missing.qm'))), ('en', (loads, loads, ''))):
            with self.assertRaises(RuntimeError, msg=recorded):
                restore_app_language(self.window_copy, recorded)
            self.assertEqual((APP.property('efantas_app_language'), qt_cancel(), APP.findChildren(QTranslator)), before,
                             'the language stays as the window left it, and the translators made for the restore are gone')


if __name__ == '__main__':
    unittest.main()
