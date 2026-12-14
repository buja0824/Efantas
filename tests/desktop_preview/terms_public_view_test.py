"""The consent reader uses an exact bundled public copy, without enabling anything."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "terms_public_view_test.json").read_text(encoding="utf-8")
)

import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview')]
from qt_test_isolation import isolate_qt_paths
_storage = tempfile.TemporaryDirectory(prefix='efantas-terms-reader-')
isolate_qt_paths(_storage.name)
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QCheckBox, QTextEdit, QWidget
import task_extensions as ext
from face_blur_settings_test import terms

APP = QApplication.instance() or QApplication([])


def document(value, label):
    lines = ['<!-- efantas-terms-version: ' + value['terms_version'] + ' -->', label]
    for index, key in enumerate(('identity', 'collect', 'realtime', 'collected_realtime', 'person_phrases', 'face_unblur', 'face_unblur_identity_out'), 1):
        item = value['consents'].get(key)
        if item is None: continue
        lines.append('### A-' + str(index) + '. Fixture consent')
        lines.extend([item['title'], item['intro'], *item['points'], '**Responsibility notice**', *item['responsibility'], item['checkbox']])
    return '\n'.join(lines)


class PublicTermsReaderTest(unittest.TestCase):
    def test_reader_uses_language_and_known_locations_ignores_server_path(self):
        value = terms(); value['document'] = 'file:///etc/passwd'
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); public = root / 'docs/public'; public.mkdir(parents=True)
            ko = document(value, 'APPROVED KO'); en = document(value, 'APPROVED EN')
            (public / 'TERMS.ko.md').write_text(ko, encoding='utf-8')
            (public / 'TERMS.md').write_text(en, encoding='utf-8')
            self.assertEqual(ext.bundled_terms(value, 'ko', root=root), ko)
            self.assertEqual(ext.bundled_terms(value, 'en', root=root), en)
            # The exported and frozen layouts preserve the very same bytes.
            (public / 'TERMS.md').unlink(); (root / 'TERMS.md').write_text(en, encoding='utf-8')
            self.assertEqual(ext.bundled_terms(value, 'en', root=root), en)
            frozen = root / 'licenses/Efantas'; frozen.mkdir(parents=True)
            (frozen / 'TERMS.md').write_text(en, encoding='utf-8'); (root / 'TERMS.md').unlink()
            self.assertEqual(ext.bundled_terms(value, 'en', root=root), en)

    def test_wrong_version_missing_wording_duplicate_marker_and_symlinks_stay_unavailable(self):
        value = terms()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); path = root / 'TERMS.md'; good = document(value, 'APPROVED')
            for bad in (good.replace(value['terms_version'], 'v0.0'), good.replace('SERVER INTRO', 'CHANGED'), good + good):
                path.write_text(bad, encoding='utf-8')
                self.assertIsNone(ext.bundled_terms(value, 'en', root=root))
            path.unlink(); target = root / 'other.md'; target.write_text(good, encoding='utf-8'); path.symlink_to(target)
            self.assertIsNone(ext.bundled_terms(value, 'en', root=root))
            unusual = copy.deepcopy(value); unusual['terms_version'] = '../TERMS.md'
            self.assertIsNone(ext.bundled_terms(unusual, 'en', root=root))

    def test_shortened_server_sentences_cannot_match_a_longer_approved_sentence(self):
        value = terms()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); path = root / 'TERMS.md'
            path.write_text(document(value, 'APPROVED'), encoding='utf-8')
            for field, short in (('title', 'SERVER TITLE'), ('intro', 'SERVER'),
                                 ('points', ['SERVER']), ('responsibility', ['SERVER']),
                                 ('checkbox', 'SERVER CONSENT')):
                changed = copy.deepcopy(value)
                changed['consents']['identity'][field] = short
                with self.subTest(field=field):
                    self.assertIsNone(ext.bundled_terms(changed, 'en', root=root))

    def test_approved_markdown_decorations_preserve_exact_sentence_matching(self):
        value = terms()
        lines = ['<!-- efantas-terms-version: ' + value['terms_version'] + ' -->']
        for key, item in value['consents'].items():
            index = ('identity', 'collect', 'realtime', 'collected_realtime', 'person_phrases', 'face_unblur', 'face_unblur_identity_out').index(key) + 1
            lines.append('### A-' + str(index) + '. Fixture consent')
            lines.extend([_KO["text_41fcb6a8f2f4"] + item['title'], item['intro']])
            lines.extend('- ' + line for line in item['points'])
            lines.append(_KO["text_e5c4285055c1"])
            lines.extend('- **' + line + '**' for line in item['responsibility'])
            lines.append('☐ ' + item['checkbox'])
        decorated = '\n'.join(lines)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); path = root / 'TERMS.md'
            path.write_text(decorated, encoding='utf-8')
            self.assertEqual(ext.bundled_terms(value, 'en', root=root), decorated)
            path.write_text(decorated.replace('SERVER POINT', 'SERVER POINT changed'), encoding='utf-8')
            self.assertIsNone(ext.bundled_terms(value, 'en', root=root))

    def test_checked_in_approved_ko_and_en_copies_match_all_actual_server_sentences(self):
        root = Path(__file__).resolve().parents[2]
        namespace = {'__file__': str(root / 'deploy/pc_tools/tasks/identity_terms.py')}
        exec(compile((root / 'deploy/pc_tools/tasks/identity_terms.py').read_text(),
                     'synthetic_readonly_identity_terms', 'exec'), namespace)
        value = {'terms_version': namespace['TERMS_VERSION'], 'consents': namespace['CONSENTS']}
        for language, name in (('ko', 'TERMS.ko.md'), ('en', 'TERMS.md')):
            with self.subTest(language=language):
                self.assertEqual(ext.bundled_terms(value, language, root=root),
                                 (root / 'docs/public' / name).read_text())

    def test_every_appendix_requires_its_complete_ordered_own_consent_bundle(self):
        root = Path(__file__).resolve().parents[2]
        namespace = {'__file__': str(root / 'deploy/pc_tools/tasks/identity_terms.py')}
        exec(compile((root / 'deploy/pc_tools/tasks/identity_terms.py').read_text(), 'readonly_fixture_terms', 'exec'), namespace)
        value = {'terms_version': namespace['TERMS_VERSION'], 'consents': namespace['CONSENTS']}
        variants = []
        changed = copy.deepcopy(value); changed['consents']['identity']['points'].pop(); variants.append(changed)
        changed = copy.deepcopy(value); changed['consents']['identity']['points'].reverse(); variants.append(changed)
        changed = copy.deepcopy(value); changed['consents']['collected_realtime']['checkbox'] = changed['consents']['realtime']['checkbox']; variants.append(changed)
        changed = copy.deepcopy(value); changed['consents'].pop('face_unblur'); variants.append(changed)
        changed = copy.deepcopy(value); changed['consents']['realtime']['appendix'] = 'A-4'; variants.append(changed)
        changed = copy.deepcopy(value); item = changed['consents']['identity']; item['points'].append(item['responsibility'].pop(0)); variants.append(changed)
        changed = copy.deepcopy(value); item = changed['consents']['identity']; item['responsibility'].insert(0, item['points'].pop()); variants.append(changed)
        for index, changed in enumerate(variants):
            with self.subTest(variant=index):
                self.assertIsNone(ext.bundled_terms(changed, 'ko', root=root))
                self.assertIsNone(ext.bundled_terms(changed, 'en', root=root))

    def test_unreadable_first_candidate_does_not_block_other_public_copy(self):
        value = terms(); good = document(value, 'READABLE PUBLIC COPY')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); frozen = root / 'licenses/Efantas'; frozen.mkdir(parents=True)
            public = root / 'docs/public'; public.mkdir(parents=True)
            (public / 'TERMS.md').write_text(good, encoding='utf-8')
            frozen.chmod(0)
            try:
                if os.access(frozen, os.X_OK):
                    self.skipTest('Host does not enforce directory access permissions')
                self.assertEqual(ext.bundled_terms(value, 'en', root=root), good)
            finally:
                frozen.chmod(0o700)

    def test_opening_full_terms_is_read_only_and_does_not_accept_consent(self):
        parent = QWidget(); self.addCleanup(parent.close)
        value = terms(); full = document(value, 'APPROVED FULL TEXT')
        observed = []
        def execute(dialog, owner):
            reader = dialog.findChild(QTextEdit, 'consent-full-terms-text')
            if reader is not None:
                self.assertTrue(reader.isReadOnly()); self.assertEqual(reader.toPlainText(), full)
                observed.append('read'); return QDialog.DialogCode.Rejected
            check = dialog.findChild(QCheckBox, 'consent-checkbox')
            button = dialog.findChild(QPushButton, 'consent-full-terms')
            self.assertTrue(button.isEnabled()); button.click()
            self.assertFalse(check.isChecked()); return QDialog.DialogCode.Rejected
        with patch.object(ext, 'bundled_terms', return_value=full), patch.object(ext._inline, 'exec_dialog', side_effect=execute):
            self.assertIsNone(ext.TaskExtensions._consent_dialog(parent, 'face_unblur', value))
        self.assertEqual(observed, ['read'])

    def test_missing_full_copy_keeps_server_consent_verbatim(self):
        parent = QWidget(); self.addCleanup(parent.close)
        value = terms()
        def execute(dialog, owner):
            self.assertFalse(dialog.findChild(QPushButton, 'consent-full-terms').isEnabled())
            self.assertEqual(dialog.findChild(QCheckBox, 'consent-checkbox').accessibleName(), value['consents']['face_unblur']['checkbox'])
            return QDialog.DialogCode.Rejected
        with patch.object(ext, 'bundled_terms', return_value=None), patch.object(ext._inline, 'exec_dialog', side_effect=execute):
            self.assertIsNone(ext.TaskExtensions._consent_dialog(parent, 'face_unblur', value))


if __name__ == '__main__': unittest.main()
