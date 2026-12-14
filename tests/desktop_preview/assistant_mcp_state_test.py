"""Bound MCP presentation state without launching a process or reading tools."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'))
from PySide6.QtCore import QCoreApplication
from assistant_mcp import McpReader
APP = QCoreApplication.instance() or QCoreApplication([])


class McpStateTest(unittest.TestCase):
    def test_codes_follow_readiness_failure_and_close_without_exposing_diagnostics(self):
        reader = McpReader()
        self.assertEqual(reader.state_code, 'disconnected')
        reader._listed({'tools': []})
        self.assertEqual(reader.state_code, 'no_tools')
        reader._listed({'tools': [{'name': 'get_status'}, {'name': 'write_forbidden'}]})
        self.assertEqual(reader.state_code, 'ready')
        self.assertEqual(reader.tools, {'get_status'})
        reader.process = SimpleNamespace(kill=lambda: None, waitForFinished=lambda _: None, deleteLater=lambda: None)
        reader._failed(reader.process, 'PRIVATE diagnostic')
        self.assertEqual(reader.state_code, 'error')
        self.assertEqual(reader.status, 'PRIVATE diagnostic')
        reader.close()
        self.assertEqual(reader.state_code, 'disconnected')
        self.assertFalse(reader.tools)


if __name__ == '__main__':
    unittest.main()
