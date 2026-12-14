"""Observed beginner/general desktop journeys, using real Qt and canned APIs.

This exercises UI navigation, native dialogs and localhost HTTP contracts. It
does not validate a real model, LLM, video decoder, camera, SSH host or accuracy.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'beginner_general_audit.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import time

from PySide6.QtCore import QPoint, QTimer, Qt, QCoreApplication, QEvent
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from qt_test_isolation import isolate_qt_paths

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT
from video_tasks_fixture import VideoFixture, VIDEO_BYTES
from representative_journey_smoke import Journey


class AuditFixture(SetupFixture):
    missing_model = False
    offline = False

    def dispatch(self, method, path, headers, body):
        if self.offline and path.startswith('/api/v1/'):
            self.requests.append({'method': method, 'path': path})
            return self.error('fixture_connection_lost', _KO['text_001'], 503)
        status, response = super().dispatch(method, path, headers, body)
        if self.missing_model and path == '/api/v1/plans' and method == 'POST' and status == 201:
            response['data']['plan']['readiness'] = {'state': 'needs_setup', 'reasons': [
                {'code': 'detector_not_deployed', 'message': _KO['text_002']}]}
            response['data']['readiness'] = deepcopy(response['data']['plan']['readiness'])
            self.plan = deepcopy(response['data'])
        return status, response


class Audit(Journey):
    def __init__(self, app, host, fixture, folder, role, source, *, welcome=False, writable=True):
        folder.mkdir(parents=True, exist_ok=True)
        self.actions, self.audit_screens, self.notes = [], [], []
        self.cancel_picker = False
        self.welcome = welcome
        if not welcome:
            super().__init__(app, host, fixture, folder, 'ko', role, source,
                             writable=writable, screenshots=True)
        else:
            self.app, self.fixture, self.folder = app, None, folder
            self.language, self.role, self.source = 'ko', role, source
            self.writable, self.screenshots, self.stage = False, True, 'startup'
            self.checks, self.pickers, self.picker_errors, self.pending_pickers = [], [], [], set()
            self.controller = host.WorkspaceController(app, korean_profile(folder / 'profile'))
            self.window = self.controller.open({'welcome': True})
            self.window.compatibility_client.close()
            self.window.resize(1280, 800)
            self.picker = QTimer(self.window)
        self.wait(lambda: self.js('return globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready===true'))
        if fixture:
            self.wait(lambda: self.state()['connection'] == 'ready')
        previous_role = self.js('return EfantasDesktop.workspace.snapshot().mode')
        self.click('#workspace-open')
        self.click('label:has(input[name=workspace-mode][value=' + role + '])')
        if previous_role == role and self.js('return document.querySelector("#workspace-dialog").open'):
            self.screenshot('00-current-role-card-remains-open')
            self.notes.append({'kind':'ux-observation','selector':'label:has(input[name=workspace-mode][value='+role+'])',
                               'expected':'Choosing the current role dismisses the chooser.',
                               'observed':'The checked radio emits no change; the chooser remains modal until Close.',
                               'screenshot':str(self.folder/'00-current-role-card-remains-open.png')})
            self.click('#workspace-close')
        self.wait(lambda: self.js('return EfantasDesktop.workspace.snapshot().mode===' + json.dumps(role) + '&&document.querySelector("#workspace-switch-overlay").hidden'))

    def _select_generated_file(self):
        if self.cancel_picker:
            for dialog in self.window.findChildren(QFileDialog):
                if dialog.isVisible():
                    self.pickers.append({'cancelled': True, 'embedded': not dialog.isWindow()})
                    self.cancel_picker = False
                    dialog.reject()
                    return
        super()._select_generated_file()

    def pointer(self, point):
        zoom = self.window.view.zoomFactor()
        QTest.mouseClick(self.window.view.focusProxy() or self.window.view,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(point['x'] * zoom), round(point['y'] * zoom)))
        QTest.qWait(100)

    def click(self, selector, *, repeat=1, blocked=False):
        started = time.monotonic()
        for _ in range(9):
            point = self.js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("missing: "+'+json.dumps(selector)+');const folds=[];for(let p=e.parentElement;p;p=p.parentElement)if(p.tagName==="DETAILS"&&!p.open)folds.unshift(p);const target=folds.length?folds[0].querySelector(":scope>summary"):e;if(target.disabled)throw Error("disabled: "+'+json.dumps(selector)+');for(let p=target.parentElement;p;p=p.parentElement){const s=getComputedStyle(p),a=p.getBoundingClientRect(),r=target.getBoundingClientRect();if(["auto","scroll"].includes(s.overflowY)){if(r.top<a.top)p.scrollTop-=a.top-r.top+8;else if(r.bottom>a.bottom)p.scrollTop+=r.bottom-a.bottom+8;}if(["auto","scroll"].includes(s.overflowX)){if(r.left<a.left)p.scrollLeft-=a.left-r.left+8;else if(r.right>a.right)p.scrollLeft+=r.right-a.right+8;}}const r=target.getBoundingClientRect();let clip={left:0,top:0,right:innerWidth,bottom:innerHeight};for(let p=target.parentElement;p;p=p.parentElement){const s=getComputedStyle(p),a=p.getBoundingClientRect();if(["hidden","clip","auto","scroll"].includes(s.overflowX)){clip.left=Math.max(clip.left,a.left);clip.right=Math.min(clip.right,a.right);}if(["hidden","clip","auto","scroll"].includes(s.overflowY)){clip.top=Math.max(clip.top,a.top);clip.bottom=Math.min(clip.bottom,a.bottom);}}if(r.width<=0||r.height<=0||r.left<clip.left-2||r.top<clip.top-2||r.right>clip.right+2||r.bottom>clip.bottom+2)throw Error("clipped click target: "+'+json.dumps(selector)+');const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);if(!hit||!target.contains(hit)&&!hit.contains(target))throw Error("click target covered: "+'+json.dumps(selector)+');return {x:r.x+r.width/2,y:r.y+r.height/2,fold:folds.length?target.textContent.trim():null,text:target.textContent.trim().slice(0,150)}')
            if point['fold']:
                self.actions.append({'stage': self.stage, 'expand': point['fold']})
                self.pointer(point)
                continue
            for _ in range(repeat):
                self.pointer(point)
            self.actions.append({'stage': self.stage, 'click': selector, 'text': point['text'], 'ms': round((time.monotonic()-started)*1000)})
            return
        raise AssertionError('Could not expose control: ' + selector)

    def route(self, name, view=None):
        menu = 'models' if name in ('preparation', 'task-models', 'models', 'chain', 'references') else 'connections' if name == 'connections' else 'work'
        self.click('[data-workbench-menu='+menu+']')
        self.click('.ide-app-menu [data-menu-command="route:'+name+'"]')
        self.wait(lambda: self.js('return location.hash==="#'+name+'"'))
        if view:
            self.wait(lambda: self.js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView==='+json.dumps(view)))

    def step(self, name):
        selector='[data-photo-action=compose-step][data-value='+name+']'
        def geometry():
            return self.js('const e=document.querySelector(".ide-work-area"),m=document.querySelector("#main"),r=m.getBoundingClientRect();return {hiddenScroll:e.scrollTop,mainTop:r.top,mainBottom:r.bottom,viewport:innerHeight}')
        try:
            self.click(selector)
        except AssertionError:
            before=geometry()
            if before['hiddenScroll']<=0:
                raise
            self.screenshot(self.stage+'-hidden-parent-block')
            self.checks.append({'name':'the original stage navigation remains user-accessible','ok':False,'stage':self.stage,'selector':selector,'observed':before})
            recovery={'kind':'harness-workaround','journey':self.stage,'selector':selector,'before':before}
            # Observe ordinary navigation and window resizing before touching
            # hidden scroll offsets. Their outcomes are not assumed to repair it.
            if not any(n.get('kind')=='recovery-observation' for n in self.notes):
                self.route('home')
                QTest.qWait(180)
                home=geometry()
                self.route('photo-tasks','compose')
                QTest.qWait(180)
                returned=geometry()
                self.window.resize(1300,820)
                QTest.qWait(180)
                self.window.resize(1280,800)
                QTest.qWait(180)
                self.notes.append({'kind':'recovery-observation','home_click':home,'return_click':returned,'resize_round_trip':geometry()})
            self.js('document.querySelector(".ide-work-area").scrollTop=0;return true')
            recovery['after_explicit_harness_reset']=geometry()
            self.notes.append(recovery)
            self.click(selector)
        after=geometry()
        if after['hiddenScroll']>0:
            self.checks.append({'name':'stage focus leaves the non-scrollable dock fixed','ok':False,'stage':self.stage,'selector':selector,'observed':after})
            self.notes.append({'kind':'harness-workaround','journey':self.stage,'after_stage':name,'observed':after,'operation':'Reset hidden parent scrollTop only to continue individual functional checks; original journey remains blocked.'})
            self.js('document.querySelector(".ide-work-area").scrollTop=0;return true')

    def screenshot(self, name):
        QTest.qWait(180)
        # Native inline dialogs are siblings of QWebEngineView; capture the
        # complete app so the artifact matches what a desktop user sees.
        self.window.grab().save(str(self.folder / (name+'.png')))
        value = self.js('const e=document.querySelector("#main"),r=e.getBoundingClientRect();return {route:location.hash,heading:e.querySelector("h1")?.textContent,text:e.innerText.slice(0,20000),chars:e.innerText.length,width:r.width,height:r.height,scrollHeight:e.scrollHeight,buttons:[...e.querySelectorAll("button,a.button")].filter(n=>n.getBoundingClientRect().width).map(n=>({text:n.innerText.trim().slice(0,110),disabled:n.disabled===true,blocked:n.getAttribute("aria-disabled")==="true"}))}')
        self.audit_screens.append({'name': name, 'screenshot': str(self.folder/(name+'.png')), **value})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('/tmp/efantas-beginner-general'))
    parser.add_argument('--roles', nargs='+', choices=['beginner', 'general'], default=['beginner', 'general'])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(args.out / 'qt-isolation')
    # Keep installer receipts and backend-home discovery inside the audit area.
    os.environ['EFANTAS_HOME'] = str(args.out / 'isolated-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(args.out / 'isolated-home/extra_detectors.json')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    picture = QImage(640, 480, QImage.Format.Format_RGB32)
    picture.fill(QColor('#193d50'))
    painter = QPainter(picture)
    painter.setPen(QColor('white'))
    painter.drawText(25, 230, 'SYNTHETIC UI AUDIT / NO MODEL INFERENCE')
    painter.end()
    source = args.out / 'synthetic-input.jpg'
    assert picture.save(str(source), 'JPEG')
    video = args.out / 'synthetic-video.webm'
    video.write_bytes(VIDEO_BYTES)
    spec = importlib.util.spec_from_file_location('audit_host', ROOT/'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    # The advanced dialog owns a second discovery path, independent from the
    # welcome page's SetupFlow. Replace that path before constructing a dialog:
    # its showEvent schedules search(), even if the audit immediately cancels.
    advanced_discovery = []
    connection_dialog = host.local_module('connection_dialog')
    guide = connection_dialog.local_module('connection_guide')
    def canned_advanced_search(self):
        self.stop()
        self.selected = None
        self.items = []
        self.list.clear()
        self.refresh.setEnabled(True)
        self.status.setText(_KO['text_003'])
        advanced_discovery.append({'target': self.mode.currentData(), 'probes': len(self.probes)})
    guide.ConnectionGuide.search = canned_advanced_search
    original_dialog_module = connection_dialog.local_module
    connection_dialog.local_module = lambda name: guide if name == 'connection_guide' else original_dialog_module(name)
    original_host_module = host.local_module
    host.local_module = lambda name: connection_dialog if name == 'connection_dialog' else original_host_module(name)
    cases = []

    def run_case(driver, name, function):
        driver.stage = name
        offset, action_offset, screen_offset = len(driver.checks), len(driver.actions), len(driver.audit_screens)
        started = time.monotonic()
        try:
            function(driver)
        except Exception as exc:
            driver.checks.append({'name': 'journey blocked or failed', 'ok': False, 'stage': name, 'error': type(exc).__name__+': '+str(exc)})
            driver.notes.append({'kind':'geometry-at-block','journey':name,'state':driver.js('const main=document.querySelector("#main");const rows=[];for(let e=main;e;e=e.parentElement){const r=e.getBoundingClientRect(),s=getComputedStyle(e);rows.push({tag:e.tagName,id:e.id,className:e.className,top:r.top,bottom:r.bottom,height:r.height,scrollTop:e.scrollTop,overflow:s.overflowY});}return {ancestors:rows,step:[...main.querySelectorAll("[data-photo-action=compose-step]")].map(e=>({key:e.dataset.value,top:e.getBoundingClientRect().top,bottom:e.getBoundingClientRect().bottom})),viewport:innerHeight}')})
            try:
                driver.screenshot(name+'-blocked')
            except Exception:
                pass
        row = {'role': driver.role, 'journey': name, 'checks': driver.checks[offset:],
               'actions': driver.actions[action_offset:], 'screens': driver.audit_screens[screen_offset:],
               'seconds': round(time.monotonic()-started, 2), 'synthetic_api': driver.fixture is not None,
               'setup_notes':driver.notes}
        row['passed'] = all(item['ok'] for item in row['checks'])
        cases.append(row)
        (args.out/'audit.json').write_text(json.dumps({'cases':cases,'scope':__doc__},ensure_ascii=False,indent=2))
        print(json.dumps({'role':driver.role,'journey':name,'passed':row['passed'],'checks':len(row['checks']),'actions':len(row['actions'])}),flush=True)

    def welcome_guide(d):
        d.screenshot('01-welcome')
        d.check('first welcome offers an explicit next connection step', d.js('return !!document.querySelector("#main [data-connection-action=open],#main [data-setup-target=local]")'))
        d.click('[data-workbench-menu=help]')
        d.click('.ide-app-menu [data-menu-command=language]')
        d.wait(lambda: d.js('return document.activeElement?.id==="app-language"'))
        d.field('#app-language', 'en')
        d.js('document.querySelector("#app-language").dispatchEvent(new Event("change",{bubbles:true}));return true')
        d.wait(lambda: d.js('return EfantasLocale.language()==="en"'))
        d.screenshot('02-english-settings')
        d.field('#app-language', 'ko')
        d.js('document.querySelector("#app-language").dispatchEvent(new Event("change",{bubbles:true}));return true')
        d.wait(lambda: d.js('return EfantasLocale.language()==="ko"'))
        d.click('[data-llm-setup=local]')
        d.wait(lambda: any(x.isVisible() for x in d.window.findChildren(QDialog)))
        local = d.window.assistant_client.dialog
        d.check('local LLM selection opens an inline explanation before any installation', local is not None and not local.isWindow())
        d.screenshot('03-local-llm-before-connect')
        local.reject()
        d.check('local dialog cancellation preserves disconnected app state', d.window.api_client is None)

    def connection_choices(d):
        d.route('connections')
        setup = d.window.setup_client
        # Seed discovery instead of contacting the user's existing localhost ports.
        def discover(target):
            setup.target, setup.phase, setup.rows = target, 'ready', []
            setup.auto_connect = False
            setup.message = _KO['text_004']
            setup.refresh()
        setup.discover = discover
        setup.available_install = lambda: None
        d.click('[data-setup-target=local]')
        d.wait(lambda: setup.target == 'local')
        d.screenshot('04-local-connection-unavailable')
        d.check('an unavailable local runtime does not claim an established connection', d.window.api_client is None and d.js('return EfantasConnections.snapshot().state!=="ready"'))
        d.click('[data-setup-target=remote]')
        setup.lan={'phase':'ready','rows':[{'id':'synthetic-unsupported','name':'Synthetic unsupported device','model':'unsupported test board','host':'invalid.example','port':2222,'device_id':'fixture-device','supported':False}], 'message':_KO['text_005']}
        setup.refresh()
        d.wait(lambda: d.js('return !!document.querySelector("[data-lan-use]")'))
        d.check('unsupported remote device is identified and cannot be implicitly chosen', d.js('return document.querySelector("[data-lan-use]").disabled'))
        d.screenshot('05-remote-unsupported')
        cancelled=[]
        timer=QTimer(d.window)
        timer.setInterval(40)
        def cancel():
            for dialog in d.window.findChildren(QDialog):
                if dialog.isVisible():
                    cancelled.append({'title':dialog.windowTitle(),'embedded':not dialog.isWindow()})
                    dialog.reject()
        timer.timeout.connect(cancel)
        timer.start()
        discovery_before = len(advanced_discovery)
        d.click('[data-connection-action=advanced]')
        d.wait(lambda: bool(cancelled) and not d.controller.changing)
        timer.stop()
        d.check('cancelling the real advanced connection dialog keeps the same welcome window', bool(cancelled) and cancelled[0]['embedded'] and d.controller.window is d.window and d.window.api_client is None)
        d.check('advanced connection discovery uses canned results without localhost health probes',
                len(advanced_discovery) > discovery_before and all(row['probes'] == 0 for row in advanced_discovery[discovery_before:]))

    def prepare_request(d, request):
        d.route('photo-tasks','compose')
        d.click('[data-photo-action=choose-image],[data-photo-action=choose-input]')
        d.wait(lambda: bool(d.state()['input']) and not d.state()['busy'])
        d.step('request')
        d.click('[data-photo-action=llm-profile][data-value=local]')
        d.field('#photo-request-text',request)
        d.click('[data-photo-action=submit-text]')
        d.wait(lambda: bool(d.state()['task']) and not d.state()['busy'])

    def photo_flow(d):
        d.route('photo-tasks','compose')
        d.cancel_picker=True
        d.click('[data-photo-action=choose-image],[data-photo-action=choose-input]')
        d.wait(lambda: not d.cancel_picker)
        d.check('cancelling file selection submits no input', d.counts()['/api/v1/inputs']==0)
        d.step('execute')
        d.check('skipping input produces a visible prerequisite explanation', d.js(('return !document.querySelector("#action-notice").hidden&&document.querySelector("#action-notice-message").textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')')) and not d.posts())
        d.screenshot('06a-input-prerequisite')
        d.click('#action-notice-dismiss')
        prepare_request(d,_KO['text_007'])
        d.screenshot('06-photo-interpretation')
        d.check('interpretation alone creates no plan or execution', d.counts()['/api/v1/tasks']==1 and d.counts()['/api/v1/plans']==d.counts()['/api/v1/runs']==0)
        d.click('[data-photo-action=confirm-task]',blocked=True)
        d.check('missing request approval is explained without creating a plan', d.counts()['/api/v1/plans']==0 and d.js('return !document.querySelector("#action-notice").hidden'))
        d.screenshot('06b-request-confirmation-prerequisite')
        d.click('#action-notice-dismiss')
        d.click('#photo-confirm-task')
        d.click('[data-photo-action=confirm-task]')
        d.wait(lambda: bool(d.state()['plan']) and not d.state()['busy'])
        d.screenshot('07a-plan-created-before-step-navigation')
        d.step('plan')
        d.screenshot('07-photo-plan')
        d.check('a visible block plan precedes execution', d.js('return document.querySelectorAll("#photo-plan .pt-node").length>0') and d.counts()['/api/v1/runs']==0)
        d.step('execute')
        d.click('[data-photo-action=start-run]')
        d.route('analysis-results','results')
        d.wait(lambda: (d.state()['run'] or {}).get('state')=='succeeded',25)
        d.wait(lambda: d.js('return !!document.querySelector(".pt-primary-evidence img")?.naturalWidth'))
        d.screenshot('08-photo-zero-result')
        d.check('completed zero result is distinguished from failure', d.js('return document.querySelector(".pt-count strong")?.textContent==="0"') and d.state()['run']['result']['complete'] is True)
        d.check('one explicit execution produces only one run',d.counts()['/api/v1/runs']==1)

    def missing_preparation(d):
        d.route('photo-tasks','compose')
        d.click('[data-photo-action=reset]')
        d.wait(lambda: d.state()['task'] is None and not d.state()['busy'])
        d.fixture.missing_model=True
        prepare_request(d,_KO['text_007'])
        d.click('#photo-confirm-task')
        d.click('[data-photo-action=confirm-task]')
        d.wait(lambda: bool(d.state()['plan']) and not d.state()['busy'])
        before=d.counts()['/api/v1/runs']
        d.step('execute')
        d.click('[data-photo-action=start-run]',blocked=True)
        d.screenshot('09-model-prerequisite')
        d.check('missing model blocks execution and provides preparation guidance', d.counts()['/api/v1/runs']==before and d.js('return !document.querySelector("#action-notice").hidden'))
        d.click('#action-notice-action')
        d.wait(lambda: d.js('return location.hash==="#preparation"'))
        d.screenshot('10-model-preparation')
        d.check('preparation does not approve or download a model', d.js('return !!document.querySelector("[data-setup-consent=plate_detector]")&&!document.querySelector("[data-setup-consent=plate_detector]").checked') and not any('/setup/prepare' in r['path'] for r in d.posts()))

    def video_flow(d):
        prepare_request(d,_KO['text_008'])
        d.click('#photo-confirm-task')
        d.click('[data-photo-action=confirm-task]')
        d.wait(lambda: bool(d.state()['plan']) and not d.state()['busy'])
        d.step('plan')
        d.screenshot('11-video-plan')
        d.check('video plan states an explicit temporal aggregation scope',d.state()['plan']['output']['scope']=='unique_tracks' if 'scope' in d.state()['plan'].get('output',{}) else d.js(('return document.querySelector("#photo-plan").innerText.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
        d.step('execute')
        d.click('[data-photo-action=start-run]')
        d.route('analysis-results','results')
        d.wait(lambda: (d.state()['run'] or {}).get('state')=='succeeded',25)
        d.screenshot('12-video-tracks-result')
        d.check('video result is labelled as tracks and not verified physical identity',d.js(('return document.querySelector("#main").innerText.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')) and d.counts()['/api/v1/runs']==1)

    def readonly_and_loss(d):
        d.route('photo-tasks','compose')
        d.step('execute')
        d.screenshot('13-read-only')
        d.check('unavailable input or permission is explained without a write',not d.posts() and d.js('return !document.querySelector("#action-notice").hidden'))
        d.fixture.offline=True
        d.click('[data-photo-action=refresh]')
        d.wait(lambda: not d.state()['busy'] and bool(d.state()['error']))
        d.screenshot('14-disconnected-error')
        d.check('read failure remains visibly recoverable instead of showing a completed result',d.js('return !!document.querySelector("#main [data-photo-action=refresh]")&&!!document.querySelector("#main .pt-error,#main [role=alert]")') and not d.posts())

    for role in args.roles:
        welcome=Audit(app,host,None,args.out/(role+'-welcome'),role,source,welcome=True)
        try:
            run_case(welcome,'01-welcome-language-llm',welcome_guide)
            run_case(welcome,'02-connection-unavailable-cancel',connection_choices)
        finally:
            welcome.close()
        fixture=AuditFixture(source.read_bytes()).start()
        photo=Audit(app,host,fixture,args.out/(role+'-photo'),role,source)
        try:
            run_case(photo,'03-photo-request-plan-result',photo_flow)
            run_case(photo,'04-required-model-preparation',missing_preparation)
        finally:
            photo.close();fixture.close()
        fixture=VideoFixture(source.read_bytes()).start()
        movie=Audit(app,host,fixture,args.out/(role+'-video'),role,video)
        try:
            run_case(movie,'05-video-request-plan-result',video_flow)
        finally:
            movie.close();fixture.close()
        fixture=AuditFixture(source.read_bytes()).start()
        readonly=Audit(app,host,fixture,args.out/(role+'-readonly'),role,source,writable=False)
        try:
            run_case(readonly,'06-readonly-connection-loss',readonly_and_loss)
        finally:
            readonly.close();fixture.close()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        app.processEvents()
    print(json.dumps({'journeys':len(cases),'passed':sum(c['passed'] for c in cases),'out':str(args.out)}),flush=True)
    return 0 if all(c['passed'] for c in cases) else 1


if __name__=='__main__':
    raise SystemExit(main())
