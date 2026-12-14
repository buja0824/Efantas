"""Form semantics, display-only permission metadata and post-stop occupancy."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "forms_permissions_test.json").read_text(encoding="utf-8")
)

import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication
from deploy.desktop_preview import photo_tasks as photo


class FormsPermissionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(photo._app_locale.set_language, 'ko')
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.api = SimpleNamespace(origin='http://127.0.0.1:1', identity='isolated-no-network', transport_available=True)

    def client(self, **kwargs):
        client = photo.PhotoTasks(self.api, self.directory.name, **kwargs)
        self.addCleanup(client.close)
        client.state.update(connection='ready', supported=True, server_instance_id='fixture_server',
                            capabilities={'sessions': {'kinds': ['camera']}})
        return client

    def test_form_descriptions_keep_action_and_aggregation_meaning_in_both_languages(self):
        caps = {'inputs': {'kinds': ['image', 'video', 'camera', 'screen']},
                'models': [{'block': 'detect', 'concepts': ['person', 'car']}],
                'actions': {'count': {'scopes': ['frame', 'unique_tracks', 'appearances']}, 'track': {}}}
        for kind in ('video', 'camera', 'screen'):
            for action, scope in [('find', None), ('track', None), ('count', 'unique_tracks'), ('count', 'appearances')] + ([('count', 'frame')] if kind != 'video' else []):
                form = {'kind': 'video', 'target': 'car', 'action': action}
                if scope:
                    form['scope'] = scope
                generated = []
                for language in ('ko', 'en'):
                    with self.subTest(kind=kind, action=action, scope=scope, language=language):
                        photo._app_locale.set_language(language)
                        task = photo.make_task('input_1', form, caps, input_kind=kind)
                        semantic = copy.deepcopy(task)
                        semantic.pop('task_id'); semantic.pop('request'); generated.append(semantic)
                        request = task['request']
                        expected = ({'find': _KO["text_73f55ca886a1"], 'track': _KO["text_356b3aede214"], 'count': _KO["text_8895986f3b4b"]} if language == 'ko'
                                    else {'find': 'Find', 'track': 'Track', 'count': 'Count'})[action]
                        self.assertIn(expected, request)
                        if action == 'count':
                            self.assertEqual(task['aggregate']['scope'], scope)
                            measure = ({'frame': _KO["text_d568a4b56c42"], 'unique_tracks': _KO["text_2a9d70b212b4"], 'appearances': _KO["text_c436e77d9db0"]} if language == 'ko'
                                       else {'frame': 'the current frame', 'unique_tracks': 'distinct tracks', 'appearances': 'appearances'})[scope]
                            self.assertIn(measure, request)
                            if scope == 'appearances':
                                self.assertNotIn(_KO["text_2a9d70b212b4"], request)
                        if language == 'en':
                            self.assertIn('objects of type "car"', request)
                            self.assertNotRegex(request, _KO["text_f0dae71f5626"])
                        self.assertEqual(task['action'], action)
                self.assertEqual(len(generated), 2)
                self.assertEqual(generated[0], generated[1])

    def test_live_people_and_plate_appearance_descriptions_do_not_claim_distinct_tracks(self):
        caps = {'inputs': {'kinds': ['camera', 'screen']}, 'actions': {'count': {'scopes': ['appearances']}}}
        for form in ({'kind': 'people', 'scope': 'appearances'},
                     {'kind': 'plate', 'text': '7', 'action': 'count', 'scope': 'appearances'}):
            for language, expected in [('ko', _KO["text_c436e77d9db0"]), ('en', 'appearances')]:
                photo._app_locale.set_language(language)
                task = photo.make_task('input_1', form, caps, input_kind='camera')
                self.assertIn(expected, task['request'])
                self.assertEqual(task['aggregate']['scope'], 'appearances')

    def test_write_display_metadata_does_not_enable_analysis(self):
        for search, any_write in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(search=search, any_write=any_write):
                client = self.client(allow_search=search, any_write_allowed=any_write)
                state = json.loads(client.getState())
                self.assertEqual(state['any_write_allowed'], search or any_write)
                self.assertEqual(state['write_allowed'], search)
                self.assertEqual(state['can_write'], search)
                calls = []
                client._request = lambda *args, **kw: calls.append(args)
                if not search:
                    client.submitText('Do not send this request')
                    self.assertEqual(calls, [])

    def test_confirmed_stop_refreshes_source_occupancy_once_without_stopping_the_sender(self):
        client = self.client(allow_search=True)
        session = {'session_id': 'session_1', 'input_id': 'input_1', 'server_instance_id': 'fixture_server',
                   'kind': 'camera', 'source': {'device': 'stream:cam'}, 'state': 'active'}
        client.state['session'] = copy.deepcopy(session)
        calls = []
        def request(method, path, receive, **kwargs):
            calls.append((method, path))
            if method == 'POST':
                receive({'session': {**session, 'state': 'stopped'}})
        client._request = request
        client.stopSession()
        self.assertEqual(calls, [('POST', '/api/v1/sessions/session_1/stop'),
                                 ('GET', '/api/v1/sessions/sources'), ('GET', '/api/v1/sessions')])
        self.assertEqual(client.state['session']['state'], 'stopped')
        client._remember_session({**session, 'state': 'stopped'})
        self.assertEqual(len(calls), 3)

    def test_pending_stop_does_not_refresh_until_the_server_observes_termination(self):
        client = self.client(allow_search=True)
        session = {'session_id': 'session_1', 'input_id': 'input_1', 'kind': 'camera', 'state': 'active'}
        client.state['session'] = copy.deepcopy(session)
        calls = []
        client._request = lambda method, path, receive, **kwargs: calls.append((method, path))
        client._remember_session({**session, 'state': 'stalled'})
        self.assertEqual(calls, [])
        client._remember_session({**session, 'state': 'failed'})
        self.assertEqual(calls, [('GET', '/api/v1/sessions/sources'), ('GET', '/api/v1/sessions')])

    def test_post_stop_refresh_replaces_an_inflight_read_with_pre_stop_occupancy(self):
        client = self.client(allow_search=True)
        pending = Mock()
        calls, guards = [], []
        def request(method, path, receive, **kwargs):
            self.assertNotIn('session-sources', client._requests)
            calls.append((method, path))
            if path.endswith('/sources'):
                guards.append(kwargs['response_guard'])
        client._request = request
        client.refreshSessionSources()
        self.assertTrue(guards[0]())
        client._requests['session-sources'] = pending
        pending.abort.side_effect = lambda: self.assertFalse(guards[0]())
        client.refreshSessionSources(after_stop=True)
        pending.abort.assert_called_once_with()
        self.assertFalse(guards[0]()); self.assertTrue(guards[1]())
        self.assertEqual(calls, [('GET', '/api/v1/sessions/sources'), ('GET', '/api/v1/sessions')] * 2)


if __name__ == '__main__':
    unittest.main()
