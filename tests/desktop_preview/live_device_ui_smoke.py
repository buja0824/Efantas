"""Opt-in desktop acceptance against a real device. Starts and stops real searches.

Run only when authorized. Uses an isolated desktop profile, retains evidence locally,
and refuses to take over an active runner/job. The caller supplies a device-side video.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_device_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time
import urllib.request
import uuid

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('live_host', ROOT/'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec); spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', default='http://127.0.0.1:8790')
    parser.add_argument('--source', required=True, help='Path/index readable by the analysis device')
    parser.add_argument('--request', default=_KO['text_001'])
    parser.add_argument('--domain', default='license_plate')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args(); args.out.mkdir(parents=True, exist_ok=True)
    app = QApplication([]); app.setQuitOnLastWindowClosed(False)
    checks = []; window = dialog = None; submitted = False; owned_generation = None
    def api(path, body=None):
        req = urllib.request.Request(args.api_url+path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req, timeout=20) as response: return json.load(response)
    def check(name, ok, **details):
        row = {'name':name, 'ok':bool(ok), **details}; checks.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        if not ok: raise AssertionError(name)
    def wait(condition, seconds=20, description='condition'):
        end = time.monotonic()+seconds
        while time.monotonic()<end:
            if condition(): return
            QTest.qWait(80)
        raise TimeoutError(description)
    def js(code):
        values=[]
        window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())', values.append)
        wait(lambda:bool(values), 8, 'JavaScript callback')
        return json.loads(values[0]) if values[0] else None
    def route(name):
        js('location.hash='+json.dumps(name)+';return true;'); QTest.qWait(1000)
    def snap(name): window.grab().save(str(args.out/(name+'.png')))
    def stop():
        nonlocal submitted
        route('search')
        wait(lambda:js('return !!document.querySelector("[data-action=stop-review]")&&!document.querySelector("[data-action=stop-review]").disabled'),description='stop enabled')
        js('document.querySelector("[data-action=stop-review]").click();return true;')
        wait(lambda:js('return document.querySelector("#search-stop-dialog").open'),description='stop review')
        check('stop requires explicit acknowledgement',js('return document.querySelector("#stop-confirm").disabled'))
        js('document.querySelector("#stop-accept").click();document.querySelector("#stop-confirm").click();return true;')
        wait(lambda:not window.chain_client.unresolved and not window.chain_client.busy,35,'stop receipt')
        state=api('/api/state'); check('server confirms search stopped',state.get('search',{}).get('status')=='stopped',outcome=window.chain_client.state.get('outcome'))
        submitted=False
        snap('stopped')
    try:
        before=api('/api/state'); device=api('/api/device')
        check('no active search or deployment at start',not device['job']['running'] and (before.get('search') or {}).get('status') not in ('running','deploying'))
        (args.out/'state-before.json').write_text(json.dumps(before,ensure_ascii=False,indent=2))
        dialog=host.local_module('connection_dialog').ConnectionDialog(args.out/'profile')
        dialog.show()
        wait(lambda:dialog.guide.refresh.isEnabled() and any(i.get('origin')==args.api_url for i in dialog.guide.items),description='discover real server')
        index=next(i for i,v in enumerate(dialog.guide.items) if v.get('origin')==args.api_url)
        dialog.guide.list.setCurrentRow(index); dialog.guide.choose(None)
        check('real loopback server discovered with address form hidden',not dialog.address.isVisible())
        dialog.usage.setCurrentIndex(dialog.usage.findData('run'))
        button=dialog.guide.mode.group.button(0)
        QTest.mouseMove(button,button.rect().center()); QTest.qWait(3250)
        check('three-second native help visible',button.progress==1 and bool(dialog.help_panel.text()))
        dialog.grab().save(str(args.out/'device-selection.png'))
        dialog.accept(); wait(lambda:dialog.options is not None,description='health confirmation')
        controller=host.WorkspaceController(app,korean_profile(args.out/'profile')); window=controller.open(dialog.options)
        wait(lambda:window.source_client.dialog is not None,description='source dialog')
        source=window.source_client.dialog
        check('source picker identifies actual analysis host',device['edge'] in source.target.text())
        check('server input catalog includes configured source',any(i.get('source')==before['source'] for i in source.items))
        available=next((i for i,v in enumerate(source.items) if v.get('source')==args.source),None)
        if available is None:
            source.mode.setCurrentIndex(source.mode.findData('manual')); source.manual.setText(args.source)
        else:
            source.list.setCurrentRow(available); source.picked(None)
        source.grab().save(str(args.out/'source-selection.png')); source.accept()
        wait(lambda:js('return !!window.EfantasDesktop?.ready'),description='workspace ready')
        check('native source delivered to desktop',window.source_client.selection.get('source')==args.source)
        for role in ('beginner','general','developer','researcher','general'):
            js('document.querySelector("#workspace-mode input[value='+role+']").click();return true;'); QTest.qWait(350)
            check('role switch '+role,js('return !!document.querySelector("#main h1")') and not window.page.console_errors)
        check('three accessible panel resize handles',js('return document.querySelectorAll(".panel-resizer[role=separator][tabindex=\\"0\\"]").length===3'))
        window.resize(900,720); QTest.qWait(300)
        check('compact desktop has no main horizontal overflow',js('return document.querySelector("#main").scrollWidth<=document.querySelector("#main").clientWidth+1'))
        window.resize(1440,960)
        route('home')
        js('const e=document.querySelector("#prompt-request");e.value='+json.dumps(args.request)+';e.dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("#prompt-form").requestSubmit();return true;')
        wait(lambda:window.prompt_flow.state.get('phase') in ('question','review','error'),35,'prepare plan')
        if window.prompt_flow.state.get('phase')=='question':
            options=window.prompt_flow.state['question']['options']
            idx=next(i for i,o in enumerate(options) if o['domain']==args.domain and len(o['targets'])==1)
            js('document.querySelector("[data-prompt-choice=\\"'+str(idx)+'\\"]").click();return true;')
            wait(lambda:window.prompt_flow.state.get('phase') in ('review','error'),35,'plan after plain-language choice')
        check('real model reuse plan ready',window.prompt_flow.state.get('phase')=='review',phase=window.prompt_flow.state.get('phase'),message=window.prompt_flow.state.get('message'))
        check('current model reused without deployment',all(m['mode']=='keep' for m in window.prompt_flow.plan['models']))
        check('preparing plan leaves server generation unchanged',api('/api/state')['search_generation']==before['search_generation'])
        snap('review-plan')
        submitted=True
        js('document.querySelector("#prompt-run").click();return true;')
        wait(lambda:window.prompt_flow.state.get('phase') in ('running','error','ended'),180,'real search start')
        state=api('/api/state'); owned_generation=state['search_generation']
        check('prompt starts actual device search',state.get('search',{}).get('status')=='running',phase=window.prompt_flow.state.get('phase'),message=window.prompt_flow.state.get('message'))
        (args.out/'state-running.json').write_text(json.dumps(state,ensure_ascii=False,indent=2))
        snap('running-progress'); route('monitor')
        wait(lambda:js(('return document.querySelector("#monitor-image")?.naturalWidth>0&&!document.querySelector("#monitor-image").hidden&&document.querySelector("#monitor-status").textContent===' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '')),60,'fresh live JPEG (not a retained previous frame)')
        check('actual annotated frame decoded in desktop',js(('return document.querySelector("#monitor-status").textContent===' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '')))
        QTest.qWait(6000); mon=api('/api/monitor')
        (args.out/'monitor-running.json').write_text(json.dumps(mon,ensure_ascii=False,indent=2))
        check('device runtime report received',bool((mon.get('runtime') or {}).get('layers')))
        check('physical device stats received',bool((mon.get('device') or {}).get('ram_total_mb')))
        snap('live-monitor')
        route('chain'); check('real layer blocks rendered',js('return !!document.querySelector(".layer-graph")'))
        snap('layer-graph'); route('results')
        check('results screen reads live search',js('return EfantasDesktop.provider.snapshot().connected&&!!document.querySelector("#main h1")'))
        snap('results'); stop()
        mon=api('/api/monitor'); (args.out/'monitor-stopped.json').write_text(json.dumps(mon,ensure_ascii=False,indent=2))
        check('live runtime releases loaded layers on stop',all(l.get('load_state')!='loaded' for l in (mon.get('runtime') or {}).get('layers',[])))
        check('no renderer errors during device flow',not window.page.console_errors,errors=window.page.console_errors)
        window.close(); window=None
        dialog=host.local_module('connection_dialog').ConnectionDialog(args.out/'profile'); dialog.show()
        wait(lambda:dialog.guide.refresh.isEnabled() and dialog.guide.selected is not None,description='remembered device')
        check('device and analysis purpose remembered',dialog.usage.currentData()=='run')
        check('reopening does not start previous search',(api('/api/state').get('search') or {}).get('status')=='stopped')
    except Exception as error:
        checks.append({'name':'flow completion','ok':False,'error':type(error).__name__+': '+str(error)})
        if window: snap('failure')
    finally:
        if submitted:
            try:
                state=api('/api/state')
                # Only stop our request; never take over a later independent request.
                command=(window.chain_client.command or {}) if window and window.chain_client else {}
                if (command.get('action')=='start_search' and command.get('command_id')
                        and (state.get('search') or {}).get('command_id')==command['command_id']
                        and (owned_generation is None or owned_generation==state['search_generation'])):
                    response=api('/api/search/stop',{'command_id':'desktop-live-cleanup-'+uuid.uuid4().hex,'expected_generation':state['search_generation']})
                    checks.append({'name':'cleanup stop','ok':response.get('ok') is True})
            except Exception as error: checks.append({'name':'cleanup stop','ok':False,'error':str(error)})
        if window: window.close()
        if dialog: dialog.close()
        app.processEvents()
        report={'passed':bool(checks) and all(c['ok'] for c in checks),'checks':checks,'real_device':True,'source':args.source,'request':args.request}
        (args.out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(report,ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1


if __name__=='__main__': raise SystemExit(main())
