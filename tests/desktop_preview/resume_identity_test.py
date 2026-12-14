"""Explicit resume consent is bound to one server and one preference generation."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from PySide6.QtCore import QLockFile
import connection_resume_test as previous

launch, resume, profiles, APP = previous.launch, previous.resume, previous.profiles, previous.APP
HEALTH = {'mode': 'edge', 'device': {'host': 'local'}, 'instance_id': 'fixture_server'}


class ResumeIdentityTest(unittest.TestCase):
    def setUp(self):
        self.helper = previous.ConnectionResumeTest()
        self.helper.setUp();self.addCleanup(self.helper.doCleanups)
        self.root = self.helper.root;self.profile = self.helper.profile;self.permissions = self.helper.permissions

    def test_missing_identity_and_old_unbound_receipts_cannot_resume(self):
        self.assertIsNone(resume.prepare(self.root,self.profile,self.permissions,remember=True,usage='run'))
        self.helper.prepare();value=json.loads((self.root/'last-connection.json').read_text())
        for patch_value in [{'version':2},{'server_instance_id':None},{'server_instance_id':''},{'consent_id':'bad'}]:
            with self.subTest(patch=patch_value):
                (self.root/'last-connection.json').write_text(json.dumps({**value,**patch_value}))
                self.assertIsNone(resume.restore(self.root))

    def test_confirm_requires_the_same_server_and_exact_pending_generation(self):
        self.helper.prepare(confirmed=False);binding=self.helper.binding
        self.assertFalse(resume.confirm(self.root,self.profile,self.permissions,binding=binding,server_instance_id='different_server'))
        self.assertFalse(resume.confirm(self.root,self.profile,self.permissions,server_instance_id='fixture_server'))
        newer=resume.prepare(self.root,self.profile,self.permissions,remember=True,usage='run',server_instance_id='fixture_server')
        self.assertNotEqual(newer,binding)
        self.assertFalse(resume.confirm(self.root,self.profile,self.permissions,binding=binding,server_instance_id='fixture_server'))
        self.assertIsNone(resume.restore(self.root))
        self.assertTrue(resume.confirm(self.root,self.profile,self.permissions,binding=newer,server_instance_id='fixture_server'))
        self.assertEqual(resume.restore(self.root)['connection_consent'],newer)

    def test_same_address_different_or_missing_health_identity_never_receives_permissions(self):
        for sid in ['different_server',None,'']:
            with self.subTest(server=sid):
                self.helper.prepare();controller=self.helper.controller()
                self.assertTrue(controller.restore_saved_connection())
                controller._saved_attempt['probe'].finished.emit(True,'Synthetic health',{**HEALTH,'instance_id':sid})
                controller.guided_connect.assert_not_called()
                self.assertIsNone(controller._saved_attempt)
                self.assertEqual(controller.window.setup_client.set_message.call_args.args[0], 'resume_server_changed' if sid else 'resume_identity_unavailable')

    def test_same_verified_server_preserves_only_the_explicit_permissions(self):
        self.helper.prepare();controller=self.helper.controller();controller.restore_saved_connection()
        controller._saved_attempt['probe'].finished.emit(True,'Synthetic health',dict(HEALTH))
        controller.guided_connect.assert_called_once()
        handed=controller.guided_connect.call_args.args[0]
        self.assertEqual(handed['connection_consent'],self.helper.binding)
        self.assertEqual({k for k in resume.PERMISSIONS if handed[k]},set(resume.RUN_FEATURES))

    def _choose_view(self):
        profile=profiles.ProfileStore(self.root).save({**self.profile,'usage':'view'})
        binding=resume.prepare(self.root,profile,{},remember=True,usage='view',server_instance_id='fixture_server')
        self.assertTrue(resume.confirm(self.root,profile,{},binding=binding,server_instance_id='fixture_server'))
        return binding

    def test_newer_view_choice_wins_a_health_response_from_the_older_wide_restore(self):
        self.helper.prepare();controller=self.helper.controller();controller.restore_saved_connection()
        probe=controller._saved_attempt['probe'];binding=self._choose_view()
        probe.finished.emit(True,'Old response',dict(HEALTH))
        controller.guided_connect.assert_not_called()
        current=resume.restore(self.root)
        self.assertEqual(current['connection_consent'],binding)
        self.assertFalse(any(current[key] for key in resume.PERMISSIONS))

    def test_newer_view_choice_wins_even_after_a_successful_probe_queued_the_handoff(self):
        self.helper.prepare();controller=self.helper.controller()
        controller.guided_connect=launch.WorkspaceController.guided_connect.__get__(controller)
        controller.window.connection_blocker=Mock(return_value='')
        controller.window.inline_host=SimpleNamespace(entries=[])
        controller._reuse_guided_connection=Mock(return_value=False);controller._replace=Mock()
        controller.restore_saved_connection();controller._saved_attempt['probe'].finished.emit(True,'Old response',dict(HEALTH))
        self.assertTrue(controller.changing)
        binding=self._choose_view();APP.processEvents()
        controller._replace.assert_not_called();self.assertFalse(controller.changing)
        current=resume.restore(self.root);self.assertEqual(current['connection_consent'],binding)
        self.assertFalse(any(current[key] for key in resume.PERMISSIONS))

    def test_another_process_holds_the_write_lock_without_allowing_a_stale_overwrite(self):
        self.helper.prepare(confirmed=False);original=(self.root/'last-connection.json').read_bytes()
        code="from deploy.desktop_preview.connection_resume import _locked;import sys\nwith _locked(sys.argv[1]):\n print('locked',flush=True);sys.stdin.read(1)\n"
        child=subprocess.Popen([sys.executable,'-B','-c',code,str(self.root)],cwd=Path(__file__).resolve().parents[2],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),'locked')
            with self.assertRaises(OSError):resume.confirm(self.root,self.profile,self.permissions,binding=self.helper.binding,server_instance_id='fixture_server')
            with self.assertRaises(OSError):resume.revoke(self.root)
            self.assertIsNone(resume.restore(self.root));self.assertEqual((self.root/'last-connection.json').read_bytes(),original)
        finally:
            child.communicate('x',timeout=10)
        self.assertEqual(child.returncode,0)
        binding=self._choose_view()
        self.assertFalse(resume.confirm(self.root,self.profile,self.permissions,binding=self.helper.binding,server_instance_id='fixture_server'))
        self.assertEqual(resume.restore(self.root)['connection_consent'],binding)

    def test_failed_revoke_reports_the_choice_error_and_stops_the_guided_spinner(self):
        controller=self.helper.controller()
        controller.guided_connect=launch.WorkspaceController.guided_connect.__get__(controller)
        controller.window.setup_client.message='Previously connected'
        original=launch.local_module
        with patch.object(launch,'local_module',side_effect=lambda name:SimpleNamespace(revoke=Mock(side_effect=OSError('Synthetic lock busy'))) if name=='connection_resume' else original(name)):
            controller.guided_connect({'api_url':self.profile['origin']})
        self.assertEqual(controller.window.setup_client.phase,'error')
        self.assertEqual(controller.window.setup_client.message,'Synthetic lock busy')
        controller.window.setup_client.refresh.assert_called()
        self.assertFalse(controller.changing)

    def test_a_new_guided_choice_revokes_the_older_consent_before_its_queued_handoff(self):
        self.helper.prepare();self.assertIsNotNone(resume.restore(self.root))
        controller=self.helper.controller()
        controller.guided_connect=launch.WorkspaceController.guided_connect.__get__(controller)
        controller.window.connection_blocker=Mock(return_value='')
        controller._reuse_guided_connection=Mock(return_value=False);controller._replace=Mock()
        controller.guided_connect({'api_url':self.profile['origin'],'connection_profile':self.profile})
        self.assertIsNone(resume.restore(self.root))
        controller._replace.assert_not_called()
        APP.processEvents();controller._replace.assert_called_once()


if __name__=='__main__':unittest.main()
