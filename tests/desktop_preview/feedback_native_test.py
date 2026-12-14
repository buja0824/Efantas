"""Feedback writes are opt-in, bounded and tied to the reviewed report."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "feedback_native_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('feedback', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/feedback_api.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FeedbackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.read = Mock(origin='http://127.0.0.1:12345', running=True)
        self.client = module.FeedbackClient(self.read)
        self.client._post = Mock()
        self.addCleanup(self.client.close)
        self.event = {'id': 9002, 'query_id': 'q', 'camera': 'cam', 'ts': 123.0, 'origin': {'session': None}}
        self.body = {'event_id': '9002', 'verdict': 'false_positive', 'reason': _KO["text_c656310c4e88"], 'by': _KO["text_1ac6e422b7dc"],
                     'reference': ['9002', 'q', 'cam', 123, ''], 'previous': None}

    def complete_read(self, event=None):
        callback = self.read._get.call_args.args[1]
        callback(True, json.dumps({'events': [event or self.event]}).encode(), 200)

    def test_double_click_sends_one_pinned_request(self):
        self.client.submit(json.dumps(self.body))
        self.client.submit(json.dumps(self.body))
        self.assertEqual(self.read._get.call_count, 1)
        self.complete_read()
        self.client._post.assert_called_once_with('9002', {k: self.body[k] for k in ('verdict', 'reason', 'by')})

    def test_reused_id_or_changed_feedback_rejects_before_post(self):
        for event in ({**self.event, 'query_id': 'other'}, {**self.event, 'feedback': {'verdict': 'unsure'}}):
            self.client.submit(json.dumps(self.body))
            self.complete_read(event)
            self.assertEqual(self.client.states['9002']['status'], 'rejected')
        self.client._post.assert_not_called()

    def test_matching_existing_opinion_does_not_append_again(self):
        previous = {k: self.body[k] for k in ('verdict', 'reason', 'by')}
        self.client.submit(json.dumps({**self.body, 'previous': previous}))
        self.complete_read({**self.event, 'feedback': previous})
        self.assertEqual(self.client.states['9002']['status'], 'unchanged')
        self.client._post.assert_not_called()

    def test_lost_or_wrong_response_stays_unknown_without_retry(self):
        body = {k: self.body[k] for k in ('verdict', 'reason', 'by')}
        for status, value, ok in [(None, None, False), (500, {}, False), (200, {'ok': True, 'event_id': 1}, True)]:
            self.client._result('9002', body, status, value, ok)
            self.client.refresh()
            self.assertEqual(self.client.states['9002']['status'], 'unknown')
        self.client._post.assert_not_called()

    def test_acknowledgement_and_rejection_remain_per_event(self):
        body = {k: self.body[k] for k in ('verdict', 'reason', 'by')}
        self.client._result('9002', body, 200, {'ok': True, 'event_id': 9002, 'verdict': 'false_positive', 'linked_to_session': False}, True)
        self.client._result('9001', body, 404, {}, False)
        self.assertEqual(self.client.states['9002']['status'], 'saved')
        self.assertFalse(self.client.states['9002']['linked'])
        self.assertEqual(self.client.states['9001']['status'], 'rejected')

    def test_invalid_fields_and_closed_client_cannot_send(self):
        for patch in ({'event_id': '../deploy'}, {'verdict': 'approved'}, {'reason': 'x'*1001}, {'by': ''}):
            self.client.submit(json.dumps({**self.body, **patch}))
        self.read._get.assert_not_called()
        self.client.submit(json.dumps(self.body))
        self.client.close()
        self.complete_read()
        self.client._post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
