"""sLLM preparation controls in the actual Qt renderer, using only simulated server runtimes."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'sllm_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time
import platform
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from sample_server import SampleServer,ROOT
spec=importlib.util.spec_from_file_location('sllm_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,required=True);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);app.setQuitOnLastWindowClosed(False);platform.processor()
    fixture=SampleServer(a.out/'server');fixture.sllm_enabled=True;fixture.seed_configuration();fixture.seed_domains();fixture.start()
    window=host.PreviewWindow(korean_profile(a.out/'app'),api_url=f'http://127.0.0.1:{fixture.port}',allow_configuration=True,allow_search=True)
    checks=[]
    def wait(test,seconds=15):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if test():return
            QTest.qWait(25)
        raise AssertionError('sLLM UI timeout')
    def js(code):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append);wait(lambda:bool(values))
        return json.loads(values[0]) if values[0] else None
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    try:
        window.show();wait(lambda:js('return !!window.EfantasDesktop?.ready'))
        js("location.hash='settings';return true")
        wait(lambda:js('return !!EfantasSllmPreparation.snapshot().fresh'))
        check('opening settings never prepares or applies',all(m=='GET' for m,p in fixture.requests))
        check('both runtime locations have prepare buttons',js('return document.querySelectorAll("[data-sllm-prepare]").length===2'))
        js('document.querySelector("[name=sllm-request_server][value=manual]").click();return true')
        wait(lambda:window.desktop_settings.sllm_preferences['request_server']=='manual')
        check('preference remains separate from actual policy',fixture.ops._sllm_policy()['request_server']['mode']=='on_demand')
        wait(lambda:js('return !document.querySelector("[data-sllm-action=review]").disabled'))
        js('document.querySelector("[data-sllm-action=review]").click();return true')
        wait(lambda:js('return !!document.querySelector(".sllm-review")'))
        check('policy comparison appears without writing',all(m=='GET' for m,p in fixture.requests))
        check('review names immediate startup consequence',js(('return document.querySelector(".sllm-review").textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
        js('document.querySelector("[data-sllm-action=apply]").click();return true')
        wait(lambda:js('return EfantasSllmPreparation.snapshot().applied'))
        check('policy applied after confirmation',fixture.ops._sllm_policy()['request_server']['mode']=='manual')
        fixture.ops.SLLM.sample_delay=.8
        js('document.querySelector("[data-sllm-prepare=request_server]").click();return true')
        wait(lambda:js('return !!document.querySelector("[data-sllm-action=cancel]")'))
        check('manual policy allows explicit preparation',sum(m=='POST' and p=='/api/sllm/prepare' for m,p in fixture.requests)==1)
        wait(lambda:js(('return ' + 'new RegExp(' + _ko_json.dumps(_KO['pattern_002'], ensure_ascii=False) + ', "")' + '.test(document.querySelector("[data-sllm-scope=request_server]").textContent)')))
        check('actual preparation stage displayed',js(('return ' + 'new RegExp(' + _ko_json.dumps(_KO['pattern_002'], ensure_ascii=False) + ', "")' + '.test(document.querySelector("[data-sllm-scope=request_server]").textContent)')))
        js("location.hash='progress';return true")
        wait(lambda:js('return !!document.querySelector(".sllm-progress")'))
        check('progress page shows runtime flow',js(('return document.querySelector(".sllm-progress").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
        js("location.hash='settings';return true")
        wait(lambda:window.sllm_client.pending is None)
        window.sllm_client.refresh();wait(lambda:not window.sllm_client.checking)
        check('ready state identifies model and matching',js(('return document.querySelector("[data-sllm-scope=request_server]").textContent.includes("sample.gguf") && document.querySelector("[data-sllm-scope=request_server]").textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        fixture.ops.SLLM.sample_delay=2
        wait(lambda:js('return !document.querySelector("[data-sllm-prepare=analysis_device]").disabled'))
        js('document.querySelector("[data-sllm-prepare=analysis_device]").click();return true')
        wait(lambda:js('return !!document.querySelector("[data-sllm-action=cancel]") && !document.querySelector("[data-sllm-action=cancel]").disabled'))
        js('document.querySelector("[data-sllm-action=cancel]").click();return true')
        wait(lambda:window.sllm_client.pending is None)
        check('cancel button sent one request',sum(m=='POST' and p.endswith('/cancel') for m,p in fixture.requests)==1)
        fixture.ops.SLLM.sample_delay=.15
        rid=fixture.ops.SLLM.target_rt['analysis_device'];fixture.ops.SLLM.sample_fail[rid]='model_missing'
        wait(lambda:js('return !document.querySelector("[data-sllm-prepare=analysis_device]").disabled'))
        js('document.querySelector("[data-sllm-prepare=analysis_device]").click();return true')
        wait(lambda:window.sllm_client.pending is None and 'GGUF' in window.sllm_client.message)
        check('model missing explains next action',js('return document.querySelector(".sllm-preparation").textContent.includes("GGUF")'))
        window.resize(1440,1000);js('document.querySelector(".sllm-preparation").scrollIntoView();return true');QTest.qWait(200)
        window.grab().save(str(a.out/'sllm-connected.png'))
        check('no renderer errors',not window.page.console_errors)
        check('no external process or paid API',not fixture.blocked)
    except Exception as error:
        checks.append({'name':'harness','ok':False,'error':str(error)})
        print('console',window.page.console_errors);print('native',window.sllm_client.phase,window.sllm_client.message)
    finally:
        window.exit_approved=True;window.close();fixture.stop()
    result={'passed':all(c['ok'] for c in checks),'checks':checks}
    (a.out/'sllm-ui.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
