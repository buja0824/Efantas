"""Live-check adaptation is verified statically without opting into a live run."""
import ast
import importlib.util
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('live_adapter',Path(__file__).with_name('live_journey_check.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

@unittest.skipUnless((ROOT / 'deploy/pc_tools/checks').is_dir(), 'the live checks are internal and not in the public export')
class LiveAdapterTest(unittest.TestCase):
    def test_all_adapted_journeys_compile_against_current_source_without_running(self):
        source=(ROOT/'deploy/pc_tools/checks/app_real_server_check.py').read_text()
        for steps in (m.ADVANCED_JOURNEY,m.VIDEO_JOURNEY,m.SELECTED_JOURNEY,m.ADVANCED_JOURNEY[m.ADVANCED_JOURNEY.index('        # Dedicated CC0'):]):
            result=m.replace_journey_body(source,steps)
            ast.parse(result);self.assertIn('window.EfantasDesktop?.ready',result)
            self.assertIn('except AssertionError as e:',result)
            self.assertIn(steps.strip(),result)
        without_comments='\n'.join(line for line in source.splitlines() if not line.lstrip().startswith('#'))
        ast.parse(m.replace_journey_body(without_comments,m.VIDEO_JOURNEY))

    def test_exec_scripts_import_only_the_standard_library_and_pyside(self):
        # The runner execs these with sys.path[0] = tests/desktop_preview: a module from deploy/pc_tools/checks
        # (app_driver) does not resolve there and stops every journey before its first check.
        import sys
        for name in ('app_real_server_check.py', 'app_local_llm_real_check.py'):
            tree = ast.parse((ROOT / 'deploy/pc_tools/checks' / name).read_text(encoding='utf-8'))
            modules = {alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
            modules |= {node.module.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module and not node.level}
            modules |= {'<relative import>' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level}
            for node in ast.walk(tree):          # importlib.import_module('x') and __import__('x') load modules too
                if not isinstance(node, ast.Call):
                    continue
                name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else None
                if name in ('import_module', '__import__') and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    modules.add(node.args[0].value.split('.')[0])
            outside = {module for module in modules if module not in sys.stdlib_module_names and module not in ('PySide6', 'shiboken6', '__future__')}
            self.assertEqual(outside, set(), name)

    def test_missing_input_structure_is_rejected(self):
        with self.assertRaises(ValueError):m.replace_journey_body('def main():\n    pass\n',m.VIDEO_JOURNEY)

    def test_replacement_starts_after_exact_readiness_prefix_and_removes_entire_old_journey(self):
        source=(ROOT/'deploy/pc_tools/checks/app_real_server_check.py').read_text()
        def main_block(text):
            main=next(n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name=='main')
            return next(n for n in main.body if isinstance(n,ast.Try))
        before=main_block(source)
        self.assertIsInstance(before.body[3],ast.Expr)
        self.assertEqual(ast.dump(before.body[3]),ast.dump(ast.parse('choose()').body[0]))
        replacement='        marker_for_replacement_only()\n'
        result=m.replace_journey_body(source,replacement)
        after=main_block(result)
        self.assertEqual(len(after.body),4)
        self.assertEqual([ast.dump(n) for n in after.body[:3]], [ast.dump(n) for n in before.body[:3]])
        self.assertEqual(ast.dump(after.body[3]),ast.dump(ast.parse(replacement.strip()).body[0]))
        self.assertEqual([ast.dump(n) for n in after.handlers],[ast.dump(n) for n in before.handlers])
        self.assertEqual([ast.dump(n) for n in after.finalbody],[ast.dump(n) for n in before.finalbody])
        without_comments='\n'.join(line for line in source.splitlines() if not line.lstrip().startswith('#'))
        self.assertEqual(ast.dump(main_block(m.replace_journey_body(without_comments,replacement))), ast.dump(after))

if __name__=='__main__':unittest.main()
