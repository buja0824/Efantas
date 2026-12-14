"""App copy metadata changes language without changing hardware decisions or facts."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "compatibility_copy_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('compatibility_x', ROOT / 'deploy/desktop_preview/compatibility.py')
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class CompatibilityCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def tearDown(self):
        c._app_locale.set_language('ko')

    def runtime(self, **kwargs):
        rt = dict(host='fixture-device', kind='embedded', status='online', os='Linux', tensorrt='fixture',
                  supports=dict(search=True, deploy=True, offline=True, collect=True))
        rt.update(kwargs)
        return {'runtime': rt}

    def test_language_only_changes_copy_not_snapshot_permissions_or_original_facts(self):
        payload = self.runtime()
        source = copy.deepcopy(payload)
        device = {'device': {'gpu_pct': 0, 'sllm': False}, 'manifest_synced': True}
        c._app_locale.set_language('ko')
        ko = c.target_check(payload, device, {})
        ko_copy = c.localized_field(ko, 'reason')
        c._app_locale.set_language('en')
        en = c.target_check(payload, device, {})
        self.assertEqual(ko, en)
        self.assertEqual(en['state'], 'available')
        self.assertTrue(en['permissions']['deploy'])
        self.assertNotEqual(ko_copy, c.localized_field(ko, 'reason'))
        self.assertIn('were verified', c.localized_field(ko, 'reason'))
        self.assertEqual(payload, source)
        self.assertEqual(en['runtime'], payload['runtime'])
        for row in en['checks']:
            self.assertNotRegex(c.localized_field(row, 'name'), _KO["text_f0dae71f5626"])
            self.assertNotRegex(c.localized_field(row, 'detail'), _KO["text_f0dae71f5626"])

    def test_raw_server_error_equal_to_app_fallback_never_gets_translation_metadata(self):
        c._app_locale.set_language('en')
        payload = self.runtime(facts=None, facts_error=_KO["text_b754ec6e165e"])
        result = c.target_check(payload, {}, {})
        self.assertEqual(result['state'], 'unknown')
        row = next(row for row in result['checks'] if row.get('name_message_key') == 'compatibility.check.environment')
        self.assertNotIn('detail_message_key', row)
        self.assertEqual(c.localized_field(row, 'detail'), _KO["text_b754ec6e165e"])
        payload['runtime'].pop('facts_error')
        fallback = c.target_check(payload, {}, {})['checks'][-1]
        self.assertEqual(c.localized_field(fallback, 'detail'), 'Check data unavailable')

    def test_facts_rows_preserve_raw_module_errors_and_gpu_names(self):
        c._app_locale.set_language('en')
        facts = {'runner_python_ok': True, 'os': {'system': 'Linux'},
                 'python': {'executable': 'python-fixture', 'version': 'test'},
                 'imports': {'fixture-module': {'ok': False, 'error': _KO["text_50f37999146f"]}, 'empty-module': {'ok': True}},
                 'cuda': {'gpu': {'name': _KO["text_49f943abc9c4"], 'vram_total_mb': 1000, 'vram_free_mb': 500, 'unified_memory': True}, 'driver_version': 'fixture-driver'},
                 'capture': {'fixture-capture': True}, 'memory': {'total_mb': 3000, 'available_mb': 2000}, 'disk': {'free_mb': 6000}}
        result = c.target_check(self.runtime(facts=facts), {}, {})
        self.assertEqual(result['state'], 'available')
        errors = next(row for row in result['checks'] if row['name'] == 'fixture-module')
        self.assertNotIn('name_message_key', errors)
        self.assertNotIn('detail_message_key', errors)
        self.assertEqual(c.localized_field(errors, 'detail'), _KO["text_50f37999146f"])
        gpu = next(row for row in result['checks'] if row.get('detail_message_key') == 'compatibility.detail.gpu')
        self.assertIn(_KO["text_49f943abc9c4"], c.localized_field(gpu, 'detail'))
        self.assertIn('CUDA: Unknown', c.localized_field(gpu, 'detail'))
        self.assertEqual(result['facts'], facts)

    def test_capacity_numbers_and_stale_metrics_remain_the_same_across_languages(self):
        device = {'chain': {'layers': {'custom-layer': {'engine': 'fixture.engine'}}},
                  'remote': {'engines': [{'name': 'fixture.engine', 'mb': 100}]},
                  'device': {'ram_total_mb': 4000, 'ram_used_mb': 1000, 'cpu_pct': 20, 'gpu_pct': 30}}
        before = copy.deepcopy(device)
        report = c.capacity(device, {}, {}, fresh=True)
        self.assertEqual((report['low_mb'], report['high_mb'], report['free_mb'], report['risk']), (968, 1936, 3000, 'allowance'))
        c._app_locale.set_language('en')
        self.assertNotRegex(c.localized_field(report, 'basis') + c.localized_field(report, 'note'), _KO["text_f0dae71f5626"])
        self.assertEqual(report, c.capacity(device, {}, {}, fresh=True))
        stale = c.capacity(device, {}, {}, fresh=False)
        self.assertIsNone(stale['free_mb'])
        self.assertIsNone(stale['gpu_pct'])
        self.assertEqual(device, before)

    def test_client_model_labels_and_blocker_translate_without_getting_or_selecting_models(self):
        with tempfile.TemporaryDirectory() as directory:
            api = SimpleNamespace(identity='fixture', running=False, transport_available=False,
                                  connectionChanged=Mock(), _get=Mock())
            client = c.CompatibilityClient(api, directory, same_host=False)
            try:
                client.values = {'/api/runtime': self.runtime(status='offline')}
                client.last_received = time.monotonic()
                report = client.snapshot()
                c._app_locale.set_language('en')
                self.assertIn('Object detector CV', [c.localized_field(row, 'label') for row in report['models']])
                self.assertIn('not responding', client.blocker('deploy'))
                self.assertEqual(client.blocker('stop_search'), '')
                api._get.assert_not_called()
                self.assertFalse(client.path.exists())
                self.assertEqual(report['models'][0]['resolved'], client.snapshot()['models'][0]['resolved'])
            finally:
                client.close()


if __name__ == '__main__':
    unittest.main()
