"""Detector engine preparation requires fresh native proof at review and submit.

No model, runner, server process or production device is used here. Responses
are complete synthetic native request callbacks, not calls into server logic.
"""
import copy
import json
import unittest
from PySide6.QtCore import QCoreApplication
import model_deploy_test as baseline

mod = baseline.mod


class DetectorRepairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    setUp = baseline.DeployTest.setUp
    answer = baseline.DeployTest.answer
    capabilities = baseline.DeployTest.capabilities
    answer_plan = baseline.DeployTest.answer_plan
    prepare_review = baseline.DeployTest.prepare_review

    def detector(self, current=True):
        self.device = baseline.device()
        self.device['layers_available']['detector'] = 'primary detection'
        self.device['cards'][0].update(family='rtdetr', adapter='rtdetr', license='apache-2.0',
                                       provenance={'revision': 'a' * 40})
        if current:
            self.device['chain']['chain_names'].insert(0, 'detector')
            self.device['chain']['layers']['detector'] = {
                'card_id': 'hf:test/new', 'type': 'detect', 'engine': 'missing.engine', 'enabled': True}
        self.config = {'requested': {'revision': mod.revision(mod.source(self.device))}}
        self.data = {'action': 'deploy', 'layer': 'detector', 'card': 'hf:test/new',
                     'source': mod.source(self.device), 'card_source': copy.deepcopy(self.device['cards'][0]),
                     'setup_repair': True}

    def setup(self, sid=None, state='missing'):
        return {'api_version': 'efantas.api/v0', 'server_instance_id': sid or self.sid,
                'data': {'items': [{'id': 'detector', 'state': state,
                                   'model': {'card_id': 'hf:test/new', 'license': 'apache-2.0'},
                                   'how': {'kind': 'deploy', 'method': 'POST', 'path': '/api/device/deploy',
                                           'body': {'layer': 'detector', 'card': 'hf:test/new'}}}]}}

    def test_same_detector_has_no_write_until_explicit_confirmation_and_rechecks_setup(self):
        self.detector(); self.client.setup_server_sid = lambda: self.sid
        self.prepare_review(repair=True)
        self.assertEqual(self.client.review['mode'], 'repair')
        self.assertEqual(self.client.review['current']['card_id'], self.data['card'])
        self.assertEqual(self.client.review['card_source']['license'], 'apache-2.0')
        self.assertEqual(self.client.review['card_source']['provenance']['revision'], 'a' * 40)
        self.assertFalse(any(call[0] == 'POST' for call in self.calls))
        self.client.submit('not-the-reviewed-token')
        self.assertFalse(any(call[0] == 'POST' for call in self.calls))
        self.client.submit(self.client.review['token']); self.answer_plan(repair=True)
        posts = [call for call in self.calls if call[0] == 'POST']
        self.assertEqual(len(posts), 1); self.assertEqual(posts[0][1], '/api/device/deploy')
        self.assertEqual(set(posts[0][2]), {'layer', 'card', 'expected_revision', 'command_id', 'expected_server_instance_id'})
        self.assertEqual(posts[0][2]['layer'], 'detector')
        self.assertEqual(sum(call[1] == '/api/v1/setup' for call in self.calls), 2)
        # One uncertain command is never a reason to replay a second deploy.
        count = len(self.calls); self.client.prepare(json.dumps(self.data))
        self.assertEqual(len(self.calls), count)

    def test_fresh_detector_remains_add_and_different_configured_card_remains_replace(self):
        for current, expected in ((False, 'add'), (True, 'replace')):
            self.detector(current=current)
            if current:
                self.device['chain']['layers']['detector']['card_id'] = 'hf:test/old'
                self.data['source'] = mod.source(self.device)
                self.config = {'requested': {'revision': mod.revision(self.data['source'])}}
            self.prepare_review(repair=True)
            self.assertEqual(self.client.review['mode'], expected)
            self.assertFalse(any(call[0] == 'POST' for call in self.calls))

    def test_legacy_hf_detector_identity_allows_only_proven_repair(self):
        self.detector()
        self.device['chain']['layers']['detector'].pop('card_id')
        self.device['chain']['layers']['detector']['hf_id'] = 'test/new'
        self.data['source'] = mod.source(self.device)
        self.config = {'requested': {'revision': mod.revision(self.data['source'])}}
        self.prepare_review(repair=True)
        self.assertEqual(self.client.review['mode'], 'repair')
        self.assertFalse(any(call[0] == 'POST' for call in self.calls))

    def test_stale_ready_foreign_wrong_card_ambiguous_or_malformed_setup_has_no_write(self):
        self.detector()
        changes = [lambda p: p.update(server_instance_id='foreign'),
                   lambda p: p['data']['items'][0].update(state='ready'),
                   lambda p: p['data']['items'][0].update(state='incomplete'),
                   lambda p: p['data']['items'][0]['model'].update(card_id='hf:test/other'),
                   lambda p: p['data']['items'][0]['how']['body'].update(layer='detector2'),
                   lambda p: p['data']['items'][0]['how'].update(path='/api/unrelated'),
                   lambda p: p['data']['items'][0]['how'].update(method='GET'),
                   lambda p: p['data']['items'][0]['how'].update(kind='command'),
                   lambda p: p['data']['items'].append(copy.deepcopy(p['data']['items'][0])),
                   lambda p: p['data']['items'].append(None),
                   lambda p: p['data'].update(items={}),
                   lambda p: p['data']['items'][0].update(model=None)]
        for change in changes:
            self.client.prepare(json.dumps(self.data)); self.capabilities()
            packet = self.setup(); change(packet); self.answer('/api/v1/setup', packet)
            self.assertEqual(self.client.state['outcome'], 'rejected')
            self.assertFalse(self.client.busy)
            self.assertFalse(any(call[0] == 'POST' for call in self.calls))

    def test_final_click_cannot_reuse_changed_license_revision_configuration_or_readiness(self):
        for field in ('license', 'revision', 'config', 'ready', 'sid'):
            self.detector(); self.prepare_review(repair=True)
            self.client.submit(self.client.review['token'])
            if field == 'sid':
                self.capabilities('replacement_sid')
            else:
                self.capabilities()
                if field == 'ready': self.answer('/api/v1/setup', self.setup(state='ready'))
                else:
                    self.answer('/api/v1/setup', self.setup())
                    if field == 'license': self.device['cards'][0]['license'] = 'changed-license'
                    if field == 'revision': self.device['cards'][0]['provenance']['revision'] = 'b' * 40
                    if field == 'config':
                        self.device['chain']['layers']['detector']['engine'] = 'changed.engine'
                        self.config = {'requested': {'revision': mod.revision(mod.source(self.device))}}
                    self.answer('/api/device', self.device); self.answer('/api/device/config', self.config)
            self.assertEqual(self.client.state['outcome'], 'rejected', field)
            self.assertFalse(any(call[0] == 'POST' for call in self.calls), field)

    def test_renderer_proof_and_unsupported_repair_slot_never_authorize_same_model(self):
        self.detector()
        forged = {**self.data, 'setup_repair': False, '_setup_repair_verified': True}
        self.client.prepare(json.dumps(forged)); self.capabilities()
        self.answer('/api/device', self.device); self.answer('/api/device/config', self.config)
        self.assertEqual(self.client.state['outcome'], 'rejected')
        for layer in ('detector2', 'verifier', 'edge_llm', 'unknown'):
            self.client.prepare(json.dumps({**self.data, 'layer': layer}))
            self.assertEqual(self.client.state['outcome'], 'rejected')
        self.assertFalse(any(call[0] == 'POST' for call in self.calls))


if __name__ == '__main__': unittest.main()
