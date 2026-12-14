"""Actual promotion handlers with disposable cards; optional legacy/marker override."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'approval_fixture.json').read_text(encoding='utf-8'))

import copy
import json
from unittest.mock import patch

from promotion_fixture import CARD_ID, seed_promotion
from restore_fixture import JsonRequest


def seed_approval(fixture):
    seed_promotion(fixture)
    card = fixture.ops.R.load(CARD_ID)
    card['promotion']['stage'] = 'candidate'
    card['promotion']['gate_g1'] = {'state': 'pass', 'disclosures': ['UI test only'], 'reasons': []}
    card['promotion']['gate_g2']['ram_drift_mb'] = 0
    card['promotion']['gate_g2']['conditions'][1]['evidence'] = {'id': 'sample-report-night', 'candidate_id': 'sample-leaf-v1'}
    card['promotion']['gate_g2']['conditions'][1]['name'] = _KO['text_001']
    fixture.ops.R.save(card)
    fixture.approval_enabled = True
    fixture.approval_marker = False
    fixture.approval_drop = False
    fixture.approval_lookup_missing = False
    fixture.approval_before = None
    fixture.approval_posts = []


async def approval_app(fixture, scope, receive, send):
    ops = fixture.ops
    path, method = scope['path'], scope['method']
    async def respond(status, value):
        await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
        await send({'type': 'http.response.body', 'body': json.dumps(value, ensure_ascii=False).encode()})
    if method == 'GET' and path.startswith('/api/device/command/'):
        if fixture.approval_lookup_missing:
            await respond(404, {'state': 'unknown', 'known': False})
        else:
            result = await ops.api_command_result(path.rsplit('/', 1)[-1])
            if isinstance(result, dict):
                await respond(200, result)
            else:
                await result(scope, receive, send)
        return
    if method == 'GET':
        result = await ops.api_promotion_card(path.removeprefix('/api/promotion/'))
        if isinstance(result, dict):
            if fixture.approval_marker is True:
                result['approval_contract'] = 'promotion-atomic-v1'
            elif fixture.approval_marker is False:
                result.pop('approval_contract', None)  # Legacy-server compatibility.
            await respond(200, result)
        else:
            await result(scope, receive, send)
        return
    if method == 'POST':
        buffer = bytearray()
        while True:
            message = await receive()
            buffer.extend(message.get('body', b''))
            if not message.get('more_body'):
                break
        body = json.loads(buffer)
        fixture.approval_posts.append(copy.deepcopy(body))
        assert ops.R.CARDS_DIR.resolve().is_relative_to(fixture.data_dir)
        if fixture.approval_before:
            fixture.approval_before()
        # Only this in-process request bypasses no-edge, with the registry already
        # fenced into /tmp and external actions blocked by SampleServer's audit.
        with patch.object(ops.CFG, 'no_edge', False):
            result = await ops.api_promote(path.removeprefix('/api/promotion/'), JsonRequest(body))
        if fixture.approval_drop:
            await respond(502, {'error': 'synthetic lost response'})
        elif isinstance(result, dict):
            await respond(200, result)
        else:
            await result(scope, receive, send)
        return
    await respond(405, {'error': 'test-only promotion route'})
