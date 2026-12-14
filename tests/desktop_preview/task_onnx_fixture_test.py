"""Contract regressions for the isolated ONNX HTTP fixture, with no Service import."""
import json
from pathlib import Path
import tempfile
import unittest

from task_onnx_ui_smoke import CARD, NOTICE, ONNXFixture, bound_notice_ack


class ONNXFixtureContractTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='efantas-onnx-fixture-test-')
        token = Path(self.directory.name) / 'synthetic.token'
        token.write_text('fixture_token_not_real_0123456789')
        self.fixture = ONNXFixture(b'synthetic-image-bytes', b'synthetic-image-bytes', token)
        self.body = {'card_id': CARD['card_id'], 'concept': 'pothole', 'file': 'large.onnx',
                     'consent': {'download': True}, 'command_id': 'fixture-command-1',
                     'expected_server_instance_id': self.fixture.server_id, 'async': True}

    def tearDown(self):
        self.fixture.server.server_close()
        self.directory.cleanup()

    def request(self, body=None):
        return self.fixture.dispatch('POST', '/api/v1/models/extra',
                                     {'Content-Type': 'application/json', 'Accept-Language': 'ko'},
                                     json.dumps(body or self.body).encode())

    def terminal(self, command_id='fixture-command-1'):
        target = '/api/v1/commands/' + command_id
        first_status, first = self.fixture.dispatch('GET', target, {'Accept-Language': 'ko'}, b'')
        self.assertEqual(first_status, 200)
        self.assertEqual(first['data']['command']['state'], 'started')
        status, terminal = self.fixture.dispatch('GET', target, {'Accept-Language': 'ko'}, b'')
        self.assertEqual(status, 200)
        return terminal['data']['command']

    def test_explicit_async_advertisement_preserves_default_photo_profile(self):
        status, capabilities = self.fixture.dispatch('GET', '/api/v1/capabilities', {}, b'')
        self.assertEqual(status, 200)
        self.assertEqual(capabilities['data']['commands']['async']['kinds'], ['model.install'])
        self.assertTrue(CARD['license_notice_after_download'])
        self.assertEqual(capabilities['data']['model_library']['license_notice']['ack']['forms'], ['object', 'list'])
        self.fixture.async_command_kinds = ()
        _, historical = self.fixture.dispatch('GET', '/api/v1/capabilities', {}, b'')
        self.assertEqual(historical['data'].get('commands'), self.fixture.data('capabilities').get('commands'))

    def test_labels_before_post_download_notice_and_failed_status_400(self):
        status, accepted = self.request()
        self.assertEqual(status, 202)
        self.assertTrue(accepted['data']['accepted'])
        record = self.terminal()
        self.assertEqual(record['state'], 'failed')
        self.assertEqual(record['error']['code'], 'labels_required')
        self.assertEqual(record['error']['status'], 400)
        self.assertFalse(self.fixture.detectors)

    def test_notice_follows_valid_output_class_names(self):
        self.body['labels'] = ['crack', 'pothole']
        self.request()
        record = self.terminal()
        self.assertEqual(record['error']['code'], 'consent_required')
        self.assertEqual(record['error']['status'], 400)
        self.assertEqual(record['error']['details']['notice'], NOTICE)
        self.assertEqual(record['error']['details']['labels'], self.body['labels'])

    def test_multiple_file_choice_is_checked_before_labels_or_notice(self):
        self.body.pop('file')
        self.request()
        record = self.terminal()
        self.assertEqual(record['error']['code'], 'file_required')
        self.assertEqual(record['error']['status'], 400)
        self.assertEqual(record['error']['details']['files'], CARD['onnx']['files'])

    def test_success_keeps_only_classes_selected_by_explicit_mapping(self):
        self.body.update(labels=['crack', 'pothole'], label_map={'pothole': 'pothole'})
        self.body['consent'][NOTICE['consent_key']] = bound_notice_ack()
        self.request()
        record = self.terminal()
        self.assertEqual(record['state'], 'succeeded')
        self.assertEqual(record['receipt']['detector']['classes'], ['pothole'])

    def test_wrong_label_mapping_fails_without_registering_synthetic_model(self):
        self.body.update(labels=['crack', 'pothole'], label_map={'missing': 'pothole'})
        self.body['consent'][NOTICE['consent_key']] = bound_notice_ack()
        self.request()
        record = self.terminal()
        self.assertEqual(record['error']['code'], 'bad_label_map')
        self.assertEqual(record['error']['status'], 400)
        self.assertFalse(self.fixture.detectors)

    def test_current_server_refuses_bool_wrong_version_target_hash_and_accepts_list(self):
        self.body.update(labels=['crack', 'pothole'], label_map={'pothole': 'pothole'})
        ack = bound_notice_ack()
        for index, value in enumerate((True, {**ack, 'version': 'old'}, {**ack, 'target': {**ack['target'], 'file': 'small.onnx'}},
                                        {**ack, 'text_sha256': '0' * 64})):
            with self.subTest(value=value):
                self.body['command_id'] = 'bad-ack-' + str(index)
                self.body['consent'][NOTICE['consent_key']] = value
                self.request(); record = self.terminal(self.body['command_id'])
                self.assertEqual(record['error']['code'], 'consent_required')
                self.assertFalse(self.fixture.detectors)
        self.body['command_id'] = 'bound-list-ack'
        self.body['consent'][NOTICE['consent_key']] = [ack]
        self.request(); self.assertEqual(self.terminal(self.body['command_id'])['state'], 'succeeded')

    def test_explicit_legacy_server_still_advertises_and_accepts_only_old_ack(self):
        self.fixture.bound_notices = False
        _, caps = self.fixture.dispatch('GET', '/api/v1/capabilities', {}, b'')
        self.assertNotIn('model_library', caps['data'])
        self.body.update(labels=['crack', 'pothole'], label_map={'pothole': 'pothole'})
        self.body['consent'][NOTICE['consent_key']] = True
        self.request(); self.assertEqual(self.terminal()['state'], 'succeeded')

    def test_sid_mismatch_is_409_before_any_registration_or_command_record(self):
        self.body['expected_server_instance_id'] = 'fixture-other-server'
        status, envelope = self.request()
        self.assertEqual(status, 409)
        self.assertEqual(envelope['error']['code'], 'server_instance_mismatch')
        self.assertEqual(envelope['error']['details'], {'server_instance_id': self.fixture.server_id})
        self.assertFalse(self.fixture.commands)
        self.assertFalse(self.fixture.model_posts)

    def test_server_file_normalization_and_registration_wait_for_terminal_lookup(self):
        body = {'path': '~/models/fixture.onnx', 'concept': 'red  potholes', 'command_id': 'fixture-command-1',
                'expected_server_instance_id': self.fixture.server_id, 'async': True}
        self.request(body)
        self.assertFalse(self.fixture.detectors)
        record = self.terminal()
        self.assertEqual(record['state'], 'succeeded')
        self.assertIn('red pothole', record['receipt']['detector']['classes'])
        self.assertEqual(self.fixture.server_posts[0]['path'], '~/models/fixture.onnx')
        self.assertEqual(self.fixture.detectors[0]['card_id'], 'file:0123456789abcdef')


if __name__ == '__main__':
    unittest.main()
