"""Exercise the actual source/frozen entry against a disposable GET-only server."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]


def serve(out, missing_tasks):
    # The fixture's process/model/socket audit applies only inside this child.
    from sample_server import SampleServer
    fixture = SampleServer(out / 'data')
    fixture.seed_configuration()
    fixture.seed_tasks()
    fixture.seed_domains()
    if missing_tasks:
        fixture.task_responses['/api/tasks'] = (404, {}, 0)
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    try:
        fixture.start()
        (out / 'ready.json').write_text(json.dumps({'url': f'http://127.0.0.1:{fixture.port}'}))
        stopped.wait()
    finally:
        fixture.stop()
        (out / 'requests.json').write_text(json.dumps({'requests': fixture.requests, 'blocked': fixture.blocked}, indent=2))


def run(args):
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    app = [str(args.executable.resolve())] if args.executable else [sys.executable, str(ROOT / 'deploy/desktop_preview/launch.py')]
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu', QTWEBENGINE_DISABLE_SANDBOX='1')
    checks = []

    def invoke(name, flags):
        # --data-dir under the output folder: without it each check makes its own folder in TMPDIR and leaves it there
        with (out / (name + '.log')).open('w') as log:
            return subprocess.run(app + flags + ['--data-dir', str(out / (name + '-data'))], cwd=out, env=env,
                                  stdout=log, stderr=subprocess.STDOUT, timeout=105)

    offline_path = out / 'offline.json'
    result = invoke('offline', ['--check-bundle', str(offline_path)])
    offline = json.loads(offline_path.read_text())
    checks.append({'name': 'offline entry outside checkout', 'ok': result.returncode == 0 and offline['passed'] and offline['frozen'] == bool(args.executable)})
    if not args.executable:
        # The self-check requires the workflow to be drawn inside the dock: a copy of the app whose dock library throws on
        # import (the page then quietly keeps the old layout) must fail it, at that step.
        broken = Path(tempfile.mkdtemp(prefix='efantas-bundle-dock-'))
        try:
            for part in ('deploy/desktop_preview', 'deploy/ops_web/static', 'contracts'):
                shutil.copytree(ROOT / part, broken / part, ignore=shutil.ignore_patterns('__pycache__'))
            (broken / 'deploy/pc_tools').mkdir(parents=True)
            shutil.copy2(ROOT / 'deploy/pc_tools/llm_verified.json', broken / 'deploy/pc_tools/llm_verified.json')
            (broken / 'deploy/ops_web/static/desktop/vendor/dockview/dockview.js').write_text("throw new Error('dock library missing');\n")
            path = out / 'broken-dock.json'
            with (out / 'broken-dock.log').open('w') as log:
                # --data-dir inside the copy: the app's own folder goes with it (without it the check makes one in TMPDIR)
                result = subprocess.run([sys.executable, str(broken / 'deploy/desktop_preview/launch.py'), '--check-bundle', str(path),
                                         '--data-dir', str(broken / 'data')],
                                        cwd=out, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=105)
            report = json.loads(path.read_text()) if path.exists() else {}
            failed = [c['name'] for c in report.get('checks', []) if not c['ok']]
            checks.append({'name': 'a copy whose dock cannot load fails the self-check at the dock step',
                           'ok': result.returncode == 1 and report.get('passed') is False and 'bottom workflow opens in the dock' in failed,
                           'failed': failed})
        finally:
            shutil.rmtree(broken, ignore_errors=True)
    for option in ('--allow-server-tools', '--allow-stop', '--allow-search', '--allow-registration', '--allow-feedback', '--allow-promotion', '--allow-configuration', '--allow-model-deploy', '--allow-restore', '--allow-restart', '--sample-session', '--restore-session'):
        flags = ['--check-bundle', str(out / 'forbidden.json'), option]
        if option.endswith('session'):
            flags.append(str(out / 'absent-session.json'))
        else:
            flags += ['--api-url', 'http://127.0.0.1:1']
        result = invoke(option[2:], flags)
        checks.append({'name': 'reject ' + option, 'ok': result.returncode == 2 and not (out / 'forbidden.json').exists()})

    for name, missing in (('api', False), ('missing-tasks', True)):
        server_out = Path(tempfile.mkdtemp(prefix='efantas-bundle-server-'))
        try:
            command = [sys.executable, str(Path(__file__).resolve()), '--serve', '--out', str(server_out)]
            if missing:
                command.append('--missing-tasks')
            with (out / (name + '-server.log')).open('w') as log:
                server = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
                try:
                    deadline = time.monotonic() + 20
                    while not (server_out / 'ready.json').exists():
                        if server.poll() is not None or time.monotonic() > deadline:
                            raise RuntimeError('Fixture did not start; see ' + str(out / (name + '-server.log')))
                        time.sleep(.05)
                    origin = json.loads((server_out / 'ready.json').read_text())['url']
                    path = out / (name + '.json')
                    result = invoke(name, ['--check-bundle', str(path), '--api-url', origin])
                    report = json.loads(path.read_text())
                    if missing:
                        ok = result.returncode == 1 and not report['passed'] and any(c['name'] == 'tasks' and not c['ok'] for c in report['checks'])
                    else:
                        ok = result.returncode == 0 and report['passed'] and report['frozen'] == bool(args.executable) and report['mode'] == 'api-read-only'
                    checks.append({'name': name + ' entry and exit status', 'ok': ok})
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()
                audit = json.loads((server_out / 'requests.json').read_text())
                (out / (name + '-requests.json')).write_text(json.dumps(audit, indent=2))
                checks.append({'name': name + ' GET only and no external/model calls', 'ok': bool(audit['requests']) and all(method == 'GET' for method, _ in audit['requests']) and not audit['blocked']})
                if not missing:
                    paths = {path for _, path in audit['requests']}
                    checks.append({'name': 'bundle reaches the real catalog and configuration handlers', 'ok': {'/api/state', '/api/home', '/api/device', '/api/device/config', '/api/tasks', '/api/domains'} <= paths})
        finally:
            shutil.rmtree(server_out, ignore_errors=True)   # the fixture's folder; its request log is copied to out

    summary = {'passed': all(c['ok'] for c in checks), 'frozen': bool(args.executable), 'checks': checks}
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0 if summary['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--executable', type=Path, help='Frozen executable; omitted to check the source entry')
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--serve', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--missing-tasks', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        serve(args.out, args.missing_tasks)
        return 0
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
