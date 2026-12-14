"""Actual chain API writes, with only manifest push/inventory replaced at the edge."""
import copy
import json
from unittest.mock import patch
from restore_fixture import seed_restore, JsonRequest


def seed_chain(fixture):
    seed_restore(fixture)
    man = fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
    man['layers']['quality_check'] = {'type': 'attribute', 'when': 'matched', 'enabled': True,
        'card_id': 'hf:sample/leaf-attributes', 'engine': 'quality-sample.engine', 'target_types': ['leaf'], 'combine': {'policy': 'avg', 'weight': 0.5}}
    man['chain'].append('quality_check')
    fixture.ops.R.save_manifest(man)
    fixture.config_remote['manifest'] = copy.deepcopy(man)
    fixture.ops.DEV['remote'] = copy.deepcopy(fixture.config_remote)
    fixture.chain_enabled = True
    fixture.chain_posts = []
    fixture.chain_drop = fixture.chain_lookup_missing = False
    fixture.chain_before = None


async def chain_app(fixture, scope, receive, send):
    async def respond(status, value):
        await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
        await send({'type': 'http.response.body', 'body': json.dumps(value, ensure_ascii=False).encode()})
    path = scope['path']
    if scope['method'] == 'GET':
        if fixture.chain_lookup_missing:
            await respond(404, {'state': 'unknown', 'known': False})
            return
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
        fixture.chain_posts.append((path, copy.deepcopy(body)))
        assert fixture.ops.R.MANIFEST_DIR.is_relative_to(fixture.data_dir)
        if fixture.chain_before:
            fixture.chain_before()
        handler = fixture.ops.api_layer_set if path == '/api/device/layer' else fixture.ops.api_remove_layer
        with patch.object(fixture.ops.CFG, 'no_edge', False):
            result = await handler(JsonRequest(body))
        if fixture.chain_drop:
            await respond(502, {'error': 'synthetic lost reply'})
            return
    if isinstance(result, dict):
        await respond(200, result)
    else:
        await result(scope, receive, send)
