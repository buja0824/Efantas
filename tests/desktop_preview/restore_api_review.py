"""Bounded review probes of the handed-off API; temporary state, no device writes."""
import asyncio
import json
from pathlib import Path
import tempfile
import threading
from sample_server import SampleServer
from restore_fixture import JsonRequest


def main():
    root=Path(tempfile.mkdtemp(prefix='efantas-restore-review-'))
    fixture=SampleServer(root/'server-data', restore_controls=True)
    ops=fixture.ops
    original=ops.fd.restore_layer
    candidate=next(r for r in ops.fd.restorable() if r['layer']=='leaf_detector')
    body={'name':'leaf_detector','candidate_token':candidate['candidate_token'],'expected_revision':ops._config_rev(),'command_id':'a'*32}
    calls=[]
    barrier=threading.Barrier(2)
    def simultaneous(*args,**kwargs):
        calls.append(args[0])
        try: barrier.wait(timeout=2)
        except threading.BrokenBarrierError: pass
        return ops.R.load_manifest(ops.fd.DEVICE)
    ops.fd.restore_layer=simultaneous
    ops.CFG.no_edge=False
    async def run():
        results=await asyncio.gather(ops.api_restore_layer(JsonRequest(body)),ops.api_restore_layer(JsonRequest(body)))
        return [r.get('ok') if isinstance(r,dict) else r.status_code for r in results]
    results=asyncio.run(run())
    concurrent={'same_command_entered_restore':len(calls),'responses':results,'reproduced':len(calls)>1}
    ops.COMMANDS.clear()
    def changed_after_revision_read(*args,**kwargs):
        man=ops.R.load_manifest(ops.fd.DEVICE)
        man['layers']['leaf_matcher']['enabled']=True
        ops.R.save_manifest(man)
        return original(*args,**kwargs)
    ops.fd.restore_layer=changed_after_revision_read
    result=asyncio.run(ops.api_restore_layer(JsonRequest({**body,'command_id':'b'*32})))
    race={'response_saved':isinstance(result,dict) and result.get('ok') is True,
          'temporary_manifest_commits':len(fixture.restore_saves),
          'reproduced':isinstance(result,dict) and result.get('ok') is True}
    report={'baseline':'0852969','concurrent_command':concurrent,'revision_check_before_mutation':race,
            'scope':'Actual API handlers; fake concurrent restore boundary and real restore over disposable manifests. No remote write.',
            'blocked_external_calls':fixture.blocked}
    (root/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'report':str(root/'review.json'),**report},ensure_ascii=False))


if __name__=='__main__': main()
