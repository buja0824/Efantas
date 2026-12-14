"""Verify localized fixture data and the assertions that consume it."""
import ast
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
DATA = HERE / 'fixtures' / 'ko'
RESERVED_KEYS = frozenset(json.loads((HERE / 'fixture_guard_keys.json').read_text(encoding='utf-8')))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in RESERVED_KEYS:
            raise ValueError(f'Reserved localized fixture key: {key}')
        if key in result:
            raise ValueError(f'Duplicate fixture key: {key}')
        result[key] = value
    return result


def read_fixture(path):
    def reject_constant(value):
        raise ValueError(f'Non-finite fixture value: {value}')
    return json.loads(path.read_text(encoding='utf-8'),
                      object_pairs_hook=unique_object, parse_constant=reject_constant)


def declarations():
    """Find the data loaders without executing the test modules."""
    for source in sorted(HERE.glob('*.py')):
        tree = ast.parse(source.read_text(encoding='utf-8'))
        for node in tree.body:
            if (isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == '_KO' for t in node.targets)):
                names = [n.value for n in ast.walk(node.value)
                         if isinstance(n, ast.Constant) and isinstance(n.value, str)
                         and n.value.endswith('.json')]
                if len(names) != 1 or Path(names[0]).name != names[0]:
                    raise ValueError(f'Unrecognized localized loader: {source.name}')
                yield source, DATA / names[0], tree
    pattern = re.compile(r"\brequire\(\s*['\"]\./fixtures/ko/([^'\"]+\.json)['\"]\s*\)")
    for source in sorted(HERE.glob('*.cjs')):
        for name in pattern.findall(source.read_text(encoding='utf-8')):
            if Path(name).name != name:
                raise ValueError(f'Unexpected fixture path: {name}')
            yield source, DATA / name, None


class FixtureIntegrityTest(unittest.TestCase):
    def test_runtime_introspection_names_are_rejected_at_every_depth(self):
        with tempfile.TemporaryDirectory(prefix='efantas-fixture-keys-') as directory:
            path = Path(directory) / 'synthetic.json'
            for key in RESERVED_KEYS:
                for data in ({key: 'fixture text'}, {'group': {key: 'fixture text'}}):
                    with self.subTest(key=key, nested='group' in data):
                        path.write_text(json.dumps(data), encoding='utf-8')
                        with self.assertRaisesRegex(ValueError, 'Reserved localized fixture key: ' + key):
                            read_fixture(path)

    def test_all_korean_fixtures_are_strict_utf8_json(self):
        paths = sorted(DATA.glob('*.json'))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path.name):
                read_fixture(path)

    def test_declared_localized_fixtures_exist_and_contain_only_text(self):
        rows = list(declarations())
        self.assertTrue(rows)

        def text_tree(value):
            if isinstance(value, str):
                return
            self.assertIsInstance(value, dict)
            self.assertTrue(value)
            for child in value.values():
                text_tree(child)

        for source, path, _ in rows:
            with self.subTest(source=source.name, fixture=path.name):
                self.assertTrue(path.is_file(), f'Missing fixture: {path.name}')
                values = read_fixture(path)
                self.assertIsInstance(values, dict)
                text_tree(values)

    def test_python_fixture_keys_are_present(self):
        for source, path, tree in declarations():
            if tree is None:
                continue
            values = read_fixture(path)
            self.assertIsInstance(values, dict)
            for node in ast.walk(tree):
                if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                        and node.value.id == '_KO' and isinstance(node.slice, ast.Constant)):
                    with self.subTest(source=source.name, key=node.slice.value):
                        self.assertIn(node.slice.value, values)

    def test_javascript_fixture_accesses_are_present(self):
        """Run real assertions with recursive key checks, including computed keys."""
        node = shutil.which('node')
        self.assertIsNotNone(node, 'Node.js is required to verify JavaScript fixture accesses.')
        sources = sorted({source for source, _, tree in declarations() if tree is None})
        self.assertTrue(sources)
        result = subprocess.run(
            [node, '--require', str(HERE / 'fixture_guard.cjs'), '--test', '--test-concurrency=2',
             str(HERE / 'fixture_guard.test.cjs'), *(str(source) for source in sources)],
            cwd=HERE.parent.parent, capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0,
                         'Guarded JavaScript fixture assertions failed:\n' + result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
