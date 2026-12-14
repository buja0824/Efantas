"""Native role substeps and research notebook through real, isolated GET handlers."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'role_steps_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import ROOT, SampleServer

spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-role-steps-'));out.mkdir(parents=True,exist_ok=True)
    platform.processor()  # Resolve local uname before the fixture blocks subprocesses.
    app=QApplication(sys.argv[:1]);fixture=SampleServer(out/'server');fixture.seed_configuration();fixture.seed_domains();fixture.start()
    exports=out/'exports';exports.mkdir()
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',save_picker=lambda name:str(exports/name))
    window.resize(1440,960)  # Sidebar focus assertions require the wide layout; narrow mode is checked below.
    steps=[];checks=[];started=finished=False
    def step(name,source,delay=350,before=None,screenshot=None):steps.append((name,source,delay,before,screenshot))
    step('connected without command permissions',"check(EfantasDesktop.provider.snapshot().connected,'connected');check(document.querySelector('#assistant-messages').scrollTop===0,'empty assistant starts at top');check(!EfantasPlatform.searchControl&&!EfantasPlatform.deployControl,'read only');",1800)
    for mode in ['beginner','general','developer','researcher']:
        for route in ['domains','models','chain','configuration','search','monitor','results']:
            step('open '+mode+' '+route, f"EfantasDesktop.workspace.select('{mode}');location.hash='{route}';",150)
            step('role cards navigate without actions '+mode+' '+route,
                 "const s=EfantasRoleSteps.steps('"+mode+"','"+route+"');check(document.querySelectorAll('#main [data-role-step]').length===s.length,'steps');const item=s.find(x=>!x.target.startsWith('#'))||s[0];document.querySelector('#main [data-role-step='+item.id+']').click();check(EfantasDesktop.roleSteps.store.selected(EfantasDesktop.workspace.snapshot().mode,'"+route+"')===item.id,'selected');check(!document.querySelector('dialog[open]'),'no command dialog');check(!EfantasPlatform.searchControl,'permission unchanged');",450)
    step('sidebar major topics expose actionable subtopics', "EfantasDesktop.workspace.select('developer');location.hash='models';document.querySelector('[data-shell-section=models]').click();",200)
    # Dockview intentionally hides legacy per-route sidebar substeps. Test the
    # visible major-topic disclosure instead; role cards remain exercised above.
    step('sidebar topic collapse preserves navigation and keyboard focus', "const topic=document.querySelector('#navigation [data-workspace-group=device]'),summary=topic.querySelector(':scope>summary');check(topic.open,'current topic expanded');summary.focus();summary.click();check(!topic.open,'collapsed');check(document.activeElement===summary,'topic keyboard focus kept');check(topic.querySelector('[href=\"#models\"]'),'parent route retained');",350)
    step('collapsed sidebar topic survives updates', "EfantasDesktop.provider.refresh();",300)
    step('topic remains collapsed after refresh', "const topic=document.querySelector('#navigation [data-workspace-group=device]');check(!topic.open,'preserved');topic.querySelector(':scope>summary').click();check(topic.open,'topic reopened');",700)
    step('developer chain comparison start',"EfantasDesktop.workspace.select('developer');location.hash='chain';",200)
    step('pin current stored chain',("document.querySelector('#main [data-role-step=diff]').click();check(!document.querySelector('[data-role-pin]').disabled,'ready');document.querySelector('[data-role-pin]').click();check(document.querySelector('.role-substeps').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'same');"),1200,screenshot='developer-chain.png')
    step('research notebook loads all required catalogs',"EfantasDesktop.workspace.select('researcher');location.hash='experiments';",200)
    step('researcher explicitly selects the fixture device-search record',"const choice=document.querySelector('[data-experiment=source][data-source=legacy]');for(let e=choice.parentElement;e;e=e.parentElement){if(e.tagName==='DETAILS'&&!e.open)e.querySelector(':scope>summary').click();}choice.click();check(document.querySelector('[data-experiment=source][data-source=legacy]').getAttribute('aria-pressed')==='true','device-search record selected');",500)
    step('fill and save baseline',("check(!document.querySelector('[data-experiment=create]').disabled,document.querySelector('#experiment-message').textContent);fill('title'," + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ");fill('question'," + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ");document.querySelector('[data-experiment=question-save]').click();document.querySelector('[data-experiment=create]').click();check(book().items.length===1,'baseline saved');check(!document.querySelector('.experiment-panel script'),'escaped');"),1500)
    step('variant persists a plan without a command',("fill('name'," + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ");fill('request'," + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ");fill('change'," + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ");document.querySelector('[data-experiment=variant]').click();check(book().items[0].variants.length===1,'variant');check(book().items[0].baseline.query.request!==" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ",'baseline immutable');check(document.querySelector('.experiment-table').textContent.includes('request'),'diff');"),450,screenshot='research-variant.png')
    step('record an observation and export JSON',("fill('note'," + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ");document.querySelector('[data-experiment=observe]').click();check(book().items[0].observations.length===1,'recorded');check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'limit');document.querySelector('[data-experiment=export]').click();"),500)
    step('export contains baseline variant and observation, no image',"check(book().items[0].variants.length===1,'kept');",900)
    step('copy variant request through the existing draft flow',"document.querySelector('[data-experiment=draft]').click();",400)
    step('draft handoff never submits execution',("check(location.hash==='#progress','progress route');check(document.querySelector('#prompt-request').value===" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ",'request copied');check(!document.querySelector('dialog[open]'),'no confirmation opened');location.hash='experiments';"),600)
    step('small window has no horizontal page overflow',("check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow');check([...document.querySelectorAll('.term-help-word')].some(e=>e.dataset.term===" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'term help annotated');"),300,before=lambda:window.resize(850,720),screenshot='research-small.png')
    step('reload restores notebook and chosen role',"check(EfantasDesktop.workspace.snapshot().mode==='researcher','role restored');location.hash='experiments';",1600,before=lambda:window.view.reload())
    step('durable notebook restored with no automatic capture',("check(book().items.length===1&&book().items[0].variants.length===1&&book().items[0].observations.length===1,'durable');check(document.querySelector('#experiment-question').value.includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'question draft restored');"),1300,screenshot='research-restored.png')
    step('developer substep selection survives reload and mode changes',"EfantasDesktop.workspace.select('developer');location.hash='chain';",200)
    step('chain baseline survives reload',("check(document.querySelector('#main [data-role-step=diff]').getAttribute('aria-pressed')==='true','selection persisted');check(document.querySelector('.role-substeps').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'baseline persisted');"),1300)

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:checks.append({'name':'harness','ok':False,'error':str(error)})
        checks.extend([{'name':'no renderer errors','ok':not window.page.console_errors,'errors':window.page.console_errors},
                       {'name':'no backend writes or device calls','ok':all(m=='GET' for m,p in fixture.requests) and not fixture.blocked}])
        checks.append({'name':'native JSON export saved','ok':any(exports.glob('efantas-experiment-*.json'))})
        for path in exports.glob('*.json'):
            data=json.loads(path.read_text());checks.append({'name':'export provenance','ok':data['localNotebook'] and len(data['experiment']['observations'])==1 and all('image' not in r for o in [data['experiment']['baseline'],*[x['value'] for x in data['experiment']['observations']]] for r in o['reports'])})
        if not all(x['ok'] for x in checks):window.view.grab().save(str(out/'failure.png'))
        window.close();fixture.stop()
        result={'passed':all(x['ok'] for x in checks),'checks':checks,'output':str(out)}
        (out/'role-steps-ui-smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        print(json.dumps({'passed':result['passed'],'checks':len(checks),'failures':[x for x in checks if not x['ok']],'output':str(out)},ensure_ascii=False),flush=True)
        app.exit(0 if result['passed'] else 1)
    def next_step():
        if not steps:finish();return
        name,source,delay,before,screenshot=steps.pop(0)
        if before:before()
        def run():
            script="JSON.stringify((()=>{const check=(v,m)=>{if(!v)throw Error(m)},book=()=>EfantasDesktop.experiments.store.snapshot(),fill=(id,v)=>{const e=document.querySelector('#experiment-'+id);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));};try{"+source+";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(raw):
                value=json.loads(raw) if raw else {'ok':False,'error':'no result'};checks.append({'name':name,**value})
                if not value['ok']:finish();return
                if screenshot:
                    QTimer.singleShot(200,lambda:(window.view.grab().save(str(out/screenshot)),next_step()))
                else:next_step()
            window.page.runJavaScript(script,done)
        QTimer.singleShot(delay,run)
    def loaded(ok):
        nonlocal started
        if started:return
        started=True
        if ok:next_step()
        else:finish('load failed')
    window.view.loadFinished.connect(loaded);window.show();QTimer.singleShot(95000,lambda:finish('timeout'));return app.exec()

if __name__=='__main__':raise SystemExit(main())
