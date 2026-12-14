"""Synthetic non-person domain metadata. No model artifacts or existing registry reads."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_fixture.json').read_text(encoding='utf-8'))

import copy
import time


def seed_models(fixture):
    ops = fixture.ops
    registry = ops.R
    registry.REG_DIR = fixture.data_dir / 'registry'
    registry.CARDS_DIR = registry.REG_DIR / 'cards'
    registry.MANIFEST_DIR = registry.REG_DIR / 'deployments'
    cards = [
        registry.new_card(source='hf', name='sample/leaf-detector', license='mit', family='rtdetr', task='object-detection'),
        registry.new_card(source='hf', name='sample/leaf-attributes', license='mit', family='clip', task='zero-shot-image-classification'),
        registry.new_card(source='local_training', name='sample/thermal-map', license=None, family='experimental', task='thermal-segmentation'),
    ]
    cards[0]['compat'] = {'ok': True, 'date': '2026-09-09', 'warnings': []}
    cards[2]['compat'] = {'ok': False, 'date': '2026-09-09', 'warnings': ['synthetic unsupported family']}
    for card in cards:
        registry.save(card)
    manifest = {'device': ops.fd.DEVICE, 'chain': ['leaf_detector', 'leaf_matcher'], 'layers': {
        'leaf_detector': {'type': 'detect', 'when': 'always', 'card_id': cards[0]['card_id'],
                          'hf_id': 'sample/leaf-detector', 'family': 'rtdetr', 'enabled': True, 'base': True,
                          'role': _KO['text_001'], 'targets': {'leaf': ['leaf']}, 'target_types': ['leaf']},
        'leaf_matcher': {'type': 'attribute', 'when': 'matched', 'card_id': cards[1]['card_id'],
                         'hf_id': 'sample/leaf-attributes', 'family': 'clip', 'enabled': False,
                         'role': _KO['text_002'], 'target_types': ['leaf', 'flower']},
    }}
    registry.save_manifest(manifest)
    remote = {'manifest': copy.deepcopy(manifest), 'engines': []}
    ops.DEV.update({'remote': copy.deepcopy(remote), 'at': time.time(), 'mono': time.monotonic(), 'ok_at': time.time(), 'error': None})
    # Even an expired cache or manual refresh cannot contact a device in this fixture.
    ops.orch.list_engines = lambda *_args, **_kwargs: copy.deepcopy(remote)
    ops.JOB.update({'running': False, 'kind': None, 'title': '', 'lines': []})
