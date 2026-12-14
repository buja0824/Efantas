"""Internal native identities survive colliding labels and locale changes."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QEvent, QCoreApplication, Signal
from PySide6.QtWidgets import QApplication, QComboBox, QDialog

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('atomic_' + name,
        ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compat, discovery, info = [load(name) for name in ('compatibility', 'model_discovery', 'server_info')]
inline = discovery._inline


class Client(QObject):
    healthReady = Signal(str)
    origin = 'http://localhost:8792'


class AtomicIdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        for locale in (discovery._locale, inline._locale, info._locale, compat._app_locale):
            locale.set_language('ko')
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_compatibility_row_replacement_survives_colliding_source_labels(self):
        facts = {'runner_python_ok': True, 'os': {'system': 'Linux'},
                 'python': {'executable': 'fixture-python', 'version': 'fixture'},
                 'imports': {'TensorRT': {'ok': True, 'version': 'real-import'}},
                 'cuda': {'gpu': {'name': 'fixture-gpu'}}, 'memory': {'total_mb': 3000},
                 'capture': {'fixture': True}}
        payload = {'runtime': {'status': 'online', 'os': 'Linux', 'tensorrt': 'old-trt',
                              'supports': {'search': True}, 'facts': facts}}
        before = copy.deepcopy(payload)
        # Even unrelated checks named RAM/TensorRT/GPU must survive replacement.
        source = compat._source_copy
        collisions = {'compatibility.check.connection': 'RAM', 'compatibility.check.os': 'TensorRT',
                      'compatibility.check.models': 'same-gpu', 'compatibility.check.gpu': 'same-gpu'}
        with patch.object(compat, '_source_copy', side_effect=lambda key, fallback: collisions.get(key, source(key, fallback))):
            result = compat.target_check(payload, {}, {})
        rows = result['checks']
        keys = [row.get('name_message_key') for row in rows]
        for name in ('connection', 'os', 'models', 'gpu'):
            self.assertEqual(keys.count('compatibility.check.' + name), 1)
        self.assertTrue(any(row['name'] == 'TensorRT' and row['detail'] == 'real-import' for row in rows))
        self.assertFalse(any(row['detail'] == 'old-trt' for row in rows))
        self.assertTrue(result['permissions']['start_search'])
        for row in rows:
            self.assertLessEqual(set(row), {'name', 'state', 'detail', 'name_message_key',
                'name_message_args', 'detail_message_key', 'detail_message_args'})
        self.assertEqual(payload, before)

    def test_role_picker_uses_item_data_even_with_duplicate_labels_and_language_change(self):
        for selected in ('detector', 'matcher', 'edge_llm'):
            with self.subTest(selected=selected):
                def choose(dialog, parent):
                    options = dialog.findChild(QComboBox)
                    self.assertEqual(options.currentData(), 'edge_llm')
                    options.setCurrentIndex(options.findData(selected))
                    inline._locale.set_language('en')
                    for index in range(options.count()):
                        options.setItemText(index, 'Updated identical label')
                    return QDialog.DialogCode.Accepted
                with patch.object(inline, 'exec_dialog', side_effect=choose):
                    self.assertEqual(inline.get_item_id(None, 'Title', 'Role',
                        [(key, 'Identical label') for key in ('detector', 'matcher', 'edge_llm')],
                        'edge_llm'), (selected, True))
        with patch.object(inline, 'exec_dialog', return_value=QDialog.DialogCode.Rejected):
            self.assertEqual(inline.get_item_id(None, 'Title', 'Role', [('detector', 'Label')]), (None, False))

    def test_model_browse_keeps_selected_id_after_translations_change(self):
        with tempfile.TemporaryDirectory() as directory:
            model = discovery.ModelDiscovery(None, SimpleNamespace(profiles={'chat': None}),
                Path(directory) / 'models.json', SimpleNamespace())
            try:
                def choose(dialog, parent):
                    options = dialog.findChild(QComboBox)
                    self.assertEqual([options.itemText(i) for i in range(options.count())], ['Duplicate'] * 3)
                    options.setCurrentIndex(options.findData('matcher'))
                    discovery._locale.set_language('en')
                    return QDialog.DialogCode.Accepted
                with patch.object(inline, 'get_open_file_names', return_value=(['fixture.onnx'], '')), \
                     patch.object(discovery._locale, 'text', return_value='Duplicate'), \
                     patch.object(inline, 'exec_dialog', side_effect=choose), \
                     patch.object(model, 'add_files') as add:
                    model.browse()
                    add.assert_called_once_with(['fixture.onnx'], 'matcher')
                with patch.object(inline, 'get_open_file_names', return_value=(['fixture.gguf'], '')), \
                     patch.object(inline, 'get_item_id', return_value=(None, False)) as picker, \
                     patch.object(model, 'add_files') as add:
                    model.browse()
                    self.assertEqual(picker.call_args.args[-1], 'edge_llm')
                    add.assert_not_called()
            finally:
                model.close()

    def test_server_info_duplicate_labels_and_live_language_change_keep_every_row(self):
        client = Client()
        client.watchHealth = Mock()
        client.refreshHealth = Mock()
        ui = info._ui
        label_ids = {'address', *(key for key, _ in info.FACT_LABELS)}
        with patch.object(info, '_ui', side_effect=lambda key, fallback, values=None, *, locale=None:
                          'Duplicate' if key in label_ids else ui(key, fallback, values, locale=locale)):
            dialog = info.ServerInfoDialog(client)
        try:
            self.assertEqual(set(dialog.fields), label_ids)
            self.assertEqual(len({id(widget) for widget in dialog.fields.values()}), len(label_ids))
            self.assertEqual(dialog.fields['address'].text(), client.origin)
            info._locale.set_language('en')
            payload = {'code': 'server-fixture', 'config': {'revision': 'revision-fixture'},
                       'device': {'last_error': 'raw-error'}, 'commands': {'evicted': 0}}
            client.healthReady.emit(json.dumps({'status': 'ready', 'data': payload, 'receivedAt': 'now'}))
            for key, expected in info.fact_values(payload, locale=dialog.locale).items():
                self.assertEqual(dialog.fields[key].text(), expected)
            self.assertEqual(dialog.fields['code'].text(), 'server-fixture')
            self.assertEqual(dialog.fields['config'].text(), 'revision-fixture')
            self.assertEqual(dialog.fields['last_error'].text(), 'raw-error')
            self.assertEqual(dialog.fields['evicted'].text(), '0')
            self.assertEqual(dialog.fields['address'].text(), client.origin)
        finally:
            dialog.reject()
            dialog.deleteLater()
            client.watchHealth.assert_called_with(False)


if __name__ == '__main__':
    unittest.main()
