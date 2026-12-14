"""Real Qt photo UI checks against isolated synthetic HTTP.

No runner, model, backend import, credential, live API or device is used. Images,
predictions and VLM answers are test fixtures, never accuracy measurements.
Run with the complete app PySide6 environment:
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
    timeout 180 python tests/desktop_preview/photo_collaboration_ui_smoke.py \
      --out /tmp/photo-collaboration-ui
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'photo_collaboration_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import ATTRIBUTE_VOCABULARY, PhotoFixture, ROOT


class CollaborationFixture(PhotoFixture):
    """Extend the existing HTTP fixture; only this smoke's responses change."""

    def __init__(self, jpeg):
        super().__init__(jpeg)
        self.jobs = {}
        self.job_reads = {}
        self.model_available = True
        self.case = 'open'
        self.quote_id = 'a' * 64

    def targets(self):
        conditions = {c['condition_id']: c for c in self.task['conditions']}
        detections = {i['object_ref']['object_id']: i for i in self.run['result']['data']['items']
                      if i['kind'] == 'detection'}
        return [
            {'object_id': row['object_ref']['object_id'], 'condition_id': row['condition_id'],
             'attribute': row['attribute'], 'value': conditions[row['condition_id']]['value'],
             'operator': conditions[row['condition_id']]['operator'],
             'object_ref': deepcopy(row['object_ref']),
             'frame_ref': deepcopy(detections[row['object_ref']['object_id']]['frame_ref']),
             'bbox': deepcopy(detections[row['object_ref']['object_id']]['bbox']),
             'crop_uri': '/api/v1/runs/' + self.run_id + '/objects/' + row['object_ref']['object_id'] + '/crop.jpg',
             'reason_code': row['reason_code'], 'reason': _KO['text_001']}
            for row in self.run['result']['data']['items']
            if row['kind'] == 'attribute' and row['truth'] == 'unknown'
        ]

    def options(self):
        return {
            'run_id': self.run_id, 'server_instance_id': self.server_id, 'targets': self.targets(),
            'records': [{k: job.get(k) for k in ('improvement_id', 'option_id', 'state', 'command_id', 'quote_id', 'summary')}
                        for job in self.jobs.values() if job['run_id'] == self.run_id],
            'policy': _KO['text_002'],
            'options': [
                {'option_id': 'vlm_verify', 'title': _KO['text_003'],
                 'available': True, 'sends_external': True, 'consent_required': 'external_send',
                 'what_is_sent': _KO['text_004'], 'provider_model': 'synthetic-vlm',
                 'quote_id': self.quote_id,
                 'quote': {'provider': 'synthetic', 'model': 'synthetic-vlm', 'url_host': 'synthetic.invalid', 'targets': 3},
                 'estimate': {'calls': 3, 'cost_usd': 0.016, 'seconds': 35,
                              'basis': _KO['text_005']},
                 'effect': _KO['text_006'],
                 'evidence': {'date': '2026-10-09', 'model': 'synthetic-vlm', 'label': 'beanie',
                              'yes_precision': 1.0, 'yes_recall': 0.125,
                              'no_precision': 0.56, 'unsure_rate': 0.26,
                              'samples': _KO['text_007']}},
                {'option_id': 'user_review', 'title': _KO['text_008'],
                 'available': True, 'sends_external': False,
                 'quote_id': 'b' * 64,
                 'what_is_sent': _KO['text_009'],
                 'estimate': {'calls': 0, 'cost_usd': 0, 'user_minutes': 2,
                              'basis': _KO['text_005']},
                 'collected': {'headwear_style:a knit beanie': {'yes': 19, 'no': 2}}},
            ],
        }

    def attribute_result(self, run):
        """Three different objects have one unknown and one true condition."""
        template = next(i for i in self.data('runs.succeeded')['run']['result']['data']['items']
                        if i['kind'] == 'detection')
        items = []
        for index, name in enumerate(('A', 'B', 'C')):
            ref = {'input_id': self.input_id, 'frame_index': 0, 'object_id': 'fixture-person-' + name}
            detection = deepcopy(template)
            detection.update(object_ref=ref, role_id='person', label='person',
                             bbox=[20 + index * 180, 40, 150 + index * 180, 300],
                             frame_ref={'input_id': self.input_id, 'frame_index': 0,
                                        'pts_s': 0, 'width': 640, 'height': 640})
            items.append(detection)
            observations = []
            for condition_index, condition in enumerate(self.task['conditions']):
                truth = 'unknown' if condition_index == 0 else 'true'
                row = {'kind': 'attribute', 'object_ref': deepcopy(ref),
                       'condition_id': condition['condition_id'], 'attribute': condition['attribute'],
                       'value': condition['value'], 'truth': truth, 'score': 0.9,
                       'score_kind': 'probability', 'threshold': 0.7,
                       'model_ref': {'card_id': 'fixture:clip', 'revision': 'synthetic', 'runtime': 'fixture'}}
                if truth == 'unknown':
                    row.update(reason_code='attribute_unreliable', reason=_KO['text_001'])
                items.append(row)
                observations.append({'condition_id': condition['condition_id'], 'value': truth,
                                     **{key: row[key] for key in ('reason_code', 'reason') if key in row}})
            items.append({'kind': 'predicate', 'object_ref': deepcopy(ref), 'value': 'unknown',
                          'condition_results': observations, 'reason_code': 'attribute_unreliable',
                          'reason': _KO['text_010']})
        run['quality'] = deepcopy(self.plan['plan']['quality'])
        run['node_states'] = [{'node_id': n['node_id'], 'state': 'succeeded'} for n in self.plan['plan']['nodes']]
        run['result'] = {'complete': True, 'summary': _KO['text_011'],
                         'data': {'spec_version': 'efantas.data/v0', 'run_id': self.run_id, 'items': items},
                         'evidence_ids': [self.run_id + '.e1']}

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if path.startswith('/api/v1/runs/' + self.run_id + '/objects/') and path.endswith('/crop.jpg') and method == 'GET':
            self.requests.append({'method': method, 'path': path, 'query': '', 'body': {}, 'multipart': False})
            object_id = path.split('/')[-2]
            row = next(t for t in self.targets() if t['object_id'] == object_id)
            x0, y0, x1, y1 = row['bbox']
            cropped = QImage.fromData(self.jpeg).copy(x0, y0, x1 - x0, y1 - y0)
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            assert cropped.save(buf, 'JPEG')
            return 200, bytes(buf.data())
        if path == '/api/v1/plans' and method == 'POST' and json.loads(raw).get('plan_id'):
            body = json.loads(raw)
            self.requests.append({'method': method, 'path': path, 'query': '', 'body': body, 'multipart': False})
            assert body['expected_server_instance_id'] == self.server_id
            assert body['expected_base_revision'] == self.plan['plan']['plan_revision']
            plan = self.plan['plan']
            plan['plan_revision'] += 1
            for node in plan['nodes']:
                if node['block'] in ('detect', 'detect.open'):
                    node['params']['score_min'] = body['overrides']['score_min']
                if node['block'] == 'attribute.clip':
                    node['params']['verifier'] = body['overrides']['verifier']
            self.plan['applied_overrides'] = deepcopy(body['overrides'])
            self.plan['plan_sha256'] = hashlib.sha256(json.dumps(plan, ensure_ascii=False).encode()).hexdigest()
            return 201, self.envelope(deepcopy(self.plan))
        if path == '/api/v1/runs/' + self.run_id + '/improvements' or path.startswith('/api/v1/improvements/'):
            body = json.loads(raw) if raw else {}
            self.requests.append({'method': method, 'path': path, 'query': '', 'body': body, 'multipart': False})
            if method == 'GET' and path.endswith('/improvements'):
                return 200, self.envelope(self.options())
            if method == 'POST':
                assert body['expected_server_instance_id'] == self.server_id
                if body.get('option_id') == 'vlm_verify':
                    assert body['expected_quote_id'] == self.quote_id
                if body.get('option_id') == 'vlm_verify' and body.get('consent') != {'external_send': True}:
                    return self.error('consent_required', _KO['text_012'], 400)
                old = next((job for job in self.jobs.values() if job['command_id'] == body.get('command_id')), None)
                if old:
                    return 200, self.envelope({'improvement': old, 'duplicate': True})
                ident = 'fixture-improvement-' + str(len(self.jobs) + 1)
                job = {'improvement_id': ident, 'run_id': self.run_id, 'command_id': body['command_id'],
                       'server_instance_id': self.server_id, 'quote_id': body.get('expected_quote_id'),
                       'option_id': body['option_id'], 'state': 'running' if body['option_id'] == 'vlm_verify' else 'succeeded',
                       'targets': self.targets(), 'answers': [], 'reviewed': [],
                       'summary': _KO['text_013']}
                if body['option_id'] == 'user_review':
                    job.update(saved=len(body['labels']), rejected=[],
                               collected={'headwear_style:a knit beanie': {'yes': 20, 'no': 2}})
                self.jobs[ident] = job
                self.job_reads[ident] = 0
                return 202, self.envelope({'improvement': deepcopy(job)})
            ident = path.rsplit('/', 1)[1]
            job = self.jobs[ident]
            self.job_reads[ident] += 1
            if job['option_id'] == 'vlm_verify':
                job.update(state='succeeded', provider_model='synthetic-vlm', answers=[
                    {'object_id': row['object_id'], 'condition_id': row['condition_id'],
                     'answer': answer, 'applied': answer == 'yes',
                     'claim': _KO['text_014'],
                     'reason': _KO['text_015'] + answer}
                    for row, answer in zip(job['targets'], ('yes', 'no', 'error'))
                ], reviewed=[{'object_id': job['targets'][0]['object_id'], 'original': 'unknown',
                              'reviewed': 'true', 'changed_by': [job['targets'][0]['condition_id']]}])
            return 200, self.envelope({'improvement': deepcopy(job)})

        status, envelope = super().dispatch(method, target, headers, raw)
        if path == '/api/v1/capabilities':
            caps = envelope['data']
            caps['plan_edits'] = {'allowed': {'detector': {'values': ['coco', 'open']},
                                             'score_min': {'min': .1, 'max': .9},
                                             'verifier': {'values': [True, False]}}}
            caps['attributes'] = deepcopy(ATTRIBUTE_VOCABULARY)
            caps['attributes']['targets']['object'] = {'color': ['red', 'orange', 'yellow', 'green', 'blue',
                                                               'purple', 'pink', 'black', 'white', 'gray', 'brown', 'beige']}
            caps['attributes']['targets']['person']['headwear.type'] += ['beanie', 'knit cap', 'brimmed hat', 'bucket hat']
            caps['attributes']['targets']['person']['outerwear.material'] = ['leather', 'denim', 'puffer', 'fleece']
            caps['models'] = [{'block': 'detect.open', 'card_id': 'fixture:owlv2', 'available': self.model_available,
                               'open_vocabulary': {'language': 'en', 'pattern': '^[a-z][a-z \\-]{0,40}$',
                                                   'example': 'tumbler', 'note': _KO['text_016']}}]
        if path == '/api/v1/plans' and method == 'POST' and self.case == 'open':
            self.plan = self.data('plans.open_vocab_color')
            plan = self.plan['plan']
            role = self.task['output']['role_id']
            for node in plan['nodes']:
                if node['block'] == 'detect.open':
                    node['params'].update(role_id=role, queries=[self.task['roles'][0]['concept']])
                elif node['block'] == 'attribute.clip':
                    node['params'].update(role_id=role, object_noun=self.task['roles'][0]['concept'],
                                          conditions=deepcopy(self.task['conditions']))
                elif node['block'] == 'match.parent':
                    node['params'].update(role_id=role, self_conditions=[c['condition_id'] for c in self.task['conditions']],
                                          match=deepcopy(self.task['match']))
            plan['inputs'][0]['sha256'] = self.input['sha256']
            plan['task_sha256'] = hashlib.sha256(json.dumps(self.task, ensure_ascii=False).encode()).hexdigest()
            plan['quality'] = {'confirmed': False, 'basis': 'none', 'scope': _KO['text_017'],
                               'metrics': {'attr_1:color=pink': 'unmeasured'}}
            if not self.model_available:
                plan['readiness'] = {'state': 'needs_setup', 'reasons': [
                    {'code': 'model_weights_missing', 'node_id': 'det', 'required_capability': 'detect.open',
                     'message': _KO['text_018']}]}
            self.plan['readiness'] = deepcopy(plan['readiness'])
            self.plan['plan_sha256'] = hashlib.sha256(json.dumps(plan, ensure_ascii=False).encode()).hexdigest()
            envelope = self.envelope(self.plan)
        if path == '/api/v1/runs' and method == 'POST':
            self.run['plan_revision'] = self.plan['plan']['plan_revision']
        if path == '/api/v1/runs/' + self.run_id and self.case == 'open' and self.run and self.run['state'] == 'succeeded':
            result = self.data('runs.open_vocab_color')['run']['result']
            for row in result['data']['items']:
                row.get('object_ref', {})['object_id'] = 'fixture-tumbler'
                if row['kind'] == 'detection':
                    row.update(role_id=self.task['output']['role_id'], bbox=[30, 40, 250, 500])
                    row['frame_ref'].update(width=640, height=640)
                elif row['kind'] == 'attribute':
                    row['condition_id'] = self.task['conditions'][0]['condition_id']
                elif row['kind'] == 'predicate':
                    row['condition_results'][0]['condition_id'] = self.task['conditions'][0]['condition_id']
            result['summary'] = _KO['text_019']
            self.run.update(result=result, quality=deepcopy(self.plan['plan']['quality']))
            envelope = self.envelope({'run': self.run})
        return status, envelope


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-photo-collaboration-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    image = QImage(640, 640, QImage.Format.Format_RGB32)
    image.fill(QColor('#142233'))
    painter = QPainter(image)
    painter.setPen(QColor('#ffffff'))
    painter.drawText(25, 550, 'SYNTHETIC UI FIXTURE / NO MODEL OR PAID API')
    for index, color in enumerate(('#ba356d', '#395dda', '#35a585')):
        painter.fillRect(20 + index * 180, 40, 130, 260, QColor(color))
    painter.end()
    input_file = out / 'fixture-photo.jpg'
    assert image.save(str(input_file), 'JPEG')
    fixture = CollaborationFixture(input_file.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('photo_collaboration_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.show()
    checks = []
    # The photo view opens its file picker inside the workspace (inline_dialogs, loaded per call
    # through _local_module), so the stub answers at that boundary with the synthetic JPEG.
    photo_globals = window.photo_tasks.chooseInput.__func__.__globals__
    original_loader = photo_globals['_local_module']

    def fixture_module(name):
        module = original_loader(name)
        if name == 'inline_dialogs':
            module.get_open_file_name = lambda *_args, **_kwargs: (str(input_file), 'Images')
        return module
    photo_globals['_local_module'] = fixture_module

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(40)
        raise AssertionError('UI condition timed out: ' + window.photo_tasks.getState()[:1000])

    def js(source):
        values = []
        wrapped = 'JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())'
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

    # A guarded action stays focusable so the app can explain what is missing: it is marked
    # aria-disabled with the reason. Other unavailable controls are disabled. Neither may run.
    unavailable = '(e=>e.disabled||e.getAttribute("aria-disabled")==="true")'

    def blocked(selector):
        return js('const e=document.querySelector(' + json.dumps(selector) + ');return !!e&&' + unavailable + '(e)')

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');'
           'if(!e)throw Error("missing control: "+' + json.dumps(selector) + ');'
           'if(' + unavailable + '(e))throw Error("disabled control: "+' + json.dumps(selector) + ');e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");'
           'e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def state():
        return json.loads(window.photo_tasks.getState())

    def route(name, view):
        # The analysis page has separate views: compose (input to start), activity and results.
        js('location.hash=' + json.dumps('#' + name) + ';return true')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView===' + json.dumps(view)))

    def results():
        # Results, saved runs and the optional review of uncertain results are on the results view.
        route('analysis-results', 'results')
        js('const e=document.querySelector("details[data-photo-disclosure=result-improvements]");if(e)e.open=true;return true')

    def action(name):
        click('[data-photo-action="' + name + '"]')

    def select_action(name, **payload):
        js('const expected=' + json.dumps(payload) + ';const e=[...document.querySelectorAll("[data-photo-action]")].find('
           'e=>e.dataset.photoAction===' + json.dumps(name) + '&&Object.entries(expected).every(([k,v])=>JSON.parse(e.dataset.value)[k]===v));'
           'if(!e||' + unavailable + '(e))throw Error("missing or disabled action: "+' + json.dumps(name) + ');e.click();return true')

    def condition(index, name, value):
        def rows():
            return js('return document.querySelectorAll("[data-photo-attribute-row]").length')
        while rows() <= index:
            before = rows()
            action('attribute-add')
            if rows() != before + 1:
                raise AssertionError('attribute-add did not add one condition row')
        for kind, chosen in [('attribute-name', name), ('attribute-value', value)]:
            js('const row=document.querySelectorAll("[data-photo-attribute-row]")[' + str(index) + '];'
               'const e=[...row.querySelectorAll("[data-photo-action]")].find(e=>e.dataset.photoAction===' + json.dumps(kind)
               + '&&JSON.parse(e.dataset.value).value===' + json.dumps(chosen) + ');'
               'if(!e)throw Error("missing advertised condition");e.closest("details").open=true;e.click();return true')

    def choose():
        action('choose-image')
        wait(lambda: bool(state().get('input')) and not state().get('busy'))

    def confirm():
        click('#photo-confirm-task')
        action('confirm-task')
        wait(lambda: bool(state().get('plan')) and not state().get('busy'))

    def run():
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', seconds=25)
        wait(lambda: bool(state().get('images')))

    def posts():
        return [r for r in fixture.requests if r['method'] == 'POST']

    def improvement_requests(method=None):
        return [r for r in fixture.requests if r['path'].endswith('/improvements') and (method is None or r['method'] == method)]

    def screenshot(filename, selector):
        js('document.activeElement?.blur();document.querySelector(' + json.dumps(selector) + ')?.scrollIntoView({block:"center"});return true')
        QTest.qWait(100)
        window.view.grab().save(str(out / filename))

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return !!document.querySelector("#photo-tasks-view")&&!!document.querySelector("[data-photo-action=choose-image]")') and not blocked('[data-photo-action=choose-image]'))
        check('photo route only reads capabilities before user input', not posts())
        choose()
        check('native file picker uploads the synthetic JPEG only', fixture.uploads == [input_file.read_bytes()])
        js('document.querySelector("[data-photo-disclosure=request-form]").open=true;return true')
        click('[data-photo-action=form-kind][data-value=attributes]')
        click('[data-photo-action=attribute-target][data-value=object]')
        check('object form shows English naming contract from server', js(('return document.querySelector("#photo-object-noun")&&document.querySelector("#photo-request").textContent.includes("fixture:owlv2")&&document.querySelector("#photo-request").textContent.includes(' + _ko_json.dumps(_KO['text_020'], ensure_ascii=False) + ')')))
        fill('#photo-object-noun', 'tumbler')
        condition(0, 'color', 'pink')
        before = len(posts())
        fill('#photo-object-noun', _KO['text_021'])
        check('Korean direct object name is disabled without guessing a translation', blocked('[data-photo-action=submit-form]') and len(posts()) == before)
        fill('#photo-object-noun', 'tumbler')
        action('submit-form')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        task = state()['task']
        check('object draft preserves concept and exact color on the native boundary', task['roles'] == [{'role_id': 'object', 'concept': 'tumbler'}] and task['conditions'][0]['attribute'] == 'color' and task['conditions'][0]['value'] == 'pink')
        check('direct form does not use LLM interpretation or start a run', 'task_spec' in posts()[-1]['body'] and fixture.post_count('/api/v1/runs') == 0)
        fixture.model_available = False
        confirm()
        check('server missing model readiness disables analysis', state()['plan']['readiness']['state'] == 'needs_setup' and blocked('[data-photo-action=start-run]'))
        check('open-vocabulary block displays English query before execution', js(('const e=document.querySelector("#photo-plan");return e.textContent.includes(' + _ko_json.dumps(_KO['text_022'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_023'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_024'], ensure_ascii=False) + ')')))
        fixture.model_available = True
        click('#photo-confirm-task')
        action('confirm-task')
        wait(lambda: (state().get('plan') or {}).get('readiness', {}).get('state') == 'ready' and not state().get('busy'))
        check('ready and unmeasured model quality remain separate', state()['plan']['quality']['confirmed'] is False and js(('return document.querySelector("#photo-plan").textContent.includes(' + _ko_json.dumps(_KO['text_025'], ensure_ascii=False) + ')')))
        base_revision = state()['plan']['plan_revision']
        before_edit_posts = len(posts())
        fill('#photo-plan-score', .4)
        action('plan-edit-apply')
        wait(lambda: (state().get('plan') or {}).get('plan_revision') == base_revision + 1 and not state().get('busy'))
        check('explicit plan edit binds current revision server and complete supported choices', len(posts()) == before_edit_posts + 1 and posts()[-1]['body']['expected_base_revision'] == base_revision and posts()[-1]['body']['expected_server_instance_id'] == fixture.server_id and set(posts()[-1]['body']['overrides']) == {'detector', 'score_min', 'verifier'})
        check('edited plan cannot execute until reconfirmed', state()['plan_confirmed'] is False and blocked('[data-photo-action=start-run]'))
        action('confirm-plan')
        check('plan confirmation is local and does not execute', state()['plan_confirmed'] is True and len(posts()) == before_edit_posts + 1)
        screenshot('photo-open-plan.png', '#photo-plan')
        run()
        check('run uses the confirmed edited plan revision', next(r for r in reversed(posts()) if r['path'] == '/api/v1/runs')['body']['expected_plan_revision'] == base_revision + 1)
        results()
        check('explicit start renders synthetic object color result', fixture.post_count('/api/v1/runs') == 1 and js(('return document.querySelector("#photo-result").textContent.includes(' + _ko_json.dumps(_KO['text_026'], ensure_ascii=False) + ')')))
        check('measured warning does not imply accuracy confirmation', state()['run']['quality']['confirmed'] is False and any(i.get('reason_code') == 'unmeasured' for i in state()['run']['result']['data']['items']))

        route('photo-tasks', 'compose')
        action('reset')
        wait(lambda: not state().get('task') and not state().get('busy'))
        fixture.case = 'attributes_collaboration'
        choose()
        js('document.querySelector("[data-photo-disclosure=request-form]").open=true;return true')
        click('[data-photo-action=form-kind][data-value=attributes]')
        condition(0, 'headwear.type', 'beanie')
        condition(1, 'outerwear.material', 'leather')
        check('beanie and leather have natural Korean choices', js(('const e=document.querySelector("#photo-request");return e.textContent.includes(' + _ko_json.dumps(_KO['text_027'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_028'], ensure_ascii=False) + ')')))
        action('submit-form')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        check('compound direct form retains beanie and material as distinct conditions', [c['value'] for c in state()['task']['conditions']] == ['beanie', 'leather'] and state()['task']['match']['expr']['op'] == 'all')
        confirm()
        run()
        original = deepcopy(state()['run']['result'])
        original_ids = (state()['run']['run_id'], state()['run']['task_id'], state()['run']['plan_id'], state()['input']['input_id'])
        results()
        check('three uncertain people remain unknown in original results', sum(i.get('kind') == 'predicate' and i.get('value') == 'unknown' for i in original['data']['items']) == 3)
        check('improvement methods are never fetched or executed automatically', not improvement_requests())
        action('improvement-options')
        wait(lambda: bool(state().get('improvement_options')))
        check('clicking methods sends a GET only', len(improvement_requests('GET')) == 1 and not improvement_requests('POST'))
        check('methods show cost time external transfer and trial scope', js(('const e=document.querySelector(".pt-improvements");return e.textContent.includes("0.016")&&e.textContent.includes("35")&&e.textContent.includes(' + _ko_json.dumps(_KO['text_029'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_030'], ensure_ascii=False) + ')')))
        select_action('improvement-select', option_id='vlm_verify')
        check('VLM start requires the explicit external-send checkbox', js('return !!document.querySelector("#photo-improvement-consent")') and blocked('[data-photo-action=improvement-start]'))
        js('const e=document.querySelector("[data-photo-action=improvement-start]");EfantasDesktop.photoTasks.action("improvement-start",e.dataset.value);return true')
        QTest.qWait(80)
        check('app action guard also refuses VLM without consent', not improvement_requests('POST'))
        click('#photo-improvement-consent')
        select_action('improvement-start', option_id='vlm_verify')
        wait(lambda: (state().get('improvement') or {}).get('state') == 'running')
        check('one explicit consented click creates one quote and server bound improvement command', len(improvement_requests('POST')) == 1 and improvement_requests('POST')[0]['body']['consent'] == {'external_send': True} and bool(improvement_requests('POST')[0]['body']['command_id']) and improvement_requests('POST')[0]['body']['expected_quote_id'] == fixture.quote_id and improvement_requests('POST')[0]['body']['expected_server_instance_id'] == fixture.server_id)
        wait(lambda: (state().get('improvement') or {}).get('state') == 'succeeded')
        vlm_id = state()['improvement']['improvement_id']
        check('VLM answers render yes no and error independently', js(('const e=document.querySelector(".pt-improvement-record");return e.textContent.includes(' + _ko_json.dumps(_KO['text_031'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_032'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_033'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_034'], ensure_ascii=False) + ')')))
        check('only yes is marked applied in a separate reviewed result', [a['applied'] for a in state()['improvement']['answers']] == [True, False, False] and state()['improvement']['reviewed'][0]['original'] == 'unknown' and state()['improvement']['reviewed'][0]['reviewed'] == 'true')
        check('VLM improvement leaves original run result and IDs unchanged', state()['run']['result'] == original and original_ids == (state()['run']['run_id'], state()['run']['task_id'], state()['run']['plan_id'], state()['input']['input_id']))
        screenshot('photo-vlm-record.png', '.pt-improvement-record')

        select_action('improvement-select', option_id='user_review')
        select_action('improvement-crop', object_id='fixture-person-A')
        wait(lambda: js('return !!document.querySelector(".pt-review-preview img")?.complete'))
        check('manual review explicitly loads one clean original crop with matching dimensions', js('const im=document.querySelector(".pt-review-preview img");return document.querySelectorAll(".pt-review-preview img").length===1&&im?.src?.startsWith("data:image/")&&im.naturalWidth===130&&im.naturalHeight===260') and any(r['path'] == '/api/v1/runs/' + fixture.run_id + '/objects/fixture-person-A/crop.jpg' for r in fixture.requests))
        check('manual review answers on unshown objects remain disabled', js('return [...document.querySelectorAll("[data-photo-action=improvement-answer]")].filter(e=>!' + unavailable + '(e)).length===2'))
        select_action('improvement-answer', object_id='fixture-person-A', answer='yes')
        select_action('improvement-start', option_id='user_review')
        wait(lambda: (state().get('improvement') or {}).get('option_id') == 'user_review' and not state().get('busy'))
        manual_post = improvement_requests('POST')[-1]['body']
        check('manual review sends only one bound object condition and chosen answer', manual_post['labels'] == [{'object_id': 'fixture-person-A', 'condition_id': 'attr_1', 'answer': 'yes'}] and 'consent' not in manual_post)
        check('saved counts and twenty-record measurement guidance are shown', js(('const e=document.querySelector(".pt-improvements");return e.textContent.includes(' + _ko_json.dumps(_KO['text_035'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_036'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_037'], ensure_ascii=False) + ')')))
        check('manual feedback also preserves original unknown results', state()['run']['result'] == original and len(improvement_requests('POST')) == 2)
        screenshot('photo-manual-review.png', '.pt-improvements')
        window.resize(850, 720)
        QTest.qWait(200)
        check('review and result tables fit narrow desktop width', js('const m=document.querySelector("#main"),v=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&v.scrollWidth<=v.clientWidth+1'))
        window.resize(1440, 960)

        before_posts = len(posts())
        route('photo-tasks', 'compose')
        action('reset')
        action('refresh')
        wait(lambda: bool(state().get('runs')))
        results()
        click('[data-photo-action=select-run][data-value="' + fixture.run_id + '"]')
        wait(lambda: bool(state().get('task')) and bool(state().get('plan')) and bool(state().get('input')) and len(state().get('improvement_history', [])) == 2)
        check('history restores the original run with both saved improvement IDs', original_ids == (state()['run']['run_id'], state()['run']['task_id'], state()['run']['plan_id'], state()['input']['input_id']) and len(posts()) == before_posts)
        select_action('improvement-record', improvement_id=vlm_id)
        wait(lambda: (state().get('improvement') or {}).get('improvement_id') == vlm_id and bool(state()['improvement'].get('answers')))
        check('saved VLM history loads by GET without repeating paid work', fixture.job_reads[vlm_id] >= 2 and len(posts()) == before_posts and state()['run']['result'] == original)
        check('all improvement POSTs correspond to explicit user choices', len(improvement_requests('POST')) == 2 and all(r['body']['option_id'] in ('vlm_verify', 'user_review') for r in improvement_requests('POST')))
        fixture.jobs['external-interrupted'] = {'improvement_id': 'external-interrupted', 'run_id': fixture.run_id,
            'server_instance_id': fixture.server_id, 'command_id': None, 'option_id': 'user_review',
            'quote_id': 'b' * 64,
            'state': 'interrupted', 'targets': fixture.targets(), 'answers': [], 'reviewed': [],
            'error': {'code': 'server_restarted', 'message': _KO['text_038']}, 'summary': _KO['text_039']}
        fixture.job_reads['external-interrupted'] = 0
        action('improvement-options')
        wait(lambda: any(r['improvement_id'] == 'external-interrupted' for r in (state().get('improvement_options') or {}).get('records', [])))
        check('server history includes another client without creating an app receipt', js(('return document.querySelector(".pt-improvements").textContent.includes(' + _ko_json.dumps(_KO['text_040'], ensure_ascii=False) + ')')) and not any(r['improvement_id'] == 'external-interrupted' for r in window.photo_tasks._receipts))
        select_action('improvement-record', improvement_id='external-interrupted')
        wait(lambda: (state().get('improvement') or {}).get('improvement_id') == 'external-interrupted')
        check('interrupted record is read only and never automatically restarted', state()['improvement']['state'] == 'interrupted' and len(posts()) == before_posts and js(('return document.querySelector(".pt-improvements").textContent.includes(' + _ko_json.dumps(_KO['text_041'], ensure_ascii=False) + ')')))
        check('renderer produces no errors or external network requests', not window.page.console_errors and not window.interceptor.blocked,
              errors=window.page.console_errors, blocked=window.interceptor.blocked)
        screenshot('photo-improvement-history.png', '.pt-improvements')
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        photo_globals['_local_module'] = original_loader
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
    result = {'passed': bool(checks) and all(c['ok'] for c in checks), 'checks': checks,
              'fixture': 'real Qt; isolated synthetic HTTP/image/VLM results; no model or live API',
              'output': str(out)}
    (out / 'photo-collaboration-ui.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'requests.json').write_text(json.dumps(fixture.requests, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': result['passed'], 'checks': len(checks), 'output': str(out)}, ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
