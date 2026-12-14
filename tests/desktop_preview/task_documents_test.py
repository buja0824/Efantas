"""Offline app inspection preserves contract meaning without running a model."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_documents_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / 'contracts/v0'
spec = importlib.util.spec_from_file_location('task_documents', ROOT / 'deploy/desktop_preview/task_documents.py')
documents = importlib.util.module_from_spec(spec)
spec.loader.exec_module(documents)


class TaskDocumentTests(unittest.TestCase):
    def setUp(self):
        self.reader = documents.TaskDocumentReader(CONTRACTS)

    def fixture(self, name):
        return json.loads((CONTRACTS / 'examples' / name).read_text(encoding='utf-8'))

    def inspect(self, value):
        return self.reader.inspect(json.dumps(value, ensure_ascii=False))

    def test_index_and_every_synthetic_example_are_usable_offline(self):
        with mock.patch('socket.create_connection', side_effect=AssertionError('network forbidden')):
            listing = self.reader.examples()
            self.assertTrue(listing['ok'])
            manifest = json.loads((CONTRACTS / 'examples/index.json').read_text())
            self.assertEqual([x['id'] for x in listing['examples']], [x['path'] for x in manifest['fixtures']])
            for entry in listing['examples']:
                with self.subTest(example=entry['id']):
                    result = self.reader.openExample(entry['id'])
                    self.assertTrue(result['ok'], result)
                    self.assertEqual(result['kind'], entry['kind'])
                    self.assertEqual(result['document'], self.fixture(entry['id']))
                    self.assertEqual(result['source'], {'kind': 'example', 'label': entry['id'], 'synthetic': True})
                    self.assertEqual(result['validation'], {'schema': result['document']['spec_version'], 'structural_only': True})

    def test_completed_video_handoff_records_fit_bounded_reader(self):
        responses = json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']
        for name in ('runs.track_selected', 'runs.identity_video'):
            value = responses[name]['body']['data']['run']
            self.assertTrue(self.inspect(value)['ok'], name)
        value['result']['data']['unrecognized_live_field'] = True
        self.assertEqual(self.inspect(value)['error']['code'], 'schema_validation_failed')

    def test_new_handoff_notes_are_outside_envelopes(self):
        responses = json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']
        def check(value):
            if isinstance(value, dict):
                self.assertNotIn('_example_note', value)
                for child in value.values(): check(child)
            elif isinstance(value, list):
                for child in value: check(child)
        for name, response in responses.items():
            with self.subTest(name=name):
                if response.get('body_kind') == 'image/jpeg':
                    self.assertIn('response_headers', response)
                    self.assertNotIn('body', response)
                else:
                    check(response.get('body'))
        value = responses['runs.identity_video']['body']['data']['run']
        value['result']['data']['_example_note'] = 'not allowed on wire'
        self.assertEqual(self.inspect(value)['error']['code'], 'schema_validation_failed')

    def test_pasted_document_has_no_claim_of_real_or_synthetic_provenance(self):
        result = self.inspect(self.fixture('people.run.json'))
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['source'], {'kind': 'paste', 'label': _KO["text_db9eccfc214f"]})
        self.assertTrue(result['validation']['structural_only'])

    def test_successful_zero_count_and_unknown_ocr_are_preserved(self):
        zero = self.inspect(self.fixture('people_zero.run.json'))
        self.assertTrue(zero['ok'], zero)
        self.assertEqual(zero['document']['result']['data']['items'][0]['value'], 0)
        self.assertEqual(zero['document']['state'], 'succeeded')
        unreadable = self.inspect(self.fixture('unreadable.data.json'))
        self.assertTrue(unreadable['ok'], unreadable)
        text = next(item for item in unreadable['document']['items'] if item['kind'] == 'text')
        self.assertIsNone(text['text'])
        self.assertEqual(text['status'], 'unreadable')
        predicate = next(item for item in unreadable['document']['items'] if item['kind'] == 'predicate')
        self.assertEqual(predicate['value'], 'unknown')
        text.pop('reason_code')
        self.assertEqual(self.inspect(unreadable['document'])['error']['code'], 'schema_validation_failed')

    def test_cancelling_cancelled_and_interrupted_remain_distinct(self):
        for name, state in [('cancelling.run.json', 'cancelling'), ('cancelled.run.json', 'cancelled'), ('interrupted.run.json', 'interrupted')]:
            with self.subTest(state=state):
                result = self.inspect(self.fixture(name))
                self.assertTrue(result['ok'], result)
                self.assertEqual(result['document']['state'], state)

    def test_partial_result_cannot_claim_completion(self):
        value = self.fixture('cancelling.run.json')
        value['result'] = self.fixture('people_zero.run.json')['result']
        self.assertEqual(self.inspect(value)['error']['code'], 'schema_validation_failed')
        value['result']['complete'] = False
        result = self.inspect(value)
        self.assertTrue(result['ok'], result)
        self.assertFalse(result['document']['result']['complete'])

    def test_schema_errors_include_paths_and_bounded_details(self):
        value = self.fixture('people.task.json')
        value['action'] = 'guess'
        for n in range(100):
            value['unknown_' + str(n)] = 'x'
        result = self.inspect(value)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['code'], 'schema_validation_failed')
        self.assertTrue(any('action' in detail['path'] for detail in result['error']['details']))
        self.assertLessEqual(len(result['error']['details']), documents.MAX_ERRORS)
        self.assertTrue(all(len(detail['message']) <= 320 for detail in result['error']['details']))

    def test_date_time_and_uri_formats_are_always_validated(self):
        value = self.fixture('people.run.json')
        for invalid in ('2026-99-99T00:00:00Z', '2026-10-08T00:00:00', 'yesterday'):
            value['created_at'] = invalid
            self.assertEqual(self.inspect(value)['error']['code'], 'schema_validation_failed')
        plan = self.fixture('people.plan.json')
        plan['licenses'][0]['evidence'] = [{'url': 'not a uri', 'description': _KO["text_c7dc1bd3fcc5"]}]
        self.assertEqual(self.inspect(plan)['error']['code'], 'schema_validation_failed')
        plan['licenses'][0]['evidence'][0]['url'] = 'https://example.invalid/license'
        self.assertTrue(self.inspect(plan)['ok'])

    def test_bad_json_duplicate_keys_and_unsupported_versions_are_rejected(self):
        for text in ('{', '{"x":NaN}', '{"x":1e999}', '{"x":1,"x":2}', '{"x":Infinity}', '{"x":"\\ud800"}', '{"\\udfff":0}'):
            with self.subTest(text=text):
                self.assertEqual(self.reader.inspect(text)['error']['code'], 'invalid_json')
        for value in ({}, {'spec_version': 'efantas.task/v1'}, {'spec_version': []}):
            self.assertEqual(self.inspect(value)['error']['code'], 'unsupported_version')
        self.assertEqual(self.reader.inspect('[]')['error']['code'], 'invalid_document')

    def test_byte_depth_and_node_limits_apply_before_schema_validation(self):
        self.assertEqual(self.reader.inspect(' ' * (documents.MAX_BYTES + 1))['error']['code'], 'too_large')
        self.assertEqual(self.reader.inspect(_KO["text_64ee5293d31b"] * (documents.MAX_BYTES // 2))['error']['code'], 'too_large')
        deep = '[' * (documents.MAX_DEPTH + 1) + '0' + ']' * (documents.MAX_DEPTH + 1)
        self.assertEqual(self.reader.inspect(deep)['error']['code'], 'too_complex')
        self.assertEqual(self.inspect([0] * documents.MAX_NODES)['error']['code'], 'too_complex')
        # Brackets and escaped quotes in natural-language text are not nesting.
        value = self.fixture('people.task.json')
        value['request'] = ('[\\"' * 100) + _KO["text_84a7aade8a82"]
        self.assertTrue(self.inspect(value)['ok'])

    def test_recursive_invalid_conditions_have_a_budget_and_do_not_poison_next_check(self):
        value = self.fixture('outfit.task.json')
        expression = {'op': 'invalid', 'condition_id': 'beanie'}
        for _ in range(9):
            expression = {'op': 'all', 'args': [expression, expression]}
        value['match']['expr'] = expression
        # This legal-sized invalid tree previously spent over a minute inside
        # recursive oneOf errors. Budget exhaustion is not a semantic verdict.
        started = time.monotonic()
        result = self.inspect(value)
        self.assertEqual(result['error']['code'], 'too_complex')
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertTrue(self.inspect(self.fixture('people.task.json'))['ok'])

    def test_budget_guards_large_single_keyword_pairwise_comparisons(self):
        value = self.fixture('people.run.json')
        value['input_ids'] = [{'not_an_id': n} for n in range(300)]
        result = self.inspect(value)
        self.assertEqual(result['error']['code'], 'too_complex')

    def test_example_ids_are_exact_manifest_entries(self):
        for name in ('../task.schema.json', '/etc/passwd', 'index.json', 'missing.json', 'people.task.json/..', 'people.task.json\\..'):
            with self.subTest(name=name):
                self.assertEqual(self.reader.openExample(name)['error']['code'], 'unknown_example')

    def test_block_parameter_schema_references_are_inert_data(self):
        value = self.fixture('detect.block.json')
        value['params_schema'] = {'$ref': 'https://invalid.example/private', '$schema': 'https://invalid.example/schema'}
        with mock.patch('socket.create_connection', side_effect=AssertionError('network forbidden')):
            result = self.inspect(value)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['document']['params_schema'], value['params_schema'])

    def test_unknown_shared_schema_references_cannot_fetch_network(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'contracts'
            shutil.copytree(CONTRACTS, path)
            schema = json.loads((path / 'task.schema.json').read_text())
            schema['properties']['request'] = {'$ref': 'https://invalid.example/schema'}
            (path / 'task.schema.json').write_text(json.dumps(schema))
            reader = documents.TaskDocumentReader(path)
            with mock.patch('socket.create_connection', side_effect=AssertionError('network forbidden')) as network:
                result = reader.inspect(json.dumps(self.fixture('people.task.json')))
            self.assertEqual(result['error']['code'], 'validation_unavailable')
            network.assert_not_called()

    def test_missing_assets_and_dependencies_return_actionable_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = documents.TaskDocumentReader(temp)
            self.assertEqual(missing.examples()['error']['code'], 'assets_unavailable')
            self.assertEqual(missing.inspect(json.dumps(self.fixture('people.task.json')))['error']['code'], 'assets_unavailable')
        with mock.patch.object(documents, '_load_validation_dependencies', side_effect=ImportError):
            result = self.inspect(self.fixture('people.task.json'))
        self.assertEqual(result['error']['code'], 'dependency_unavailable')
        self.assertIn('requirements.txt', result['error']['message'])

    def test_manifest_cannot_escape_root_or_read_unlisted_documents(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'contracts'
            shutil.copytree(CONTRACTS, path)
            (path / 'examples/unlisted.json').write_text(json.dumps(self.fixture('people.task.json')))
            reader = documents.TaskDocumentReader(path)
            self.assertEqual(reader.openExample('unlisted.json')['error']['code'], 'unknown_example')
            index = path / 'examples/index.json'
            manifest = json.loads(index.read_text())
            manifest['fixtures'][0]['path'] = '../../private.json'
            index.write_text(json.dumps(manifest))
            self.assertEqual(reader.examples()['error']['code'], 'assets_unavailable')

    def test_frozen_resources_are_resolved_inside_bundle(self):
        with mock.patch.object(documents.sys, 'frozen', True, create=True), mock.patch.object(documents.sys, '_MEIPASS', '/example/bundle', create=True):
            self.assertEqual(documents.contract_directory(), Path('/example/bundle/contract-v0'))

    @unittest.skipIf(documents.TaskDocuments is None, 'PySide6 is optional for pure reader tests')
    def test_qt_slots_return_json_envelopes(self):
        bridge = documents.TaskDocuments(contract_root=CONTRACTS)
        self.assertTrue(json.loads(bridge.examples())['ok'])
        self.assertTrue(json.loads(bridge.openExample('people.task.json'))['ok'])
        self.assertTrue(json.loads(bridge.inspect(json.dumps(self.fixture('people_zero.run.json'))))['ok'])


if __name__ == '__main__':
    unittest.main()
