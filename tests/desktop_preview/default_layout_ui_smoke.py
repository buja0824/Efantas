"""Inspect capture-based defaults and saved user geometry in isolated Qt windows.

Only a synthetic read-only localhost fixture is used. No camera, media,
inference, model download, cloud account or existing user window is accessed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


LOWER_TABS = ('activity','problems','output','debug','connections')
LOWER_OPEN = "return document.querySelector('#workflow-toggle')?.getAttribute('aria-expanded')==='true'"
MEASURE = r'''
const box=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
const region=id=>{const node=document.getElementById(id),r=node.getBoundingClientRect();const group=node.closest('.dv-groupview')||[...document.querySelectorAll('.dv-groupview')].filter(e=>{const g=e.getBoundingClientRect();return g.width>0&&g.height>0&&g.left<=r.left+2&&g.top<=r.top+2&&g.right>=r.right-2&&g.bottom>=r.bottom-2;}).sort((a,b)=>a.clientWidth*a.clientHeight-b.clientWidth*b.clientHeight)[0];if(!group)throw Error('No rendered Dockview group for '+id);return box(group);};
const shown=id=>{const node=document.getElementById(id);if(node.hidden||!node.getClientRects().length)return null;try{return region(id);}catch(_){return null;}};
return {viewport:{width:innerWidth,height:innerHeight},dock:box(document.getElementById('workbench-dock')),
  // A closed lower panel and a tab that is not in front (the narrow layouts) have no rendered group.
  navigation:region('workspace-sidebar'),main:region('main'),assistant:shown('assistant-panel'),bottom:shown('workflow-progress'),
  mode:EfantasWorkbenchShell.snapshot().responsiveMode,preset:EfantasWorkbenchShell.snapshot().layoutPreset,panels:EfantasWorkbenchShell.snapshot().panels,
  stored:EfantasPlatform.preferences.get(EfantasWorkbenchShell.snapshot().layoutKey),
  noOverflow:document.body.scrollWidth<=innerWidth+2,
  originalNodes:Object.entries(window.__smokeNodes||{}).every(([id,n])=>n===document.getElementById(id)&&n.isConnected&&document.querySelectorAll('#'+id).length===1),
  drafts:document.querySelector('#assistant-input').value==='Smoke unsent chat'&&EfantasDesktop.photoTasks.snapshot().draft.requestText==='Smoke unsent request'};
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('layout_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window, checks, cases, error, console, blocked = None, [], [], None, [], []

    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Layout condition timed out')

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        packet = json.loads(values[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def key(value, modifier=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(window.view.focusProxy() or window.view, value, modifier)
        QTest.qWait(80)

    def click(selector):
        point = js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("Missing control");EfantasPaneNavigation.reveal(e,{block:"nearest"});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}')
        zoom = window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(round(point['x']*zoom),round(point['y']*zoom)))
        QTest.qWait(120)

    def seed():
        js('window.__smokeNodes=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));EfantasDesktop.photoTasks.setDraft("requestText","Smoke unsent request");return true')
        click('#assistant-input')
        key(Qt.Key.Key_A,Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(window.view.focusProxy() or window.view,'Smoke unsent chat')
        QTest.qWait(80)

    def close():
        if window:
            console.extend(window.page.console_errors)
            blocked.extend(window.interceptor.blocked)
            window._close_without_prompt = True
            window.close()
            QTest.qWait(120)

    # Fresh defaults: explorer and assistant columns in the supplied ratios, the lower panel closed.
    def proportional(value):
        width = value['dock']['width']
        expected = {'navigation': max(168,min(600,round(width*.17))),
                    'assistant': max(260,min(900,round(width*.266)))}
        return value['bottom'] is None and all(value[panel] and abs(value[panel]['width']-size)<=3 for panel,size in expected.items())

    def size_of(value,panel):
        row = value[panel]
        return None if row is None else row['height' if panel=='bottom' else 'width']

    def same_sizes(a,b):
        return all((size_of(a,panel) is None) == (size_of(b,panel) is None) and (size_of(a,panel) is None or abs(size_of(a,panel)-size_of(b,panel))<=3) for panel in ('navigation','assistant','bottom'))

    def near_sizes(a,b,share=.02):
        # Same panels, each within 2% of the dock width: a column squeezed to its minimum width comes back a few pixels off.
        limit=max(3,a['dock']['width']*share)
        return all((size_of(a,panel) is None) == (size_of(b,panel) is None) and (size_of(a,panel) is None or abs(size_of(a,panel)-size_of(b,panel))<=limit) for panel in ('navigation','assistant','bottom'))

    def drag_navigation(distance=65):
        rect=js('return [...document.querySelectorAll("#workbench-dock .dv-sash")].map(e=>e.getBoundingClientRect()).filter(r=>r.width>0&&r.width<=12&&r.height>100).sort((a,b)=>a.x-b.x).map(r=>({x:r.x+r.width/2,y:r.y+r.height/2}))[0]')
        if not rect:
            raise AssertionError('No visible vertical sash')
        receiver=window.view.focusProxy() or window.view
        start=QPoint(round(rect['x']),round(rect['y']))

        def send(kind,point,button,buttons):
            QApplication.sendEvent(receiver,QMouseEvent(kind,QPointF(point),QPointF(receiver.mapToGlobal(point)),button,buttons,Qt.KeyboardModifier.NoModifier))
            QTest.qWait(35)

        send(QEvent.Type.MouseButtonPress,start,Qt.MouseButton.LeftButton,Qt.MouseButton.LeftButton)
        for step in range(1,6):
            send(QEvent.Type.MouseMove,start+QPoint(round(distance*step/5),0),Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseButtonRelease,start+QPoint(distance,0),Qt.MouseButton.LeftButton,Qt.MouseButton.NoButton)
        QTest.qWait(350)

    try:
        for width,height in ((2300,1197),(1440,960)):
            window=host.PreviewWindow(args.out / ('profile-'+str(width)),api_url=fixture.origin,allow_search=True)
            window.compatibility_client.close()
            window.resize(width,height)
            window.show()
            wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready'))
            QTest.qWait(400)
            fresh=js(MEASURE)
            case={'window':[width,height],'fresh':fresh}
            cases.append(case)
            check(str(width)+' fresh defaults match the supplied capture ratios',proportional(fresh))
            check(str(width)+' central work area stays usable without horizontal page overflow',fresh['main']['width']>600 and fresh['main']['height']>350 and fresh['noOverflow'])
            window.view.grab().save(str(args.out / ('fresh-'+str(width)+'x'+str(height)+'.png')))
            # One click on the status-bar toggle opens the lower panel at a height that shows three lines.
            click('.ide-panel-actions [data-shell-toggle=activity]')
            QTest.qWait(300)
            opened=js(MEASURE)
            case['bottom_opened']=opened
            check(str(width)+' the status-bar toggle opens the lower panel at 170-190 px',opened['bottom'] is not None and 167<=opened['bottom']['height']<=193 and opened['originalNodes'])
            check(str(width)+' the lower panel opens below the work area with its usual tabs',opened['bottom'] is not None and abs(opened['bottom']['x']-opened['main']['x'])<=3 and all(tab in opened['panels'] for tab in LOWER_TABS))
            click('.ide-panel-actions [data-shell-toggle=activity]')
            QTest.qWait(300)
            closed=js(MEASURE)
            check(str(width)+' closing it again restores the fresh layout',same_sizes(fresh,closed))
            check(str(width)+' closing it closes the tabs that came with it',not any(tab in closed['panels'] for tab in LOWER_TABS))
            # From 1000 to 1119 px the assistant starts folded: its column goes to the work area and the explorer keeps its width.
            window.resize(1024,680)
            QTest.qWait(450)
            narrow=js(MEASURE)
            case['narrow_wide']=narrow
            check(str(width)+' at 1024 px the folded assistant leaves no right column and the work area takes its width',
                  narrow['mode']=='wide' and narrow['assistant'] is None and 'properties' not in narrow['panels']
                  and abs(narrow['navigation']['width']-max(168,round(narrow['dock']['width']*.17)))<=3
                  and narrow['main']['width']>=narrow['dock']['width']-narrow['navigation']['width']-12)
            window.resize(width,height)
            QTest.qWait(450)
            check(str(width)+' widening again brings the assistant column back in the fresh sizes',near_sizes(fresh,js(MEASURE)))
            # Widening by small steps, as when dragging the window edge, brings the assistant back at its own width too.
            window.resize(1024,680)
            QTest.qWait(450)
            for step in range(1,13):
                window.resize(1024+round((width-1024)*step/12),680+round((height-680)*step/12))
                QTest.qWait(40)
            QTest.qWait(700)
            stepped=js(MEASURE)
            case['stepped']=stepped
            check(str(width)+' widening step by step brings the assistant column back in the fresh sizes',near_sizes(fresh,stepped))
            # A pause near 1200 px lets the returned column settle mid-way; the rest of the widening keeps its share.
            window.resize(1024,680)
            QTest.qWait(450)
            pause_step=next(step for step in range(1,13) if 1024+round((width-1024)*step/12)>=1200)
            for step in range(1,13):
                window.resize(1024+round((width-1024)*step/12),680+round((height-680)*step/12))
                QTest.qWait(450 if step==pause_step else 40)
            QTest.qWait(700)
            paused=js(MEASURE)
            case['paused']=paused
            check(str(width)+' a pause while widening still brings the assistant column back in the fresh sizes',near_sizes(fresh,paused))
            # Folded and unfolded at a width it was not first laid out at, the assistant keeps the share it had there.
            window.resize(1300,800)
            QTest.qWait(450)
            kept=js(MEASURE)
            window.resize(1024,680)
            QTest.qWait(450)
            window.resize(1300,800)
            QTest.qWait(700)
            refolded=js(MEASURE)
            case.update({'middle_kept':kept,'middle_refolded':refolded})
            check(str(width)+' folded and unfolded at another width the assistant keeps its share there',kept['assistant'] is not None and near_sizes(kept,refolded))
            # The same fold reached from the stacked layout leaves no inspector column either.
            window.resize(900,680)
            QTest.qWait(450)
            window.resize(1024,680)
            QTest.qWait(450)
            from_stacked=js(MEASURE)
            case['narrow_from_stacked']=from_stacked
            check(str(width)+' from the stacked layout 1024 px also leaves no right column',
                  from_stacked['mode']=='wide' and from_stacked['assistant'] is None and 'properties' not in from_stacked['panels'])
            window.resize(width,height)
            QTest.qWait(450)
            seed()
            click('#workbench-layout')
            click('[data-layout-preset=basic]')
            QTest.qWait(300)
            basic=js(MEASURE)
            case['basic']=basic
            check(str(width)+' basic preset matches fresh defaults',proportional(basic) and same_sizes(fresh,basic))
            check(str(width)+' applying basic retains original nodes and drafts',basic['originalNodes'] and basic['drafts'])
            drag_navigation()
            manual=js(MEASURE)
            check(str(width)+' a real sash gesture stores a user width above the default',manual['navigation']['width']>=basic['navigation']['width']+40 and manual['stored']['sizes']['sidebar']>=basic['navigation']['width']+40)
            stored=json.dumps(manual['stored'],sort_keys=True)
            window.resize(850,680)
            QTest.qWait(450)
            compact=js(MEASURE)
            check(str(width)+' narrow mode preserves the original anchors and unsent drafts',compact['mode']!='wide' and compact['originalNodes'] and compact['drafts'] and compact['noOverflow'])
            check(str(width)+' automatic compacting does not overwrite saved user geometry',json.dumps(compact['stored'],sort_keys=True)==stored)
            window.resize(width,height)
            QTest.qWait(450)
            returned=js(MEASURE)
            check(str(width)+' wide return restores the manual dimensions',same_sizes(manual,returned) and returned['originalNodes'] and returned['drafts'])
            loaded=[]
            window.view.loadFinished.connect(loaded.append)
            key(Qt.Key.Key_F5)
            wait(lambda: bool(loaded))
            wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready'))
            QTest.qWait(350)
            restored=js(MEASURE)
            check(str(width)+' a saved manual layout is restored instead of the new default',same_sizes(manual,restored))
            seed()
            js('EfantasWorkbenchShell.reset();return true')
            QTest.qWait(350)
            reset=js(MEASURE)
            check(str(width)+' explicit reset uses the same fresh proportions and preserves drafts',proportional(reset) and same_sizes(fresh,reset) and reset['originalNodes'] and reset['drafts'])
            window.resize(850,680)
            QTest.qWait(350)
            click('#workbench-layout')
            click('[data-layout-preset=basic]')
            QTest.qWait(350)
            window.resize(width,height)
            QTest.qWait(450)
            compact_basic=js(MEASURE)
            check(str(width)+' basic chosen in a narrow window returns to the same fresh proportions',proportional(compact_basic) and same_sizes(fresh,compact_basic))
            check(str(width)+' a compact basic preset retains original nodes and drafts',compact_basic['originalNodes'] and compact_basic['drafts'])
            case.update({'manual':manual,'compact':compact,'returned':returned,'restored':restored,'reset':reset,'compact_basic':compact_basic})
            # A preset's lower area closes as a whole from the status-bar toggle, and the side columns keep their widths.
            click('#workbench-layout')
            click('[data-layout-preset=research]')
            QTest.qWait(350)
            research=js(MEASURE)
            click('.ide-panel-actions [data-shell-toggle=activity]')
            QTest.qWait(350)
            research_closed=js(MEASURE)
            case.update({'research':research,'research_closed':research_closed})
            check(str(width)+' after a preset the status-bar toggle closes the whole lower area and the columns keep their widths',
                  research['bottom'] is not None and not any(tab in research_closed['panels'] for tab in LOWER_TABS)
                  and abs(research_closed['navigation']['width']-research['navigation']['width'])<=3
                  and abs(research_closed['assistant']['width']-research['assistant']['width'])<=3)
            # A preset chosen in a narrow window is laid out at its panes' smallest sizes. Widening the window keeps
            # those sizes and gives the new room to the page, instead of growing them as shares of the narrow grid.
            window.resize(850,680)
            QTest.qWait(450)
            click('#workbench-layout')
            click('[data-layout-preset=research]')
            QTest.qWait(350)
            window.resize(width,height)
            QTest.qWait(500)
            compact_research=js(MEASURE)
            case['compact_research']=compact_research
            laid_out=(compact_research.get('stored') or {}).get('sizes') or {}
            check(str(width)+' a preset chosen in a narrow window keeps its sizes when the window widens',
                  compact_research['mode']=='wide' and compact_research['bottom'] is not None and compact_research['assistant'] is not None
                  and all(isinstance(laid_out.get(key),(int,float)) for key in ('sidebar','assistant','activity'))
                  and abs(compact_research['navigation']['width']-laid_out['sidebar'])<=3
                  and abs(compact_research['assistant']['width']-laid_out['assistant'])<=3
                  and abs(compact_research['bottom']['height']-laid_out['activity'])<=3)
            # In the one-group layout of a short window the lower area's tabs sit among the pages.
            click('#workbench-layout')
            click('[data-layout-preset=basic]')
            QTest.qWait(350)
            # The basic layout keeps the lower area open or closed as it was: open it before the window turns short.
            if not js(LOWER_OPEN):
                click('.ide-panel-actions [data-shell-toggle=activity]')
                QTest.qWait(350)
            window.resize(1280,720)
            window.view.setZoomFactor(1.5)
            QTest.qWait(500)
            short=js(MEASURE)
            # Closed and opened again there, the area brings its usual tabs back, also once the window is taller.
            click('.ide-panel-actions [data-shell-toggle=activity]')
            QTest.qWait(350)
            closed_short=js(MEASURE)
            click('.ide-panel-actions [data-shell-toggle=activity]')
            QTest.qWait(350)
            reopened_short=js(MEASURE)
            window.view.setZoomFactor(1)
            window.resize(width,height)
            QTest.qWait(500)
            reopened_tall=js(MEASURE)
            case.update({'unified_closed':closed_short,'unified_reopened':reopened_short,'unified_reopened_tall':reopened_tall})
            check(str(width)+' in the one-group layout reopening the lower area brings its usual tabs back',
                  closed_short['mode']=='unified' and not any(tab in closed_short['panels'] for tab in LOWER_TABS)
                  and reopened_short['mode']=='unified' and all(tab in reopened_short['panels'] for tab in LOWER_TABS)
                  and reopened_tall['bottom'] is not None and all(tab in reopened_tall['panels'] for tab in LOWER_TABS))
            # Closed there, the toggle closes every lower tab, and a taller window does not bring them back as a lower area.
            window.resize(1280,720)
            window.view.setZoomFactor(1.5)
            QTest.qWait(500)
            short_again=js(MEASURE)
            click('.ide-panel-actions [data-shell-toggle=activity]')
            QTest.qWait(350)
            window.view.setZoomFactor(1)
            window.resize(width,height)
            QTest.qWait(500)
            tall=js(MEASURE)
            case.update({'unified':short,'unified_before_close':short_again,'unified_closed_tall':tall})
            check(str(width)+' in the one-group layout the toggle closes every lower tab and a taller window brings none back',
                  short['mode']=='unified' and 'activity' in short['panels']
                  and short_again['mode']=='unified' and all(tab in short_again['panels'] for tab in LOWER_TABS)
                  and tall['mode']=='wide' and tall['bottom'] is None and not any(tab in tall['panels'] for tab in LOWER_TABS))
            close()
            window=None
        check('layout changes issue no server mutation requests',not any(row.get('method')=='POST' for row in fixture.requests))
    except Exception as exc:
        error=type(exc).__name__+': '+str(exc)
        if window:
            window.view.grab().save(str(args.out / 'failure.png'))
    finally:
        close()
        fixture.close()
    result={'checks':checks,'cases':cases,'error':error,'console_errors':console,'blocked_requests':blocked,
            'mutation_requests':sum(row.get('method')=='POST' for row in fixture.requests),
            'scope':'Actual Qt/WebChannel and renderer geometry, synthetic read-only localhost fixture; no model, camera, cloud or inference.'}
    (args.out / 'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'checks':len(checks),'passed':sum(row['ok'] for row in checks),'error':error,'out':str(args.out)},ensure_ascii=False))
    return 1 if error or console or blocked else 0


if __name__=='__main__':
    raise SystemExit(main())
