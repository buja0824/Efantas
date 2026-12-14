"""Locale aliases share data without sharing language or crossing bundle paths."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]

def load(index):
    spec=importlib.util.spec_from_file_location('locale_alias_'+str(index),ROOT/'deploy/desktop_preview/app_locale.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

class LocaleCacheTest(unittest.TestCase):
    def setUp(self):
        self.modules=[load(i) for i in range(20)]
        self.modules[0].catalog.cache_clear();self.addCleanup(self.modules[0].catalog.cache_clear)

    def test_aliases_parse_once_even_on_concurrent_first_use_and_keep_same_data(self):
        read=Path.read_text;calls=[]
        def record(p,*args,**kwargs):
            calls.append(str(p));return read(p,*args,**kwargs)
        with patch.object(Path,'read_text',record),ThreadPoolExecutor(max_workers=8) as pool:
            values=list(pool.map(lambda m:m.catalog(),self.modules))
            legacy=[m._legacy_catalog(m._base()) for m in self.modules]
        self.assertEqual(len(calls),2)
        self.assertTrue(all(x is values[0] for x in values))
        self.assertTrue(all(x is legacy[0] for x in legacy))
        self.assertNotEqual(self.modules[0].text('shell.workspace',locale='en'),self.modules[-1].text('shell.workspace',locale='ko'))

    def test_clear_from_any_alias_invalidates_shared_data(self):
        old=self.modules[0].catalog();self.modules[-1].catalog.cache_clear()
        new=self.modules[0].catalog();self.assertIsNot(old,new);self.assertEqual(old,new)
        self.assertIs(self.modules[-1].catalog(),new)

    def test_source_and_packaged_roots_do_not_cross_and_failed_validation_retries(self):
        m=self.modules[0];original=m.catalog()
        with tempfile.TemporaryDirectory() as tmp:
            bundle=Path(tmp);ui=bundle/'desktop-ui/locales';ui.mkdir(parents=True)
            for lang in ('en','ko'):
                doc=m._read_language(m._base(),lang);doc['messages']['shell.workspace']='Bundle '+lang
                (ui/f'{lang}.js').write_text(f'globalThis.EfantasLocale_{lang} = '+json.dumps(doc,ensure_ascii=False)+';\n')
            with patch.object(sys,'frozen',True,create=True),patch.object(sys,'_MEIPASS',str(bundle),create=True):
                self.assertEqual(m.text('shell.workspace',locale='en'),'Bundle en')
                self.assertIs(m.catalog(),self.modules[-1].catalog())
                ko=ui/'ko.js';data=ko.read_text();ko.unlink();m.catalog.cache_clear()
                with self.assertRaises(FileNotFoundError):m.catalog()
                ko.write_text(data);self.assertEqual(m.text('shell.workspace',locale='ko'),'Bundle ko')
        self.assertEqual(m.catalog(),original)

    def test_explicit_build_validation_does_not_reuse_runtime_cache(self):
        m=self.modules[0];m.catalog()
        with patch.object(m,'_read_language',side_effect=ValueError('invalid bundle')):
            with self.assertRaisesRegex(ValueError,'invalid bundle'):m.load_catalog(m._base())
        self.assertTrue(m.catalog()['messages'])

if __name__=='__main__':unittest.main()
