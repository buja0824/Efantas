"""Every object a window publishes to the page takes only values the page can pass, with every set of permissions.

The bundle self-check (launch.py check_bundle) applies the same rule, but only to the read-only window it can open; the
objects that exist only with write permissions are checked here. Sample and restore session windows need a session
descriptor and are left to the static scan (bridge_slot_signature_test). Uses a server address nothing listens on.
"""
import atexit
import importlib.util
import inspect
from pathlib import Path
import shutil
import tempfile
import unittest

from qt_test_isolation import app_language_state, isolate_qt_paths, korean_profile, restore_app_language

QT_ROOT = tempfile.mkdtemp(prefix='efantas-published-methods-qt-')
atexit.register(shutil.rmtree, QT_ROOT, True)
isolate_qt_paths(QT_ROOT)

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
APP = QApplication.instance() or QApplication([])
_spec = importlib.util.spec_from_file_location('published_methods_launch', ROOT / 'launch.py')
launch = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(launch)
NOWHERE = 'http://127.0.0.1:9'
# Every write permission the window takes, read from its signature: a permission added later is turned on here too.
EVERY_PERMISSION = {name: True for name in inspect.signature(launch.PreviewWindow.__init__).parameters if name.startswith('allow_')}


class PublishedMethodsTest(unittest.TestCase):
    def published(self, label, **options):
        previous = app_language_state(launch._locale)
        window = launch.PreviewWindow(korean_profile(Path(QT_ROOT) / ('profile-' + label)), **options)
        def cleanup():
            window.exit_approved = True
            window.close(); window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            # The window sets the app language (a process-wide app property): give it back.
            restore_app_language(launch._locale, previous)
        self.addCleanup(cleanup)
        return dict(window.channel.registeredObjects())

    def test_every_published_method_takes_only_page_values_with_every_set_of_permissions(self):
        self.assertGreaterEqual(len(EVERY_PERMISSION), 10, 'the window takes its write permissions as allow_* options')
        seen = {}
        for label, options in (('offline', {}), ('read-only', {'api_url': NOWHERE}),
                               ('every-permission', {'api_url': NOWHERE, **EVERY_PERMISSION})):
            with self.subTest(label):
                published = seen[label] = self.published(label, **options)
                self.assertEqual(launch.page_unsafe_methods(published), [])
        # The write permissions add objects the read-only window does not have: this test is where they are checked.
        self.assertTrue(set(seen['every-permission']) - set(seen['read-only']), 'the permissions add published objects')


if __name__ == '__main__':
    unittest.main()
