"""Pin visible form labels independently of their stable internal field IDs."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QFormLayout

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('server_info_x', ROOT / 'deploy/desktop_preview/server_info.py')
info = importlib.util.module_from_spec(spec)
spec.loader.exec_module(info)
LABELS = json.loads((Path(__file__).parent / 'fixtures/server_labels.json').read_text())


class Client(QObject):
    healthReady = Signal(str)
    origin = 'http://localhost:8792'


class VisibleServerLabelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_visible_labels_and_values_in_both_languages(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language), patch.object(info._locale, 'language', return_value=language):
                client = Client()
                client.watchHealth = Mock()
                client.refreshHealth = Mock()
                dialog = info.ServerInfoDialog(client)
                try:
                    dialog.show()
                    self.app.processEvents()
                    form = dialog.findChild(QFormLayout)
                    self.assertIsNotNone(form)
                    self.assertEqual(form.rowCount(), 15)
                    self.assertEqual(set(dialog.fields), set(LABELS[language]))
                    for key, expected in LABELS[language].items():
                        label = form.labelForField(dialog.fields[key])
                        self.assertTrue(label.isVisible())
                        self.assertEqual(label.text(), expected)
                    client.healthReady.emit(json.dumps({'status': 'ready', 'receivedAt': 'fixture-time',
                        'data': {'code': 'same-code', 'uptime_s': 0, 'commands': {'kept': 42, 'evicted': 0}}}))
                    self.assertEqual(dialog.fields['address'].text(), client.origin)
                    self.assertEqual(dialog.fields['code'].text(), 'same-code')
                    self.assertEqual(dialog.fields['kept'].text(), '42')
                    self.assertEqual(dialog.fields['evicted'].text(), '0')
                finally:
                    dialog.reject()
                    dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()
