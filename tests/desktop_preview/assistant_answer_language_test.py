"""The assistant answers in the app language.

The Korean app keeps its system text byte for byte (SYSTEM). The English app changes only the answer-language sentence,
measured with the local model for the chat purpose on the first turn and on a follow-up after a proposal tool result
(Qwen3-14B as the server calls it, 2026-11-30). The model discovery advice follows the app language the same way.
"""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'


def load(name):
    spec = importlib.util.spec_from_file_location('answer_language_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


protocol = load('assistant_protocol')
discovery = load('model_discovery')
KOREAN, ENGLISH = 'Answer in Korean unless asked otherwise.', "Answer in the user's language; if unclear, answer in English."


class AnswerLanguageTest(unittest.TestCase):
    def test_korean_keeps_the_system_text_and_english_changes_one_sentence(self):
        self.assertEqual(protocol.ANSWER_LANGUAGE, {'ko': KOREAN, 'en': ENGLISH})
        self.assertEqual(protocol.SYSTEM.count(KOREAN), 1)
        self.assertEqual(protocol.system_prompt('ko'), protocol.SYSTEM)
        english = protocol.system_prompt('en')
        self.assertEqual(english.count(ENGLISH), 1)
        self.assertNotIn('in Korean', english)
        self.assertEqual(english.replace(ENGLISH, KOREAN, 1), protocol.SYSTEM)

    def test_every_provider_request_carries_the_app_language(self):
        for code, sentence, other in (('ko', KOREAN, ENGLISH), ('en', ENGLISH, KOREAN)):
            with patch.object(protocol._locale, 'language', lambda value=None, code=code: value or code):
                for provider in ('openai', 'claude', 'gemini'):
                    with self.subTest(language=code, provider=provider):
                        text = json.dumps(protocol.payload(provider, 'model', [], protocol.APP_TOOLS))
                        self.assertIn(sentence, text)
                        self.assertNotIn(other, text)
                        explicit = json.dumps(protocol.payload(provider, 'model', [], protocol.APP_TOOLS, system='fixed'))
                        self.assertNotIn(sentence, explicit)                  # an explicit system text is kept as given

    def test_the_local_assistant_path_carries_the_app_language(self):
        # The measured path: assistant_local.payload builds the body the server's local assistant receives.
        local = load('assistant_local')
        limits = dict(local.HARD_LIMITS)
        for code, expected in (('ko', protocol.SYSTEM), ('en', protocol.system_prompt('en'))):
            with self.subTest(language=code), patch.object(protocol._locale, 'language', lambda value=None, code=code: value or code):
                body, _, _ = local.payload(protocol, [{'role': 'user', 'content': 'How do I count people?'}], protocol.APP_TOOLS,
                                           {'limits': limits, 'server_instance_id': 'instance'}, 'chat', 'r1')
                self.assertEqual(body['system'], expected)

    def test_a_supported_language_without_its_own_sentence_gets_the_english_one(self):
        # app_locale maps unsupported values to Korean; this guards a language added to SUPPORTED before ANSWER_LANGUAGE.
        with patch.object(protocol._locale, 'language', lambda value=None: 'ja'):
            self.assertIn(ENGLISH, protocol.system_prompt())

    def test_model_discovery_advice_follows_the_app_language(self):
        for code, word in (('ko', 'natural Korean.'), ('en', 'natural English.')):
            sent = {}
            fake = SimpleNamespace(assistant=SimpleNamespace(protocol=SimpleNamespace(
                tool=protocol.tool, endpoint=lambda provider, model: 'https://example.invalid',
                payload=lambda *args, **kw: sent.update(system=kw['system']) or {})),
                profile={'provider': 'openai', 'model': 'model'}, _fetch=lambda *args: None)
            with self.subTest(language=code), patch.object(discovery._locale, 'language', lambda value=None, code=code: value or code):
                discovery.ModelDiscovery._llm(fake, 'Rank them.', {}, {'summary': {'type': 'string'}}, lambda value: None)
                self.assertIn(word, sent['system'])


if __name__ == '__main__':
    unittest.main()
