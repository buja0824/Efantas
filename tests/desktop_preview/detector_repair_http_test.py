"""Real native detector-repair HTTP transport against a synthetic loopback only."""
import copy
import json
import unittest
from PySide6.QtCore import QCoreApplication
import model_deploy_sid_http_test as transport


class DetectorRepairHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    stop_server = transport.DeployHttpTest.stop_server
    stop_clients = transport.DeployHttpTest.stop_clients
    settle = transport.DeployHttpTest.settle
    review = transport.DeployHttpTest.review

    def setUp(self):
        transport.DeployHttpTest.setUp(self)
        self.device['layers_available']['detector'] = 'primary detector'
        self.device['cards'][0].update(family='rtdetr', adapter='rtdetr', license='apache-2.0',
                                       provenance={'revision': 'a' * 40})
        self.device['chain']['chain_names'].insert(0, 'detector')
        self.device['chain']['layers']['detector'] = {
            'card_id': 'hf:test/new', 'engine': 'missing.engine', 'type': 'detect', 'enabled': True}
        self.data = {'action': 'deploy', 'layer': 'detector', 'card': 'hf:test/new',
                     'source': transport.mod.source(self.device), 'card_source': copy.deepcopy(self.device['cards'][0]),
                     'setup_repair': True}
        self.setup_state = 'missing'
        owner = self
        handler = self.server.RequestHandlerClass
        original_get, original_post = handler.do_GET, handler.do_POST

        def get(request):
            if request.path != '/api/v1/setup': return original_get(request)
            owner.gets.append(request.path)
            request.respond(200, {'api_version': 'efantas.api/v0', 'server_instance_id': owner.sid,
                                 'data': {'items': [{'id': 'detector', 'state': owner.setup_state,
                                                    'model': {'card_id': 'hf:test/new'},
                                                    'how': {'kind': 'deploy', 'method': 'POST', 'path': '/api/device/deploy',
                                                            'body': {'layer': 'detector', 'card': 'hf:test/new'}}}]}})

        def post(request):
            original_post(request)
            # The baseline transport fixture models matcher deployment. Keep
            # its async protocol and change only the fixture's reported slot.
            for receipt in owner.receipts.values(): receipt['result']['layer'] = 'detector'

        handler.do_GET, handler.do_POST = get, post

    def test_detector_review_rechecks_before_one_post_and_recovers_without_replay(self):
        self.review(); self.assertEqual(self.client.review['mode'], 'repair')
        self.assertEqual(self.gets.count('/api/v1/setup'), 1)
        self.client.submit(self.client.review['token'])
        self.settle(lambda: self.client.state['outcome'] == 'in_progress')
        self.assertEqual(self.gets.count('/api/v1/setup'), 2)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0][1]['layer'], 'detector')
        self.assertEqual(self.posts[0][1]['expected_server_instance_id'], self.sid)
        self.assertNotIn('setup_repair', self.posts[0][1])
        self.assertNotIn('_setup_repair_verified', self.posts[0][1])
        self.client.refresh(); self.settle(lambda: self.client.state['outcome'] == 'saved')
        self.assertEqual(len(self.posts), 1)

    def test_detector_that_became_ready_after_review_has_no_post(self):
        self.review(); self.setup_state = 'ready'; self.client.submit(self.client.review['token'])
        self.settle(lambda: not self.client.busy)
        self.assertEqual(self.client.state['outcome'], 'rejected'); self.assertEqual(self.posts, [])

    def test_changed_card_license_after_review_has_no_post(self):
        self.review(); self.device['cards'][0]['license'] = 'changed-after-review'
        self.client.submit(self.client.review['token']); self.settle(lambda: not self.client.busy)
        self.assertEqual(self.client.state['outcome'], 'rejected'); self.assertEqual(self.posts, [])


if __name__ == '__main__': unittest.main()
