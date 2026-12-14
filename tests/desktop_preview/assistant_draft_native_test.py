"""Native draft identifiers isolate windows and permissions without exposing secrets."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('draft_native_'+name, ROOT/'deploy/desktop_preview'/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


native, protocol = load('assistant_api'), load('assistant_protocol')


class Mcp(QObject):
    changed = Signal()
    status = 'not connected'
    tools = {}

    def close(self):
        pass


class DraftBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.parent = QObject()
        self.parent.chain_client = SimpleNamespace(allowSearch=False, allowStop=False, allowRestart=False,
            allowConfiguration=False, allowModelDeploy=False, allowRestore=False)
        self.parent.photo_tasks = SimpleNamespace(state={})
        self.client = native.AssistantClient(protocol, Mcp, self.parent, api_origin='http://127.0.0.1:12345')
        self.states = []
        self.client.stateChanged.connect(lambda value: self.states.append(json.loads(value)))
        self.client.publish()

    def tearDown(self):
        self.client.close()

    def state(self):
        self.client.publish()
        return self.states[-1]['draft']

    def test_refresh_keeps_scope_and_contains_no_addresses_or_keys(self):
        first = self.state()
        self.client.key = 'fixture-private-api-key'
        self.assertEqual(first, self.state())
        self.assertEqual(set(first), {'scope', 'generation', 'send_id', 'send_state'})
        self.assertRegex(first['scope'], r'^[a-f0-9]{32}$')
        self.assertNotIn('12345', json.dumps(first))
        self.assertNotIn('fixture-private-api-key', json.dumps(first))

    def test_new_native_window_does_not_inherit_scope_through_saved_settings(self):
        other = native.AssistantClient(protocol, Mcp, self.parent, api_origin=self.client.origin)
        try:
            other.restore_session(self.client.session_settings())
            self.assertNotEqual(self.client.draft_scope, other.draft_scope)
        finally:
            other.close()

    def test_connection_and_permission_changes_rotate_scope(self):
        original = self.state()['scope']
        self.client.origin = 'http://127.0.0.1:12346'
        changed = self.state()['scope']
        self.assertNotEqual(original, changed)
        self.parent.chain_client.allowSearch = True
        self.assertNotEqual(changed, self.state()['scope'])

    def test_initial_server_identity_observation_keeps_draft_but_restart_separates_it(self):
        original = self.state()['scope']
        self.parent.photo_tasks.state['server_instance_id'] = 'fixture-server-one'
        self.assertEqual(original, self.state()['scope'])
        self.parent.photo_tasks.state['server_instance_id'] = 'fixture-server-two'
        self.assertNotEqual(original, self.state()['scope'])

    def test_only_explicit_new_conversation_or_purpose_starts_new_generation(self):
        original = self.state()['generation']
        self.client.newConversation()
        self.assertEqual(original+1, self.state()['generation'])
        self.client.selectPurpose('analysis')
        self.assertEqual(original+2, self.state()['generation'])
        self.client.selectPurpose('analysis')
        self.assertEqual(original+2, self.state()['generation'])


if __name__ == '__main__':
    unittest.main()
