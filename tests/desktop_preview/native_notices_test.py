"""Exact dependency notice evidence stays separate from publication approval."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / 'deploy/desktop_preview/packaging'


def load(name):
    spec = importlib.util.spec_from_file_location(name, PACKAGING / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notices = load('native_notices')
policy = load('qt_policy')
BINDING_NOTICES = PACKAGING / 'notices/PySide6-6.9.2'


class NativeNoticesTest(unittest.TestCase):
    def test_exact_official_binding_source_notices_match_hashes_and_version(self):
        inputs = notices.pyside_notice_inputs(BINDING_NOTICES, '6.9.2')
        self.assertGreaterEqual(len(inputs), 16)
        self.assertTrue(any(Path(source).name == 'LGPL-3.0-only.txt' for source, _ in inputs))
        self.assertTrue(any(Path(source).name == 'PSF-3.7.0-bufferprocs.txt' for source, _ in inputs))
        with self.assertRaisesRegex(ValueError, 'version'):
            notices.pyside_notice_inputs(BINDING_NOTICES, '6.9.1')

    def test_binding_source_notice_tamper_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / 'notices'
            shutil.copytree(BINDING_NOTICES, copy)
            (copy / 'LICENSES/LGPL-3.0-only.txt').write_text('incomplete')
            with self.assertRaisesRegex(ValueError, 'missing, changed'):
                notices.pyside_notice_inputs(copy, '6.9.2')

    def fixture_bundle(self, root):
        internal = root / '_internal'
        internal.mkdir()
        shutil.copytree(BINDING_NOTICES, internal / 'licenses/PySide6-source')
        binary = internal / 'synthetic.so'
        binary.write_bytes(b'\x7fELF synthetic native fixture')
        license = internal / 'licenses/system/common-licenses/LGPL-2.1'
        license.parent.mkdir(parents=True)
        license.write_text('synthetic complete license')
        copyright = internal / 'licenses/system/synthetic/copyright'
        copyright.parent.mkdir(); copyright.write_text('synthetic copyright notice')
        packages = [{'name': 'synthetic:amd64', 'version': '1.0-1', 'notice': 'licenses/system/synthetic/copyright',
                     'notice_sha256': notices._hash(copyright), 'source': 'synthetic-src', 'source_version': '1:1.0-1'}]
        offer = internal / notices.SYSTEM_SOURCE_OFFER
        offer.write_text(notices.system_source_offer_text(packages), encoding='utf-8')
        record = {'schema': 1, 'files': [{'path': 'synthetic.so', 'sha256': notices._hash(binary),
                  'notice': 'licenses/system/synthetic/copyright'}],
                  'system_packages': packages,
                  'system_source_offer': {'path': notices.SYSTEM_SOURCE_OFFER, 'sha256': notices._hash(offer)},
                  'common_licenses': [{'name': 'LGPL-2.1', 'sha256': notices._hash(license)}],
                  'binding_source_version': '6.9.2', 'unresolved': [], 'note': 'synthetic'}
        (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(record))
        return internal, record

    def test_frozen_dependency_inventory_rechecks_binary_notice_and_license_bytes(self):
        for target in ('synthetic.so', 'licenses/system/synthetic/copyright',
                       'licenses/system/common-licenses/LGPL-2.1',
                       'licenses/PySide6-source/LICENSES/LGPL-3.0-only.txt'):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                internal, _ = self.fixture_bundle(root)
                self.assertTrue(notices.inspect_notice_bundle(root)['integrity_passed'])
                (internal / target).write_bytes(b'changed')
                report = notices.inspect_notice_bundle(root)
                self.assertFalse(report['integrity_passed'])
                self.assertFalse(report['publication_ready'])

    def test_system_libraries_name_their_exact_source_packages_and_the_bundle_rechecks_the_offer(self):
        packages = [{'name': name, 'source': source, 'source_version': version} for name, source, version in (
            ('libmount1:amd64', 'util-linux', '2.37.2-4ubuntu3'), ('libblkid1:amd64', 'util-linux', '2.37.2-4ubuntu3'),
            ('libpulse0:amd64', 'pulseaudio', '1:15.99.1+dfsg1-1ubuntu2.2'))]
        text = notices.system_source_offer_text(packages)
        rows = [line.split() for line in text.splitlines() if line.startswith('  ') and line.split()[0] in ('util-linux', 'pulseaudio')]
        self.assertEqual(rows, [['pulseaudio', '1:15.99.1+dfsg1-1ubuntu2.2', 'libpulse0:amd64'],
                                ['util-linux', '2.37.2-4ubuntu3', 'libblkid1:amd64,', 'libmount1:amd64']])
        self.assertIn('https://launchpad.net/ubuntu/+source/<source package>/<version>', text)
        self.assertIn('published with\n  the Efantas Desktop release this build comes from', text)

        def rules(change):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                internal, record = self.fixture_bundle(root)
                change(internal, record)
                (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(record))
                return {finding['rule'] for finding in notices.inspect_notice_bundle(root)['findings']}
        self.assertEqual(rules(lambda internal, record: None), set())
        for change in (lambda internal, record: (internal / notices.SYSTEM_SOURCE_OFFER).unlink(),
                       lambda internal, record: (internal / notices.SYSTEM_SOURCE_OFFER).write_text('changed'),
                       lambda internal, record: record.pop('system_source_offer'),
                       lambda internal, record: record['system_packages'][0].pop('source'),
                       lambda internal, record: record['system_packages'][0].update(source_version='2.0-1')):
            self.assertIn('system_source_offer_changed_or_missing', rules(change))

    def test_glib_from_a_verified_folder_gets_its_source_row_and_every_system_library_needs_one(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'glib'
            folder.mkdir()
            (folder / 'copyright').write_text('synthetic GLib copyright')
            (folder / 'manifest.json').write_text(json.dumps({'schema': 1, 'package': {
                'origin': 'Ubuntu', 'name': 'libglib2.0-0t64', 'version': '2.80.0-6ubuntu3.1', 'sha256': '0' * 64}}))
            glib = notices._glib_package(folder)
            self.assertEqual((glib['name'], glib['version'], glib['source'], glib['source_version'], glib['notice'], glib['notice_sha256']),
                             ('libglib2.0-0t64', '2.80.0-6ubuntu3.1', 'glib2.0', '2.80.0-6ubuntu3.1', 'licenses/GLib/copyright',
                              notices._hash(folder / 'copyright')))
        text = notices.system_source_offer_text([glib])
        self.assertIn('licenses/GLib/provenance.json', text)
        self.assertIn("GLib's is licenses/GLib/copyright", text)
        self.assertIn(['glib2.0', '2.80.0-6ubuntu3.1', 'libglib2.0-0t64'], [line.split() for line in text.splitlines()])
        self.assertNotIn('GLib', notices.system_source_offer_text([dict(glib, origin='dpkg')]).split('Corresponding source')[0])
        shared = ('licenses/system/<package>/copyright', 'licenses/system/common-licenses', 'licenses/NATIVE_DEPENDENCIES.json')
        for variant, paths in (([glib], shared + ('licenses/GLib/provenance.json', 'licenses/GLib/copyright', 'licenses/GLib/common-licenses')),
                               ([dict(glib, origin='dpkg')], shared)):
            lines = notices.system_source_offer_text(variant).splitlines()
            for path in paths:                                                   # wrapping the intro never splits a path
                self.assertTrue(any(path in line for line in lines), (path, lines[:9]))

        def rules(change):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                internal, record = self.fixture_bundle(root)
                change(internal, record)
                (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(record))
                return {finding['rule'] for finding in notices.inspect_notice_bundle(root)['findings']}

        def glib_file(internal, record, offered):
            (internal / 'licenses/GLib').mkdir(parents=True)
            (internal / 'licenses/GLib/copyright').write_text('synthetic GLib copyright')
            library = internal / 'libglib-2.0.so.0'
            library.write_bytes(b'\x7fELF synthetic GLib')
            record['files'].append({'path': 'libglib-2.0.so.0', 'sha256': notices._hash(library), 'origin': 'verified-GLib-package',
                                    'package': 'libglib2.0-0t64', 'notice': 'licenses/GLib/copyright'})
            if offered:
                record['system_packages'].append(dict(glib, notice_sha256=notices._hash(internal / 'licenses/GLib/copyright')))
                offer = internal / notices.SYSTEM_SOURCE_OFFER
                offer.write_text(notices.system_source_offer_text(record['system_packages']), encoding='utf-8')
                record['system_source_offer']['sha256'] = notices._hash(offer)
        self.assertEqual(rules(lambda internal, record: glib_file(internal, record, True)), set())
        self.assertIn('system_library_without_source_offer', rules(lambda internal, record: glib_file(internal, record, False)))
        self.assertIn('system_library_without_source_offer',
                      rules(lambda internal, record: record['files'][0].update(origin='dpkg', package='other:amd64')))
        self.assertEqual(rules(lambda internal, record: record['files'][0].update(origin='dpkg', package='synthetic:amd64')), set())

    def test_package_reads_the_source_package_and_version_or_leaves_the_file_unresolved(self):
        from unittest import mock
        import subprocess
        owned = lambda path: ('libfoo1:amd64', '1:2.0-1build1')   # noqa: E731
        def run(stdout, returncode=0):
            return mock.patch.object(notices.subprocess, 'run', return_value=subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=''))
        with mock.patch.object(notices, '_dpkg_match', side_effect=owned), mock.patch.object(notices.Path, 'is_file', return_value=True):
            with run('foo\t1:2.0-1build1') as called:
                got = notices._package('/usr/lib/x86_64-linux-gnu/libfoo.so.1')
            self.assertEqual(got, ('libfoo1:amd64', '1:2.0-1build1', Path('/usr/share/doc/libfoo1/copyright'), 'foo', '1:2.0-1build1'))
            self.assertEqual(called.call_args.args[0], ['dpkg-query', '-W', '-f=${source:Package}\t${source:Version}', 'libfoo1:amd64'])
            for stdout, code in (('', 0), ('foo\t', 0), ('\t1.0', 0), ('foo', 0), ('foo\t1.0', 1)):
                with self.subTest(stdout=stdout, code=code), run(stdout, code):
                    self.assertIsNone(notices._package('/usr/lib/x86_64-linux-gnu/libfoo.so.1'))

    def test_inventory_does_not_approve_unreviewed_qt_or_unlisted_native_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            internal, record = self.fixture_bundle(root)
            record['unresolved'] = ['synthetic.so']
            (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(record))
            report = notices.inspect_notice_bundle(root)
            self.assertTrue(report['integrity_passed'])
            self.assertFalse(report['publication_ready'])
            (internal / 'unexpected.so').write_bytes(b'\x7fELF unlisted fixture')
            report = notices.inspect_notice_bundle(root)
            self.assertIn('native_file_not_in_inventory', {f['rule'] for f in report['findings']})

    def test_only_same_name_root_alias_to_an_exact_inventoried_file_is_allowed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            internal, record = self.fixture_bundle(root)
            nested = internal / 'package/synthetic.so'
            nested.parent.mkdir(); (internal / 'synthetic.so').rename(nested)
            record['files'][0]['path'] = 'package/synthetic.so'
            (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(record))
            (internal / 'synthetic.so').symlink_to('package/synthetic.so')
            report = notices.inspect_notice_bundle(root)
            self.assertTrue(report['integrity_passed'])
            self.assertEqual(report['collected_aliases'], [{'path': 'synthetic.so', 'target': 'package/synthetic.so'}])
            (internal / 'unknown.so').symlink_to('package/synthetic.so')
            self.assertFalse(notices.inspect_notice_bundle(root)['integrity_passed'])

    def test_qml_cleanup_preserves_widget_link_dependencies_and_screen_capture(self):
        entries = [(name, 'synthetic-source', 'BINARY') for name in (
            'PySide6/Qt/qml/QtCharts/plugin.so', 'PySide6/Qt/lib/libQt6Charts.so.6',
            'PySide6/Qt/lib/libQt6DataVisualization.so.6', 'PySide6/Qt/lib/libQt6Quick.so.6',
            'PySide6/Qt/lib/libQt6Qml.so.6', 'PySide6/Qt/lib/libQt6Multimedia.so.6',
            'PySide6/Qt/lib/libavcodec.so.61', 'PySide6/Qt/plugins/platforms/libqxcb.so')]
        kept = {entry[0] for entry in policy.trim_unused(entries)}
        self.assertEqual(len(kept), 5)
        self.assertTrue(all(any(term in path for path in kept)
                            for term in ('Quick', 'Qml', 'Multimedia', 'avcodec', 'qxcb')))
        self.assertEqual(len(entries), 8)

    def test_application_imports_do_not_use_excluded_python_bindings(self):
        imported = set()
        for path in (ROOT / 'deploy/desktop_preview').glob('*.py'):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module)
                elif isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
        self.assertFalse(imported & set(policy.EXCLUDED_BINDINGS))
        self.assertIn('PySide6.QtMultimedia', imported)
        self.assertIn('PySide6.QtWebEngineWidgets', imported)


if __name__ == '__main__':
    unittest.main()
