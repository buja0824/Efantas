"""Claude requests of the app assistant: Claude 5 models reject a forced tool choice (Opus/Sonnet 5.5, Fable/Mythos 5.1 and later) or run with
thinking on, so a tool the app asks for is requested with tool_choice auto and an instruction; Sonnet 5.5 turns thinking off with between_tools;
the other Claude 5 models get room for their thinking. Claude 4 models keep the forced tool choice."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('claude_protocol_test_module', ROOT / 'deploy/desktop_preview/assistant_protocol.py')
protocol = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(protocol)
TOOLS = [{'name': 'model_advice', 'description': 'Advice', 'parameters': {'type': 'object', 'properties': {}}}]
HISTORY = [{'role': 'user', 'content': 'hello'}]


class ClaudeProtocolTest(unittest.TestCase):
    def body(self, model, tool_choice='model_advice'):
        return protocol.payload('claude', model, HISTORY, TOOLS, system='You help.', tool_choice=tool_choice)

    def test_claude_5_models_ask_for_the_tool_instead_of_forcing_it(self):
        for model in ('claude-sonnet-5-5', 'claude-opus-5-5', 'claude-fable-5-2', 'claude-haiku-5-5', 'claude-sonnet-5', 'claude-fable-5'):
            with self.subTest(model=model):
                body = self.body(model)
                self.assertEqual(body['tool_choice'], {'type': 'auto'})
                self.assertEqual(body['system'], 'You help.\n\nAnswer by calling the model_advice tool.')

    def test_claude_4_models_keep_the_forced_tool(self):
        for model in ('claude-sonnet-4-6', 'claude-opus-4-8', 'claude-haiku-4-5'):
            with self.subTest(model=model):
                body = self.body(model)
                self.assertEqual(body['tool_choice'], {'type': 'tool', 'name': 'model_advice'})
                self.assertEqual(body['system'], 'You help.')
                self.assertNotIn('thinking', body)
                self.assertEqual(body['max_tokens'], 2048)

    def test_thinking_and_output_room_per_model(self):
        self.assertEqual(self.body('claude-sonnet-5-5')['thinking'], {'type': 'between_tools'})
        self.assertEqual(self.body('claude-sonnet-5-5')['max_tokens'], 2048)
        for model in ('claude-opus-5-5', 'claude-haiku-5-5', 'claude-fable-5-2', 'claude-sonnet-5'):
            with self.subTest(model=model):
                body = self.body(model, tool_choice=None)
                self.assertNotIn('thinking', body)
                self.assertEqual(body['max_tokens'], 8192)
                self.assertNotIn('tool_choice', body)

    def test_generation_parsing(self):
        cases = {'claude-sonnet-5-5': (5, 5), 'claude-fable-5': (5, 0), 'claude-opus-4-8': (4, 8), 'claude-sonnet-4-5-20250929': (4, 5),
                 'claude-sonnet-5-20261001': (5, 0), 'claude-opus-5-5-20261201': (5, 5), 'claude-3-5-sonnet-latest': None, 'gpt-6-luna': None, None: None}
        for model, want in cases.items():
            with self.subTest(model=model):
                self.assertEqual(protocol._claude_generation(model), want)


if __name__ == '__main__':
    unittest.main()
