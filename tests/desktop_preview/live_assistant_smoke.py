"""Opt-in real provider test. Credentials stay in memory; no context or reply is logged.

Run only with the user's authorization to use this credential file and API billing.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_assistant_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2]

def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'deploy/desktop_preview'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--purpose', choices=['chat','analysis'], default='chat')
    parser.add_argument('--provider', choices=['openai','claude','gemini'], default='openai')
    parser.add_argument('--model')
    parser.add_argument('--tool-round', action='store_true')
    parser.add_argument('--auth-only', action='store_true', help='Disable all tools and send no app context; short synthetic message only.')
    args = parser.parse_args()
    if args.auth_only and args.tool_round:
        parser.error('--auth-only cannot enable tools')
    credentials = load('assistant_credentials')
    profile = credentials.read_profile(args.env_file, args.provider)
    key = profile['key']
    # read_profile reports only a model the file names; a key-only file falls back to the provider's default as in the app.
    model = args.model or profile['model'] or credentials.DEFAULT_MODELS.get(args.provider, '')
    if not model:
        raise SystemExit('Model ID is required (credential values not printed).')
    app = QCoreApplication([])
    protocol = load('assistant_protocol')
    if args.auth_only:
        protocol.APP_TOOLS = []
        protocol.MCP_TOOLS = {}
        protocol.SYSTEM = 'This is an API connection check. Reply with one short Korean sentence.'
        protocol.context = lambda raw: {}
    # No parent window, API origin or MCP connection: never reads a running workspace.
    client = load('assistant_api').AssistantClient(protocol, load('assistant_mcp').McpReader)
    states = []
    client.stateChanged.connect(lambda raw: states.append(json.loads(raw)))
    client.configure(args.provider, model, key)
    client.selectPurpose(args.purpose)
    started = time.monotonic()
    prompt = (_KO['text_001'] if args.tool_round else _KO['text_002'])
    client.send(prompt, '{}' if args.auth_only else json.dumps({'page':'home','mode':'sample','connected':False}))
    while client.busy and time.monotonic()-started<100:
        app.processEvents()
        time.sleep(.01)
    passed = client.verified and not client.busy and any(m.get('role')=='assistant' for m in client.messages)
    passed = passed and (not args.tool_round or client.calls > 0)
    report = {'provider':args.provider,'model':model,'passed':passed,'elapsed_seconds':round(time.monotonic()-started,2),
              'transport':'production AssistantClient / native provider API', 'tool_calls':client.calls,'verified':client.verified,
              'credential_in_published_state':any(key in json.dumps(s) for s in states),
              'auth_only':args.auth_only,'backend_writes':False,'private_app_context_sent':False,'purpose':client.purpose,'analysis_uses_chat_profile':client.analysis_same}
    if not passed:
        report['notices'] = [m.get('text','').replace(key,'[redacted]') for m in client.messages if m.get('role')=='notice']
    client.close()
    report['credential_cleared_on_close'] = not client.key
    report['passed'] = passed and not report['credential_in_published_state'] and report['credential_cleared_on_close']
    profile.clear();key = None
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['passed'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
