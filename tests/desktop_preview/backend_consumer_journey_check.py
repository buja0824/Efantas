"""Opt-in real backend consumer checks for the desktop contract.

Uses only the public CC0 reference photo and explicit llm=local requests. This
is an HTTP consumer check, not a GUI test or an OCR accuracy measurement. It
creates new input/task/run records and one app-fed session; only that session
is stopped. No existing records, model settings, or services are changed.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'backend_consumer_journey_check.json').read_text(encoding='utf-8'))


import argparse
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import requests


def condition_refs(expr):
    if not isinstance(expr, dict):
        return set()
    if expr.get('op') == 'condition':
        return {expr.get('condition_id')}
    return set().union(*(condition_refs(x) for x in expr.get('args', [])))


class Journey:
    def __init__(self, origin, fixture, output):
        self.origin, self.fixture, self.output = origin.rstrip('/'), fixture, output
        self.http = requests.Session()
        self.sid = None
        self.session = None
        self.checks = []
        self.raw = {}
        self.feeder_stop = threading.Event()
        self.feeder = None
        self.feed_error = None
        self.frames = 0

    def check(self, name, ok, **metrics):
        row = {'name': name, 'passed': bool(ok), **metrics}
        self.checks.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    def call(self, method, path, **kwargs):
        response = self.http.request(method, self.origin + path, timeout=180, **kwargs)
        packet = response.json()
        if self.sid and packet.get('server_instance_id') != self.sid:
            raise RuntimeError('server_instance_changed')
        if response.status_code >= 400:
            raise RuntimeError(str((packet.get('error') or {}).get('code') or 'http_error'))
        return packet['data']

    def interpret(self, name, text, input_id):
        before = time.monotonic()
        data = self.call('POST', '/api/v1/tasks', json={
            'text': text, 'input_id': input_id, 'llm': 'local'})
        self.raw[name + '-interpretation'] = data
        self.check(name + ': local interpretation saved', bool(data.get('task'))
                   and data.get('interpretation', {}).get('profile') == 'local',
                   seconds=round(time.monotonic() - before, 3),
                   conditions=len((data.get('task') or {}).get('conditions', [])))
        if not data.get('task'):
            raise RuntimeError('interpretation_did_not_create_task')
        return data['task']

    def plan(self, name, task):
        data = self.call('POST', '/api/v1/plans', json={'task_id': task['task_id']})
        self.raw[name + '-plan'] = data
        plan = data.get('plan')
        self.check(name + ': plan ready', bool(plan)
                   and (data.get('readiness') or plan.get('readiness') or {}).get('state') == 'ready')
        if not plan or (plan.get('readiness') or {}).get('state') != 'ready':
            raise RuntimeError('plan_not_ready')
        return plan

    def run(self, name, plan, *, expected_state='succeeded', expected_error=None):
        before = time.monotonic()
        data = self.call('POST', '/api/v1/runs', json={
            'plan_id': plan['plan_id'], 'expected_plan_revision': plan['plan_revision'],
            'command_id': 'consumer_' + uuid4().hex,
            'expected_server_instance_id': self.sid})
        run = data['run']
        deadline = time.monotonic() + 180
        while run['state'] not in ('succeeded', 'failed', 'cancelled', 'interrupted'):
            if time.monotonic() > deadline:
                raise RuntimeError('run_poll_timeout')
            time.sleep(.25)
            run = self.call('GET', '/api/v1/runs/' + run['run_id'])['run']
        self.raw[name + '-run'] = run
        self.raw[name + '-evidence'] = self.call('GET', '/api/v1/runs/' + run['run_id'] + '/evidence')
        code = (run.get('error') or {}).get('code')
        self.check(name + ': finished', run['state'] == expected_state
                   and (expected_error is None or code == expected_error), state=run['state'],
                   seconds=round(time.monotonic() - before, 3),
                   error_code=code, expected_state=expected_state)
        return run

    def evidence(self, name, run):
        rows = self.raw[name + '-evidence'].get('evidence', [])
        ids = set((run.get('result') or {}).get('evidence_ids', []))
        valid = [e for e in rows if e.get('run_id') == run['run_id']
                 and e.get('evidence_id') in ids and e.get('input_id') in run['input_ids']]
        byte_count = 0
        for row in valid:
            response = self.http.get(self.origin + '/api/v1/evidence/' + row['evidence_id'], timeout=60)
            response.raise_for_status()
            if response.content[:2] != b'\xff\xd8':
                raise RuntimeError('evidence_not_jpeg')
            byte_count += len(response.content)
            (self.output / (name + '-' + row['evidence_id'].rsplit('.', 1)[-1] + '.jpg')).write_bytes(response.content)
        self.check(name + ': bound evidence fetched', bool(valid), images=len(valid), bytes=byte_count)
        return valid

    @staticmethod
    def items(run, kind):
        return [i for i in (run.get('result') or {}).get('data', {}).get('items', []) if i.get('kind') == kind]

    def start_feed(self, jpeg):
        data = self.call('POST', '/api/v1/sessions', json={
            'kind': 'screen', 'source': {'from': 'app', 'label': 'Public CC0 contract check'},
            'fps': 5, 'buffer_s': 15, 'consent': {'capture': True},
            'expected_server_instance_id': self.sid, 'command_id': 'consumer_' + uuid4().hex})
        self.session = data['session']
        ingest = data['ingest']
        def feed():
            with requests.Session() as http:
                while not self.feeder_stop.is_set():
                    try:
                        response = http.post(self.origin + ingest['path'], data=jpeg,
                            headers={'Content-Type': 'image/jpeg', 'X-Efantas-Session-Token': ingest['token']}, timeout=15)
                        response.raise_for_status()
                        packet = response.json()
                        if packet.get('server_instance_id') != self.sid:
                            raise RuntimeError('server_instance_changed')
                        self.frames += int(packet['data'].get('accepted') is True)
                    except Exception:
                        self.feed_error = 'frame_feed_failed'
                        return
                    self.feeder_stop.wait(.25)
        self.feeder = threading.Thread(target=feed, name='cc0-consumer-feed', daemon=True)
        self.feeder.start()
        deadline = time.monotonic() + 10
        while self.frames < 5 and not self.feed_error and time.monotonic() < deadline:
            time.sleep(.1)
        self.check('session: public frames accepted', self.frames >= 5 and not self.feed_error)

    def stop_feed(self):
        self.feeder_stop.set()
        if self.feeder:
            self.feeder.join(16)

    def execute(self):
        self.output.mkdir(parents=True, exist_ok=True)
        packet = self.http.get(self.origin + '/api/v1/capabilities', timeout=30).json()
        self.sid = packet['server_instance_id']
        self.check('server: local 14B assistant runtime declared',
            'qwen3-14b' in str(packet['data'].get('assistant', {}).get('model', {}).get('file', '')).lower())
        jpeg = self.fixture.read_bytes()
        inp = self.call('POST', '/api/v1/inputs', files={'file': ('public-reference.jpg', jpeg, 'image/jpeg')})['input']

        beanie = self.interpret('beanie', _KO['text_001'], inp['input_id'])
        conditions = beanie.get('conditions', [])
        refs = condition_refs((beanie.get('match') or {}).get('expr'))
        present = any(c.get('attribute') == 'headwear.type' and c.get('value') == 'beanie'
                      and c['condition_id'] in refs for c in conditions)
        self.check('beanie: requested type retained in predicate', present and len(conditions) >= 4
                   and refs == {c['condition_id'] for c in conditions}, conditions=len(conditions), referenced=len(refs))
        br = self.run('beanie', self.plan('beanie', beanie)); self.evidence('beanie', br)
        pred = self.items(br, 'predicate')
        self.check('beanie: per-person judgments returned', bool(pred),
            true=sum(p.get('value') == 'true' for p in pred), false=sum(p.get('value') == 'false' for p in pred),
            unknown=sum(p.get('value') == 'unknown' for p in pred))

        reading = self.interpret('scene-text', _KO['text_002'], inp['input_id'])
        rp = self.plan('scene-text', reading)
        self.check('scene-text: text location and reading blocks',
            {'detect.text', 'ocr.text'} <= {n['block'] for n in rp['nodes']})
        rr = self.run('scene-text', rp); self.evidence('scene-text', rr)
        texts = self.items(rr, 'text'); detections = self.items(rr, 'detection')
        roles = {d['object_ref']['object_id']: d['role_id'] for d in detections}
        self.check('scene-text: separate text observations', bool(texts)
            and all(roles.get(t['object_ref']['object_id']) == reading['output']['role_id'] for t in texts),
            lines=len(texts), read=sum(t.get('status') == 'read' for t in texts),
            unreadable=sum(t.get('status') == 'unreadable' for t in texts))

        blue = self.interpret('blue-plate', _KO['text_003'], inp['input_id'])
        bp = self.plan('blue-plate', blue)
        bor = self.run('blue-plate', bp); self.evidence('blue-plate', bor)
        bd = self.items(bor, 'detection'); bt = self.items(bor, 'text'); bpred = self.items(bor, 'predicate')
        role_by_object = {d['object_ref']['object_id']: d['role_id'] for d in bd}
        output_role = blue['output']['role_id']
        parent_role = next(r['parent_role_id'] for r in blue['roles'] if r['role_id'] == output_role)
        parent_pred = [p for p in bpred if role_by_object.get(p['object_ref']['object_id']) == parent_role]
        self.check('blue-plate: parent judgments distinct from text output', bool(parent_pred)
            and all(role_by_object.get(t['object_ref']['object_id']) == output_role for t in bt)
            and all(t['object_ref']['object_id'] != p['object_ref']['object_id'] for t in bt for p in parent_pred),
            parent_true=sum(p.get('value') == 'true' for p in parent_pred),
            parent_false=sum(p.get('value') == 'false' for p in parent_pred),
            parent_unknown=sum(p.get('value') == 'unknown' for p in parent_pred), text_objects=len(bt))

        self.start_feed(jpeg)
        live = self.interpret('live-frame', _KO['text_004'], self.session['input_id'])
        lp = self.plan('live-frame', live)
        self.check('live-frame: snapshot plan and frame scope', live.get('aggregate', {}).get('scope') == 'frame'
            and any(n['block'] == 'source.session_frame' for n in lp['nodes'])
            and not any(n['block'] == 'track.video' for n in lp['nodes']))
        lr = self.run('live-frame', lp); le = self.evidence('live-frame', lr)
        counts = self.items(lr, 'count')
        self.check('live-frame: nonzero session frame count and capture time', len(counts) == 1
            and counts[0].get('scope') == 'frame' and counts[0].get('frame_ref', {}).get('frame_index', 0) > 0
            and bool(counts[0].get('frame_ref', {}).get('captured_at')),
            count=counts[0]['value'] if counts else None,
            frame_index=counts[0].get('frame_ref', {}).get('frame_index') if counts else None)
        self.check('live-frame: snapshot original e0 and overlay bound',
            {'frame', 'overlay'} <= {e['kind'] for e in le}
            and any(e['evidence_id'].endswith('.e0') for e in le))
        frame_index = counts[0].get('frame_ref', {}).get('frame_index') if len(counts) == 1 else None
        self.check('live-frame: objects and both evidence images use the counted frame',
            frame_index is not None and bool(le)
            and all(e.get('frame_index') == frame_index for e in le)
            and all(d.get('frame_ref', {}).get('frame_index') == frame_index for d in self.items(lr, 'detection')))
        self.stop_feed()
        time.sleep(3.6)
        stale = self.run('stale-frame', lp, expected_state='failed', expected_error='session_stalled')
        self.check('stale-frame: old input rejected without a result', stale['state'] == 'failed'
            and (stale.get('error') or {}).get('code') == 'session_stalled' and not stale.get('result'),
            error_code=(stale.get('error') or {}).get('code'),
            evidence=len(self.raw['stale-frame-evidence'].get('evidence', [])))
    def close(self):
        self.stop_feed()
        if self.session:
            data = self.call('POST', '/api/v1/sessions/' + self.session['session_id'] + '/stop', json={
                'expected_server_instance_id': self.sid, 'command_id': 'consumer_' + uuid4().hex})
            self.check('session: own app-fed session stopped', data['session']['state'] == 'stopped')
        self.http.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--origin', default='http://127.0.0.1:8790')
    parser.add_argument('--fixture', type=Path, default=Path(__file__).resolve().parents[2] / 'deploy/pc_tools/assets/ref_street.jpg')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if urlsplit(args.origin).hostname not in ('127.0.0.1', 'localhost', '::1'):
        parser.error('This opt-in check requires a loopback server.')
    if args.fixture.name != 'ref_street.jpg':
        parser.error('Use the public CC0 reference fixture only.')
    journey = Journey(args.origin, args.fixture, args.output)
    try:
        journey.execute()
    except Exception as exc:
        journey.check('journey completed without transport/contract failure', False, error_kind=type(exc).__name__)
    finally:
        try:
            journey.close()
        except Exception as exc:
            journey.check('session cleanup completed', False, error_kind=type(exc).__name__)
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / 'raw-responses.json').write_text(json.dumps(journey.raw, ensure_ascii=False, indent=2))
        report = {'passed': all(c['passed'] for c in journey.checks), 'checks': journey.checks,
                  'actual_backend_consumer': True, 'gui_tested': False, 'external_api_calls_requested': 0,
                  'fixture': 'public CC0 reference', 'accuracy_measurement': False}
        (args.output / 'checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
