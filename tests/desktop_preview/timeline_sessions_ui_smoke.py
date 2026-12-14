"""Real Qt renderer regression with synthetic native state signals.

Only the existing synthetic loopback fixture is contacted at startup. New writes
are intercepted at the JavaScript QWebChannel proxy and recorded, so this test
never starts a camera, sends a prompt, downloads a model or enables identity.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'timeline_sessions_ui_smoke.json').read_text(encoding='utf-8'))


from qt_test_isolation import korean_profile
import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import PhotoFixture, ROOT
from qt_test_isolation import isolate_qt_paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-timeline-session-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'isolated-host')
    app = QApplication([])
    image = QImage(640, 360, QImage.Format.Format_RGB32)
    image.fill(QColor('#243d50'))
    jpeg = out / 'synthetic.jpg'
    assert image.save(str(jpeg), 'JPEG')
    fixture = PhotoFixture(jpeg.read_bytes()).start()
    responses = fixture.responses
    response = lambda key: deepcopy(responses[key]['body']['data'])
    spec = importlib.util.spec_from_file_location('timeline_session_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.show()
    checks = []

    def wait(predicate, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Qt UI condition did not become ready')

    def js(source):
        values = []
        wrapped = 'JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())'
        window.page.runJavaScript(wrapped, values.append)
        wait(lambda: bool(values), 5)
        value = json.loads(values[0]) if values[0] else {}
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, ok):
        checks.append({'name': name, 'ok': bool(ok)})
        if not ok:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing or disabled control: "+' + json.dumps(selector) + ');if(typeof e.click==="function")e.click();else e.dispatchEvent(new MouseEvent("click",{bubbles:true}));return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def navigate(route, view):
        js('location.hash='+json.dumps(route)+';return true')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView==='+json.dumps(view)))

    def action(name):
        click('[data-photo-action="' + name + '"]')

    def choose(field, value):
        js('const e=[...document.querySelectorAll("[data-photo-action=session-choice]")].find(e=>{const p=JSON.parse(e.dataset.value);return p.name===' + json.dumps(field) + '&&p.value===' + json.dumps(value) + '});if(!e||e.disabled)throw Error("missing choice");if(typeof e.click==="function")e.click();else e.dispatchEvent(new MouseEvent("click",{bubbles:true}));return true')

    def signals(state):
        window.photo_tasks.stateChanged.emit(json.dumps(state, ensure_ascii=False))
        wait(lambda: js('return EfantasDesktop.photoTasks.snapshot().state.server_instance_id===' + json.dumps(state['server_instance_id'])))
        QTest.qWait(70)

    def calls():
        return js('return window.syntheticCalls')

    base = response('runs.video_appearances_color')
    run = base['run']
    video = response('inputs.register_video_shepherd')['input']
    task = response('tasks.interpret_video_appearances')['task']
    plan = response('plans.video_appearances_color')['plan']
    capabilities = fixture.data('capabilities')
    capabilities['interpretation'] = fixture.interpretation_capability
    capabilities.update(inputs={'kinds': ['image', 'video', 'camera', 'screen'], 'extensions': ['.jpg'], 'video': {'extensions': ['.mp4', '.webm'], 'upload_max_bytes': 536870912}},
                        actions={'count': {'scopes': ['frame', 'unique_tracks', 'appearances'], 'condition_kinds': ['attribute', 'text']}, 'find': {'condition_kinds': ['attribute', 'text']}, 'track': {'inputs': ['video']}},
                        capture={'how': 'synthetic'}, sessions={'kinds': ['screen', 'camera'], 'screen_modes': ['full', 'window', 'region']}, quick_answer={'how': 'synthetic'})
    state = {'connection': 'ready', 'supported': True, 'can_write': True, 'busy': False, 'phase': 'result',
             'input': video, 'task': task, 'plan': plan, 'run': run, 'runs': [run],
             'task_confirmed': True, 'plan_confirmed': True, 'events': [], 'images': {},
             'timeline': response('runs.video_timeline')['timeline'], 'evidence': response('runs.video_appearances_evidence')['evidence'],
             'capabilities': capabilities, 'server_instance_id': run['server_instance_id'], 'evidence_total': 130, 'evidence_next_cursor': '100'}
    # Input and task IDs in the recorded operational examples stay intact here;
    # no files from those inputs are accessed, and the fixture supplies no model.
    video['input_id'] = run['input_ids'][0]
    state['timeline']['processed'] = {'samples': 40, 'frames_read': 240, 'first_pts_s': 0, 'last_pts_s': 7.8, 'target_fps': 5, 'effective_fps': 4.9, 'complete': False, 'stopped': 'max_samples'}
    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return !!document.querySelector("#photo-tasks-view")'))
        QTest.qWait(300)
        window.photo_tasks.close()
        window.task_extensions.close()
        # The same QWebChannel object remains connected to the native signal.
        # Intercept writes/read actions before emitting ready synthetic state.
        js('window.syntheticCalls=[];for(const method of ["loadMoreEvidence","refreshTimeline","loadEvidence","captureInput","useCapturedSource","setTaskOptions","chooseReference","refreshSessionSources","refreshSessions","selectSession","startSession","stopSession","refreshSession","loadSessionPreview","captureSession","selectSessionInput","quoteQuickAnswer","startQuickAnswer","refreshQuickAnswer","listQuickAnswers","recoverQuickAnswerCommand"]){EfantasPlatform.photoTasks[method]=(...args)=>window.syntheticCalls.push([method,...args]);}return true')
        signals(state)
        navigate('analysis-results', 'results')
        check('results route shows bound results separately from model setup', js('return !!document.querySelector("#photo-result")&&!document.querySelector("#task-model-library")'))
        check('bound timeline and processed partial range are visible', js(('const t=document.querySelector("#photo-result").textContent;return !!document.querySelector(".pt-time-axis")&&t.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ')')))
        check('rendering timeline loads no JPEG and starts no write', calls() == [])
        evidence = state['evidence'][0]['evidence_id']
        action('evidence-more')
        click('[data-photo-action="load-evidence"][data-value="' + evidence + '"]')
        check('evidence metadata and bound frame are separate explicit actions', calls()[-2:] == [['loadMoreEvidence'], ['loadEvidence', evidence]])
        progress = {'seq': 15, 'type': 'progress', 'node_id': 'trk', 'input_id': video['input_id'], 'session_id': run['run_id'], 'done': 40, 'total': None, 'unit': 'samples', 'pts_s': 7.8, 'effective_fps': 5, 'frames_read': 240, 'tracks': 3}
        navigate('activity', 'activity')
        state['events'] = [progress]
        state['run'] = {**run, 'state': 'running'}
        signals(state)
        check('unknown total renders indeterminate measured progress', js(('const p=document.querySelector("#photo-video-progress");return !!p&&!p.hasAttribute("value")&&document.querySelector(".pt-video-progress").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
        state['events'] = [progress, {**progress, 'seq': 16, 'total': 100, 'done': 50}]
        signals(state)
        check('larger seq actual count becomes determinate progress', js('const p=document.querySelector("#photo-video-progress");return Number(p.value)===50&&Number(p.max)===100'))
        state['run'] = run
        state['session_sources'] = response('sessions.sources')
        state['session_sources']['camera'] = {'available': True, 'devices': [{'device': 0, 'path': '/dev/video0', 'name': 'Synthetic USB camera'}]}
        state['session'] = None
        state['reference_input'] = {'input_id': 'private_reference', 'kind': 'image', 'name': 'DO_NOT_SEND_REFERENCE.jpg', 'probe': {'width': 640, 'height': 360}}
        state['task_options'] = {'identity': 'private_person_id'}
        signals(state)
        js('document.querySelector("[data-photo-disclosure=server-capture-advanced]").open=true;return true')
        check('screen session requires capture consent with visible actionable guidance', js('return document.querySelector("[data-photo-action=session-start]").getAttribute("aria-disabled")==="true"'))
        calls_before=len(calls())
        action('session-start')
        check('blocked capture start sends no native request', len(calls()) == calls_before)
        click('#photo-capture-consent')
        action('session-start')
        check('full-screen start sends only selected server source with consent', json.loads(calls()[-1][1]) == {'kind': 'screen', 'source': {'mode': 'full', 'monitor': 'all'}, 'fps': 5, 'buffer_s': 15, 'consent': {'capture': True}})
        choose('screenMode', 'window')
        choose('sessionWindow', state['session_sources']['screen']['windows'][0]['window_id'])
        check('changing screen source invalidates old consent', js('return !document.querySelector("#photo-capture-consent").checked&&document.querySelector("[data-photo-action=session-start]").getAttribute("aria-disabled")==="true"'))
        click('#photo-capture-consent')
        action('session-start')
        check('window start pins advertised server window ID', json.loads(calls()[-1][1])['source'] == {'mode': 'window', 'window_id': state['session_sources']['screen']['windows'][0]['window_id']})
        choose('screenMode', 'region')
        for key, value in {'regionX': '20', 'regionY': '30', 'regionW': '320', 'regionH': '180'}.items():
            fill('#photo-' + key, value)
        click('#photo-capture-consent')
        action('session-start')
        check('region coordinates belong to server monitor space', json.loads(calls()[-1][1])['source'] == {'mode': 'region', 'rect': [20, 30, 320, 180]})
        choose('sessionKind', 'camera')
        choose('sessionDevice', '0')
        click('#photo-capture-consent')
        action('session-start')
        check('camera start uses only advertised device', json.loads(calls()[-1][1])['source'] == {'device': 0})
        state['session'] = response('sessions.start_camera')['session']
        signals(state)
        check('live session has visible received-input status and stop control', js(('const t=document.querySelector(".pt-session-live").textContent;return t.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')&&!document.querySelector("[data-photo-action=session-stop]").disabled')))
        action('session-capture')
        action('session-reference')
        action('session-stop')
        check('capture reference and stop never start inference', calls()[-3:] == [['captureSession', '{"seconds_ago":0}'], ['captureSession', '{"seconds_ago":0,"reference":true}'], ['stopSession']])
        state['session'] = {**state['session'], 'state': 'stalled'}
        state['session_preview'] = 'data:image/jpeg;base64,YWJj'
        signals(state)
        check('stalled session does not display old preview as current', js(('return document.querySelector(".pt-session-live").textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')&&!document.querySelector(".pt-session-preview img")')))
        q = response('quick_answers.quote')
        state.update(input={**video, 'input_id': q['input_id']}, quick_quote=q, session=None, task=None, plan=None, run=None, timeline=None)
        state['server_instance_id'] = q['server_instance_id']
        signals(state)
        navigate('analysis-results', 'results')
        js('document.querySelector("[data-photo-disclosure=result-quick-answer]").open=true;return true')
        fill('#photo-quick-text', q['text'])
        check('quick question displays quote and remains blocked before consent', js(('const t=document.querySelector(".pt-quick-quote").textContent;return t.includes("0.00331")&&t.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')&&document.querySelector("[data-photo-action=quick-start]").getAttribute("aria-disabled")==="true"')))
        click('#photo-quick-consent')
        action('quick-start')
        check('quick external request pins quote with explicit send consent', json.loads(calls()[-1][1]) == {'consent': {'external_send': True}, 'expected_quote_id': q['quote_id']})
        state['quick_answer'] = response('quick_answers.succeeded')['quick_answer']
        signals(state)
        check('external answer stays clearly separate from grounded analysis', js(('const t=document.querySelector(".pt-quick-result").textContent;return t.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')&&!t.includes("—")')))
        wait(lambda: js('return !!document.querySelector("#assistant-context")?.textContent'), 6)
        QTest.qWait(2100)
        context = js('return document.querySelector("#assistant-context").textContent')
        check('assistant excludes reference filename identity ID and server window titles', all(text not in context for text in ('DO_NOT_SEND_REFERENCE', 'private_person_id', state['session_sources']['screen']['windows'][0]['title'], 'session_sources', 'reference_input')))
        # Inspect the policy refusal in the real renderer. Native dialog slots
        # are intercepted, so these clicks cannot activate operational identity.
        refused = response('plans.identity_collected_realtime_disabled')
        state.update(task=response('tasks.identity_video')['task'], plan=refused['plan'], readiness=refused['readiness'],
                     task_confirmed=True, plan_confirmed=False, run=None, quick_answer=None, quick_quote=None)
        state['input'] = {'input_id':state['input']['input_id'], 'kind':'camera', 'name':'Synthetic camera session'}
        js('window.syntheticExtensionCalls=[];for(const method of ["openIdentitySettings","openReferences"]){EfantasPlatform.taskExtensions[method]=()=>window.syntheticExtensionCalls.push(method);}return true')
        signals(state)
        navigate('photo-tasks', 'compose')
        js('const e=document.querySelector("[data-photo-action=compose-step][data-value=plan]");e.click();return true')
        check('camera session is labeled as live input rather than a photo', js(('const t=document.querySelector(".pt-input").textContent;return t.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')&&!t.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')')))
        check('global controls identify a camera task as video analysis', js(('const t=document.querySelector(".lifecycle-status").textContent;return t.includes(' + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + ')&&!t.includes(' + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + ')')))
        check('collected realtime policy shows exact reason and two actionable choices', js(('const t=document.querySelector("#photo-plan").textContent,b=document.querySelector("[data-photo-action=start-run]");return t.includes("policy_identity_collected_realtime_disabled")&&t.includes(' + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + ')&&(!b||b.getAttribute("aria-disabled")==="true")')))
        window.resize(1440, 900)
        js('document.querySelector("#photo-plan").scrollIntoView({block:"start"});return true')
        QTest.qWait(100)
        window.view.grab().save(str(out / 'collected-reference-policy.png'))
        action('identity-settings')
        action('identity-references')
        check('policy buttons open native setup or references without enabling identity', js('return JSON.stringify(window.syntheticExtensionCalls)===JSON.stringify(["openIdentitySettings","openReferences"])'))
        state['plan'] = response('plans.identity_live_collected')['plan']
        state['readiness'] = state['plan']['readiness']
        state['plan_facts'] = {'plan_id':state['plan']['plan_id'], 'plan_revision':state['plan']['plan_revision'],
                               'excluded_references':3, 'excluded_by':'collected_realtime_enabled'}
        signals(state)
        check('excluded collected references use bound facts and exact policy reason', js(('const e=document.querySelector(".pt-collected-exclusion");return !!e&&e.textContent.includes(' + _ko_json.dumps(_KO['text_017'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + ')')))
        js('document.querySelector(".pt-collected-exclusion").scrollIntoView({block:"center"});return true')
        QTest.qWait(100)
        window.view.grab().save(str(out / 'excluded-reference-quality.png'))
        extension_state = {'server_instance_id':state['server_instance_id'], 'can_write':True, 'can_admin':True, 'busy':False,
                           'identity':{'enabled':True, 'realtime_enabled':True, 'collect_enabled':True, 'collected_realtime_enabled':False, 'persons':[]},
                           'sources':[{'source':'hf', 'name':'Hugging Face', 'search':True}], 'concept':'pothole', 'detectors':[],
                           'candidates':[{'card_id':'hf:synthetic/pothole', 'source':'hf', 'title':'Synthetic card', 'runnable':True,
                                          'license':'apache-2.0', 'commercial_use':'allowed', 'label_map_suggestion':{'LABEL_0':'pothole'}}]}
        js('EfantasTaskExtensions.accept('+json.dumps(extension_state,ensure_ascii=False)+');return true')
        navigate('identity', 'identity')
        check('all five policy settings are visible and collected realtime stays off', js(('const e=document.querySelector(".te-identity-status");return e.querySelectorAll("dt").length===5&&[...e.querySelectorAll("div")].some(n=>n.textContent.includes(' + _ko_json.dumps(_KO['text_019'], ensure_ascii=False) + ')&&n.textContent.includes(' + _ko_json.dumps(_KO['text_020'], ensure_ascii=False) + '))')))
        navigate('task-models', 'models')
        js('document.querySelector("#task-model-library").open=true;document.querySelector("[data-extension-disclosure]").open=true;return true')
        fill('[data-extension-map]', '{"LABEL_0":"pothole"}')
        js('const e=document.querySelector("[data-extension-map]");e.focus();e.setSelectionRange(3,7);return true')
        click('[data-extension-consent]')
        extension_state['message'] = _KO['text_021']
        js('EfantasTaskExtensions.accept('+json.dumps(extension_state,ensure_ascii=False)+');return true')
        check('extension refresh keeps expanded model labels, typing focus and unchanged candidate consent', js('const e=document.querySelector("[data-extension-map]");return document.querySelector("#task-model-library").open&&document.querySelector("[data-extension-disclosure]").open&&document.activeElement===e&&e.selectionStart===3&&e.selectionEnd===7&&document.querySelector("[data-extension-consent]").checked'))
        state['message'] = _KO['text_022']
        signals(state)
        check('common task refresh also keeps extension disclosures and label edit focus', js('const e=document.querySelector("[data-extension-map]");return document.querySelector("#task-model-library").open&&document.querySelector("[data-extension-disclosure]").open&&document.activeElement===e&&e.value===\'{"LABEL_0":"pothole"}\''))
        window.resize(850, 720)
        QTest.qWait(150)
        check('extended common analysis fits narrow desktop width', js('const m=document.querySelector("#main"),v=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&v.scrollWidth<=v.clientWidth+1'))
        window.view.grab().save(str(out / 'narrow-controls.png'))
        check('no JavaScript errors or browser remote requests', not window.page.console_errors and not window.interceptor.blocked)
        check('new controls created no actual backend POSTs', not any(item['method'] == 'POST' for item in fixture.requests))
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error), 'renderer_state': js('const s=EfantasDesktop.photoTasks.snapshot().state;return {run:s.run?.run_id,input:s.input?.input_id,server:s.server_instance_id}')} )
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
    result = {'passed': all(check['ok'] for check in checks), 'checks': checks,
              'fixture': 'synthetic native state signals in real Qt; proxy calls recorded, no capture/inference/external API', 'output': str(out)}
    (out / 'timeline-sessions-ui.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': result['passed'], 'checks': len(checks), 'output': str(out), 'failures': [c for c in checks if not c['ok']]}, ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
