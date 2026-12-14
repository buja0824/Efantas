"""Keep displayed model review tied to the effective native ONNX selection."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notice_native_test as previous
import task_extensions_model_registration_test as registration


class EffectiveModelReviewTest(unittest.TestCase):
    def fixture(self):
        helper = previous.NativeNoticeScopeTest('test_valid_new_file_still_changes_scope_without_reusing_old_ack')
        self.addCleanup(helper.doCleanups)
        return helper.fixture(), helper

    def test_omitted_default_file_review_keeps_pre_and_post_notices_until_both_are_acknowledged(self):
        fixture, helper = self.fixture()
        helper.learn_hf_notices(fixture, file=None)
        review = copy.deepcopy(fixture.bridge.state['model_review'])
        self.assertEqual(review['file'], 'default.onnx')
        self.assertEqual(review['file'], fixture.bridge._model_scope[-2])
        self.assertEqual(review['notices'], [previous.BEFORE, previous.AFTER])
        self.assertEqual(fixture.posts()[0][2]['file'], 'default.onnx')

        fixture.bridge.installModel(json.dumps(helper.request(file=None)))
        registration.APP.processEvents()
        self.assertEqual(len(fixture.posts()), 1)
        self.assertEqual(fixture.bridge.state['error']['code'], 'invalid_install')
        self.assertEqual(fixture.bridge.state['model_review'], review)

        fixture.error = None
        fixture.bridge.installModel(json.dumps(helper.request(file=None, complete=True)))
        fixture.finish()
        self.assertEqual(len(fixture.posts()), 2)
        self.assertEqual(fixture.posts()[-1][2]['file'], 'default.onnx')
        self.assertEqual(fixture.posts()[-1][2]['consent'][previous.BEFORE['consent_key']],
                         [previous.ack(previous.BEFORE), previous.ack(previous.AFTER)])
        self.assertIsNone(fixture.bridge.state['model_review'])
        self.assertIsNone(fixture.bridge.state['error'])
        self.assertEqual(fixture.bridge.state['detectors'][0]['card_id'], 'hf:fixture/native-notice')

    def test_explicit_file_review_uses_the_selected_file(self):
        for filename in ('default.onnx', 'other.onnx'):
            with self.subTest(filename=filename):
                fixture, helper = self.fixture()
                after = copy.deepcopy(previous.AFTER)
                after['target']['file'] = filename
                fixture.error = {'code': 'consent_required', 'message': after['text'],
                                 'details': {'notice': after, 'consent_key': after['consent_key']}}
                value = helper.request(file=filename)
                if filename != 'default.onnx':
                    value['consent'] = {'download': True}
                fixture.bridge.installModel(json.dumps(value)); fixture.finish()
                self.assertEqual(fixture.bridge.state['model_review']['file'], filename)
                self.assertEqual(fixture.bridge.state['model_review']['file'], fixture.bridge._model_scope[-2])
                self.assertEqual(fixture.posts()[0][2]['file'], filename)

    def test_missing_default_does_not_choose_a_file_from_the_candidate_list(self):
        fixture, helper = self.fixture()
        card = fixture.bridge.state['candidates'][0]
        card['onnx'] = {'files': [{'file': 'a.onnx'}, {'file': 'b.onnx'}]}
        card.pop('license_notice')
        fixture.error = {'code': 'file_required', 'message': 'Select a synthetic fixture file.',
                         'details': {'files': copy.deepcopy(card['onnx']['files'])}}
        value = helper.request(file=None); value['consent'] = {'download': True}
        fixture.bridge.installModel(json.dumps(value)); fixture.finish()
        self.assertIsNone(fixture.bridge.state['model_review']['file'])
        self.assertIsNone(fixture.bridge._model_scope[-2])
        self.assertNotIn('file', fixture.posts()[0][2])
        self.assertEqual(fixture.bridge.state['error']['code'], 'file_required')

    def test_server_file_and_transformers_reviews_preserve_absent_onnx_selection(self):
        for mode in ('file', 'safetensors'):
            with self.subTest(mode=mode):
                fixture, _helper = self.fixture()
                notice = copy.deepcopy(previous.FILE_NOTICE)
                if mode == 'file':
                    value = {'path': '/fixture/model.onnx', 'concept': 'pothole', 'consent': {'register': True}}
                    invoke = fixture.bridge.registerServerModel
                else:
                    card = fixture.bridge.state['candidates'][0]
                    card.update(format='safetensors', labels=['LABEL_0'], label_map_suggestion={'LABEL_0': 'pothole'})
                    card.pop('onnx'); card.pop('license_notice')
                    notice = copy.deepcopy(previous.AFTER)
                    notice['target']['file'] = 'model.safetensors'
                    value = {'card_id': card['card_id'], 'concept': 'pothole', 'consent': {'download': True}}
                    invoke = fixture.bridge.installModel
                fixture.error = {'code': 'consent_required', 'message': notice['text'],
                                 'details': {'notice': notice, 'consent_key': notice['consent_key']}}
                invoke(json.dumps(value)); fixture.finish()
                self.assertIsNone(fixture.bridge.state['model_review']['file'])
                self.assertNotIn('file', fixture.posts()[0][2])
                self.assertEqual(fixture.bridge.state['model_review']['mode'], 'file' if mode == 'file' else 'hf')
                self.assertEqual(fixture.bridge.state['model_review']['notices'], [notice])


if __name__ == '__main__': unittest.main()
