"""Stable registration and execution ownership boundaries.

Actual API handlers and orchestrator start/stop helpers; synthetic HF metadata and
an in-memory SSH command interpreter only. No device, shell, or model is run.
This records observations, not a passing regression-test count.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'registration_search_followup_review.json').read_text(encoding='utf-8'))

import asyncio
import copy
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from unittest.mock import patch

from registration_search_api_review import Request, ready, response
from sample_server import ROOT, SampleServer


def fetched_time_change(ops):
    import model_test
    source = ops.R.new_card(source='hf', name='sample/stable-registration', license='mit',
                           family='clip', task='zero-shot-image-classification')
    source['provenance'] = {'library': 'transformers', 'fetched_at': '2026-09-16 10:00:00'}
    body = {'source': 'hf', 'name': source['name']}
    with (patch.object(ops, '_resolve_source', lambda *_: copy.deepcopy(source)),
          patch.object(model_test, 'check_hf', lambda _card: [])):
        before = ops._registration_prepare(body)
        source['provenance']['fetched_at'] = '2026-09-16 10:00:01'
        after = ops._registration_prepare(body)
        code, result = response(asyncio.run(ops.api_model_register(Request({
            **body, 'command_id': 'review-volatile-time', 'prepare_token': before['prepare_token']}))))
        saved_after_old_token = ops.R.load(source['card_id']) is not None
        control_code, control = response(asyncio.run(ops.api_model_register(Request({
            **body, 'command_id': 'review-stable-time', 'prepare_token': after['prepare_token']}))))

    def stable(card):
        card = copy.deepcopy(card)
        card.pop('registered_at', None)
        card['provenance'].pop('fetched_at', None)
        return card

    unchanged = stable(before['candidate']) == stable(after['candidate'])
    return {'reproduced': unchanged and code == 409 and not saved_after_old_token
            and control_code == 200 and control.get('created') is True,
            'semantic_candidate_unchanged': unchanged,
            'token_changed': before['prepare_token'] != after['prepare_token'],
            'changed_field': 'candidate.provenance.fetched_at',
            'register_http': code, 'recheck': result.get('recheck'),
            'saved_after_old_token': saved_after_old_token,
            'same_fetched_time_control_http': control_code,
            'same_fetched_time_control_created': control.get('created')}


class MemorySSH:
    """Interpret just the emitted launch/pkill/autostart commands, without a shell.

    The current helper's process regex is applied to synthetic command lines.
    This models successful SSH/process operations, not Jetson timing or watchdog.
    """
    def __init__(self):
        self.processes = {}
        self.autostart = None
        self.events = []
        self.next_pid = 100

    def __call__(self, _host, command, **_kwargs):
        pattern = re.search(r'pkill -INT -f "([^"]+)"', command)
        if pattern:
            killed = [pid for pid, args in self.processes.items() if re.search(pattern[1], args)]
            for pid in killed:
                del self.processes[pid]
            self.events.append({'action': 'stop', 'pattern': pattern[1], 'killed': killed})
            return _KO['text_001']
        if command.startswith('cat > ') and '/autostart.json' in command:
            self.autostart = json.loads(command.split("<<'EOF'\n", 1)[1].rsplit('\nEOF', 1)[0])
            self.events.append({'action': 'autostart', 'args': self.autostart['runner_args']})
            return ''
        if command.startswith('rm -f ') and command.endswith('/autostart.json'):
            self.autostart = None
            return ''
        launch = re.search(r'python3 -u (search_inference\.py .*?) > /tmp/search\.log', command)
        if launch:
            self.next_pid += 1
            self.processes[self.next_pid] = launch[1]
            self.events.append({'action': 'start', 'pid': self.next_pid, 'args': launch[1]})
            return 'started'
        raise AssertionError('Unexpected SSH command in follow-up fixture: ' + command)


def worker_interleaving(ops, runtime, root, same_query):
    entered, release = threading.Event(), threading.Event()
    finished = {name: threading.Event() for name in ('old', 'new')}
    worker_name = threading.local()
    remote = MemorySSH()
    original_deploy = ops._deploy

    def compile_request(request, **_kwargs):
        return {**copy.deepcopy(ops.SAMPLE_SPEC), 'request': request,
                'query_id': 'same' if same_query else request}

    def start_remote(*args, **kwargs):
        old = worker_name.value == 'old'
        if old and not same_query:
            entered.set()
            ready(release)
        result = runtime.start_remote_channels(*args, **kwargs)
        if old and same_query:
            entered.set()
            ready(release)
        return result

    def worker(request, *args):
        worker_name.value = request
        try:
            original_deploy(request, *args)
        finally:
            finished[request].set()

    ops.STATE['search'] = None
    ops.SEARCH.update(generation=0, last_bump=None)
    ops.COMMANDS.clear()
    ops.RUNNER.update(gen=0, query_id=None, started_at=None, channels=None)
    with ExitStack() as patches:
        for obj, name, value in (
            (ops.CFG, 'no_edge', False), (ops.CFG, 'source', 'fixture=0'),
            (ops, 'QUERY_DIR', root), (ops.cq, 'compile_request', compile_request),
            (ops, 'build_embeddings', lambda _spec: {}), (ops, '_capability', lambda _spec: None),
            (ops, '_attach_aux', lambda *_args: None), (ops, '_config_rev', lambda: 'fixture'),
            (ops.orch, 'scp', lambda *_args: None), (ops.orch, 'ensure_sllm', lambda *_args: None),
            (runtime, 'ssh', remote), (ops.orch, 'stop_remote_search', runtime.stop_remote_search),
            (ops.orch, 'start_remote_channels', start_remote), (ops, '_deploy', worker),
        ):
            patches.enter_context(patch.object(obj, name, value))
        started_new = False
        try:
            old_code, old = response(asyncio.run(ops.api_search(Request({
                'request': 'old', 'command_id': 'followup-old', 'expected_generation': 0}))))
            ready(entered)
            new_code, _ = response(asyncio.run(ops.api_search(Request({
                'request': 'new', 'command_id': 'followup-new', 'expected_generation': old['generation']}))))
            started_new = new_code == 200
            if started_new:
                ready(finished['new'])
            before_release = copy.deepcopy(remote.processes)
        finally:
            release.set()
            ready(finished['old'])
            if started_new:
                ready(finished['new'])
        _, old_result = response(asyncio.run(ops.api_command_result('followup-old')))
        _, new_result = response(asyncio.run(ops.api_command_result('followup-new')))
        search = copy.deepcopy(ops.STATE['search'])
    return {'reproduced': old_code == new_code == 200 and bool(before_release)
            and not remote.processes and search['status'] == 'running' and new_result['state'] == 'done',
            'start_http': [old_code, new_code], 'same_query_id': same_query,
            'old_pause': 'after_launch_before_return' if same_query else 'before_start_helper',
            'processes_before_old_resumes': before_release, 'processes_after': remote.processes,
            'public_status': search['status'], 'public_request': search['request'],
            'public_query': search['query_id'], 'old_command_state': old_result['state'],
            'new_command_state': new_result['state'], 'autostart_after': remote.autostart,
            'remote_events': remote.events}


def main():
    baseline = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    root = Path(tempfile.mkdtemp(prefix='efantas-registration-search-followup-'))
    fixture = SampleServer(root / 'data')
    fixture.seed_models()
    # Sample mode replaces remote helpers. Load a separate original module, then
    # replace only its SSH boundary; the fixture's global subprocess guard stays on.
    spec = importlib.util.spec_from_file_location('review_orchestrator', ROOT / 'deploy/pc_tools/orchestrator.py')
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    findings = {
        'registration_fetched_time': fetched_time_change(fixture.ops),
        'late_start_stops_new_runner': worker_interleaving(fixture.ops, runtime, root / 'late-queries', False),
        'same_query_cleanup_stops_new_runner': worker_interleaving(fixture.ops, runtime, root / 'same-queries', True),
    }
    report = {'api_baseline': baseline, 'findings': findings,
              'runtime_boundary': 'actual start/stop helpers; in-memory SSH interpreter',
              'blocked_external_attempts': fixture.blocked, 'real_device_calls': False,
              'hf_calls': False, 'temporary_root': str(root)}
    (root / 'review.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
