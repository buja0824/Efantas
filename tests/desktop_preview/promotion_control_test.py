"""Approval bodies, command recovery and fail-closed server contract negotiation."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('promotion_control', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/promotion_control.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def review():
    return {'card_id': 'hf:sample/leaf', 'revision': 'r1', 'stage': 'canary', 'approval_contract': mod.CONTRACT,
            'profile': {'id': 'p', 'name': 'Leaf', 'version': '1', 'domain': 'leaf', 'custom': {'preserve': True}},
            'candidate': {'candidate_id': 'c1'}, 'gate_g1': {'state': 'pass', 'disclosures': ['limits']},
            'gate_g2': {'decision_match': 1, 'report_reproduce': 0, 'fps_drop_pct': 0, 'ram_drift_mb': -1,
                       'conditions': [{'name': light, 'illumination': light, 'evidence_ok': True,
                                       'evidence': {'id': light, 'candidate_id': 'c1'}} for light in ('day', 'night', 'extra')]}}


def data(value=None):
    v = value or review()
    return {'card_id': v['card_id'], 'expected_revision': v['revision'], 'to': 'promoted', 'by': 'Reviewer',
            'accepted_limits': True, 'profile_fields': {k: v['profile'].get(k, '') for k in mod.PROFILE_FIELDS},
            'condition_indices': [0, 1], 'evidence_source': {k: copy.deepcopy(v[k]) for k in ('gate_g1', 'gate_g2')}}


class PromotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.reader = SimpleNamespace(origin='http://127.0.0.1:12345', running=True, refresh=Mock())
        self.path = Path(self.directory.name) / 'pending.json'
        self.client = mod.PromotionClient(self.reader, self.path)
        self.calls = []
        self.client._request = lambda method, path, body, callback: self.calls.append((method, path, body, callback))
        self.addCleanup(self.client.close)

    def send(self, record=None):
        self.client.submit(json.dumps(data(record)))
        self.calls[-1][3](200, record or review(), True)

    def test_payload_keeps_structured_profile_and_exact_server_metrics_but_selects_only_chosen_conditions(self):
        body = mod.payload(data(), review())
        self.assertEqual(body['profile']['custom'], {'preserve': True})
        self.assertEqual(body['gate_g2']['report_reproduce'], 0)
        self.assertEqual(len(body['gate_g2']['conditions']), 2)
        self.assertEqual(body['gate_g1'], review()['gate_g1'])

    def test_contract_revision_identity_and_evidence_must_match(self):
        for key, value in [('approval_contract', None), ('revision', 'r2'), ('card_id', 'other'), ('gate_g1', {'state': 'pass', 'new': True})]:
            with self.subTest(key=key):
                changed = {**review(), key: value}
                with self.assertRaises(ValueError):
                    mod.payload(data(), changed)

    def test_unsupported_server_never_receives_a_post_or_pending_journal(self):
        self.client.submit(json.dumps(data()))
        self.calls[-1][3](200, {**review(), 'approval_contract': None}, True)
        self.assertEqual([c[0] for c in self.calls], ['GET'])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.client.state['outcome'], 'rejected')

    def test_missing_or_other_candidate_evidence_and_duplicate_indices_are_rejected(self):
        for indices in [[0], [0, 0], [0, 99], [True, 1]]:
            with self.assertRaises(ValueError):
                mod.payload({**data(), 'condition_indices': indices}, review())
        changed = review()
        changed['gate_g2']['conditions'][1]['evidence']['candidate_id'] = 'other'
        with self.assertRaises(ValueError):
            mod.payload(data(changed), changed)

    def test_g1_insufficient_and_missing_acknowledgement_cannot_be_approved(self):
        changed = review()
        changed['gate_g1']['state'] = 'insufficient'
        with self.assertRaises(ValueError):
            mod.payload(data(changed), changed)
        with self.assertRaises(ValueError):
            mod.payload({**data(), 'accepted_limits': False}, review())

    def test_same_card_get_precedes_one_post_and_journal_precedes_transmission(self):
        self.send()
        self.assertEqual([c[0] for c in self.calls], ['GET', 'POST'])
        stored = json.loads(self.path.read_text())
        self.assertEqual(stored['command'], self.calls[-1][2])
        self.client.submit(json.dumps(data()))
        self.assertEqual(len(self.calls), 2)

    def test_journal_error_prevents_post(self):
        with patch.object(Path, 'write_text', side_effect=OSError('full')):
            self.send()
        self.assertEqual([c[0] for c in self.calls], ['GET'])
        self.assertEqual(self.client.state['outcome'], 'rejected')

    def test_lost_response_recovers_via_get_without_resending_post(self):
        self.send()
        self.calls[-1][3](502, {}, False)
        self.assertTrue(self.client.unresolved)
        self.client.refresh()
        self.assertTrue(self.calls[-1][1].startswith('/api/device/command/'))
        c = self.client.command
        receipt = {'command_id': c['command_id'], 'kind': 'promote', 'state': 'done', 'saved': True,
                   'card_id': c['card_id'], 'stage': c['to'], 'by': c['by'], 'ok': True,
                   'saved_revision': 'r2', 'command_tracked': True, 'revision_checked': True}
        self.calls[-1][3](200, receipt, True)
        self.assertEqual(self.client.state['outcome'], 'saved')
        self.assertFalse(self.path.exists())
        self.assertEqual(sum(c[0] == 'POST' for c in self.calls), 1)

    def test_reopening_unknown_journal_only_queries_and_404_remains_unknown(self):
        self.send()
        self.client.close()
        reopened = mod.PromotionClient(self.reader, self.path)
        self.addCleanup(reopened.close)
        calls = []
        reopened._request = lambda *args: calls.append(args)
        reopened.refresh()
        calls[-1][3](404, {'state': 'unknown', 'known': False}, False)
        reopened.submit(json.dumps(data()))
        self.assertTrue(reopened.unresolved)
        self.assertEqual([c[0] for c in calls], ['GET'])

    def test_receipts_for_other_cards_or_wrong_operation_never_clear_pending_command(self):
        command = {**mod.payload(data(), review()), 'command_id': 'a' * 32}
        for changes in [{'card_id': 'other'}, {'by': 'other'}, {'stage': 'candidate'}, {'kind': 'restore_layer'}]:
            receipt = {'ok': True, 'command_id': command['command_id'], 'card_id': command['card_id'],
                       'stage': command['to'], 'by': command['by'], 'saved_revision': 'r2',
                       'command_tracked': True, 'revision_checked': True, **changes}
            self.assertTrue(mod.interpret(200, receipt, True, command)['unresolved'])

    def test_processing_rejection_and_failed_save_remain_distinct(self):
        c = {'command_id': 'a' * 32}
        for status, fields, outcome, unresolved in [
            (202, {'state': 'in_progress', 'saved': False}, 'in_progress', True),
            (409, {'state': 'rejected', 'saved': False, 'retryable': False}, 'rejected', False),
            (500, {'state': 'failed', 'saved': 'unknown'}, 'failed', True)]:
            result = mod.interpret(status, {**c, **fields}, status < 400, c)
            self.assertEqual((result['outcome'], result['unresolved']), (outcome, unresolved))


if __name__ == '__main__':
    unittest.main()
