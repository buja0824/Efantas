"""Actual local environment discovery and MCP handshake, without LLM/API credentials.

Only initializes MCP and lists its tools. Does not call the backend or an LLM.
Use --bundle to inspect a moved/frozen app's paths without running it as Python.
Needs a Python 3.10+ with mcp and requests that discovery can find. Under a temporary HOME the
server's ~/.efantas/venv is out of sight: name it with EFANTAS_VENV=<that venv>, a path discovery reads.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'assistant_setup_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import socket
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'deploy/desktop_preview'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--bundle', type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    # The MCP program asks its server for /api/v1/languages when it starts. Its server here is a loopback port
    # this smoke holds bound but not listening: the ask is refused at once and never reaches a running
    # Efantas server (such as the user's on 8790).
    no_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    no_server.bind(('127.0.0.1', 0))
    client = load('assistant_api').AssistantClient(load('assistant_protocol'), load('assistant_mcp').McpReader,
        api_origin='http://127.0.0.1:%d' % no_server.getsockname()[1],
        setup_path=args.out/'profile/assistant-mcp.json')
    original = client.__class__.__init__.__globals__['_setup'].candidates
    if args.bundle:
        module = client.__class__.__init__.__globals__['_setup']
        module.candidates = lambda **kw: original(**kw, frozen=True, executable=args.bundle,
            module_file=args.bundle.parent/'_internal/assistant_setup.py')
    checks = []
    started = time.monotonic()
    done = False
    phase = 'discover'
    ticks = 0

    def finish(ok, error=''):
        nonlocal done
        if done:
            return
        done = True
        timer.stop()
        paths = client.mcp_paths
        client.close()
        summary = dict(ok=ok, checks=checks, error=error, elapsed_s=round(time.monotonic()-started, 2),
            event_loop_ticks=ticks, paths=paths, bundle=str(args.bundle) if args.bundle else None,
            paid_api_calls=0, backend_tool_calls=0)
        (args.out/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
        print(json.dumps(summary, ensure_ascii=False))
        app.exit(0 if ok else 1)

    def poll():
        nonlocal phase, ticks
        ticks += 1
        if time.monotonic()-started > 35:
            finish(False, 'discovery/handshake timed out: ' + (client.dialog.findChild(QLabel,'mcp-setup-status').text() if client.dialog else client.mcp.status))
            return
        if phase == 'discover':
            dialog = client.dialog
            status = dialog.findChild(QLabel,'mcp-setup-status').text()
            if _KO['text_001'] not in status:
                return
            paths = tuple(dialog.findChild(QLineEdit,name).text() for name in ('mcp-python','mcp-script'))
            checks.append(dict(name='native dialog discovered local paths', ok=all(paths)))
            checks.append(dict(name='discovery did not start MCP or save paths',
                               ok=client.mcp.process is None and not client.path_store.path.exists()))
            dialog.grab().save(str(args.out/'connection-auto.png'))
            dialog.reject()
            # Explicit test action, no API profile/key. Initialization/tools-list only.
            client.mcp_paths = paths
            phase = 'handshake'
            client.mcp.start(*paths, client.origin)
        elif client.mcp.status == _KO['text_002']:
            checks.append(dict(name='real MCP initialized with allowed read tools',
                               ok=client.mcp.tools == {'get_status','get_stats','query_logs'}))
            checks.append(dict(name='successful paths persisted', ok=client.path_store.read() == client.mcp_paths))
            finish(all(c['ok'] for c in checks))
        elif client.mcp.process is None:
            finish(False, client.mcp.status)

    timer = QTimer()
    timer.timeout.connect(poll)
    client.openSettings()
    timer.start(50)
    result = app.exec()
    client.close()
    no_server.close()
    return result


if __name__ == '__main__':
    raise SystemExit(main())
