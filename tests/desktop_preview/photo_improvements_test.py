"""App-only improvement transport against an isolated, synthetic HTTP server."""
from __future__ import annotations
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "photo_improvements_test.json").read_text(encoding="utf-8")
)

import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))
from photo_tasks_test import Fixture, example
from deploy.desktop_preview.photo_tasks import PhotoTasks, improvement_body, make_task
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage


class ImprovementFixture(Fixture):
    def __init__(self):
        self.jobs = {}
        self.commands = {}
        self.drop_improvement = False
        self.quote_changed = False
        self.crop_bytes = b'not-an-image'
        self.options = {'run_id': 'run_photo', 'server_instance_id': 'fixture_server', 'records': [], 'targets': [
            {'object_id': 'person_a', 'condition_id': 'hat', 'attribute': 'headwear.type',
             'value': 'hat', 'operator': 'equals', 'reason_code': 'attribute_unreliable',
             'object_ref': {'input_id': 'input_photo', 'frame_index': 0, 'object_id': 'person_a'},
             'frame_ref': {'input_id': 'input_photo', 'frame_index': 0, 'pts_s': 0, 'width': 640, 'height': 480},
             'bbox': [1, 2, 40, 90], 'crop_uri': '/api/v1/runs/run_photo/objects/person_a/crop.jpg'}],
            'options': [
                {'option_id': 'vlm_verify', 'available': True, 'sends_external': True,
                 'quote_id': 'a' * 64, 'quote': {'provider': 'fixture', 'model': 'fixture-vlm'},
                 'consent_required': 'external_send', 'title': _KO["text_8e12316333c1"],
                 'what_is_sent': _KO["text_53eddc301b3f"], 'estimate': {'cost_usd': .01, 'seconds': 3}},
                {'option_id': 'user_review', 'available': True, 'sends_external': False,
                 'quote_id': 'b' * 64, 'title': _KO["text_8c2318f9809d"], 'estimate': {'items': 1}, 'collected': {}}],
            'policy': _KO["text_33be2068e4d0"]}
        self.jobs_state = 'running'
        super().__init__()

    def route(self, method, path, body):
        if path == '/api/v1/runs/run_photo/objects/person_a/crop.jpg':
            return 200, self.crop_bytes
        if path == '/api/v1/runs/run_photo/improvements':
            if method == 'GET':
                info = copy.deepcopy(self.options)
                info['records'] = [{key: job.get(key) for key in ('improvement_id', 'command_id', 'option_id', 'quote_id', 'state', 'summary')}
                                   for job in self.jobs.values()]
                return 200, info
            if self.quote_changed:
                self.quote_changed = False
                self.options['options'][0]['quote_id'] = 'c' * 64
                return 409, {'code': 'quote_changed', 'message': _KO["text_979bcb0ecc77"],
                             'details': {'quote_id': 'c' * 64, 'quote': {'provider': 'fixture', 'model': 'new-model'},
                                         'estimate': {'cost_usd': .02}}}
            cid = body['command_id']
            if cid not in self.commands:
                iid = 'imp_' + str(len(self.jobs) + 1)
                job = {'improvement_id': iid, 'run_id': 'run_photo', 'option_id': body['option_id'],
                       'command_id': cid, 'server_instance_id': self.server_id,
                       'quote_id': next(option['quote_id'] for option in self.options['options'] if option['option_id'] == body['option_id']), 'state': self.jobs_state, 'targets': copy.deepcopy(self.options['targets'])}
                if body['option_id'] == 'user_review':
                    job.update(state='succeeded', saved=len(body['labels']), rejected=[], collected={'headwear:hat': {'yes': 20, 'no': 0}})
                self.jobs[iid] = job
                self.commands[cid] = iid
            job = self.jobs[self.commands[cid]]
            if self.drop_improvement:
                self.drop_improvement = False
                # Server accepted it, but the response cannot confirm its ID.
                return 202, {}
            return 202, {'improvement': copy.deepcopy(job)}
        if path.startswith('/api/v1/improvements/by-command/'):
            cid = path.rsplit('/', 1)[1]
            if cid not in self.commands:
                return 404, {'code': 'command_not_found', 'message': _KO["text_32b2678608c4"]}
            job = copy.deepcopy(self.jobs[self.commands[cid]])
            return 200, {'command': {'kind': 'improvement.start', 'run_id': job['run_id'], 'option_id': job['option_id'],
                                    'improvement_id': job['improvement_id'], 'server_instance_id': job.get('server_instance_id')},
                         'improvement': job}
        if path.startswith('/api/v1/improvements/'):
            return 200, {'improvement': copy.deepcopy(self.jobs[path.rsplit('/', 1)[1]])}
        return super().route(method, path, body)


class ImprovementsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.fixture = ImprovementFixture()
        self.temp = tempfile.TemporaryDirectory()
        self.clients = []
        self.client = self.new_client()
        self.client.refresh()
        self.wait(lambda: self.client.state['capabilities'] is not None)
        self.run = example('people.run.json')
        self.run.update(run_id='run_photo', server_instance_id=self.fixture.server_id, task_id='task_photo', input_ids=['input_photo'])
        ref = {'input_id': 'input_photo', 'frame_index': 0, 'object_id': 'person_a'}
        self.run['result'] = {'complete': True, 'summary': _KO["text_d75d0658e7f0"], 'evidence_ids': [],
                             'data': {'spec_version': 'efantas.data/v0', 'run_id': 'run_photo', 'items': [
                                 {'kind': 'detection', 'object_ref': ref, 'role_id': 'person', 'label': 'person', 'bbox': [1, 2, 40, 90], 'score': .9},
                                 {'kind': 'attribute', 'object_ref': ref, 'condition_id': 'hat', 'attribute': 'headwear.type',
                                  'truth': 'unknown', 'value': 'none', 'reason_code': 'attribute_unreliable'},
                                 {'kind': 'predicate', 'object_ref': ref, 'value': 'unknown', 'condition_results': [{'condition_id': 'hat', 'value': 'unknown'}]}]}}
        detection, attribute, _ = self.run['result']['data']['items']
        detection.update(frame_ref={'input_id': 'input_photo', 'frame_index': 0, 'pts_s': 0, 'width': 640, 'height': 480},
                         score_kind='probability', model_ref={'card_id': 'fixture:detector', 'revision': 'fixture-v1', 'runtime': 'fixture'})
        attribute['model_ref'] = {'card_id': 'fixture:clip', 'revision': 'fixture-v1', 'runtime': 'fixture'}
        attribute['reason'] = _KO["text_53a74fc24f46"]
        self.run['result']['data']['items'][-1].update(reason_code='attribute_unreliable', reason=_KO["text_23eaf7cc579e"])
        self.run['result']['data']['items'][-1]['condition_results'][0].update(reason_code='attribute_unreliable', reason=_KO["text_f3a95b28d373"])
        self.assertTrue(self.client.reader.inspect(json.dumps(self.run))['ok'])
        self.task = make_task('input_photo', {'kind': 'attributes', 'target': 'person', 'action': 'find',
                                             'conditions': [{'attribute': 'headwear.type', 'operator': 'equals', 'value': 'hat'}]},
                              self.client.state['capabilities'])
        self.task['task_id'] = 'task_photo'
        self.task['conditions'][0]['condition_id'] = 'hat'
        self.task['match']['expr']['args'][0]['condition_id'] = 'hat'
        self.select()
        self.fixture.runs[self.run['run_id']] = self.run

    def new_client(self, allow=True):
        client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='improvement-fixture', transport_available=True), self.temp.name, allow_search=allow)
        self.clients.append(client)
        return client

    def select(self, client=None):
        client = client or self.client
        client.state.update(selected_run_id='run_photo', run=copy.deepcopy(self.run), task=copy.deepcopy(self.task),
                            input=copy.deepcopy(self.fixture.input), phase='result')

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.app.processEvents()
        self.fixture.close()
        self.temp.cleanup()

    def wait(self, predicate):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('timed out: ' + self.client.getState())

    def options(self):
        self.client.getImprovementOptions('run_photo')
        self.wait(lambda: not self.client._requests)

    def posts(self):
        return [r for r in self.fixture.requests if r[0] == 'POST']

    def test_read_options_and_refresh_do_not_execute_or_change_original(self):
        original = copy.deepcopy(self.client.state['run'])
        self.options()
        self.assertEqual(self.client.state['improvement_options']['run_id'], 'run_photo')
        self.client.refresh()
        self.wait(lambda: not self.client._requests)
        self.assertFalse(self.posts())
        self.assertEqual(self.client.state['run']['result'], original['result'])

    def test_external_consent_is_strict_and_no_post_before_user_choice(self):
        self.options()
        for value in (False, 1, 'true', None):
            self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': value}, 'expected_quote_id': 'a' * 64}))
            self.assertEqual(self.client.state['error']['code'], 'improvement_invalid')
        self.assertFalse(self.posts())
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: self.client.state['improvement'] is not None)
        self.assertEqual(len(self.posts()), 1)
        self.assertTrue(self.posts()[0][2]['consent']['external_send'])
        self.assertIsNone(self.client._command)
        self.assertEqual(self.client.state['run']['result']['data']['items'][-1]['value'], 'unknown')

    def test_user_review_validates_exact_target_and_duplicates_then_saves(self):
        self.options()
        label = {'object_id': 'person_a', 'condition_id': 'hat', 'answer': 'yes'}
        for rows in ([label, label], [{**label, 'object_id': 'person_b'}], [{**label, 'answer': 'unsure'}], []):
            self.client.startImprovement('run_photo', json.dumps({'option_id': 'user_review', 'labels': rows}))
            self.assertEqual(self.client.state['error']['code'], 'improvement_invalid')
        self.assertFalse(self.posts())
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'user_review', 'labels': [label]}))
        self.wait(lambda: self.client.state['improvement'] is not None)
        self.assertEqual(self.client.state['improvement']['saved'], 1)
        self.assertEqual(self.client.state['improvement']['collected']['headwear:hat']['yes'], 20)
        self.assertEqual(self.client.state['run']['result']['data']['items'][-1]['value'], 'unknown')

    def test_lost_post_retains_exact_consent_command_and_only_explicit_resend(self):
        self.options()
        self.fixture.drop_improvement = True
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: not self.client._posting)
        original = copy.deepcopy(self.client._command)
        self.assertIsNotNone(original)
        self.client.close()
        recovered = self.new_client()
        recovered.refresh()
        self.wait(lambda: recovered.state['connection'] == 'ready')
        self.select(recovered)
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(recovered._command['body'], original['body'])
        recovered.resendCommand()
        self.wait(lambda: recovered.state['improvement'] is not None)
        self.assertEqual(len(self.fixture.jobs), 1)
        self.assertEqual(self.posts()[0][2], self.posts()[1][2])

    def test_completed_receipt_survives_restart_and_get_is_bound(self):
        self.options()
        self.client.startImprovement('run_photo', '{"option_id":"user_review","labels":[{"object_id":"person_a","condition_id":"hat","answer":"no"}]}')
        self.wait(lambda: self.client.state['improvement'] is not None)
        iid = self.client.state['improvement']['improvement_id']
        recovered = self.new_client()
        recovered.refresh()
        self.wait(lambda: recovered.state['connection'] == 'ready')
        self.select(recovered)
        recovered.getImprovement('imp_not_recorded')
        self.assertEqual(recovered.state['error']['code'], 'improvement_unavailable')
        recovered.getImprovement(iid)
        self.wait(lambda: recovered.state['improvement'] is not None)
        self.assertEqual(recovered.state['improvement']['improvement_id'], iid)
        self.assertEqual(len(self.posts()), 1)

    def test_wrong_run_server_readonly_or_running_never_post(self):
        self.options()
        body = json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64})
        self.client.startImprovement('wrong_run', body)
        self.assertFalse(self.posts())
        self.client.state['run']['state'] = 'running'
        self.client.startImprovement('run_photo', body)
        self.assertFalse(self.posts())
        self.client.state['run']['state'] = 'succeeded'
        self.client.state['run']['server_instance_id'] = 'different_server'
        self.client.startImprovement('run_photo', body)
        self.assertFalse(self.posts())
        self.select()
        self.client.allow_search = False
        self.client.startImprovement('run_photo', body)
        self.assertFalse(self.posts())

    def test_active_improvement_survives_reset_and_blocks_a_second_start(self):
        self.options()
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: self.client.state['improvement'] is not None)
        iid = self.client.state['improvement']['improvement_id']
        self.client.resetDraft()
        self.select()
        self.options()
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.client.state['error']['code'], 'improvement_invalid')
        self.fixture.jobs[iid].update(state='succeeded', answers=[], reviewed=[])
        self.client.getImprovement(iid)
        self.wait(lambda: (self.client.state['improvement'] or {}).get('state') == 'succeeded')
        self.assertEqual(self.client.state['improvement_history'][0]['state'], 'succeeded')

    def test_server_terminal_receipts_allow_explicit_new_start_after_restart(self):
        self.options()
        self.client.startImprovement('run_photo', '{"option_id":"user_review","labels":[{"object_id":"person_a","condition_id":"hat","answer":"yes"}]}')
        self.wait(lambda: self.client.state['improvement'] is not None)
        recovered = self.new_client()
        recovered.refresh()
        self.wait(lambda: not recovered._requests)
        self.select(recovered)
        recovered.getImprovementOptions('run_photo')
        self.wait(lambda: recovered.state['improvement_options'] is not None)
        recovered.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: recovered.state['improvement'] is not None)
        self.assertEqual(len(self.posts()), 2)

    def test_target_duplicate_frame_or_requested_value_mismatch_is_rejected(self):
        for change in ('different_frame', 'different_value', 'duplicate'):
            self.select()
            if change == 'different_frame':
                self.client.state['run']['result']['data']['items'][1]['object_ref']['frame_index'] = 1
            elif change == 'different_value':
                self.fixture.options['targets'][0]['value'] = 'beanie'
            else:
                self.client.state['run']['result']['data']['items'].append(copy.deepcopy(self.client.state['run']['result']['data']['items'][1]))
            self.client.state['error'] = None
            self.client.getImprovementOptions('run_photo')
            self.wait(lambda: not self.client._requests)
            self.assertIsNone(self.client.state['improvement_options'])
            self.assertEqual(self.client.state['error']['code'], 'invalid_response')
            self.fixture.options['targets'][0]['value'] = 'hat'
            self.client.state['connection'] = 'ready'

    def test_answers_cannot_apply_no_or_claim_changes_from_unapplied_answer(self):
        job = {'improvement_id': 'imp_x', 'run_id': 'run_photo', 'command_id': 'cmd_x', 'option_id': 'vlm_verify', 'server_instance_id': self.fixture.server_id, 'quote_id': 'a' * 64, 'state': 'succeeded',
               'targets': copy.deepcopy(self.fixture.options['targets']), 'answers': [
                   {'object_id': 'person_a', 'condition_id': 'hat', 'answer': 'no', 'applied': True}], 'reviewed': []}
        with self.assertRaises(ValueError):
            self.client._checked_improvement(job, 'run_photo')
        job['answers'][0]['applied'] = False
        job['reviewed'] = [{'object_id': 'person_a', 'original': 'unknown', 'reviewed': 'true', 'changed_by': ['hat']}]
        with self.assertRaises(ValueError):
            self.client._checked_improvement(job, 'run_photo')
        job['answers'][0].update(answer='yes', applied=True)
        self.assertEqual(self.client._checked_improvement(job, 'run_photo'), job)

    def test_object_form_preserves_english_noun_exactly_and_does_not_guess(self):
        caps = {'attributes': {'targets': {'object': {'color': ['pink', 'white']}}, 'operators': ['equals', 'not_equals']},
                'models': [{'block': 'detect.open', 'open_vocabulary': {'language': 'en', 'pattern': '^[a-z][a-z \\-]{0,40}$'}}]}
        form = {'kind': 'attributes', 'target': 'object', 'object_noun': 'tumbler', 'action': 'count',
                'conditions': [{'attribute': 'color', 'value': 'pink', 'operator': 'equals'}]}
        task = make_task('input_photo', form, caps)
        self.assertEqual(task['roles'], [{'role_id': 'object', 'concept': 'tumbler'}])
        self.assertEqual(task['conditions'][0]['role_id'], task['aggregate']['of'])
        for noun in (_KO["text_79ba3c756f21"], 'Tumbler', 'person', 'tumbler; run', 'a' * 42):
            with self.subTest(noun=noun), self.assertRaises(ValueError):
                make_task('input_photo', {**form, 'object_noun': noun}, caps)
        with self.assertRaises(ValueError):
            make_task('input_photo', form, {**caps, 'models': []})

    def test_quote_is_required_exact_and_bound_to_server_in_journal(self):
        self.options()
        for quote in (None, 'wrong', 'A' * 64, 'c' * 64):
            body = {'option_id': 'vlm_verify', 'consent': {'external_send': True}}
            if quote is not None:
                body['expected_quote_id'] = quote
            self.client.startImprovement('run_photo', json.dumps(body))
            self.assertEqual(self.client.state['error']['code'], 'improvement_invalid')
        self.assertFalse(self.posts())
        self.fixture.drop_improvement = True
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: not self.client._posting)
        self.assertEqual(self.client._command['body']['expected_quote_id'], 'a' * 64)
        self.assertEqual(self.client._command['body']['expected_server_instance_id'], self.fixture.server_id)

    def test_quote_changed_requires_fresh_get_and_consent_no_automatic_post(self):
        self.options()
        self.fixture.quote_changed = True
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: self.client.state['improvement_error'] is not None)
        self.assertEqual(self.client.state['error']['code'], 'quote_changed')
        self.assertIsNone(self.client._command)
        self.assertIsNone(self.client.state['improvement_options'])
        self.assertEqual(len(self.posts()), 1)
        self.options()
        self.assertIsNone(self.client.state['improvement_error'])
        self.assertEqual(self.client.state['improvement_options']['options'][0]['quote_id'], 'c' * 64)
        self.assertEqual(len(self.posts()), 1)

    def test_by_command_recovers_uncertain_post_with_get_only(self):
        self.options()
        self.fixture.drop_improvement = True
        self.client.startImprovement('run_photo', json.dumps({'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'expected_quote_id': 'a' * 64}))
        self.wait(lambda: not self.client._posting)
        original = copy.deepcopy(self.client._command)
        self.client.state['connection'] = 'ready'
        self.client.recoverImprovementCommand()
        self.wait(lambda: not self.client.unresolved)
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.client.state['improvement']['command_id'], original['command_id'])
        self.assertEqual(len(self.fixture.jobs), 1)

    def test_legacy_unbound_journal_never_resends_but_can_read_old_receipt(self):
        self.options()
        old = {'kind': 'improvement', 'identity': self.client.identity, 'server_instance_id': self.fixture.server_id,
               'command_id': 'cmd_old', 'run_id': 'run_photo', 'path': '/api/v1/runs/run_photo/improvements',
               'body': {'option_id': 'vlm_verify', 'consent': {'external_send': True}, 'command_id': 'cmd_old'}}
        self.client._save_command(old)
        self.client.resendCommand()
        self.assertFalse(self.posts())
        self.assertFalse(json.loads(self.client.getState())['pending_command']['can_resend'])
        old_job = {'run_id': 'run_photo', 'improvement_id': 'imp_old', 'command_id': 'cmd_old',
                   'option_id': 'vlm_verify', 'state': 'interrupted', 'error': {'code': 'server_restarted'},
                   'targets': [{key: value for key, value in self.fixture.options['targets'][0].items()
                                if key in ('object_id', 'condition_id', 'attribute', 'value', 'reason_code')}]}
        self.fixture.jobs['imp_old'] = old_job
        self.fixture.commands['cmd_old'] = 'imp_old'
        self.client.recoverImprovementCommand()
        self.wait(lambda: not self.client.unresolved)
        self.assertTrue(self.client.state['improvement']['binding_unavailable'])
        self.assertEqual(self.client.state['improvement']['state'], 'interrupted')
        self.assertFalse(self.posts())

    def test_server_history_null_command_is_readable_and_interrupted_is_terminal(self):
        job = {'run_id': 'run_photo', 'improvement_id': 'imp_external', 'command_id': None,
               'option_id': 'vlm_verify', 'state': 'interrupted', 'server_instance_id': self.fixture.server_id,
               'quote_id': 'a' * 64, 'targets': copy.deepcopy(self.fixture.options['targets']),
               'error': {'code': 'server_restarted'}}
        self.fixture.jobs['imp_external'] = job
        self.options()
        self.client.getImprovement('imp_external')
        self.wait(lambda: self.client.state['improvement'] is not None)
        self.assertIsNone(self.client.state['improvement']['command_id'])
        self.assertEqual(self.client.state['improvement_history'][0]['state'], 'interrupted')
        self.assertFalse(self.client._receipts)
        self.assertFalse(self.posts())
        self.client.startImprovement('run_photo', '{"option_id":"user_review","labels":[{"object_id":"person_a","condition_id":"hat","answer":"yes"}]}')
        self.wait(lambda: len(self.posts()) == 1 and not self.client._posting)
        self.assertEqual(self.client.state['improvement']['state'], 'succeeded')

    def test_crop_requires_exact_current_target_and_valid_raster(self):
        self.options()
        before = len(self.fixture.requests)
        self.client.getImprovementCrop('run_photo', 'person_else')
        self.assertEqual(len(self.fixture.requests), before)
        self.client.getImprovementCrop('run_photo', 'person_a')
        self.wait(lambda: not self.client._requests)
        self.assertFalse(self.client.state['improvement_images'])
        self.assertEqual(self.client.state['error']['code'], 'improvement_crop_invalid')
        image = QImage(39, 88, QImage.Format.Format_RGB32)
        image.fill(0xff008800)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, 'JPEG')
        self.fixture.crop_bytes = bytes(buffer.data())
        self.client.getImprovementCrop('run_photo', 'person_a')
        self.wait(lambda: bool(self.client.state['improvement_images']))
        uri = self.fixture.options['targets'][0]['crop_uri']
        self.assertTrue(self.client.state['improvement_images'][uri].startswith('data:image/jpeg;base64,'))
        self.assertFalse(self.posts())

    def test_bound_job_cannot_change_quote_or_sid(self):
        job = {'run_id': 'run_photo', 'improvement_id': 'imp_bound', 'command_id': 'cmd_bound',
               'option_id': 'vlm_verify', 'state': 'running', 'server_instance_id': self.fixture.server_id,
               'quote_id': 'a' * 64, 'targets': copy.deepcopy(self.fixture.options['targets'])}
        command = {'body': {'option_id': 'vlm_verify', 'command_id': 'cmd_bound', 'expected_quote_id': 'a' * 64,
                            'expected_server_instance_id': self.fixture.server_id}}
        for change in ({'quote_id': 'b' * 64}, {'server_instance_id': 'wrong'}, {'quote_id': None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.client._checked_improvement({**job, **change}, 'run_photo', command=command)

    def test_crop_uri_and_operator_or_target_box_mismatch_reject_options(self):
        original = copy.deepcopy(self.fixture.options['targets'][0])
        for change in ({'crop_uri': 'https://other.invalid/image'}, {'operator': 'not_equals'},
                       {'bbox': [0, 0, 10, 10]}, {'frame_ref': {**original['frame_ref'], 'width': 42}}):
            self.fixture.options['targets'][0] = {**original, **change}
            self.client.state.update(connection='ready', improvement_options=None, error=None)
            self.options()
            self.assertEqual(self.client.state['error']['code'], 'invalid_response')
            self.assertIsNone(self.client.state['improvement_options'])


if __name__ == '__main__':
    unittest.main()
