"""Exercise runner CLI help without importing device/GPU modules.

Console prose may change; API-visible raw runner/build diagnostics
and the PASS marker consumed by train_job must retain their current contract.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "runner_console_test.json").read_text(encoding="utf-8")
)

import argparse
import ast
import importlib.util
import json
from contextlib import redirect_stdout
import io
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / 'deploy/jetson_active'


def tree(name):
    return ast.parse((RUNNER / name).read_text(encoding='utf-8'))


def sentence_texts(name):
    """Korean texts of the sentences the module prints through texts.t("<id>") (deploy/jetson_active/lang/ko.json)."""
    korean = json.loads((RUNNER / 'lang' / 'ko.json').read_text(encoding='utf-8'))
    ids = {node.args[0].value for node in ast.walk(tree(name))
           if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 't'
           and isinstance(node.func.value, ast.Name) and node.func.value.id == 'texts'
           and node.args and isinstance(node.args[0], ast.Constant)}
    return [korean[i] for i in sorted(ids) if i in korean]


def runner_texts():
    """The runner's sentence machinery (texts.py reads lang/ next to it), loaded without putting the runner folder on sys.path."""
    spec = importlib.util.spec_from_file_location('runner_texts', RUNNER / 'texts.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parser_only(name):
    """Execute only argparse construction, never imports or a runner body."""
    nodes = []
    for node in ast.walk(tree(name)):
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and isinstance(node.value.func.value, ast.Name)
                and node.value.func.value.id == 'argparse' and node.value.func.attr == 'ArgumentParser'):
            nodes.append(node)
        elif (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
              and isinstance(node.value.func, ast.Attribute)
              and isinstance(node.value.func.value, ast.Name)
              and node.value.func.value.id == 'ap' and node.value.func.attr == 'add_argument'):
            nodes.append(node)
    namespace = {'argparse': argparse, 'CONF_A': .42, 'CONF_B': .43, 'ACTIVITY_INTERVAL': 5}
    for node in sorted(nodes, key=lambda row: (row.lineno, row.col_offset)):
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(RUNNER / name), 'exec'), namespace)
    return namespace['ap']


class RunnerConsoleTest(unittest.TestCase):
    def test_cli_help_is_english_and_formats_percent_escapes_without_loading_hardware(self):
        for name in ('search_inference.py', 'gstreamer_inference.py', 'convert_trt_python.py',
                     'verify_engine.py', 'safety_chat.py', 'trace_replay.py', 'llm_smoke.py'):
            with self.subTest(file=name):
                help_text = parser_only(name).format_help()
                self.assertIn('usage:', help_text)
                self.assertNotRegex(help_text, _KO["text_f0dae71f5626"])
        search = parser_only('search_inference.py')
        args = search.parse_args(['--query', 'synthetic.npz'])
        self.assertEqual(args.query, 'synthetic.npz')
        self.assertEqual(args.source, '0')
        self.assertEqual(args.report_scope, 'track')
        self.assertEqual(args.report_cooldown, 15.0)
        self.assertIn('35% of detected person boxes', ' '.join(search.format_help().split()))

    def test_api_visible_raw_runner_and_build_diagnostics_are_not_console_translations(self):
        expected = {
            'search_inference.py': (_KO["text_e9268da321d1"], _KO["text_46c0f6ced79b"], _KO["text_27cedd0d5136"]),
            'collect.py': (_KO["text_d7dec7ff9538"], _KO["text_cd0d46e59249"], _KO["text_132c681c931f"]),
            'convert_trt_python.py': (_KO["text_64bec0c8083d"], _KO["text_4248619cadb6"], _KO["text_7fd9ec22e13a"]),
            'rtdetr_detector.py': (_KO["text_e29c5feb9d5c"], _KO["text_f4f245ec765f"]),
            'llm_alert.py': (_KO["text_2d98edc83e07"], _KO["text_529366e0d6ae"], _KO["text_0922425110af"]),
        }
        for name, messages in expected.items():
            literals = [node.value for node in ast.walk(tree(name))
                        if isinstance(node, ast.Constant) and isinstance(node.value, str)] + sentence_texts(name)
            for message in messages:
                with self.subTest(file=name, diagnostic=message):
                    self.assertTrue(any(message in value for value in literals), 'API-visible original diagnostic changed')

    def test_trace_replay_still_emits_the_pass_marker_read_by_train_job(self):
        calls = [node for node in ast.walk(tree('trace_replay.py')) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == 'print']
        final = max(calls, key=lambda node: node.lineno)
        out = io.StringIO()
        namespace = {'texts': runner_texts(), 'c': {'pass': True, 'orig': 2, 'replayed': 2, 'matched': 2}, 'r': {'gaps': 0}}
        with redirect_stdout(out):
            module = ast.fix_missing_locations(ast.Module(body=[ast.Expr(value=final)], type_ignores=[]))
            exec(compile(module, 'trace console only', 'exec'), namespace)
        # This documented command prints the device's language (Korean) through the runner's sentence ids.
        self.assertEqual(out.getvalue(), _KO["trace_replay_pass"])
        self.assertIn('PASS', out.getvalue())


if __name__ == '__main__':
    unittest.main()
