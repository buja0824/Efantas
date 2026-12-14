#!/usr/bin/env python3
"""Run the real release app-only installer in an isolated offline container.

No source edits, fake installers, HOME override, backend installation or remote
API calls. Run under Docker --network none with the release at /release.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'installer_artifact_smoke.json').read_text(encoding='utf-8'))


from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time


RELEASE = Path('/release')
REPORT = RELEASE/'checks/ubuntu22-installer.json'


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            result.update(block)
    return result.hexdigest()


def run(command, environment, timeout):
    """Bound and stop only the process group started for this individual step."""
    start = time.monotonic()
    child = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True,
                             encoding='utf-8', errors='replace', start_new_session=True)
    expired = False
    try:
        output, _ = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        expired = True
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            output, _ = child.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            output, _ = child.communicate(timeout=3)
    return {'exit_code': child.returncode, 'timed_out': expired,
            'duration_s': round(time.monotonic()-start, 3)}, output


def main():
    if REPORT.exists():
        print('Existing installer report preserved; choose a fresh release.', file=sys.stderr)
        return 2
    if Path('/.dockerenv').is_file() is False:
        print('This check must run in a disposable Docker container.', file=sys.stderr)
        return 2
    build = json.loads((RELEASE/'build-info.json').read_text(encoding='utf-8'))
    version = build.get('version', '')
    if not isinstance(version, str) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        print('Release version must be a numeric semantic version.', file=sys.stderr)
        return 2
    installer = RELEASE/('installer/EfantasDesktop-'+version+'-linux-x86_64.run')
    report = {'schema': 1, 'kind': 'real-linux-installer-smoke', 'version': version,
              'container': 'ubuntu22.04', 'actual_desktop_tested': False,
              'native_windows_tested': False, 'mode': 'app-only-offline',
              'started_at': datetime.now(timezone.utc).isoformat(),
              'passed': False, 'steps': [], 'checks': [],
              'user_data_preserved_before_fixture_cleanup': False,
              'fixture_cleanup': False}
    work = None

    def check(name, value):
        report['checks'].append({'name': name, 'passed': bool(value)})
        if not value:
            raise RuntimeError('Failed check: '+name)

    def step(name, command, environment, timeout):
        result, output = run(command, environment, timeout)
        result.update(name=name, passed=result['exit_code'] == 0 and not result['timed_out'])
        report['steps'].append(result)
        print(json.dumps({'step': name, **result}, ensure_ascii=False), flush=True)
        if not result['passed']:
            # The local installer is synthetic-path-only. Print bounded diagnostics
            # to Docker output, never add raw logs/paths to the release report.
            print(output[-4000:], file=sys.stderr, flush=True)
            raise RuntimeError('Command failed: '+name)
        return output

    try:
        check('network namespace has only loopback',
              all(name == 'lo' for _, name in socket.if_nameindex()))
        os_release = Path('/etc/os-release').read_text(encoding='utf-8')
        check('Ubuntu 22.04 container', 'ID=ubuntu' in os_release and 'VERSION_ID="22.04"' in os_release)
        check('real installer available', installer.is_file())
        check('clean public final source identity', build.get('version') == version
              and build.get('platform') == 'linux' and build.get('distribution') == 'public'
              and build.get('source_dirty') is False
              and bool(re.fullmatch(r'[0-9a-f]{40}', build.get('source_commit', ''))))
        report['source_commit'] = build['source_commit']
        expected = installer.with_suffix('.run.sha256').read_text().split()[0]
        actual = digest(installer)
        check('installer sidecar SHA-256 matches', actual == expected and len(expected) == 64)
        report['installer_sha256'] = actual

        work = Path(tempfile.mkdtemp(prefix='efantas-installer-smoke-', dir='/tmp'))
        prefix = work/_KO['text_001']
        profile = work/'isolated-profile'
        profile.mkdir()
        environment = dict(os.environ)
        # Never override HOME. Custom --prefix keeps launchers and the install
        # index in this fixture; XDG and --data-dir isolate the actual Qt profile.
        for key, relative in (('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'),
                              ('XDG_CACHE_HOME', 'cache'), ('XDG_RUNTIME_DIR', 'runtime')):
            folder = work/relative
            folder.mkdir(mode=0o700)
            environment[key] = str(folder)
        environment.update(QT_QPA_PLATFORM='offscreen', QT_OPENGL='software',
                           LIBGL_ALWAYS_SOFTWARE='1', QTWEBENGINE_DISABLE_SANDBOX='1',
                           QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox',
                           LC_ALL='C.UTF-8', LANG='C.UTF-8')
        for key in ('PYTHONPATH', 'PYTHONHOME', 'LD_PRELOAD', 'LD_LIBRARY_PATH',
                    'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'):
            environment.pop(key, None)
        root = prefix/'releases'/version
        executable = root/'app/EfantasDesktop/EfantasDesktop'
        receipt = root/'installation.json'
        menu = root/'applications/efantas-desktop.desktop'
        remove_menu = root/'applications/efantas-uninstall.desktop'
        command = ['bash', str(installer), '--app-only', '--prefix', str(prefix)]
        step('real app-only install with English language', command + ['--language', 'en'], environment, 180)
        language_seed = work/'data/Efantas/DesktopPreview/installer-language.json'
        check('real installer records the selected first-run language',
              json.loads(language_seed.read_text(encoding='utf-8')) == {'version': 1, 'language': 'en'})
        language_digest = digest(language_seed)
        data = json.loads(receipt.read_text(encoding='utf-8'))
        check('custom app-only receipt, no server packages installed',
              data.get('app') is True and data.get('custom') is True
              and data.get('servers') == {} and not data.get('common'))
        check('installed executable, logo and both launchers registered',
              executable.is_file() and os.access(executable, os.X_OK)
              and (executable.parent/'_internal/desktop-ui/assets/app-icon.png').is_file()
              and menu.is_file() and remove_menu.is_file()
              and 'Exec="'+str(executable)+'"' in menu.read_text())
        indexes = list((prefix/'installations').glob('*.json'))
        check('installation index stays in custom prefix', len(indexes) == 1
              and json.loads(indexes[0].read_text()) == {'root': str(root)})
        installed_build = json.loads((root/'app/build-info.json').read_text())
        check('installed bundle matches final source', installed_build == build)
        original_executable = digest(executable)
        payload_marker = (root/'.payload-sha256').read_text()
        backend_source = root/'Project_Efantas/deploy/install_pc.sh'
        source_before = digest(backend_source)
        sentinels = {
            'app settings': profile/'user-preservation.json',
            'models': root/'components/local/models/preservation.fixture',
            'video': root/'components/local/videos/preservation.fixture',
            'events': root/'components/local/events/preservation.fixture',
            'credentials': root/'components/local/private-config/preservation.fixture',
        }
        fingerprints = {}
        for name, path in sentinels.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('Synthetic preservation fixture: '+name+'\n', encoding='utf-8')
            fingerprints[name] = digest(path)

        step('same-version real app-only reinstall', command, environment, 180)
        check('reinstall without a language option preserves the English seed',
              digest(language_seed) == language_digest)
        check('same-version executable and payload identity preserved',
              digest(executable) == original_executable
              and (root/'.payload-sha256').read_text() == payload_marker)
        check('same-version reinstall preserves user data',
              all(path.is_file() and digest(path) == fingerprints[name]
                  for name, path in sentinels.items()))
        bundle_report = work/'installed-bundle-check.json'
        step('installed frozen offline bundle check',
             [str(executable),
              '--data-dir', str(profile), '--check-bundle', str(bundle_report)],
             environment, 90)
        offline = json.loads(bundle_report.read_text(encoding='utf-8'))
        check('frozen version and offline bundle assertions pass',
              offline.get('passed') is True and offline.get('version') == version
              and offline.get('frozen') is True and offline.get('mode') == 'offline'
              and bool(offline.get('checks'))
              and all(row.get('ok') is True for row in offline['checks']))
        report['frozen_bundle'] = {key: offline[key] for key in ('version', 'frozen', 'mode', 'passed')}
        report['frozen_bundle']['checks'] = [{'name': row['name'], 'passed': row['ok']}
                                            for row in offline['checks']]

        step('installed app-only uninstaller',
             ['bash', str(root/'uninstall.sh'), '--remove', 'app', '--yes'], environment, 30)
        after = json.loads(receipt.read_text())
        check('app executable and owned launchers removed', not (root/'app').exists()
              and not menu.exists() and not remove_menu.exists()
              and after.get('app') is False and after.get('servers') == {})
        check('settings models video events and credential fixtures preserved',
              all(path.is_file() and digest(path) == fingerprints[name]
                  for name, path in sentinels.items()))
        check('real app removal preserves the first-run language',
              digest(language_seed) == language_digest)
        check('backend source and install receipt preserved', backend_source.is_file()
              and digest(backend_source) == source_before and receipt.is_file())
        report['user_data_preserved_before_fixture_cleanup'] = True
        report['passed'] = True
    except Exception as error:
        # Record assertion names and error classes, not arbitrary local values.
        report['failure_type'] = type(error).__name__
        report['failure_step'] = report['steps'][-1]['name'] if report['steps'] else 'prerequisites'
        print('Installer smoke did not pass: '+type(error).__name__, file=sys.stderr)
    finally:
        if work is not None:
            shutil.rmtree(work)
            report['fixture_cleanup'] = not work.exists()
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        report['passed'] = report['passed'] and report['fixture_cleanup']
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        with REPORT.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    print(json.dumps({'passed': report['passed'], 'steps': len(report['steps']),
                      'checks': len(report['checks']), 'fixture_cleanup': report['fixture_cleanup']}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
