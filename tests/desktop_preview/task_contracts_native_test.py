"""Real native client methods with deterministic in-process response callbacks.

No HTTP server, camera, runner, model or provider is used.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_contracts_native_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.photo_tasks import PhotoTasks, clarification_choices

ROOT = Path(__file__).resolve().parents[2]
CLARIFICATION_ID = 'clar_' + 'a' * 24
OPTION_ID = 'opt_' + 'b' * 12


class TaskContractsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.client = PhotoTasks(None, self.temporary.name)
        self.client._write_ready = lambda **_: True
        self.client._emit = lambda: None
        self.requests = []
        self.client._request = lambda method, path, receive, **options: self.requests.append((method, path, receive, options))
        self.task = json.loads((ROOT / 'contracts/v0/examples/people.task.json').read_text())
        self.plan = json.loads((ROOT / 'contracts/v0/examples/people.plan.json').read_text())
        self.plan['task_id'] = self.task['task_id']
        self.client.state.update(server_instance_id='server', input={**self.task['inputs'][0], 'name': 'Original input name'},
            task=self.task, request_text='Original request', capabilities={'interpretation': {
                'profiles': ['auto', 'local'], 'available': {'auto': True, 'local': True},
                'clarification': {'version': 1, 'choices': True}},
                'plan_edits': {'allowed': {'score_min': {'min': .1, 'max': .9}}}})

    def tearDown(self):
        self.client.close()
        self.temporary.cleanup()

    def clarify(self):
        self.client.submitTextWithProfile('Original request', 'local')
        self.requests[-1][2]({'task': None, 'clarification': {'question': 'What should I count?', 'origin': 'server',
            'reason': 'unused_role', 'clarification_id': CLARIFICATION_ID,
            'choices': [{'option_id': OPTION_ID, 'label': 'Count only bicycles'}], 'options': [_KO["text_6e84f54633ec"]]},
            'readiness': {'state': 'needs_clarification', 'reasons': []}})

    def facts(self, plan=None, count=2):
        plan = plan or self.plan
        return {'plan_id': plan['plan_id'], 'plan_revision': plan['plan_revision'], 'excluded_references': count}

    def test_choice_slot_is_exposed_and_sends_only_ids_extra_and_explicit_profile(self):
        self.clarify()
        self.assertGreaterEqual(self.client.metaObject().indexOfSlot('submitClarificationChoiceWithProfile(QString,QString,QString)'), 0)
        answer = {'clarification_id': CLARIFICATION_ID, 'option_id': OPTION_ID, 'reply': ' My addition '}
        self.client.submitClarificationChoiceWithProfile('Original request', json.dumps(answer), 'local')
        body = self.requests[-1][3]['body']
        self.assertEqual(body, {'text': 'Original request', 'input_id': self.task['inputs'][0]['input_id'],
            'llm': 'local', 'clarification_id': CLARIFICATION_ID, 'option_id': OPTION_ID, 'reply': 'My addition'})
        self.assertNotIn('Count only bicycles', json.dumps(body))
        self.assertIsNone(self.client._approval)
        self.assertFalse(self.client.state['task_confirmed'])

    def test_context_changes_reject_old_ids_but_translated_input_name_does_not(self):
        answer = json.dumps({'clarification_id': CLARIFICATION_ID, 'option_id': OPTION_ID})
        for key, value in [('input', {'input_id': 'different', 'kind': 'image'}), ('request_text', 'Different request'),
                ('task_options', {'selection': 'run:object'}), ('task_options', {'example': 'reference'}),
                ('task_options', {'identity': 'person'}), ('reference_input', {'input_id': 'different-reference'})]:
            self.clarify()
            previous = deepcopy(self.client.state.get(key))
            count = len(self.requests)
            self.client.state[key] = value
            self.client.submitClarificationChoiceWithProfile('Original request', answer, 'local')
            self.assertEqual(len(self.requests), count)
            self.assertEqual(self.client.state['error']['code'], 'clarification_invalid')
            self.client.state[key] = previous
        self.clarify()
        count = len(self.requests)
        self.client.state['input']['name'] = _KO["text_adc3b904ccda"]
        self.client.submitClarificationChoiceWithProfile('Original request', answer, 'local')
        self.assertEqual(len(self.requests), count + 1)

    def test_capability_and_response_validation_never_permit_undeclared_or_malformed_ids(self):
        self.clarify()
        capabilities = self.client.state['capabilities']
        clarification = self.client.state['clarification']
        for malformed in (None, [], ['malformed'], 'malformed', {'interpretation': ['malformed']}, {'interpretation': 'malformed'}):
            self.assertIsNone(clarification_choices(malformed, clarification))
        for field, value in [('version', True), ('version', 2), ('choices', 'true')]:
            caps = deepcopy(capabilities)
            caps['interpretation']['clarification'][field] = value
            self.assertIsNone(clarification_choices(caps, clarification))
        for field, value in [('clarification_id', CLARIFICATION_ID + '\n'), ('choices', [{'option_id': OPTION_ID + '\n', 'label': 'Label'}]),
                ('choices', [{'option_id': OPTION_ID, 'label': 'Label'}, {'option_id': OPTION_ID, 'label': 'Other'}])]:
            row = {**clarification, field: value}
            self.assertIsNone(clarification_choices(capabilities, row))
        self.client.state['capabilities']['interpretation'].pop('clarification')
        self.client.submitClarificationWithProfile('Original request', _KO["text_6e84f54633ec"], 'local')
        body = self.requests[-1][3]['body']
        self.assertEqual(body['reply'], _KO["text_6e84f54633ec"])
        self.assertNotIn('clarification_id', body)
        self.assertNotIn('option_id', body)

    def test_expired_missing_and_mismatched_clarifications_never_auto_resubmit(self):
        for code in ('clarification_not_found', 'clarification_expired', 'clarification_mismatch'):
            self.clarify()
            self.client.submitClarificationChoiceWithProfile('Original request', json.dumps({
                'clarification_id': CLARIFICATION_ID, 'option_id': OPTION_ID}), 'local')
            count = len(self.requests)
            self.assertFalse(self.requests[-1][3]['on_error']({'code': code}))
            self.assertEqual(len(self.requests), count)
            self.assertIsNone(self.client.state['clarification'])
            self.assertTrue(self.client.state['clarification_resubmit_required'])
            self.client.state['busy'] = False
            self.client.submitTextWithProfile('Original request', 'local')
            self.assertEqual(len(self.requests), count + 1)
            self.assertNotIn('clarification_id', self.requests[-1][3]['body'])
            self.assertNotIn('option_id', self.requests[-1][3]['body'])

    def test_choice_slot_rejects_bad_shapes_extras_and_unknown_options_without_posting(self):
        self.clarify()
        count = len(self.requests)
        for raw in ('[]', 'null', '"text"', '{', '[' * 2000 + ']' * 2000,
                json.dumps({'clarification_id': CLARIFICATION_ID}),
                json.dumps({'clarification_id': CLARIFICATION_ID, 'option_id': 'opt_' + 'c' * 12}),
                json.dumps({'clarification_id': CLARIFICATION_ID, 'option_id': OPTION_ID, 'label': 'Do not send labels'}),
                json.dumps({'clarification_id': CLARIFICATION_ID, 'reply': 'x' * 501})):
            self.client.submitClarificationChoiceWithProfile('Original request', raw, 'local')
            self.assertEqual(len(self.requests), count)
            self.assertEqual(self.client.state['error']['code'], 'clarification_invalid')

    def test_plan_post_edit_conflict_and_run_restore_retain_only_matching_facts(self):
        self.client.confirmTask()
        self.requests[-1][2]({'plan': self.plan, 'readiness': self.plan['readiness'], 'plan_facts': self.facts()})
        self.assertEqual(self.client.state['plan_facts'], self.facts())
        updated = deepcopy(self.plan)
        updated['plan_revision'] += 1
        self.client.editPlan(json.dumps({'score_min': .6}))
        self.requests[-1][2]({'plan': updated, 'readiness': updated['readiness'], 'plan_facts': self.facts(updated, 0)})
        self.assertEqual(self.client.state['plan_facts']['excluded_references'], 0)
        latest = deepcopy(updated)
        latest['plan_revision'] += 1
        self.client._latest_plan_after_conflict({'latest_revision': latest['plan_revision']})
        self.assertEqual(self.requests[-1][0], 'GET')
        self.assertTrue(self.requests[-1][1].endswith('?revision=' + str(latest['plan_revision'])))
        self.requests[-1][2]({'plan': latest, 'plan_facts': self.facts(latest, 4)})
        self.assertEqual(self.client.state['plan_facts']['excluded_references'], 4)
        run = {'task_id': self.task['task_id'], 'plan_id': self.plan['plan_id'], 'plan_revision': self.plan['plan_revision'],
               'input_ids': [self.task['inputs'][0]['input_id']]}
        self.client._restore_documents(run, self.client._epoch)
        restored = next(row for row in reversed(self.requests) if row[1].startswith('/api/v1/plans/'))
        restored[2]({'plan': self.plan, 'plan_facts': self.facts(count=1)})
        self.assertEqual(self.client.state['plan_facts'], self.facts(count=1))
        self.client.state['busy'] = False
        self.client.resetDraft()
        self.assertNotIn('plan_facts', self.client.state)

    def test_absent_facts_present_unknown_zero_and_mismatch_remain_distinct(self):
        for facts in (None, {}, self.facts(count=True), {**self.facts(), 'plan_revision': 99}):
            self.client._remember_plan_facts({'plan_facts': facts}, self.plan)
            self.assertIn('plan_facts', self.client.state)
            self.assertIsNone(self.client.state['plan_facts'])
        self.client._remember_plan_facts({'plan_facts': self.facts(count=0)}, self.plan)
        self.assertEqual(self.client.state['plan_facts']['excluded_references'], 0)
        self.client._remember_plan_facts({}, self.plan)
        self.assertNotIn('plan_facts', self.client.state)
        self.client._remember_plan_facts({'plan_facts': None}, None)
        self.assertIsNone(self.client.state['plan_facts'])


if __name__ == '__main__':
    unittest.main()
