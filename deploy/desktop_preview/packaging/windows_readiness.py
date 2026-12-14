"""Inspect Windows build prerequisites without installing or publishing anything.

The plan works on any OS. Host checks require native Windows; a Linux fixture
or a wheel-index result never counts as a Windows install or inference pass.
No environment values, local usernames, paths, API keys or server addresses are
included in the report. Index queries are explicit and use official PyPI only.
"""
from __future__ import annotations

import argparse
import ctypes
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[3]
PYTHON_TARGET = (3, 12)
WINDOWS_MIN_BUILD = 17763
QT_PACKAGES = ('PySide6', 'PySide6-Essentials', 'PySide6-Addons', 'shiboken6')
SERVER_WHEEL_PACKAGES = ('onnxruntime', 'kiwipiepy')
OCR_REQUIREMENTS = ('deploy/requirements-pc-ocr.txt',
                    'deploy/requirements-pc-ocr-nodeps.txt')
# This exact upstream setup contains Python packages and a Python script only.
# Reviewing its source does not establish a Windows install or runtime pass.
# https://github.com/antlr/antlr4/blob/4.9.3/runtime/Python3/setup.py
REVIEWED_PYTHON_SDISTS = {
    ('antlr4-python3-runtime', '4.9.3'): {
        'filename': 'antlr4-python3-runtime-4.9.3.tar.gz',
        'sha256': 'f224469b4168294902bb1efa80a8bf7855f24c99aef99cbefc1bcd3cce77881b',
    },
}
BACKEND_GAPS = (
    'native_server_install_and_start', 'process_groups_and_locks',
    'llama_windows_binary_and_start_adapter', 'vision_mmproj_runtime_and_cancel',
    'pid_owner_liveness_on_windows', 'native_gpu_inference_and_model_conversion',
)
MANUAL_CHECKS = (
    'windows10_install_update_uninstall_reinstall',
    'windows11_install_update_uninstall_reinstall',
    'four_user_modes_and_ko_en', 'unicode_spaces_and_dpi_100_150_200',
    'remote_server_photo_video_evidence_and_stop',
    'camera_screen_window_capture_and_permission_denial',
    'native_local_server_install_restart_inference_and_recovery',
    'exact_windows_dll_notices_sources_and_sensitive_review',
)


def pinned_requirements(path, python_target=PYTHON_TARGET):
    """Read exact pins with the OCR locks' simple Python-version markers.

    Evaluate the intended target, not the Python running this inspection. Other
    markers, options, URLs and unpinned requirements remain unsupported.
    """
    pins = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(
            r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)'
            r'(?:;\s*python_version\s*(>=|<)\s*[\'"](\d+\.\d+)[\'"])?', line)
        if not match:
            raise ValueError('The Windows build needs exact package pins.')
        name, version, operator, marker_version = match.groups()
        if operator:
            boundary = tuple(int(value) for value in marker_version.split('.'))
            selected = (tuple(python_target) >= boundary if operator == '>='
                        else tuple(python_target) < boundary)
            if not selected:
                continue
        if name in pins:
            raise ValueError('Duplicate package pin.')
        pins[name] = version
    return pins


def package_pins(root=ROOT, include_server=False, python_target=PYTHON_TARGET):
    root = Path(root)
    pins = pinned_requirements(root/'deploy/desktop_preview/packaging/requirements.txt',
                               python_target)
    qt = pins['PySide6']
    pins.update({name: qt for name in QT_PACKAGES})
    if include_server:
        # Do not pretend the Linux server lock is a Windows install recipe.
        source = (root/'deploy/requirements-pc.txt').read_text(encoding='utf-8')
        for name in SERVER_WHEEL_PACKAGES:
            match = re.search(r'^'+re.escape(name)+r'==([A-Za-z0-9_.+-]+)\s*$', source, re.M)
            if not match:
                raise ValueError('A selected server package is not pinned.')
            pins[name] = match.group(1)
        for path in OCR_REQUIREMENTS:
            selected = pinned_requirements(root/path, python_target)
            for name, version in selected.items():
                if name in pins and pins[name] != version:
                    raise ValueError('Selected requirement files have conflicting pins.')
                pins[name] = version
    return pins


def plan(pins, mode='remote', include_server=False):
    return {
        'schema': 1, 'kind': 'windows-desktop-readiness', 'mode': mode,
        'target': {'os': ['Windows 10 1809+', 'Windows 11'], 'architecture': 'x64',
                   'python': '3.12', 'minimum_build': WINDOWS_MIN_BUILD,
                   'app_languages': ['ko', 'en']},
        'packages': dict(sorted(pins.items())),
        'installation': {'desktop': True, 'native_local_server': False,
                         'cuda_or_models_bundled': False, 'administrator_required': False},
        'server_dependency_inspection': {
            'enabled': include_server, 'scope': 'selected_explicit_pins',
            'dependency_resolution': 'not_performed',
            'ocr_requirements': list(OCR_REQUIREMENTS) if include_server else [],
            'install_options': {'rapidocr': ['--no-deps']} if include_server else {},
        },
        'backend_gaps': list(BACKEND_GAPS),
        'manual_checks': [{'id': value, 'status': 'not_run'} for value in MANUAL_CHECKS],
        'native_windows_tested': False, 'publication_ready': False,
    }


def host_snapshot(pins):
    installed = {}
    for name in pins:
        try:
            installed[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            installed[name] = None
    windows_build = None
    vc = {}
    if sys.platform == 'win32':
        windows_build = sys.getwindowsversion().build
        for name in ('vcruntime140.dll', 'msvcp140.dll'):
            try:
                ctypes.WinDLL(name)
                vc[name] = True
            except OSError:
                vc[name] = False
    return {'platform': sys.platform, 'machine': platform.machine().lower(),
            'bits': struct.calcsize('P')*8, 'python': list(sys.version_info[:2]),
            'windows_build': windows_build, 'installed': installed, 'vc_runtime': vc}


def assess_host(host, pins, mode='remote'):
    issues = []
    if host.get('platform') != 'win32':
        issues.append('native_windows_required')
    if host.get('machine') not in ('amd64', 'x86_64') or host.get('bits') != 64:
        issues.append('windows_x64_python_required')
    if tuple(host.get('python', ())) != PYTHON_TARGET:
        issues.append('python312_required')
    build = host.get('windows_build')
    if not isinstance(build, int) or isinstance(build, bool) or build < WINDOWS_MIN_BUILD:
        issues.append('windows10_1809_or_windows11_required')
    for name, expected in pins.items():
        if host.get('installed', {}).get(name) != expected:
            issues.append('package_pin_mismatch:'+name)
    if not all(host.get('vc_runtime', {}).get(name) is True
               for name in ('vcruntime140.dll', 'msvcp140.dll')):
        issues.append('vc_runtime_missing')
    if mode == 'local':
        issues.append('native_windows_server_not_ported')
    return {'passed': not issues, 'issues': issues}


def runtime_probe(run=subprocess.run):
    """Probe Qt imports in a bounded child; do not dump loader paths or errors."""
    script = ('from PySide6 import QtCore, QtWidgets, QtMultimedia, QtWebEngineCore; '
              'print("EFANTAS_WINDOWS_QT_OK")')
    try:
        child = run([sys.executable, '-I', '-c', script], capture_output=True,
                    text=True, timeout=20, check=False)
        return child.returncode == 0 and child.stdout.strip() == 'EFANTAS_WINDOWS_QT_OK'
    except (OSError, subprocess.TimeoutExpired):
        return False


def compatible_wheel(filename):
    """Check CPython 3.12 / x64 wheel tags, including older stable ABI wheels."""
    if not isinstance(filename, str) or not filename.endswith('.whl'):
        return False
    parts = filename[:-4].rsplit('-', 3)
    if len(parts) != 4:
        return False
    _, python_tag, abi_tag, platform_tag = parts
    if 'win_amd64' not in platform_tag.split('.') and 'any' not in platform_tag.split('.'):
        return False
    for python in python_tag.split('.'):
        if python in ('py3', 'py312') and 'none' in abi_tag.split('.'):
            return True
        if python == 'cp312' and 'cp312' in abi_tag.split('.'):
            return 'win_amd64' in platform_tag.split('.')
        if re.fullmatch(r'cp3\d+', python) and 'abi3' in abi_tag.split('.'):
            if int(python[3:]) <= PYTHON_TARGET[1]:
                return 'win_amd64' in platform_tag.split('.')
    return False


def wheel_record(name, version, metadata):
    choices = []
    sources = []
    reviewed_source = REVIEWED_PYTHON_SDISTS.get((name, version))
    for row in metadata.get('urls', []):
        if (row.get('packagetype') == 'bdist_wheel' and not row.get('yanked')
                and compatible_wheel(row.get('filename'))):
            digest = row.get('digests', {}).get('sha256')
            if isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest):
                choices.append({'filename': row['filename'], 'sha256': digest})
        elif (reviewed_source and row.get('packagetype') == 'sdist'
              and not row.get('yanked')
              and row.get('filename') == reviewed_source['filename']
              and row.get('digests', {}).get('sha256') == reviewed_source['sha256']):
            sources.append(dict(reviewed_source))
    return {'package': name, 'version': version, 'available': bool(choices or sources),
            'wheel_available': bool(choices),
            'distribution_kind': ('wheel' if choices else
                                  'reviewed_python_sdist' if sources else 'unavailable'),
            'wheels': sorted(choices, key=lambda row: row['filename']),
            'source_distributions': sorted(sources, key=lambda row: row['filename']),
            'source_build_required': bool(sources and not choices),
            'native_windows_tested': False}


def query_wheels(pins, fetch=None):
    if fetch is None:
        def fetch(name, version):
            url = 'https://pypi.org/pypi/'+name+'/'+version+'/json'
            with urllib.request.urlopen(url, timeout=20) as response:
                return json.load(response)
    records = []
    for name, version in sorted(pins.items()):
        try:
            record = wheel_record(name, version, fetch(name, version))
        except (OSError, ValueError, urllib.error.URLError):
            record = {'package': name, 'version': version, 'available': False,
                      'wheel_available': False, 'distribution_kind': 'unavailable',
                      'wheels': [], 'source_distributions': [],
                      'source_build_required': False, 'native_windows_tested': False,
                      'reason': 'official_index_unreachable'}
        records.append(record)
    return {'source': 'official-pypi', 'scope': 'distribution_metadata_only',
            'downloads': 0, 'package_installations': 0, 'native_windows_tested': False,
            'wheel_only_passed': all(row['wheel_available'] for row in records),
            'source_build_required': [row['package'] for row in records
                                      if row['source_build_required']],
            'passed': all(row['available'] for row in records), 'packages': records}


def write_report(path, report):
    # Exclusive create preserves previous observations and any existing files.
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'check'))
    parser.add_argument('--mode', choices=('app', 'remote', 'local'), default='remote')
    parser.add_argument('--include-server', action='store_true',
                        help='Inspect selected server/OCR pins, not a native server install.')
    parser.add_argument('--query-index', action='store_true',
                        help='Query official PyPI wheel/reviewed-source metadata; no downloads.')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.output and args.output.exists():
        parser.error('Output exists. Use a new report filename.')
    pins = package_pins(include_server=args.include_server)
    report = plan(pins, args.mode, include_server=args.include_server)
    ok = True
    if args.action == 'check':
        host = host_snapshot(pins)
        assessment = assess_host(host, pins, args.mode)
        if assessment['passed'] and not runtime_probe():
            assessment['passed'] = False
            assessment['issues'].append('qt_modules_cannot_load')
        report['host'] = host
        report['host_check'] = assessment
        report['build_prerequisites_ready'] = assessment['passed']
        ok = assessment['passed']
    if args.query_index:
        report['wheel_index'] = query_wheels(pins)
        ok = ok and report['wheel_index']['passed']
    if args.output:
        write_report(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
