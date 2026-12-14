"""Warm locale lookups do not re-resolve paths or acquire the shared load lock."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from locale_cache_test import load


class LocaleHotPathTest(unittest.TestCase):
    def setUp(self):
        self.a, self.b = load('hot-a'), load('hot-b')
        self.a.catalog.cache_clear()
        self.addCleanup(self.a.catalog.cache_clear)

    def test_warm_aliases_read_without_filesystem_or_shared_loading_lock(self):
        self.assertIs(self.a.catalog(), self.b.catalog())
        self.a._legacy_catalog(self.a._base())
        self.b._legacy_catalog(self.b._base())
        class NoLock:
            def __enter__(self):
                raise AssertionError('Warm lookup acquired the shared loading lock')
            def __exit__(self, *args):
                pass
        with patch.object(Path, 'resolve', side_effect=AssertionError('Warm path resolution')), \
             patch.object(Path, 'read_text', side_effect=AssertionError('Warm catalog read')), \
             patch.object(self.a._shared, 'lock', NoLock()):
            for _ in range(100):
                self.assertTrue(self.a.text('shell.workspace', locale='en'))
                self.assertTrue(self.b.text('shell.workspace', locale='ko'))
                self.assertIs(self.a._legacy_catalog(self.a._base()), self.b._legacy_catalog(self.b._base()))

    def test_clear_from_other_alias_refreshes_resolved_symlink_and_shared_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ('first', 'second'):
                languages = folder / name / 'locales'
                languages.mkdir(parents=True)
                for lang in ('ko', 'en'):
                    data = {'version': 1, 'language': lang,
                            'metadata': {'label': lang, 'locale': lang, 'coverage': 'fixture', 'reviewed': False},
                            'messages': {'title': name}}
                    (languages / (lang + '.js')).write_text(
                        'globalThis.EfantasLocale_' + lang + ' = ' + json.dumps(data) + ';\n')
            alias = folder / 'alias'
            try:
                alias.symlink_to(folder / 'first', target_is_directory=True)
            except OSError:
                self.skipTest('Symlinks are unavailable for this test account')
            old = self.a._cached_bundle(alias)
            self.assertEqual(old[0]['messages']['title']['en'], 'first')
            alias.unlink()
            alias.symlink_to(folder / 'second', target_is_directory=True)
            self.b.catalog.cache_clear()
            updated = self.a._cached_bundle(alias)
            self.assertEqual(updated[0]['messages']['title']['en'], 'second')
            self.assertIs(self.b._cached_bundle(alias), updated)
            self.assertIsNot(old, updated)


if __name__ == '__main__':
    unittest.main()
