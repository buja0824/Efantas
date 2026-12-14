"""KO/EN legacy desktop pages in real Qt with synthetic read-only HTTP.

The fixture imports no runtime server and never uses a camera, model, provider,
credentials, user profile or existing service. Locale changes cannot submit work.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'legacy_ui_smoke.json').read_text(encoding='utf-8'))

from copy import deepcopy
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from role_steps_2_ui_smoke import RoleStepsFixture, RAW_MODEL, RAW_LAYER
from photo_tasks_fixture import ROOT

RAW_REQUEST = _KO['text_001']
RAW_NOTE = _KO['text_002']
RAW_ERROR = _KO['text_003']
RAW_TASK = _KO['text_004']


class LegacyFixture(RoleStepsFixture):
    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if method == 'GET' and path in ('/api/home', '/api/state', '/api/search/aux', '/api/search/policy', '/api/tasks', '/api/monitor', '/api/health'):
            self.requests.append({'method': method, 'path': path})
            search = {'query_id': 'fixture-query', 'request': RAW_REQUEST, 'status': 'running',
                      'message': RAW_ERROR, 'deployed_at': '2026-10-16T00:00:00Z',
                      'channels': [{'id': 'fixture-camera', 'source': 'fixture-source'}]}
            if path == '/api/home':
                return 200, {'cams': {'fixture-camera': {'frame_age': 0}}, 'device': {'runner': True},
                             'backend': 'fixture', 'device_age': 0, 'search': search, 'recent_events': []}
            if path == '/api/state':
                return 200, {'events': [{'id': 1301, 'camera': 'fixture-camera', 'query_id': 'fixture-query',
                                        'timestamp': '2026-10-16T00:01:00Z', 'description': RAW_TASK,
                                        'report_status': 'done', 'report': RAW_NOTE, 'request': RAW_REQUEST,
                                        'attributes': {_KO['text_005']: {'label': _KO['text_006']}}, 'score': 0,
                                        'target_type': 'person', 'sample': False},
                                       {'id': 1302, 'query_id': 'fixture-query',
                                        'timestamp': '2026-10-16T00:02:00Z', 'description': 'Camera-missing fixture event',
                                        'report_status': 'done', 'report': 'Synthetic event without a camera field.',
                                        'request': RAW_REQUEST, 'attributes': {}, 'score': 0,
                                        'target_type': 'person', 'sample': False}],
                             'search': search, 'backend': 'fixture', 'search_generation': 0}
            if path == '/api/search/aux':
                return 200, {'configured': False, 'enabled': False, 'compound': False, 'runner_mode': 'off',
                             'attached': None, 'groups': {}, 'query_id': 'fixture-query', 'generation': 0,
                             'search_status': 'running', 'requested': {'runner_mode': 'off', 'enabled': False},
                             'applied': None, 'in_sync': None}
            if path == '/api/search/policy':
                return 200, {'active': True, 'query_id': 'fixture-query', 'generation': 0, 'search_status': 'running',
                             'policy': {'priority': ['size'], 'object_class_order': ['person']},
                             'cooldown_s': 0, 'keys': {'size': _KO['text_007']},
                             'default': {'priority': ['size'], 'object_class_order': ['person']}}
            if path == '/api/tasks':
                task = {'kind': 'train', 'id': 'fixture-job', 'title': RAW_TASK, 'state': 'failed',
                        'human_wait': False, 'cancellable': False, 'phase': 'fixture-phase',
                        'started_at': None, 'finished_at': None, 'error': RAW_ERROR, 'result': None, 'detail': {}}
                return 200, {'tasks': [task], 'active': [], 'human_wait': []}
            if path == '/api/monitor':
                return 200, {'cams': {'fixture-camera': {'frame_age': 0, 'pipeline': {'fps': 0, 'rx_fps': 0}}},
                             'search': search}
            return 200, {'ok': True, 'device': {'runner': True}}
        result = super().dispatch(method, target, headers, raw)
        if method == 'GET' and path == '/api/device' and result[0] == 200:
            alt = deepcopy(result[1]['cards'][0]);alt['card_id'] = 'fixture:alternate-model'
            result[1]['cards'].append(alt)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--journey-only', action='store_true', help='Run state-preservation journey after the full route matrix was checked.')
    args = parser.parse_args();out = args.out
    out.mkdir(parents=True, exist_ok=True)
    environment = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(out / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(out / 'isolated-backend-home' / 'extra_detectors.json')
    app = QApplication([]);fixture = LegacyFixture().start()
    spec = importlib.util.spec_from_file_location('legacy_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin)
    window.compatibility_client.close();window.first_setup.deploy_guard = lambda: 'Synthetic read-only fixture.'
    window.resize(1280, 820);window.show()
    checks=[];stage='startup'

    def wait(predicate, seconds=12):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if predicate():return
            QTest.qWait(30)
        raise AssertionError('Legacy Qt condition timed out at '+stage)

    def js(source):
        values=[]
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+source+'})()}}catch(e){return {error:e.message}}})())',values.append)
        wait(lambda:bool(values),5);result=json.loads(values[0] or '{}')
        if result.get('error'):raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value, **context):
        checks.append({'name':name,'ok':bool(value),**context})
        if not value:raise AssertionError(name)

    def language(code):
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:'+json.dumps(code)+'}));return true')
        wait(lambda:js('return EfantasLocale.language()==='+json.dumps(code)));QTest.qWait(60)

    def route(name, role='developer'):
        js('EfantasDesktop.workspace.select('+json.dumps(role)+');location.hash='+json.dumps('#'+name)+';return true')
        wait(lambda:js('return location.hash==='+json.dumps('#'+name)+'&&!!document.querySelector("#main .page-heading h1")'))
        QTest.qWait(100)
        stores={'models':'models','chain':'models','configuration':'configuration','domains':'domains','tasks':'tasks'}
        if name in stores:wait(lambda:js('return EfantasDesktop.'+stores[name]+'.snapshot().status==="ready"'))
        if name=='operations':wait(lambda:js('return EfantasDesktop.operations.snapshot().aux.status==="ready"&&EfantasDesktop.operations.snapshot().policy.status==="ready"'))
        if name=='monitor':wait(lambda:js('return EfantasDesktop.monitor.snapshot().status==="ready"'))

    def state():
        return js('''
            const a=EfantasDesktop,m=a.models.snapshot(),t=a.tasks.snapshot(),c=a.configuration.snapshot(),d=a.domains.snapshot(),g=a.layerGraph.snapshot(),r=a.registration.snapshot();
            return JSON.stringify({mode:a.workspace.snapshot().mode,registration:{open:r.open,draft:r.draft,dirty:r.dirty},models:{selected:m.selected,query:m.query,task:m.task},tasks:{selected:t.selected,query:t.query,filter:t.filter,details:t.details,executionDetails:t.executionDetails},configuration:{selected:c.selected,details:c.details},domains:{selected:d.selected,inspected:d.inspected},graph:{selected:g.selected,source:g.source,view:g.view},folds:EfantasPlatform.preferences.get('role-navigation-folds-v1',{}),baseline:EfantasPlatform.preferences.get('role-chain-baseline:'+encodeURIComponent(EfantasHost.storageOrigin||EfantasHost.origin),null)});
        ''')

    def mutations():return sum(row['method']!='GET' for row in fixture.requests)

    try:
        wait(lambda:js('return !!globalThis.EfantasDesktop?.ready&&EfantasDesktop.provider.snapshot().connected'))
        check('native permissions are read-only',js('return !EfantasPlatform.searchControl&&!EfantasPlatform.deployControl&&!EfantasPlatform.chainControl'))
        routes=('models','chain','configuration','operations','tasks','domains','search','monitor','results','settings')
        for code in (() if args.journey_only else ('ko','en')):
            language(code)
            for role in ('beginner','general','developer','researcher'):
                for name in routes:
                    stage=code+':'+role+':'+name;route(name,role)
                    observation=js('''
                        const main=document.querySelector('#main'),h=main.querySelector('.page-heading h1');
                        return {heading:h.textContent,routeLabel:document.querySelector('#route-label').textContent,expected:EfantasWorkspace.label(location.hash.slice(1)),dialogs:!!document.querySelector('dialog[open]')};
                    ''')
                    check('route heading and navigation use current language',bool(observation['heading']) and observation['routeLabel']==observation['expected'] and (any(_KO['text_008']<=c<=_KO['text_009'] for c in observation['heading'])==(code=='ko')),language=code,role=role,route=name,heading=observation['heading'])
                    check('navigation opens no confirmation and sends no mutation',not observation['dialogs'] and mutations()==0,language=code,role=role,route=name)
                    markers={
                        'models':('.model-detail h2','device_models.model_details'),
                        'chain':('[data-layer-view=list]','device_graph.view.list'),
                        'configuration':('#config-identifiers summary','device_configuration.configuration_identifiers_and_stage_details'),
                        'operations':('#operation-policy-details summary','device_operations.server_defaults'),
                        'tasks':('[data-key=task-tools] label','device_tasks.search_tasks'),
                        'domains':('[data-action=domain-choose]','device_domains.select_this_version_for_the_next_request'),
                        'search':('.current-task .section-heading h2','device_legacy.server_search_status'),
                        'monitor':('label[for=monitor-camera]','role_steps.fact.camera'),
                        'results':('.result-detail .section-heading h2','device_legacy.candidate_details'),
                        'settings':('[data-key=app-language] h2','settings.language_heading'),
                    }
                    selector,key=markers[name]
                    check('screen control label follows the real catalog',js('const el=document.querySelector('+json.dumps(selector)+');return !!el&&el.textContent.trim()===EfantasLocale.t('+json.dumps(key)+').trim()'),language=code,role=role,route=name,key=key)
        stage='model selection and language preservation';route('models')
        js('const q=document.getElementById("model-query");q.value="fixture:";q.dispatchEvent(new Event("input",{bubbles:true}));const t=document.getElementById("model-task");t.value="object-detection";t.dispatchEvent(new Event("change",{bubbles:true}));return true')
        js('document.querySelector("[data-action=model-select][data-id=\\"fixture:alternate-model\\"]").click();const b=document.querySelector("#navigation [data-role-fold][data-step-route=models]");b.click();return true')
        js(('document.querySelector("[data-action=registration-open]").click();for(const [name,value]of [["name","fixture/draft-legacy"],["family","fixture-family"],["note",' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ']]){const input=document.getElementById("registration-"+name);input.value=value;input.dispatchEvent(new Event("input",{bubbles:true}));}document.getElementById("registration-note").focus();return true'))
        before=state();post_before=mutations()
        for code in ('ko','en','ko','en'):
            language(code)
            check('model filter, chosen card and folds survive locale',state()==before and js('return document.getElementById("model-query").value==="fixture:"&&document.getElementById("model-task").value==="object-detection"'),language=code)
            check('model detail headings follow catalog',js('return document.querySelector(".model-detail h2").textContent===EfantasLocale.t("device_models.model_details")'),language=code)
            check('registration draft stays open, focused and unsubmitted on locale',js(('const r=EfantasDesktop.registration.snapshot();return r.open&&r.dirty&&r.draft.note===' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + '&&document.getElementById("registration-note").value===r.draft.note&&document.activeElement.id==="registration-note"&&!r.confirmation&&!r.command.busy')),language=code)
            badge=js('const el=document.querySelector(".workspace-tag .sample-tag");return {text:el.textContent,key:el.dataset.i18n,expected:EfantasLocale.t("device_view.read_only")}')
            check('read-only sidebar badge follows current language',badge['text']==badge['expected'] and (code!='en' or badge['text']=='Read only'),language=code,observation=badge)
            refresh=js('const el=document.querySelector("#preview-settings>span:last-child");return {text:el.textContent,key:el.dataset.i18n,expected:EfantasLocale.t("device_legacy.refresh_server")}')
            check('server refresh button is not relabeled as app settings',refresh['text']==refresh['expected'] and (code!='en' or refresh['text']=='Refresh server'),language=code,observation=refresh)
            version=js('const el=document.querySelector(".sidebar-foot>span");return {text:el.textContent,key:el.dataset.i18n,expected:EfantasLocale.t("device_view.version_settings")}')
            check('sidebar version hint keeps its current catalog key',version['text']==version['expected'] and (code!='en' or not any(_KO['text_008']<=c<=_KO['text_009'] for c in version['text'])),language=code,observation=version)
            check('locale sends no mutation',mutations()==post_before,language=code)
        window.view.grab().save(str(out/'models-en.png'))
        stage='task state and raw messages';route('tasks')
        js(('if(!document.getElementById("task-details").open)document.querySelector("[data-action=task-toggle-details]").click();document.getElementById("task-query").value=' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ';document.getElementById("task-query").dispatchEvent(new Event("input",{bubbles:true}));return true'))
        before=state()
        check('task details explicitly opened',js('return document.getElementById("task-details").open'))
        for code in ('ko','en'):
            language(code)
            check('task filter and open details survive locale',state()==before and js('return document.getElementById("task-details").open'),language=code,before=before,after=state(),open=js('return document.getElementById("task-details").open'))
            check('task server title and failure remain raw and escaped',js('const m=document.querySelector("#main");return m.textContent.includes('+json.dumps(RAW_TASK)+')&&m.textContent.includes('+json.dumps(RAW_ERROR)+')&&!m.querySelector("task,failure")'),language=code)
        stage='configuration identifiers';route('configuration')
        js('if(!document.getElementById("config-identifiers").open)document.querySelector("[data-action=config-details]").click();return true');before=state()
        for code in ('ko','en'):
            language(code);check('configuration detail stays open and selected after locale',state()==before and js('return document.getElementById("config-identifiers").open'),language=code)
            check('raw model and layer identifiers are retained',js('const m=document.querySelector("#main");return m.textContent.includes('+json.dumps(RAW_LAYER)+')&&!m.querySelector("detector")'),language=code)
        stage='chain baseline and draft retention';route('chain','researcher')
        js('document.querySelector("#main [data-role-step=diff]").click();return true')
        wait(lambda:js('return !!document.querySelector("[data-role-pin]")&&!document.querySelector("[data-role-pin]").disabled'))
        js('document.querySelector("[data-role-pin]").click();document.querySelector("[data-layer-view=list]").click();return true');before=state()
        for code in ('ko','en'):
            language(code);check('baseline, chain view and selection survive locale',state()==before,language=code)
            check('legacy chain detail labels use current catalog',js('return document.querySelector("[data-key=chain-summary] h2").textContent===EfantasLocale.t("device_models.saved_configuration")'),language=code)
        window.view.grab().save(str(out/'chain-en.png'))
        stage='operations disclosure state';route('operations')
        js('if(!document.getElementById("operation-policy-details").open)document.querySelector("#operation-policy-details summary").click();return true');QTest.qWait(80)
        check('operation detail initially opened',js('return document.getElementById("operation-policy-details").open'))
        for code in ('ko','en'):
            language(code);check('operation detail stays open on locale',js('return document.getElementById("operation-policy-details").open'),language=code)
            check('policy metadata remains raw in English',js(('return document.querySelector("#main").textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')&&!document.querySelector("#main size")')),language=code)
        stage='raw request and event';route('search')
        check('search request and server status remain raw',js('const m=document.querySelector("#main");return m.textContent.includes('+json.dumps(RAW_REQUEST)+')&&m.textContent.includes('+json.dumps(RAW_ERROR)+')&&!m.querySelector("request,failure")'))
        route('results')
        js('document.querySelector('+json.dumps('[data-action=select][data-id="1301"]')+').click();return true')
        check('result title, note, attribute and request remain raw',js('const m=document.querySelector("#main");return ['+','.join(json.dumps(v) for v in (RAW_TASK,RAW_NOTE,RAW_REQUEST,_KO['text_005'],_KO['text_006']))+'].every(v=>m.textContent.includes(v))&&!m.querySelector("task,scene,request")'))
        window.view.grab().save(str(out/'results-en.png'))
        stage='missing camera result search across locales';language('ko')
        js(('const q=document.getElementById("result-query");q.value=' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ';q.dispatchEvent(new Event("input",{bubbles:true}));return true'))
        selection=lambda:js('const q=document.getElementById("result-query"),row=document.querySelector(".result-row[aria-pressed=true]"),detail=document.querySelector(".result-detail");return {query:q?.value,selected:row?.dataset.id,title:detail?.querySelector(".detail-content h2")?.textContent,count:document.querySelectorAll(".result-row").length}')
        baseline=selection();before_posts=mutations()
        check('missing camera fallback query selects the synthetic event',baseline=={'query':_KO['text_012'],'selected':'1302','title':'Camera-missing fixture event','count':1},selection=baseline)
        for code in ('ko','en','ko','en'):
            language(code);current=selection()
            check('missing camera search and selected event survive locale',current==baseline,language=code,selection=current)
            check('missing camera regression sends no mutation',mutations()==before_posts,language=code)
        window.view.grab().save(str(out/'results-missing-camera-en.png'))
        stage='navigation return';route('models');check('returning to models retains prior filter and selection',js('const s=EfantasDesktop.models.snapshot();return s.query==="fixture:"&&s.task==="object-detection"&&s.selected==="fixture:alternate-model"'))
        window.resize(850,740);QTest.qWait(120)
        check('narrow legacy page fits main viewport',js('const m=document.querySelector("#main");return m.scrollWidth<=m.clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1'))
        check('no backend write in complete journey',mutations()==0)
        check('renderer has no JavaScript errors',not window.page.console_errors)
        check('renderer makes no external requests',not window.interceptor.blocked)
    except BaseException as error:
        checks.append({'name':'harness','ok':False,'stage':stage,'error':str(error)})
        window.view.grab().save(str(out/'failure.png'))
        try:(out/'failure-state.json').write_text(json.dumps(js('return {route:location.hash,main:document.querySelector("#main")?.innerText,models:EfantasDesktop.models.snapshot().status,tasks:EfantasDesktop.tasks.snapshot().status,operations:EfantasDesktop.operations.snapshot(),errors:window.errors}'),ensure_ascii=False,indent=2),encoding='utf-8')
        except Exception:pass
    finally:
        window.exit_approved=True;window.close();app.processEvents();fixture.close()
        for key,previous in environment.items():
            if previous is None:os.environ.pop(key,None)
            else:os.environ[key]=previous
    report={'passed':all(row['ok'] for row in checks),'checks':checks,'requests':deepcopy(fixture.requests),'console_errors':window.page.console_errors,'blocked_requests':window.interceptor.blocked,'scope':'Real offscreen Qt; synthetic read-only HTTP only; no camera, model, provider, existing service, credentials, or personal profile.'}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'out':str(out),'failures':[row for row in checks if not row['ok']]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
