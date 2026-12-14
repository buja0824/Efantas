"""Exercise Windows installer guards with a stub compiler, never a native build."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('windows_installer', ROOT/'deploy/desktop_preview/packaging/windows_installer.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class WindowsInstallerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='efantas-windows-installer-test-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bundle = self.root/'bundle with spaces'
        self.output = self.root/'installer output'
        self.compiler = self.root/'official compiler fixture/ISCC.exe'
        self.compiler.parent.mkdir()
        self.compiler.write_bytes(b'synthetic ISCC fixture')
        (self.compiler.parent/'Default.isl').write_text('synthetic English messages')
        (self.compiler.parent/'Languages').mkdir()
        (self.compiler.parent/'Languages/Korean.isl').write_text('synthetic Korean messages')
        executable = self.bundle/'dist/EfantasDesktop/EfantasDesktop.exe'
        executable.parent.mkdir(parents=True)
        header = bytearray(64)
        header[:2] = b'MZ'
        header[60:64] = (64).to_bytes(4, 'little')
        executable.write_bytes(header+b'PE\x00\x00\x64\x86')
        for relative in ('_internal/desktop-ui/assets/app-icon.ico',
                         '_internal/licenses/Efantas/LICENSE'):
            asset = executable.parent/relative
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(b'synthetic installer asset')
        self.info = {'platform': 'win32', 'architecture': 'AMD64', 'source_dirty': False,
                     'distribution': 'internal', 'version': '0.74.0', 'source_commit': 'a'*40}
        self.write_info()
        self.origin = {'source_commit': 'a'*40, 'source_dirty': False}

    def write_info(self):
        (self.bundle/'build-info.json').write_text(json.dumps(self.info))

    def invoke(self, platform='win32', compiler=None, extra=('--internal',)):
        args = ['windows_installer.py', '--bundle', str(self.bundle), '--output', str(self.output),
                '--iscc', str(self.compiler), *extra]
        with patch.object(sys, 'argv', args), patch.object(sys, 'platform', platform), \
                patch.object(installer, 'source_identity', return_value=self.origin), \
                patch.object(installer.subprocess, 'run', side_effect=compiler) as run, \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            installer.main()
            return run, out.getvalue()

    def compile_fixture(self, args, **kwargs):
        self.assertTrue(kwargs['check'])
        self.assertIn('/DBundleDir='+str(self.bundle), args)
        self.assertIn('/O'+str(self.output), args)
        self.assertIn('/DAppVersion=0.74.0', args)
        script = Path(args[-1]).read_text(encoding='utf-8')
        self.assertTrue(script.startswith('#define LocalizedInstallerData 1'))
        self.assertNotIn('@EFANTAS_KOREAN_CUSTOM_MESSAGES@', script)
        self.assertEqual(sum(line.startswith('korean.') for line in script.splitlines()), 5)
        path = self.output/'EfantasDesktop-0.74.0-windows-x64-setup.exe'
        path.write_bytes(b'MZ synthetic Inno installer fixture')
        return subprocess.CompletedProcess(args, 0)

    def test_hash_works_without_python311_file_digest(self):
        path = self.root/'large synthetic installer.exe'
        contents = b'fixture'*200000
        path.write_bytes(contents)
        with patch.object(hashlib, 'file_digest', side_effect=AssertionError('Python 3.11-only API'), create=True):
            self.assertEqual(installer.sha256_file(path), hashlib.sha256(contents).hexdigest())

    def test_native_windows_required_before_writing(self):
        with self.assertRaises(SystemExit):
            self.invoke(platform='linux')
        self.assertFalse(self.output.exists())

    def test_stub_compile_preserves_source_identity_and_records_unsigned_hash(self):
        run, raw = self.invoke(compiler=self.compile_fixture)
        self.assertEqual(run.call_count, 1)
        record = json.loads(raw)
        path = Path(record['installer'])
        self.assertEqual(record['source'], 'a'*40)
        self.assertFalse(record['signed'])
        self.assertFalse(record['publication_ready'])
        self.assertFalse(record['native_local_server_included'])
        self.assertEqual(record['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(path.with_suffix('.exe.sha256').read_text(), record['sha256']+'  '+path.name+'\n')
        readiness = json.loads((self.output/'windows-installer-readiness.json').read_text())
        self.assertEqual(readiness['source_commit'], 'a'*40)
        self.assertEqual(readiness['installer_sha256'], record['sha256'])
        self.assertEqual(readiness['components'], ['desktop'])
        self.assertFalse(readiness['native_install_tested'])
        self.assertFalse(readiness['publication_ready'])

    def test_renamed_linux_or_x86_executable_rejected_before_compilation(self):
        path = self.bundle/'dist/EfantasDesktop/EfantasDesktop.exe'
        correct = path.read_bytes()
        for data in (b'\x7fELF'+bytes(80), correct[:-2]+b'\x4c\x01'):
            with self.subTest(data=data[:4]):
                path.write_bytes(data)
                with self.assertRaises(SystemExit):
                    self.invoke(compiler=self.compile_fixture)
                self.assertFalse(self.output.exists())

    def test_missing_icon_or_license_rejected_before_compilation(self):
        base = self.bundle/'dist/EfantasDesktop'
        for relative in ('_internal/desktop-ui/assets/app-icon.ico',
                         '_internal/licenses/Efantas/LICENSE'):
            with self.subTest(relative=relative):
                path = base/relative
                original = path.read_bytes()
                path.unlink()
                with self.assertRaises(SystemExit):
                    self.invoke(compiler=self.compile_fixture)
                self.assertFalse(self.output.exists())
                path.write_bytes(original)

    def test_missing_compiler_or_language_file_rejected_before_output(self):
        for path in (self.compiler, self.compiler.parent/'Default.isl',
                     self.compiler.parent/'Languages/Korean.isl'):
            with self.subTest(asset=path.name):
                original = path.read_bytes()
                path.unlink()
                with self.assertRaises(SystemExit):
                    self.invoke(compiler=self.compile_fixture)
                self.assertFalse(self.output.exists())
                path.write_bytes(original)

    def test_mismatched_bundle_metadata_rejected_without_compilation(self):
        for field, value in (('platform', 'linux'), ('architecture', 'arm64'),
                             ('source_dirty', True), ('distribution', 'public'), ('version', 'invalid')):
            with self.subTest(field=field):
                previous = self.info[field]
                self.info[field] = value
                self.write_info()
                with self.assertRaises(SystemExit):
                    self.invoke(compiler=self.compile_fixture)
                self.assertFalse(self.output.exists())
                self.info[field] = previous
        self.write_info()

    def test_changed_source_rejected_before_compilation(self):
        for source in ({'source_commit': 'b'*40, 'source_dirty': False},
                       {'source_commit': 'a'*40, 'source_dirty': True}):
            with self.subTest(source=source):
                self.origin = source
                with self.assertRaises(SystemExit):
                    self.invoke(compiler=self.compile_fixture)
                self.assertFalse(self.output.exists())

    def test_public_bundle_changed_since_review_rejected_before_compile(self):
        self.info['distribution'] = 'public'
        self.write_info()
        (self.bundle/'frozen-code-review.json').write_text('{"passed": true}')
        audit = types.ModuleType('audit_frozen')
        audit.inspect_bundle = lambda *args, **kwargs: {'passed': False}
        with patch.dict(sys.modules, {'audit_frozen': audit}), self.assertRaises(SystemExit):
            self.invoke(compiler=self.compile_fixture, extra=())
        self.assertFalse(self.output.exists())

    def test_existing_installer_not_overwritten(self):
        self.output.mkdir()
        path = self.output/'EfantasDesktop-0.74.0-windows-x64-setup.exe'
        path.write_bytes(b'original fixture')
        with self.assertRaises(SystemExit):
            self.invoke(compiler=self.compile_fixture)
        self.assertEqual(path.read_bytes(), b'original fixture')


if __name__ == '__main__':
    unittest.main()
