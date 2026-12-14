"""Native copy changes preserve Korean review data and language-independent commands."""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_analysis_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / 'fixtures/ko/native_analysis.json'
APP = QCoreApplication.instance() or QCoreApplication([])


def module(name, root=ROOT):
    spec = importlib.util.spec_from_file_location('efantas_test_' + name, root/'deploy/desktop_preview'/(name+'.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def sample_plan(planner, *, locale=None):
    catalog = {'domains': [{'domain': 'garden', 'version': '1', 'display_name': {'ko': _KO["text_d5c971809d22"]},
        'targets': {'leaf': {'display_name': {'ko': _KO["text_1f5ed7d9a9f8"]}, 'detector_classes': ['leaf'], 'groups': []}}}]}
    device = {'job': {'running': False}, 'layers_available': {'detector': 'detect'},
        'adapters': {'supported': {'rtdetr': {'role': 'detect'}}},
        'chain': {'chain_names': ['detector'], 'layers': {'detector': {'type': 'detect', 'family': 'rtdetr',
            'card_id': 'old', 'engine': 'old.engine', 'classes': ['person']}}},
        'cards': [{'card_id': 'new', 'source': 'hf', 'family': 'rtdetr', 'adapter': 'rtdetr',
            'tier': 'production', 'compat_ok': True, 'targets': {'leaf': ['leaf']}}]}
    config = {'requested': {'revision': 'fixture_revision'}}
    state = {'search_generation': 2, 'search': None, 'source': 'fixture=0'}
    return planner.build(_KO["text_258e39a97b34"], catalog, device, config, state,
                         **({'locale': locale} if locale is not None else {})), device


def review_snapshot(root=ROOT):
    """Deterministic public fixture: no live connection, model or source files."""
    docs, planner, stop, search, confirm, ext, deploy, graph = (
        module(name, root) for name in ('task_documents', 'prompt_plan', 'search_stop',
        'search_request', 'confirmation', 'task_extensions', 'model_deploy', 'graph_plan'))
    outputs = {}
    reader = docs.TaskDocumentReader(root/'contracts/v0')
    for raw in ('{', '[]', '{"a":1,"a":2}', '{"value":NaN}', '{"spec_version":"unknown"}'):
        outputs['document:' + raw] = reader.inspect(raw)
    calls = {
        'stop_generation': lambda: stop.plan({}, {}, {}),
        'stop_missing': lambda: stop.plan({}, {'search_generation': 1}, {}),
        'search_options': lambda: search.search_options({'unknown': True}),
        'search_calibration': lambda: search.search_options({'calibrate': 'unknown'}),
        'search_range': lambda: search.search_options({'report_max_per_hour': -1}),
        'search_context': lambda: search.context_body(None),
        'confirm_id': lambda: confirm.ident(False),
        'confirm_blur': lambda: confirm.image_blur_metadata({'x-efantas-face-blur':'invalid'}),
        'confirm_note': lambda: confirm.checked_blur_note({'applied': 'true', 'note':'source'}),
        'identity_id': lambda: ext.identifier(False),
        'identity_blur': lambda: ext.face_blur_status({'face_blur': {}}),
        'model_concept': lambda: ext.model_concept('car;id'),
        'collection_empty': lambda: ext.collection_start_body('', [], [], {}),
        'prompt_empty': lambda: planner.build('', {}, {}, {}, {}),
        'prompt_no_domain': lambda: planner.build('find an object', {}, {}, {}, {}),
    }
    for name, callback in calls.items():
        try:
            callback()
        except ValueError as error:
            outputs[name] = str(error)
        else:
            raise AssertionError(name + ' must reject this fixture')
    outputs['slot_labels'] = {key: (deploy.slot_label(key) if hasattr(deploy, 'slot_label') else row['label'])
                              for key, row in deploy.SLOTS.items()}
    plan, device = sample_plan(planner)
    outputs['review_plan'] = plan
    outputs['graph_plan'] = graph.attach(copy.deepcopy(plan), device)
    command = {'command_id': 'command1', 'expected_generation': 2, 'baseline': {'query_id': 'query1'}}
    outputs['stop_unknown'] = stop.response(500, {}, False, command)
    outputs['stop_progress'] = stop.response(200, {'command_id': 'command1', 'kind': 'search_stop',
        'known': True, 'state': 'in_progress', 'saved': False}, True, command, lookup=True)
    return outputs


class NativeAnalysisCopyTest(unittest.TestCase):
    def setUp(self):
        APP.setProperty('efantas_app_language', 'ko')
        self.addCleanup(APP.setProperty, 'efantas_app_language', 'ko')

    def test_korean_reviews_match_the_preserved_previous_source(self):
        expected = json.loads(FIXTURE.read_text())
        self.assertEqual(expected['source_commit'], '0fccc13a4194c4ebde41183f5b73219237a96a6f')
        with patch('socket.socket.connect', side_effect=AssertionError('network forbidden')):
            actual = review_snapshot()
        self.assertEqual(actual, expected['outputs'])

    def test_english_review_and_error_copy_does_not_change_commands(self):
        ko = review_snapshot()
        APP.setProperty('efantas_app_language', 'en')
        en = review_snapshot()
        self.assertEqual(en['document:{']['error']['code'], ko['document:{']['error']['code'])
        self.assertEqual(en['document:{']['error']['details'][0]['path'], 'Line 1, column 2')
        self.assertIn('search generation', en['stop_generation'])
        self.assertIn('calibration mode', en['search_calibration'])
        self.assertIn('No task domains', en['prompt_no_domain'])
        for key in ('request', 'selection', 'source', 'source_config', 'config_revision'):
            if key in ko['review_plan']:
                self.assertEqual(en['review_plan'][key], ko['review_plan'][key])
        for before, after in zip(ko['review_plan']['steps'], en['review_plan']['steps']):
            self.assertEqual({k:v for k,v in before.items() if k != 'title'},
                             {k:v for k,v in after.items() if k != 'title'})
        self.assertEqual(en['stop_progress']['outcome'], ko['stop_progress']['outcome'])
        self.assertEqual(en['stop_progress']['unresolved'], ko['stop_progress']['unresolved'])

    def test_slot_labels_follow_language_after_module_import(self):
        deploy = module('model_deploy')
        labels = json.loads(FIXTURE.read_text())['outputs']['slot_labels']
        self.assertEqual({k:deploy.slot_label(k) for k in labels}, labels)
        APP.setProperty('efantas_app_language', 'en')
        self.assertEqual(deploy.slot_label('detector'), 'Primary detection stage')
        self.assertEqual(deploy.SLOTS['matcher']['name'], 'attribute_matcher')
        APP.setProperty('efantas_app_language', 'ko')
        self.assertEqual(deploy.slot_label('detector'), labels['detector'])

    def test_review_language_is_explicit_without_changing_the_app_or_ignoring_models(self):
        planner, graph = module('prompt_plan'), module('graph_plan')
        for language, switched in (('ko', 'en'), ('en', 'ko')):
            APP.setProperty('efantas_app_language', language)
            plan, device = sample_plan(planner, locale=language)
            review = graph.attach(copy.deepcopy(plan), device, locale=language)
            APP.setProperty('efantas_app_language', switched)
            rebuilt, latest = sample_plan(planner, locale=language)
            self.assertEqual(rebuilt, plan)
            self.assertEqual(graph.attach(rebuilt, latest, locale=language), review)
            self.assertEqual(APP.property('efantas_app_language'), switched)
            changed = copy.deepcopy(latest)
            changed['cards'][0]['known_limits'] = ['Changed server model metadata']
            self.assertNotEqual(graph.attach(copy.deepcopy(plan), changed, locale=language), review)
            with self.assertRaises(ValueError):
                graph.attach(copy.deepcopy(plan), latest,
                             capabilities={'revision': 'changed', 'slots': {}}, locale=language)

    def test_server_error_originals_are_never_rewritten(self):
        stop = module('search_stop')
        source = _KO["text_3a86e2f962dd"]
        command = {'command_id':'command1', 'expected_generation':2, 'baseline':{'query_id':'query1'}}
        value = {'command_id':'command1', 'kind':'search_stop','known':True,'state':'rejected',
                 'saved':False,'error':source}
        for language in ('ko', 'en'):
            APP.setProperty('efantas_app_language', language)
            result = stop.response(200, value, True, command, lookup=True)
            self.assertEqual(result, {'outcome':'rejected','unresolved':False,'message':source})
        self.assertEqual(value['error'], source)

    def test_saved_request_and_precise_options_survive_language_switch(self):
        search = module('search_request')
        context = {'request':_KO["text_c3a38d76ce42"], 'domain':'urban', 'domain_version':'1',
                   'options':{'source':'fixture=0','domain':'urban','domain_version':'1',
                              'max_persons':5,'conf_a':None,'min_person_h':None,'max_fps':None,'idle_fps':None}}
        before = copy.deepcopy(context)
        first = search.context_body(context)
        APP.setProperty('efantas_app_language', 'en')
        self.assertEqual(search.context_body(context), first)
        self.assertEqual(context, before)
        self.assertEqual(first['request'], before['request'])

    def test_form_copy_changes_language_without_changing_structured_intent(self):
        photo = module('photo_tasks')
        with patch.object(photo, 'uuid4', return_value=SimpleNamespace(hex='fixture')):
            korean = photo.make_task('image1', {'kind':'people'})
            APP.setProperty('efantas_app_language', 'en')
            english = photo.make_task('image1', {'kind':'people'})
        self.assertNotEqual(korean['request'], english['request'])
        self.assertEqual({k:v for k,v in korean.items() if k != 'request'},
                         {k:v for k,v in english.items() if k != 'request'})
        self.assertEqual(english['request'], 'Count people in this photo.')


if __name__ == '__main__':
    unittest.main()
