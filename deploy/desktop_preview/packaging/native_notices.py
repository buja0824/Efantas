"""Record the exact bundled native files and carry verifiable package notices.

Notice presence is evidence, not an automatic license compatibility decision.
Files of the PySide6/shiboken6 wheels (Qt, Qt WebEngine with Chromium, FFmpeg, ICU
and the bindings) are approved only against the reviewed notice set for the exact
Qt version (packaging/notices/Qt-<version>): the file must be in its reviewed
inventory with the same bytes, and every notice its kind needs must be present and
verified. Anything else stays an explicit publication blocker.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.metadata
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import textwrap

try:
    from qt_policy import gpl_only_component
except ImportError:  # loaded by file path (tests) instead of from the packaging folder
    import importlib.util as _import_util
    _policy_spec = _import_util.spec_from_file_location('efantas_qt_policy', Path(__file__).with_name('qt_policy.py'))
    _policy = _import_util.module_from_spec(_policy_spec)
    _policy_spec.loader.exec_module(_policy)
    gpl_only_component = _policy.gpl_only_component


QT_PACKAGES = ('pyside6', 'pyside6-essentials', 'pyside6-addons', 'shiboken6')
QT_NOTICE_FOLDER = 'licenses/Qt'
SOURCE_OFFER = QT_NOTICE_FOLDER + '/SOURCE_OFFER.txt'
FFMPEG_NOTICE = QT_NOTICE_FOLDER + '/FFmpeg-NOTICE.txt'
SYSTEM_SOURCE_OFFER = 'licenses/system/SOURCE_OFFER.txt'
GLIB_NOTICE = 'licenses/GLib/copyright'
GLIB_SOURCE = 'glib2.0'   # Ubuntu builds both accepted GLib binary packages (system_libraries.GLIB_PACKAGES) from this source package, same version
QT_LICENSE_TEXTS = ('LGPL-3.0-only.txt', 'GPL-3.0-only.txt', 'GPL-2.0-only.txt')
FFMPEG_LICENSE = 'LGPL version 2.1 or later'
FFMPEG_LIBRARIES = ('avutil', 'avcodec', 'avformat', 'avdevice', 'avfilter', 'swscale', 'swresample', 'postproc')
# Notices that come only from a reviewed, committed notice set (never from the build machine).
COMMITTED_NOTICES = ('icu-license', 'qt-third-party', 'chromium-credits')
# What each kind of wheel file needs before it may be published.
QT_REQUIREMENTS = {
    'binding': ('pyside-source', 'qt-licenses', 'source-offer'),
    'ffmpeg': ('ffmpeg-notice', 'lgpl-2.1', 'source-offer'),
    'icu': ('icu-license', 'source-offer'),
    'qt': ('qt-licenses', 'qt-third-party', 'source-offer'),
    'webengine': ('qt-licenses', 'qt-third-party', 'chromium-credits', 'source-offer'),
}


def _hash(path, algorithm='sha256'):
    digest = hashlib.new(algorithm)
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def pyside_notice_inputs(folder, version):
    """Require exact source version and byte hashes; never infer notices from metadata."""
    folder = Path(folder)
    provenance = folder / 'provenance.json'
    record = json.loads(provenance.read_text(encoding='utf-8'))
    if record.get('schema') != 1 or record.get('version') != version:
        raise ValueError('PySide source notices do not match the installed binding version')
    if (not record.get('source_url', '').startswith('https://download.qt.io/')
            or not re.fullmatch(r'[0-9a-f]{64}', record.get('source_sha256', ''))):
        raise ValueError('PySide source notices need official archive provenance')
    result = [(str(provenance), 'licenses/PySide6-source')]
    for entry in record.get('files', []):
        relative = Path(entry['path'])
        source = folder / relative
        if (relative.is_absolute() or '..' in relative.parts or source.is_symlink()
                or not source.resolve().is_relative_to(folder.resolve())
                or not source.is_file() or _hash(source) != entry.get('sha256')):
            raise ValueError('PySide source notice is missing, changed, or outside its folder')
        result.append((str(source), str(Path('licenses/PySide6-source') / relative.parent)))
    if len(result) < 10:
        raise ValueError('PySide source notices are incomplete')
    return result


def qt_component(destination):
    """The kind of a bundled PySide6/shiboken6 wheel file, which decides the notices it needs."""
    path = PurePosixPath(str(destination).replace('\\', '/'))
    parts, name = path.parts, path.name
    if len(parts) == 2 and parts[0] in ('PySide6', 'shiboken6'):
        return 'binding'
    if parts[:2] != ('PySide6', 'Qt'):
        return None
    if parts[2:3] == ('lib',) and re.match(r'lib(?:%s)\.so' % '|'.join(FFMPEG_LIBRARIES), name):
        return 'ffmpeg'
    if parts[2:3] == ('lib',) and name.startswith('libicu'):
        return 'icu'
    # Qt PDF is PDFium from Qt WebEngine's Chromium tree.
    if name.startswith(('libQt6WebEngine', 'libQt6Pdf', 'QtWebEngineProcess')) or name == 'libqpdf.so':
        return 'webengine'
    return 'qt'


def qt_notice_set(folder, qt_version, binding_version):
    """Verify a reviewed Qt runtime notice set: exact versions, file inventory and notice bytes."""
    folder = Path(folder)
    record = json.loads((folder / 'provenance.json').read_text(encoding='utf-8'))
    if (record.get('schema') != 1 or record.get('kind') != 'efantas-qt-runtime-notices'
            or record.get('qt_version') != qt_version or record.get('binding_version') != binding_version):
        raise ValueError('Qt notice set does not match the installed Qt and binding versions')
    files = record.get('files')
    if (not isinstance(files, dict) or not files
            or any(not isinstance(item, dict) or qt_component(path) is None or item.get('component') != qt_component(path)
                   or not re.fullmatch(r'[0-9a-f]{64}', str(item.get('sha256', ''))) or gpl_only_component(path)
                   for path, item in files.items())):
        raise ValueError('Qt notice set inventory is invalid')
    data = [(str(folder / 'provenance.json'), QT_NOTICE_FOLDER)]
    present = {}
    for notice in record.get('notices', []):
        if notice.get('id') not in COMMITTED_NOTICES or notice['id'] in present or not notice.get('files'):
            raise ValueError('Qt notice set lists an unknown, repeated or empty notice')
        paths = []
        for entry in notice['files']:
            relative = Path(entry['path'])
            source = folder / relative
            if (relative.is_absolute() or '..' in relative.parts or source.is_symlink()
                    or not source.resolve().is_relative_to(folder.resolve())
                    or not source.is_file() or _hash(source) != entry.get('sha256')
                    or not str(entry.get('source_url', '')).startswith('https://')
                    or not re.fullmatch(r'[0-9a-f]{64}', str(entry.get('source_sha256', '')))):
                raise ValueError('Qt notice file is missing, changed, outside its folder or without provenance')
            data.append((str(source), str(Path(QT_NOTICE_FOLDER) / relative.parent)))
            paths.append((Path(QT_NOTICE_FOLDER) / relative).as_posix())
        present[notice['id']] = paths
    pending = record.get('pending', {})
    if (not isinstance(pending, dict) or set(pending) & set(present) or not set(pending) <= set(COMMITTED_NOTICES)
            or any(not isinstance(reason, str) or not reason for reason in pending.values())):
        raise ValueError('Qt notice set pending list is invalid')
    return {'record': record, 'data': data, 'present': present, 'pending': pending, 'files': files}


def _embedded_strings(data, pattern):
    return {match.decode('ascii') for match in re.findall(pattern, data)}


def ffmpeg_build(paths):
    """Read the version, license and configure line FFmpeg compiles into each library; no library code runs."""
    libraries, versions, configurations = {}, set(), set()
    for path in sorted((Path(path) for path in paths), key=lambda path: path.name):
        match = re.fullmatch(r'lib([a-z]+)\.so\.\d+', path.name)
        if not match or match[1] not in FFMPEG_LIBRARIES:
            raise ValueError('Unexpected FFmpeg library name: ' + path.name)
        data = path.read_bytes()
        licenses = _embedded_strings(data, rb'(?<![ -~])lib' + match[1].encode() + rb' license: ([ -~]+)\x00')
        configuration = {value for value in _embedded_strings(data, rb'(?<![ -~])(--[a-z][ -~]*)\x00')
                         if '--prefix=' in value}
        if len(licenses) != 1 or len(configuration) != 1:
            raise ValueError('FFmpeg library does not state exactly one license and configuration: ' + path.name)
        libraries[path.name] = licenses.pop()
        configurations |= configuration
        versions |= _embedded_strings(data, rb'(?<![ -~])FFmpeg version ([ -~]+)\x00')
    if not libraries:
        raise ValueError('No FFmpeg library is bundled')
    if len(versions) != 1 or len(configurations) != 1:
        raise ValueError('FFmpeg libraries do not agree on one version and configuration')
    version, configuration = versions.pop(), configurations.pop()
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', version):
        raise ValueError('FFmpeg ' + version + ' is not a numbered release, so its source archive cannot be named')
    if set(libraries.values()) != {FFMPEG_LICENSE} or re.search(r'--enable-(?:gpl|nonfree|version3)\b', configuration):
        raise ValueError('FFmpeg is not an LGPL-2.1-or-later build')
    return {'version': version, 'license': FFMPEG_LICENSE, 'configuration': configuration, 'libraries': libraries}


_VERSION_PROBE = '''
import ctypes, json, sys
from PySide6 import QtCore, QtWebEngineCore
result = {'qt': QtCore.qVersion(), 'webengine': QtWebEngineCore.qWebEngineVersion(),
          'chromium': QtWebEngineCore.qWebEngineChromiumVersion(),
          'chromium_security_patch': QtWebEngineCore.qWebEngineChromiumSecurityPatchVersion()}
if len(sys.argv) > 1:
    version = (ctypes.c_uint8 * 4)()
    getattr(ctypes.CDLL(sys.argv[1]), 'u_getVersion_' + sys.argv[1].rsplit('.', 1)[1])(version)
    parts = list(version)
    while len(parts) > 2 and parts[-1] == 0:
        parts.pop()
    result['icu'] = '.'.join(str(part) for part in parts)
print(json.dumps(result))
'''


def runtime_versions(icu_library=None):
    """Ask the bundled Qt, Qt WebEngine and ICU for their exact versions, in a separate process."""
    command = [sys.executable, '-I', '-c', _VERSION_PROBE] + ([str(icu_library)] if icu_library else [])
    proc = subprocess.run(command, capture_output=True, text=True, timeout=300)
    if proc.returncode or not proc.stdout.strip():
        raise ValueError('Qt version probe failed: ' + ((proc.stderr or '').strip().splitlines() or ['no output'])[-1])
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    if not isinstance(result, dict) or not all(isinstance(value, str) and value for value in result.values()):
        raise ValueError('Qt version probe returned no versions')
    return result


def _common_license(name):
    path = Path('/usr/share/common-licenses') / name
    if path.is_file() and _dpkg_match(path):
        return {'name': name, 'sha256': _hash(path)}, (str(path), 'licenses/system/common-licenses')
    return None


def ffmpeg_notice_text(ffmpeg, binding_version):
    version = ffmpeg['version']
    lines = ['FFmpeg ' + version, '',
             'This software uses libraries from the FFmpeg project under the LGPLv2.1.', '',
             'These files in PySide6/Qt/lib are FFmpeg ' + version + ' (https://ffmpeg.org/), unmodified as',
             'published in the official PySide6 ' + binding_version + ' wheels. Each library states its license:']
    lines += ['  %-20s %s' % (name, license) for name, license in sorted(ffmpeg['libraries'].items())]
    lines += ['',
              'FFmpeg is free software under the GNU Lesser General Public License, version 2.1 or (at your',
              'option) any later version. The license text is in licenses/system/common-licenses/LGPL-2.1.',
              '', 'The libraries were configured with:', '  ' + ffmpeg['configuration'], '',
              'Source code of this release: https://ffmpeg.org/releases/ffmpeg-' + version + '.tar.xz',
              'They are shared libraries that you may replace; see licenses/Qt/SOURCE_OFFER.txt.', '',
              'FFmpeg is a trademark of Fabrice Bellard, originator of the FFmpeg project.']
    return '\n'.join(lines) + '\n'


def source_offer_text(versions, ffmpeg, binding_record, present, withheld=()):
    """The exact versions, their licenses, where their corresponding source is, and how to replace them.
    withheld: committed notices the bundle needs but whose reviewed versions differ from the bundled ones (the bundle is then
    not publishable; the offer says so instead of calling them absent)."""
    qt, binding, icu = versions['qt'], versions['binding'], versions['icu']
    major, minor = icu.split('.')[:2]
    base = 'https://download.qt.io/archive/qt/%s/%s' % ('.'.join(qt.split('.')[:2]), qt)     # official_releases drops older versions
    absent = '    not part of this build; see "qt_runtime" in licenses/NATIVE_DEPENDENCIES.json'

    def notice_lines(names):
        out = []
        for name in names:
            if present.get(name):
                out += ['    ' + path for path in present[name]]
            elif name in withheld:
                out.append('    %s: withheld, the bundled version differs from the reviewed notice set; see "qt_runtime" in '
                           'licenses/NATIVE_DEPENDENCIES.json' % name)
        return out or [absent]
    lines = [
        'Efantas Desktop: Qt runtime licenses and corresponding source', '',
        'Efantas Desktop is licensed under the Apache License 2.0 (licenses/Efantas/LICENSE). Its',
        'application folder also contains the libraries below, which keep their own licenses. They are',
        'the unmodified binaries of the official PySide6 ' + binding + ' wheels (PySide6, PySide6_Essentials,',
        'PySide6_Addons, shiboken6) published by The Qt Company. Paths are relative to the',
        "application's _internal folder.", '',
        'Versions, read from the bundled libraries when this application was built:',
        '  Qt                  ' + qt,
        '  Qt WebEngine        %s, based on Chromium %s with security patches from Chromium %s' % (
            versions['webengine'], versions['chromium'], versions['chromium_security_patch']),
        '  PySide6, shiboken6  ' + binding,
        '  FFmpeg              %s (each library states: %s)' % (ffmpeg['version'], ffmpeg['license']),
        '  ICU                 ' + icu, '',
        'Licenses',
        '  Qt, Qt WebEngine, PySide6 and shiboken6: GNU Lesser General Public License, version 3',
        '  (LGPL-3.0-only); Qt is also available under GPL-2.0-only or GPL-3.0-only.',
        '    licenses/PySide6-source/LICENSES/LGPL-3.0-only.txt',
        '    licenses/PySide6-source/LICENSES/GPL-3.0-only.txt (the LGPL-3.0 incorporates its terms)',
        '    licenses/PySide6-source/LICENSES/GPL-2.0-only.txt',
        '    copyright and license files of the PySide6 and shiboken6 sources: licenses/PySide6-source',
        '  FFmpeg: GNU Lesser General Public License, version 2.1 or later',
        '    licenses/system/common-licenses/LGPL-2.1, build details: ' + FFMPEG_NOTICE,
        '  ICU: the ICU license (Unicode license agreement and the third-party terms in the same file)',
        *notice_lines(['icu-license']),
        '  Third-party code inside Qt and Chromium:',
        *notice_lines(['qt-third-party', 'chromium-credits']),
        '  The notices verified for each bundled file: licenses/NATIVE_DEPENDENCIES.json', '',
        'Corresponding source',
        '  The upstream projects publish the source code of these exact versions:',
        '  Qt ' + qt + ', all modules (the Qt WebEngine source includes its Chromium source):',
        '    ' + base + '/single/qt-everywhere-src-' + qt + '.tar.xz',
        '    one archive per module: ' + base + '/submodules/',
        '  PySide6 and shiboken6 ' + binding + ':',
        '    ' + binding_record['source_url'],
        '    SHA-256 ' + binding_record['source_sha256'],
        '  FFmpeg ' + ffmpeg['version'] + ':',
        '    https://ffmpeg.org/releases/ffmpeg-' + ffmpeg['version'] + '.tar.xz',
        '    configured with: ' + ffmpeg['configuration'],
        '  ICU ' + icu + ':',
        '    https://github.com/unicode-org/icu/releases/download/release-%s-%s/icu4c-%s_%s-src.tgz' % (
            major, minor, major, minor),
        '  Copies of these archives are also published with the Efantas Desktop release this build comes from.', '',
        'Replacing the libraries',
        '  Qt, PySide6, shiboken6, FFmpeg and ICU are shared libraries that the application loads from its',
        '  own folder when it starts: PySide6/Qt/lib (Qt, FFmpeg and ICU), PySide6/Qt/plugins (Qt plugins),',
        '  PySide6/Qt/libexec/QtWebEngineProcess, PySide6 and shiboken6 (the bindings). You may replace',
        '  these files with your own interface-compatible builds, for example ones you build from the',
        '  source above with your changes; the application then uses them.']
    return '\n'.join(lines) + '\n'


def system_source_offer_text(packages):
    """Where the source of each bundled distribution library is: its exact source package, and the copy published
    with the release."""
    packages = list(packages)
    sources = {}
    for package in packages:
        sources.setdefault((package['source'], package['source_version']), []).append(package['name'])
    glib = any(package.get('origin') == 'verified-GLib-package' for package in packages)
    intro = ("The application's _internal folder also contains the shared libraries of the binary packages below, copied "
             'unmodified from Ubuntu packages: those installed on the system this application was built on'
             + (', and GLib from a verified Ubuntu package (licenses/GLib/provenance.json)' if glib else '')
             + '. Each keeps its own license. The copyright file of each binary package is in '
               'licenses/system/<package>/copyright, with any ":" in the package name written as "_"'
             + ("; GLib's is licenses/GLib/copyright" if glib else '')
             + '. The license texts those files refer to are in licenses/system/common-licenses'
             + (' and licenses/GLib/common-licenses' if glib else '')
             + '. Each bundled file and its package: licenses/NATIVE_DEPENDENCIES.json')
    lines = [
        'Efantas Desktop: system libraries and their corresponding source', '', *textwrap.wrap(intro, 100, break_long_words=False, break_on_hyphens=False), '',
        'Corresponding source',
        '  Ubuntu publishes the source package of each exact version below:',
        '    https://launchpad.net/ubuntu/+source/<source package>/<version>',
        '  Copies of these source packages (each .dsc file and the files it lists) are also published with',
        '  the Efantas Desktop release this build comes from.', '',
        '  %-22s %-30s %s' % ('Source package', 'Version', 'Binary packages in this application')]
    for (name, version), binaries in sorted(sources.items()):
        lines.append(('  %-22s %-30s %s' % (name, version, ', '.join(sorted(binaries)))).rstrip())
    lines += ['', 'Replacing the libraries',
              "  These are separate shared library files in the application's _internal folder. You may replace",
              '  them with your own interface-compatible builds, for example ones you build from the source above',
              '  with your changes.']
    return '\n'.join(lines) + '\n'


def qt_runtime_notices(binaries, staging, *, qt_version, binding_version, binding_notices, qt_notices):
    """Verify the reviewed Qt notice set and write the notices generated from the bundled libraries."""
    staging = Path(staging)
    binding_record = json.loads((Path(binding_notices) / 'provenance.json').read_text(encoding='utf-8'))
    available, missing, data, generated, licenses = {'pyside-source'}, {}, [], [], {}
    listed = {entry.get('path') for entry in binding_record.get('files', [])}
    if all('LICENSES/' + name in listed for name in QT_LICENSE_TEXTS):
        available.add('qt-licenses')
    else:
        missing['qt-licenses'] = 'The PySide6 source notices lack the Qt LGPL/GPL license texts'
    notice_set = None
    try:
        if not qt_notices:
            raise ValueError('no notice folder was given')
        notice_set = qt_notice_set(Path(qt_notices) / ('Qt-' + qt_version), qt_version, binding_version)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        for name in COMMITTED_NOTICES:
            missing[name] = 'No verified reviewed notice set for Qt %s: %s' % (qt_version, error)
    sources = {}
    for destination, source, kind in binaries:
        if kind != 'SYMLINK' and qt_component(destination) in ('ffmpeg', 'icu'):
            sources.setdefault(qt_component(destination), []).append(Path(source).resolve())
    versions = {'qt': qt_version, 'binding': binding_version}
    try:
        icu = [path for path in sources.get('icu', []) if path.name.startswith('libicuuc.so.')]
        probed = runtime_versions(icu[0] if len(icu) == 1 else None)
        if probed.get('qt') != qt_version or 'icu' not in probed:
            raise ValueError('the probe did not report this Qt and its ICU')
        versions.update(probed)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        missing['source-offer'] = 'Qt, Qt WebEngine and ICU versions could not be read: ' + str(error)
    ffmpeg = None
    try:
        ffmpeg = ffmpeg_build(sources.get('ffmpeg', []))
        versions['ffmpeg'] = ffmpeg['version']
    except (OSError, ValueError) as error:
        missing['ffmpeg-notice'] = 'FFmpeg build could not be verified: ' + str(error)
        missing.setdefault('source-offer', 'FFmpeg version is unknown')
    if notice_set:
        record = notice_set['record']
        data += notice_set['data']
        for name in COMMITTED_NOTICES:
            if name in notice_set['present']:
                available.add(name)
            else:
                missing[name] = notice_set['pending'].get(name, 'Not in the reviewed notice set')
        reviewed = {'webengine': record.get('webengine_version'), 'chromium': record.get('chromium_version'),
                    'chromium_security_patch': record.get('chromium_security_patch_version'), 'icu': record.get('icu_version')}
        for name, keys in (('icu-license', ('icu',)), ('chromium-credits', ('webengine', 'chromium', 'chromium_security_patch'))):
            changed = [key for key in keys if versions.get(key) != reviewed[key]]
            if changed and name in available:
                available.discard(name)
                missing[name] = 'Bundled versions differ from the reviewed ones: ' + ', '.join(
                    '%s %s (reviewed %s)' % (key, versions.get(key), reviewed[key]) for key in changed)
        if ffmpeg and {key: ffmpeg[key] for key in ('version', 'license', 'configuration')} != record.get('ffmpeg'):
            missing['ffmpeg-notice'] = 'Bundled FFmpeg %s build differs from the reviewed one' % ffmpeg['version']
            ffmpeg = None
    elif ffmpeg:
        missing['ffmpeg-notice'] = 'No reviewed notice set records this FFmpeg build'
        ffmpeg = None
    lgpl = _common_license('LGPL-2.1')
    if lgpl:
        licenses['LGPL-2.1'] = lgpl[0]
        data.append(lgpl[1])
        available.add('lgpl-2.1')
    else:
        missing['lgpl-2.1'] = 'No package-verified LGPL-2.1 text in /usr/share/common-licenses'
    folder = staging / 'Qt'
    folder.mkdir(parents=True, exist_ok=True)
    writes = []
    if ffmpeg:
        writes.append((FFMPEG_NOTICE, ffmpeg_notice_text(ffmpeg, binding_version), 'ffmpeg-notice'))
    if notice_set and ffmpeg and 'source-offer' not in missing:
        verified = {name: paths for name, paths in notice_set['present'].items() if name in available}
        withheld = {name for name in notice_set['present'] if name not in available}
        writes.append((SOURCE_OFFER, source_offer_text(versions, ffmpeg, binding_record, verified, withheld), 'source-offer'))
    elif 'source-offer' not in missing:
        missing['source-offer'] = 'The source offer needs the reviewed notice set and a verified FFmpeg build'
    for destination, text, name in writes:
        path = folder / Path(destination).name
        path.write_text(text, encoding='utf-8')
        data.append((str(path), QT_NOTICE_FOLDER))
        generated.append({'path': destination, 'sha256': _hash(path)})
        available.add(name)
    return {'data': data, 'licenses': licenses, 'available': available, 'missing': missing,
            'files': notice_set['files'] if notice_set else {}, 'versions': versions,
            'summary': {'notice_set': QT_NOTICE_FOLDER + '/provenance.json' if notice_set else None,
                        'versions': versions, 'available': sorted(available),
                        'missing': dict(sorted(missing.items())), 'generated': generated}}


def qt_runtime_entry(destination, sha256, matches, runtime):
    """Approve a PySide6/shiboken6 wheel file only against the reviewed notice set for this Qt."""
    qt = runtime['versions']['qt']
    component = qt_component(destination)
    notice = SOURCE_OFFER if 'source-offer' in runtime['available'] else 'licenses/PySide6-source/provenance.json'
    entry = {'component': component, 'notice': notice, 'notice_state': 'unresolved'}
    reviewed = runtime['files'].get(str(destination).replace('\\', '/'))
    if gpl_only_component(destination):
        return dict(entry, unresolved='GPL-only Qt component; the app may ship only LGPL/permissive Qt parts')
    if not matches:
        return dict(entry, unresolved='Wheel file hash does not match its package record')
    if not reviewed or reviewed.get('sha256') != sha256 or reviewed.get('component') != component:
        return dict(entry, unresolved='Not in the reviewed Qt %s notice inventory with these bytes' % qt)
    lacking = [name for name in QT_REQUIREMENTS[component] if name not in runtime['available']]
    if lacking:
        return dict(entry, unresolved='Reviewed Qt %s notices are incomplete: %s (see qt_runtime.missing)' % (qt, ', '.join(lacking)))
    return dict(entry, notice_state='reviewed-qt-runtime')


def _wheel_files():
    result = {}
    for distribution in importlib.metadata.distributions():
        name, version = distribution.metadata.get('Name'), distribution.version
        notices = [entry for entry in distribution.files or []
                   if any('license' in part.lower() or part.lower().startswith(('copying', 'notice'))
                          for part in entry.parts)]
        for item in distribution.files or []:
            source = Path(distribution.locate_file(item)).resolve()
            if source.is_file():
                result[str(source)] = (name, version, item.hash, notices)
    return result


def _dpkg_match(path):
    """Check files, including copyright/license texts, against their owning package."""
    if not shutil.which('dpkg-query'):
        return None
    original = Path(path)
    path = original.resolve()
    candidates = list(dict.fromkeys([str(path), str(original)]))
    if str(path).startswith('/usr/lib/'):
        candidates.append(str(path).removeprefix('/usr'))
    if str(path).startswith('/usr/bin/'):
        candidates.append(str(path).removeprefix('/usr'))
    for candidate in candidates:
        proc = subprocess.run(['dpkg-query', '-S', candidate], capture_output=True, text=True)
        if proc.returncode:
            continue
        owners = [owner for line in proc.stdout.splitlines() if ': ' in line
                  for owner in line.split(': ', 1)[0].split(', ')]
        for owner in owners:
            checksum = Path('/var/lib/dpkg/info') / (owner + '.md5sums')
            if not checksum.is_file():
                checksum = Path('/var/lib/dpkg/info') / (owner.split(':')[0] + '.md5sums')
            if not checksum.is_file():
                continue
            recorded = {parts[1]: parts[0] for line in checksum.read_text().splitlines()
                        if len(parts := line.split(None, 1)) == 2}
            expected = next((recorded.get(name.lstrip('/')) for name in candidates
                             if recorded.get(name.lstrip('/'))), None)
            if not expected or _hash(path, 'md5') != expected:
                continue
            version = subprocess.run(['dpkg-query', '-W', '-f=${Version}', owner],
                                     capture_output=True, text=True, check=True).stdout
            return owner, version
    return None


def _package(path):
    """Return owner/version, copyright and source package only when the bytes match the installed package."""
    owned = _dpkg_match(path)
    if not owned:
        return None
    name, version = owned
    notice = Path('/usr/share/doc') / name.split(':')[0] / 'copyright'
    if not notice.is_file() or not _dpkg_match(notice):
        return None
    proc = subprocess.run(['dpkg-query', '-W', '-f=${source:Package}\t${source:Version}', name],
                          capture_output=True, text=True)
    source = proc.stdout.split('\t') if not proc.returncode else []
    if len(source) != 2 or not all(part.strip() for part in source):
        return None
    return name, version, notice, source[0].strip(), source[1].strip()


def _glib_package(folder):
    """The verified GLib package of a --system-libraries build (its manifest, checked by system_libraries) as a system package:
    it gets a row in the system source offer like the libraries that come from installed packages."""
    folder = Path(folder)
    package = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))['package']
    return {'name': package['name'], 'version': package['version'], 'notice': GLIB_NOTICE,
            'notice_sha256': _hash(folder / 'copyright'), 'source': GLIB_SOURCE, 'source_version': package['version'],
            'origin': 'verified-GLib-package'}


def collect_native_notices(binaries, staging, *, binding_notices, qt_notices=None, system_libraries=None):
    """Collect verified host notices; leave unverified components visibly unresolved."""
    staging = Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    wheel_files = _wheel_files()
    packages, licenses, files, wheel_notices, aliases = {}, {}, [], {}, []
    data = []
    # Preserve exact binding/shiboken originals even though the wheels omit notices.
    binding_version = importlib.metadata.version('PySide6')
    if importlib.metadata.version('shiboken6') != binding_version:
        raise ValueError('PySide6 and shiboken6 versions must match')
    from PySide6.QtCore import qVersion
    qt_version = qVersion()
    data += pyside_notice_inputs(binding_notices, binding_version)
    runtime = qt_runtime_notices(binaries, staging, qt_version=qt_version, binding_version=binding_version,
                                 binding_notices=binding_notices, qt_notices=qt_notices)
    data += runtime['data']
    licenses.update(runtime['licenses'])
    system_folder = Path(system_libraries).resolve() if system_libraries else None
    for destination, source, kind in sorted(binaries):
        if kind == 'SYMLINK':
            target = Path(source)
            if target.is_absolute() or '..' in target.parts:
                raise ValueError('Bundled native alias must remain inside the app')
            aliases.append({'path': str(destination).replace('\\', '/'), 'target': str(source).replace('\\', '/')})
            continue
        path = Path(source).resolve()
        entry = {'path': str(destination).replace('\\', '/'), 'sha256': _hash(path)}
        if system_folder and path.parent == system_folder:
            glib = _glib_package(system_folder)
            packages[glib['name']] = glib
            entry.update(origin='verified-GLib-package', package=glib['name'], version=glib['version'],
                         notice=GLIB_NOTICE, notice_state='present')
        elif str(path) in wheel_files:
            name, version, expected, notices = wheel_files[str(path)]
            matches = bool(expected and expected.mode == 'sha256' and
                base64.urlsafe_b64encode(bytes.fromhex(entry['sha256'])).decode().rstrip('=') == expected.value)
            entry.update(origin='wheel', package=name, version=version, package_hash_matches=matches)
            if name.lower().replace('_', '-') in QT_PACKAGES:
                entry.update(qt_runtime_entry(destination, entry['sha256'], matches, runtime))
            elif notices and matches:
                entry.update(notice_state='wheel-notice-present')
                for item in notices:
                    notice = Path(importlib.metadata.distribution(name).locate_file(item))
                    if notice.is_file():
                        destination = str(Path('licenses') / name / item.parent)
                        data.append((str(notice), destination))
                        relative = str(Path(destination) / notice.name)
                        wheel_notices[relative] = {'path': relative, 'sha256': _hash(notice)}
            else:
                entry.update(notice_state='unresolved', unresolved='No exact wheel notice or wheel file hash mismatch')
        else:
            owned = _package(path)
            if owned:
                name, version, notice, source, source_version = owned
                label = name.replace(':', '_')
                destination_notice = 'licenses/system/' + label + '/copyright'
                entry.update(origin='dpkg', package=name, version=version, package_hash_matches=True,
                             notice=destination_notice, notice_state='present')
                packages[name] = {'name': name, 'version': version, 'notice': destination_notice,
                                  'notice_sha256': _hash(notice), 'source': source, 'source_version': source_version}
                data.append((str(notice), 'licenses/system/' + label))
                text = notice.read_text(encoding='utf-8', errors='replace')
                names = {name.rstrip('.') for name in re.findall(r'/usr/share/common-licenses/([A-Za-z0-9.-]+)', text)}
                for license_name in sorted(names):
                    license_file = Path('/usr/share/common-licenses') / license_name
                    if not license_file.is_file() or not _dpkg_match(license_file):
                        entry.update(notice_state='unresolved', unresolved='Referenced license text is unavailable: ' + license_name)
                    else:
                        licenses[license_name] = {'name': license_name, 'sha256': _hash(license_file)}
                        data.append((str(license_file), 'licenses/system/common-licenses'))
            else:
                entry.update(origin='unverified', notice_state='unresolved',
                             unresolved='No matching installed package bytes and copyright notice')
        files.append(entry)
    unresolved = [entry['path'] for entry in files if entry.get('unresolved')]
    system_offer = None
    if packages:
        folder = staging / 'system'
        folder.mkdir(parents=True, exist_ok=True)
        offer = folder / Path(SYSTEM_SOURCE_OFFER).name
        offer.write_text(system_source_offer_text(packages.values()), encoding='utf-8')
        data.append((str(offer), str(Path(SYSTEM_SOURCE_OFFER).parent)))
        system_offer = {'path': SYSTEM_SOURCE_OFFER, 'sha256': _hash(offer)}
    record = {'schema': 1, 'kind': 'efantas-native-notices', 'files': files, 'aliases': aliases,
              'system_packages': sorted(packages.values(), key=lambda entry: entry['name']),
              'system_source_offer': system_offer,
              'common_licenses': sorted(licenses.values(), key=lambda entry: entry['name']),
              'wheel_notices': sorted(wheel_notices.values(), key=lambda entry: entry['path']),
              'binding_source_version': binding_version, 'qt_version': qt_version,
              'qt_runtime': runtime['summary'], 'unresolved': unresolved,
              'publication_ready': not unresolved,
              'note': 'Package notice presence does not certify all distribution or source-offer obligations.'}
    report = staging / 'NATIVE_DEPENDENCIES.json'
    report.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    data.append((str(report), 'licenses'))
    return list(dict.fromkeys(data))


def inspect_notice_bundle(bundle):
    """Recheck collected file bytes and notice existence after freezing."""
    bundle = Path(bundle)
    internal = bundle / '_internal'
    record = json.loads((internal / 'licenses/NATIVE_DEPENDENCIES.json').read_text(encoding='utf-8'))
    findings = []
    try:
        pyside_notice_inputs(internal / 'licenses/PySide6-source', record['binding_source_version'])
    except (OSError, ValueError, KeyError):
        findings.append({'rule': 'binding_source_notice_changed_or_missing', 'path': 'licenses/PySide6-source'})
    # The reviewed set is verified again in the frozen tree, generated notices keep their bytes,
    # and every approved Qt file still has its reviewed bytes and every notice its kind needs.
    runtime = record.get('qt_runtime') or {}
    notice_set = None
    if runtime.get('notice_set'):
        try:
            notice_set = qt_notice_set(internal / QT_NOTICE_FOLDER, record['qt_version'], record['binding_source_version'])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            findings.append({'rule': 'qt_notice_set_changed_or_missing', 'path': QT_NOTICE_FOLDER})
    generated = set()
    for notice in runtime.get('generated', []):
        path = internal / notice['path']
        if not path.resolve().is_relative_to(internal.resolve()) or not path.is_file() or _hash(path) != notice['sha256']:
            findings.append({'rule': 'qt_runtime_notice_changed_or_missing', 'path': notice['path']})
        generated.add(notice['path'])
    available = set(runtime.get('available', []))
    common = {license.get('name') for license in record.get('common_licenses', [])}
    claimed = [name for name in available if name in COMMITTED_NOTICES and not (notice_set and name in notice_set['present'])
               or name == 'source-offer' and SOURCE_OFFER not in generated
               or name == 'ffmpeg-notice' and FFMPEG_NOTICE not in generated
               or name == 'lgpl-2.1' and 'LGPL-2.1' not in common]
    findings.extend({'rule': 'qt_runtime_notice_claim_unsupported', 'path': name} for name in sorted(claimed))
    for entry in record['files']:
        if entry.get('notice_state') != 'reviewed-qt-runtime':
            continue
        component = qt_component(entry['path'])
        reviewed = notice_set['files'].get(entry['path']) if notice_set else None
        if (component is None or not reviewed or reviewed.get('sha256') != entry['sha256']
                or reviewed.get('component') != component or not set(QT_REQUIREMENTS[component]) <= available):
            findings.append({'rule': 'qt_runtime_approval_unsupported', 'path': entry['path']})
    for entry in record['files']:
        path = internal / entry['path']
        if not path.resolve().is_relative_to(internal.resolve()) or not path.is_file() or _hash(path) != entry['sha256']:
            findings.append({'rule': 'native_file_changed_or_missing', 'path': entry['path']})
        notice = entry.get('notice')
        if notice and not (internal / notice).is_file():
            findings.append({'rule': 'native_notice_missing', 'path': notice})
    for package in record['system_packages']:
        path = internal / package['notice']
        if not path.is_file() or _hash(path) != package['notice_sha256']:
            findings.append({'rule': 'system_notice_changed_or_missing', 'path': package['notice']})
    if record['system_packages']:
        offer = record.get('system_source_offer') or {}
        path = internal / SYSTEM_SOURCE_OFFER
        if (offer.get('path') != SYSTEM_SOURCE_OFFER or not path.is_file() or _hash(path) != offer.get('sha256')
                or not all(package.get('source') and package.get('source_version') for package in record['system_packages'])
                or path.read_text(encoding='utf-8', errors='replace') != system_source_offer_text(record['system_packages'])):
            findings.append({'rule': 'system_source_offer_changed_or_missing', 'path': SYSTEM_SOURCE_OFFER})
    offered = {package.get('name') for package in record['system_packages']}
    findings.extend({'rule': 'system_library_without_source_offer', 'path': entry['path']} for entry in record['files']
                    if entry.get('origin') in ('dpkg', 'verified-GLib-package') and entry.get('package') not in offered)
    for license in record['common_licenses']:
        path = internal / 'licenses/system/common-licenses' / license['name']
        if not path.is_file() or _hash(path) != license['sha256']:
            findings.append({'rule': 'referenced_license_changed_or_missing', 'path': path.relative_to(internal).as_posix()})
    for notice in record.get('wheel_notices', []):
        path = internal / notice['path']
        if not path.is_file() or _hash(path) != notice['sha256']:
            findings.append({'rule': 'wheel_notice_changed_or_missing', 'path': notice['path']})
    listed = {entry['path'] for entry in record['files']}
    collected_aliases = []
    for alias in record.get('aliases', []):
        path = internal / alias['path']
        target = path.parent / alias['target']
        if (not path.is_symlink() or path.readlink().as_posix() != alias['target']
                or not target.resolve().is_relative_to(internal.resolve()) or not target.is_file()):
            findings.append({'rule': 'native_alias_changed_or_missing', 'path': alias['path']})
        listed.add(alias['path'])
    for path in internal.rglob('*'):
        if not path.is_file():
            continue
        with path.open('rb') as stream:
            native = stream.read(4) == b'\x7fELF'
        relative = path.relative_to(internal).as_posix()
        if native and relative not in listed:
            # COLLECT adds same-name root aliases for nested Qt libraries after
            # Analysis. They inherit the exact target's package/hash/notice;
            # no new bytes or differently named executable are approved here.
            target = path.resolve()
            target_relative = target.relative_to(internal.resolve()).as_posix() if target.is_relative_to(internal.resolve()) else None
            if (path.is_symlink() and path.parent == internal and not path.readlink().is_absolute()
                    and path.name == target.name and target_relative in listed):
                collected_aliases.append({'path': relative, 'target': target_relative})
            else:
                findings.append({'rule': 'native_file_not_in_inventory', 'path': relative})
    return {'schema': 1, 'files': len(record['files']), 'system_packages': len(record['system_packages']),
            'collected_aliases': sorted(collected_aliases, key=lambda entry: entry['path']),
            'unresolved': record['unresolved'], 'findings': findings,
            'integrity_passed': not findings, 'publication_ready': not findings and not record['unresolved'],
            'note': record['note']}
