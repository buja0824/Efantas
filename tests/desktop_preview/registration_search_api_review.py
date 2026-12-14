"""Bounded registration and search API review; temporary cards and mocked execution only.

Prints observed contract violations, not a passing regression-test count.
No HTTP server, model download, subprocess, or real runner is used by the fixture.
"""
import asyncio
import copy
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile
import threading
from unittest.mock import patch

from sample_server import ROOT, SampleServer


class Request:
    def __init__(self, body):
        self.body = body

    async def json(self):
        return copy.deepcopy(self.body)


def response(value):
    if isinstance(value, dict):
        return 200, value
    return value.status_code, json.loads(value.body)


def ready(event):
    if not event.wait(5):
        raise RuntimeError('Review fixture did not reach the expected boundary')


def parent_change(ops):
    import model_test
    parent_id = 'hf:sample/leaf-attributes'
    parent = ops.R.load(parent_id)
    parent.update(license=None, license_tier='blocked')
    ops.R.save(parent)
    source = ops.R.new_card(source='hf', name='sample/review-child', license='mit',
                            family='clip', task='zero-shot-image-classification')
    body = {'source': 'hf', 'name': source['name'], 'declared': {'parent_card': parent_id}}
    with (patch.object(ops, '_resolve_source', lambda *_: copy.deepcopy(source)),
          patch.object(model_test, 'check_hf', lambda _card: [])):
        before = ops._registration_prepare(body)
        parent.update(license='mit', license_tier='production')
        ops.R.save(parent)
        after = ops._registration_prepare(body)
        code, result = response(asyncio.run(ops.api_model_register(Request({
            **body, 'command_id': 'review-parent-change', 'prepare_token': before['prepare_token']}))))
    saved = ops.R.load(source['card_id'])
    changed = before['effective']['license_tier'] != after['effective']['license_tier']
    return {'reproduced': changed and before['prepare_token'] == after['prepare_token']
            and code == 200 and result.get('created') is True,
            'token_unchanged': before['prepare_token'] == after['prepare_token'],
            'confirmed_tier': before['effective']['license_tier'],
            'recomputed_tier': after['effective']['license_tier'],
            'register_http': code, 'saved_tier': saved.get('license_tier') if saved else None}


def rejected_options(ops):
    ops.SEARCH['generation'] = 7
    ops.STATE['search'] = {'generation': 7, 'status': 'running', 'request': 'current'}
    with patch.object(ops.CFG, 'source', 'accepted=0'), patch.object(ops.CFG, 'max_fps', 15):
        code, _ = response(asyncio.run(ops.api_search(Request({
            'request': 'rejected', 'source': 'rejected=1', 'max_fps': 2,
            'expected_generation': 6, 'command_id': 'review-stale-options'}))))
        return {'reproduced': code == 409 and ops.CFG.source == 'rejected=1' and ops.CFG.max_fps == 2,
                'http': code, 'generation': ops.SEARCH['generation'],
                'current_request': ops.STATE['search']['request'],
                'source_after_rejection': ops.CFG.source, 'max_fps_after_rejection': ops.CFG.max_fps}


def worker_interleaving(ops, root, stop_during_compile):
    """Hold one real worker at compile or remote-start; let the other action finish."""
    entered, release = threading.Event(), threading.Event()
    finished = {name: threading.Event() for name in ('old', 'new')}
    starts = []
    stops = []
    original_deploy = ops._deploy

    def compile_request(request, **_kwargs):
        if request == 'old' and stop_during_compile:
            entered.set()
            ready(release)
        return {**copy.deepcopy(ops.SAMPLE_SPEC), 'request': request, 'query_id': request}

    def start_remote(_host, npz_name, *_args, **_kwargs):
        if npz_name == 'query_old.npz' and not stop_during_compile:
            entered.set()
            ready(release)
        starts.append(npz_name)
        return ['fixture-runner']

    def worker(request, *args):
        try:
            original_deploy(request, *args)
        finally:
            finished[request].set()

    ops.STATE['search'] = None
    ops.SEARCH['generation'] = 0
    ops.COMMANDS.clear()
    ops.RUNNER.update(gen=0, query_id=None, started_at=None, channels=None)
    with ExitStack() as patches:
        for obj, name, value in (
            (ops.CFG, 'no_edge', False), (ops.CFG, 'source', 'fixture=0'),
            (ops, 'QUERY_DIR', root), (ops.cq, 'compile_request', compile_request),
            (ops, 'build_embeddings', lambda _spec: {}), (ops, '_capability', lambda _spec: None),
            (ops, '_attach_aux', lambda *_args: None), (ops, '_config_rev', lambda: 'fixture'),
            (ops.orch, 'scp', lambda *_args: None), (ops.orch, 'ensure_sllm', lambda *_args: None),
            (ops.orch, 'stop_remote_search', lambda *_args: stops.append('stop')),
            (ops.orch, 'start_remote_channels', start_remote), (ops, '_deploy', worker),
        ):
            patches.enter_context(patch.object(obj, name, value))
        started_new = False
        try:
            old_code, old = response(asyncio.run(ops.api_search(Request({
                'request': 'old', 'command_id': 'review-old', 'expected_generation': 0}))))
            ready(entered)
            if stop_during_compile:
                action_code, _ = response(asyncio.run(ops.api_stop()))
                status_after_action = ops.STATE['search']['status']
            else:
                action_code, _ = response(asyncio.run(ops.api_search(Request({
                    'request': 'new', 'command_id': 'review-new', 'expected_generation': old['generation']}))))
                started_new = action_code == 200
                if started_new:
                    ready(finished['new'])
                status_after_action = ops.STATE['search']['status']
        finally:
            release.set()
            ready(finished['old'])
            if started_new:
                ready(finished['new'])
        _, command = response(asyncio.run(ops.api_command_result('review-old')))
        search = copy.deepcopy(ops.STATE['search'])
        runner = copy.deepcopy(ops.RUNNER)
    reproduced = (status_after_action == 'stopped' and search['status'] == 'running' and bool(starts)
                  if stop_during_compile else
                  starts == ['query_new.npz', 'query_old.npz'] and runner['query_id'] == 'old'
                  and command['state'] == 'done' and command.get('query_id') == 'new')
    return {'reproduced': reproduced, 'start_http': old_code, 'action_http': action_code,
            'status_after_action': status_after_action, 'final_status': search['status'],
            'final_search_query': search['query_id'], 'final_runner_query': runner['query_id'],
            'runner_start_order': starts, 'stop_calls': len(stops),
            'old_command_state': command['state'], 'old_command_query': command.get('query_id'),
            'old_command_generation': command.get('generation')}


def main():
    # Obtain the commit before installing SampleServer's process/network audit guard.
    baseline = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    root = Path(tempfile.mkdtemp(prefix='efantas-registration-search-review-'))
    fixture = SampleServer(root / 'data')
    fixture.seed_models()
    ops = fixture.ops
    findings = {
        'registration_parent_change': parent_change(ops),
        'rejected_search_changes_options': rejected_options(ops),
        'stop_during_compile': worker_interleaving(ops, root / 'stop-queries', True),
        'overlapping_runner_start': worker_interleaving(ops, root / 'overlap-queries', False),
    }
    report = {'api_baseline': baseline, 'findings': findings,
              'blocked_external_attempts': fixture.blocked, 'real_device_calls': False,
              'hf_calls': False, 'temporary_root': str(root)}
    (root / 'review.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
