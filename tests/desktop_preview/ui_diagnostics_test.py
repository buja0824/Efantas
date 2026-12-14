"""Local role traces are bounded, omit arbitrary input and tolerate write failure."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('trace',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/ui_diagnostics.py')
trace=importlib.util.module_from_spec(spec);spec.loader.exec_module(trace)

class TraceTest(unittest.TestCase):
    def test_only_known_role_metadata_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=trace.UiDiagnostics(tmp)
            journal.console('[workspace-layout] '+json.dumps({'phase':'end','mode':'developer','elapsed_ms':3.145,'prompt':'private','key':'secret'}))
            value=json.loads(journal.path.read_text())
            self.assertEqual(value['event'],'workspace_end')
            self.assertEqual(value['elapsed_ms'],3.15)
            self.assertNotIn('private',journal.path.read_text())
            self.assertNotIn('secret',journal.path.read_text())
    def test_unrelated_and_malformed_messages_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=trace.UiDiagnostics(tmp)
            for message in ('ordinary console log','[workspace-layout] [1]','[workspace-layout] {','[workspace-layout] {"phase":"begin","mode":"private text"}'):
                journal.console(message)
            self.assertFalse(journal.path.exists())
    def test_model_picker_diagnostics_omit_user_and_model_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=trace.UiDiagnostics(tmp)
            journal.console('[model-picker] '+json.dumps({'phase':'open','count':2,'model':'private','key':'secret'}))
            journal.console('[model-picker] '+json.dumps({'phase':'choose','count':'secret'}))
            for message in ('[model-picker] {','[model-picker] [1]','[model-picker] {"phase":"secret"}'):
                journal.console(message)
            values=[json.loads(line) for line in journal.path.read_text().splitlines()]
            self.assertEqual([v['event'] for v in values],['model_picker_open','model_picker_choose'])
            self.assertEqual([v['count'] for v in values],[2,0])
            self.assertNotIn('secret',journal.path.read_text()); self.assertNotIn('private',journal.path.read_text())

    def test_rotates_and_retains_recent_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=trace.UiDiagnostics(tmp)
            journal.path.write_text('x'*(256*1024))
            journal.record('window_created',version='test')
            self.assertTrue(journal.path.with_suffix('.previous.jsonl').exists())
            self.assertEqual(json.loads(journal.path.read_text())['event'],'window_created')
    def test_readonly_or_invalid_directory_does_not_break_ui(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'file';path.write_text('existing')
            trace.UiDiagnostics(path).record('window_created')
            self.assertEqual(path.read_text(),'existing')

if __name__=='__main__':unittest.main()
