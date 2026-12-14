"""Keep native notice scopes tied to valid, effective model selections."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "notice_native_test.json").read_text(encoding="utf-8")
)

import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qt_test_isolation import isolate_qt_paths

_storage = tempfile.TemporaryDirectory(prefix='efantas-notice-native-')
isolate_qt_paths(_storage.name)
import task_extensions_model_registration_test as registration
import task_extensions as ext

BEFORE = {'version': 'fixture-v1', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
          'license': 'AGPL-3.0', 'file_license': None,
          'target': {'hf_id': 'fixture/native-notice', 'revision': 'fixture-revision', 'file': 'default.onnx'},
          'text': _KO["text_253069ecd8d5"]}
AFTER = {**BEFORE, 'file_license': 'AGPL-3.0+', 'text': 'Synthetic post-download notice'}
FILE_NOTICE = {**AFTER, 'target': {'sha256': 'a' * 64}}


def ack(notice):
    return {'version': notice['version'], 'target': copy.deepcopy(notice['target']),
            'text_sha256': hashlib.sha256(notice['text'].encode('utf-8')).hexdigest()}


class NativeNoticeScopeTest(unittest.TestCase):
    def fixture(self):
        fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        fixture.async_mode = False
        fixture.photos.state['capabilities'] = {'model_library': {'license_notice': {'ack': {'forms': ['object', 'list']}}}}
        fixture.bridge.state.update(concept='pothole', candidates=[{
            'card_id': 'hf:fixture/native-notice', 'source': 'hf', 'format': 'onnx', 'runnable': True,
            'revision': 'fixture-revision', 'onnx': {'file': 'default.onnx'},
            'license_notice': copy.deepcopy(BEFORE)}])
        return fixture

    def request(self, *, file='default.onnx', complete=False):
        value = {'card_id': 'hf:fixture/native-notice', 'concept': 'pothole',
                 'consent': {'download': True, BEFORE['consent_key']: [ack(BEFORE), ack(AFTER)] if complete else ack(BEFORE)}}
        if file is not None: value['file'] = file
        return value

    def learn_hf_notices(self, fixture, *, file='default.onnx'):
        fixture.error = {'code': 'consent_required', 'message': AFTER['text'],
                         'details': {'consent_key': AFTER['consent_key'], 'notice': copy.deepcopy(AFTER)}}
        fixture.bridge.installModel(json.dumps(self.request(file=file))); fixture.finish()
        self.assertEqual(len(fixture.posts()), 1)
        self.assertEqual(fixture.bridge.state['model_review']['notices'], [BEFORE, AFTER])
        return (copy.deepcopy(fixture.bridge._model_scope), copy.deepcopy(fixture.bridge._model_notices),
                copy.deepcopy(fixture.bridge.state['model_review']))

    def assert_preserved(self, fixture, saved):
        self.assertEqual((fixture.bridge._model_scope, fixture.bridge._model_notices,
                          fixture.bridge.state['model_review']), saved)
        self.assertEqual(fixture.bridge.state['error']['code'], 'invalid_install')
        self.assertEqual(len(fixture.posts()), 1)

    def test_omitted_and_explicit_default_file_keep_post_download_notice_required(self):
        for first, retry in (('default.onnx', None), (None, 'default.onnx'), (None, None)):
            with self.subTest(first=first, retry=retry):
                fixture = self.fixture(); saved = self.learn_hf_notices(fixture, file=first)
                fixture.bridge.installModel(json.dumps(self.request(file=retry))); registration.APP.processEvents()
                self.assert_preserved(fixture, saved)
                # A complete explicit acknowledgment still works without a new search.
                fixture.error = None
                fixture.bridge.installModel(json.dumps(self.request(file=retry, complete=True))); fixture.finish()
                self.assertEqual(len(fixture.posts()), 2)
                self.assertEqual(fixture.posts()[-1][2]['consent'][BEFORE['consent_key']], [ack(BEFORE), ack(AFTER)])
                self.assertEqual(fixture.posts()[-1][2]['file'], 'default.onnx')

    def test_invalid_other_file_label_map_does_not_discard_previous_hf_notices(self):
        fixture = self.fixture(); saved = self.learn_hf_notices(fixture)
        invalid = self.request(file='other.onnx')
        invalid['consent'] = {'download': True}  # This file has no known card notice.
        invalid['label_map'] = {'LABEL_0': 'person'}
        fixture.bridge.installModel(json.dumps(invalid)); registration.APP.processEvents()
        self.assert_preserved(fixture, saved)
        fixture.error = None
        fixture.bridge.installModel(json.dumps(self.request(complete=True))); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)

    def test_invalid_server_relative_path_does_not_discard_previous_hf_notices(self):
        fixture = self.fixture(); saved = self.learn_hf_notices(fixture)
        fixture.bridge.registerServerModel(json.dumps({'path': 'models/other.onnx', 'concept': 'pothole',
                                                      'consent': {'register': True}}))
        registration.APP.processEvents(); self.assert_preserved(fixture, saved)
        fixture.error = None
        fixture.bridge.installModel(json.dumps(self.request(complete=True))); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)

    def test_invalid_hf_file_and_missing_ack_do_not_discard_server_file_notice(self):
        fixture = self.fixture()
        value = {'path': '/fixture/model.onnx', 'concept': 'pothole', 'consent': {'register': True}}
        fixture.error = {'code': 'consent_required', 'message': FILE_NOTICE['text'],
                         'details': {'consent_key': FILE_NOTICE['consent_key'], 'notice': copy.deepcopy(FILE_NOTICE)}}
        fixture.bridge.registerServerModel(json.dumps(value)); fixture.finish()
        saved = (copy.deepcopy(fixture.bridge._model_scope), copy.deepcopy(fixture.bridge._model_notices),
                 copy.deepcopy(fixture.bridge.state['model_review']))
        for invalid in (self.request(file='other.bin'), self.request()):
            with self.subTest(file=invalid.get('file')):
                invalid['consent'] = {'download': True}
                fixture.bridge.installModel(json.dumps(invalid)); registration.APP.processEvents()
                self.assert_preserved(fixture, saved)
        fixture.error = None
        value['consent'][FILE_NOTICE['consent_key']] = ack(FILE_NOTICE)
        fixture.bridge.registerServerModel(json.dumps(value)); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.posts()[-1][2]['consent'][FILE_NOTICE['consent_key']], ack(FILE_NOTICE))

    def test_valid_new_file_still_changes_scope_without_reusing_old_ack(self):
        fixture = self.fixture(); self.learn_hf_notices(fixture)
        other_notice = copy.deepcopy(BEFORE); other_notice['target']['file'] = 'other.onnx'
        fixture.error = {'code': 'consent_required', 'message': other_notice['text'],
                         'details': {'consent_key': other_notice['consent_key'], 'notice': copy.deepcopy(other_notice)}}
        other = self.request(file='other.onnx'); other['consent'] = {'download': True}
        fixture.bridge.installModel(json.dumps(other)); fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.bridge._model_scope[-2], 'other.onnx')
        self.assertEqual(fixture.bridge.state['model_review']['notices'], [other_notice])
        fixture.error = None; other['consent'][other_notice['consent_key']] = ack(other_notice)
        fixture.bridge.installModel(json.dumps(other)); fixture.finish()
        self.assertEqual(len(fixture.posts()), 3)
        self.assertEqual(fixture.posts()[-1][2]['consent'][other_notice['consent_key']], ack(other_notice))


if __name__ == '__main__': unittest.main()
