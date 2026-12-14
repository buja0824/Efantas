"""Disposable manifest/history and process observations for actual configuration GETs."""
import copy
import time


def seed_configuration(fixture):
    if not fixture.models_seeded:
        fixture.seed_models()
    ops = fixture.ops
    man = ops.R.load_manifest(ops.fd.DEVICE)
    for name, layer in man['layers'].items():
        layer['engine'] = f'{name}-sample.engine'
    man['history'] = [
        {'layer': 'leaf_detector', 'type': 'detect', 'engine': 'leaf-detector-previous.engine',
         'card_id': 'local_training:sample/previous-leaves', 'replaced_at': '2026-09-09 01:00:00'},
        {'layer': 'thermal_check', 'type': 'attribute', 'engine': 'thermal-previous.engine',
         'card_id': 'local_training:sample/thermal-map', 'removed_at': '2026-09-09 02:00:00'},
    ]
    ops.R.save_manifest(man)
    fixture.config_manifest = copy.deepcopy(man)
    fixture.config_remote = {'manifest': copy.deepcopy(man), 'engines': []}
    ops.orch.list_engines = lambda *_args, **_kwargs: copy.deepcopy(fixture.config_remote)
    set_case(fixture, 'old_start')


def set_case(fixture, case):
    ops = fixture.ops
    man = copy.deepcopy(fixture.config_manifest)
    remote = copy.deepcopy(man)
    if case == 'not_sent':
        remote['layers']['leaf_detector']['engine'] = 'device-older.engine'
    fixture.config_remote = {'manifest': remote, 'engines': []}
    ops.DEV.update({'remote': copy.deepcopy(fixture.config_remote), 'at': time.time(), 'mono': time.monotonic(), 'ok_at': time.time(), 'error': None})
    ops.R.save_manifest(man)
    ops.RUNNER.update({'query_id': 'fixture-search', 'aux_mode': 'auto', 'gen': 0,
                      'started_at': '2026-09-09 03:00:00', 'channels': ['fixture'],
                      'config_rev': 'previous-start' if case == 'old_start' else ops._config_rev(remote)})
    ops.CFG.riding_aux = 'auto'
    ops.MON['device'] = {'runner': case != 'stopped', 'received_at': time.time() - (180 if case == 'unknown' else 0)}
    ops.MON['device_mono'] = time.monotonic() - (180 if case == 'unknown' else 0)
    if case == 'missing_device':
        ops.DEV['remote'] = None
        fixture.config_remote = {}
    if case == 'other_query':
        ops.RUNNER['query_id'] = 'previous-query'
