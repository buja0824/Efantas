"""Keep checked notice provenance without requiring an invented server venv."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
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
with patch.object(sys, 'path', [str(PACKAGING), *sys.path]):
    build = load('build_x', PACKAGING / 'build.py')


class PackageReferenceTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='efantas-notice-fixture-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / 'source'
        self.root.mkdir()
        self.document = {'schema': 1, 'environments': [
            {'label': 'server', 'requirement_files': ['deploy/requirements-pc.txt'],
             'packages': [{'name': 'synthetic-server', 'version': '1'}],
             'examined': 'reference', 'measured_at': '2026-10-16'},
            {'label': 'app', 'requirement_files': ['deploy/desktop_preview/packaging/requirements.txt'],
             'packages': [{'name': 'synthetic-app', 'version': '2'}]}], 'not_examined': []}
        self.checked = {'strict': True, 'blocked': 0, 'review_pending': 0, 'package_errors': 0,
                        'package_environments': ['server', 'app'],
                        'package_sources': {'server': 'reference', 'app': 'installed'},
                        'server_reference': {'measured_at': '2026-10-16', 'sha256': 'b' * 64}}

    def audit(self, document=None, checked=None):
        (self.root / 'THIRD_PARTY_PACKAGES.json').write_text(
            json.dumps(self.document if document is None else document), encoding='utf-8')
        return snapshot.package_audit(self.root, self.checked if checked is None else checked)

    def public_tree(self, *, checked=None):
        for name in ('README.md', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md', 'TERMS.md',
                     'RESPONSIBLE_USE.md', 'SECURITY.md', 'CONTRIBUTING.md',
                     'deploy/install_pc.sh', 'deploy/desktop_preview/launch.py'):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('Synthetic public input\n')
        self.audit(checked=checked)
        verifier = self.root / 'deploy/pc_tools/public_source.py'
        verifier.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'deploy/pc_tools/public_source.py', verifier)
        module = snapshot._public_source(self.root)
        paths = [path.relative_to(self.root).as_posix() for path in self.root.rglob('*') if path.is_file()]
        manifest = module.manifest(module.describe(self.root, paths), 'a' * 40,
                                   '2026-10-16T00:00:00Z', checked or self.checked)
        (self.root / 'PUBLIC_SOURCE.json').write_text(json.dumps(manifest), encoding='utf-8')

    def test_reference_and_actual_app_provenance_survive_public_snapshot(self):
        self.public_tree()
        output = self.root.parent / 'snapshot'
        result = snapshot.export_snapshot(self.root, output, 'a' * 40)
        audit = result['package_audit']
        self.assertEqual(audit['package_sources'], self.checked['package_sources'])
        self.assertEqual(audit['server_reference'], self.checked['server_reference'])
        snapshot.require_notice_environments(audit, server=True)
        self.assertEqual(snapshot.source_identity(output)['source_commit'], 'a' * 40)

    @unittest.skipUnless((ROOT / 'deploy/pc_tools/public_export.py').is_file()
                         and (ROOT / 'deploy/pc_tools/public_export.json').is_file(),
                         'Owner-only mapping check needs the development export policy')
    def test_export_mapping_excludes_an_existing_synthetic_server_reference(self):
        # Build a real source fixture first. The public snapshot fixture above
        # never contained this private input, so its absence proved no exclusion.
        owner = self.root.parent / 'owner-source'
        reference = 'deploy/pc_tools/notice_server_packages.json'
        marker = b'synthetic private reference input, not a package notice'
        inputs = {reference: marker, 'deploy/pc_tools/public_source.py': b'# synthetic verifier\n',
                  'docs/public/README.md': b'Synthetic mapped public documentation\n'}
        for name, content in inputs.items():
            path = owner / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        with patch.object(sys, 'path', [str(ROOT / 'deploy/pc_tools'), *sys.path]):
            exporter = load('owner_mapping_exporter', ROOT / 'deploy/pc_tools/public_export.py')
        policy = exporter.load_conf()
        paths = [path.relative_to(owner).as_posix() for path in owner.rglob('*') if path.is_file()]
        self.assertIn(reference, paths)
        included, excluded = exporter.select(policy, paths)
        self.assertIn(reference, {name for group in excluded.values() for name in group})
        self.assertNotIn(reference, included)
        # Exercise both permitted copy routes. A later map of the private input
        # under another name must fail the content assertion as well.
        mapping = [(name, name) for name in included]
        mapping.extend((name, target) for name, target in policy.get('map', {}).items() if name in paths)
        for name, target in mapping:
            path = self.root / target
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(owner / name, path)
        self.assertEqual((self.root / 'README.md').read_bytes(), inputs['docs/public/README.md'])
        self.assertTrue((self.root / 'deploy/pc_tools/public_source.py').is_file())
        self.assertFalse((self.root / reference).exists())
        self.assertFalse(any(marker in path.read_bytes() for path in self.root.rglob('*') if path.is_file()))
        self.assertEqual((owner / reference).read_bytes(), marker)

    def test_installed_server_is_distinct_and_cannot_have_reference_fields(self):
        document = copy.deepcopy(self.document)
        document['environments'][0].pop('examined')
        document['environments'][0].pop('measured_at')
        checked = copy.deepcopy(self.checked)
        checked['package_sources']['server'] = 'installed'
        checked.pop('server_reference')
        audit = self.audit(document, checked)
        self.assertEqual(audit['package_sources'], {'server': 'installed', 'app': 'installed'})
        self.assertNotIn('server_reference', audit)
        checked['server_reference'] = self.checked['server_reference']
        with self.assertRaises(ValueError):
            self.audit(document, checked)

    def test_old_public_inventory_retains_its_shape(self):
        document = copy.deepcopy(self.document)
        document['environments'][0].pop('examined')
        document['environments'][0].pop('measured_at')
        checked = {'package_environments': ['server', 'app']}
        self.assertEqual(self.audit(document, checked),
                         {'examined_environments': ['server', 'app'], 'app_environment_examined': True,
                          'unexamined_requirements': 0})

    def test_reference_without_new_checked_provenance_is_not_legacy(self):
        for remove in ('package_sources', 'server_reference'):
            checked = copy.deepcopy(self.checked)
            checked.pop(remove)
            with self.subTest(remove=remove), self.assertRaises(ValueError):
                self.audit(checked=checked)

    def test_missing_extra_unknown_or_inconsistent_source_labels_fail(self):
        for sources in (None, [], {}, {'server': 'reference'},
                        {'server': 'reference', 'app': 'installed', 'extra': 'installed'},
                        {'server': 'installed', 'app': 'installed'},
                        {'server': 'reference', 'app': 'reference'},
                        {'server': 'reference', 'app': 'cached'},
                        {'server': 'reference', 'app': False}):
            with self.subTest(sources=sources), self.assertRaises(ValueError):
                self.audit(checked=dict(self.checked, package_sources=sources))

    def test_unknown_or_non_server_inventory_reference_fails(self):
        for label, value in (('server', 'cached'), ('server', []), ('server', None),
                             ('app', 'reference'), ('app', False)):
            document = copy.deepcopy(self.document)
            next(item for item in document['environments'] if item['label'] == label)['examined'] = value
            with self.subTest(label=label, value=value), self.assertRaises(ValueError):
                self.audit(document)

    def test_reference_hash_is_a_lowercase_full_digest(self):
        for digest in ('', 'b' * 63, 'b' * 65, 'B' * 64, 'g' * 64, [], None, False):
            record = dict(self.checked['server_reference'], sha256=digest)
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                self.audit(checked=dict(self.checked, server_reference=record))

    def test_reference_date_is_real_and_matches_inventory(self):
        for value in ('2026-10-15', '2026-02-30', '2026-13-01', '2026-1-01',
                      '2026-10-16T00:00:00Z', 20261016, None):
            record = dict(self.checked['server_reference'], measured_at=value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.audit(checked=dict(self.checked, server_reference=record))
        document = copy.deepcopy(self.document)
        document['environments'][0].pop('measured_at')
        with self.assertRaises(ValueError):
            self.audit(document)

    def test_unrecognized_reference_fields_never_reach_build_metadata(self):
        for record in (None, [], {}, {'sha256': 'b' * 64},
                       dict(self.checked['server_reference'], local_path='/private/build-environment')):
            with self.subTest(record=record), self.assertRaises(ValueError):
                self.audit(checked=dict(self.checked, server_reference=record))

    def test_installed_inventory_cannot_claim_measurement(self):
        document = copy.deepcopy(self.document)
        document['environments'][1]['measured_at'] = '2026-10-16'
        with self.assertRaises(ValueError):
            self.audit(document)

    def test_inventory_bytes_remain_bound_to_public_manifest(self):
        self.public_tree()
        self.document['environments'][0]['packages'][0]['version'] = 'tampered'
        self.audit()
        output = self.root.parent / 'tampered-snapshot'
        with self.assertRaisesRegex(ValueError, 'differs from PUBLIC_SOURCE'):
            snapshot.export_snapshot(self.root, output, 'a' * 40)
        self.assertFalse(output.exists())

    def test_checked_provenance_mismatch_is_rejected_before_copy(self):
        self.public_tree()
        manifest_path = self.root / 'PUBLIC_SOURCE.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['checked']['package_sources']['server'] = 'installed'
        manifest_path.write_text(json.dumps(manifest))
        output = self.root.parent / 'bad-check-snapshot'
        with self.assertRaisesRegex(ValueError, 'provenance'):
            snapshot.export_snapshot(self.root, output, 'a' * 40)
        self.assertFalse(output.exists())

    def test_strict_export_package_errors_remain_fatal(self):
        for field in ('blocked', 'review_pending', 'package_errors'):
            checked = dict(self.checked, **{field: 1})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'strict, passed'):
                snapshot._checked_origin({'source_commit': 'a' * 40, 'checked': checked})

    def test_server_gate_points_to_committed_source_not_invented_venv(self):
        with self.assertRaisesRegex(ValueError, 'committed server package reference') as failure:
            snapshot.require_notice_environments({'examined_environments': ['app']}, server=True)
        self.assertNotIn('EFANTAS_VENV server environment', str(failure.exception))

    @unittest.skipUnless((ROOT / 'deploy/pc_tools/public_export.py').is_file()
                         and (ROOT / 'deploy/pc_tools/notice_server_packages.json').is_file()
                         and (ROOT / '.git').exists(),
                         'Owner-only exporter/reference check needs the original Git checkout')
    def test_real_exporter_reference_format_and_commit_digest_are_accepted(self):
        # Inspect only the committed notice input; never the user's actual venv.
        with patch.object(sys, 'path', [str(ROOT / 'deploy/pc_tools'), *sys.path]):
            exporter = load('owner_exporter', ROOT / 'deploy/pc_tools/public_export.py')
        reference_path = ROOT / 'deploy/pc_tools/notice_server_packages.json'
        commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True,
                                text=True, check=True).stdout.strip()
        original = subprocess.run(['git', 'show', commit + ':' + reference_path.relative_to(ROOT).as_posix()],
                                  cwd=ROOT, capture_output=True, check=True).stdout
        reference, why, digest = exporter.load_reference(ref=commit)
        self.assertIsNone(why)
        self.assertEqual(digest, hashlib.sha256(original).hexdigest())
        environment = {key: reference[key] for key in ('label', 'python', 'platform', 'machine', 'packages')}
        environment.update(requirement_files=list(reference['requirement_files']), examined='reference',
                           measured_at=reference['measured_at'])
        document = json.loads(exporter.packages_json({'environments': [environment], 'not_examined': []}))
        checked = {'package_environments': ['server'], 'package_sources': {'server': 'reference'},
                   'server_reference': {'sha256': digest, 'measured_at': reference['measured_at']}}
        self.assertEqual(self.audit(document, checked)['server_reference']['sha256'], digest)

    def test_build_info_retains_validated_reference_before_freezer_runs(self):
        audit = self.audit()
        output = self.root.parent / 'release'
        def fake_export(_repo, source, commit, **_kwargs):
            shutil.copytree(PACKAGING, source / 'deploy/desktop_preview/packaging')
            shutil.copyfile(ROOT / 'deploy/desktop_preview/launch.py', source / 'deploy/desktop_preview/launch.py')
            return {'files': [], 'source_tree_sha256': 'c' * 64, 'official': True,
                    'source_commit': commit, 'package_audit': audit}
        with patch.object(build, 'inputs', return_value=[]), \
                patch.object(build, 'source_identity', return_value={'source_commit': 'a' * 40, 'source_dirty': False}), \
                patch.object(build, 'build_dependencies', return_value={}), \
                patch.object(build, 'export_snapshot', side_effect=fake_export), \
                patch.object(build.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7)), \
                patch.object(build.sys, 'prefix', '/tmp/synthetic-freezer-env'), \
                patch.object(build.sys, 'base_prefix', '/tmp/synthetic-python'), \
                patch.object(build.sys, 'argv', ['build.py', '--public', '--require-server-notices', '--output', str(output)]):
            self.assertEqual(build.main(), 7)
        record = json.loads((output / 'build-info.json').read_text())
        self.assertEqual(record['package_audit']['package_sources'], self.checked['package_sources'])
        self.assertEqual(record['package_audit']['server_reference'], self.checked['server_reference'])
        self.assertTrue(record['server_notices_required'])
        self.assertNotIn('synthetic-freezer-env', json.dumps(record))


if __name__ == '__main__':
    unittest.main()
