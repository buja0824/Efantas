"""Input and response identity for the desktop's preparation-only transport."""
import copy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'))
from registration_api import FIELDS, payload, validate_result


def draft():
    return {**dict.fromkeys(FIELDS, ''), 'source': 'hf', 'name': 'sample/model'}


def prepared(body):
    cid = 'hf:' + body['name']
    card = {'card_id': cid, 'name': body['name'], 'source': 'hf', 'license_tier': 'production',
            'export_supported': False, 'family': 'unknown-new', 'adapter': None, 'known_limits': []}
    return {'ok': True, 'card_id': cid, 'declared': copy.deepcopy(body['declared']), 'candidate': card,
            'effective': {'license_tier': 'production'}, 'resolved': {}, 'exists': False,
            'prepare_token': 'token', 'compat': {'ok': False}, 'missing': [{'field': 'adapter', 'why': 'unsupported'}], 'conflicts': []}


class RegistrationApiTest(unittest.TestCase):
    def test_unknown_family_and_partial_declarations_reach_server(self):
        body = payload({**draft(), 'family': 'new-family', 'known_limits': 'first\n\n second ', 'note': ' memo '})
        self.assertEqual(body['declared']['family'], 'new-family')
        self.assertIsNone(body['declared']['task'])
        self.assertEqual(body['declared']['known_limits'], ['first', 'second'])
        self.assertEqual(body['declared']['note'], 'memo')

    def test_hidden_location_memo_never_becomes_hf_revision(self):
        body = payload({**draft(), 'source_ref': '/local/private/checkpoint'})
        self.assertIsNone(body['source_ref'])
        self.assertNotIn('source_ref', body['declared'])

    def test_unsupported_sources_invalid_ids_and_renderer_extra_fields_rejected(self):
        for edits in ({'source': 'ngc'}, {'source': 'local_training'}, {'name': '../model'},
                      {'name': 'owner'}, {'name': 'owner/model?redirect'}, {'extra': 'unexpected'},
                      {'note': 'a' * 4001}, {'known_limits': []}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                payload({**draft(), **edits})

    def test_unknown_adapter_and_missing_optional_fields_are_valid(self):
        body = payload(draft())
        self.assertEqual(validate_result(prepared(body), body)['candidate']['family'], 'unknown-new')

    def test_wrong_card_changed_declaration_or_inconsistent_tier_rejected(self):
        body = payload(draft())
        changes = [('card_id', 'hf:other/model'), ('declared', {}), ('effective', {'license_tier': 'blocked'}),
                   ('candidate', {}), ('exists', None), ('prepare_token', ''), ('compat', {})]
        for key, value in changes:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_result({**prepared(body), key: value}, body)

    def test_server_echo_may_name_more_declarations_only_when_empty(self):
        body = payload({**draft(), 'family': 'new-family'})
        # The server also knows a local artifact's declarations and echoes them empty for HF.
        echo = {**body['declared'], 'classes': None, 'io_contract': None}
        self.assertTrue(validate_result({**prepared(body), 'declared': echo}, body)['ok'])
        for extra in ({'classes': ['leaf']}, {'io_contract': {'input_hw': [640, 640]}}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_result({**prepared(body), 'declared': {**echo, **extra}}, body)
        missing = {k: v for k, v in echo.items() if k != 'note'}
        with self.assertRaises(ValueError):
            validate_result({**prepared(body), 'declared': missing}, body)

    def test_existing_card_and_missing_list_must_be_well_formed(self):
        body = payload(draft())
        for edits in ({'exists': True}, {'missing': ['adapter']}, {'conflicts': None}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                validate_result({**prepared(body), **edits}, body)
        result = prepared(body)
        result.update(exists=True, existing={'card_id': result['card_id']})
        self.assertTrue(validate_result(result, body)['exists'])


if __name__ == '__main__':
    unittest.main()
