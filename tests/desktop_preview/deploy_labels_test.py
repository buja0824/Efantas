"""Deployment bridge labels retain stable keys and historical Korean copy."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from deploy.desktop_preview import chain_control, model_deploy
HERE = Path(__file__).resolve().parent
_KO = json.loads((HERE / 'fixtures' / 'ko' / 'deploy_labels.json').read_text(encoding='utf-8'))
BASE = json.loads((HERE / 'fixtures/deploy_slots.json').read_text())

class DeployLabelsTest(unittest.TestCase):
    def test_bridge_exports_keys_without_rewriting_slot_identity_or_mutating_source(self):
        old=copy.deepcopy(model_deploy.SLOTS)
        result=json.loads(chain_control.ChainClient.deploySlots.fget(SimpleNamespace(deployment=model_deploy)))
        self.assertEqual(model_deploy.SLOTS,old)
        self.assertEqual({key:row.pop('label_key') for key,row in result.items()},BASE['SLOT_LABEL_KEYS'])
        self.assertEqual(result,BASE['SLOTS'])

    def test_all_korean_option_labels_keep_their_historical_wording(self):
        for key, label in _KO.items():
            self.assertEqual(model_deploy.slot_label(key,locale='ko'),label)
            self.assertEqual(model_deploy.slot_label(key,locale='en'),BASE['SLOTS'][key]['label'])

if __name__=='__main__':unittest.main()
