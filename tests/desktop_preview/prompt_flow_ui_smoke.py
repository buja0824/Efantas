"""One prompt -> one review -> real deploy/search handlers with synthetic edge work."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'prompt_flow_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT
from restart_fixture import seed_restart
from deploy_fixture import seed_deploy

spec = importlib.util.spec_from_file_location('host', ROOT/'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec); spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-prompt-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    import platform
    platform.processor()  # Resolve uname before fixture blocks external subprocesses.
    fixture = SampleServer(out/'server')
    seed_restart(fixture)
    seed_deploy(fixture)
    domain = {'domain': 'garden_test', 'version': '1', 'display_name': {'ko': _KO['text_001']},
              'targets': {'leaf': {'kind': 'object', 'display_name': {'ko': _KO['text_002']}, 'detector_classes': ['leaf'], 'regions': {'full': 1.0}, 'groups': {}}}, 'relations': {}, 'aux_groups': {}}
    (fixture.ops.domain_defs.DOMAIN_DIR/'garden_test.json').write_text(json.dumps(domain))
    card = fixture.ops.R.new_card(source='hf', name='sample/automatic-leaf', license='mit', family='rtdetr', task='object-detection')
    card.update(classes=['leaf'], targets={'leaf': ['leaf']}, compat={'ok': True})
    fixture.ops.R.save(card)
    man = fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
    man['layers']['detector'].update(classes=['person'], targets={'person': ['person']})
    fixture.ops.R.save_manifest(man)
    fixture.config_remote['manifest'] = copy.deepcopy(man)
    fixture.ops.DEV['remote'] = copy.deepcopy(fixture.config_remote)
    fixture.ops.STATE['search'] = None
    fixture.deploy_release.clear()
    fixture.preview_enabled = True
    fixture.ops.cq.compile_request = lambda request, *args, **kwargs: fixture.ops._sample_spec(request, args[2] if len(args)>2 else kwargs.get('domain'))
    original_app = fixture.app
    async def scoped_app(scope, receive, send):
        # Current deployments bind commands to a server ID. Return the actual
        # fixture server's envelope without probing host hardware. Keep POSTs
        # and all other reads behind the original disposable fixture fence.
        if scope['type'] == 'http' and scope['method'] == 'GET' and scope['path'] == '/api/v1/capabilities':
            fixture.requests.append(('GET', scope['path']))
            await fixture.ops._v1_ok({})(scope, receive, send)
            return
        await original_app(scope, receive, send)
    fixture.app = scoped_app
    fixture.start()
    window = host.PreviewWindow(korean_profile(out/'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_search=True, allow_model_deploy=True, allow_configuration=True, allow_stop=True)
    window.compatibility_client.close()  # Cancel the startup physical-GPU probe.

    def resume_fixture_compatibility():
        # The initial singleShot(recheck) has finished while closed. Resume only
        # read-only polling of our disposable server, including its synthetic
        # model metadata. Leaving the client closed would disable every start
        # button and abandon deployment-estimate callbacks. Never call recheck.
        client = window.compatibility_client
        client.host.update(gpu_status='unavailable', gpus=[])
        client.closed = False
        client.timer.start()
        client.refresh()
    window.prompt_flow.discovery = None  # External discovery has its own bounded fixture test.
    window.prompt_flow.model_selections = None  # This fixture deliberately has no GGUF registry.
    window.chain_client.capability_guard = lambda action: ''  # Synthetic device; no hardware operations.
    window.interactive_exit = True
    results, steps = [], []
    started = finished = False

    def step(name, source, delay=500, before=None, screenshot=None):
        steps.append((name, source, delay, before, screenshot))

    step('missing prerequisites are explained before skipping to blocks', "location.hash='progress';", delay=1800)
    step('future step guides back to the request without commands', ('document.querySelector(\'[data-prompt-step="3"]\').click();check(document.querySelector(\'.guide-notice\').textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'explains prerequisite');check(document.querySelector('.work-guidance .guide-kind').textContent===" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ",'required');check(document.querySelector('.work-terminal'),'terminal pane');document.querySelector('.work-guidance [data-guide-go]').click();"),before=resume_fixture_compatibility)
    step('guide locates and highlights the actual input', "check(document.activeElement.id==='prompt-request','focused request');check(document.querySelector('#prompt-request').dataset.currentAction==='true','highlight');check(document.querySelector('.work-guidance').getBoundingClientRect().right<=document.querySelector('.work-terminal').getBoundingClientRect().left+1,'two columns');location.hash='progress';", before=lambda: results.append({'name':'guidance sends no deploy or search', 'ok':not fixture.deploy_posts and not fixture.restart_posts}))
    step('legacy progress offers one sentence entry', ("check(EfantasDesktop.ready,'ready');check(EfantasPlatform.promptFlow,'native flow');check(location.hash==='#progress','legacy progress route');set('prompt-request'," + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ");document.querySelector('#prompt-form').requestSubmit();"), delay=1600, screenshot='prompt-home.png')
    step('one plan explains reused or selected models and video', "check(location.hash==='#progress','progress route');check(EfantasDesktop.flow.snapshot().phase==='review',JSON.stringify(EfantasDesktop.flow.snapshot()));check(document.querySelector('#prompt-run'),'single confirmation');check(document.querySelector('.prompt-plan').textContent.includes('sample/automatic-leaf'),'selected model');check(document.querySelector('.prompt-plan').textContent.includes('fixture=0'),'source');check(!document.querySelector('dialog[open]'),'no sequence of dialogs');", delay=1800, screenshot='prompt-plan.png', before=lambda: results.append({'name': 'preparation sends no mutation', 'ok': not fixture.deploy_posts and not fixture.restart_posts}))
    step('open previous steps and optional work explanation before polling', "window.historyPanel=document.querySelector('[data-key=prompt-history]');check(historyPanel,'history exists');historyPanel.querySelector('summary').click();document.querySelector('.work-options summary').click();EfantasDesktop.flow.connect();EfantasDesktop.provider.refresh();")
    step('polling preserves disclosure identity and open state', "check(document.querySelector('[data-key=prompt-history]')===historyPanel,'same DOM node');check(historyPanel.open,'history stays open');check(document.querySelector('.work-options').open,'optional details stays open');check(document.querySelector('.work-guidance [data-guide-go]').dataset.guideGo==='interpretation','missing consent named');document.querySelector('.work-guidance [data-guide-go]').click();",delay=2100,screenshot='guidance-review.png')
    step('guide focuses interpretation and a deliberately closed history stays closed', "check(document.activeElement.classList.contains('prompt-interpretation'),'focus interpretation');historyPanel.querySelector('summary').click();EfantasDesktop.provider.refresh();")
    step('closed disclosures stay closed after refresh', "check(!historyPanel.open,'closed stays closed');document.querySelector('[data-prompt-step=\"3\"]').click();",delay=1600)
    step('editable graph preserves a draft and requires interpretation consent', "check(document.querySelector('.gc-plane'),'canvas');check(document.querySelector('#prompt-run').getAttribute('aria-disabled')==='true','consent required');const node=document.querySelector('[data-gc-node=detector]');node.focus();node.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));check(EfantasDesktop.flow.composer.snapshot().positions.detector.x===340,'keyboard move');document.querySelector('#prompt-accept-interpretation').click();check(document.querySelector('#prompt-run').getAttribute('aria-disabled')!=='true','review unlocked');")
    step('narrow panes wrap without losing the current action', "check(document.querySelector('.work-guidance [data-guide-go]'),'guide remains');check(document.documentElement.scrollWidth<=document.documentElement.clientWidth+1,'no horizontal overflow');check(document.querySelector('.work-guidance [data-guide-go]').dataset.guideGo==='start','start after consent');",before=lambda:window.resize(1000,800),screenshot='guidance-ready.png')
    step('restore roomy layout without resetting input or disclosures', "check(document.querySelector('.work-guidance [data-guide-go]').dataset.guideGo==='start','guide retained');", before=lambda:window.resize(1440,940))
    step('previous stages preserve the request and block draft', ('window.savedBlocks=JSON.stringify(EfantasDesktop.flow.composer.snapshot().rows);document.querySelector(\'[data-prompt-step="1"]\').click();check(document.querySelector(\'.prompt-view\').dataset.viewStep===\'1\',\'request step\');check(document.querySelector(\'#prompt-request\').value===' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ',\'request retained\');check(getComputedStyle(document.querySelector(\'.graph-composer\')).display===\'none\',\'editing view\');document.querySelector(\'[data-prompt-action=resume-review]\').click();check(document.querySelector(\'.prompt-view\').dataset.viewStep===\'2\',\'interpretation step\');document.querySelector(\'[data-prompt-step="3"]\').click();check(JSON.stringify(EfantasDesktop.flow.composer.snapshot().rows)===savedBlocks,\'blocks preserved\');check(document.querySelector(\'#prompt-run\').getAttribute(\'aria-disabled\')!==\'true\',\'confirmed input unchanged\');'))
    for mode in ('beginner','general','developer','researcher'):
        step('select '+mode+' layout', "document.querySelector('input[name=workspace-mode][value="+mode+"]').click();")
        step(mode+' retains graph and global controls', "check(EfantasDesktop.workspace.snapshot().mode==='"+mode+"','role applied');check(document.querySelector('.graph-composer'),'graph');check(document.querySelector('[data-lifecycle=stop]'),'global stop');" + ("check(document.querySelector('.gc-inspector details'),'research parameters');" if mode=='researcher' else ''), delay=600)
    step('optional CV block is a draft until validated', "document.querySelector('[data-composer=add-picker]').click();const option=document.querySelector('[data-composer-add=verifier]');check(option&&!option.disabled,'optional verifier advertised');option.click();check(EfantasDesktop.flow.composer.snapshot().rows.some(r=>r.name==='verifier'),'verifier draft');check(document.querySelector('#prompt-run').getAttribute('aria-disabled')==='true','draft cannot bypass validation');document.querySelector('[data-composer=validate]').click();")
    step('validated optional block can be removed before deployment', "check(EfantasDesktop.flow.snapshot().plan.steps.some(s=>s.name==='verifier'),'native plan includes verifier');document.querySelector('[data-gc-node=verifier]').click();document.querySelector('[data-composer=remove]').click();document.querySelector('[data-composer=validate]').click();")
    step('draft preset and undo do not mutate server', "document.querySelector('[data-composer=light]').click();document.querySelector('[data-composer=undo]').click();document.querySelector('[data-composer=validate]').click();")
    def drag():
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        points=[]
        window.page.runJavaScript("(()=>{const n=document.querySelector('[data-gc-node=detector]');n.scrollIntoView({block:'center',inline:'center'});const r=n.getBoundingClientRect();return JSON.stringify([r.x+30,r.y+25]);})()",points.append)
        for _ in range(20):
            if points:break
            QTest.qWait(20)
        if not points or not points[0]:raise AssertionError('node coordinates')
        point=json.loads(points[0]);start=QPoint(int(point[0]),int(point[1]));view=window.view.focusProxy()
        # WebEngine forwards native input asynchronously. Deliver each event
        # before releasing the pointer; a zero-interval release can overtake
        # the synthetic move in an offscreen test. Keep the real pointer path.
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,start)
        QTest.qWait(60)
        QTest.mouseMove(view,start+QPoint(40,20),100)
        QTest.qWait(60)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,start+QPoint(40,20))
        QTest.qWait(60)
    step('pointer drag changes layout without changing model commands', "check(EfantasDesktop.flow.composer.snapshot().positions.detector.x>=375,'pointer moved block');check(document.querySelector('.gc-node').getBoundingClientRect().width>100,'canvas rendered');",before=drag,screenshot='prompt-canvas.png')
    step('one confirmation starts model preparation', "check(document.querySelector('#prompt-run').getAttribute('aria-disabled')!=='true','ready after graph check');check(!document.querySelector('#prompt-run').disabled,'fixture compatibility allows start');document.querySelector('#prompt-run').click();")
    step('progress presents real deployment while search waits', ("check(EfantasDesktop.flow.snapshot().active,'active');check(document.querySelector('#prompt-now-title').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'deploying');check(!document.querySelector('#prompt-run'),'no duplicate start');location.hash='models';"), delay=1100, screenshot='prompt-deploying.png')
    def minimize():
        window.close()
        results.append({'name':'window close enters native exit choices','ok':window.lifecycle.dialog is not None and not window.closed})
        window.lifecycle.minimize()
        results.append({'name':'minimize keeps same workflow and client','ok':window.isMinimized() and window.prompt_flow.active and not window.closed})
        window.showNormal()
    step('minimize and restore preserve the in-flight deployment', "check(EfantasDesktop.flow.snapshot().active,'active after restore');", before=minimize)
    step('changing tabs does not interrupt the native workflow', "check(EfantasDesktop.flow.snapshot().active,'still active');location.hash='progress';", delay=700, before=lambda: results.append({'name': 'only deploy was submitted', 'ok': len(fixture.deploy_posts)==1 and not fixture.restart_posts}))
    step('deployment completion automatically starts the search', ("check(EfantasDesktop.flow.snapshot().phase==='running',JSON.stringify(EfantasDesktop.flow.snapshot()));check(document.querySelector('#prompt-now-title').textContent===" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ",'running banner');check(document.querySelectorAll('.prompt-steps .done').length===2,'preparation completed');"), delay=6500, before=lambda: fixture.deploy_release.set(), screenshot='prompt-running.png')
    step('one search follows one deploy', ("check(document.querySelector('.prompt-now').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'original request');"), before=lambda: results.append({'name': 'exactly one deploy then one search', 'ok': len(fixture.deploy_posts)==1 and len(fixture.restart_posts)==1 and fixture.restart_posts[0]['request']==_KO['text_005']}))
    step('automatic flow releases shared controls after start', "check(!EfantasDesktop.chainControl.snapshot().busy,'workflow lock released');location.hash='search';")
    step('stop is available without manual receipt refresh', "check(!document.querySelector('[data-action=stop-review]').disabled,'stop enabled after automatic start');location.hash='progress';")
    step('unrecognized wording leads to an easy choice', ("set('prompt-request'," + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ");document.querySelector('#prompt-form').requestSubmit();"))
    step('choice asks for a target rather than a model identifier', ("check(EfantasDesktop.flow.snapshot().phase==='question','question');check(document.querySelector('.prompt-choice-grid'),'plain choices');check(document.querySelector('.prompt-choice-grid').textContent.includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'vehicle option');"), delay=1000, screenshot='prompt-choice.png')
    step('cancel after a question sends no extra command', "EfantasPlatform.promptFlow.cancel();", before=lambda: results.append({'name': 'question is read only', 'ok': len(fixture.deploy_posts)==1 and len(fixture.restart_posts)==1}))

    def seed_discovery():
        local_file=out/'synthetic-model.gguf';local_file.write_bytes(b'GGUFfixture-only')
        window.model_discovery.add_files([str(local_file)],'edge_llm')
        window.model_discovery._fetch=lambda url, callback: QTimer.singleShot(30,lambda:callback([{'id':'demo/new-cv','pipeline_tag':'object-detection','downloads':20}]))
        window.model_discovery._llm=lambda instruction,data,properties,callback: QTimer.singleShot(30,lambda:callback({'domain_index':-1,'queries':[{'task':'object-detection','query':'car'}],'summary':_KO['text_010']} if 'domains' in data else {'order':['hf:demo/new-cv'],'summary':_KO['text_011']}))
        window.assistant_client.profiles['chat']={'provider':'openai','model':'fixture','key':'synthetic-only'}
    step('model discovery and local candidates are available without navigating away', ("check(EfantasPlatform.modelDiscovery,'native discovery');set('discovery-query'," + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ");document.querySelector('[data-discovery=search]').click();"),before=seed_discovery)
    step('LLM discovery renders actual HF results and unregistered local blocks separately', ('check(EfantasModelDiscovery.snapshot().llm_used,\'LLM stages\');check(document.querySelector(\'.model-discovery\').textContent.includes(\'synthetic-model.gguf\'),\'local candidate\');check(document.querySelector(\'.model-discovery\').textContent.includes(\'demo/new-cv\'),\'HF result\');check(document.querySelector(\'[data-model-id="hf:demo/new-cv"]\').closest(\'article\').querySelector(\'.model-origin\').textContent===' + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + ",'per-model recommendation badge');check([...document.querySelectorAll('.discovery-model')].find(e=>e.textContent.includes('synthetic-model.gguf')).querySelector('.model-origin').textContent===" + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + ",'local provenance');check(document.querySelector('.model-discovery').textContent.includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'not deployable yet');document.querySelector('.model-discovery').scrollIntoView({block:'start'});"),delay=700,screenshot='model-discovery.png')
    step('select an HF result to review registration', "document.querySelector('[data-discovery=register]').click();")
    step('HF candidate opens existing registration review without a write', "check(location.hash==='#models','model library');check(EfantasDesktop.registration.snapshot().draft.name==='demo/new-cv','candidate copied');check(!EfantasDesktop.registration.snapshot().preparation.result,'review still required');",before=lambda:results.append({'name':'discovery does not deploy or start another search','ok':len(fixture.deploy_posts)==1 and len(fixture.restart_posts)==1}))

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        fixture.deploy_release.set()
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        if error or any(not r['ok'] for r in results):
            (out/'native-state.json').write_text(json.dumps({'chain':window.chain_client.state,'flow':window.prompt_flow.state,'requests':window.chain_client.requests},ensure_ascii=False,indent=2))
        results.extend([{'name':'no renderer errors','ok':not window.page.console_errors,'errors':window.page.console_errors},
                        {'name':'no real device/model calls','ok':not fixture.blocked}])
        if not all(r['ok'] for r in results):
            window.view.grab().save(str(out/'failure.png'))
        window.exit_approved=True; window.close(); fixture.stop()
        result = {'passed': all(r['ok'] for r in results), 'checks': results, 'output': str(out)}
        (out/'prompt-ui.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        print(json.dumps(result, ensure_ascii=False), flush=True)
        app.exit(0 if result['passed'] else 1)

    def next_step():
        if not steps:
            finish(); return
        name, source, delay, before, screenshot = steps.pop(0)
        if before:
            try: before()
            except Exception as exc: finish(exc); return
        def run():
            js = "JSON.stringify((()=>{const check=(v,m)=>{if(!v)throw Error(m)};const set=(id,v)=>{const el=document.getElementById(id);el.value=v;el.dispatchEvent(new Event('input',{bubbles:true}))};try{"+source+";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(raw):
                result = json.loads(raw) if raw else {'ok':False,'error':'no renderer result'}
                results.append({'name':name,**result})
                if not result['ok']: finish(); return
                if screenshot:
                    def capture():
                        window.view.grab().save(str(out/screenshot)); next_step()
                    QTimer.singleShot(180,capture)
                else: QTimer.singleShot(0,next_step)
            window.page.runJavaScript(js, done)
        QTimer.singleShot(delay, run)

    def loaded(ok):
        nonlocal started
        if started: return
        started = True
        next_step() if ok else finish('load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(60000,lambda:finish('timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
