"""Opt-in real feedback and offline analysis through the desktop shell.

Only marks a caller-specified test run's event as unsure. Does not supply a truth
label or modify training/promotion. Offline source must already exist on the device.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_results_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time
import urllib.request
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('live_results_host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url',default='http://127.0.0.1:8790')
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--source',required=True)
    parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);checks=[]
    window=host.PreviewWindow(korean_profile(args.out/'profile'),api_url=args.api_url,allow_feedback=True,allow_server_tools=True);window.show()
    def check(name,ok,**extra):
        row={'name':name,'ok':bool(ok),**extra};checks.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
        if not ok:raise AssertionError(name)
    def wait(test,label,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if test():return
            QTest.qWait(150)
        raise TimeoutError(label)
    def js(code,page=None):
        values=[];(page or window.page).runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append)
        wait(lambda:bool(values),'JS response',8);return json.loads(values[0]) if values[0] else None
    def api(path):
        with urllib.request.urlopen(args.api_url+path,timeout=15) as r:return json.load(r)
    try:
        wait(lambda:js('return !!globalThis.EfantasDesktop?.provider?.snapshot().connected'),'desktop connected')
        state=api('/api/state');device=api('/api/device')
        check('no live runner or deployment interrupted',not device['job']['running'] and (state.get('search') or {}).get('status')=='stopped')
        event=next(e for e in state['events'] if e.get('run_id')==args.run_id)
        check('feedback scoped to an unlabelled test-run event',not event.get('feedback'),event_id=event['id'],run_id=args.run_id)
        js('location.hash="results";return true;');QTest.qWait(700)
        js('document.querySelector("[data-action=select][data-id=\\"'+str(event['id'])+'\\"]").click();document.querySelector("[data-verdict=unsure]").click();return true;')
        check('feedback dialog shows confirmation',js('return document.querySelector("#feedback-dialog").open'))
        js(('document.querySelector("#feedback-reason").value=' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ';document.querySelector("#feedback-by").value="app test";document.querySelector("#feedback-save").click();return true;'))
        wait(lambda:js('return EfantasDesktop.feedback.snapshot()['+json.dumps(str(event['id']))+']?.status==="saved"'),'feedback receipt')
        saved=next(e for e in api('/api/state')['events'] if e['id']==event['id'])
        check('unsure opinion persisted without a training label',saved.get('feedback',{}).get('verdict')=='unsure')
        window.grab().save(str(args.out/'feedback.png'))
        window.server_tools.openTool('offline');entry=window.server_tools.entries['offline'];page=entry['page']
        wait(lambda:js('return document.readyState!=="loading"&&!!document.querySelector("#btn-run");',page),'offline tool')
        old=js('return st.results.length;',page)
        js(('document.querySelector("#req").value=' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ';document.querySelector("#source").value=')+json.dumps(args.source)+';document.querySelector("#form").requestSubmit();return true;',page)
        wait(lambda:js('return st.job?.kind==="offline"&&st.job.running;',page),'offline accepted',35)
        check('offline job starts through app server-tool tab',True)
        wait(lambda:js('return st.job?.kind==="offline"&&!st.job.running;',page),'offline completion',180)
        job=api('/api/offline')
        check('offline analysis completes on Jetson',job['job'].get('error') is None,error=job['job'].get('error'))
        wait(lambda:js('return st.results.length>'+str(old)+';',page),'offline result received')
        check('offline result timeline rendered',js('return !!document.querySelector("#results .hdr");',page))
        check('offline server tool has no renderer errors',not page.errors,errors=page.errors)
        result=job['results'][0]
        (args.out/'offline-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        window.grab().save(str(args.out/'offline-result.png'))
        check('main desktop has no renderer errors',not window.page.console_errors)
    except Exception as error:
        checks.append({'name':'results completion','ok':False,'error':type(error).__name__+': '+str(error)})
        window.grab().save(str(args.out/'failure.png'))
    finally:
        window.close();app.processEvents()
        result={'passed':all(c['ok'] for c in checks),'checks':checks,'real_device':True}
        (args.out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
