"""Scenario names in the native prompt plan follow the app language; Korean keeps its old order (ko, then the id)."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
spec = importlib.util.spec_from_file_location('scenario_names_prompt_plan', ROOT / 'prompt_plan.py')
plan = importlib.util.module_from_spec(spec); spec.loader.exec_module(plan)


class ScenarioNamesTest(unittest.TestCase):
    def test_labels_follow_the_app_language(self):
        catalog = {'domains': [{'domain': 'urban', 'version': '1', 'display_name': {'ko': 'K', 'en': 'Urban street'},
                                'targets': {'person': {'display_name': {'ko': 'KP', 'en': 'Person'}}, 'cone': {'display_name': {'en': 'Cone'}}}}]}
        english = plan.choices(catalog, locale='en')
        self.assertEqual([row['label'].split(' · ')[0] for row in english[:2]], ['Person', 'Cone'])
        self.assertEqual({row['context'] for row in english}, {'Urban street'})
        together = [row['label'] for row in english if len(row['targets']) > 1]
        self.assertEqual(len(together), 1)
        self.assertTrue(together[0].startswith('Person · Cone'), together[0])
        korean = plan.choices(catalog, locale='ko')
        self.assertTrue([row['label'] for row in korean if len(row['targets']) > 1][0].startswith('KP · cone'))
        self.assertEqual([row['label'].split(' · ')[0] for row in korean[:2]], ['KP', 'cone'])        # no English in the Korean order
        self.assertEqual({row['context'] for row in korean}, {'K'})
        self.assertEqual(plan.label({'display_name': {}}, 'fallback', 'en'), 'fallback')
        self.assertEqual(plan.label({}, 'fallback', 'ko'), 'fallback')


if __name__ == '__main__':
    unittest.main()
