"""Real Qt hover timing, DOM refresh, native preferences and modal help; no device writes."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'term_help_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import sys
import tempfile

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-term-help-'))
    out.mkdir(parents=True, exist_ok=True)
    platform.processor()  # Resolve local uname before the fixture blocks subprocesses.
    app = QApplication(sys.argv[:1])
    fixture = None
    if not args.offline:
        fixture = SampleServer(out / 'server')
        fixture.seed_configuration()
        fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), **({'api_url': f'http://127.0.0.1:{fixture.port}', 'allow_search': True} if fixture else {}))
    steps, checks = [], []
    started = finished = False

    def step(name, source, delay=400, hover=None, screenshot=None, before=None):
        steps.append((name, source, delay, hover, screenshot, before))

    demo = '.term-help-demo .term-help-word'
    step('settings opens from its own explorer link', "check(EfantasDesktop.ready,'ready');check(EfantasPlatform.settingsApi,'native settings');const link=document.querySelector('#app-settings-link');check(link&&link.getAttribute('href')==='#settings','settings link');link.click();", delay=1200)
    # The label is scrolled to the middle and left to settle before the pointer arrives. Help closes on any scroll, and
    # the scroll event is delivered a frame later, so a hover that began first would be cancelled by it. The timing
    # checks measure from the pointer entering the label to the explanation opening.
    step('help starts enabled and labels keep their text', ("check(document.querySelector('h1').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'settings page');check(document.querySelector('#term-help-enabled').checked,'enabled');window.term=document.querySelector('.term-help-demo .term-help-word');check(term.textContent===" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ",'one readable label');check(term.tabIndex===0,'keyboard');check(EfantasTermHelp.delay===1500,'1.5s default');window.hoverStarted=0;window.helpShownAt=0;term.addEventListener('pointerover',()=>{hoverStarted=hoverStarted||performance.now()});bubble.addEventListener('toggle',e=>{if(e.newState==='open')helpShownAt=helpShownAt||performance.now()});window.labelSettled=false;term.scrollIntoView({block:'center',behavior:'instant'});requestAnimationFrame(()=>requestAnimationFrame(()=>{labelSettled=true}));"))
    step('the label holds still before the pointer arrives', "check(window.labelSettled,'scroll finished');", delay=400)
    step('actual pointer hover fills letters before showing explanation', "check(term.matches(':hover'),'real hover');check(bubble.hidden,'no early popup');const clip=getComputedStyle(term.querySelector('.term-help-fill')).clipPath;check(clip!=='inset(0px 100% 0px 0px)'&&clip!=='inset(0px 0px 0px 0px)',clip);window.originalTerm=term;EfantasDesktop.provider?.refresh?.();", delay=550, hover=demo, screenshot='term-help-filling.png')
    step('snapshot refresh preserves the hovering label', "check(originalTerm===document.querySelector('.term-help-demo .term-help-word'),'stable node');check(bubble.hidden,'still waiting');", delay=300)
    step('one and a half seconds reveal meaning and setting effect', ("check(!bubble.hidden&&bubble.matches(':popover-open'),'visible');check(hoverStarted>0&&helpShownAt-hoverStarted>=1500,'full delay '+Math.round(helpShownAt-hoverStarted));check(bubble.textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')&&bubble.textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'meaning and effect');check(term.getAttribute('aria-describedby')===bubble.id,'accessible description');check(rect('#term-help-tooltip').right<=innerWidth&&rect('#term-help-tooltip').bottom<=innerHeight,'viewport');"), delay=900, screenshot='term-help-explanation.png')
    step('pointer can enter the explanation to read it', "check(!bubble.hidden,'hoverable tooltip');", hover='#term-help-tooltip', delay=500)
    step('leaving dismisses help and resets letter fill', "check(bubble.hidden,'closed');check(getComputedStyle(term.querySelector('.term-help-fill')).clipPath.includes('100%'),'fill reset');", hover='h1', delay=400)
    step('start another hover', "check(bubble.hidden,'waiting again');", hover=demo, delay=500)
    step('leaving early cancels the pending deadline', "check(bubble.hidden,'no delayed popup');", hover='h1', delay=3100)
    step('disable help during another wait', "document.querySelector('#term-help-enabled').click();", hover=demo, delay=600)
    step('disabled help has no popup or tab stop', "check(!document.querySelector('#term-help-enabled').checked,'off');check(bubble.hidden,'cancelled');check(term.tabIndex===-1,'no tab stop');check(document.body.dataset.termHelp==='off','no animation');location.reload();", delay=3100)
    step('disabled setting survives page reload from native storage', "check(EfantasDesktop.ready,'reloaded');check(location.hash==='#settings','route');check(!document.querySelector('#term-help-enabled').checked,'persisted off');check(document.body.dataset.termHelp==='off','no activation on startup');document.querySelector('#term-help-enabled').click();", delay=1600)
    step('help delay can be changed without changing zoom or enabled state', "const input=document.querySelector('#term-help-delay');input.value='2.3';input.dispatchEvent(new Event('change',{bubbles:true}));")
    step('custom delay applies to fill and native persistence', "check(EfantasTermHelp.delay===2300,'custom delay');check(document.body.style.getPropertyValue('--term-help-delay')==='2300ms','fill duration');location.reload();")
    step('custom delay survives reload', "check(EfantasTermHelp.delay===2300,'persisted delay');check(document.querySelector('#term-help-delay').value==='2.3','setting value');", delay=1800)
    step('keyboard focus and F1 open help immediately', "window.term=document.querySelector('.term-help-demo .term-help-word');term.focus();term.dispatchEvent(new KeyboardEvent('keydown',{key:'F1',bubbles:true}));check(!bubble.hidden,'keyboard help');term.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));check(bubble.hidden,'escape');", screenshot='term-help-settings.png')
    step('failed native save restores UI and persisted preference', "document.querySelector('#term-help-enabled').click();", before=lambda: setattr(window.desktop_settings, 'save', fail_save))
    step('save failure is visible and keeps the previous value', ("check(document.querySelector('#term-help-enabled').checked,'rollback');check(document.querySelector('#app-settings-status').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'error visible');"), before=lambda: delattr(window.desktop_settings, 'save'))
    step('dynamically inserted dialog gets help on labels only', ("const dialog=document.createElement('dialog');dialog.id='help-test-dialog';dialog.innerHTML=" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ';document.body.append(dialog);dialog.showModal();'))
    step('modal explanation stays in the top layer and ordinary label clicks work', "const dialog=document.querySelector('#help-test-dialog'),word=dialog.querySelector('.term-help-word');check(word&&dialog.querySelectorAll('.term-help-word').length===1,'label only');dialog.querySelector('label').click();check(document.activeElement.id==='help-test-input','label click');word.focus();word.dispatchEvent(new KeyboardEvent('keydown',{key:'F1',bubbles:true}));check(!bubble.hidden&&dialog.contains(bubble),'modal scope');const r=rect('#term-help-tooltip');check(bubble.contains(document.elementFromPoint(r.left+10,r.top+10)),'top layer');document.dispatchEvent(new Event('scroll'));check(bubble.hidden,'scroll cancels');dialog.close();dialog.remove();")
    step('settings can coexist with the bottom workflow at a small size', "document.querySelector('#assistant-hide').click();document.querySelector('#app-settings-link').scrollIntoView({block:'nearest'});check(document.querySelector('#app-settings-link').getBoundingClientRect().bottom<=innerHeight+1,'settings link reachable '+JSON.stringify({bottom:rect('#app-settings-link').bottom,height:innerHeight,scroll:document.querySelector('.sidebar').scrollTop}));check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow');const flow=rect('#workflow-progress');check(flow.height>0&&flow.bottom<=innerHeight,'workflow visible '+JSON.stringify({top:Math.round(flow.top),bottom:Math.round(flow.bottom),height:innerHeight}));location.hash='#search';", before=lambda: window.resize(900,720), screenshot='term-help-small.png')
    step('changing screens removes help and keeps draft input functional', ("check(bubble.hidden,'no stale tooltip');const input=document.querySelector('#new-search-request')||document.querySelector('#search-request');check(input,'draft input');input.value=" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ";input.dispatchEvent(new Event('input',{bubbles:true}));check(input.value===" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ",'input untouched');"))

    def fail_save(**kwargs):
        raise OSError('fixture failure')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        checks.append({'name': 'no renderer errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        if fixture:
            checks.append({'name': 'no backend writes or external calls', 'ok': all(method == 'GET' for method, path in fixture.requests) and not fixture.blocked})
        if not all(c['ok'] for c in checks):
            window.view.grab().save(str(out / 'failure.png'))
        window.close()
        if fixture:
            fixture.stop()
        report = {'passed': all(c['ok'] for c in checks), 'checks': checks, 'output': str(out)}
        (out / 'term-help-ui.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'failures': [c for c in checks if not c['ok']], 'output': str(out)}, ensure_ascii=False), flush=True)
        app.exit(0 if report['passed'] else 1)

    def next_step():
        if not steps:
            finish()
            return
        name, source, delay, hover, screenshot, before = steps.pop(0)
        if before:
            try:
                before()
            except Exception as exc:
                finish(exc)
                return

        def run():
            js = "JSON.stringify((()=>{const check=(v,m)=>{if(!v)throw Error(m)};const rect=s=>document.querySelector(s).getBoundingClientRect();const bubble=document.querySelector('#term-help-tooltip');try{" + source + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"

            def done(raw):
                result = json.loads(raw) if raw else {'ok': False, 'error': 'no renderer result'}
                checks.append({'name': name, **result})
                if not result['ok']:
                    finish()
                else:
                    if screenshot:
                        window.view.grab().save(str(out / screenshot))
                    next_step()
            window.page.runJavaScript(js, done)

        if hover:
            def move(raw):
                try:
                    x, y = json.loads(raw)
                    QTest.mouseMove(window.view.focusProxy() or window.view, QPoint(int(x), int(y)))
                except Exception as exc:
                    finish(exc)
                    return
                QTimer.singleShot(delay, run)
            window.page.runJavaScript("JSON.stringify((()=>{const target=document.querySelector("+json.dumps(hover)+");target.scrollIntoView({block:'nearest',inline:'nearest'});const r=target.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})())", move)
        else:
            QTimer.singleShot(delay, run)

    def loaded(ok):
        nonlocal started
        if started:
            return
        started = True
        next_step() if ok else finish('page load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(70000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
