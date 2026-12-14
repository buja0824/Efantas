"""Installer language data is explicit and preserves shipped Korean bytes."""
import json as _fixture_json
from pathlib import Path as _FixturePath
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / 'fixtures' / 'ko' / 'packaging_source_test.json').read_text(encoding='utf-8')
)

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / 'deploy/desktop_preview/packaging'

def load(name):
    spec = importlib.util.spec_from_file_location('packaging_' + name, PACKAGING / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

locale, manager, installer, windows = (load(name) for name in ('installer_locale', 'install_manager', 'installer', 'windows_installer'))


class PackagingSourceTest(unittest.TestCase):
    def test_original_manager_tables_and_generated_header_are_byte_identical(self):
        for name in ('KO_MESSAGES', 'KO_PREFIXES', 'KO_MODE_NAMES'):
            self.assertEqual(getattr(manager, name), _KO[name])
        self.assertEqual(installer.HEADER.encode(), _KO['HEADER'].encode())
        self.assertEqual(subprocess.run(['bash', '-n'], input=installer.HEADER, text=True, capture_output=True).returncode, 0)

    def test_selected_data_requires_all_languages_and_messages(self):
        data = json.loads(locale.bundle_bytes())
        self.assertEqual(locale.validate(data), data)
        for change in ('missing-language', 'missing-message', 'invalid-message', 'extra-message'):
            value = json.loads(locale.bundle_bytes())
            if change == 'missing-language': del value['languages']['ko']
            elif change == 'missing-message': value['languages']['ko'].pop(locale.REQUIRED_KEYS[0])
            elif change == 'invalid-message': value['languages']['ko'][locale.REQUIRED_KEYS[0]] = None
            else: value['languages']['ko']['unexpected'] = 'unexpected'
            with self.subTest(change=change), self.assertRaises(ValueError):
                locale.validate(value)

    def test_flat_helper_fails_closed_without_its_data_and_never_needs_qt(self):
        with tempfile.TemporaryDirectory(prefix='efantas-installer-locale-') as directory:
            base = Path(directory)
            (base/'installer_locale.py').write_bytes((PACKAGING/'installer_locale.py').read_bytes())
            code = "import installer_locale; print(len(installer_locale.bundle()['languages']['ko']))"
            result = subprocess.run([sys.executable, '-S', '-B', '-c', code], cwd=base, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Installer language data is missing.', result.stderr)
            (base/'installer-locales.json').write_bytes(locale.bundle_bytes())
            result = subprocess.run([sys.executable, '-S', '-B', '-c', code], cwd=base, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(len(locale.REQUIRED_KEYS)))

    def test_windows_generated_script_keeps_exact_korean_messages(self):
        script = windows.localized_script()
        self.assertTrue(script.startswith('#define LocalizedInstallerData 1\n'))
        self.assertNotIn('@EFANTAS_KOREAN_CUSTOM_MESSAGES@', script)
        self.assertEqual([line for line in script.splitlines() if line.startswith('korean.')], list(_KO['WINDOWS_KO_LINES'].values()))
        template = (PACKAGING/'windows.iss').read_text()
        self.assertIn('#ifndef LocalizedInstallerData', template)
        self.assertFalse(any(line.startswith('korean.') for line in template.splitlines()))

    def test_internal_launchers_name_the_setup_in_english_and_korean(self):
        with tempfile.TemporaryDirectory(prefix='efantas-launchers-') as directory:
            bundle, run = Path(directory)/'bundle', Path(directory)/'out'/'EfantasDesktop-0.0.1.run'
            bundle.mkdir(); run.parent.mkdir(); run.write_text('#!/bin/sh\n')
            installer.launchers(bundle, run, public=False)
            setup = (run.parent/'Efantas Setup.desktop').read_text(encoding='utf-8')
            app = (bundle/'Efantas Desktop.desktop').read_text(encoding='utf-8')
        key = 'p5.packaging.installer.desktop.d3b40f3b747c62'
        self.assertIn('\nName=' + locale.text(key, 'en') + '\nName[ko]=' + locale.text(key, 'ko') + '\nExec=', setup)
        self.assertNotEqual(locale.text(key, 'en'), locale.text(key, 'ko'))
        self.assertIn('\nName=Efantas Desktop\nExec=', app)
        for bad in ('k o', 'ko[', 'ko\n', '', 'korean'):
            with self.assertRaises(ValueError, msg=repr(bad)):
                installer.desktop_entry('x', '/a', '/b', names={bad: 'y'})

    def test_setup_launcher_is_named_in_english_and_korean(self):
        entry = installer.desktop_entry('Efantas Setup', '/opt/x/setup.run', '/opt/x/icon.png', terminal=True, names={'ko': 'K'})
        self.assertIn('\nName=Efantas Setup\nName[ko]=K\nExec="/opt/x/setup.run"\n', entry)
        self.assertEqual(installer.desktop_entry('Efantas Desktop', '/a', '/b'), installer.desktop_entry('Efantas Desktop', '/a', '/b', names={}))
        self.assertNotIn('Name[', installer.desktop_entry('Efantas Desktop', '/a', '/b'))
        self.assertEqual((locale.text('p5.packaging.installer.desktop.d3b40f3b747c62', 'en'), bool(locale.text('p5.packaging.installer.desktop.d3b40f3b747c62', 'ko'))), ('Efantas Setup', True))

    def test_tiny_builder_payload_carries_standalone_locales_and_original_documents(self):
        with tempfile.TemporaryDirectory(prefix='efantas-packaging-locale-') as directory:
            base = Path(directory); bundle = base/'bundle'; bundle.mkdir(); output = base/'output'
            info = {'source_dirty': False, 'platform': 'linux', 'architecture': 'x86_64',
                    'distribution': 'internal', 'version': '0.0.1', 'source_commit': 'a'*40}
            (bundle/'build-info.json').write_text(json.dumps(info))
            def synthetic_release(argv, **kwargs):
                archive = output/'efantas-0.0.1-linux-x86_64.tar.gz'
                with tarfile.open(archive, 'w:gz') as target:
                    for name, content in [('README_INSTALL.md', b'placeholder'), ('install.sh', b'placeholder')]:
                        entry = tarfile.TarInfo('efantas-0.0.1-linux-x86_64/'+name)
                        entry.size = len(content); target.addfile(entry, io.BytesIO(content))
                return subprocess.CompletedProcess(argv, 0)
            with patch.object(sys, 'argv', ['installer', '--bundle', str(bundle), '--output', str(output), '--internal']), \
                    patch.object(installer, 'source_identity', return_value={'source_commit': 'a'*40, 'source_dirty': False}), \
                    patch.object(installer.subprocess, 'run', side_effect=synthetic_release), \
                    patch.object(installer.platform, 'libc_ver', return_value=('glibc', '2.17')), \
                    patch.object(installer, 'launchers'), contextlib.redirect_stdout(io.StringIO()):
                installer.main()
            prefix = 'efantas-0.0.1-linux-x86_64/'
            with tarfile.open(output/'efantas-0.0.1-linux-x86_64.tar.gz') as source:
                entries = {name[len(prefix):]: source.extractfile(name).read() for name in source.getnames()}
            self.assertIn('installer_locale.py', entries)
            self.assertIn('installer-locales.json', entries)
            self.assertEqual(entries['installer_locale.py'], (PACKAGING/'installer_locale.py').read_bytes())
            self.assertEqual(entries['installer-locales.json'], locale.bundle_bytes())
            # English first (a release is read worldwide), then the Korean text byte for byte (2026-12-05)
            english = locale.text(installer.README_KEY, 'en', {'version': '0.0.1', 'glibc': '2.17'})
            self.assertTrue(english.startswith('# Efantas Desktop 0.0.1 installation management\n'), english[:200])
            for said in ('the `.run` installer asks for Korean or English', 'Unattended, it takes `--language ko|en`, or else the system language.',
                         '`bash install.sh` takes `--language ko|en` after the install mode',
                         "or in the app's language when you add one later from the app", 'Manage components with `bash manage.sh`'):
                self.assertIn(said, english)                            # the language paragraph and the manage.sh sentence the Korean half has too
            self.assertNotIn('## Quick start', english)
            self.assertEqual(entries['README_INSTALL.md'], (english.rstrip('\n') + '\n\n---\n\n' + _KO['README_INSTALL_TEMPLATE'].format(version='0.0.1', glibc='2.17')).encode())
            self.assertNotIn(b'English quick start', entries['README_INSTALL.md'])
            self.assertEqual(entries['install.sh'], _KO['INSTALL_SH'].encode())
            run = output/'EfantasDesktop-0.0.1-linux-x86_64.run'
            self.assertEqual(run.read_bytes().split(b'__EFANTAS_PAYLOAD__\n', 1)[0],
                installer.HEADER.replace('@VERSION@', '0.0.1').replace('@SHA@', __import__('hashlib').sha256((output/'efantas-0.0.1-linux-x86_64.tar.gz').read_bytes()).hexdigest()).replace('@GLIBC@', '2.17').encode().split(b'__EFANTAS_PAYLOAD__\n', 1)[0])


if __name__ == '__main__': unittest.main()
