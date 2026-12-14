"""Windows prerequisites on synthetic hosts; these are not native OS passes."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    'windows_readiness', ROOT/'deploy/desktop_preview/packaging/windows_readiness.py')
ready = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ready)


class WindowsReadinessTest(unittest.TestCase):
    def host(self):
        return {'platform': 'win32', 'machine': 'amd64', 'bits': 64,
                'python': [3, 12], 'windows_build': 19045,
                'installed': {'PySide6': '6.9.2'},
                'vc_runtime': {'vcruntime140.dll': True, 'msvcp140.dll': True}}

    def test_target_pins_include_exact_qt_family_and_optional_server_wheels(self):
        app = ready.package_pins()
        self.assertTrue(all(app[name] == app['PySide6'] for name in ready.QT_PACKAGES))
        self.assertNotIn('onnxruntime', app)
        server = ready.package_pins(include_server=True)
        self.assertEqual(server['onnxruntime'], '1.30.0')
        self.assertEqual(server['kiwipiepy'], '0.24.0')
        self.assertEqual({name: server[name] for name in (
            'rapidocr', 'pyclipper', 'shapely', 'omegaconf', 'colorlog',
            'antlr4-python3-runtime')}, {
            'rapidocr': '3.9.2', 'pyclipper': '1.4.0', 'shapely': '2.2.0',
            'omegaconf': '2.3.1', 'colorlog': '6.12.0',
            'antlr4-python3-runtime': '4.9.3'})
        self.assertNotIn('rapidocr', app)
        self.assertNotIn('torch', server)

    def test_ocr_python_markers_use_target_not_inspection_host(self):
        old = ready.package_pins(include_server=True, python_target=(3, 10))
        current = ready.package_pins(include_server=True, python_target=(3, 11))
        self.assertEqual(old['shapely'], '2.1.2')
        self.assertEqual(current['shapely'], '2.2.0')

    def test_exact_pin_parser_rejects_unreviewed_markers_and_install_options(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'requirements.txt'
            for content in ('package>=1.0', '--no-deps',
                            'package==1; sys_platform == "win32"',
                            'package==1; python_version >= "3.11" or extra == "x"'):
                with self.subTest(content=content):
                    path.write_text(content, encoding='utf-8')
                    with self.assertRaises(ValueError):
                        ready.pinned_requirements(path)
            path.write_text('package==1\npackage==2\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                ready.pinned_requirements(path)

    def test_plan_has_ko_en_and_never_claims_native_or_public_success(self):
        record = ready.plan({'PySide6': '6.9.2'}, 'local')
        self.assertEqual(record['target']['app_languages'], ['ko', 'en'])
        self.assertFalse(record['installation']['native_local_server'])
        self.assertFalse(record['native_windows_tested'])
        self.assertFalse(record['publication_ready'])
        self.assertTrue(all(row['status'] == 'not_run' for row in record['manual_checks']))
        self.assertIn('vision_mmproj_runtime_and_cancel', record['backend_gaps'])

    def test_server_plan_preserves_explicit_no_deps_contract_without_resolving_it(self):
        pins = ready.package_pins(include_server=True)
        record = ready.plan(pins, include_server=True)
        selected = record['server_dependency_inspection']
        self.assertEqual(selected['ocr_requirements'], list(ready.OCR_REQUIREMENTS))
        self.assertEqual(selected['install_options'], {'rapidocr': ['--no-deps']})
        self.assertEqual(selected['dependency_resolution'], 'not_performed')
        self.assertFalse(record['installation']['native_local_server'])
        self.assertFalse(record['native_windows_tested'])
        self.assertFalse(ready.plan({})['server_dependency_inspection']['enabled'])

    def test_unsupported_host_abi_python_or_build_cannot_pass(self):
        pins = {'PySide6': '6.9.2'}
        self.assertTrue(ready.assess_host(self.host(), pins)['passed'])
        for field, value, expected in (
                ('platform', 'linux', 'native_windows_required'),
                ('machine', 'arm64', 'windows_x64_python_required'),
                ('bits', 32, 'windows_x64_python_required'),
                ('python', [3, 13], 'python312_required'),
                ('windows_build', 17134, 'windows10_1809_or_windows11_required'),
                ('windows_build', None, 'windows10_1809_or_windows11_required')):
            with self.subTest(field=field):
                host = self.host()
                host[field] = value
                self.assertIn(expected, ready.assess_host(host, pins)['issues'])

    def test_pin_and_vc_failures_are_actionable_without_private_loader_details(self):
        host = self.host()
        host['installed']['PySide6'] = '6.10.0'
        host['vc_runtime']['msvcp140.dll'] = False
        assessment = ready.assess_host(host, {'PySide6': '6.9.2'})
        self.assertFalse(assessment['passed'])
        self.assertEqual(assessment['issues'], ['package_pin_mismatch:PySide6', 'vc_runtime_missing'])

    def test_local_server_remains_blocked_even_on_ready_build_host(self):
        assessment = ready.assess_host(self.host(), {'PySide6': '6.9.2'}, 'local')
        self.assertEqual(assessment['issues'], ['native_windows_server_not_ported'])

    def test_cp312_and_stable_abi_wheels_match_but_not_wrong_arch_or_python(self):
        accepted = ('pyside6-6.9.2-cp39-abi3-win_amd64.whl',
                    'onnxruntime-1.30.0-cp312-cp312-win_amd64.whl',
                    'jsonschema-4.25.0-py3-none-any.whl')
        rejected = ('pyside6-6.9.2-cp39-abi3-win_arm64.whl',
                    'onnxruntime-1.30.0-cp313-cp313-win_amd64.whl',
                    'kiwipiepy-0.24.0-cp314-cp314t-win_amd64.whl',
                    'pyside6-6.9.2-cp313-abi3-win_amd64.whl',
                    'package-1.0-cp312-cp312-manylinux_x86_64.whl', 'source.tar.gz')
        self.assertTrue(all(ready.compatible_wheel(value) for value in accepted))
        self.assertFalse(any(ready.compatible_wheel(value) for value in rejected))

    def test_index_skips_yanked_and_records_public_hash_without_download_url(self):
        filename = 'pyside6-6.9.2-cp39-abi3-win_amd64.whl'
        good = {'filename': filename, 'packagetype': 'bdist_wheel',
                'digests': {'sha256': 'a'*64}, 'url': 'not copied into report'}
        metadata = {'urls': [good, dict(good, yanked=True), dict(good, digests={})]}
        result = ready.query_wheels({'PySide6': '6.9.2'}, fetch=lambda *_: metadata)
        self.assertTrue(result['passed'])
        self.assertEqual(result['downloads'], 0)
        self.assertEqual(result['packages'][0]['wheels'], [{'filename': filename, 'sha256': 'a'*64}])
        self.assertNotIn('not copied', json.dumps(result))

    def source_row(self, **changes):
        row = dict(ready.REVIEWED_PYTHON_SDISTS[('antlr4-python3-runtime', '4.9.3')])
        row['packagetype'] = 'sdist'
        row['digests'] = {'sha256': row.pop('sha256')}
        row.update(changes)
        return row

    def test_reviewed_python_source_is_available_but_not_a_windows_wheel_or_install(self):
        calls = []
        def fetch(name, version):
            calls.append((name, version))
            return {'urls': [self.source_row()]}
        result = ready.query_wheels({'antlr4-python3-runtime': '4.9.3'}, fetch)
        self.assertEqual(calls, [('antlr4-python3-runtime', '4.9.3')])
        self.assertTrue(result['passed'])
        self.assertFalse(result['wheel_only_passed'])
        self.assertEqual(result['source_build_required'], ['antlr4-python3-runtime'])
        self.assertEqual(result['downloads'], 0)
        self.assertEqual(result['package_installations'], 0)
        self.assertFalse(result['native_windows_tested'])
        record = result['packages'][0]
        self.assertEqual(record['distribution_kind'], 'reviewed_python_sdist')
        self.assertTrue(record['source_build_required'])
        self.assertEqual(record['wheels'], [])
        self.assertEqual(record['source_distributions'], [
            ready.REVIEWED_PYTHON_SDISTS[('antlr4-python3-runtime', '4.9.3')]])

    def test_source_exception_never_accepts_yanked_or_changed_unreviewed_distributions(self):
        for name, version, row in (
                ('antlr4-python3-runtime', '4.9.3', self.source_row(yanked=True)),
                ('antlr4-python3-runtime', '4.9.3', self.source_row(digests={'sha256': 'b'*64})),
                ('antlr4-python3-runtime', '4.9.3', self.source_row(filename='different.tar.gz')),
                ('antlr4-python3-runtime', '4.9.4', self.source_row()),
                ('pyclipper', '1.4.0', self.source_row())):
            with self.subTest(name=name, version=version, row=row):
                result = ready.query_wheels({name: version}, lambda *_: {'urls': [row]})
                self.assertFalse(result['passed'])
                self.assertEqual(result['source_build_required'], [])

    def test_index_failure_and_missing_wheel_do_not_claim_support(self):
        def failed(*_):
            raise OSError('sensitive local proxy detail')
        result = ready.query_wheels({'PySide6': '6.9.2'}, failed)
        self.assertFalse(result['passed'])
        self.assertNotIn('sensitive', json.dumps(result))
        self.assertFalse(ready.query_wheels({'x': '1'}, lambda *_: {'urls': []})['passed'])

    def test_qt_probe_timeout_and_loader_failure_are_bounded_and_not_exposed(self):
        self.assertTrue(ready.runtime_probe(lambda *a, **kw: subprocess.CompletedProcess(
            a, 0, 'EFANTAS_WINDOWS_QT_OK\n', '')))
        self.assertFalse(ready.runtime_probe(lambda *a, **kw: subprocess.CompletedProcess(
            a, 1, '', 'private path from loader')))
        def timeout(*args, **kwargs):
            self.assertEqual(kwargs['timeout'], 20)
            raise subprocess.TimeoutExpired('child', 20)
        self.assertFalse(ready.runtime_probe(timeout))

    def test_existing_report_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'report.json'
            ready.write_report(path, {'first': True})
            with self.assertRaises(FileExistsError):
                ready.write_report(path, {'first': False})
            self.assertEqual(json.loads(path.read_text()), {'first': True})


if __name__ == '__main__':
    unittest.main()
