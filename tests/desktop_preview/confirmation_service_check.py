"""Opt-in native-app consumer journey, public object fixture only.

Creates its own input/task/run and confirmation ledger. No paid providers,
identity switch, global model selection, download, or service restart. Reads
through PhotoTasks; model start/cancel/recovery uses its confirmation consumer.
The vision runtime belongs to the server and returns memory after its idle timer.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'confirmation_service_check.json').read_text(encoding='utf-8'))

import argparse
import copy
import json
import os
from pathlib import Path
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import time
from types import SimpleNamespace
from uuid import uuid4
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import requests
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.photo_tasks import PhotoTasks


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--server',required=True);parser.add_argument('--image',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    app=QApplication.instance() or QApplication([]);http=requests.Session();http.trust_env=False;checks=[];raw={};client=None
    def check(name,ok,**metrics):
        checks.append({'name':name,'passed':bool(ok),**metrics});print(json.dumps(checks[-1],ensure_ascii=False),flush=True)
        if not ok:raise AssertionError(name)
    def rpc(method,path,**kw):
        r=http.request(method,args.server.rstrip('/')+path,timeout=90,**kw);packet=r.json()
        if packet.get('server_instance_id')!=sid:raise RuntimeError('server_instance_changed')
        return r.status_code,packet
    def wait(condition,label,timeout=180):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            app.processEvents()
            if condition():return
            if client.state.get('error'):raise RuntimeError(label+':'+str(client.state['error'].get('code')))
            time.sleep(.01)
        raise RuntimeError(label+':timeout')
    with tempfile.TemporaryDirectory() as folder:
        try:
            client=PhotoTasks(SimpleNamespace(origin=args.server,identity='confirmation-objects-optin',transport_available=True),folder,allow_search=True)
            client.refresh();wait(lambda:client.state.get('capabilities') and not client.busy,'capabilities')
            sid=client.state['server_instance_id']
            person_before=copy.deepcopy((client.state['capabilities'].get('identity') or {}).get('person_phrases'))
            with args.image.open('rb') as photo:
                status,packet=rpc('POST','/api/v1/inputs',files={'file':(args.image.name,photo,'image/jpeg')})
            check('public fixture uploaded',status==201)
            iid=packet['data']['input']['input_id']
            task={'spec_version':'efantas.task/v0','task_id':'app_confirm_'+uuid4().hex,'request':_KO['text_001'],'action':'count','inputs':[{'input_id':iid,'kind':'image'}],'roles':[{'role_id':'vehicle','concept':'vehicle'}],'conditions':[{'condition_id':'parked','kind':'attribute','role_id':'vehicle','attribute':'state','operator':'equals','value':'parked'}],'match':{'semantics':'strict','expr':{'op':'condition','condition_id':'parked'}},'aggregate':{'kind':'count','of':'vehicle','scope':'frame'},'output':{'kind':'answer','role_id':'vehicle','evidence':['boxes']},'constraints':{'execution':'local','commercial_only':False}}
            status,packet=rpc('POST','/api/v1/tasks',json={'task_spec':task});check('object phrase task stored',status==201)
            task=packet['data']['task'];status,packet=rpc('POST','/api/v1/plans',json={'task_id':task['task_id']});plan=packet['data']['plan'];check('candidate-only plan ready',plan['readiness']['state']=='ready' and any(n['block']=='attribute.phrase' for n in plan['nodes']))
            status,packet=rpc('POST','/api/v1/runs',json={'plan_id':plan['plan_id'],'expected_plan_revision':plan['plan_revision'],'command_id':'confirm_run_'+uuid4().hex,'expected_server_instance_id':sid});rid=packet['data']['run']['run_id']
            client.watch(True);wait(lambda:any(r['run_id']==rid for r in client.state.get('runs',[])), 'new run visible')
            client.selectRun(rid);wait(lambda:(client.state.get('run') or {}).get('state')=='succeeded' and client.state.get('confirmation') and not client.busy,'run and confirmation')
            original=copy.deepcopy(client.state['run']);info=copy.deepcopy(client.state['confirmation']);raw['before']=info
            targets=info['targets'];check('native GET binds object candidates and partial count',bool(targets) and info['derived']['count']['complete'] is False,candidates=len(targets))
            target=targets[0];client.loadConfirmationCrop(target['object_id'],target['condition_id']);wait(lambda:target['crop_uri'] in client.state['confirmation_images'],'candidate crop');check('native crop decoded',client.state['confirmation_images'][target['crop_uri']].startswith('data:image/jpeg;base64,'))
            method=next(m for m in info['methods'] if m['method']=='local_vlm');check('local method ready with no send consent or quote',method['available'] and method['sends_external'] is False and 'quote_id' not in method,model=method.get('provider_model'))
            client.startConfirmation(json.dumps({'method':'local_vlm'}));wait(lambda:(client.state['confirmation'].get('job') or {}).get('state')=='running' and not client.busy,'started')
            check('native start returns live job',client.state['confirmation']['job']['provider']=='local')
            client.startConfirmation(json.dumps({'method':'cancel'}));wait(lambda:(client.state['confirmation'].get('job') or {}).get('state')!='running' and not client.busy,'cancel')
            raw['cancel']=copy.deepcopy(client.state['confirmation']);check('native cancel returned terminal state',client.state['confirmation']['job']['state']=='cancelled',state=client.state['confirmation']['job']['state'])
            client.refreshConfirmation();wait(lambda:not client.busy and not client._requests,'after cancel read')
            client.startConfirmation(json.dumps({'method':'local_vlm'}));wait(lambda:(client.state['confirmation'].get('job') or {}).get('state')=='running' and not client.busy,'restart')
            cid=client.state['confirmation']['job']['command_id'];jobid=client.state['confirmation']['job']['job_id']
            wait(lambda:(client.state['confirmation'].get('job') or {}).get('state')!='running' and not client.busy,'finished')
            done=copy.deepcopy(client.state['confirmation']);raw['done']=done;check('native local VLM job finishes',done['job']['state']=='succeeded',done=done['job']['done'],yes=done['job']['yes'],no=done['job']['no'],unsure=done['job']['unsure'])
            check('model no remains hint and not false',all(t['verdict'] is None for t in done['targets'] if (t.get('asked') or {}).get('answer') in ('no','unsure')))
            check('immutable run unchanged by confirmation',client.state['run']==original)
            status,packet=rpc('POST',f'/api/v1/runs/{rid}/confirmation',json={'method':'local_vlm','command_id':'confirm_new_'+uuid4().hex,'expected_server_instance_id':sid})
            check('new request refused after same model already asked',status==409 and packet.get('error',{}).get('code')=='method_unavailable')
            client.confirmation_client.command={'command_id':cid,'run_id':rid,'server_instance_id':sid,'method':'local_vlm'}
            client.resendConfirmation(json.dumps({'method':'local_vlm'}));wait(lambda:client.confirmation_client.command is None and not client.busy,'same command result')
            check('explicit same command retrieves same job without re-asking',client.state['confirmation']['job']['job_id']==jobid and client.state['confirmation']['job']['done']==done['job']['done'])
            client.refreshCapabilities();wait(lambda:not client.busy and not client._requests,'capability final');check('production person phrase policy unchanged',(client.state['capabilities'].get('identity') or {}).get('person_phrases')==person_before)
        finally:
            if client:
                info=client.state.get('confirmation') or {}
                if (info.get('job') or {}).get('state')=='running':
                    try:rpc('POST',f'/api/v1/runs/{info["run_id"]}/confirmation',json={'method':'cancel','expected_server_instance_id':sid})
                    except Exception:pass
                client.close();app.processEvents()
                check('own app network and timers closed',client._closed and not client._requests and not client.confirmation_client.timer.isActive())
            args.output.mkdir(parents=True,exist_ok=True)
            (args.output/'checks.json').write_text(json.dumps({'checks':checks,'paid_calls':0,'scope':'Native Qt transport consumer, public fixture; not interactive GUI pass.'},ensure_ascii=False,indent=2))
            (args.output/'raw.json').write_text(json.dumps(raw,ensure_ascii=False,indent=2))
    return 0
if __name__=='__main__':raise SystemExit(main())
