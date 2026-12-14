"""Authenticated fixture capability around the actual restore API and disposable writes.

No lock or idempotency implementation is added here: those are backend contracts.
Only the device inventory and manifest push are replaced at the external boundary.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'restore_fixture.json').read_text(encoding='utf-8'))

import asyncio
import copy
import hashlib
import json
import re
import secrets


class JsonRequest:
    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body


def seed_restore(fixture):
    fixture.seed_configuration()
    ops = fixture.ops
    inventory = [{'name': r['engine']} for r in ops.fd.restorable()]
    inventory += [{'name': r['engine']} for r in ops.R.load_manifest(ops.fd.DEVICE)['layers'].values()]
    fixture.config_remote['engines'] = inventory
    fixture.restore_inventory = inventory
    fixture.restore_saves = []
    fixture.restore_posts = []
    fixture.restore_delay = 0
    fixture.restore_drop = False
    fixture.restore_lookup_missing = False
    fixture.restore_before = None
    fixture.restore_lookup_count = 0
    fixture.restore_inventory_error = False

    def engines(*args, **kwargs):
        if fixture.restore_inventory_error:
            raise RuntimeError('synthetic inventory unavailable')
        return {**copy.deepcopy(fixture.config_remote), 'engines': copy.deepcopy(fixture.restore_inventory)}
    ops.orch.list_engines = engines

    def commit(_host, man):
        # Only our freshly seeded, temporary registry can be written.
        assert ops.R.MANIFEST_DIR.is_relative_to(fixture.data_dir)
        fixture.config_remote['manifest'] = copy.deepcopy(man)
        ops.R.save_manifest(man)
        fixture.restore_saves.append(copy.deepcopy(man))
    ops.fd.commit_manifest = commit
    ops.COMMANDS.clear()


async def restore_app(fixture, scope, receive, send, *, sample_session=True):
    from sample_server import PROTOCOL
    async def respond(status, body):
        await send({'type':'http.response.start','status':status,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]})
        await send({'type':'http.response.body','body':json.dumps(body,ensure_ascii=False).encode()})
    if sample_session and not secrets.compare_digest(dict(scope['headers']).get(b'x-efantas-sample-token',b''), fixture.token.encode()):
        await respond(403,{'error':_KO['text_001']})
        return
    path, method = scope['path'], scope['method']
    if method=='GET' and path=='/api/desktop-sample/session':
        await respond(200,{'protocol':PROTOCOL,'sample':True,'capability':'restore','instance':hashlib.sha256(fixture.token.encode()).hexdigest()})
        return
    if method=='GET' and re.fullmatch(r'/api/device/command/[0-9a-f]{32}',path):
        fixture.restore_lookup_count += 1
        if fixture.restore_lookup_missing:
            await respond(404,{'error':'synthetic missing receipt'})
            return
        result = await fixture.ops.api_command_result(path.rsplit('/',1)[1])
    elif method=='POST' and path=='/api/device/restore_layer':
        body=bytearray()
        while True:
            packet=await receive()
            if packet['type']=='http.disconnect':
                return
            body.extend(packet.get('body',b''))
            if len(body)>8192:
                await respond(413,{'error':'request too large'})
                return
            if not packet.get('more_body'):
                break
        try:
            value=json.loads(body)
            if not all(isinstance(value.get(k),str) and 0<len(value[k])<=256 for k in ('name','candidate_token','expected_revision')) or not re.fullmatch(r'[0-9a-f]{32}',value['command_id']):
                raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError):
            await respond(400,{'error':'confirmed command fields required by fixture'})
            return
        fixture.restore_posts.append(dict(value))
        if fixture.restore_before:
            fixture.restore_before()
        # no_edge remains true for startup and all other operations; the outer gate
        # permits this one route only. Sockets/process/model calls are still fenced.
        previous=fixture.ops.CFG.no_edge
        fixture.ops.CFG.no_edge=False
        try:
            result=await fixture.ops.api_restore_layer(JsonRequest(value))
        finally:
            fixture.ops.CFG.no_edge=previous
        if fixture.restore_delay:
            await asyncio.sleep(fixture.restore_delay)
        if fixture.restore_drop:
            await respond(502,{'error':'synthetic lost response after handler'})
            return
    else:
        await respond(405,{'error':'restore fixture only'})
        return
    if hasattr(result,'status_code'):
        await result(scope,receive,send)
    else:
        await respond(200,result)
