"""Qt runtime files are approved only against the reviewed notice set for the exact Qt build."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest import mock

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
QT_NOTICES = PACKAGING / 'notices/Qt-6.9.2'
REVIEWED = json.loads((QT_NOTICES / 'provenance.json').read_text(encoding='utf-8'))
VERSIONS = {'qt': '6.9.2', 'webengine': '6.9.2', 'chromium': '130.0.6723.192',
            'chromium_security_patch': '139.0.7258.67', 'icu': '73.2'}
FFMPEG = (('avutil', 59), ('avcodec', 61), ('avformat', 61), ('swscale', 8), ('swresample', 5))


def ffmpeg_library(folder, name, major, *, license='LGPL version 2.1 or later',
                   configuration=REVIEWED['ffmpeg']['configuration'], version='7.1.1'):
    path = Path(folder) / ('lib%s.so.%d' % (name, major))
    path.write_bytes(b'\x7fELF\x00' + configuration.encode() + b'\x00lib' + name.encode() + b' license: '
                     + license.encode() + b'\x00' + (b'FFmpeg version ' + version.encode() + b'\x00' if version else b'')
                     + b'Update your FFmpeg version to the newest one\x00')
    return path


class QtRuntimeNoticesTest(unittest.TestCase):
    def test_committed_notice_set_matches_exact_versions_inventory_and_bytes(self):
        reviewed = notices.qt_notice_set(QT_NOTICES, '6.9.2', '6.9.2')
        self.assertEqual(reviewed['present'], {
            'icu-license': ['licenses/Qt/ICU-73.2/LICENSE'],
            'qt-third-party': ['licenses/Qt/qt-third-party/QT_THIRD_PARTY_NOTICES.txt'],
            'chromium-credits': ['licenses/Qt/chromium-credits/CHROMIUM_CREDITS.txt']})
        self.assertEqual(reviewed['pending'], {})
        # The notices name the components people look for, each as its own entry with a license text.
        qt = (QT_NOTICES / 'qt-third-party/QT_THIRD_PARTY_NOTICES.txt').read_text(encoding='utf-8')
        credits = (QT_NOTICES / 'chromium-credits/CHROMIUM_CREDITS.txt').read_text(encoding='utf-8')
        for text, names in ((qt, ('Freetype 2 (qtbase)', 'HarfBuzz-NG (qtbase)', 'LibJPEG-turbo (qtbase)', 'FFmpeg (qtmultimedia)')),
                            (credits, ('The Chromium Project', 'PDFium', 'V8 JavaScript Engine', 'BoringSSL', 'Skia',
                                       # shipped code whose metadata the trimmed tree leaves incomplete (no LICENSE file, or no homepage)
                                       'Little CMS', 'fft', 'In line A-law and u-law conversion routines',
                                       'The ITU G.722 codec, encode and decode part.', 'A simple base64 encoder and decoder'))):
            for name in names:
                self.assertRegex(text, r'\n=+\n\d+\. ' + re.escape(name) + r'\n')
        self.assertIn('Chromium 130.0.6723.192 with security patches from 139.0.7258.67', credits)
        self.assertIn('Copyright (c) 1998-2023 Marti Maria Saguer', credits)          # Little CMS: the MIT notice from its header
        self.assertIn('\nDirectories without an entry\n', credits)                     # what was left out is listed with the reason
        self.assertNotIn('(The source archive has no text for', qt)                     # every SPDX id has its text (FFmpeg's own LICENSE.<id>.txt)
        self.assertNotRegex(qt, r'\\l\s*\{')                                            # no raw qdoc link markup
        self.assertNotIn('\ufffd', qt + credits)
        files = reviewed['files']
        self.assertEqual(len(files), 114)
        self.assertFalse([path for path in files if policy.gpl_only_component(path) or 'VirtualKeyboard' in path
                          or 'virtualkeyboard' in path])
        self.assertIn('PySide6/Qt/plugins/platforminputcontexts/libibusplatforminputcontextplugin.so', files)
        self.assertIn('PySide6/Qt/plugins/platforminputcontexts/libcomposeplatforminputcontextplugin.so', files)
        self.assertEqual({item['component'] for item in files.values()}, {'binding', 'qt', 'webengine', 'ffmpeg', 'icu'})
        with self.assertRaisesRegex(ValueError, 'versions'):
            notices.qt_notice_set(QT_NOTICES, '6.9.3', '6.9.2')

    def test_changed_or_widened_notice_set_is_refused(self):
        def tampered(change):
            with tempfile.TemporaryDirectory() as temp:
                copy = Path(temp) / 'Qt-6.9.2'
                shutil.copytree(QT_NOTICES, copy)
                record = json.loads((copy / 'provenance.json').read_text(encoding='utf-8'))
                change(copy, record)
                (copy / 'provenance.json').write_text(json.dumps(record), encoding='utf-8')
                notices.qt_notice_set(copy, '6.9.2', '6.9.2')
        with self.assertRaisesRegex(ValueError, 'missing, changed'):
            tampered(lambda copy, record: (copy / 'ICU-73.2/LICENSE').write_text('incomplete'))
        with self.assertRaisesRegex(ValueError, 'unknown, repeated'):
            tampered(lambda copy, record: record['notices'].append({'id': 'anything', 'files': record['notices'][0]['files']}))
        with self.assertRaisesRegex(ValueError, 'inventory'):
            tampered(lambda copy, record: record['files'].update({'PySide6/Qt/lib/libavutil.so.59': {
                'sha256': '0' * 64, 'component': 'qt'}}))
        with self.assertRaisesRegex(ValueError, 'inventory'):
            tampered(lambda copy, record: record['files'].update({
                'PySide6/Qt/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.so': {'sha256': '0' * 64, 'component': 'qt'}}))
        with self.assertRaisesRegex(ValueError, 'missing, changed'):
            tampered(lambda copy, record: (copy / 'chromium-credits/CHROMIUM_CREDITS.txt').write_text('incomplete'))
        with self.assertRaisesRegex(ValueError, 'pending'):
            tampered(lambda copy, record: record.setdefault('pending', {}).update({'icu-license': 'also pending'}))

    def test_gpl_only_qt_parts_leave_the_bundle_and_input_method_plugins_stay(self):
        plugins = 'PySide6/Qt/plugins/platforminputcontexts/'
        entries = [(plugins + 'libqtvirtualkeyboardplugin.so', 'source', 'BINARY'),
                   ('PySide6/Qt/lib/libQt6VirtualKeyboard.so.6', 'source', 'BINARY'),
                   ('PySide6/Qt/lib/libQt6VirtualKeyboardQml.so.6', 'source', 'BINARY'),
                   ('libQt6VirtualKeyboard.so.6', 'PySide6/Qt/lib/libQt6VirtualKeyboard.so.6', 'SYMLINK'),
                   (plugins + 'libibusplatforminputcontextplugin.so', 'source', 'BINARY'),
                   (plugins + 'libcomposeplatforminputcontextplugin.so', 'source', 'BINARY'),
                   ('PySide6/Qt/lib/libQt6WaylandClient.so.6', 'source', 'BINARY'),
                   ('PySide6/Qt/lib/libQt6WaylandCompositor.so.6', 'source', 'BINARY'),
                   ('PySide6/Qt/lib/libQt6Quick3D.so.6', 'source', 'BINARY'),
                   ('PySide6/Qt/lib/libQt6Quick.so.6', 'source', 'BINARY')]
        kept = [entry[0] for entry in policy.trim_unused(entries)]
        self.assertEqual(kept, [plugins + 'libibusplatforminputcontextplugin.so',
                                plugins + 'libcomposeplatforminputcontextplugin.so',
                                'PySide6/Qt/lib/libQt6WaylandClient.so.6', 'PySide6/Qt/lib/libQt6Quick.so.6'])

    def test_ffmpeg_build_reads_exact_embedded_lgpl_strings_and_refuses_others(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = [ffmpeg_library(temp, name, major) for name, major in FFMPEG]
            build = notices.ffmpeg_build(paths)
            self.assertEqual({key: build[key] for key in ('version', 'license', 'configuration')}, REVIEWED['ffmpeg'])
            self.assertEqual(set(build['libraries']), {path.name for path in paths})
            # A library may omit its version string; the others still agree.
            ffmpeg_library(temp, 'swscale', 8, version=None)
            self.assertEqual(notices.ffmpeg_build(paths)['version'], '7.1.1')
        for change, every, message in (({'license': 'GPL version 2 or later'}, True, 'not an LGPL'),
                                       ({'license': 'nonfree and unredistributable'}, False, 'not an LGPL'),
                                       ({'configuration': REVIEWED['ffmpeg']['configuration'] + ' --enable-gpl'}, True, 'not an LGPL'),
                                       ({'configuration': '--enable-nonfree --prefix=/other'}, True, 'not an LGPL'),
                                       ({'configuration': '--prefix=/other'}, False, 'agree'),
                                       ({'version': '7.1.2'}, False, 'agree')):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                paths = [ffmpeg_library(temp, name, major, **(change if every else {})) for name, major in FFMPEG[:-1]]
                paths.append(ffmpeg_library(temp, *FFMPEG[-1], **change))
                with self.assertRaisesRegex(ValueError, message):
                    notices.ffmpeg_build(paths)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, 'numbered release'):
                notices.ffmpeg_build([ffmpeg_library(temp, 'avutil', 59, version='n7.1.1-3-gabcdef')])
            unnamed = Path(temp) / 'libavutil.so.59'
            unnamed.write_bytes(b'\x7fELF\x00FFmpeg version 7.1.1\x00')
            with self.assertRaisesRegex(ValueError, 'exactly one license'):
                notices.ffmpeg_build([unnamed])
            with self.assertRaisesRegex(ValueError, 'Unexpected'):
                notices.ffmpeg_build([ffmpeg_library(temp, 'x264', 164)])
            with self.assertRaisesRegex(ValueError, 'No FFmpeg'):
                notices.ffmpeg_build([])

    def runtime(self, temp, *, versions=VERSIONS, configuration=REVIEWED['ffmpeg']['configuration'], lgpl=True):
        folder = Path(temp) / 'lib'
        folder.mkdir()
        binaries = [('PySide6/Qt/lib/' + path.name, str(path), 'BINARY')
                    for path in (ffmpeg_library(folder, name, major, configuration=configuration) for name, major in FFMPEG)]
        icu = folder / 'libicuuc.so.73'
        icu.write_bytes(b'\x7fELF synthetic ICU')
        binaries.append(('PySide6/Qt/lib/libicuuc.so.73', str(icu), 'BINARY'))
        license = Path(temp) / 'LGPL-2.1'
        license.write_text('synthetic LGPL-2.1 text')
        common = ({'name': 'LGPL-2.1', 'sha256': notices._hash(license)}, (str(license), 'licenses/system/common-licenses'))
        with mock.patch.object(notices, 'runtime_versions', return_value=dict(versions)) as probe, \
                mock.patch.object(notices, '_common_license', return_value=common if lgpl else None):
            result = notices.qt_runtime_notices(binaries, Path(temp) / 'staging', qt_version='6.9.2', binding_version='6.9.2',
                                                binding_notices=BINDING_NOTICES, qt_notices=PACKAGING / 'notices')
        self.assertEqual(probe.call_args.args, (icu.resolve(),))
        return result

    def test_reviewed_set_and_verified_builds_give_every_notice(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = self.runtime(temp)
            self.assertEqual(runtime['available'], {'pyside-source', 'qt-licenses', 'icu-license', 'ffmpeg-notice',
                                                    'lgpl-2.1', 'source-offer', 'qt-third-party', 'chromium-credits'})
            self.assertEqual(runtime['missing'], {})
            generated = {entry['path']: entry['sha256'] for entry in runtime['summary']['generated']}
            self.assertEqual(set(generated), {notices.SOURCE_OFFER, notices.FFMPEG_NOTICE})
            staged = {destination + '/' + Path(source).name: source for source, destination in runtime['data']}
            for path, digest in generated.items():
                self.assertEqual(notices._hash(staged[path]), digest)
            offer = Path(staged[notices.SOURCE_OFFER]).read_text(encoding='utf-8')
            self.assertRegex(offer, r'\n  Qt +6\.9\.2\n')
            self.assertRegex(offer, r'\n  ICU +73\.2\n')
            for text in ('Chromium 130.0.6723.192', 'Chromium 139.0.7258.67',
                         'qt-everywhere-src-6.9.2.tar.xz', 'pyside-setup-everywhere-src-6.9.2.tar.xz',
                         'https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz', REVIEWED['ffmpeg']['configuration'],
                         'release-73-2/icu4c-73_2-src.tgz', 'licenses/Qt/ICU-73.2/LICENSE', 'You may replace',
                         'interface-compatible', 'LGPL-3.0-only.txt', 'GPL-3.0-only.txt',
                         'https://download.qt.io/archive/qt/6.9/6.9.2/single/qt-everywhere-src-6.9.2.tar.xz',
                         'licenses/Qt/qt-third-party/QT_THIRD_PARTY_NOTICES.txt',
                         'licenses/Qt/chromium-credits/CHROMIUM_CREDITS.txt', 'published with the Efantas Desktop release'):
                self.assertIn(text, offer)
            self.assertNotIn('official_releases/qt/', offer)     # older Qt versions leave official_releases
            self.assertNotIn('not part of this build', offer)
            self.assertIn('licenses/Qt/ICU-73.2', {destination for _, destination in runtime['data']})
            ffmpeg = Path(staged[notices.FFMPEG_NOTICE]).read_text(encoding='utf-8')
            self.assertIn('under the LGPLv2.1', ffmpeg)
            self.assertIn('libavcodec.so.61     LGPL version 2.1 or later', ffmpeg)

    def test_version_or_build_drift_withdraws_only_the_affected_notices(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = self.runtime(temp, versions=dict(VERSIONS, icu='73.1'))
            self.assertNotIn('icu-license', runtime['available'])
            self.assertIn('73.1 (reviewed 73.2)', runtime['missing']['icu-license'])
            self.assertIn('ffmpeg-notice', runtime['available'])
            staged = {destination + '/' + Path(source).name: source for source, destination in runtime['data']}
            offer = Path(staged[notices.SOURCE_OFFER]).read_text(encoding='utf-8')
            self.assertIn('icu-license: withheld, the bundled version differs from the reviewed notice set', offer)
            self.assertNotIn('not part of this build', offer)          # the ICU license is withheld, not absent
        with tempfile.TemporaryDirectory() as temp:
            runtime = self.runtime(temp, configuration=REVIEWED['ffmpeg']['configuration'] + ' --enable-libdav1d')
            self.assertFalse({'ffmpeg-notice', 'source-offer'} & runtime['available'])
            self.assertIn('differs from the reviewed', runtime['missing']['ffmpeg-notice'])
            self.assertEqual(runtime['summary']['generated'], [])
        with tempfile.TemporaryDirectory() as temp:
            runtime = self.runtime(temp, lgpl=False)
            self.assertNotIn('lgpl-2.1', runtime['available'])
        with tempfile.TemporaryDirectory() as temp:
            runtime = self.runtime(temp, versions=dict(VERSIONS, chromium_security_patch='140.0.7339.80'))
            self.assertNotIn('chromium-credits', runtime['available'])
            self.assertIn('chromium_security_patch 140.0.7339.80 (reviewed 139.0.7258.67)', runtime['missing']['chromium-credits'])
            self.assertIn('qt-third-party', runtime['available'])

    def test_wheel_files_resolve_only_with_reviewed_bytes_and_every_needed_notice(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = self.runtime(temp)
        files = runtime['files']
        for path, item in files.items():
            with self.subTest(path=path):
                entry = notices.qt_runtime_entry(path, item['sha256'], True, runtime)
                self.assertEqual(entry['notice_state'], 'reviewed-qt-runtime')
                self.assertEqual(entry['notice'], notices.SOURCE_OFFER)
                self.assertNotIn('unresolved', entry)
        # Without Qt's third-party notices and the Chromium credits, the Qt and WebEngine files stay unresolved.
        partial = dict(runtime, available=runtime['available'] - {'qt-third-party', 'chromium-credits'})
        for path, item in files.items():
            with self.subTest(path=path, partial=True):
                entry = notices.qt_runtime_entry(path, item['sha256'], True, partial)
                if item['component'] in ('binding', 'ffmpeg', 'icu'):
                    self.assertNotIn('unresolved', entry)
                else:
                    self.assertIn('qt-third-party', entry['unresolved'])
                    self.assertEqual('chromium-credits' in entry['unresolved'], item['component'] == 'webengine')
        avutil = 'PySide6/Qt/lib/libavutil.so.59'
        cases = ((avutil, '0' * 64, True, 'Not in the reviewed'),
                 (avutil, files[avutil]['sha256'], False, 'package record'),
                 ('PySide6/Qt/plugins/generic/libnew.so', '1' * 64, True, 'Not in the reviewed'),
                 ('PySide6/Qt/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.so', '2' * 64, True, 'GPL-only'))
        for path, digest, matches, message in cases:
            with self.subTest(path=path, matches=matches):
                self.assertIn(message, notices.qt_runtime_entry(path, digest, matches, runtime)['unresolved'])

    def test_missing_or_mismatched_notice_set_keeps_every_qt_file_unresolved(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(notices, 'runtime_versions', return_value=dict(VERSIONS)), \
                mock.patch.object(notices, '_common_license', return_value=None):
            runtime = notices.qt_runtime_notices([], Path(temp), qt_version='6.9.3', binding_version='6.9.2',
                                                 binding_notices=BINDING_NOTICES, qt_notices=PACKAGING / 'notices')
        self.assertEqual(runtime['files'], {})
        self.assertIsNone(runtime['summary']['notice_set'])
        self.assertIn('No verified reviewed notice set for Qt 6.9.3', runtime['missing']['icu-license'])
        self.assertIn('Not in the reviewed', notices.qt_runtime_entry(
            'PySide6/Qt/lib/libQt6Core.so.6', REVIEWED['files']['PySide6/Qt/lib/libQt6Core.so.6']['sha256'], True, runtime)['unresolved'])

    def frozen(self, root):
        """A frozen tree with one approved FFmpeg file, its reviewed set and its generated notices."""
        internal = root / '_internal'
        shutil.copytree(BINDING_NOTICES, internal / 'licenses/PySide6-source')
        shutil.copytree(QT_NOTICES, internal / 'licenses/Qt')
        library = internal / 'PySide6/Qt/lib/libavutil.so.59'
        library.parent.mkdir(parents=True)
        library.write_bytes(b'\x7fELF synthetic FFmpeg fixture')
        digest = notices._hash(library)
        record = json.loads((internal / 'licenses/Qt/provenance.json').read_text(encoding='utf-8'))
        record['files'] = {'PySide6/Qt/lib/libavutil.so.59': {'sha256': digest, 'component': 'ffmpeg'}}
        (internal / 'licenses/Qt/provenance.json').write_text(json.dumps(record), encoding='utf-8')
        generated = []
        for path in (notices.SOURCE_OFFER, notices.FFMPEG_NOTICE):
            (internal / path).write_text('synthetic ' + path)
            generated.append({'path': path, 'sha256': notices._hash(internal / path)})
        license = internal / 'licenses/system/common-licenses/LGPL-2.1'
        license.parent.mkdir(parents=True)
        license.write_text('synthetic LGPL-2.1 text')
        native = {'schema': 1, 'files': [{'path': 'PySide6/Qt/lib/libavutil.so.59', 'sha256': digest,
                                          'notice': notices.SOURCE_OFFER, 'notice_state': 'reviewed-qt-runtime'}],
                  'system_packages': [], 'common_licenses': [{'name': 'LGPL-2.1', 'sha256': notices._hash(license)}],
                  'binding_source_version': '6.9.2', 'qt_version': '6.9.2', 'unresolved': [], 'note': 'synthetic',
                  'qt_runtime': {'notice_set': 'licenses/Qt/provenance.json', 'generated': generated,
                                 'available': ['pyside-source', 'qt-licenses', 'icu-license', 'ffmpeg-notice',
                                               'lgpl-2.1', 'source-offer']}}
        (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(native))
        return internal, native

    def test_frozen_tree_rechecks_reviewed_set_generated_notices_and_each_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            internal, _ = self.frozen(Path(temp))
            report = notices.inspect_notice_bundle(Path(temp))
            self.assertEqual(report['findings'], [])
            self.assertTrue(report['publication_ready'])

        def rules(change):
            with tempfile.TemporaryDirectory() as temp:
                internal, native = self.frozen(Path(temp))
                change(internal, native)
                (internal / 'licenses/NATIVE_DEPENDENCIES.json').write_text(json.dumps(native))
                report = notices.inspect_notice_bundle(Path(temp))
                self.assertFalse(report['publication_ready'])
                return {finding['rule'] for finding in report['findings']}

        self.assertIn('qt_runtime_notice_changed_or_missing',
                      rules(lambda internal, native: (internal / notices.SOURCE_OFFER).write_text('changed')))
        self.assertIn('qt_notice_set_changed_or_missing',
                      rules(lambda internal, native: (internal / 'licenses/Qt/ICU-73.2/LICENSE').write_text('changed')))
        self.assertIn('qt_runtime_approval_unsupported',
                      rules(lambda internal, native: native['qt_runtime']['available'].remove('lgpl-2.1')))
        def unreviewed_credits(internal, native):
            path = internal / 'licenses/Qt/provenance.json'
            record = json.loads(path.read_text(encoding='utf-8'))
            record['notices'] = [notice for notice in record['notices'] if notice['id'] != 'chromium-credits']
            record['pending'] = {'chromium-credits': 'synthetic: not reviewed'}
            path.write_text(json.dumps(record), encoding='utf-8')
            native['qt_runtime']['available'].append('chromium-credits')
        self.assertIn('qt_runtime_notice_claim_unsupported', rules(unreviewed_credits))
        self.assertIn('qt_notice_set_changed_or_missing',
                      rules(lambda internal, native: (internal / 'licenses/Qt/chromium-credits/CHROMIUM_CREDITS.txt').write_text('changed')))
        self.assertIn('qt_runtime_approval_unsupported', rules(lambda internal, native: native.pop('qt_runtime')))
        self.assertIn('qt_runtime_approval_unsupported',
                      rules(lambda internal, native: native['files'][0].update(path='PySide6/Qt/lib/libavcodec.so.61')
                            or (internal / 'PySide6/Qt/lib/libavutil.so.59').rename(internal / 'PySide6/Qt/lib/libavcodec.so.61')))


if __name__ == '__main__':
    unittest.main()
