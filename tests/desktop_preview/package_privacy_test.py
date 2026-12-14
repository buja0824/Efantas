"""Reject local environment files in synthetic source and installer payloads."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / 'deploy/desktop_preview/packaging'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


snapshot = load('public_snapshot_x', PACKAGING / 'public_snapshot.py')
installer = load('installer_x', PACKAGING / 'installer.py')

# Contents are harmless: the filename boundary must work without finding a key.
ENVIRONMENT_PATHS = (
    '.env', '.env.local', '.env.production', 'secrets.env',
    'deploy/service/.env.local', 'deploy/service/secrets.env',
    '.ENV', '.ENV.LOCAL', 'SECRETS.ENV',
    'deploy/service/.env.example', '.ENV.EXAMPLE',
    '.env.example.local', 'deploy/service.env/settings.json',
    r'deploy\service\.env.local',
)


class PackagePrivacyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='efantas-package-privacy-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def public_tree(self, folder):
        for name in ('README.md', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md',
                     'TERMS.md', 'RESPONSIBLE_USE.md', 'SECURITY.md', 'CONTRIBUTING.md',
                     'deploy/install_pc.sh', 'deploy/desktop_preview/launch.py'):
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('Synthetic public fixture\n', encoding='utf-8')
        (folder / 'THIRD_PARTY_PACKAGES.json').write_text(json.dumps(
            {'schema': 1, 'environments': [], 'not_examined': []}), encoding='utf-8')

    def test_source_snapshot_rejects_local_environment_paths_without_removing_them(self):
        for index, name in enumerate(ENVIRONMENT_PATHS):
            with self.subTest(name=name):
                folder = self.root / str(index)
                self.public_tree(folder)
                private = folder / name
                private.parent.mkdir(parents=True, exist_ok=True)
                private.write_text('SYNTHETIC_SETTING=fixture\n', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Private source boundary'):
                    snapshot.snapshot_manifest(folder)
                self.assertTrue(private.is_file(), 'Reject the tree instead of silently omitting files')

    def test_source_snapshot_keeps_only_the_explicit_root_template(self):
        self.public_tree(self.root)
        template = self.root / '.env.example'
        template.write_text('SYNTHETIC_SETTING=example\n', encoding='utf-8')
        result = snapshot.snapshot_manifest(self.root)
        self.assertIn('.env.example', {entry['path'] for entry in result['files']})
        template.unlink()
        template.mkdir()
        with self.assertRaisesRegex(ValueError, 'Private source boundary'):
            snapshot.snapshot_manifest(self.root)

    def test_verified_source_still_rejects_manifested_local_environment_files(self):
        source = self.root / 'source'
        self.public_tree(source)
        private = source / '.env.local'
        private.write_text('SYNTHETIC_SETTING=fixture\n', encoding='utf-8')
        verifier = source / 'deploy/pc_tools/public_source.py'
        verifier.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / 'deploy/pc_tools/public_source.py', verifier)
        module = snapshot._public_source(source)
        paths = [path.relative_to(source).as_posix() for path in source.rglob('*') if path.is_file()]
        checked = {'strict': True, 'blocked': 0, 'review_pending': 0, 'package_errors': 0,
                   'package_environments': []}
        record = module.manifest(module.describe(source, paths), 'a' * 40,
                                 '2026-10-17T00:00:00Z', checked)
        (source / 'PUBLIC_SOURCE.json').write_text(json.dumps(record), encoding='utf-8')
        self.assertTrue(module.verify(source, exact=True)['ok'])
        with self.assertRaisesRegex(ValueError, 'Private source boundary'):
            snapshot.export_snapshot(source, self.root / 'rejected-snapshot', 'a' * 40)
        self.assertTrue(private.is_file())

    def package(self, name, members):
        folder = self.root / name
        bundle = folder / 'bundle'
        bundle.mkdir(parents=True)
        (bundle / 'build-info.json').write_text(json.dumps({
            'source_dirty': False, 'platform': 'linux', 'architecture': 'x86_64',
            'distribution': 'internal', 'version': '0.0.1', 'source_commit': 'a' * 40}), encoding='utf-8')
        output = folder / 'output'

        def release(command, **kwargs):
            self.assertIn('make_release.sh', command[1])
            archive = output / 'efantas-0.0.1-linux-x86_64.tar.gz'
            with tarfile.open(archive, 'w:gz') as target:
                for member_name, content in members:
                    member = tarfile.TarInfo('efantas-0.0.1-linux-x86_64/' + member_name)
                    member.size = len(content)
                    target.addfile(member, io.BytesIO(content))

        with patch.object(installer, 'source_identity', return_value={
                    'source_commit': 'a' * 40, 'source_dirty': False}), \
                patch.object(installer.subprocess, 'run', side_effect=release), \
                patch.object(installer.platform, 'libc_ver', return_value=('glibc', '2.17')), \
                patch.object(installer, 'launchers'), \
                patch.object(sys, 'argv', ['installer.py', '--internal', '--bundle', str(bundle),
                                          '--output', str(output)]), \
                contextlib.redirect_stdout(io.StringIO()):
            installer.main()
        return output

    def test_installer_rejects_real_archive_members_with_local_environment_paths(self):
        for index, name in enumerate(ENVIRONMENT_PATHS):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, 'credentials'):
                    self.package('private-' + str(index), [('Project_Efantas/' + name, b'synthetic fixture')])
                self.assertFalse(list((self.root / ('private-' + str(index))).rglob('*.run')))

    def test_installer_keeps_exact_source_root_template_and_public_files(self):
        members = [('Project_Efantas/.env.example', b'SYNTHETIC_SETTING=example\n'),
                   ('Project_Efantas/deploy/requirements-pc.txt', b'# synthetic public input\n'),
                   ('app/EfantasDesktop/_internal/example.environment.txt', b'synthetic public input')]
        output = self.package('allowed', members)
        self.assertTrue((output / 'EfantasDesktop-0.0.1-linux-x86_64.run').is_file())
        with tarfile.open(output / 'efantas-0.0.1-linux-x86_64.tar.gz') as archive:
            for name, content in members:
                member = archive.extractfile('efantas-0.0.1-linux-x86_64/' + name)
                self.assertEqual(member.read(), content)

    def test_installer_does_not_allow_template_names_in_app_or_package_root(self):
        for index, name in enumerate(('.env.example', 'app/EfantasDesktop/.env.example')):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'credentials'):
                self.package('wrong-template-' + str(index), [(name, b'synthetic fixture')])

    def test_installer_template_exception_requires_a_regular_file(self):
        package = 'efantas-0.0.1-linux-x86_64'
        for index, kind in enumerate((tarfile.DIRTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE)):
            archive = self.root / ('template-type-' + str(index) + '.tar.gz')
            with tarfile.open(archive, 'w:gz') as target:
                member = tarfile.TarInfo(package + '/Project_Efantas/.env.example')
                member.type = kind
                member.linkname = 'README.md' if kind != tarfile.DIRTYPE else ''
                target.addfile(member)
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'credentials'):
                installer.audit_release_archive(archive, package)

    def test_installer_keeps_the_device_deployment_boundary(self):
        with self.assertRaisesRegex(ValueError, 'device-specific deployments'):
            self.package('deployment', [('Project_Efantas/deploy/pc_tools/registry/deployments/device.json', b'{}')])


if __name__ == '__main__':
    unittest.main()
