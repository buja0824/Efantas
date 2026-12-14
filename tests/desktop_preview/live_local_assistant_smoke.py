"""Opt-in real local assistant journey. No external API or analysis execution.

Uses the server's already installed model; records only counts and contract facts.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_local_assistant_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time
from types import SimpleNamespace

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QWidget

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    args = argparse.ArgumentParser()
    args.add_argument('--api', required=True)
    args.add_argument('--output', type=Path, required=True)
    options = args.parse_args()
    origin = load('read_api').api_origin(options.api)
    app = QApplication.instance() or QApplication([])
    class Api(QObject):
        connectionChanged = Signal(str)
        def __init__(self):
            super().__init__()
            self.origin, self.running, self.transport_available = origin, True, True
        def _get(self, path, callback, **_):
            callback(False, '{}', 404)
    parent = QWidget()
    parent.api_client = Api()
    parent.photo_tasks = SimpleNamespace(state={})
    module, protocol = load('assistant_api'), load('assistant_protocol')
    client = module.AssistantClient(protocol, load('assistant_mcp').McpReader, parent, api_origin=origin)
    record = {'transport': 'production native local assistant / real server model', 'checks': [], 'requests': []}
    original = module._local.payload
    def payload(*values, **kwargs):
        body, history, pruned = original(*values, **kwargs)
        record['requests'].append({'purpose': body['purpose'], 'tool_choice': body['tool_choice']['type'],
                                   'messages': len(body['messages']), 'tools': len(body['tools']),
                                   'utf8_bytes': len(module._local.compact(body).encode()), 'pruned': pruned,
                                   'external_auth': False})
        return body, history, pruned
    module._local.payload = payload
    def wait(check, seconds=195):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if check():
                return
            time.sleep(.01)
        raise RuntimeError('local journey timed out')
    def check(name, passed, **details):
        record['checks'].append({'name': name, 'passed': bool(passed), **details})
    try:
        client.refreshLocalAssistant()
        wait(lambda: client.local_state.get('state') != 'checking', 15)
        check('local capability ready', client.local_state.get('ready'), state=client.local_state.get('state'))
        if not client.local_state.get('ready'):
            raise RuntimeError('local model not ready; no automatic fallback or installation')
        parent.photo_tasks.state['server_instance_id'] = client.local_state['server_instance_id']
        # Native checkboxes are user choice; merely opening the local tab sends no message.
        module._setup.Discovery.start = lambda *_: None
        client.openLocalSettings()
        wait(lambda: client.local_state.get('state') != 'checking', 15)
        check('opening local settings does not select chat', not client.local_profiles and not record['requests'])
        for name in ('local-assistant-chat', 'local-assistant-analysis'):
            client.dialog.findChild(QCheckBox, name).setChecked(True)
        client.dialog.findChild(QPushButton, 'local-assistant-connect').click()
        check('native keyless local scope selection', client.provider == 'local' and client.configured() and not client.key)
        client.dialog.accept()
        for purpose, question in [('chat', _KO['text_001']),
                                  ('analysis', _KO['text_002'])]:
            client.selectPurpose(purpose)
            start = time.monotonic()
            client.send(question, json.dumps({'page': 'photo-tasks', 'mode': 'api', 'connected': True}))
            wait(lambda: not client.busy)
            check(f'{purpose} real local answer', client.verified and any(row['role'] == 'assistant' for row in client.messages),
                  rounds=client.rounds, calls=client.calls, proposals=len(client.proposals), seconds=round(time.monotonic()-start, 3))
            check(f'{purpose} proposals do not execute', client.mcp.process is None)
        check('all requests limited and local', all(row['utf8_bytes'] <= 65536 and row['tools'] == 4 for row in record['requests']))
        check('proposal-only follow-up ends with none', any(row['tool_choice'] == 'none' for row in record['requests']))
    except Exception as exc:
        check('journey completed', False, error_type=type(exc).__name__)
    finally:
        client.close()
        parent.close()
        app.processEvents()
        record['passed'] = all(row['passed'] for row in record['checks'])
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(json.dumps(record, ensure_ascii=False, indent=2))
        print(json.dumps(record, ensure_ascii=False))
    return 0 if record['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
