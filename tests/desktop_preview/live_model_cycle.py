"""Opt-in real device test: remove/restore, detector swap, short CV → sLLM → LLM run.
Requires explicit permission to mutate the named server/device. Never in feature_suite.
Preserves model files, restores the original chain, leaves its test search stopped.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_model_cycle.json').read_text(encoding='utf-8'))

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import time
import urllib.request
import urllib.error
import uuid


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url',required=True)
    parser.add_argument('--source',required=True,help='Existing device test video')
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--allow-device-changes',action='store_true')
    args=parser.parse_args()
    if not args.allow_device_changes:parser.error('explicit device-change opt-in required')
    report={'started_at':time.time(),'checks':[],'commands':[],'restored':False}
    def save():
        args.out.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(args.out,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,'w') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    def check(name,passed,**details):
        row=dict(name=name,passed=bool(passed),**details);report['checks'].append(row);save();print(json.dumps(row,ensure_ascii=False),flush=True)
    def api(path,body=None):
        req=urllib.request.Request(args.api_url.rstrip('/')+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=60) as response:return json.load(response)
        except urllib.error.HTTPError as exc:
            data=json.load(exc);raise RuntimeError(f'HTTP {exc.code}: '+str(data.get('error','request failed'))[:500]) from None
    def command(path,body):
        ident='live-cycle-'+str(uuid.uuid4());report['commands'].append({'path':path,'id':ident});save()
        value=api(path,{**body,'command_id':ident})
        if value.get('state') is None:value=api('/api/device/command/'+ident)
        deadline=time.monotonic()+300
        while value.get('state') in ('accepted','in_progress') and time.monotonic()<deadline:
            time.sleep(2);value=api('/api/device/command/'+ident)
        if value.get('state') not in ('done','stopped') or value.get('ok') is False:raise RuntimeError('command did not complete: '+json.dumps({k:value.get(k) for k in ('state','error','saved')}))
        return value
    def manifest():
        d=api('/api/device?refresh=1');return {'layers':d['chain']['layers'],'chain':d['chain']['chain_names']}
    def restore(name,card):
        cfg=api('/api/device/config')
        row=next(r for r in cfg['revertible'] if r['layer']==name and r.get('card_id')==card)
        return command('/api/device/restore_layer',{'name':name,'candidate_token':row['candidate_token'],'expected_revision':cfg['requested']['revision']})
    state=api('/api/state');device=api('/api/device?refresh=1');monitor=api('/api/monitor')
    if (state.get('search') or {}).get('status') in ('running','deploying') or device['job']['running'] or monitor.get('device',{}).get('runner'):raise SystemExit('Existing active work; no mutations made.')
    baseline=manifest();generation=None;removed=False;swapped=False
    if not all(name in baseline['layers'] for name in ('detector','owl_verifier')):
        raise SystemExit('Expected test slots unavailable; no mutations made.')
    if not any(r['layer']=='detector' and r.get('card_id')=='hf:PekingU/rtdetr_r18vd_coco_o365' for r in api('/api/device/config')['revertible']):
        raise SystemExit('Cached detector restoration candidate unavailable; no mutations made.')
    report['initial_revision']=api('/api/device/config')['requested']['revision'];save()
    try:
        rev=api('/api/device/config')['requested']['revision']
        removed=True
        command('/api/device/remove_layer',{'name':'owl_verifier','expected_revision':rev})
        check('real auxiliary model removed','owl_verifier' not in manifest()['layers'])
        restore('owl_verifier',baseline['layers']['owl_verifier']['card_id']);removed=False
        check('real auxiliary model restored',manifest()==baseline)
        swapped=True
        restore('detector','hf:PekingU/rtdetr_r18vd_coco_o365')
        check('real detector exchanged',manifest()['layers']['detector']['card_id']=='hf:PekingU/rtdetr_r18vd_coco_o365')
        generation=api('/api/state')['search_generation']+1
        command('/api/search',{'request':_KO['text_001'],'domain':'vehicle_plate','source':args.source,'max_fps':2,'idle_fps':1,'max_persons':2,'expected_generation':generation-1})
        s=api('/api/state');qid=s['search']['query_id'];report['query_id']=qid;report['generation']=generation
        check('real query compiled and runner started',s['search']['status']=='running',backend=s['backend'])
        deadline=time.monotonic()+150;new_events=[];edge=[];boxes=False;last=-1
        while time.monotonic()<deadline:
            s=api('/api/state')
            if s['search_generation']!=generation:raise RuntimeError('Concurrent search change detected; stopping test observation')
            new_events=[e for e in s['events'] if e.get('query_id')==qid and float(e.get('id',0))>report['started_at']*1000]
            # Event IDs are epoch milliseconds. sLLM logs use description + scene fields, not query_id.
            mon=api('/api/monitor')
            for cam in (mon.get('cams') or {}).values():
                p=cam.get('pipeline') or {};boxes=boxes or bool(p.get('boxes') or p.get('targets') or p.get('detections'))
            edge=api('/api/logs?store=edge&limit=30')['rows']
            def fresh(row):
                ts=row.get('ts') or row.get('timestamp')
                try:at=float(ts) if isinstance(ts,(int,float)) else datetime.fromisoformat(ts).timestamp()
                except (TypeError,ValueError):return False
                return at>=report['started_at'] and bool((row.get('llm') or {}).get('alert_text')) and any(
                    row.get('query')==ev.get('description') and all(row.get(k)==ev.get(k) for k in ('timestamp','camera','score','relation','attributes')) for ev in new_events)
            edge=[r for r in edge if fresh(r)]
            if len(new_events)!=last:
                print('observing: events='+str(len(new_events))+', fresh edge records='+str(len(edge)),flush=True);last=len(new_events)
            if any(e.get('report') for e in new_events) and edge:break
            time.sleep(5)
        check('fresh CV events received',bool(new_events),count=len(new_events))
        check('upper LLM report generated',any(e.get('report') for e in new_events),count=sum(bool(e.get('report')) for e in new_events))
        check('fresh local sLLM evidence received',bool(edge),count=len(edge))
        report['event_ids']=[e.get('id') for e in new_events];report['monitor_box_field_observed']=boxes
    except Exception as exc:
        report['error']=str(exc)[:1200];print('test error: '+report['error'],flush=True)
    finally:
        try:
            s=api('/api/state')
            if generation is not None and s['search_generation']==generation:
                stopped=command('/api/search/stop',{'expected_generation':generation})
                check('own test runner stopped',stopped.get('runners_left')==[])
            elif generation is not None and (s.get('search') or {}).get('status') in ('running','deploying'):
                raise RuntimeError('Another search is active; leave model restoration for operator review')
            if removed:restore('owl_verifier',baseline['layers']['owl_verifier']['card_id'])
            if swapped:restore('detector',baseline['layers']['detector']['card_id'])
            report['restored']=manifest()==baseline
            check('original model configuration restored',report['restored'])
        except Exception as exc:report['restoration_error']=str(exc)[:1000]
        report['finished_at']=time.time();save()
    return 0 if not report.get('error') and report['restored'] and all(c['passed'] for c in report['checks']) else 1

if __name__=='__main__':raise SystemExit(main())
