"""English example sources retain Korean labels and identical form semantics."""
import copy
import importlib.util
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
APP = QApplication.instance() or QApplication([])


def load(name):
    spec = importlib.util.spec_from_file_location('source_language_' + name,
        ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


photo, documents, locale = load('photo_tasks'), load('task_documents'), load('app_locale')


class SourceLanguageTest(unittest.TestCase):
    def setUp(self):
        previous = APP.property('efantas_app_language')
        self.addCleanup(lambda: APP.setProperty('efantas_app_language', previous))

    def test_all_original_form_outputs_and_rejections_are_identical(self):
        matrix = json.loads((HERE / 'fixtures/ko/source_language_native_forms.json').read_text())
        self.assertEqual(len(matrix['cases']), 128)
        with patch.object(photo, 'uuid4', return_value=SimpleNamespace(hex='1' * 32)):
            for row in matrix['cases']:
                with self.subTest(language=row['language'], kind=row['kind'], form=row['form'], method=row['method']):
                    APP.setProperty('efantas_app_language', row['language'])
                    try:
                        result = {'task': getattr(photo, row['method'])('input_fixture', copy.deepcopy(row['form']),
                            copy.deepcopy(matrix['capabilities']), input_kind=row['kind'])}
                    except ValueError as error:
                        result = {'error': str(error)}
                    self.assertEqual(result, row['expected'])

    def test_contract_examples_are_english_without_changing_semantic_fields(self):
        originals = HERE / 'fixtures/ko/contracts_v0'
        hangul = re.compile(r'[\uac00-\ud7a3]')
        changed = []
        derived = []

        def compare(old, new, path=''):
            self.assertIs(type(new), type(old), path)
            if isinstance(old, dict):
                self.assertEqual(old.keys(), new.keys(), path)
                for key in old: compare(old[key], new[key], path + '/' + key)
            elif isinstance(old, list):
                self.assertEqual(len(old), len(new), path)
                for index, (a, b) in enumerate(zip(old, new)): compare(a, b, path + '/' + str(index))
            elif old != new:
                self.assertIsInstance(old, str, path)
                if path in ('/task_sha256', '/plan_sha256'):
                    target = 'people.task.json' if path == '/task_sha256' else 'people.plan.json'
                    self.assertEqual(old, hashlib.sha256((originals / target).read_bytes()).hexdigest())
                    self.assertEqual(new, hashlib.sha256((ROOT / 'contracts/v0/examples' / target).read_bytes()).hexdigest())
                    derived.append(path)
                    return
                self.assertRegex(old, hangul)
                self.assertNotRegex(new, hangul)
                self.assertTrue(path.split('/')[-1] in {'description', 'purpose', 'request', 'scope', 'message', 'summary', 'reason'}
                    or '/limitations/' in path or path.startswith('/readiness/alternatives/'), path)
                changed.append(path)
        files = sorted(originals.glob('*.json'))
        self.assertEqual(len(files), 20)
        for original in files:
            with self.subTest(example=original.name):
                new_path = ROOT / 'contracts/v0/examples' / original.name
                compare(json.loads(original.read_text()), json.loads(new_path.read_text()))
                self.assertNotRegex(new_path.read_text(), hangul)
        self.assertEqual(len(changed), 54)
        self.assertEqual(len(derived), 8)

    def test_bundled_titles_keep_original_korean_and_raw_examples_are_english(self):
        old = json.loads((HERE / 'fixtures/ko/contracts_v0/index.json').read_text())['fixtures']
        english = json.loads((ROOT / 'contracts/v0/examples/index.json').read_text())['fixtures']
        reader = documents.TaskDocumentReader(ROOT / 'contracts/v0')
        for code, expected in [('ko', old), ('en', english), ('ko', old)]:
            APP.setProperty('efantas_app_language', code)
            listing = reader.examples()
            self.assertTrue(listing['ok'], listing)
            self.assertEqual([row['title'] for row in listing['examples']], [row['purpose'] for row in expected])
            loaded = reader.openExample('people.task.json')
            self.assertTrue(loaded['ok'], loaded)
            self.assertEqual(loaded['document']['request'], 'How many people are in this photo?')

    def test_edited_title_is_never_rewritten_as_a_bundled_translation(self):
        with tempfile.TemporaryDirectory(prefix='efantas-source-language-') as directory:
            target = Path(directory) / 'contracts'
            shutil.copytree(ROOT / 'contracts/v0', target)
            index = target / 'examples/index.json'
            value = json.loads(index.read_text())
            value['fixtures'][0]['purpose'] = 'Untrusted sample title'
            index.write_text(json.dumps(value))
            reader = documents.TaskDocumentReader(target)
            for code in ('ko', 'en'):
                APP.setProperty('efantas_app_language', code)
                self.assertEqual(reader.examples()['examples'][0]['title'], 'Untrusted sample title')


if __name__ == '__main__':
    unittest.main()
