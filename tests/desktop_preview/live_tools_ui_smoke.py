"""Opt-in real-server desktop tools and reversible model/configuration acceptance.

No fixture. --device-changes swaps an already installed detector and restores it.
Never starts training, promotes candidates, edits existing labels, or stops another run.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'live_tools_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time
import urllib.request
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('live_tools_host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url',default='http://127.0.0.1:8790')
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--device-changes',action='store_true')
    parser.add_argument('--mcp-python',type=Path)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);checks=[];mcp=None;changed=False
    window=host.PreviewWindow(korean_profile(args.out/'profile'),api_url=args.api_url,
        save_picker=lambda name:str(args.out/name),allow_configuration=args.device_changes,
        allow_model_deploy=args.device_changes,allow_restore=args.device_changes)
    window.show()
    def check(name,ok,**extra):
        row={'name':name,'ok':bool(ok),**extra};checks.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
        if not ok:raise AssertionError(name)
    def wait(test,description,timeout=20):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if test():return
            QTest.qWait(80)
        raise TimeoutError(description)
    def js(code,page=None):
        values=[];(page or window.page).runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append)
        wait(lambda:bool(values),'JavaScript response',8)
        return json.loads(values[0]) if values[0] else None
    def route(name):js('location.hash='+json.dumps(name)+';return true;');QTest.qWait(1000)
    def set_value(ident,value):
        js('const e=document.getElementById('+json.dumps(ident)+');e.value='+json.dumps(value)+';e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
    def click(selector):js('document.querySelector('+json.dumps(selector)+').click();return true;')
    def visible(selector):return js('return !!document.querySelector('+json.dumps(selector)+')')
    def api(path):
        with urllib.request.urlopen(args.api_url+path,timeout=20) as r:return json.load(r)
    def settle(label,timeout=45):
        wait(lambda:not window.chain_client.busy and not window.chain_client.unresolved,label,timeout)
        check(label,window.chain_client.state.get('outcome')=='saved',outcome=window.chain_client.state.get('outcome'),message=window.chain_client.state.get('message'))
        QTest.qWait(1300)
    def toggle(enabled):
        route('chain');set_value('chain-edit-name','verifier');QTest.qWait(200)
        if visible('[data-action=chain-reset]'):
            click('[data-action=chain-reset]');QTest.qWait(200)
        set_value('chain-edit-enabled','true' if enabled else 'false');click('[data-action=chain-review]')
        wait(lambda:js('return document.querySelector("#chain-dialog").open'),'layer review')
        click('#chain-accept');click('#chain-save');settle('verifier '+('enabled' if enabled else 'disabled'))
    def restore():
        route('configuration')
        wait(lambda:js('return EfantasDesktop.configuration.snapshot().status==="ready"'),'configuration ready')
        js('EfantasDesktop.configuration.select("detector");return true;');QTest.qWait(250)
        click('[data-action=config-restore-review]')
        wait(lambda:js('return document.querySelector("#config-restore-dialog").open'),'restore review')
        window.grab().save(str(args.out/'restore-review.png'))
        click('#config-restore-accept');click('#config-restore-confirm');settle('original detector restored',60)
    baseline=None
    try:
        wait(lambda:js('return !!globalThis.EfantasDesktop?.provider?.snapshot().connected'),'live app')
        route('settings')
        old=window.desktop_settings.term_help;click('#term-help-enabled')
        wait(lambda:window.desktop_settings.term_help!=old,'term help setting')
        check('term help off/on persists to native settings',True);click('#term-help-enabled')
        wait(lambda:window.desktop_settings.term_help==old,'term help restored')
        set_value('app-zoom','110');wait(lambda:window.view.zoomFactor()==1.1,'zoom applies')
        check('zoom applies without recreating workspace',True);set_value('app-zoom','100')
        route('progress')
        for ident,key in [('sidebar',Qt.Key.Key_Right),('assistant',Qt.Key.Key_Left),('workflow',Qt.Key.Key_Up)]:
            before=js('return EfantasPanels.snapshot().preferred['+json.dumps(ident)+'];')
            js('document.querySelector("#'+ident+'-resizer").focus();return true;')
            QTest.keyClick(window.view.focusProxy() or window.view,key);QTest.qWait(200)
            check(ident+' panel resizes',js('return EfantasPanels.snapshot().preferred['+json.dumps(ident)+'];')!=before)
        route('results');wait(lambda:visible('[data-action=export]'),'existing result')
        event_id=js('return document.querySelector("[data-action=export]").dataset.id')
        click('[data-action=review]');QTest.qWait(250)
        check('result local review toggles',js('return EfantasDesktop.provider.snapshot().events.find(e=>e.id==='+json.dumps(event_id)+').reviewed'))
        click('[data-action=review]');click('[data-action=export]')
        wait(lambda:any(args.out.glob('*.json')),'JSON result exported')
        check('actual result exported as JSON',any(json.loads(p.read_text()) for p in args.out.glob('*.json')))
        route('tools');check('seven existing server tools offered',js('return document.querySelectorAll("[data-server-tool]").length===7'))
        for ident,selector in [('offline','#btn-run'),('logs','#btn-ask'),('review','#sessions'),('device','#btn-refresh'),('search','#btn-start'),('monitor','canvas'),('dashboard','nav')]:
            window.server_tools.openTool(ident);entry=window.server_tools.entries[ident];page=entry['page']
            wait(lambda:js('return document.readyState!=="loading"&&!!document.querySelector('+json.dumps(selector)+');',page),ident+' tool DOM',25)
            QTest.qWait(400)
            check(ident+' live server tool renders',not page.errors,errors=page.errors)
            check(ident+' server tool isolated from native commands',page.webChannel() is None and page.profile().isOffTheRecord())
            window.server_tools.closeTab(window.server_tools.tabs.indexOf(entry['widget']));QTest.qWait(100)
        if args.mcp_python:
            mcp=host.local_module('assistant_mcp').McpReader()
            mcp.start(str(args.mcp_python),str(ROOT/'deploy/pc_tools/mcp_server.py'),args.api_url)
            wait(lambda:mcp.status!=_KO['text_001'],'MCP initialize')
            check('actual stdio MCP read connection',mcp.status==_KO['text_002'],status=mcp.status)
            for name in sorted(mcp.tools):
                values=[];mcp.call(name,values.append);wait(lambda:bool(values),name+' MCP result')
                check('MCP '+name,not values[0].get('error') and not values[0].get('isError'))
            mcp.close()
        if args.device_changes:
            d=api('/api/device'); baseline=d['chain']
            check('device idle before reversible changes',not d['job']['running'] and (d.get('search') or {}).get('status') not in ('running','deploying'))
            (args.out/'baseline.json').write_text(json.dumps(baseline,ensure_ascii=False,indent=2))
            check('verifier originally enabled',baseline['layers']['verifier'].get('enabled',True))
            changed=True;toggle(False);toggle(True)
            check('layer parameters restored exactly',api('/api/device')['chain']['layers']==baseline['layers'])
            options=api('/api/device/base_options')['options'];target='hf:PekingU/rtdetr_r18vd_coco_o365'
            check('alternate detector already installed',any(o['card_id']==target and o.get('engine_on_device') and o.get('selectable') for o in options))
            check('alternate differs from original',baseline['layers']['detector']['card_id']!=target)
            route('models');wait(lambda:js('return EfantasDesktop.models.snapshot().status==="ready"'),'model library')
            js('EfantasDesktop.models.select('+json.dumps(target)+');return true;');QTest.qWait(250)
            set_value('model-deploy-slot','detector');click('[data-action=deploy-review]')
            wait(lambda:js('return document.querySelector("#deploy-dialog").open'),'deploy review')
            check('model replacement requires acknowledgement',js('return document.querySelector("#deploy-confirm").disabled'))
            window.grab().save(str(args.out/'deploy-review.png'))
            click('#deploy-accept');click('#deploy-confirm');settle('cached alternate model deployed',180)
            check('actual remote manifest contains new detector',api('/api/device?refresh=1')['remote']['manifest']['layers']['detector']['card_id']==target)
            restore()
            after=api('/api/device?refresh=1')
            check('original chain and layers restored locally and remotely',after['chain']['layers']==baseline['layers'] and after['chain']['chain_names']==baseline['chain_names'] and after['manifest_synced'])
            changed=False
        check('desktop renderer has no errors',not window.page.console_errors,errors=window.page.console_errors)
        window.grab().save(str(args.out/'completed.png'))
    except Exception as error:
        checks.append({'name':'tools completion','ok':False,'error':type(error).__name__+': '+str(error)})
        window.grab().save(str(args.out/'failure.png'))
    finally:
        if changed and baseline:
            try:
                if not window.chain_client.busy and not window.chain_client.unresolved:
                    now=api('/api/device')['chain']['layers']
                    if now.get('verifier',{}).get('enabled',True) is False:toggle(True)
                    if now['detector']['card_id']!=baseline['layers']['detector']['card_id']:restore()
                checks.append({'name':'cleanup matches original configuration','ok':api('/api/device')['chain']['layers']==baseline['layers']})
            except Exception as error:checks.append({'name':'cleanup configuration','ok':False,'error':str(error)})
        if mcp:mcp.close()
        window.close();app.processEvents()
        result={'passed':all(c['ok'] for c in checks),'real_server':True,'device_changes':args.device_changes,'checks':checks}
        (args.out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
