"""Real server read-only UI plus isolated CPU/remote gating; no deployment/start POST."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'compatibility_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import time
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('compatibility_host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url',default='http://127.0.0.1:8790')
    parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);checks=[]
    window=host.PreviewWindow(korean_profile(args.out/'profile'),api_url=args.api_url,allow_search=True,allow_model_deploy=True,allow_configuration=True,allow_stop=True)
    window.show()
    def wait(test,description,seconds=25):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if test():return
            QTest.qWait(80)
        raise TimeoutError(description)
    def js(code):
        output=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',output.append)
        wait(lambda:bool(output),'JavaScript result',8)
        return json.loads(output[0]) if output[0] else None
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        print(json.dumps(checks[-1],ensure_ascii=False),flush=True)
        if not ok:raise AssertionError(name)
    def route(name): js('location.hash='+json.dumps(name)+';return true;'); QTest.qWait(400)
    try:
        wait(lambda:js('return !!globalThis.EfantasDesktop?.provider.snapshot().connected;'),'server UI')
        c=window.compatibility_client
        wait(lambda:c.snapshot()['target']['state']=='available','target compatibility',45)
        check('startup independently checks local host and real Jetson',c.host['os']=='Linux' and c.snapshot()['target']['runtime']['kind']=='jetson')
        route('models')
        wait(lambda:js('return document.querySelectorAll("[data-default-model]").length===3;'),'default selectors')
        check('CV matcher and sLLM default selectors resolve existing device models',all(r['current']==r['resolved'] for r in c.snapshot()['models']))
        check('GGUF library entry has deployment slot',js('const s=EfantasDesktop.models.snapshot();const g=s.value.cards.find(c=>c.family==="gguf");return !!g&&!!s.value.deploySlots.edge_llm;'))
        for role in ('beginner','general','developer','researcher'):
            js('document.querySelector("#workspace-mode input[value='+role+']").click();return true;');QTest.qWait(150)
            route('settings')
            check(role+' compatibility and capacity screen',js('return !!document.querySelector("[data-key=compatibility]")&&!!document.querySelector("[data-key=capacity]");'))
        c.chooseModel('edge_llm','hf:Qwen/Qwen2.5-1.5B-Instruct-GGUF');QTest.qWait(300)
        check('custom model preference persisted without deployment',c.selections().get('edge_llm')=='hf:Qwen/Qwen2.5-1.5B-Instruct-GGUF' and not window.chain_client.requests)
        c.chooseModel('edge_llm','');QTest.qWait(300)
        check('default returns to actual configured Gemma',c.snapshot()['selected']['edge_llm']=='hf:unsloth/gemma-4-E2B-it-GGUF')
        wait(lambda:all(v for v in c.metadata.values()),'model size and measurements')
        check('capacity uses real metadata and exposes range',any(r.get('low_mb') for r in c.snapshot()['capacity']['layers']))
        window.grab().save(str(args.out/'compatibility.png'))
        # Freeze polling to isolate the synthetic CPU-only cases from live data.
        c.timer.stop();wait(lambda:not c.busy,'finished preflight')
        oldhost,oldvalues=copy.deepcopy(c.host),copy.deepcopy(c.values)
        c.host.update(gpu_status='unavailable',gpus=[]);c.publish();QTest.qWait(200)
        check('CPU-only desktop still permits remote Jetson inference',not c.blocker('start_search'))
        c.values['/api/runtime']['runtime']['host']='local'
        c.values['/api/runtime']['runtime']['facts']={'runner_python_ok':False,'os':{'system':'Linux'},'cuda':{'gpu':{}},'imports':{'pycuda':{'ok':False}}}
        c.publish();route('progress')
        check('CPU-only local execution button disabled',js('return document.querySelector("#prompt-form button[type=submit]").disabled;'))
        window.prompt_flow.prepare(json.dumps({'request':_KO['text_001']}))
        check('native prompt guard prevents execution even outside UI',window.prompt_flow.state['phase']=='error' and not window.chain_client.requests)
        check('stop remains usable during incompatibility',not c.blocker('stop_search'))
        c.host,c.values=oldhost,oldvalues;c.last_received=0;c.publish();QTest.qWait(200)
        check('stale target facts disable execution',bool(c.blocker('start_search')))
        c.last_received=time.monotonic();c.publish();QTest.qWait(200)
        check('recovered target enables planning',not c.blocker('start_search'))
        route('models')
        js('EfantasDesktop.models.select("hf:Qwen/Qwen2.5-1.5B-Instruct-GGUF");return true;');QTest.qWait(250)
        js('document.querySelector("[data-action=deploy-review]").click();return true;')
        wait(lambda:js('return document.querySelector("#deploy-dialog").open;'),'sLLM deployment review')
        check('sLLM candidate includes architecture memory budget before deployment',js('return !!document.querySelector("#deploy-dialog .deployment-budget");'))
        window.grab().save(str(args.out/'sllm-deploy-review.png'))
        js('document.querySelector("[data-action=deploy-cancel]").click();return true;')
        check('no runtime mutation sent',not any(method=='POST' for method,path in window.chain_client.requests))
        (args.out/'preflight.json').write_text(json.dumps(c.snapshot(),ensure_ascii=False,indent=2))
    except Exception as e:
        checks.append({'name':'exception','ok':False,'error':str(e)})
        print(str(e),flush=True)
    finally:
        (args.out/'report.json').write_text(json.dumps({'passed':all(r['ok'] for r in checks),'checks':checks},ensure_ascii=False,indent=2))
        window.close();QTest.qWait(150)
    return 0 if all(r['ok'] for r in checks) else 1


if __name__=='__main__':raise SystemExit(main())
