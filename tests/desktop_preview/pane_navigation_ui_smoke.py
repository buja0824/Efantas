"""Strict real Qt plan/error navigation: no hidden-offset reset or UI workaround.

Real pointer/file-picker paths use only generated media and synthetic localhost
responses. No cloud, local model, camera or operating server is used.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'pane_navigation_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import ROOT
from beginner_general_audit import Audit, AuditFixture
from video_tasks_fixture import VideoFixture, VIDEO_BYTES


class StrictAudit(Audit):
    def click(self,selector,**options):
        if selector.endswith('> summary'):
            # A disclosure's own summary toggles it; do not auto-expand its
            # parent and accidentally click twice as a generic field helper may.
            point=self.js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("Missing summary");EfantasPaneNavigation.reveal(e,{block:"nearest"});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}')
            self.pointer(point)
            return
        return super().click(selector,**options)

    def step(self, name):
        # Intentionally bypass Audit.step's diagnostic recovery implementation.
        self.click('[data-photo-action=compose-step][data-value='+name+']')
        QTest.qWait(120)
        self.layout('step-'+name)

    def layout(self, name):
        # Measure the settled layout: the 180 ms route entrance slides #main by
        # up to 5 px inside the clipped work area. Hidden scrolls are still
        # recorded by the capture listener during the motion.
        self.wait(lambda: self.js('return !document.querySelector("#main")?.classList.contains("motion-enter")'))
        value=self.js('const e=document.querySelector(".ide-work-area"),m=document.querySelector("#main"),a=e.getBoundingClientRect(),r=m.getBoundingClientRect();return {outerScroll:e.scrollTop,outerLeft:e.scrollLeft,mainTop:r.top,mainBottom:r.bottom,areaTop:a.top,areaBottom:a.bottom,observedHiddenScroll:window.__smokeHiddenMoves||[]}')
        self.layouts.append({'stage':name,**value})
        self.check(name+': the workbench never shifts or resets a hidden parent',value['outerScroll']==0 and value['outerLeft']==0 and not value['observedHiddenScroll'] and value['mainTop']>=value['areaTop']-1 and value['mainBottom']<=value['areaBottom']+1,geometry=value)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image=QImage(640,480,QImage.Format.Format_RGB32)
    image.fill(QColor('#284c61'))
    source=args.out/'generated-input.jpg'
    assert image.save(str(source),'JPEG')
    video=args.out/'generated-video.webm'
    video.write_bytes(VIDEO_BYTES)
    spec=importlib.util.spec_from_file_location('pane_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    cases=[]
    for role,kind in [('beginner','photo'),('general','photo'),('beginner','video'),('general','video'),('beginner','preparation')]:
        fixture=(VideoFixture if kind=='video' else AuditFixture)(source.read_bytes()).start()
        if kind=='preparation':
            fixture.missing_model=True
        folder=args.out/(role+'-'+kind)
        audit=None
        error=None
        try:
            audit=StrictAudit(app,host,fixture,folder,role,video if kind=='video' else source)
            audit.layouts=[]
            audit.stage='strict-'+kind
            audit.js('window.__smokeHiddenMoves=[];document.addEventListener("scroll",event=>{if(event.target.matches?.(".ide-work-area,.app-body,body,html")&&(event.target.scrollTop!==0||event.target.scrollLeft!==0))window.__smokeHiddenMoves.push({node:event.target.className||event.target.tagName,top:event.target.scrollTop,left:event.target.scrollLeft})},true);return true')
            audit.check('the pane helper is loaded',audit.js('return typeof EfantasPaneNavigation?.reveal==="function"'))
            audit.route('photo-tasks','compose')
            audit.layout('initial-compose')
            audit.step('execute')
            audit.check('skipping the first step keeps a visible prerequisite notice',audit.js('return !document.querySelector("#action-notice").hidden'))
            audit.click('#action-notice-action')
            audit.layout('error-action-reveals-input')
            audit.check('error help gives focus to the original input section',audit.js('return document.activeElement?.id==="photo-input"'))
            audit.click('[data-photo-action=choose-image],[data-photo-action=choose-input]')
            audit.wait(lambda: bool(audit.state()['input']) and not audit.state()['busy'])
            audit.layout('input-selected')
            audit.step('request')
            audit.click('[data-photo-action=llm-profile][data-value=local]')
            audit.field('#photo-request-text',_KO['text_001'] if kind=='video' else _KO['text_002'])
            audit.click('[data-photo-action=submit-text]')
            audit.wait(lambda: bool(audit.state()['task']) and not audit.state()['busy'])
            audit.layout('interpreted-request')
            audit.click('#photo-confirm-task')
            audit.click('[data-photo-action=confirm-task]')
            audit.wait(lambda: bool(audit.state()['plan']) and not audit.state()['busy'])
            QTest.qWait(150)
            audit.layout('plan-created-originally-blocked-here')
            audit.step('plan')
            if kind=='preparation':
                audit.check('missing-model reasons and preparation action remain outside quality details',audit.js('const e=document.querySelector("#photo-plan .pt-readiness-reasons");return !!e&&!!e.querySelector("[data-photo-action=open-preparation]")&&!e.closest("[data-photo-disclosure=plan-quality]")'))
                audit.step('execute')
                audit.click('[data-photo-action=start-run]',blocked=True)
                audit.check('the original preparation guard submits no run',fixture.post_count('/api/v1/runs')==0 and audit.js('return !document.querySelector("#action-notice").hidden'))
                audit.click('#action-notice-action')
                audit.wait(lambda:audit.js('return location.hash==="#preparation"'))
                audit.layout('required-preparation-navigation')
                audit.screenshot('required-preparation')
            else:
                compact=audit.js('const e=document.querySelector("#photo-plan .pt-readiness-summary"),d=e.querySelector("details[data-photo-disclosure=plan-quality]");return {height:e.getBoundingClientRect().height,closed:!d.open,ready:e.querySelector(".pt-button-row").textContent,details:d.textContent}')
                audit.check('readiness is compact with the unverified-quality badge always visible',compact['closed'] and compact['height']<160 and _KO['text_003'] in compact['ready'],summary=compact)
                audit.screenshot('plan-compact')
                binding={key:audit.state()[key][key+'_id'] for key in ('input','task','plan')}
                counts=audit.counts()
                audit.click('[data-photo-disclosure=plan-quality] > summary')
                audit.layout('quality-expanded')
                audit.check('quality details retain the original uncertainty explanation',audit.js(('const e=document.querySelector("[data-photo-disclosure=plan-quality]");return e.open&&e.innerText.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
                audit.screenshot('quality-expanded')
                audit.click('[data-photo-disclosure=plan-quality] > summary')
                audit.step('request')
                audit.step('plan')
                audit.layout('ordinary-previous-step-round-trip')
                audit.check('review navigation keeps the bound input task plan and exact post counts',all(audit.state()[key][key+'_id']==value for key,value in binding.items()) and audit.counts()==counts)
                audit.step('execute')
                audit.check('opening execution review does not implicitly start analysis',fixture.post_count('/api/v1/runs')==0)
                audit.click('[data-photo-action=start-run]')
                audit.route('analysis-results','results')
                audit.wait(lambda:(audit.state()['run'] or {}).get('state')=='succeeded',25)
                audit.layout('finished-result')
                audit.check('one explicit start creates one synthetic run',fixture.post_count('/api/v1/runs')==1)
                audit.screenshot('result')
            audit.check('no workaround resets were used',not any(n.get('kind')=='harness-workaround' for n in audit.notes))
            audit.check('the renderer has no JavaScript errors',not audit.window.page.console_errors)
            audit.check('the renderer loads no external resources',not audit.window.interceptor.blocked)
        except Exception as exc:
            error=type(exc).__name__+': '+str(exc)
            if audit:
                audit.checks.append({'name':'strict journey','ok':False,'error':error})
                audit.screenshot('failure')
        finally:
            case={'role':role,'kind':kind,'error':error,'checks':audit.checks if audit else [],'layouts':audit.layouts if audit else []}
            case['passed']=error is None and all(item['ok'] for item in case['checks'])
            cases.append(case)
            if audit:
                audit.close()
            fixture.close()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            app.processEvents()
            print(json.dumps({'role':role,'kind':kind,'passed':case['passed'],'checks':len(case['checks']),'error':error}),flush=True)
    report={'passed':all(c['passed'] for c in cases),'cases':cases,'scope':__doc__}
    (args.out/'pane-navigation-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':sum(len(c['checks'])for c in cases),'out':str(args.out)}),flush=True)
    return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
