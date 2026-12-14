"""Guided connection and source ownership without device commands or camera capture."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_guide_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

ROOT = Path(__file__).resolve().parents[2]
def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'deploy/desktop_preview'/f'{name}.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module

connection, picker, help_module, settings_module = map(load, ['connection_dialog','source_picker','connection_help','settings'])


from connection_test_isolation import isolate_connection_discovery

class IsolatedProbe(QObject):
    finished = Signal(bool, str, dict)
    def start(self, origin):
        self.origin = origin  # Never probe a production/default port in a unit fixture.
    def cancel(self): pass


class GuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        isolate_connection_discovery(self, connection)
        original = connection.local_module
        def isolated_module(name):
            value = original(name)
            if name == 'connection_transport':
                value.HealthProbe = IsolatedProbe
            return value
        helper = patch.object(connection, 'local_module', side_effect=isolated_module)
        helper.start(); self.addCleanup(helper.stop)

    def dialog(self):
        d = connection.ConnectionDialog(self.path); self.addCleanup(d.close); return d

    def select_local(self, d):
        profile = {'name':_KO["text_a9c5c78e7b6c"],'device':'desktop','method':'local','wording':'simple','origin':'http://localhost:12345'}
        d.guide.add(profile, 'test'); d.guide.list.setCurrentRow(0); d.guide.choose(None)
        return profile

    def test_fresh_entry_hides_address_and_refuses_unselected_default(self):
        d = self.dialog()
        self.assertTrue(d.address.isHidden())
        d.accept(); self.assertIsNone(d.options); self.assertIn(_KO["text_6167cb4d6c0b"], d.error.text())
        d.guide.mode.setCurrentIndex(d.guide.mode.findData('manual'))
        self.assertFalse(d.address.isHidden())

    def test_guided_open_checks_service_and_remembers_bundled_usage(self):
        d = self.dialog(); self.select_local(d)
        d.remember_usage.setChecked(True)
        calls = []; d.probe.start = calls.append
        d.accept(); self.assertEqual(calls, ['http://localhost:12345']); self.assertIsNone(d.options)
        d._probed(True, 'ok', {'service':'efantas-ops-web','mode':'edge','device':{'host':'local'}})
        self.assertTrue(d.options['setup_route']); self.assertNotIn('choose_source', d.options)
        self.assertTrue(all(d.options[k] for k in ['allow_search','allow_configuration','allow_model_deploy','allow_stop','allow_registration']))
        self.assertNotIn('allow_server_tools', d.options)
        self.assertEqual(d.options['connection_profile']['usage'], 'run')
        self.assertEqual(d.options['connection_profile']['work_target'], 'local')
        again = self.dialog(); self.assertEqual(again.usage.currentData(), 'run'); self.assertIsNone(again.options)

    def test_same_pc_choice_rejects_jetson_sample_and_unknown(self):
        for health in ({'mode':'edge','device':{'host':'jetson'}}, {'mode':'sample'}, {}):
            with self.subTest(health=health):
                d = self.dialog(); self.select_local(d); d.probe.start = lambda _:None
                d.accept(); d._probed(True, 'ok', health)
                self.assertIsNone(d.options); self.assertFalse(d.busy)
                self.assertFalse((self.path/'connections.json').exists())
                self.assertIn(_KO["text_44b90b0c3a88"], d.error.text())

    def test_manual_port_keeps_selected_target_and_probes_before_open(self):
        d = self.dialog(); d.guide.manual()
        self.assertEqual(d.guide.required_target(), 'local')
        self.assertEqual(d.method.currentData(), 'local')
        calls=[]; d.probe.start=calls.append
        d.address.setText('http://127.0.0.1:12345'); d.accept()
        self.assertEqual(calls,['http://127.0.0.1:12345']); self.assertIsNone(d.options)
        d._probed(True,'ok',{'mode':'edge','device':{'host':'local'}})
        self.assertEqual(d.options['connection_profile']['work_target'],'local')
        self.assertTrue(d.options['setup_route']); self.assertNotIn('choose_source', d.options); self.assertTrue(d.options['allow_search'])

    def test_remote_custom_address_and_loopback_controller(self):
        d = self.dialog(); d.guide.mode.setCurrentIndex(d.guide.mode.findData('remote'))
        p = {'name':'PC server manages Jetson','method':'local','device':'embedded','origin':'http://localhost:12345'}
        d.guide.selected=p; d.probe.start=lambda _:None
        d.accept(); d._probed(True,'ok',{'mode':'edge','device':{'host':'jetson'}})
        self.assertEqual(d.options['connection_profile']['work_target'],'remote')
        again=self.dialog()
        self.assertEqual(again.guide.mode.currentData(),'remote')
        again.guide.manual()
        self.assertEqual(again.guide.required_target(),'remote')
        self.assertEqual(again.method.currentData(),'ssh')

    def test_target_classification_is_not_based_on_loopback_api_alone(self):
        classify=load('connection_guide').analysis_target
        self.assertEqual(classify({'device':{'host':'local'}}),'local')
        self.assertEqual(classify({'device':{'host':'local'}},'ssh'),'remote')
        self.assertEqual(classify({'device':{'host':'local'}},'forwarded'),'remote')
        self.assertEqual(classify({'device':{'host':'jetson'}}),'remote')
        self.assertEqual(classify({'device':{'host':None}}),'unknown')
        self.assertEqual(classify({'mode':'sample','device':{'host':'local'}}),'sample')

    def test_view_preference_and_opt_out_do_not_restore_write_permissions(self):
        d = self.dialog(); p = self.select_local(d)
        d.remember_usage.setChecked(True)
        d.usage.setCurrentIndex(d.usage.findData('view')); d._complete(p)
        self.assertFalse(d.options.get('allow_search', False))
        again = self.dialog(); self.assertEqual(again.usage.currentData(), 'view')
        again.remember_usage.setChecked(False); again.guide.selected = p; again._complete(p)
        self.assertNotIn('usage', again.store.profiles[0])

    def test_failed_probe_never_opens_or_saves(self):
        d = self.dialog(); self.select_local(d); d.probe.start = lambda _:None
        d.accept(); d._probed(False, 'no service', {})
        self.assertIsNone(d.options); self.assertFalse((self.path/'connections.json').exists())

    def test_import_strips_key_and_operation_preference_without_connecting(self):
        d = self.dialog(); d.guide.mode.setCurrentIndex(d.guide.mode.findData('remote'))
        file = self.path/'connection.json'
        file.write_text(json.dumps({'format':'efantas-connection-v1','connection':{
            'method':'ssh','ssh_host':'example.org','ssh_user':'alice','ssh_key':'/secret/key','usage':'run'}}))
        with patch.object(connection.QFileDialog, 'getOpenFileName', return_value=(str(file), '')):
            d.guide.import_file()
        self.assertEqual(d.guide.selected['ssh_key'], '')
        self.assertEqual(d.usage.currentData(), 'view'); self.assertIsNone(d.options)
        self.assertIsNone(d.tunnel); self.assertFalse(d.busy)

    def test_source_catalog_keeps_runtime_cameras_separate_from_pc_files(self):
        values = picker.server_sources({'source':'front=0', 'search':{'channels':[{'id':'clip','source':'testvids/a.mp4'}]}},
            {'runtime':{'host':'jetson','cameras':['/dev/video2','/etc/passwd']}})
        self.assertEqual([v['source'] for v in values], ['front=0','testvids/a.mp4','2'])
        self.assertTrue(all(v['kind']=='server' for v in values))

    def test_input_query_failure_is_not_presented_as_no_camera(self):
        runtime={'runtime':{'host':'remote-box','cameras':['/dev/video0','/dev/video1']}}
        catalog={'inputs':[], 'error':'JSONDecodeError: no output'}
        d=picker.SourceDialog({},runtime,help_module,settings_module.DesktopSettings(self.path),catalog=catalog)
        self.addCleanup(d.close)
        self.assertIn(_KO["text_8616b2772e34"],d.note.text())
        self.assertIn('JSONDecodeError',d.status.text())
        # Do not invent selectable cameras from raw nodes (including metadata).
        self.assertEqual(d.items,[])
        self.assertIsNone(d.selection)

    def test_successful_empty_input_catalog_is_distinct_from_query_error(self):
        d=picker.SourceDialog({}, {'runtime':{'host':'remote-box'}}, help_module,
            settings_module.DesktopSettings(self.path), catalog={'inputs':[],'error':None})
        self.addCleanup(d.close)
        self.assertIn(_KO["text_f68858e04e81"],d.note.text())
        self.assertEqual(d.status.text(),'')
        self.assertEqual(d.items,[])

    def test_pc_camera_uses_advertised_source_id_without_opening_capture(self):
        client=SimpleNamespace(same_pc=True, capture_allowed=lambda _:False, capture=SimpleNamespace(active=False),allow_transfer=False,transfer=SimpleNamespace(busy=False))
        catalog={'inputs':[{'source_id':'camera:usb-7','name':'USB Camera','type':'camera','runner_input':'7','available':True}]}
        d=picker.SourceDialog({}, {'runtime':{'host':'pc-local'}}, help_module, settings_module.DesktopSettings(self.path), catalog=catalog, client=client)
        self.addCleanup(d.close)
        d.mode.setCurrentIndex(d.mode.findData('camera'))
        self.assertEqual(len(d.items),1)
        d.list.setCurrentRow(0);d.picked(None)
        self.assertEqual(d.selection['source_id'],'camera:usb-7')
        self.assertTrue(d.selection['usable']);self.assertEqual(d.selection['source'],'7')

    def test_keyboard_can_choose_second_camera_without_starting_or_confirming(self):
        catalog={'inputs':[{'source_id':'camera:a','name':'Camera A','type':'camera','runner_input':'2','available':True},
                           {'source_id':'camera:b','name':'Camera B','type':'camera','runner_input':'7','available':True}]}
        d=picker.SourceDialog({}, {'runtime':{'host':'remote-box'}}, help_module,
                              settings_module.DesktopSettings(self.path),catalog=catalog)
        self.addCleanup(d.close)
        d.show(); self.app.processEvents()
        self.assertIsNone(d.selection)
        d.list.setFocus(); d.list.setCurrentRow(0)
        QTest.keyClick(d.list, Qt.Key.Key_Down)
        self.assertEqual(d.selection['source_id'],'camera:b')
        self.assertEqual(d.selection['source'],'7')
        self.assertTrue(d.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertTrue(d.isVisible())
        self.assertEqual(d.result(),0)

    def test_local_file_is_remembered_as_unusable_not_a_remote_path(self):
        d = picker.SourceDialog({}, {'runtime':{'host':'remote-box'}}, help_module, settings_module.DesktopSettings(self.path))
        self.addCleanup(d.close)
        d.mode.setCurrentIndex(d.mode.findData('file'))
        file = self.path/'video.mp4'; file.write_bytes(b'fixture')
        with patch.object(picker.QFileDialog, 'getOpenFileName', return_value=(str(file), '')):
            d.pick_file()
        self.assertFalse(d.selection['usable']); self.assertNotIn('source', d.selection)
        self.assertIn('remote-box', d.target.text())
        self.assertEqual(d.selection['path'], str(file))

    def test_local_pending_source_never_reloaded_as_executable(self):
        file = self.path/'source.json'
        file.write_text(json.dumps({'origin':'server-a','selection':{'kind':'file','label':'a.mp4','usable':True,'source':'/pc/a.mp4'}}))
        a = picker.SourceClient(SimpleNamespace(identity='server-a'), file, help_module, None)
        self.assertFalse(a.selection['usable'])
        b = picker.SourceClient(SimpleNamespace(identity='server-b'), file, help_module, None)
        self.assertIsNone(b.selection)
        a.close(); b.close()

    def test_closing_source_chooser_discards_late_replies(self):
        callbacks = []
        def get(path, callback, **kw):
            callbacks.append(callback); return SimpleNamespace(abort=lambda:None)
        client = picker.SourceClient(SimpleNamespace(identity='a',running=True,transport_available=True,_get=get), self.path/'source.json', help_module, None)
        client.choose(); client.close()
        for callback in callbacks: callback(True, b'{}', 200)
        self.assertIsNone(client.dialog); self.assertIsNone(client.selection)


if __name__ == '__main__': unittest.main()
