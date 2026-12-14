"""Developer/researcher UX audit through actual offscreen Qt pointer input.

The localhost fixture is synthetic. These observations do not establish model,
LLM, decoder, hardware, remote-device, or inference quality compatibility.
The default journeys expose controls programmatically to verify their behavior;
they do not prove user scrolling access. --plan-observation-only uses only
scrollable ancestors and reports the known hidden-ancestor layout regression.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'advanced_audit.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
import os
from pathlib import Path
import time
import traceback

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT
from representative_journey_smoke import Journey


class Audit(Journey):
    def __init__(self, app, host, fixture, folder, role, source, *, observe_plan_only=False):
        self.observe_plan_only = observe_plan_only
        folder.mkdir(parents=True, exist_ok=True)
        super().__init__(app, host, fixture, folder, 'ko', role, source,
                         writable=True, screenshots=True)
        self.actions, self.views, self.journeys = [], [], []
        self.wait(lambda: self.js('return globalThis.EfantasDesktop?.ready && '
                                 'EfantasWorkbenchShell?.snapshot().ready'))
        self.wait(lambda: self.state()['connection'] == 'ready')
        self.click('#workspace-open')
        self.click('label:has(input[name=workspace-mode][value=' + role + '])')
        self.wait(lambda: self.js('return EfantasDesktop.workspace.snapshot().mode==='
                                 + json.dumps(role) + '&&document.querySelector('
                                 '"#workspace-switch-overlay").hidden'))

    def click(self, selector, *, right=False, repeat=1, blocked=False):
        for _ in range(10):
            point = self.js('const e=document.querySelector(' + json.dumps(selector) + ');'
                'if(!e)throw Error("missing control: "+' + json.dumps(selector) + ');'
                'const folds=[];for(let p=e.parentElement;p;p=p.parentElement)'
                'if(p.tagName==="DETAILS"&&!p.open)folds.unshift(p);'
                'const n=folds.length?folds[0].querySelector(":scope>summary"):e;'
                + ('' if blocked else 'if(n.disabled)throw Error("disabled control");')
                + ('const chain=[];for(let p=n.parentElement;p;p=p.parentElement)chain.push(p);'
                   'for(const p of chain.reverse()){const s=getComputedStyle(p),a=p.getBoundingClientRect(),r=n.getBoundingClientRect();'
                   'if(["auto","scroll"].includes(s.overflowY))p.scrollTop+=r.top-a.top-(a.height-r.height)/2;'
                   'if(["auto","scroll"].includes(s.overflowX))p.scrollLeft+=r.left-a.left-(a.width-r.width)/2;}'
                   if self.observe_plan_only else 'n.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});') +
                'const r=n.getBoundingClientRect();let c={left:0,top:0,right:innerWidth,bottom:innerHeight};'
                'for(let p=n.parentElement;p;p=p.parentElement){const s=getComputedStyle(p),a=p.getBoundingClientRect();'
                'if(["hidden","clip","auto","scroll"].includes(s.overflowX)){c.left=Math.max(c.left,a.left);c.right=Math.min(c.right,a.right);}'
                'if(["hidden","clip","auto","scroll"].includes(s.overflowY)){c.top=Math.max(c.top,a.top);c.bottom=Math.min(c.bottom,a.bottom);}}'
                'if(r.width<=0||r.height<=0||r.left<c.left-2||r.top<c.top-2||r.right>c.right+2||r.bottom>c.bottom+2)'
                'throw Error("clipped control: "+' + json.dumps(selector) + ');'
                'return {x:r.x+r.width/2,y:r.y+r.height/2,fold:folds.length>0&&n!==e,text:n.innerText?.trim().slice(0,120)}')
            zoom = self.window.view.zoomFactor()
            for _ in range(repeat):
                QTest.mouseClick(self.window.view.focusProxy() or self.window.view,
                                 Qt.MouseButton.RightButton if right and not point['fold'] else Qt.MouseButton.LeftButton,
                                 Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(point['x']*zoom), round(point['y']*zoom)))
                QTest.qWait(90)
            self.actions.append({'stage': self.stage, 'selector': selector, **point})
            if not point['fold']:
                return
        raise AssertionError('Could not expand control ancestors: ' + selector)

    def route(self, name, view=None):
        menu = ('models' if name in ('preparation', 'task-models', 'models', 'chain', 'references', 'identity')
                else 'tools' if name in ('task-documents', 'experiments', 'domains', 'operations', 'features')
                else 'connections' if name == 'connections' else 'work')
        self.click('[data-workbench-menu=' + menu + ']')
        self.click('.ide-app-menu [data-menu-command="route:' + name + '"]')
        self.wait(lambda: self.js('return location.hash==="#' + name + '"'))
        QTest.qWait(180)

    def menu(self, category, command):
        if command.startswith('toggle:'):
            panel = command.split(':', 1)[1]
            selector = '.dv-tab[data-tab-panel-id=' + json.dumps(panel) + ']'
            if self.js('return !!document.querySelector(' + json.dumps(selector) + ')'):
                self.click(selector)
                return
        self.click('[data-workbench-menu=' + category + ']')
        self.click('.ide-app-menu [data-menu-command=' + json.dumps(command) + ']')

    def screen(self, name):
        path = self.folder / (name + '.png')
        self.window.view.grab().save(str(path))
        value = self.js('const e=document.querySelector("#main"),r=e.getBoundingClientRect();'
            'return {route:location.hash,shell:EfantasWorkbenchShell.snapshot(),text:e.innerText.slice(0,25000),'
            'width:r.width,height:r.height,scrollHeight:e.scrollHeight,buttons:[...e.querySelectorAll("button,a.button")].'
            'filter(n=>n.getBoundingClientRect().width).map(n=>({text:n.innerText.trim().slice(0,100),disabled:n.disabled===true,'
            'ariaDisabled:n.getAttribute("aria-disabled")})),status:[...document.querySelectorAll(".ide-status-view")].map(n=>({id:n.id,text:n.innerText})),properties:document.querySelector("#workbench-properties")?.innerText}')
        self.views.append({'name': name, 'path': str(path), **value})
        return value

    def run_journey(self, name, operation):
        self.stage = name
        started = time.monotonic()
        before = self.counts()
        try:
            detail = operation()
            accessible = detail.get('accessibility_ok', True)
            self.journeys.append({'name': name, 'ok': accessible, 'details': detail,
                                  **({'error': 'Plan generation scrolled a hidden work-area ancestor; tabs are outside the usable pane.'}
                                     if not accessible else {})})
        except Exception as error:
            self.journeys.append({'name': name, 'ok': False, 'error': str(error),
                                  'traceback': traceback.format_exc()})
            self.screen(name + '-failure')
        self.journeys[-1].update(seconds=round(time.monotonic()-started, 2),
                                 posts_before=before, posts_after=self.counts())

    def preparation(self):
        self.route('preparation')
        self.wait(lambda: self.js('return !!document.querySelector("[data-key=setup-person_reid]")'))
        self.click('[data-key=setup-person_reid] details>summary')
        self.wait(lambda: self.js('return document.querySelector("[data-key=setup-person_reid] details").open'))
        self.check('license and source visible', self.js('return document.querySelector("[data-key=setup-person_reid]").innerText.toLowerCase().includes("apache-2.0")'))
        consent = self.js('return [...document.querySelectorAll("[data-setup-consent]")].map(e=>({id:e.dataset.setupConsent,checked:e.checked}))')
        view = self.screen('01-preparation-license')
        self.route('task-models')
        self.screen('01-analysis-models')
        self.route('models')
        self.screen('01-device-models')
        self.route('preparation')
        after = self.js('return [...document.querySelectorAll("[data-setup-consent]")].map(e=>({id:e.dataset.setupConsent,checked:e.checked}))')
        self.check('viewing licenses preserves consent', consent == after)
        permissions = self.js(('return {message:document.querySelector("#main").innerText.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + '),downloadButtons:[...document.querySelectorAll("[data-first-setup=download]")].map(e=>({disabled:e.disabled}))}'))
        self.check('preparation permission denial is visible and guarded',
                   permissions['message'] and permissions['downloadButtons']
                   and all(x['disabled'] for x in permissions['downloadButtons']))
        return {'revision_visible': _KO['text_002'] in view['text'],
                'consents_unchanged': consent == after,
                'preparation_permission': permissions,
                'coverage': 'Canned setup metadata; model install/catalog availability not validated.'}

    def documents(self):
        self.route('task-documents')
        self.wait(lambda: self.js('return !!document.querySelector(".td-document .td-raw") || !!document.querySelector(".td-error")'), 20)
        self.screen('02-documents-initial')
        self.click('.td-catalog>summary')
        choices = self.js('return [...document.querySelectorAll("[data-task-doc=example]")].map(e=>({id:e.dataset.exampleId,text:e.innerText}))')
        plan = next((e['id'] for e in choices if '.plan.' in e['id']), None)
        if plan:
            self.click('[data-task-doc=example][data-example-id=' + json.dumps(plan) + ']')
            self.wait(lambda: self.js('return !!document.querySelector(".td-document .td-raw")'))
            self.click('.td-document>.td-raw:last-child>summary')
            self.check('selected plan original JSON can be opened', self.js('return document.querySelector(".td-document>.td-raw:last-child").open && document.querySelector(".td-document>.td-raw:last-child pre").textContent.trim().startsWith("{")'))
            self.screen('02-plan-json')
        self.click('[data-task-doc=toggle-paste]')
        self.field('#task-doc-json', '{not valid JSON')
        self.click('[data-task-doc=inspect]')
        self.wait(lambda: self.js('return !!document.querySelector(".td-error")'))
        invalid = self.screen('02-invalid-json')
        example_id = choices[0]['id']
        self.click('[data-task-doc=example][data-example-id=' + json.dumps(example_id) + ']')
        self.wait(lambda: self.js('return !!document.querySelector(".td-document .td-raw") && !document.querySelector(".td-error")'))
        self.screen('02-recovered-json')
        return {'examples': choices, 'invalid_error': invalid['text'][-1800:],
                'recovered': True, 'coverage': 'Actual native schema validation, structural only.'}

    def analysis(self):
        self.route('photo-tasks')
        self.click('[data-photo-action=choose-image],[data-photo-action=choose-input]')
        self.wait(lambda: self.state().get('input') and not self.state().get('busy'))
        self.menu('analysis', 'stage:request')
        self.click('[data-photo-action=llm-profile][data-value=local]')
        self.field('#photo-request-text', _KO['text_003'])
        self.click('[data-photo-action=submit-text]')
        self.wait(lambda: self.state().get('task') and not self.state().get('busy'))
        self.click('#photo-confirm-task')
        self.click('[data-photo-action=confirm-task]')
        self.wait(lambda: self.state().get('plan') and not self.state().get('busy'))
        if self.observe_plan_only:
            QTest.qWait(350)
            observation = self.js('const nodes=[...document.querySelectorAll(".ide-work-area,#workbench-dock,#main,.dv-tabs-and-actions-container,[data-photo-action=compose-step]")];'
                'return {viewport:{width:innerWidth,height:innerHeight},nodes:nodes.map(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);'
                'return {id:e.id,classes:e.className,action:e.dataset.photoAction,value:e.dataset.value,text:e.innerText.slice(0,100),'
                'overflowX:s.overflowX,overflowY:s.overflowY,scrollTop:e.scrollTop,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight,'
                'rect:{x:r.x,y:r.y,top:r.top,bottom:r.bottom,left:r.left,right:r.right,width:r.width,height:r.height}}})}')
            (self.folder/'plan-generated-before-next-action.json').write_text(json.dumps(observation, ensure_ascii=False, indent=2)+'\n')
            self.screen('03-plan-generated-before-next-action')
            work_area = next(n for n in observation['nodes'] if 'ide-work-area' in n['classes'])
            return {'coverage': 'User-scrollable ancestors only; plan generated and layout observed before any further helper click.',
                    'accessibility_ok': abs(work_area['scrollTop']) <= 1,
                    'observation': observation}
        self.menu('analysis', 'stage:plan')
        self.wait(lambda: self.js('return !!document.querySelector("#photo-plan .pt-node[data-key]")'))
        self.click('#photo-plan .pt-node[data-key=photo-node-det]', right=True)
        self.click('.ide-app-menu [data-menu-command=inspect-block]')
        self.wait(lambda: self.js('return !!document.querySelector("#workbench-properties .ide-property-list")'))
        self.check('detector model and score parameter readable in inspector', self.js('return document.querySelector("#workbench-properties").innerText.includes("rtdetr") && document.querySelector("#workbench-properties pre").textContent.includes("score_min")'))
        self.screen('03-plan-block-properties')
        # New plan must be approved; inspection itself is not execution consent.
        if not self.state().get('plan_confirmed'):
            self.click('[data-photo-action=confirm-plan]')
            self.wait(lambda: self.state().get('plan_confirmed'))
        self.menu('analysis', 'stage:run')
        self.click('[data-photo-action=start-run]')
        self.wait(lambda: (self.state().get('run') or {}).get('state', '').startswith('succeeded'), 25)
        self.route('analysis-results')
        self.screen('03-synthetic-result')
        return {'run': self.state().get('run'), 'picker': self.pickers,
                'coverage': 'Real Qt file dialog and UI; synthetic interpretation/plan/run, no actual model.'}

    def experiments(self):
        self.route('experiments')
        self.click('[data-experiment=source][data-source=common]')
        self.field('#experiment-title', self.role + ' synthetic comparison')
        self.field('#experiment-question', _KO['text_004'])
        self.click('[data-experiment=question-save]')
        self.screen('04-question-draft')
        self.click('[data-experiment=refresh-common]')
        self.wait(lambda: self.js('return !document.querySelector("[data-experiment=refresh-common]").disabled'))
        self.screen('04-baseline-readiness')
        self.click('[data-experiment=create]')
        self.wait(lambda: self.js('return EfantasDesktop.experiments.store.snapshot().items.length===1'))
        self.field('#experiment-name', _KO['text_005'])
        self.field('#experiment-change', _KO['text_006'])
        self.click('[data-experiment=variant]')
        self.field('#experiment-note', _KO['text_007'])
        self.click('[data-experiment=observe]')
        self.click('details[data-key^=observation-]>summary')
        self.screen('04-variant-comparison')
        exported = self.js('return EfantasDesktop.experiments.store.export()')
        (self.folder/'experiment-export-data.json').write_text(json.dumps(exported, ensure_ascii=False, indent=2)+'\n')
        return {'snapshot': self.js('return EfantasDesktop.experiments.store.snapshot()'),
                'export_data': str(self.folder/'experiment-export-data.json'),
                'coverage': 'Local draft/baseline/variant/observation real; new variant inference and native save-dialog export not tested.'}

    def diagnostics(self):
        for panel in ('problems', 'output', 'debug', 'connections'):
            self.menu('view', 'toggle:' + panel)
            QTest.qWait(180)
            self.screen('05-bottom-' + panel)
        self.menu('analysis', 'stage:request')
        self.fixture.case = 'quota'
        self.field('#photo-request-text', _KO['text_008'])
        self.click('[data-photo-action=submit-text]')
        self.wait(lambda: bool(self.state().get('error')))
        error = self.screen('05-interpretation-error')
        self.menu('view', 'toggle:problems')
        QTest.qWait(800)
        self.screen('05-problems-with-error')
        self.fixture.case = 'people'
        self.field('#photo-request-text', _KO['text_003'])
        self.click('[data-photo-action=submit-text]')
        self.wait(lambda: not self.state().get('busy') and not self.state().get('error'))
        self.screen('05-error-recovered')
        return {'error_text': error['text'][-3000:], 'recovered': True,
                'coverage': 'Fixture API failure/retry, not real provider quota or remote transport.'}

    def narrow(self):
        self.window.resize(900, 650)
        self.window.view.setZoomFactor(1.25)
        QTest.qWait(500)
        self.route('preparation')
        self.click('[data-key=setup-person_reid] details>summary')
        self.screen('06-small-preparation')
        self.route('task-documents')
        self.click('[data-task-doc=toggle-paste]')
        self.screen('06-small-documents')
        self.menu('view', 'toggle:assistant')
        QTest.qWait(150)
        assistant = self.screen('06-small-assistant')
        metrics = self.js('return {width:innerWidth,height:innerHeight,overflow:document.documentElement.scrollWidth-innerWidth,'
                          'anchors:["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>({id,count:document.querySelectorAll("#"+id).length}))}')
        self.check('narrow viewport no horizontal page overflow', metrics['overflow'] <= 2, metrics=metrics)
        self.check('narrow layout retains each controller anchor once', all(x['count'] == 1 for x in metrics['anchors']))
        self.window.view.setZoomFactor(1)
        self.window.resize(1280, 800)
        QTest.qWait(250)
        self.route('experiments')
        self.screen('06-restored-experiment')
        return {'metrics': metrics, 'layout': assistant['shell'],
                'coverage': 'Logical 720x520 window; pane scrolling/menus. No screen capture/camera/hardware.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('/tmp/efantas-advanced/run'))
    parser.add_argument('--roles', nargs='+', choices=('developer', 'researcher'), default=['developer', 'researcher'])
    parser.add_argument('--plan-observation-only', action='store_true',
                        help='Drive one plan per role using only user-scrollable ancestors; inspect layout before further clicking.')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    os.environ['EFANTAS_HOME'] = str(args.out/'isolated-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(args.out/'isolated-home/extra_detectors.json')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor('#193d50'))
    painter = QPainter(image)
    painter.setPen(QColor('white'))
    painter.drawText(25, 230, 'SYNTHETIC ADVANCED AUDIT / NO INFERENCE')
    painter.end()
    source = args.out/'synthetic.jpg'
    assert image.save(str(source), 'JPEG')
    spec = importlib.util.spec_from_file_location('advanced_host', ROOT/'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    report = {'baseline': 'a2bdd95', 'fixture_only': True, 'roles': [], 'unverified': [
        'Real local/cloud LLM output, downloaded models, inference correctness, remote devices, hardware and cameras.',
        'Legacy model catalog/chain operations unavailable in SetupFixture are UI-only observations, not backend failures.',
        'Experiment condition change rerun and native save-dialog export are not asserted as executed.',
        'Read-only permission mode is covered by existing representative smoke, not exercised by this advanced audit.']}
    for role in args.roles:
        fixture = SetupFixture(source.read_bytes()).start()
        audit = None
        try:
            audit = Audit(app, host, fixture, args.out/role, role, source,
                          observe_plan_only=args.plan_observation_only)
            operations = ([('03-plan-generated-without-hidden-scroll', audit.analysis)]
                          if args.plan_observation_only else [('01-model-readiness-license', audit.preparation),
                                   ('02-task-json-and-recovery', audit.documents),
                                   ('03-block-plan-and-synthetic-run', audit.analysis),
                                   ('04-experiment-baseline-comparison', audit.experiments),
                                   ('05-diagnostics-and-api-recovery', audit.diagnostics),
                                   ('06-narrow-panels-and-restore', audit.narrow)])
            for name, function in operations:
                audit.run_journey(name, function)
            item = {'role': role, 'journeys': audit.journeys, 'checks': audit.checks,
                    'views': audit.views, 'actions': audit.actions,
                    'console_errors': list(audit.window.page.console_errors),
                    'posts': audit.counts(), 'requests': fixture.requests}
            report['roles'].append(item)
        except Exception as error:
            report['roles'].append({'role': role, 'startup_error': str(error), 'traceback': traceback.format_exc()})
        finally:
            if audit:
                audit.close()
            fixture.close()
        (args.out/'advanced-audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    failures = sum(not j['ok'] for r in report['roles'] for j in r.get('journeys', []))
    print(json.dumps({'artifact': str(args.out/'advanced-audit.json'), 'journeys': sum(len(r.get('journeys', [])) for r in report['roles']),
                      'failures': failures, 'startup_errors': [r.get('startup_error') for r in report['roles'] if r.get('startup_error')]}, ensure_ascii=False))
    return 1 if failures or any(r.get('startup_error') for r in report['roles']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
