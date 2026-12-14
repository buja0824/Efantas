"""Opt-in, paid API test: needs approval for the specific outbound data below.

Only a fixed synthetic red-car request, the synthetic traffic/car definition,
and public HF candidate identifiers go to OpenAI. No application/device catalog,
video, file contents or local paths are sent. The shelf is empty and temporary.
The env file supplies credentials/model only; its other values are never used.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_model_discovery_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import re
import shlex
import tempfile
import time
from types import SimpleNamespace
from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2]
REQUEST = _KO['text_001']
CATALOG = {'domains': [{'domain': 'synthetic_traffic', 'version': '1',
    'display_name': {'ko': _KO['text_002']}, 'targets': {'car': {'display_name': {'ko': _KO['text_003']}}}}]}


def load(name):
    spec = importlib.util.spec_from_file_location('live_discovery_' + name, ROOT/'deploy/desktop_preview'/f'{name}.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    values = {}
    for line in args.env_file.read_text().splitlines():
        match = re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(.*)$', line)
        if match and match[1] in ('OPENAI_API_KEY', 'OPENAPI_KEY', 'LLM_API_MODEL'):
            try: values[match[1]] = ' '.join(shlex.split(match[2], comments=True))
            except ValueError: pass
    key, model = values.get('OPENAI_API_KEY') or values.get('OPENAPI_KEY'), values.get('LLM_API_MODEL')
    if not key or not model: raise SystemExit('Configured OpenAI key/model missing; values not printed.')
    app = QCoreApplication([])
    with tempfile.TemporaryDirectory(prefix='efantas-discovery-live-') as tmp:
        assistant = SimpleNamespace(profiles={'chat': {'provider': 'openai', 'model': model, 'key': key}}, protocol=load('assistant_protocol'))
        client = load('model_discovery').ModelDiscovery(None, assistant, Path(tmp)/'empty-shelf.json', load('prompt_plan'))
        states, done = [], []
        client.stateChanged.connect(states.append)
        started = time.monotonic()
        client.search(REQUEST, CATALOG, {}, done.append)
        while not done and time.monotonic()-started < 140:
            app.processEvents(); time.sleep(.01)
        hf = sum(r['source'] == 'hf' for r in client.candidates)
        report = {'provider': 'openai', 'model': model, 'passed': bool(done) and client.llm_used and hf > 0 and not client.warnings,
            'llm_used': client.llm_used, 'hf_candidates': hf, 'warnings': client.warnings,
            'seconds': round(time.monotonic()-started, 2), 'credential_in_state': any(key in s for s in states),
            'backend_access': False, 'weight_downloads': False, 'request': REQUEST, 'catalog': 'fixed synthetic traffic/car'}
        client.close()
        report['profile_cleared'] = client.profile is None
        report['passed'] &= not report['credential_in_state'] and report['profile_cleared']
        assistant.profiles.clear(); values.clear(); key = None
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
