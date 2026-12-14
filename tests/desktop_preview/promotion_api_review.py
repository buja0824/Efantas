"""Bounded promotion write-contract review using a disposable registry only."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import subprocess
from unittest.mock import patch

from sample_server import SampleServer, ROOT


def main():
    out = Path(tempfile.mkdtemp(prefix='efantas-promotion-contract-'))
    baseline = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    fixture = SampleServer(out / 'data')
    fixture.seed_models()
    ops = fixture.ops
    card_id = 'hf:sample/leaf-attributes'
    card = ops.R.load(card_id)
    card['provenance'] = {'candidate_id': 'reviewed-candidate'}
    card['promotion'] = {'stage': 'candidate'}
    ops.R.save(card)
    body = {'command_id': 'a' * 32, 'expected_revision': ops.promo.card_revision(card),
            'to': 'canary', 'by': 'contract-test', 'gate_g1': {'state': 'pass', 'reasons': []},
            'profile': {'id': 'sample-profile', 'version': '1'}}

    class Request:
        async def json(self):
            return copy.deepcopy(body)

    async def changed_between_check_and_save(fn, *args, **kwargs):
        changed = ops.R.load(card_id)
        changed['provenance']['candidate_id'] = 'different-candidate'
        ops.R.save(changed)
        return fn(*args, **kwargs)

    with patch.object(ops.CFG, 'no_edge', False), patch.object(ops.asyncio, 'to_thread', changed_between_check_and_save):
        result = asyncio.run(ops.api_promote(card_id, Request()))
    saved = ops.R.load(card_id)
    report = {'api_baseline': baseline, 'revision_race_reproduced': isinstance(result, dict) and result.get('ok') is True
              and saved['provenance']['candidate_id'] == 'different-candidate' and saved['promotion']['stage'] == 'canary',
              'requested_candidate': 'reviewed-candidate', 'saved_candidate': saved['provenance']['candidate_id'],
              'saved_stage': saved['promotion']['stage'], 'external_calls': fixture.blocked,
              'temporary_root': str(out), 'real_device_calls': False}
    (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
