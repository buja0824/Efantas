"""Card-specific read lifecycle, URI encoding and stale response isolation."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication

spec = importlib.util.spec_from_file_location('read_api', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/read_api.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PromotionTransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.client = module.ReadApiClient('http://127.0.0.1:12345')
        self.client.running = True
        self.calls, self.received = [], []
        def get(path, finished=None, **kwargs):
            reply = Mock()
            self.calls.append((path, finished, reply))
            return reply
        self.client._get = get
        self.client.promotionReady.connect(lambda raw: self.received.append(json.loads(raw)))
        self.addCleanup(self.client.stop)

    def test_hidden_and_duplicate_reads_and_encoded_card_path(self):
        self.client._read_promotion()
        self.assertFalse(self.calls)
        self.client.watchPromotion('hf:org/model?x#y')
        self.client._read_promotion()
        self.assertEqual([c[0] for c in self.calls], ['/api/promotion/hf%3Aorg%2Fmodel%3Fx%23y'])

    def test_a_b_a_navigation_discards_old_a_response_and_preserves_current_reply(self):
        self.client.watchPromotion('hf:a')
        old_callback, old_reply = self.calls[-1][1:]
        self.client.watchPromotion('hf:b')
        self.client.watchPromotion('hf:a')
        current = self.calls[-1][2]
        old_callback(True, b'{"card_id":"hf:a"}', 200)
        self.assertFalse(self.received)
        old_reply.abort.assert_called_once()
        self.assertIs(self.client.promotion_reply, current)
        self.calls[-1][1](True, b'{"card_id":"hf:a"}', 200)
        self.assertEqual(self.received[-1]['cardId'], 'hf:a')

    def test_failures_and_wrong_card_do_not_become_ready(self):
        self.client.watchPromotion('hf:a')
        for ok, body, status, expected in [(False, b'{}', 404, 'unavailable'), (False, b'{}', 501, 'unsupported'),
                (False, b'{}', 403, 'denied'), (False, b'{}', 500, 'offline'),
                (True, b'{"card_id":"hf:b"}', 200, 'invalid'), (True, b'[]', 200, 'invalid')]:
            self.calls[-1][1](ok, body, status)
            self.assertEqual(self.received[-1]['status'], expected)
            self.assertIsNone(self.received[-1]['data'])
            self.client._read_promotion()

    def test_close_stop_and_invalid_path_cancel_without_delivering_stale_data(self):
        self.client.watchPromotion('hf:a')
        callback = self.calls[-1][1]
        self.client.watchPromotion('')
        callback(True, b'{"card_id":"hf:a"}', 200)
        for value in ['../health', 'hf:a/../health', 'bad\ncard', 'x' * 513]:
            self.client.watchPromotion(value)
        self.assertEqual(len(self.calls), 1)
        self.client.watchPromotion('hf:a')
        callback = self.calls[-1][1]
        self.client.stop()
        callback(True, b'{"card_id":"hf:a"}', 200)
        self.assertFalse(self.received)


if __name__ == '__main__':
    unittest.main()
