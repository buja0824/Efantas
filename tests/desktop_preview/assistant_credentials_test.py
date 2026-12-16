"""Synthetic credential files only; no user configuration or outbound calls."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('credentials', ROOT / 'deploy/desktop_preview/assistant_credentials.py')
credentials = importlib.util.module_from_spec(spec)
spec.loader.exec_module(credentials)


class CredentialsTest(unittest.TestCase):
    def read(self, text, provider='gemini'):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text(text, encoding='utf-8')
            return credentials.read_profile(path, provider)

    def test_gemini_aliases_and_no_openai_model_leak(self):
        for alias in ('GEMINI_API_KEY', 'GEMINIAPI_KEY', 'GOOGLE_API_KEY'):
            value = self.read(f'{alias}=synthetic-key\nLLM_API_MODEL=gpt-fixture\nOTHER_SECRET="broken')
            self.assertEqual(value, {'key': 'synthetic-key', 'model': ''})

    def test_key_only_files_name_no_model_for_every_provider(self):
        # The form keeps the model the user chose; the provider's default is the form's choice, not the file's.
        for provider, (keys, _models) in credentials.ALIASES.items():
            for alias in keys:
                with self.subTest(provider=provider, alias=alias):
                    self.assertEqual(self.read(f'{alias}=synthetic-key\n', provider), {'key': 'synthetic-key', 'model': ''})

    def test_export_quotes_comments_bom_and_custom_model(self):
        self.assertEqual(self.read('\ufeffexport GEMINI_API_KEY="synthetic-key" # chosen\nGEMINI_MODEL=gemini-custom'),
                         {'key': 'synthetic-key', 'model': 'gemini-custom'})

    def test_claude_aliases_and_no_other_provider_model_leak(self):
        for alias in ('ANTHROPIC_API_KEY', 'CLAUDE_API_KEY', 'CLAUDEAPI_KEY'):
            with self.subTest(alias=alias):
                value = self.read(f'{alias}=synthetic-claude-key\nLLM_API_MODEL=gpt-fixture\n'
                                  'GEMINI_MODEL=gemini-fixture\nOPENAI_MODEL=openai-fixture', 'claude')
                self.assertEqual(value, {'key': 'synthetic-claude-key', 'model': ''})

    def test_claude_explicit_model_settings(self):
        for model_name in ('ANTHROPIC_MODEL', 'CLAUDE_MODEL'):
            with self.subTest(model_name=model_name):
                value = self.read(f'export CLAUDEAPI_KEY="synthetic-claude-key" # selected\n'
                                  f'{model_name}=claude-custom-fixture', 'claude')
                self.assertEqual(value, {'key': 'synthetic-claude-key', 'model': 'claude-custom-fixture'})

    def test_claude_conflicting_aliases_and_missing_key_keep_errors_private(self):
        for text in ('CLAUDEAPI_KEY=private-claude-secret\nANTHROPIC_API_KEY=other-private-secret',
                     'CLAUDEAPI_KEY="private-claude-secret',
                     'GEMINI_API_KEY=private-claude-secret\nOPENAI_API_KEY=other-private-secret'):
            try:
                self.read(text, 'claude')
            except ValueError as exc:
                self.assertNotIn('private-claude-secret', str(exc))
                self.assertNotIn('other-private-secret', str(exc))
            else:
                self.fail('invalid Claude credential accepted')

    def test_separate_provider(self):
        text = 'GEMINI_API_KEY=gemini-fake\nOPENAI_API_KEY=openai-fake\nLLM_API_MODEL=gpt-custom\nANTHROPIC_API_KEY=claude-fake'
        self.assertEqual(self.read(text, 'openai'), {'key': 'openai-fake', 'model': 'gpt-custom'})
        self.assertEqual(self.read(text, 'claude')['key'], 'claude-fake')
        with self.assertRaises(ValueError):
            self.read('OPENAI_API_KEY=openai-fake')

    def test_failures_never_include_secret_values(self):
        for text in ('GEMINI_API_KEY="private-secret', 'GEMINI_API_KEY=private-secret second',
                     'GEMINI_API_KEY=private-secret\nGOOGLE_API_KEY=private-secret-2',
                     'GEMINI_API_KEY=private-secret\nGEMINI_API_KEY=private-secret-2',
                     'GEMINI_API_KEY="${private-secret}"', 'GEMINI_API_KEY="$(private-secret)"'):
            with self.subTest(text=text):
                try:
                    self.read(text)
                except ValueError as exc:
                    self.assertNotIn('private-secret', str(exc))
                else:
                    self.fail('invalid credential accepted')

    def test_bounded_files_and_duplicate_same_key(self):
        with self.assertRaises(ValueError):
            self.read('#' * 65537)
        self.assertEqual(self.read('GEMINI_API_KEY=same\nGOOGLE_API_KEY=same')['key'], 'same')

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'POSIX FIFO check')
    def test_non_regular_file_rejected_without_waiting_for_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            os.mkfifo(path)
            with self.assertRaises(ValueError):
                credentials.read_profile(path, 'gemini')


if __name__ == '__main__':
    unittest.main()
