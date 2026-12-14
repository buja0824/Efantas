"""Actual stop/receipt handlers with a synthetic runner boundary and lost HTTP responses."""
import json
from restore_fixture import JsonRequest


def seed_stop(fixture):
    fixture.stop_enabled=True
    fixture.stop_posts=[]
    fixture.stop_drop=fixture.stop_lookup_missing=False
    fixture.stop_left=[]
    fixture.stop_calls=0
    def stop(*args,**kwargs):
        fixture.stop_calls+=1
        return list(fixture.stop_left)
    fixture.ops.orch.stop_remote_search=stop


async def stop_app(fixture,scope,receive,send):
    async def respond(status,value):
        await send({'type':'http.response.start','status':status,'headers':[(b'content-type',b'application/json')]})
        await send({'type':'http.response.body','body':json.dumps(value,ensure_ascii=False).encode()})
    if scope['method']=='GET':
        if fixture.stop_lookup_missing:
            await respond(404,{'known':False,'state':'unknown'});return
        result=await fixture.ops.api_command_result(scope['path'].rsplit('/',1)[1])
    else:
        body=b''
        while True:
            packet=await receive();body+=packet.get('body',b'')
            if not packet.get('more_body'):break
        request=json.loads(body);fixture.stop_posts.append(request)
        result=await fixture.ops.api_stop(JsonRequest(request))
        if fixture.stop_drop:
            await respond(502,{});return
    if isinstance(result,dict):await respond(200,result)
    else:await result(scope,receive,send)
