"""Pin the reviewed ONNX file across a changed repository default/revision."""
import copy
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notice_native_test as previous
import task_extensions_model_registration_test as registration


class PinnedModelFileTest(unittest.TestCase):
    def fixture(self, *, files=('default.onnx', 'current.onnx')):
        helper = previous.NativeNoticeScopeTest('test_valid_new_file_still_changes_scope_without_reusing_old_ack')
        self.addCleanup(helper.doCleanups)
        fixture = helper.fixture()
        fixture.current_files = list(files)
        fixture.current_default = 'current.onnx'
        fixture.installed_files = []
        fixture.actual_selections = []
        original_handler = fixture.server.RequestHandlerClass

        def current_notice(filename):
            notice = copy.deepcopy(previous.AFTER)
            notice['target'].update(revision='current-repository-revision', file=filename)
            notice['text'] = 'Synthetic current revision terms for ' + filename
            return notice

        fixture.current_notice = current_notice

        class CurrentRepositoryHandler(original_handler):
            def do_POST(self):
                # The current repository has a different default than the search
                # card. It honors an explicit filename and only chooses its own
                # default when that field is absent.
                raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                body = json.loads(raw)
                filename = body.get('file', fixture.current_default)
                fixture.actual_selections.append(filename)
                if filename not in fixture.current_files:
                    fixture.error = {'code': 'file_required', 'message': 'Choose a current fixture file.',
                                     'details': {'files': [{'file': name} for name in fixture.current_files]}}
                else:
                    notice = current_notice(filename)
                    supplied = body.get('consent', {}).get(notice['consent_key'])
                    confirmed = previous.ack(notice) in supplied if isinstance(supplied, list) else supplied == previous.ack(notice)
                    fixture.error = None if confirmed else {
                        'code': 'consent_required', 'message': notice['text'],
                        'details': {'notice': notice, 'consent_key': notice['consent_key']}}
                    if confirmed:
                        fixture.installed_files.append(filename)
                original_input = self.rfile
                self.rfile = io.BytesIO(raw)
                try:
                    super().do_POST()
                finally:
                    self.rfile = original_input

        fixture.server.RequestHandlerClass = CurrentRepositoryHandler
        return fixture, helper

    def test_changed_repository_default_keeps_the_reviewed_file_and_current_terms(self):
        fixture, helper = self.fixture()
        raw = helper.request(file=None)
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(fixture.posts()[0][2].get('file'), 'default.onnx')
        self.assertEqual(fixture.actual_selections, ['default.onnx'])
        current = fixture.current_notice('default.onnx')
        self.assertEqual(fixture.bridge.state['model_review']['file'], 'default.onnx')
        self.assertEqual(fixture.bridge._model_scope[-2], 'default.onnx')
        self.assertEqual(fixture.bridge.state['model_review']['notices'], [current])
        self.assertEqual(fixture.bridge.state['error']['code'], 'consent_required')

        # The old search-card acknowledgment cannot authorize the new revision.
        fixture.bridge.installModel(json.dumps(raw)); registration.APP.processEvents()
        self.assertEqual(len(fixture.posts()), 1)
        self.assertEqual(fixture.bridge.state['error']['code'], 'invalid_install')
        raw['consent'][current['consent_key']] = previous.ack(current)
        fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
        self.assertEqual(fixture.posts()[-1][2].get('file'), 'default.onnx')
        self.assertEqual(fixture.installed_files, ['default.onnx'])
        self.assertIsNone(fixture.bridge.state['error'])
        self.assertIsNone(fixture.bridge.state['model_review'])

    def test_removed_reviewed_file_returns_current_choices_before_explicit_reselection(self):
        fixture, helper = self.fixture(files=('current.onnx',))
        fixture.bridge.installModel(json.dumps(helper.request(file=None))); fixture.finish()
        self.assertEqual(fixture.posts()[0][2].get('file'), 'default.onnx')
        self.assertEqual(fixture.bridge.state['error']['code'], 'file_required')
        self.assertEqual(fixture.bridge.state['error']['details']['files'], [{'file': 'current.onnx'}])
        self.assertEqual(fixture.installed_files, [])
        self.assertFalse(any(notice['target']['file'] == 'current.onnx'
                             for notice in fixture.bridge.state['model_review']['notices']))

        selected = helper.request(file='current.onnx')
        selected['consent'] = {'download': True}
        fixture.bridge.installModel(json.dumps(selected)); fixture.finish()
        current = fixture.current_notice('current.onnx')
        self.assertEqual(fixture.bridge.state['model_review']['file'], 'current.onnx')
        self.assertEqual(fixture.bridge.state['model_review']['notices'], [current])
        selected['consent'][current['consent_key']] = previous.ack(current)
        fixture.bridge.installModel(json.dumps(selected)); fixture.finish()
        self.assertEqual([post[2].get('file') for post in fixture.posts()],
                         ['default.onnx', 'current.onnx', 'current.onnx'])
        self.assertEqual(fixture.installed_files, ['current.onnx'])
        self.assertIsNone(fixture.bridge.state['error'])
        self.assertIsNone(fixture.bridge.state['model_review'])

    def test_inferred_default_uses_existing_filename_validation(self):
        for filename in ('wrong.bin', 'bad\n.onnx', 'x' * 4096 + '.onnx', 7, ''):
            with self.subTest(filename=str(filename)[:30]):
                fixture, helper = self.fixture()
                fixture.bridge.state['candidates'][0]['onnx']['file'] = filename
                fixture.bridge.state['candidates'][0].pop('license_notice')
                value = helper.request(file=None); value['consent'] = {'download': True}
                fixture.bridge.installModel(json.dumps(value)); registration.APP.processEvents()
                self.assertEqual(fixture.posts(), [])
                self.assertEqual((fixture.bridge.state['error'] or {}).get('code'), 'invalid_install')
                self.assertFalse(fixture.bridge._pending)

    def test_explicit_null_is_not_replaced_by_the_default_file(self):
        fixture, helper = self.fixture()
        value = helper.request(file=None); value['file'] = None
        fixture.bridge.installModel(json.dumps(value)); registration.APP.processEvents()
        self.assertEqual(fixture.posts(), [])
        self.assertEqual(fixture.bridge.state['error']['code'], 'invalid_install')


if __name__ == '__main__': unittest.main()
