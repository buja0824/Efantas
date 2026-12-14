"""Full Qt assistant/common-photo smoke with isolated synthetic HTTP fixtures.

No API credentials, model, GPU inference, user settings, MCP process or device is
used. The provider key is deliberately fake and every HTTP server is loopback.
Run with the app's complete PySide6 environment, for example:
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
    timeout 150 python tests/desktop_preview/assistant_common_tasks_ui_smoke.py \
      --out /tmp/assistant-common-tasks-ui
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'assistant_common_tasks_ui_smoke.json').read_text(encoding='utf-8'))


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
from test_assistant import ProviderServer, answer, calls


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-common-assistant-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(320, 320, QImage.Format.Format_RGB32)
    image.fill(QColor('#112233'))
    image_file = out / 'fixture-card.jpg'
    assert image.save(str(image_file), 'JPEG')
    fixture = PhotoFixture(image_file.read_bytes()).start()
    # Seed an existing terminal record entirely inside the synthetic fixture.
    # The real desktop restores it through GET, as it restores an external MCP run.
    def seed_post(path, body):
        status, _ = fixture.dispatch('POST', path, {}, json.dumps(body).encode())
        assert status in (200, 201, 202)
    seed_post('/api/v1/inputs', {'path': '/synthetic-only/fixture-card.jpg'})
    seed_post('/api/v1/tasks', {'text': _KO['text_001'],
                              'input_id': fixture.input_id, 'llm': 'auto'})
    seed_post('/api/v1/plans', {'task_id': fixture.task_id})
    seed_post('/api/v1/runs', {'plan_id': fixture.plan_id,
                             'expected_plan_revision': fixture.plan['plan']['plan_revision'],
                             'expected_server_instance_id': fixture.server_id,
                             'command_id': 'fixture-seed-command'})
    fixture.dispatch('GET', '/api/v1/runs/' + fixture.run_id, {}, b'')
    fixture.dispatch('GET', '/api/v1/runs/' + fixture.run_id, {}, b'')
    fixture.run['node_states'] = [{'node_id': n['node_id'], 'state': 'succeeded'}
                                  for n in fixture.plan['plan']['nodes']]
    seeded_posts = sum(r['method'] != 'GET' for r in fixture.requests)
    llm = ProviderServer()
    spec = importlib.util.spec_from_file_location('assistant_common_ui_host',
                                                  ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    client = window.assistant_client
    client.protocol.PROVIDERS = {k: (v[0], llm.origin + '/' + k)
                                 for k, v in client.protocol.PROVIDERS.items()}
    fake_key = 'not-a-real-key'
    client.configure('openai', 'fixture-common-model', fake_key)
    published = []
    client.stateChanged.connect(published.append)
    window.show()
    checks = []
    gates = []
    secrets = ['/private/common-photo.jpg', 'rtsp://private-camera.invalid/live',
               'https://private-model.invalid/weights', 'private-model-engine.bin',
               'private-error-raw-only', 'private-result-raw-only', fake_key]

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(40)
        raise AssertionError('UI condition did not become ready')

    def js(source):
        values = []
        wrapped = ('JSON.stringify((()=>{try{return {value:(()=>{' + source
                   + '})()}}catch(e){return {error:e.message}}})())')
        window.page.runJavaScript(wrapped, values.append)
        wait(lambda: bool(values), seconds=5)
        result = json.loads(values[0]) if values[0] else {}
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value, **details):
        checks.append({'name': name, 'ok': bool(value), **details})
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector)
           + ');if(!e)throw Error("missing control");if(e.disabled)throw Error("disabled control");'
             'e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector)
           + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value)
           + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def state():
        return json.loads(window.photo_tasks.getState())

    def writes():
        return [r for r in fixture.requests if r['method'] != 'GET']

    def preview():
        # A role/page switch does not publish assistant state; allow its normal
        # two-second visible-context refresh before checking the consent preview.
        return js('return JSON.parse(document.querySelector("#assistant-context").textContent)')

    def send(tool_calls, message=_KO['text_002'], *, delay=0):
        client.newConversation()
        llm.add(calls('openai', tool_calls), delay=delay)
        llm.add(answer('openai', _KO['text_003']))
        before = len(llm.requests)
        fill('#assistant-input', message)
        click('#assistant-send')
        wait(lambda: not client.busy and len(llm.requests) == before + 2)
        continuation = llm.requests[-1][2]['input']
        results = [json.loads(i['output']) for i in continuation
                   if i.get('type') == 'function_call_output']
        assert len(results) == len(tool_calls)
        return results

    def propose(page, request=''):
        send([('propose_app_action', {'page': page, 'request': request,
                                     'reason': _KO['text_004']})])
        wait(lambda: js('return !!document.querySelector(".assistant-message.proposal button")'))

    def action(name):
        click('[data-photo-action="' + name + '"]')

    def confirm():
        click('#photo-confirm-task')
        action('confirm-task')
        wait(lambda: bool(state().get('plan')) and not state().get('busy'))

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&!!document.querySelector("#assistant-input")'))
        check('app startup makes no common task writes', len(writes()) == seeded_posts)
        click('[data-route="photo-tasks"]')
        wait(lambda: bool(state().get('runs')) and state().get('connection') == 'ready')
        # Saved runs are listed on the results page. Choose the run there, then go back to the analysis page.
        saved_run = '[data-photo-action="select-run"][data-value="' + fixture.run_id + '"]'
        click('[data-route="analysis-results"]')
        wait(lambda: js('return !!document.querySelector(' + json.dumps(saved_run) + ')'))
        click(saved_run)
        wait(lambda: bool(state().get('task')) and bool(state().get('plan'))
             and bool(state().get('input')) and bool(state().get('images')))
        check('external common run restores through reads without another execution',
              state()['run']['run_id'] == fixture.run_id and len(writes()) == seeded_posts)
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView==="compose"'))
        # Poison fields that are useful locally but must never be added to the
        # assistant's allowlisted summary. These are only in the isolated profile.
        photo = window.photo_tasks
        photo.poll.stop()
        photo.state['input'].update(path=secrets[0], uri=secrets[1], key=fake_key)
        photo.state['plan']['nodes'][1]['model'].update(engine_path=secrets[3], url=secrets[2])
        photo.state['run']['result']['raw'] = secrets[5]
        photo.state['error'] = {'code': 'fixture_error', 'message': _KO['text_005'],
                                'raw': secrets[4], 'key': fake_key, 'url': secrets[2]}
        photo._emit()
        expected_nodes = {n['node_id'] for n in state()['plan']['nodes']}
        summaries = []
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            results = send([('read_app_context', {}), ('read_common_task', {})])
            app_context, common = results
            summaries.append(common)
            check(role + ' sends the common page and selected IDs',
                  app_context['page'] == 'photo-tasks'
                  and app_context['common_task'] == common
                  and common['input']['input_id'] == fixture.input_id
                  and common['task']['task_id'] == fixture.task_id
                  and common['plan']['plan_id'] == fixture.plan_id
                  and common['run']['run_id'] == fixture.run_id)
            check(role + ' preserves zero count and observed node states',
                  common['run']['state'] == 'succeeded'
                  and common['run']['result']['count'] == 0
                  and {n['node_id'] for n in common['plan']['nodes']} == expected_nodes
                  and all(n['state'] == 'succeeded' for n in common['run']['node_states']))
            check(role + ' consent preview equals the common tool result',
                  preview()['common_task'] == common)
        check('all four interfaces share one common task summary', all(s == summaries[0] for s in summaries))
        provider_json = json.dumps([r[2] for r in llm.requests], ensure_ascii=False)
        check('common task context excludes paths URLs key images raw results and raw errors',
              not any(secret in provider_json for secret in secrets)
              and 'data:image/' not in provider_json and '/api/v1/evidence/' not in provider_json)
        check('summary reads do not issue backend commands', len(writes()) == seeded_posts)

        # Freeze the selected result at send time. A later observation must not
        # silently change the evidence seen by a tool in that same conversation.
        client.newConversation()
        llm.add(calls('openai', [('read_common_task', {})]), delay=.2)
        llm.add(answer('openai', _KO['text_006']))
        prior_requests = len(llm.requests)
        fill('#assistant-input', _KO['text_007'])
        click('#assistant-send')
        wait(lambda: client.busy and len(llm.requests) == prior_requests + 1)
        original_result = deepcopy(photo.state['run']['result'])
        count_item = next(i for i in photo.state['run']['result']['data']['items'] if i['kind'] == 'count')
        count_item['value'] = 9
        photo._emit()
        wait(lambda: not client.busy and len(llm.requests) == prior_requests + 2)
        frozen = next(json.loads(i['output']) for i in llm.requests[-1][2]['input']
                      if i.get('type') == 'function_call_output')
        check('read_common_task uses the send-time snapshot despite a newer observation', frozen['run']['result']['count'] == 0)
        photo.state['run']['result'] = original_result
        photo.state['error'] = None
        photo._emit()

        propose('task-documents')
        check('work document proposal waits for the user click', js('return location.hash==="#photo-tasks"'))
        click('.assistant-message.proposal button')
        wait(lambda: js('return location.hash==="#task-documents"&&!!document.querySelector("#task-documents-view")'))
        check('assistant can open the local common document viewer',
              js(('return document.querySelector("#assistant-messages").textContent.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')'))
              and len(writes()) == seeded_posts)

        # Explicitly prepare an approval, then verify that drafting a different
        # request removes that approval without creating another task or plan.
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return !!document.querySelector("#photo-confirm-task")'))
        confirm()
        check('explicit confirmation alone prepares a plan without starting another run',
              state()['task_confirmed'] is True and photo._approval is not None
              and fixture.post_count('/api/v1/runs') == 1)
        click('[data-route="task-documents"]')
        wait(lambda: js('return location.hash==="#task-documents"'))
        original_input = state()['input']['input_id']
        original_task = state()['task']['task_id']
        before_writes = len(writes())
        request = _KO['text_009']
        propose('photo-tasks', request)
        check('photo draft proposal neither navigates nor edits before a click',
              js('return location.hash==="#task-documents"')
              and state()['task_confirmed'] is True
              and js('return EfantasDesktop.photoTasks.snapshot().draft.requestText') != request
              and len(writes()) == before_writes)
        click('.assistant-message.proposal button')
        wait(lambda: js('return location.hash==="#photo-tasks"&&document.querySelector("#photo-request-text")?.value===' + json.dumps(request)))
        check('accepted proposal fills only the request and keeps the selected input',
              state()['input']['input_id'] == original_input
              and state()['task']['task_id'] == original_task
              and len(writes()) == before_writes)
        # Guarded actions stay focusable so the app can explain what is missing; they are marked aria-disabled.
        gate = js('const s=EfantasDesktop.photoTasks.snapshot(),b=document.querySelector("[data-photo-action=start-run]");'
                  'return {changed:s.draft.changed,confirmed:s.draft.confirmed,button:!!b,'
                  'blocked:!!b&&(b.disabled||b.getAttribute("aria-disabled")==="true")}')
        check('new assistant draft requires fresh UI confirmation before an old plan can start',
              gate['changed'] and not gate['confirmed'] and gate['blocked'], gate=gate)
        check('photo draft acknowledgment describes the remaining explicit user step',
              js(('return document.querySelector("#assistant-messages").textContent.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ')')))
        js('EfantasDesktop.photoTasks.action("start-run");return true')
        check('the app action guard also rejects the stale approval without a run POST',
              len(writes()) == before_writes)

        # A user explicitly submits, confirms, and starts this synthetic run.
        action('submit-text')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        confirm()
        fixture.finished = False
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') in ('queued', 'running'))
        before_writes = len(writes())
        before_draft = js('return EfantasDesktop.photoTasks.snapshot().draft.requestText')
        active_run = state()['run']['run_id']
        propose('photo-tasks', _KO['text_011'])
        click('.assistant-message.proposal button')
        wait(lambda: js(('return document.querySelector("#assistant-messages").textContent.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')')))
        check('photo proposal is blocked while a selected run is active',
              state()['run']['run_id'] == active_run
              and js('return EfantasDesktop.photoTasks.snapshot().draft.requestText') == before_draft
              and len(writes()) == before_writes)

        fixture.finished = True
        photo.refresh()
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded')
        started, release = fixture.hold_next_task_reply()
        gates.append(release)
        fill('#photo-request-text', _KO['text_013'])
        action('submit-text')
        wait(lambda: started.is_set() and state().get('busy'))
        before_writes = len(writes())
        before_draft = js('return EfantasDesktop.photoTasks.snapshot().draft.requestText')
        propose('photo-tasks', _KO['text_014'])
        click('.assistant-message.proposal button')
        wait(lambda: js(('return document.querySelector("#assistant-messages").textContent.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')')))
        check('photo proposal is blocked while a task reply is pending',
              state()['busy'] is True
              and js('return EfantasDesktop.photoTasks.snapshot().draft.requestText') == before_draft
              and len(writes()) == before_writes)
        release.set()
        wait(lambda: not state().get('busy'))

        client.disconnectProvider()
        check('fake key never enters rendered or published assistant state',
              fake_key not in '\n'.join(published)
              and not js('return document.body.textContent.includes(' + json.dumps(fake_key) + ')'))
        check('no native assistant tools send model configuration cancel or deployment commands',
              all(r['path'] in ('/api/v1/inputs', '/api/v1/tasks', '/api/v1/plans', '/api/v1/runs')
                  for r in writes()))
        check('every new execution came from the one explicit UI start', fixture.post_count('/api/v1/runs') == 2)
        check('common run cancellation never occurs implicitly', not any(r['path'].endswith('/cancel') for r in writes()))
        check('no renderer errors', not window.page.console_errors, errors=window.page.console_errors)
        check('renderer never accesses a remote address', not window.interceptor.blocked,
              blocked=window.interceptor.blocked)
        window.view.grab().save(str(out / 'assistant-common-tasks.png'))
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        for gate in gates:
            gate.set()
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
        llm.close()
    result = {'passed': bool(checks) and all(c['ok'] for c in checks), 'checks': checks,
              'fixture': 'real Qt desktop; synthetic photo and provider HTTP; no inference or paid API',
              'output': str(out)}
    (out / 'assistant-common-tasks-ui.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'requests.json').write_text(json.dumps(fixture.requests, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': result['passed'], 'checks': len(checks),
                      'failures': [c for c in checks if not c['ok']], 'output': str(out)}, ensure_ascii=False), flush=True)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
