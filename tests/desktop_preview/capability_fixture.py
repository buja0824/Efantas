"""Actual capability checker over disposable cards, deployment metadata and synthetic measurements."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'capability_fixture.json').read_text(encoding='utf-8'))

import copy
import json


def seed_capability(fixture):
    if not fixture.models_seeded:
        fixture.seed_models()
    ops, registry = fixture.ops, fixture.ops.R
    ops.capability_check.REG = registry.REG_DIR
    cards = {card['family']: card for card in registry.list_cards()}
    cards['rtdetr'].update({'adapter': 'rtdetr', 'targets': {'leaf': ['leaf']},
                           'known_limits': [_KO['text_001']]})
    cards['clip'].update({'adapter': 'clip', 'targets': None, 'known_limits': []})
    cards['experimental'].update({'adapter': None, 'targets': {}, 'known_limits': [_KO['text_002']]})
    for card in cards.values():
        registry.save(card)
    manifest = {'device': ops.CFG.device, 'chain': ['detector', 'attribute_matcher'], 'layers': {
        'detector': {'type': 'detect', 'family': 'rtdetr', 'card_id': cards['rtdetr']['card_id'],
                     'hf_id': 'sample/leaf-detector', 'engine': 'sample-not-loaded.engine', 'classes': ['leaf'],
                     'targets': {'leaf': ['leaf']}, 'known_limits': cards['rtdetr']['known_limits'],
                     'enabled': True, 'base': True, 'when': 'always', 'target_types': ['leaf']},
        'attribute_matcher': {'type': 'attribute', 'family': 'clip', 'card_id': cards['clip']['card_id'],
                              'hf_id': 'sample/leaf-attributes', 'enabled': True, 'when': 'matched',
                              'target_types': ['leaf']},  # Deliberately missing engine for actual adapter reason.
    }}
    registry.save_manifest(manifest)
    remote = {'manifest': copy.deepcopy(manifest), 'engines': []}
    ops.DEV['remote'] = copy.deepcopy(remote)
    ops.orch.list_engines = lambda *_args, **_kwargs: copy.deepcopy(remote)
    directory = registry.REG_DIR / 'eval'
    directory.mkdir()
    (directory / 'ui-fixture.json').write_text(json.dumps({'model': 'sample/leaf-attributes', 'n': 20,
        'dataset': _KO['text_003'], 'date': '2026-09-09', 'groups': {'leaf_color': {'accuracy': 0.55}}}, ensure_ascii=False))
    set_case(fixture, 'limited')


def set_case(fixture, kind):
    ops = fixture.ops
    with ops._lock:
        search = ops.STATE['search']
        if not search:
            raise ValueError(_KO['text_004'])
        spec = {'query_id': search['query_id'], 'target_type': 'forklift' if kind == 'cannot' else 'leaf',
                'groups': [] if kind == 'cannot' else [{'name': 'leaf_color', 'target': 'yellow'}, {'name': 'leaf_spots', 'target': 'marked'}]}
        search.update({'request': _KO['text_005'], 'spec_full': spec,
                       'capability': ops._capability(spec)})
