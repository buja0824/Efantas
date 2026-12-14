"""Build a desktop-only folder bundle on the current OS, without publishing it."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import shutil

from manifest import inputs
from public_snapshot import export_snapshot, require_notice_environments, source_identity, verify_bundled_notices, write_snapshot_manifest

ROOT = Path(__file__).resolve().parents[3]


def build_dependencies(*, requirements=None, version=None):
    """Check runtime validators as well as freezer tools before collecting notices."""
    requirements = Path(requirements or Path(__file__).with_name('requirements.txt'))
    version = version or importlib.metadata.version
    expected = {}
    for line in requirements.read_text(encoding='utf-8').splitlines():
        line = line.partition('#')[0].strip()
        if not line:
            continue
        match = re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)', line)
        if not match:
            raise ValueError('Build requirements must use exact package version pins')
        expected[match[1]] = match[2]
    expected['shiboken6'] = expected['PySide6']
    resolved = {}
    for name, pinned in expected.items():
        try:
            actual = version(name)
        except importlib.metadata.PackageNotFoundError as error:
            raise ValueError(f'Build environment is missing {name}; prepare packaging/requirements.txt first') from error
        if actual != pinned:
            raise ValueError(f'Build environment has {name} {actual}; packaging/requirements.txt requires {pinned}')
        resolved[name] = actual
    return resolved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path, help='New directory outside the source checkout')
    parser.add_argument('--plan', action='store_true', help='List application inputs without building or writing')
    parser.add_argument('--require-server-notices', action='store_true',
                        help='Require actual server package notices before building for an integrated installer')
    parser.add_argument('--system-libraries', type=Path,
                        help='Verified distribution GLib folder for a public Linux build')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--public', action='store_true', help='Build from the strict public export (default)')
    mode.add_argument('--internal', action='store_true', help='Local development build; not suitable for publication')
    args = parser.parse_args()
    if args.internal and args.require_server_notices:
        parser.error('--require-server-notices is for checked public builds only.')
    system_libraries = None
    if args.system_libraries:
        if args.internal or sys.platform != 'linux':
            parser.error('--system-libraries is for public Linux builds only.')
        from system_libraries import verified_system_libraries
        try:
            system_libraries = verified_system_libraries(args.system_libraries)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(str(error))
    output = args.output.resolve()
    if output.is_relative_to(ROOT) or ROOT.is_relative_to(output):
        parser.error('Use a new output directory outside the source checkout.')
    files = inputs(ROOT)
    metadata = {'schema': 1, 'app': 'EfantasDesktop', 'version': '0.95.0',
                'distribution': 'internal' if args.internal else 'public',
                'platform': sys.platform, 'architecture': platform.machine(),
                'python': platform.python_version(), 'created_at': datetime.now(timezone.utc).isoformat(),
                'inputs': [{'source': str(Path(source).relative_to(ROOT)), 'destination': destination,
                            'sha256': hashlib.sha256(Path(source).read_bytes()).hexdigest()}
                           for source, destination in files]}
    if system_libraries:
        metadata['system_libraries'] = system_libraries
    code_files = ([ROOT / 'deploy/desktop_preview/launch.py']
                  + sorted(Path(__file__).parent.glob('*.py'))
                  + [Path(__file__).with_name('EfantasDesktop.spec'), Path(__file__).with_name('requirements.txt'), Path(__file__).with_name('windows.iss')]
                  + sorted(path for path in Path(__file__).with_name('notices').rglob('*') if path.is_file()))
    metadata['code_inputs'] = [{'source': str(path.relative_to(ROOT)),
                               'sha256': hashlib.sha256(path.read_bytes()).hexdigest()} for path in code_files]
    try:
        metadata.update(source_identity(ROOT))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        if not args.internal and not args.plan:
            parser.error(str(error))
        metadata['source_commit'] = None
    if args.plan:
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        return 0
    if output.exists():
        parser.error('Output already exists; choose a new directory to preserve earlier artifacts.')
    if not args.internal and (metadata.get('source_dirty') is not False or not metadata.get('source_commit')):
        parser.error('Commit the source before creating a public build.')
    if not args.internal and any(Path(prefix).resolve().is_relative_to(Path.home().resolve())
                                 for prefix in (sys.base_prefix, sys.prefix)):
        parser.error('Public builds need a neutral Python environment outside the user home directory.')
    try:
        metadata['dependencies'] = build_dependencies()
    except (OSError, ValueError) as error:
        parser.error(str(error))
    with tempfile.TemporaryDirectory(prefix='efantas-public-source-') as staging:
        source = ROOT
        snapshot = None
        if not args.internal:
            source = Path(staging) / 'source'
            snapshot = export_snapshot(ROOT, source, metadata['source_commit'], notice_app_env=sys.prefix)
            try:
                require_notice_environments(snapshot['package_audit'], server=args.require_server_notices)
            except ValueError as error:
                parser.error(str(error))
            files = inputs(source)
            metadata['inputs'] = [{'source': str(Path(path).relative_to(source)), 'destination': destination,
                                   'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}
                                  for path, destination in files]
            metadata['code_inputs'] = [{'source': entry['source'],
                                       'sha256': hashlib.sha256((source / entry['source']).read_bytes()).hexdigest()}
                                      for entry in metadata['code_inputs']]
            metadata['public_snapshot'] = {'schema': 1, 'file_count': len(snapshot['files']),
                                           'source_commit': metadata['source_commit'],
                                           'source_tree_sha256': snapshot['source_tree_sha256'],
                                           'official': snapshot['official']}
            # Includes checked package_sources and the committed server reference
            # hash/date when present; a server label alone does not mean this
            # build queried an installed server environment.
            metadata['package_audit'] = snapshot['package_audit']
            metadata['server_notices_required'] = args.require_server_notices
        output.mkdir(parents=True)
        information = output / 'build-info.json'
        information.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        if snapshot:
            write_snapshot_manifest(output / 'public-source-manifest.json', snapshot)
        env = dict(os.environ)
        if not args.internal:
            for name in ('PYTHONPATH', 'PYTHONHOME', 'LD_LIBRARY_PATH', 'LD_PRELOAD',
                         'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'QML2_IMPORT_PATH',
                         'EFANTAS_PUBLIC_SYSTEM_LIBRARIES'):
                env.pop(name, None)
        env.update(EFANTAS_DESKTOP_BUILD_INFO=str(information), EFANTAS_DESKTOP_SOURCE_ROOT=str(source),
                   PYINSTALLER_CONFIG_DIR=str(output / 'cache'))
        if system_libraries:
            # The host may have locally rebuilt /usr libraries. Resolve this family
            # from verified distribution bytes instead of the host loader cache.
            folder = str(args.system_libraries.resolve())
            env.update(LD_LIBRARY_PATH=folder, EFANTAS_PUBLIC_SYSTEM_LIBRARIES=folder)
        result = subprocess.run([sys.executable, '-m', 'PyInstaller',
                                 str(source / 'deploy/desktop_preview/packaging/EfantasDesktop.spec'),
                                 '--distpath', str(output / 'dist'), '--workpath', str(output / 'work')],
                                cwd=output, env=env)
        if result.returncode:
            return result.returncode
        if not args.internal:
            try:
                verify_bundled_notices(source, output / 'dist/EfantasDesktop')
            except ValueError as error:
                print('Public build rejected: ' + str(error), file=sys.stderr)
                return 1
            from audit_frozen import inspect_bundle
            report = inspect_bundle(output / 'dist/EfantasDesktop', forbidden_bytes=(str(Path.home()).encode(),))
            (output / 'frozen-code-review.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            if not report['passed']:
                print('Public build rejected: frozen code or libraries contain private build paths.', file=sys.stderr)
                return 1
            if sys.platform == 'linux':
                from native_notices import inspect_notice_bundle
                notice_review = inspect_notice_bundle(output / 'dist/EfantasDesktop')
                (output / 'native-license-review.json').write_text(
                    json.dumps(notice_review, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                if not notice_review['integrity_passed']:
                    print('Public build rejected: collected native notices or file hashes changed.', file=sys.stderr)
                    return 1
                if not notice_review['publication_ready']:
                    print('Native dependency notices still need review; this build is a release candidate only.', file=sys.stderr)
            # Build analysis tables are diagnostic artifacts, not part of the public release.
            for diagnostic in ('work', 'cache'):
                folder = output / diagnostic
                if folder.exists():
                    shutil.rmtree(folder)
    # Record installed distribution versions without pip output or direct local URLs.
    environment = sorted({dist.metadata['Name'] + '==' + dist.version for dist in importlib.metadata.distributions()
                          if dist.metadata.get('Name')})
    (output / 'environment.txt').write_text('\n'.join(environment) + '\n', encoding='utf-8')
    print(json.dumps({'built': True, 'dist': str(output / 'dist'), 'metadata': str(information)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
