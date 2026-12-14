"""Synthetic jobs on the actual task GET handler; no training is started."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'task_fixture.json').read_text(encoding='utf-8'))

import json


def seed_tasks(fixture):
    jobs = fixture.ops.train_job.JOBS
    if not jobs.resolve().is_relative_to(fixture.data_dir):
        raise ValueError('Task fixtures must stay in their temporary data root')
    jobs.mkdir(parents=True, exist_ok=True)
    rows = [
        ('sample-leaf-review', 'review_pending', _KO['text_001'], None),
        ('sample-pipe-failed', 'failed', _KO['text_002'], {'error': _KO['text_003'], 'failed_from': 'training', 'retryable': True}),
        ('sample-warehouse-run', 'collecting', _KO['text_004'], None),
    ]
    for job_id, state, title, failure in rows:
        record = {'job_id': job_id, 'created_at': '2026-09-09 09:00:00', 'state': state,
                  'spec': {'query_id': title}, 'rev': 1, 'failure': failure, 'artifacts': {},
                  'history': [{'state': state, 'at': '2026-09-09 09:01:00'}]}
        (jobs / f'{job_id}.json').write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
    fixture.ops.JOB.update({'running': True, 'kind': 'train', 'title': _KO['text_005'],
                            'started': '2026-09-09 09:01:00', 'finished': None, 'error': None,
                            'result': None, 'lines': [{'t': '09:01:00', 'msg': _KO['text_006']}]})
