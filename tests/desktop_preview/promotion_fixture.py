"""Declared leaf-domain profile and synthetic measurements in a disposable registry."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'promotion_fixture.json').read_text(encoding='utf-8'))

CARD_ID = 'hf:sample/leaf-attributes'


def seed_promotion(fixture):
    fixture.seed_models()
    registry = fixture.ops.R
    if not registry.CARDS_DIR.resolve().is_relative_to(fixture.data_dir):
        raise ValueError('Promotion fixtures must stay in the temporary registry')
    card = registry.load(CARD_ID)
    card['provenance'] = {'candidate_id': 'sample-leaf-v1', 'derived': 'sample-only', 'test_sources': ['sample-session']}
    card['known_limits'] = [_KO['text_001']]
    card['promotion'] = {'stage': 'canary', 'by': _KO['text_002'], 'at': '2026-09-14 10:00:00',
        'profile': {'id': 'sample-leaf', 'name': _KO['text_003'], 'version': '1', 'domain': 'leaf', 'environment': _KO['text_004']},
        'gate_g1': {'state': 'insufficient', 'reasons': [_KO['text_005']], 'disclosures': [_KO['text_006']]},
        'gate_g2': {'decision_match': 1.0, 'report_reproduce': 0, 'fps_drop_pct': 0, 'ram_drift_mb': None,
            'conditions': [
                {'name': _KO['text_007'], 'illumination': 'day', 'evidence': {'kind': 'sample', 'id': 'sample-report-day', 'candidate_id': 'sample-leaf-v1', 'session': 'sample-day'}},
                {'name': _KO['text_008'], 'illumination': 'night'}]},
        'accepted_limits': [_KO['text_009']]}
    registry.save(card)
