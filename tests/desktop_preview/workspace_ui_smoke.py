"""Actual desktop navigation: common analysis, role layouts and legacy expert tools."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'workspace_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import platform
platform.processor()  # Resolve host metadata before the fixture blocks subprocesses.
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--compact-only', action='store_true', help='Check desktop resize and role loading without repeating all feature routes.')
    parser.add_argument('--out', type=Path, help='folder for screenshots and the report (a new temporary folder by default)')
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-workspace-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = None
    options = {}
    if not args.offline:
        fixture = SampleServer(out/'server')
        fixture.seed_configuration()
        fixture.seed_tasks()
        fixture.start()
        options['api_url'] = f'http://127.0.0.1:{fixture.port}'
    window = host.PreviewWindow(korean_profile(out/'profile'), **options)
    steps, checks = [], []
    started = finished = False

    def step(name, source, delay=650, before=None, screenshot=None):
        steps.append((name, source, delay, before, screenshot))

    entry="check(document.querySelector('.workspace-start'),'sample home');" if args.offline else "check(document.querySelector('.wb-input-grid'),'common analysis entry');check(document.querySelectorAll('.wb-input-card[href=\"#photo-tasks\"]').length===4,'four inputs use common analysis');check(!document.querySelector('#flow-request'),'no old search composer on home');"
    step('general layout loads by default', "check(ws().mode==='general','default');check(document.querySelector('#workspace-mode input:checked').value==='general','selector');"+entry+"document.querySelector('#workspace-open').click();check(document.querySelector('#workspace-dialog').open,'mode cards');document.querySelector('#workspace-mode input[value=beginner]').click();check(!document.querySelector('#workspace-switch-overlay').hidden,'loading visible');check(document.querySelector('#main').getAttribute('aria-busy')==='true','busy announced');", delay=1800)
    # The explorer lists one activity-bar section at a time: the workspace section holds the everyday pages,
    # while connections and model preparation sit under their own sections.
    step('beginner common navigation and guide finish loading', "check(ws().mode==='beginner','changed');check(ws().guide,'guide default');check(document.querySelector('#workspace-switch-overlay').hidden,'loading cleared');check(!document.querySelector('#main').hasAttribute('aria-busy'),'busy cleared');const shown=id=>{const e=document.querySelector('#navigation [data-route='+id+']');return !!e&&!e.hidden};const section=name=>document.querySelector('[data-shell-section='+name+']').click();check(['home','photo-tasks','activity','analysis-results'].every(shown),'common navigation');section('inputs');check(shown('connections'),'connections under inputs');section('models');check(['preparation','task-models'].every(shown),'preparation and models under models');section('workspace');check(shown('photo-tasks'),'workspace list again');", screenshot='workspace-beginner.png')
    step('guide choice is independent for each mode', "document.querySelector('#guide-toggle').click();check(!ws().guide,'off');mode('developer');check(!ws().guide,'developer default');mode('beginner');check(!ws().guide,'beginner choice retained');mode('general');check(!ws().guide,'general default');")
    if args.offline:
        step('offline layouts link only to implemented screens', "mode('researcher');check([...document.querySelectorAll('.workspace-shortcuts a')].every(a=>['#search','#results'].includes(a.hash)),'only sample routes');location.hash='search';", screenshot='workspace-offline.png')
        step('enter sample draft', ("const input=document.querySelector('#search-request');input.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ";input.dispatchEvent(new Event('input',{bubbles:true}));mode('developer');"))
        step('draft and technical disclosure survive switch', ("check(document.querySelector('#search-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft');check(document.querySelector('.advanced').open,'developer detail');check(!state().task,'no task');document.querySelector('#search-form').requestSubmit();"))
        step('switching mode cannot confirm a pending request', "check(document.querySelector('#confirm-dialog').open,'pending');mode('beginner');check(document.querySelector('#confirm-dialog').open,'still pending');check(!state().task,'no execution');document.querySelector('#confirm-dialog').close();")
        step('result selection and local read mark remain intact', "location.hash='results';")
        step('mark result and change purpose', "document.querySelector('[data-action=review]').click();window.reviewedIds=state().events.filter(e=>e.reviewed).map(e=>e.id);mode('researcher');check(JSON.stringify(state().events.filter(e=>e.reviewed).map(e=>e.id))===JSON.stringify(window.reviewedIds),'read marks');")
    else:
        # Secondary screens are reached through the activity-bar sections; every listed page must appear under one.
        step('full menu makes secondary screens reachable', "mode('beginner');const seen=new Set();for(const b of document.querySelectorAll('[data-shell-section]')){b.click();document.querySelectorAll('#navigation a[data-route]').forEach(a=>{if(!a.hidden)seen.add(a.dataset.route)})}const missing=[...document.querySelectorAll('#navigation a[data-route]')].map(a=>a.dataset.route).filter(id=>!seen.has(id));check(!missing.length,'all menus '+missing.join(','));document.querySelector('[data-shell-section=models]').click();const link=document.querySelector('nav [href=\"#models\"]');check(link&&!link.hidden,'models link');link.click();")
        step('model selection and filter survive purpose switch', "check(EfantasDesktop.models.snapshot().status==='ready','models');window.cardId=EfantasDesktop.models.snapshot().selected;const input=document.querySelector('#model-query');input.value='sample';input.dispatchEvent(new Event('input',{bubbles:true}));window.cardId=EfantasDesktop.models.snapshot().selected;mode('developer');check(EfantasDesktop.models.snapshot().selected===window.cardId,'selection');check(document.querySelector('#model-query').value==='sample','filter');location.hash='configuration';", delay=1400)
        step('developer reveals configuration detail without changing state', "check(document.querySelector('#config-identifiers').open,'open detail');check(EfantasDesktop.configuration.snapshot().value.runner.revision==='previous-start','runner unchanged');check(!EfantasDesktop.controls&&!EfantasDesktop.restore,'no commands');document.querySelector('[data-action=config-details]').click();", delay=1200, screenshot='workspace-developer.png')
        step('manual disclosure survives server refresh', "check(!document.querySelector('#config-identifiers').open,'manual close');EfantasDesktop.provider.refresh();")
        step('refresh does not reapply presentation defaults', "check(!document.querySelector('#config-identifiers').open,'still closed');mode('researcher');location.hash='tasks';", delay=1200)
        step('researcher sees task evidence by default', "check(EfantasDesktop.tasks.snapshot().status==='ready','tasks');check(document.querySelector('#task-details').open,'task evidence');check(!document.querySelector('#task-execution-details').open,'execution remains folded');location.hash='results';", delay=1200)
        step('researcher shows source information beside the same report', ("check(document.querySelector('.workspace-evidence').textContent.includes('fixture-search'),'query reference');check(document.querySelector('.workspace-evidence').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'sample source');check(!document.querySelector('[data-action=feedback-open]'),'no feedback permission');window.resultId=document.querySelector('.result-row[aria-pressed=true]').dataset.id;document.querySelector('.workspace-evidence').scrollIntoView({block:'end'});"), screenshot='workspace-researcher.png')
        step('beginner keeps result selection while folding technical source panel', "mode('beginner');check(document.querySelector('.result-row[aria-pressed=true]').dataset.id===window.resultId,'same result');check(!document.querySelector('.workspace-evidence'),'folded source detail');document.querySelector('#workspace-more').click();location.hash='chain';")
        step('direct links keep the active secondary route visible', "check(!document.querySelector('nav [href=\"#chain\"]').hidden,'active route');check(document.querySelector('nav [href=\"#chain\"]').getAttribute('aria-current')==='page','current');mode('developer');location.hash='home';", delay=1200)
        step('developer overview uses common analysis while expert tools remain available', ("check(document.querySelector('.wb-input-grid'),'common analysis entry');check(document.querySelector('.wb-page-heading').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'developer explanation');const listed=new Set();for(const b of document.querySelectorAll('[data-shell-section]')){b.click();document.querySelectorAll('#navigation a[data-route]').forEach(a=>{if(!a.hidden)listed.add(a.dataset.route)})}document.querySelector('[data-shell-section=workspace]').click();check(['domains','models','chain','configuration','search','monitor','results'].every(id=>listed.has(id)),'all seven existing expert stages');"), screenshot='workspace-developer-home.png')
        step('major topic collapse starts with a real user action', "const group=document.querySelector('[data-workspace-group=models]');check(group.open,'models expanded');group.querySelector('summary').click();", delay=250)
        step('collapsed topic survives refresh without rerendering it open', "check(document.querySelector('[data-workspace-group=models]').open===false,'collapsed');check(ws().groups.models===false,'fold saved');EfantasDesktop.provider.refresh();", delay=350)
        step('collapsed topic is still collapsed after server refresh', "check(document.querySelector('[data-workspace-group=models]').open===false,'refresh kept fold');mode('general');", delay=1100)
        step('major topics have independent folds for each user role', "check(document.querySelector('[data-workspace-group=models]').open,'general unaffected');mode('developer');check(!document.querySelector('[data-workspace-group=models]').open,'developer choice retained');", delay=300)
        # Feature search moved from a list on the home page to the command palette (Ctrl K), which
        # commands_ui_smoke.py exercises; this smoke keeps to role switching and layout.
        for role in ('beginner','general','developer','researcher'):
            step(role+' user-card switch shows loading before painting', "document.querySelector('#workspace-open').click();document.querySelector('#workspace-mode input[value="+role+"]').click();check(!document.querySelector('#workspace-switch-overlay').hidden,'switch overlay');check(document.querySelector('#main').getAttribute('aria-busy')==='true','busy');",delay=200)
            step(role+' user-card switch finishes with the same native permissions', "check(ws().mode==="+json.dumps(role)+",'role');check(document.querySelector('#workspace-switch-overlay').hidden,'loaded');check(!EfantasPlatform.sampleControl&&!EfantasPlatform.restoreControl&&!EfantasPlatform.feedbackApi,'no permissions added');location.hash='home';",delay=650,screenshot='workspace-'+role+'-home.png')
    # A small window may keep the assistant as its own pane or as a tab behind the work area; a visible assistant must
    # not sit over the content, and the user can fold it and open it again.
    step('small window retains readable content and folds the default assistant', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow');check(document.querySelector('#workspace-open').getBoundingClientRect().width>0,'selector visible');const panel=document.querySelector('#assistant-panel'),m=document.querySelector('#main').getBoundingClientRect(),a=panel.getBoundingClientRect(),seen=!panel.hidden&&panel.checkVisibility({checkOpacity:true,checkVisibilityCSS:true});check(!seen||a.left>=m.right-1||a.top>=m.bottom-1||a.right<=m.left+1||a.bottom<=m.top+1,'default assistant does not cover content '+JSON.stringify({seen,a:[a.left,a.top,a.right,a.bottom].map(Math.round),m:[m.left,m.top,m.right,m.bottom].map(Math.round)}));if(!panel.hidden)document.querySelector('#assistant-hide').click();check(panel.hidden&&document.querySelector('#assistant-toggle').getAttribute('aria-expanded')==='false','collapsed state announced');mode('researcher');", before=lambda: window.resize(760,650), screenshot='workspace-small.png')
    step('small window user can explicitly open the assistant drawer', "document.querySelector('#assistant-toggle').click();check(!document.querySelector('#assistant-panel').hidden,'user opened assistant');check(document.querySelector('#assistant-toggle').getAttribute('aria-expanded')==='true','opened state announced');",delay=250)
    step('resizing within small layout keeps an explicitly opened drawer', "check(!document.querySelector('#assistant-panel').hidden,'explicit opening preserved');document.querySelector('#assistant-hide').click();check(document.querySelector('#assistant-panel').hidden,'user can close it');",delay=350,before=lambda:window.resize(700,650))
    step('persist selected mode before reload', "check(ws().mode==='researcher','saved mode');", before=lambda: window.view.reload(), delay=1800)
    step('reloaded layout retains guide and native capability scope', "check(ws().mode==='researcher','restored mode');check(!EfantasPlatform.feedbackApi&&!EfantasPlatform.sampleControl&&!EfantasPlatform.restoreControl,'no new bridge');")
    if args.compact_only:
        steps=[item for item in steps if item[0].startswith(('general layout','beginner common','small window','resizing within','persist selected','reloaded layout'))]

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            checks.append({'name':'harness','ok':False,'error':str(error)})
        checks.append({'name':'no renderer errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        requests = fixture.requests if fixture else []
        checks.append({'name':'all server requests remain GET','ok':all(m=='GET' for m,p in requests)})
        window.close()
        if fixture:
            fixture.stop()
        checks.append({'name':'no external device process or model calls','ok':not fixture or not fixture.blocked})
        report={'passed':all(c['ok'] for c in checks),'checks':checks,'offline':args.offline,'requests':requests,'output':str(out)}
        (out/'workspace-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'passed':report['passed'],'checks':len(checks),'failures':[c for c in checks if not c['ok']],'output':str(out)},ensure_ascii=False),flush=True)
        app.exit(0 if report['passed'] else 1)

    def next_step():
        if not steps:
            finish()
            return
        name, source, delay, before, screenshot = steps.pop(0)
        if before:
            before()
        def execute():
            js="JSON.stringify((()=>{const check=(value,msg)=>{if(!value)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const ws=()=>EfantasDesktop.workspace.snapshot();const mode=id=>{EfantasDesktop.workspace.select(id);};try{"+source+";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(raw):
                value=json.loads(raw) if raw else {'ok':False,'error':'no renderer result'}
                checks.append({'name':name,**value})
                if not value['ok']:
                    window.view.grab().save(str(out/'failure.png'))
                    finish()
                elif screenshot:
                    def capture():
                        window.view.grab().save(str(out/screenshot))
                        next_step()
                    QTimer.singleShot(650,capture)
                else:
                    next_step()
            window.page.runJavaScript(js,done)
        QTimer.singleShot(delay,execute)

    def loaded(ok):
        nonlocal started
        if started:
            return
        started=True
        next_step() if ok else finish('load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(180000,lambda:finish('timeout'))
    return app.exec()


if __name__=='__main__':
    raise SystemExit(main())
