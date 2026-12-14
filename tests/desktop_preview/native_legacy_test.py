"""Native legacy adapters keep codes authoritative and diagnostics unchanged."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtCore import QByteArray, QCoreApplication, QObject, Signal
from PySide6.QtNetwork import QNetworkReply
from deploy.desktop_preview import assistant_protocol, connection_api, connection_transport, preview_errors


_KO = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'ko' / 'native_legacy.json').read_text(encoding='utf-8'))
LANGUAGES = ('ko', 'en', None)


class Probe(QObject):
    finished = Signal(bool, str, object)

    def cancel(self):
        pass


class NativeLegacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        previous = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', previous)

    def client(self, probe=None):
        client = connection_api.ConnectionClient({'method': 'local'}, 'http://127.0.0.1:19876', probe or Probe())
        self.addCleanup(client.close)
        self.addCleanup(client.deleteLater)
        self.published = []
        client.stateChanged.connect(lambda raw: self.published.append(json.loads(raw)))
        return client

    def test_codeless_legacy_marker_keeps_original_diagnostic_in_every_language(self):
        raw = 'Original prefix: ' + _KO['preview.llm_unreachable'] + ' <script>& detail'
        packet = {'error': raw, 'unrelated': {'original': True}}
        original = copy.deepcopy(packet)
        for language in LANGUAGES:
            with self.subTest(language=language):
                self.app.setProperty('efantas_app_language', language)
                for status in (502, 400, None):
                    result = preview_errors.classify(status, packet)
                    self.assertTrue(result['llm_connection_error'])
                    self.assertEqual(result['message_key'], 'prompt.native.preview_llm_unreachable')
                    self.assertEqual(result['message'], preview_errors._locale.text(result['message_key']))
                    self.assertEqual(result['preview_error']['message'], raw)
                    self.assertFalse(result['preview_error']['code_present'])
        self.assertEqual(packet, original)

    def test_every_known_code_requires_its_exact_http_status(self):
        raw = _KO['preview.llm_unreachable'] + ' Original diagnostic'
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for code, (http, key, _) in preview_errors.GUIDANCE.items():
                for status in (http, 200, http + 1, float(http), str(http), True, None):
                    with self.subTest(language=language, code=code, status=status):
                        packet = {'code': code, 'error': raw}
                        result = preview_errors.classify(status, packet)
                        matches = type(status) is int and status == http
                        self.assertEqual(result['message_key'], 'prompt.native.' + (key if matches else 'preview_failed'))
                        self.assertEqual(result['llm_connection_error'], matches and code == 'llm_unreachable')
                        self.assertEqual(result['preview_error']['message'], raw)
                        self.assertTrue(result['preview_error']['code_present'])
                        self.assertEqual(result['preview_error']['code'], code)
                        self.assertEqual(packet, {'code': code, 'error': raw})

    def test_present_unknown_or_malformed_code_never_uses_legacy_prose(self):
        raw = _KO['preview.llm_unreachable']
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for code in (None, '', 'future_code', 'INVALID', 'x' * 65, [], {}, False, 0):
                with self.subTest(language=language, code=code):
                    packet = {'code': code, 'error': raw}
                    original = copy.deepcopy(packet)
                    result = preview_errors.classify(502, packet)
                    self.assertEqual(result['message_key'], 'prompt.native.preview_failed')
                    self.assertFalse(result['llm_connection_error'])
                    self.assertTrue(result['preview_error']['code_present'])
                    self.assertEqual(result['preview_error']['message'], raw)
                    self.assertEqual(packet, original)

    def test_missing_empty_or_invalid_legacy_marker_cannot_match_any_error(self):
        for marker in (None, '', ' ', [], {}, False, 0):
            with self.subTest(marker=marker), patch.object(preview_errors._locale, 'legacy_text', return_value=marker):
                for raw in (_KO['preview.llm_unreachable'], 'Unknown server diagnostic'):
                    result = preview_errors.classify(502, {'error': raw})
                    self.assertFalse(result['llm_connection_error'])
                    self.assertIsNone(result['message_key'])
                    self.assertEqual(result['message'], raw)
                result = preview_errors.classify(502, {'code': 'llm_unreachable', 'error': 'Raw'})
                self.assertTrue(result['llm_connection_error'])

    def test_codeless_unknown_and_malformed_errors_are_not_rewritten(self):
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for raw in ('Unknown server diagnostic <script>&', 'The LLM backend cannot be reached', '', None, True, [], {}):
                with self.subTest(language=language, raw=raw):
                    result = preview_errors.classify(502, {'error': raw})
                    self.assertFalse(result['llm_connection_error'])
                    self.assertEqual(result['preview_error']['message'], raw if isinstance(raw, str) else None)
                    if isinstance(raw, str) and raw:
                        self.assertIsNone(result['message_key'])
                        self.assertEqual(result['message'], raw)
                    else:
                        self.assertEqual(result['message_key'], 'prompt.native.preview_failed')

    def test_context_preserves_only_existing_stable_and_three_legacy_statuses(self):
        statuses = ['idle', 'waiting', 'ready', 'running', 'starting', 'stopped', 'paused',
                    'failed', 'cancelled', 'cancelling', 'succeeded', 'unknown']
        statuses += [_KO['assistant.task_status.' + key] for key in ('none', 'running', 'stopped')]
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for status in statuses:
                with self.subTest(language=language, status=status):
                    raw = {'page': 'home', 'mode': 'api', 'connected': True, 'task_status': status}
                    self.assertEqual(assistant_protocol.context(json.dumps(raw)), raw)

    def test_context_rejects_arbitrary_display_or_user_statuses(self):
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for status in (None, '', ' ', [], {}, False, 0, 'Searching', 'Stopped', 'No task',
                           _KO['assistant.task_status.running'] + ' extra', ' ' + _KO['assistant.task_status.stopped']):
                with self.subTest(language=language, status=status):
                    value = assistant_protocol.context(json.dumps({'task_status': status, 'private': 'user-authored'}))
                    self.assertNotIn('task_status', value)
                    self.assertNotIn('private', value)

    def test_missing_or_invalid_legacy_status_never_widens_context_whitelist(self):
        for legacy in (None, '', ' ', [], {}, False, 0):
            with self.subTest(legacy=legacy), patch.object(assistant_protocol._locale, 'legacy_text', return_value=legacy):
                for status in (_KO['assistant.task_status.running'], '', ' '):
                    self.assertNotIn('task_status', assistant_protocol.context(json.dumps({'task_status': status})))
                self.assertEqual(assistant_protocol.context(json.dumps({'task_status': 'running'}))['task_status'], 'running')

    def test_probe_boolean_is_authoritative_for_current_legacy_and_unknown_messages(self):
        client = self.client()
        health = {'mode': 'sample', 'device': {'host': 'original-host', 'last_ok_at': 'original-time',
                                             'last_error': _KO['preview.llm_unreachable']}, 'original_extra': [1, 2]}
        original = copy.deepcopy(health)
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            messages = [_KO['probe_ok'], _KO['probe_failed'], 'Unknown original probe diagnostic <script>&', '',
                        connection_api._locale.text('connection.native.dialog.probe_ok'),
                        connection_api._locale.text('connection.native.dialog.probe_failed')]
            for ok in (True, False):
                for message in messages:
                    with self.subTest(language=language, ok=ok, message=message):
                        client.received(ok, message, health)
                        value = self.published[-1]
                        self.assertIs(value['checked'], ok)
                        self.assertEqual(value['message_key'], 'connection.native.dialog.probe_' + ('ok' if ok else 'failed'))
                        self.assertEqual(value['message'], message)
                        self.assertEqual(value['health_keys'], {})
                        if ok:
                            self.assertEqual(value['health'], {'mode': 'sample', 'device_host': 'original-host',
                                             'last_ok_at': 'original-time', 'last_error': health['device']['last_error']})
                        else:
                            self.assertIsNone(value['health'])
        self.assertEqual(health, original)

    def test_unknown_probe_result_never_becomes_checked_or_reuses_old_health(self):
        client = self.client()
        for result in (None, 'true', 'false', 1, 0, [], {}):
            with self.subTest(result=result):
                client.received(True, 'Prior success', {'mode': 'sample'})
                client.received(result, _KO['probe_ok'], {'mode': 'claimed-success'})
                value = self.published[-1]
                self.assertFalse(value['checked'])
                self.assertFalse(value['busy'])
                self.assertIsNone(value['message_key'])
                self.assertIsNone(value['health'])
                self.assertEqual(value['health_keys'], {})
                self.assertEqual(value['message'], _KO['probe_ok'])

    def test_probe_missing_or_malformed_health_retains_existing_unknown_hints(self):
        client = self.client()
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for health in (None, [], '', {}, {'device': None}, {'device': []}):
                with self.subTest(language=language, health=health):
                    client.received(True, 'Original response', health)
                    value = self.published[-1]
                    self.assertTrue(value['checked'])
                    self.assertEqual(value['health_keys'], {'mode': 'connection_view.health_unknown',
                                     'device_host': 'connection_view.health_unknown', 'last_ok_at': 'connection_view.health_no_record'})
                    self.assertEqual(value['health']['mode'], connection_api._locale.text('setup.model.no_info'))
                    self.assertEqual(value['health']['last_error'], '')
                    client.received(False, 'Original failure', health)
                    self.assertIsNone(self.published[-1]['health'])

    def test_closed_connection_ignores_probe_and_lost_diagnostics_remain_original(self):
        client = self.client()
        raw = _KO['preview.llm_unreachable'] + ' <original>'
        client.lost(raw)
        original = copy.deepcopy(self.published)
        client.received(True, _KO['probe_ok'], {'mode': 'sample'})
        self.assertEqual(self.published, original)
        self.assertEqual(self.published[-1]['message'], raw)
        self.assertIsNone(self.published[-1]['message_key'])

    def test_actual_probe_validates_payload_before_client_selects_a_key(self):
        class Reply(QObject):
            readyRead = Signal()
            finished = Signal()

            def __init__(self, payload, status, error):
                super().__init__()
                self.body = json.dumps(payload).encode()
                self.status, self.network_error = status, error

            def isOpen(self): return True
            def error(self): return self.network_error
            def attribute(self, _): return self.status
            def abort(self): pass
            def readAll(self):
                value, self.body = self.body, b''
                return QByteArray(value)

        class Network(QObject):
            def setProxy(self, _): pass
            def get(self, request):
                self.request = request
                self.reply = Reply(*self.variant)
                return self.reply

        good = {'service': 'efantas-ops-web', 'ok': True, 'mode': 'sample', 'device': {'last_error': _KO['preview.llm_unreachable']}}
        no_error = QNetworkReply.NetworkError.NoError
        variants = [(good, 200, no_error, True), (good, 503, no_error, False),
                    (good, 200, QNetworkReply.NetworkError.ConnectionRefusedError, False),
                    ({**good, 'ok': False}, 200, no_error, False),
                    ({**good, 'ok': 1}, 200, no_error, False),
                    ({**good, 'service': 'other-service'}, 200, no_error, False),
                    ([], 200, no_error, False)]
        for language in LANGUAGES:
            self.app.setProperty('efantas_app_language', language)
            for payload, status, error, expected in variants:
                with self.subTest(language=language, status=status, expected=expected), patch.object(connection_transport, 'QNetworkAccessManager', Network):
                    probe = connection_transport.HealthProbe()
                    client = self.client(probe)
                    probe.network.variant = payload, status, error
                    result = []
                    probe.finished.connect(lambda *values: result.append(values))
                    probe.start(client.origin)
                    probe.network.reply.finished.emit()
                    value = self.published[-1]
                    self.assertIs(result[0][0], expected)
                    self.assertIs(value['checked'], expected)
                    key = 'connection.native.dialog.probe_' + ('ok' if expected else 'failed')
                    self.assertEqual(value['message_key'], key)
                    self.assertEqual(value['message'], connection_api._locale.text(key))
                    self.assertEqual(value['message'], result[0][1])
                    self.assertEqual(result[0][2], payload if expected else {})
                    self.assertEqual(probe.network.request.url().path(), '/api/health')
                    probe.deleteLater()


if __name__ == '__main__':
    unittest.main()
