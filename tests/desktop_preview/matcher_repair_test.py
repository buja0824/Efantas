"""Missing matcher files use fresh native repair proof, never a renderer bypass."""
import copy
import json
import unittest
from PySide6.QtCore import QCoreApplication
import model_deploy_test as baseline


class MissingMatcherRepairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    setUp = baseline.DeployTest.setUp
    answer = baseline.DeployTest.answer
    capabilities = baseline.DeployTest.capabilities

    def prepare(self):
        self.device['chain']['layers']['attribute_matcher']['card_id'] = 'hf:test/new'
        self.data.update(source=baseline.mod.source(self.device), setup_repair=True)
        self.config = {'requested': {'revision': baseline.mod.revision(self.data['source'])}}
        self.client.prepare(json.dumps(self.data)); self.capabilities()

    def setup(self, **changes):
        row = {'id': 'attribute_matcher', 'state': 'missing', 'model': {'card_id': 'hf:test/new'},
               'how': {'kind': 'deploy', 'method': 'POST', 'path': '/api/device/deploy',
                       'body': {'layer': 'matcher', 'card': 'hf:test/new'}}}
        row.update(changes)
        return {'api_version': 'efantas.api/v0', 'server_instance_id': self.sid, 'data': {'items': [row]}}

    def finish_plan(self, setup=None):
        self.answer('/api/v1/setup', setup or self.setup())
        self.answer('/api/device', self.device); self.answer('/api/device/config', self.config); self.capabilities()

    def test_missing_matcher_reviews_and_rechecks_before_one_explicit_post(self):
        self.prepare(); self.finish_plan()
        self.assertEqual(self.client.review['mode'], 'repair')
        self.assertFalse(any(call[0] == 'POST' for call in self.calls))
        self.client.submit(self.client.review['token']); self.capabilities(); self.finish_plan()
        posts = [call for call in self.calls if call[0] == 'POST']
        self.assertEqual(len(posts), 1); self.assertEqual(posts[0][2]['layer'], 'matcher')
        self.assertEqual(posts[0][2]['expected_server_instance_id'], self.sid)
        self.assertNotIn('setup_repair', posts[0][2]); self.assertNotIn('_setup_repair_verified', posts[0][2])
        self.assertEqual(sum(call[1] == '/api/v1/setup' for call in self.calls), 2)

    def test_missing_matcher_repair_rejects_changed_readiness_card_or_how_before_post(self):
        for field in ('ready', 'card', 'method', 'path', 'body', 'sid'):
            self.prepare(); packet = self.setup()
            row = packet['data']['items'][0]
            if field == 'ready': row['state'] = 'ready'
            if field == 'card': row['model']['card_id'] = 'hf:fixture/other'
            if field == 'method': row['how']['method'] = 'GET'
            if field == 'path': row['how']['path'] = '/api/unrelated'
            if field == 'body': row['how']['body']['layer'] = 'verifier'
            if field == 'sid': packet['server_instance_id'] = 'other_sid'
            self.answer('/api/v1/setup', packet)
            self.assertEqual(self.client.state['outcome'], 'rejected', field)
            self.assertFalse(any(call[0] == 'POST' for call in self.calls), field)

    def test_missing_matcher_that_becomes_ready_after_review_cannot_submit(self):
        self.prepare(); self.finish_plan(); self.client.submit(self.client.review['token']); self.capabilities()
        self.answer('/api/v1/setup', self.setup(state='ready'))
        self.assertEqual(self.client.state['outcome'], 'rejected')
        self.assertFalse(any(call[0] == 'POST' for call in self.calls))


if __name__ == '__main__': unittest.main()
