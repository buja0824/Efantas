"""Native form themes remain readable, per-window and independent of settings/actions."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_theme_test.json").read_text(encoding="utf-8")
)

import importlib.util
from pathlib import Path
import unittest
import tempfile

from qt_test_isolation import isolate_qt_paths

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit, QMainWindow, QVBoxLayout, QWidget

ROOT = Path(__file__).resolve().parents[2]


def load(alias):
    spec = importlib.util.spec_from_file_location(alias, ROOT/'deploy/desktop_preview/native_theme.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


theme = load('native_theme_test')


def luminance(value):
    rgb = [int(value[index:index+2], 16)/255 for index in (1, 3, 5)]
    rgb = [x/12.92 if x <= .04045 else ((x+.055)/1.055)**2.4 for x in rgb]
    return sum(x*w for x, w in zip(rgb, (.2126, .7152, .0722)))


def contrast(a, b):
    light, dark = sorted((luminance(a), luminance(b)), reverse=True)
    return (light+.05)/(dark+.05)


class NativeThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.isolated = tempfile.TemporaryDirectory(prefix='efantas-native-theme-test-')
        isolate_qt_paths(Path(cls.isolated.name))
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QMainWindow()
        self.body = QWidget()
        self.window.setCentralWidget(self.body)
        self.layout = QFormLayout(self.body)
        self.label = QLabel('Model and API connection')
        self.input = QLineEdit('fixture value')
        self.input.setEchoMode(QLineEdit.EchoMode.Password)
        self.layout.addRow(self.label, self.input)
        self.description = QLabel('This field description can use the form width instead of a narrow preferred-width column.')
        self.layout.addRow('', self.description)
        self.choice = QComboBox()
        self.choice.addItem(_KO["text_8d28ce10136f"], 'fixture-model')
        self.layout.addRow('Model', self.choice)
        self.check = QCheckBox('No side effects')
        self.check.setChecked(True)
        self.check.setEnabled(False)
        self.layout.addRow(self.check)
        self.window.resize(600, 400)
        theme.apply(self.body, self.window)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_semantic_text_pairs_meet_4_5_contrast(self):
        for mode in ('light', 'dark'):
            c = theme.colors(mode)
            for ink, background in (('text', 'canvas'), ('muted', 'canvas'), ('text', 'input'),
                    ('accent', 'chrome'), ('accent_ink', 'accent'), ('danger', 'danger_bg'),
                    ('warning', 'warning_bg'), ('success', 'success_bg'), ('disabled_ink', 'disabled')):
                with self.subTest(mode=mode, pair=(ink, background)):
                    self.assertGreaterEqual(contrast(c[ink], c[background]), 4.5)

    def test_theme_switch_preserves_raw_values_and_widget_guards(self):
        changes = []
        self.input.textChanged.connect(changes.append)
        for mode in ('dark', 'light'):
            theme.set_theme(self.window, mode)
            self.app.processEvents()
            self.assertEqual(self.input.text(), 'fixture value')
            self.assertEqual(self.input.echoMode(), QLineEdit.EchoMode.Password)
            self.assertEqual(self.choice.currentData(), 'fixture-model')
            self.assertTrue(self.check.isChecked())
            self.assertFalse(self.check.isEnabled())
            self.assertEqual(theme.get_theme(self.body), mode)
        self.assertEqual(changes, [])

    def test_actual_widget_palettes_and_form_wrapping_follow_mode(self):
        for mode in ('light', 'dark'):
            theme.set_theme(self.window, mode)
            self.app.processEvents()
            self.assertEqual(self.input.palette().color(QPalette.ColorRole.Base).name(), theme.colors(mode)['input'])
            self.assertEqual(self.input.palette().color(QPalette.ColorRole.Text).name(), theme.colors(mode)['text'])
        self.assertEqual(self.layout.rowWrapPolicy(), QFormLayout.RowWrapPolicy.WrapLongRows)
        self.assertTrue(self.label.wordWrap())
        self.assertGreaterEqual(self.description.width(), self.input.width()-4)

    def test_duplicated_module_import_shares_window_updates_without_global_palette(self):
        other = load('another_native_theme_loader')
        original = self.app.palette().color(QPalette.ColorRole.Window).name()
        other.set_theme(self.window, 'dark')
        self.app.processEvents()
        self.assertEqual(theme.get_theme(self.window), 'dark')
        self.assertEqual(self.input.palette().color(QPalette.ColorRole.Base).name(), theme.colors('dark')['input'])
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window).name(), original)

    def test_other_window_keeps_its_theme_and_invalid_mode_falls_back_to_light(self):
        other = QMainWindow()
        body = QWidget()
        other.setCentralWidget(body)
        theme.apply(body, other)
        theme.set_theme(self.window, 'dark')
        self.assertEqual(theme.get_theme(other), 'light')
        self.assertEqual(theme.set_theme(self.window, 'not-a-theme'), 'light')
        other.close()
        other.deleteLater()


if __name__ == '__main__':
    unittest.main()
