"""Connection guide: moving focus into the device list is not a choice.

Tab into the list makes its first row current. Treating that as a choice would switch the form to that device, say in the status that it
was selected, and let Enter open an SSH connection to it and revoke the older automatic-reconnect receipt. Only a row the user selects
(arrow keys, a click) counts. Synthetic profiles and stand-in transports only: nothing connects anywhere.
"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import connection_repair_test as base
from connection_test_isolation import isolate_connection_discovery

connection, profiles, locale = base.connection, base.profiles, base.locale


class Probe(QObject):
    finished = Signal(bool, str, object)

    def start(self, origin):
        self.origin = origin

    def cancel(self):
        pass


class FocusIsNotAChoice(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        isolate_connection_discovery(self, connection)
        locale.set_language('en')
        self.addCleanup(locale.set_language, 'ko')
        original = connection.local_module
        p = patch.object(connection, 'local_module',
                         side_effect=lambda n: SimpleNamespace(HealthProbe=Probe, SshTunnel=base.Tunnel) if n == 'connection_transport' else original(n))
        p.start()
        self.addCleanup(p.stop)
        store = profiles.ProfileStore(self.root)
        store.save({'name': 'Older SSH device Q', 'method': 'ssh', 'device': 'embedded', 'ssh_host': 'q.fixture.invalid', 'ssh_user': 'fixture', 'work_target': 'remote'})
        store.save({'name': 'PC server P', 'method': 'local', 'device': 'embedded', 'origin': 'http://127.0.0.1:19870', 'work_target': 'remote'})

    def dialog_with_focus_on_the_list(self):
        dialog = connection.ConnectionDialog(self.root)
        self.addCleanup(dialog.close)
        dialog.show()
        dialog.activateWindow()
        QApplication.processEvents()
        for _ in range(40):
            QTest.keyClick(QApplication.focusWidget() or dialog, Qt.Key.Key_Tab)
            QApplication.processEvents()
            if QApplication.focusWidget() is dialog.guide.list:
                break
        self.assertIs(QApplication.focusWidget(), dialog.guide.list, 'Tab never reached the device list')
        return dialog

    def test_tab_into_the_list_chooses_nothing_and_enter_connects_nowhere(self):
        dialog = self.dialog_with_focus_on_the_list()
        method_before = dialog.method.currentData()
        self.assertIsNone(dialog.guide.selected)
        self.assertEqual(dialog.method.currentData(), method_before)
        QTest.keyClick(dialog.guide.list, Qt.Key.Key_Return)
        QApplication.processEvents()
        self.assertFalse(dialog.busy)
        self.assertIsNone(dialog.tunnel)

    def test_an_arrow_key_still_chooses_the_row_it_selects(self):
        dialog = self.dialog_with_focus_on_the_list()
        first = profiles.normalize({'name': 'Keyboard A', 'method': 'ssh', 'device': 'embedded', 'ssh_host': 'a.fixture.invalid', 'ssh_user': 'fixture',
                                    'work_target': 'remote'})
        second = profiles.normalize({**first, 'name': 'Keyboard B', 'ssh_host': 'b.fixture.invalid'})
        dialog.guide.add(first, first['name'])
        dialog.guide.add(second, second['name'])
        self.assertIsNone(dialog.guide.selected)
        dialog.guide.list.setFocus()
        QTest.keyClick(dialog.guide.list, Qt.Key.Key_Down)          # from the row Tab only made current to the next one, which it selects
        QApplication.processEvents()
        item = dialog.guide.list.currentItem()
        self.assertTrue(item is not None and item.isSelected())
        self.assertIsNotNone(dialog.guide.selected)
        self.assertEqual(dialog.guide.selected['name'], dialog.guide.items[dialog.guide.list.currentRow()]['name'])


if __name__ == '__main__':
    unittest.main()
