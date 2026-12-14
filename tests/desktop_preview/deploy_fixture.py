"""Real async API/command tracking and manifest commit, synthetic model/edge work."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'deploy_fixture.json').read_text(encoding='utf-8'))

import copy
import json
import threading
from unittest.mock import patch
from restore_fixture import seed_restore, JsonRequest


def seed_deploy(fixture):
    seed_restore(fixture)
    ops = fixture.ops
    old = ops.R.new_card(source='hf', name='sample/previous-attributes', license='mit', family='clip', task='zero-shot-image-classification')
    ops.R.save(old)
    man = ops.R.load_manifest(ops.fd.DEVICE)
    man['layers'] = {'detector': man['layers']['leaf_detector'], 'attribute_matcher': {
        'type': 'attribute', 'family': 'clip', 'card_id': old['card_id'], 'hf_id': 'sample/previous-attributes',
        'engine': 'previous-attributes.engine', 'enabled': True, 'target_types': ['leaf']}}
    man['chain'] = ['detector', 'attribute_matcher']
    ops.R.save_manifest(man)
    fixture.config_remote['manifest'] = copy.deepcopy(man)
    ops.DEV['remote'] = copy.deepcopy(fixture.config_remote)
    fixture.deploy_enabled = True
    fixture.deploy_posts, fixture.deploy_work, fixture.deploy_stop_calls = [], [], []
    fixture.deploy_release = threading.Event()
    fixture.deploy_release.set()
    fixture.deploy_drop = fixture.deploy_lookup_missing = False
    fixture.deploy_error = None
    fixture.deploy_before = None
    ops.orch.stop_remote_search = lambda *args: fixture.deploy_stop_calls.append('synthetic runner stop')

    def prepared_model(request, *, layer, card_id, expected_revision, **kwargs):
        fixture.deploy_work.append({'layer': layer, 'card': card_id})
        cancel = kwargs.get('cancel_check')
        if cancel and cancel('export'): raise ops.fd.DeployCancelled('export')
        ops._job_line(_KO['text_001'])
        if not fixture.deploy_release.wait(15):
            raise RuntimeError('fixture worker timeout')
        if fixture.deploy_error:
            raise fixture.deploy_error
        if cancel and (cancel('record') or cancel('commit')):
            raise ops.fd.DeployCancelled('record', {'engine':'fixture.engine', 'verified':True})
        card = ops.R.load(card_id)
        pick = {'hf_id': card.get('hf_id') or card['name'], 'reason': 'desktop fixture'}
        meta = {'input': {'shape': [1, 3, 224, 224], 'preprocess': 'clip'}, 'output': {'shape': [1, 512]}}
        engine = 'new-attributes-sample.engine'
        if card['family'] == 'rtdetr':
            meta = {'input': {'shape': [1, 3, 640, 640], 'preprocess': 'rtdetr_hf'}, 'classes': card.get('classes', [])}
            engine = 'new-detector-sample.engine'
        if card['family'] == 'owlvit':
            meta = {'input': {'shape': [1, 3, 960, 960], 'preprocess': 'owlvit', 'query_embeds': [1, 1, 512]}}
            engine = 'new-open-vocab-sample.engine'
        assert ops.R.MANIFEST_DIR.is_relative_to(fixture.data_dir)
        # The existing backend owns its lock, revision check, history and slot mapping.
        ops.fd._commit_layer(card, pick, meta, engine, ops.fd.LAYERS[layer], 'fixture', card_id, expected_revision)
        return {'pick': pick, 'engine': engine, 'verified': {'mode': 'fixture'}}
    ops.fd.deploy = prepared_model


async def deploy_app(fixture, scope, receive, send):
    async def respond(status, value):
        await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
        await send({'type': 'http.response.body', 'body': json.dumps(value, ensure_ascii=False).encode()})
    path = scope['path']
    if scope['method'] == 'GET':
        if path == '/api/device/job':
            result = await fixture.ops.api_job()
        elif fixture.deploy_lookup_missing:
            await respond(404, {'state': 'unknown', 'known': False})
            return
        else:
            result = await fixture.ops.api_command_result(path.rsplit('/', 1)[1])
    else:
        buffer = bytearray()
        while True:
            packet = await receive()
            if packet['type'] == 'http.disconnect':
                return
            buffer.extend(packet.get('body', b''))
            if len(buffer) > 8192:
                await respond(413, {'error': 'fixture request too large'})
                return
            if not packet.get('more_body'):
                break
        body = json.loads(buffer)
        fixture.deploy_posts.append(copy.deepcopy(body))
        if fixture.deploy_before:
            fixture.deploy_before()
        with patch.object(fixture.ops.CFG, 'no_edge', False):
            result = await fixture.ops.api_deploy(JsonRequest(body))
        if fixture.deploy_drop:
            await respond(502, {'error': 'synthetic lost acceptance reply'})
            return
    if isinstance(result, dict):
        await respond(200, result)
    else:
        await result(scope, receive, send)
