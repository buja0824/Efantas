"""Bind reviewed model formats and handle changed repositories over loopback HTTP."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "model_format_native_test.json").read_text(encoding="utf-8")
)

import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notice_native_test as previous
import task_extensions_model_registration_test as registration
import task_extensions as ext


class ReviewedModelFormatTest(unittest.TestCase):
    def fixture(self, *, format='onnx', async_mode=False):
        helper = previous.NativeNoticeScopeTest('test_valid_new_file_still_changes_scope_without_reusing_old_ack')
        self.addCleanup(helper.doCleanups)
        fixture = helper.fixture()
        fixture.async_mode = async_mode
        if async_mode:
            fixture.photos.state['capabilities']['commands'] = {'async': {'kinds': ['model.install']}}
        card = fixture.bridge.state['candidates'][0]
        card['format'] = format
        card.update(labels=['LABEL_0'], label_map_suggestion={'LABEL_0': 'pothole'})
        card.pop('license_notice')
        if format != 'onnx':
            card.pop('onnx')
        return fixture, card

    def request(self, card, **options):
        return {'card_id': card['card_id'], 'concept': 'pothole', 'consent': {'download': True}, **options}

    def notice(self, filename, *, revision='current-format-revision'):
        notice = copy.deepcopy(previous.AFTER)
        notice['target'].update(file=filename, revision=revision)
        notice['text'] = 'Synthetic current notice for ' + filename
        return notice

    def refused(self, fixture, card, error, **options):
        fixture.error = copy.deepcopy(error)
        fixture.bridge.installModel(json.dumps(self.request(card, **options)))
        fixture.finish()
        self.assertEqual(len(fixture.posts()), 1)
        self.assertEqual(fixture.bridge.state['error']['server_error'], error)
        self.assertFalse(fixture.bridge._journal.exists())
        self.assertFalse(fixture.bridge._uncertain)
        return fixture.bridge.state['error']

    def test_native_body_derives_known_format_and_omits_missing_or_unknown_formats(self):
        for format in ('onnx', 'safetensors', None, 'pt', '', True, ['onnx']):
            with self.subTest(format=format):
                fixture, card = self.fixture(format=format)
                if format is None:
                    card.pop('format')
                body = ext.install_body(self.request(card), [card], 'pothole', registration.SID)
                if format in ('onnx', 'safetensors'):
                    self.assertEqual(body.get('expected_format'), format)
                else:
                    self.assertNotIn('expected_format', body)

    def test_renderer_cannot_supply_even_matching_expected_format(self):
        fixture, card = self.fixture()
        for forged in ('onnx', 'safetensors', '', None, True, ['onnx'], {'format': 'onnx'}):
            with self.subTest(forged=forged), self.assertRaises(ValueError):
                ext.install_body(self.request(card, expected_format=forged), [card], 'pothole', registration.SID)
        fixture.bridge.installModel(json.dumps(self.request(card, expected_format='onnx')))
        registration.APP.processEvents()
        self.assertEqual(fixture.posts(), [])
        self.assertEqual(fixture.bridge.state['error']['code'], 'invalid_install')

    def test_server_file_body_does_not_add_reviewed_format(self):
        body = ext.file_body({'path': '/fixture/model.onnx', 'concept': 'pothole',
                              'consent': {'register': True}}, registration.SID)
        self.assertNotIn('expected_format', body)

    def test_both_formats_reach_wire_in_sync_and_async_modes(self):
        for format in ('onnx', 'safetensors'):
            for async_mode in (False, True):
                with self.subTest(format=format, async_mode=async_mode):
                    fixture, card = self.fixture(format=format, async_mode=async_mode)
                    fixture.bridge.installModel(json.dumps(self.request(card))); fixture.finish()
                    self.assertEqual(fixture.posts()[0][2].get('expected_format'), format)
                    self.assertIsNone(fixture.bridge.state['error'])
                    self.assertEqual(len(fixture.posts()), 1)

    def test_new_server_format_changed_preserves_details_and_request_locale(self):
        for format, actual in (('onnx', 'safetensors'), ('safetensors', 'onnx')):
            for async_mode in (False, True):
                with self.subTest(format=format, async_mode=async_mode):
                    fixture, card = self.fixture(format=format, async_mode=async_mode)
                    fixture.error = {'code': 'format_changed', 'message': 'Synthetic server format message.',
                                     'status': 409, 'retryable': False,
                                     'details': {'format': actual, 'revision': 'current-format-revision', 'expected_format': format}}
                    original = copy.deepcopy(fixture.error)
                    ext._locale.set_language('en')
                    fixture.bridge.installModel(json.dumps(self.request(card)))
                    ext._locale.set_language('ko'); fixture.finish()
                    error = fixture.bridge.state['error']
                    self.assertEqual(error['code'], 'format_changed')
                    self.assertEqual(error['message_key'], 'te.native.model.format_changed')
                    self.assertIn('Search for the model again', error['message'])
                    self.assertEqual(error['server_error'], original)
                    self.assertEqual(error['details'], original['details'])
                    self.assertIn(_KO["text_1ae64d9e295c"], ext._locale.text(error['message_key'], locale='ko'))
                    self.assertEqual(fixture.posts()[0][2].get('expected_format'), format)
                    fixture.bridge.checkCommand(); registration.APP.processEvents()
                    self.assertEqual(len(fixture.posts()), 1)

    def test_old_server_incompatible_notice_does_not_become_hidden_requirement(self):
        for format, selected, target in (('onnx', 'default.onnx', 'model.safetensors'),
                                         ('onnx', 'explicit.onnx', 'default.onnx'),
                                         ('safetensors', None, 'model.onnx')):
            for async_mode in (False, True):
                with self.subTest(format=format, selected=selected, target=target, async_mode=async_mode):
                    fixture, card = self.fixture(format=format, async_mode=async_mode)
                    notice = self.notice(target)
                    error = {'code': 'consent_required', 'message': notice['text'],
                             'details': {'notice': notice, 'consent_key': notice['consent_key']}}
                    shown = self.refused(fixture, card, error, **({'file': selected} if selected else {}))
                    self.assertEqual(shown['code'], 'format_changed')
                    self.assertEqual(shown['message_key'], 'te.native.model.format_changed')
                    self.assertNotIn(notice, fixture.bridge.state['model_review']['notices'])
                    self.assertEqual(fixture.bridge._model_notices, {})

    def test_old_server_onnx_only_errors_on_safetensors_request_explain_search(self):
        for code in ('file_required', 'labels_required'):
            fixture, card = self.fixture(format='safetensors')
            error = {'code': code, 'message': 'Synthetic ONNX-only error.',
                     'details': {'files': [{'file': 'current.onnx'}], 'labels': ['LABEL_0']}}
            shown = self.refused(fixture, card, error)
            self.assertEqual(shown['code'], 'format_changed')
            self.assertIn(_KO["text_1ae64d9e295c"], shown['message'])

    def test_same_format_new_revision_notice_remains_recoverable_for_actual_selection(self):
        for format, selected in (('onnx', 'explicit.onnx'), ('safetensors', 'model.safetensors')):
            fixture, card = self.fixture(format=format)
            notice = self.notice(selected)
            raw = self.request(card, **({'file': selected} if format == 'onnx' else {}))
            fixture.error = {'code': 'consent_required', 'message': notice['text'],
                             'details': {'notice': notice, 'consent_key': notice['consent_key']}}
            fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
            self.assertEqual(fixture.bridge.state['error']['code'], 'consent_required')
            self.assertEqual(fixture.bridge.state['model_review']['notices'], [notice])
            fixture.error = None
            raw['consent'][notice['consent_key']] = previous.ack(notice)
            fixture.bridge.installModel(json.dumps(raw)); fixture.finish()
            self.assertEqual(len(fixture.posts()), 2)
            self.assertEqual(fixture.posts()[-1][2]['consent'][notice['consent_key']], previous.ack(notice))
            self.assertIsNone(fixture.bridge.state['error'])

    def test_server_file_notice_and_onnx_file_required_are_not_format_changes(self):
        fixture, _card = self.fixture()
        notice = copy.deepcopy(previous.FILE_NOTICE)
        fixture.error = {'code': 'consent_required', 'message': notice['text'],
                         'details': {'notice': notice, 'consent_key': notice['consent_key']}}
        fixture.bridge.registerServerModel(json.dumps({'path': '/fixture/model.onnx', 'concept': 'pothole',
                                                       'consent': {'register': True}})); fixture.finish()
        self.assertEqual(fixture.bridge.state['error']['code'], 'consent_required')
        self.assertEqual(fixture.bridge.state['model_review']['notices'], [notice])
        fixture, card = self.fixture()
        shown = self.refused(fixture, card, {'code': 'file_required', 'message': 'Synthetic current choices.',
                                            'details': {'files': [{'file': 'current.onnx'}],
                                                        'more_files': 1, 'default_file': 'model_final.onnx'}})
        self.assertEqual(shown['code'], 'file_required')
        self.assertEqual(shown['details']['more_files'], 1)
        self.assertEqual(shown['details']['default_file'], 'model_final.onnx')

    def test_public_file_metadata_copy_preserves_null_and_does_not_alias_server_receipt(self):
        original = {'details': {'files': [], 'more_files': 0, 'default_file': None,
                                'format': 'onnx', 'revision': 'current-format-revision', 'expected_format': 'safetensors',
                                'unexpected_private': 'not exposed as UI options'}}
        details = ext.model_error_details(original)
        self.assertEqual(details, {key: value for key, value in original['details'].items()
                                  if key != 'unexpected_private'})
        details['files'].append({'file': 'changed.onnx'})
        self.assertEqual(original['details']['files'], [])


if __name__ == '__main__': unittest.main()
