"""Selection focus stays read-only; no network, capture, camera or model is used."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from qt_test_isolation import isolate_qt_paths

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('efantas_test_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SelectionIntentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = tempfile.TemporaryDirectory(prefix='efantas-native-')
        isolate_qt_paths(cls.storage.name)
        cls.app = QApplication.instance() or QApplication([])
        cls.picker, cls.help, cls.settings, cls.capture = map(load,
            ('source_picker', 'connection_help', 'settings', 'screen_capture'))

    def close_later(self, dialog):
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def source_dialog(self):
        catalog = {'inputs': [
            {'source_id': 'camera:a', 'name': 'Synthetic camera A', 'type': 'camera', 'runner_input': '2', 'available': True},
            {'source_id': 'camera:b', 'name': 'Synthetic camera B', 'type': 'camera', 'runner_input': '7', 'available': True}]}
        return self.close_later(self.picker.SourceDialog({}, {'runtime': {'host': 'remote-box'}},
            self.help, self.settings.DesktopSettings(Path(self.storage.name) / self.id().split('.')[-1]), catalog=catalog))

    def test_source_focus_and_programmatic_current_row_do_not_select_an_input(self):
        dialog = self.source_dialog()
        dialog.list.setFocus(Qt.FocusReason.TabFocusReason)
        dialog.list.setCurrentRow(0)
        self.app.processEvents()
        self.assertIsNone(dialog.selection)
        self.assertFalse(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        QTest.keyClick(dialog.list, Qt.Key.Key_Down)
        self.assertEqual(dialog.selection['source_id'], 'camera:b')
        self.assertTrue(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertEqual(dialog.result(), 0)
        self.assertTrue(dialog.isVisible())

    def test_home_key_explicitly_chooses_the_first_row_and_mouse_can_choose_another(self):
        dialog = self.source_dialog()
        dialog.list.setCurrentRow(0)
        QTest.keyClick(dialog.list, Qt.Key.Key_Home)
        self.assertEqual(dialog.selection['source_id'], 'camera:a')
        rect = dialog.list.visualItemRect(dialog.list.item(1))
        QTest.mouseClick(dialog.list.viewport(), Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier, rect.center())
        self.assertEqual(dialog.selection['source_id'], 'camera:b')
        self.assertEqual(dialog.result(), 0)

    def test_enter_explicitly_selects_a_focused_source_without_confirming_the_dialog(self):
        dialog = self.source_dialog()
        dialog.list.setCurrentRow(0)
        self.assertIsNone(dialog.selection)
        QTest.keyClick(dialog.list, Qt.Key.Key_Return)
        self.assertEqual(dialog.selection['source_id'], 'camera:a')
        self.assertEqual(dialog.result(), 0)
        self.assertTrue(dialog.isVisible())

    def test_typing_to_find_a_row_keeps_visible_and_confirmed_source_together(self):
        dialog = self.source_dialog()
        dialog.list.item(0).setText('Alpha camera')
        dialog.list.item(1).setText('Beta camera')
        QTest.keyClick(dialog.list, Qt.Key.Key_Home)
        QTest.keyClicks(dialog.list, 'B')
        self.assertEqual(dialog.list.currentRow(), 1)
        self.assertTrue(dialog.list.item(1).isSelected())
        self.assertEqual(dialog.selection['source_id'], 'camera:b')
        self.assertEqual(dialog.result(), 0)

    def test_pressing_another_source_then_releasing_outside_never_confirms_old_row(self):
        dialog = self.source_dialog()
        QTest.keyClick(dialog.list, Qt.Key.Key_Home)
        rect = dialog.list.visualItemRect(dialog.list.item(1))
        QTest.mousePress(dialog.list.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, rect.center())
        self.assertEqual(dialog.list.currentRow(), 1)
        self.assertEqual(dialog.selection['source_id'], 'camera:b')
        QTest.mouseRelease(dialog.list.viewport(), Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, QPoint(-10, -10))
        self.assertEqual(dialog.selection['source_id'], 'camera:b')
        self.assertTrue(dialog.list.item(1).isSelected())
        self.assertEqual(dialog.result(), 0)

    def test_clicking_empty_list_space_keeps_confirmation_consistent_with_visible_selection(self):
        dialog = self.source_dialog()
        QTest.keyClick(dialog.list, Qt.Key.Key_Home)
        QTest.mouseClick(dialog.list.viewport(), Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier, QPoint(8, dialog.list.viewport().height()-8))
        if dialog.list.selectedItems():
            self.assertEqual(dialog.selection['source_id'], 'camera:a')
            self.assertEqual(dialog.list.currentRow(), 0)
            self.assertTrue(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        else:
            self.assertIsNone(dialog.selection)
            self.assertEqual(dialog.list.currentRow(), -1)
            self.assertFalse(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())

    def test_capture_focus_never_enables_start_but_choice_keys_do(self):
        screens = [SimpleNamespace(name=lambda: 'Synthetic screen A'), SimpleNamespace(name=lambda: 'Synthetic screen B')]
        with patch.object(self.capture.QGuiApplication, 'screens', return_value=screens):
            dialog = self.close_later(self.capture.CaptureDialog())
        dialog.list.setFocus(Qt.FocusReason.TabFocusReason)
        dialog.list.setCurrentRow(0)
        self.app.processEvents()
        self.assertIsNone(dialog.target)
        self.assertFalse(dialog.start.isEnabled())
        QTest.keyClick(dialog.list, Qt.Key.Key_Down)
        self.assertIs(dialog.target, screens[1])
        self.assertTrue(dialog.start.isEnabled())
        self.assertEqual(dialog.result(), 0)
        self.assertTrue(dialog.isVisible())

    def test_capture_region_still_requires_an_explicit_region_after_choosing_a_screen(self):
        screens = [SimpleNamespace(name=lambda: 'Synthetic screen A')]
        with patch.object(self.capture.QGuiApplication, 'screens', return_value=screens):
            dialog = self.close_later(self.capture.CaptureDialog())
            dialog.populate('region')
        dialog.list.setFocus(Qt.FocusReason.TabFocusReason)
        dialog.list.setCurrentRow(0)
        self.assertIsNone(dialog.target)
        self.assertFalse(dialog.area.isEnabled())
        QTest.keyClick(dialog.list, Qt.Key.Key_Home)
        self.assertIs(dialog.target, screens[0])
        self.assertTrue(dialog.area.isEnabled())
        self.assertFalse(dialog.start.isEnabled())
        self.assertIsNone(dialog.region)

    def test_capture_type_search_and_press_release_outside_track_the_visible_target(self):
        screens = [SimpleNamespace(name=lambda: 'A'), SimpleNamespace(name=lambda: 'B')]
        with patch.object(self.capture.QGuiApplication, 'screens', return_value=screens):
            dialog = self.close_later(self.capture.CaptureDialog())
        dialog.list.item(0).setText('Alpha screen')
        dialog.list.item(1).setText('Beta screen')
        QTest.keyClick(dialog.list, Qt.Key.Key_Home)
        QTest.keyClicks(dialog.list, 'B')
        self.assertEqual(dialog.list.currentRow(), 1)
        self.assertIs(dialog.target, screens[1])
        rect = dialog.list.visualItemRect(dialog.list.item(0))
        QTest.mousePress(dialog.list.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, rect.center())
        QTest.mouseRelease(dialog.list.viewport(), Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier, QPoint(-10, -10))
        self.assertEqual(dialog.list.currentRow(), 0)
        self.assertIs(dialog.target, screens[0])
        self.assertTrue(dialog.start.isEnabled())
        self.assertEqual(dialog.result(), 0)


if __name__ == '__main__':
    unittest.main()
