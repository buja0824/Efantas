"""Guided re-selection keeps a local workspace; changed connections still replace it.

These tests use the real controller with a thin window, never a server, renderer,
user profile, camera, installer, or model.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "workspace_reuse_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import inspect
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('workspace_host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class WorkspaceReuseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def fixture(self):
        controller = host.WorkspaceController(self.app, Path('/tmp/unused-workspace-reuse'))
        self.addCleanup(controller.deleteLater)
        origin = 'http://127.0.0.1:9876'
        permissions = {name: name in ('allow_search', 'allow_model_deploy')
                       for name in inspect.signature(host.PreviewWindow.__init__).parameters
                       if name.startswith('allow_')}
        profile = {'method': 'local', 'origin': origin, 'name': 'Synthetic local server',
                   'device': 'desktop', 'wording': 'simple'}
        setup = SimpleNamespace(phase='connecting', message='', set_message=Mock(), refresh=Mock())
        photo = SimpleNamespace(draft={'requestText': 'Synthetic unsent request'},
                                state={'input': {'input_id': 'synthetic-input'}},
                                consent={'capture': True})
        source = SimpleNamespace(selection={'source_id': 'synthetic-source'})
        window = SimpleNamespace(closed=False, transport_failed=False,
            api_client=SimpleNamespace(origin=origin, identity=origin, running=True, transport_available=True),
            connection_client=SimpleNamespace(state='ready'), connection_profile=profile,
            connection_transport=None, connection_permissions=permissions, control_client=None,
            source_client=source, photo_tasks=photo, setup_client=setup,
            page=SimpleNamespace(runJavaScript=Mock()), connection_blocker=Mock(return_value=''),
            reconnect_available=lambda: False, setEnabled=Mock(),
            inline_module=SimpleNamespace(information=Mock()))
        controller.window = window
        options = {**permissions, 'api_url': origin, 'connection_profile': copy.deepcopy(profile), 'setup_route': True}
        return controller, window, options

    def dispatch(self, controller, options, before_callback=None):
        callbacks = []
        with patch.object(host.QTimer, 'singleShot', side_effect=lambda _delay, callback: callbacks.append(callback)):
            controller.guided_connect(options)
        self.assertEqual(len(callbacks), 1)
        self.assertTrue(controller.changing)
        if before_callback:
            before_callback()
        callbacks[0]()

    def test_same_local_connection_preserves_clients_draft_selection_and_consent(self):
        controller, window, options = self.fixture()
        preserved = (window.api_client, window.photo_tasks, window.photo_tasks.draft,
                     window.photo_tasks.state, window.photo_tasks.consent, window.source_client,
                     window.source_client.selection, window.page)
        values = copy.deepcopy((window.photo_tasks.draft, window.photo_tasks.state,
                                window.photo_tasks.consent, window.source_client.selection))
        with patch.object(controller, '_replace') as replace:
            self.dispatch(controller, options)
        replace.assert_not_called()
        self.assertIs(controller.window, window)
        self.assertFalse(controller.changing)
        self.assertFalse(window.closed)
        current = (window.api_client, window.photo_tasks, window.photo_tasks.draft,
                   window.photo_tasks.state, window.photo_tasks.consent, window.source_client,
                   window.source_client.selection, window.page)
        self.assertTrue(all(before is after for before, after in zip(preserved, current)))
        self.assertEqual(values, (window.photo_tasks.draft, window.photo_tasks.state,
                                  window.photo_tasks.consent, window.source_client.selection))
        self.assertEqual(window.setup_client.phase, 'ready')
        self.assertEqual(window.setup_client.set_message.call_args.args[0], 'connected')
        window.setup_client.refresh.assert_called_once_with()
        window.page.runJavaScript.assert_called_once_with("location.hash='photo-tasks';")

    def test_source_selection_intent_only_navigates_without_opening_capture(self):
        for route, source in ((False, False), (True, False), (False, True)):
            with self.subTest(setup_route=route, choose_source=source):
                controller, window, options = self.fixture()
                options.update(setup_route=route, choose_source=source)
                with patch.object(controller, '_replace') as replace:
                    self.dispatch(controller, options)
                replace.assert_not_called()
                self.assertEqual(window.page.runJavaScript.call_count, int(route or source))

    def test_every_permission_change_uses_existing_replacement(self):
        controller, window, options = self.fixture()
        for name, value in window.connection_permissions.items():
            with self.subTest(permission=name):
                controller.changing = False
                changed = {**options, name: not value}
                with patch.object(controller, '_replace') as replace:
                    self.dispatch(controller, changed)
                replace.assert_called_once_with(changed)
        window.page.runJavaScript.assert_not_called()

    def test_omitted_disabled_permissions_keep_the_same_effective_permissions(self):
        controller, _window, options = self.fixture()
        options = {name: value for name, value in options.items() if not name.startswith('allow_') or value}
        with patch.object(controller, '_replace') as replace:
            self.dispatch(controller, options)
        replace.assert_not_called()

    def test_changed_or_unhealthy_connections_never_take_the_fast_path(self):
        cases = {
            'changed_origin': lambda w, o: o.update(api_url='http://127.0.0.1:9877'),
            'changed_identity': lambda w, o: o['connection_profile'].update(origin='http://127.0.0.1:9877'),
            'changed_method': lambda w, o: o['connection_profile'].update(method='forwarded'),
            'ssh_profile': lambda w, o: o['connection_profile'].update(method='ssh'),
            'direct_draft': lambda w, o: o['connection_profile'].update(method='direct'),
            'invalid_profile': lambda w, o: o.update(connection_profile=[]),
            'missing_profile': lambda w, o: o.pop('connection_profile'),
            'old_identity_mismatch': lambda w, o: setattr(w.api_client, 'identity', 'another-server'),
            'old_method_forwarded': lambda w, o: w.connection_profile.update(method='forwarded'),
            'old_profile_missing': lambda w, o: setattr(w, 'connection_profile', None),
            'api_stopped': lambda w, o: setattr(w.api_client, 'running', False),
            'transport_unavailable': lambda w, o: setattr(w.api_client, 'transport_available', False),
            'transport_failed': lambda w, o: setattr(w, 'transport_failed', True),
            'connection_offline': lambda w, o: setattr(w.connection_client, 'state', 'offline'),
            'owned_transport': lambda w, o: setattr(w, 'connection_transport', object()),
            'new_transport': lambda w, o: o.update(connection_transport=object()),
            'sample_control': lambda w, o: setattr(w, 'control_client', object()),
            'sample_session': lambda w, o: o.update(sample_session='synthetic-session'),
            'restore_session': lambda w, o: o.update(restore_session='synthetic-session'),
            'preview': lambda w, o: o.update(welcome=True),
            'no_source_bridge': lambda w, o: setattr(w, 'source_client', None),
            'no_api': lambda w, o: setattr(w, 'api_client', None),
            'new_permission': lambda w, o: o.update(allow_new_action=True),
            'non_boolean_permission': lambda w, o: o.update(allow_search=1),
            'different_constructor_option': lambda w, o: o.update(save_picker=object()),
        }
        for name, change in cases.items():
            with self.subTest(case=name):
                controller, window, options = self.fixture()
                change(window, options)
                with patch.object(controller, '_replace') as replace:
                    self.dispatch(controller, options)
                replace.assert_called_once_with(options)
                window.page.runJavaScript.assert_not_called()
                window.setup_client.refresh.assert_not_called()

    def test_existing_pending_guard_runs_before_scheduling(self):
        controller, window, options = self.fixture()
        window.connection_blocker.return_value = 'Synthetic pending command'
        with patch.object(host.QTimer, 'singleShot') as timer, patch.object(controller, '_replace') as replace:
            controller.guided_connect(options)
        timer.assert_not_called()
        replace.assert_not_called()
        self.assertFalse(controller.changing)
        self.assertEqual(window.setup_client.phase, 'error')
        self.assertEqual(window.setup_client.message, 'Synthetic pending command')
        window.setup_client.refresh.assert_called_once_with()

    def test_pending_request_that_starts_after_scheduling_is_still_blocked(self):
        controller, window, options = self.fixture()
        self.dispatch(controller, options,
                      lambda: setattr(window.connection_blocker, 'return_value', 'Synthetic late command'))
        self.assertIs(controller.window, window)
        self.assertFalse(window.closed)
        self.assertFalse(controller.changing)
        window.inline_module.information.assert_called_once_with(window, _KO["text_f9e784ffb56b"], 'Synthetic late command')
        self.assertEqual(window.setup_client.phase, 'error')
        self.assertEqual(window.setup_client.message, 'Synthetic late command')
        window.setup_client.refresh.assert_called_once()
        window.page.runJavaScript.assert_not_called()
        window.setup_client.set_message.assert_not_called()

    def test_connection_changes_after_scheduling_use_existing_replacement(self):
        controller, window, options = self.fixture()
        with patch.object(controller, '_replace') as replace:
            self.dispatch(controller, options, lambda: setattr(window, 'transport_failed', True))
        replace.assert_called_once_with(options)
        window.page.runJavaScript.assert_not_called()

    def test_closed_window_after_scheduling_uses_existing_cleanup(self):
        controller, window, options = self.fixture()
        self.dispatch(controller, options, lambda: setattr(window, 'closed', True))
        self.assertIs(controller.window, window)
        self.assertFalse(controller.changing)
        window.page.runJavaScript.assert_not_called()


if __name__ == '__main__':
    unittest.main()
