"""Actual search handler/start thread; synthetic compilation and runner observation."""
import json
import time


def seed_restart(fixture):
    fixture.seed_configuration()
    fixture.seed_domains()
    fixture.restart_enabled=True
    fixture.restart_posts=[]
    fixture.restart_drop=False
    fixture.restart_fail=False
    fixture.restart_lookup_missing=False
    fixture.restart_hold=False
    fixture.restart_stops=0
    ops=fixture.ops
    ops.STATE['search'].update(status='stopped',domain=None,domain_version=None)
    ops.MON['device']['runner']=False
    ops.CFG.conf_a=.65
    ops.CFG.max_persons=4
    ops.CFG.min_person_h=95
    ops.CFG.max_fps=5.5
    ops.CFG.idle_fps=None
    def stop(*args,**kwargs):fixture.restart_stops+=1
    ops.orch.stop_remote_search=stop
    ops.STATE['search']['request_context']={'request':ops.STATE['search']['request'], 'domain':'urban_street','domain_version':'1',
      'options':{k:getattr(ops.CFG,k) for k in ('source','max_persons','conf_a','min_person_h','max_fps','idle_fps','riding_aux')}}
    def deploy(request,dom,gen,cmd_id,ctx):
        # Keep the real _start_search state replacement/background thread.
        time.sleep(.2)
        while fixture.restart_hold:
            time.sleep(.05)
        if ops.SEARCH['generation'] != gen:
            return
        if fixture.restart_fail:
            ops._set_status('error','synthetic query preparation failure',gen)
            ops._cmd_finish_if_open(cmd_id,'failed',False,error='synthetic query preparation failure',retryable=True)
            return
        preview=ops._preview_get(ctx.get('preview_token'))
        query=preview['query_id'] if preview else 'fixture-restart-'+str(len(fixture.restart_posts))
        channels=ops.orch.parse_channels(ctx['options']['source'])
        with ops._lock:
            ops.STATE['search'].update(query_id=query,domain=dom['domain'] if dom else None,
              domain_version=dom['version'] if dom else None,channels=channels)
        ops._note_runner_start(ctx['options']['riding_aux'],query,channels)
        ops._set_status('running','synthetic runner start; monitor still separate',gen)
        ops._cmd_finish_if_open(cmd_id,'done',True,result={'generation':gen,'query_id':query,'status':'running','request_context':ctx})
    ops._deploy=deploy


def heartbeat(fixture):
    fixture.ops.MON['device'].update(runner=True,received_at=time.time());fixture.ops.MON['device_mono']=time.monotonic()   # the server times the report by this stamp
    fixture.changed('device')


async def restart_app(fixture,scope,receive,send):
    if scope['method']=='GET':
        if fixture.restart_lookup_missing:
            cid=scope['path'].rsplit('/',1)[-1]
            await send({'type':'http.response.start','status':404,'headers':[(b'content-type',b'application/json')]})
            await send({'type':'http.response.body','body':json.dumps({'command_id':cid,'known':False,'state':'unknown','saved':'unknown'}).encode()})
        else:
            await fixture.ops.app(scope,receive,send)
        return
    body=b''
    while True:
        packet=await receive();body+=packet.get('body',b'')
        if not packet.get('more_body'):break
    fixture.restart_posts.append(json.loads(body))
    async def replay():return {'type':'http.request','body':body,'more_body':False}
    packets=[]
    async def capture(packet):packets.append(packet)
    await fixture.ops.app(scope,replay,capture)
    if fixture.restart_drop:
        await send({'type':'http.response.start','status':502,'headers':[(b'content-type',b'application/json')]})
        await send({'type':'http.response.body','body':b'{}'})
    else:
        for packet in packets:await send(packet)
