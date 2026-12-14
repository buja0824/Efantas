"""App receipt guidance follows its language without rewriting server data."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "command_language_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qt_test_isolation import isolate_qt_paths
_storage = tempfile.TemporaryDirectory(prefix='efantas-command-language-')
isolate_qt_paths(_storage.name)
from PySide6.QtCore import QCoreApplication

APP = QCoreApplication.instance() or QCoreApplication([])
ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('command_language_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


class CommandLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {name: load(name) for name in ('command_result', 'model_deploy', 'search_request', 'search_restart')}

    def setUp(self):
        previous = APP.property('efantas_app_language')
        self.addCleanup(APP.setProperty, 'efantas_app_language', previous)

    def cases(self, raw):
        m = self.modules; command = {'command_id': 'fixture', 'name': 'detector', 'layer': 'detector', 'expected_generation': 1}
        def receipt(kind, state, saved, **extra):
            return {'command_id': 'fixture', 'kind': kind, 'state': state, 'saved': saved, 'error': raw, **extra}
        return [
            (m['command_result'].interpret, receipt('restore_layer', 'rejected', False, retryable=True), command, {'lookup': True}),
            (m['command_result'].interpret, receipt('restore_layer', 'rejected', False, retryable=False), command, {'lookup': True}),
            (m['command_result'].interpret, receipt('restore_layer', 'failed', 'unknown'), command, {'lookup': True}),
            (m['model_deploy'].interpret, receipt('deploy', 'rejected', False), command, {'lookup': True}),
            (m['model_deploy'].interpret, receipt('deploy', 'failed', 'unknown'), command, {'lookup': True}),
            (m['search_request'].response, receipt('search_start', 'failed', 'unknown', known=True), command, {'lookup': True}),
            (m['search_request'].response, receipt('search_start', 'rejected', False, known=True), command, {'lookup': True}),
        ]

    def test_only_app_prose_changes_and_original_error_is_unchanged(self):
        raw = 'Stopped before completion – <original> {id}'
        for call, value, command, kwargs in self.cases(raw):
            before = copy.deepcopy(value)
            APP.setProperty('efantas_app_language', 'ko'); ko = call(200, value, True, command, **kwargs)
            APP.setProperty('efantas_app_language', 'en'); en = call(200, value, True, command, **kwargs)
            with self.subTest(module=call.__module__, state=value['state'], retryable=value.get('retryable')):
                self.assertIn(raw, ko['message']); self.assertIn(raw, en['message'])
                self.assertNotEqual(ko['message'], en['message'])
                self.assertFalse(any(_KO["text_64ee5293d31b"] <= c <= _KO["text_96c91a36d9d5"] for c in en['message']))
                self.assertEqual({k:v for k,v in ko.items() if k!='message'}, {k:v for k,v in en.items() if k!='message'})
                self.assertEqual(value, before)

    def test_restart_prefix_uses_app_language_and_keeps_raw_korean_if_server_sent_it(self):
        raw = _KO["text_77daff9afd8c"]
        value = {'error': raw}; before = copy.deepcopy(value)
        APP.setProperty('efantas_app_language', 'en')
        en = self.modules['search_restart'].response(409, value, False)
        self.assertEqual(en['message'], 'The restart request was rejected: ' + raw)
        self.assertEqual(value, before); self.assertEqual(en['outcome'], 'rejected'); self.assertFalse(en['unresolved'])

    def test_korean_original_wrappers_and_default_rejection_remain_formal(self):
        APP.setProperty('efantas_app_language', 'ko')
        call, value, command, kwargs = self.cases('original')[2]
        self.assertEqual(call(200, value, True, command, **kwargs)['message'],
                         _KO["text_ac6b598e80e6"])
        value = {'command_id':'fixture', 'kind':'restore_layer', 'state':'rejected', 'saved':False, 'retryable':True}
        APP.setProperty('efantas_app_language', 'en')
        message = self.modules['command_result'].interpret(200,value,True,command,lookup=True)['message']
        self.assertTrue(message.startswith('The request was rejected before saving.'))


if __name__ == '__main__': unittest.main()
