"""Package a clean, native Windows build with Inno Setup 6.3+.

This installer currently installs only the desktop controller. A native Windows
backend installer is a separate work item; no CUDA, SSH keys or models are added.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

try:
    from public_snapshot import source_identity
except ModuleNotFoundError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location('public_snapshot', Path(__file__).with_name('public_snapshot.py'))
    _snapshot = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_snapshot)
    source_identity = _snapshot.source_identity

ROOT = Path(__file__).resolve().parents[3]

import importlib.util as _installer_import
_locale_spec = _installer_import.spec_from_file_location('efantas_installer_locale', Path(__file__).with_name('installer_locale.py'))
_installer_locale = _installer_import.module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_installer_locale)


WINDOWS_MESSAGES = {'AppOnly': 'p5.packaging.windows.dd004efc49a6ec', 'CreateShortcut': 'p5.packaging.windows.725e48a3523596', 'OpenApp': 'p5.packaging.windows.81fadd8ebb139e', 'LanguageNote': 'p5.packaging.windows.5727b098ba6757', 'LanguageSaveError': 'p5.packaging.windows.efca2b1b824e35'}

def localized_script():
    template = Path(__file__).with_name('windows.iss').read_text(encoding='utf-8')
    marker = '; @EFANTAS_KOREAN_CUSTOM_MESSAGES@'
    if template.count(marker) != 1:
        raise ValueError('The Windows installer language marker is missing or duplicated.')
    lines = ['korean.' + label + '=' + _installer_locale.text(key) for label, key in WINDOWS_MESSAGES.items()]
    if any('\n' in value or '\r' in value for value in lines):
        raise ValueError('Invalid Windows installer language value.')
    return '#define LocalizedInstallerData 1\n' + template.replace(marker, '\n'.join(lines))



def check_bundle_assets(bundle):
    """Reject a renamed/non-x64 executable and missing Inno Setup assets."""
    bundle = Path(bundle)
    executable = bundle/'dist/EfantasDesktop/EfantasDesktop.exe'
    with executable.open('rb') as stream:
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b'MZ':
            raise ValueError('The desktop executable is not a native Windows PE file.')
        offset = int.from_bytes(header[60:64], 'little')
        if not 64 <= offset <= 1024 * 1024:
            raise ValueError('Invalid Windows executable header.')
        stream.seek(offset)
        pe = stream.read(6)
    if pe[:4] != b'PE\x00\x00' or pe[4:] != b'\x64\x86':
        raise ValueError('A native x64 Windows executable is required.')
    for relative in ('_internal/desktop-ui/assets/app-icon.ico',
                     '_internal/licenses/Efantas/LICENSE'):
        if not (bundle/'dist/EfantasDesktop'/relative).is_file():
            raise ValueError('The Windows bundle is missing an installer asset.')


def check_compiler_assets(compiler):
    """Check the official English/Korean files before invoking Inno Setup."""
    folder = Path(compiler).resolve().parent
    if not Path(compiler).is_file():
        raise ValueError('The selected ISCC.exe is missing.')
    if not (folder/'Default.isl').is_file():
        raise ValueError('Inno Setup Default.isl is missing. Repair the official installation.')
    if not (folder/'Languages/Korean.isl').is_file():
        raise ValueError('Inno Setup Korean.isl is missing. Repair the official 6.3+ installation.')


def sha256_file(path):
    """Hash large installers in bounded memory, including on Python 3.10."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iscc', help='Path to the installed Inno Setup ISCC.exe')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--public', action='store_true', help='Require a checked public app bundle (default)')
    mode.add_argument('--internal', action='store_true', help='Local development installer; do not publish')
    args = parser.parse_args()
    if sys.platform != 'win32': parser.error('Build the Windows app and installer on Windows.')
    bundle, output = args.bundle.resolve(), args.output.resolve()
    info = json.loads((bundle / 'build-info.json').read_text(encoding='utf-8'))
    if (info.get('platform') != 'win32' or info.get('architecture', '').lower() not in ('amd64', 'x86_64')
            or info.get('source_dirty') is not False):
        parser.error('A clean native Windows x64 bundle is required.')
    if info.get('distribution') != ('internal' if args.internal else 'public'):
        parser.error('Installer distribution must match the app bundle; public is the default.')
    if not args.internal:
        review = json.loads((bundle/'frozen-code-review.json').read_text(encoding='utf-8'))
        if review.get('passed') is not True:
            parser.error('Public installer needs a passed frozen-code review.')
        from audit_frozen import inspect_bundle
        if not inspect_bundle(bundle/'dist/EfantasDesktop', forbidden_bytes=(str(Path.home()).encode(),))['passed']:
            parser.error('Public app files changed or contain private build paths.')
    version = info.get('version', '')
    if not re.fullmatch(r'\d+\.\d+\.\d+', version): parser.error('Invalid app version.')
    try:
        origin = source_identity(ROOT)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    head = origin['source_commit']
    if head != info.get('source_commit') or origin['source_dirty']:
        parser.error('Installer and clean desktop source must share the same commit.')
    try:
        check_bundle_assets(bundle)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    compiler = args.iscc or shutil.which('ISCC.exe')
    if not compiler: parser.error('Install Inno Setup 6.3+ and provide --iscc.')
    try:
        check_compiler_assets(compiler)
    except ValueError as error:
        parser.error(str(error))
    exe = output / f'EfantasDesktop-{version}-windows-x64-setup.exe'
    if exe.exists(): parser.error('Existing installer preserved. Choose a new output directory.')
    if (output/'windows-installer-readiness.json').exists():
        parser.error('Existing readiness report preserved. Choose a new output directory.')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='efantas-windows-installer-') as directory:
        script = Path(directory) / 'windows.iss'
        script.write_text(localized_script(), encoding='utf-8')
        subprocess.run([compiler, '/Qp', '/O'+str(output), '/DBundleDir='+str(bundle), '/DAppVersion='+version,
                        str(script)], check=True)
    digest = sha256_file(exe)
    exe.with_suffix('.exe.sha256').write_text(digest+'  '+exe.name+'\n', encoding='utf-8')
    # A native compiler result is not an install/run test or a publication review.
    readiness = {'schema': 1, 'version': version, 'source_commit': head,
                 'architecture': 'x64', 'installer_sha256': digest,
                 'components': ['desktop'], 'native_local_server_included': False,
                 'native_install_tested': False, 'publication_ready': False,
                 'signed': False, 'languages': ['ko', 'en']}
    (output/'windows-installer-readiness.json').write_text(
        json.dumps(readiness, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'installer':str(exe), 'sha256':digest, 'source':head,
                      'signed':False, 'publication_ready':False,
                      'native_local_server_included':False}))


if __name__ == '__main__': main()
