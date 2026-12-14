"""Registration receipt identity and durable write boundary; no server requests."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication
from registration_api_test import draft, prepared, payload
from registration_api import RegistrationClient, interpret_registration


class RegistrationControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-registration-control-')
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'pending.json'
        self.read = SimpleNamespace(origin='http://127.0.0.1:8792', running=True, connection='ready', refresh=lambda: None)
        self.command = {'command_id': 'a' * 32, 'card_id': 'hf:sample/model', 'license_tier': 'production'}
        self.success = {**self.command, 'ok': True, 'created': True, 'card_revision': 'revision', 'command_tracked': True}

    def client(self, path=True):
        client = RegistrationClient(self.read, journal_path=self.path if path else None)
        self.addCleanup(client.close)
        client.prepared = (payload(draft()), prepared(payload(draft())))
        return client

    def test_only_matching_direct_or_recorded_success_finishes_registration(self):
        self.assertEqual(interpret_registration(200, self.success, True, self.command)['outcome'], 'saved')
        recorded = {**self.success, 'kind': 'register_model', 'state': 'done', 'saved': True}
        self.assertEqual(interpret_registration(200, recorded, True, self.command, True)['outcome'], 'saved')
        for change in ({'card_id': 'hf:other/model'}, {'kind': 'deploy'}, {'command_id': 'b'*32},
                       {'license_tier': 'blocked'}, {'created': False}, {'command_tracked': False}, {'card_revision': None}):
            with self.subTest(change=change):
                self.assertTrue(interpret_registration(200, {**recorded, **change}, True, self.command, True)['unresolved'])
        self.assertTrue(interpret_registration(200, self.success, True, self.command, True)['unresolved'])

    def test_rejected_is_not_unknown_but_missing_or_failed_record_stays_unresolved(self):
        record = {**self.command, 'kind': 'register_model', 'state': 'rejected', 'saved': False, 'retryable': True}
        for status, lookup in ((409, False), (200, True)):
            self.assertEqual(interpret_registration(status, record, True, self.command, lookup)['outcome'], 'rejected')
        for status, value in ((404, {'state': 'unknown'}), (500, {**record, 'state': 'failed', 'saved': 'unknown'}), (200, {'ok': True})):
            self.assertTrue(interpret_registration(status, value, True, self.command, True)['unresolved'])
        running = {**record, 'state': 'in_progress'}
        self.assertEqual(interpret_registration(202, running, True, self.command)['outcome'], 'in_progress')

    def test_readonly_stale_or_existing_preparation_cannot_submit(self):
        raw = json.dumps({'draft': draft(), 'prepare_token': 'token'})
        client = self.client(False)
        with patch.object(client, '_command_request') as request:
            client.submit(raw)
            request.assert_not_called()
        client = self.client()
        with patch.object(client, '_command_request') as request:
            client.submit(json.dumps({'draft': {**draft(), 'note': 'edited'}, 'prepare_token': 'token'}))
            client.prepared[1]['exists'] = True
            client.submit(raw)
            request.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_journal_written_before_single_post_contains_no_token_and_reopen_only_queries(self):
        client = self.client()
        calls = []
        def request(method, path, body, lookup):
            calls.append((method, path))
            self.assertTrue(self.path.exists())
            self.assertEqual(body['on_exists'], 'reject')
            self.assertEqual(body['command_id'], json.loads(self.path.read_text())['command']['command_id'])
        raw = json.dumps({'draft': draft(), 'prepare_token': 'token'})
        with patch.object(client, '_command_request', request):
            client.submit(raw)
            client.submit(raw)
        self.assertEqual(calls, [('POST', '/api/models/registration')])
        self.assertNotIn('prepare_token', self.path.read_text())
        client.close()
        reopened = self.client()
        with patch.object(reopened, '_command_request') as query:
            reopened.refresh()
            self.assertEqual(query.call_args.args[0], 'GET')
            self.assertTrue(query.call_args.args[1].startswith('/api/device/command/'))

    def test_failed_journal_write_never_sends(self):
        client = self.client()
        with patch('registration_api.os.replace', side_effect=OSError('unwritable')), patch.object(client, '_command_request') as request:
            client.submit(json.dumps({'draft': draft(), 'prepare_token': 'token'}))
            request.assert_not_called()
        self.assertFalse(client.unresolved)
        self.assertEqual(client.command_state['outcome'], 'rejected')

    def test_foreign_or_broken_journal_blocks_new_registration(self):
        for record in ('{broken', json.dumps({'schema': 1, 'origin': 'http://localhost:8793', 'command': self.command})):
            self.path.write_text(record)
            client = self.client()
            self.assertTrue(client.journal_error)
            with patch.object(client, '_command_request') as request:
                client.submit(json.dumps({'draft': draft(), 'prepare_token': 'token'}))
                client.refresh()
                request.assert_not_called()


if __name__ == '__main__':
    unittest.main()
