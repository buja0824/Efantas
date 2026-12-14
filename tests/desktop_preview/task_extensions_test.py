"""Isolated model selection, identity privacy and native admin boundaries."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_extensions_test.json").read_text(encoding="utf-8")
)

import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'))
from PySide6.QtCore import QObject, Signal, QPointF, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QWidget, QDialog, QCheckBox, QLabel, QLineEdit, QPushButton
import task_extensions as ext


APP = QApplication.instance() or QApplication([])
CARD = {'card_id':'hf:fixture/pothole', 'source':'hf', 'runnable':True,
        'labels':['LABEL_0'], 'label_map_suggestion':{'LABEL_0':'pothole'},
        'license':'apache-2.0','commercial_use':'allowed', 'private_secret':'do-not-expose'}
TERMS = {'terms_version':'fixture-v9', 'consents': {key:{'consent_key':key,'title':_KO["text_62286fd53634"],
         'intro':_KO["text_cbbb01c43508"], 'points':[_KO["text_bfaef5ee7b09"], _KO["text_c3e3e652e380"]], 'responsibility':[_KO["text_599e6c7d4d59"]],
         'checkbox':_KO["text_39c4564d032b"], 'typed':_KO["text_eb613054f6c6"] if key=='collect' else None}
         for key in ('identity','collect','realtime')}}
TERMS4 = copy.deepcopy(TERMS)
TERMS4['consents']['collected_realtime'] = dict(TERMS['consents']['collect'],
        consent_key='collected_realtime', appendix='A-4', title=_KO["text_b9bace26dcc4"], typed=_KO["text_3fcac7aa34d1"])
COLLECT = {'enabled':True,'identity_enabled':True,'providers':[{'provider':'commons','ready':True},
           {'provider':'urls','ready':True},{'provider':'brave','ready':False}],
           'limits':{'daily_collections':20,'collections_last_24h':4,'max_urls':20}}


class Photos(QObject):
    stateChanged = Signal(str)
    def __init__(self):
        super().__init__()
        self.state={'server_instance_id':'fixture_server','connection':'ready','run':None}
        self.busy=False; self.unresolved=False; self.options=[]
    def setTaskOptions(self, raw):self.options.append(json.loads(raw))
    def refresh(self):pass
    def clearReference(self):self.state['reference_input']=None


class ModelSelectionTest(unittest.TestCase):
    def test_server_file_concepts_and_mapping_match_server_normalization(self):
        for raw, expected in (('potholes', 'pothole'), ('  Road  potholes  ', 'road pothole'),
                              ('Glass', 'glass'), ('bus', 'bus')):
            with self.subTest(raw=raw):
                body = ext.file_body({'path': '/srv/model.onnx', 'concept': raw,
                                      'label_map': {'LABEL_0': raw}, 'consent': {'register': True}}, 'fixture_server')
                self.assertEqual(body['concept'], expected)
                self.assertEqual(body['label_map'], {'LABEL_0': expected})

    def test_server_file_home_path_is_not_expanded_on_the_app_pc(self):
        with patch.object(ext.os.path, 'expanduser', side_effect=AssertionError('Server path must not use the app home')):
            body = ext.file_body({'path': '~/models/model.onnx', 'concept': 'potholes',
                                  'consent': {'register': True}}, 'fixture_server')
        self.assertEqual(body['path'], '~/models/model.onnx')
        self.assertNotIn('register', body['consent'])

    def test_normalization_cannot_bypass_model_or_mapping_validation(self):
        base = {'path': '/srv/model.onnx', 'concept': 'potholes', 'consent': {'register': True}}
        for change in ({'concept': True}, {'concept': _KO["text_72449fbd0804"]}, {'concept': 'car;id'},
                       {'concept': 'https://example.test'}, {'label_map': {'LABEL_0': 'cars'}},
                       {'label_map': {'LABEL_0': ['pothole']}}, {'label_map': {True: 'pothole'}},
                       {'score_min': True}, {'path': '~other/model.onnx'}, {'path': '/srv/other.pt'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ext.file_body({**base, **change}, 'fixture_server')

    def test_hub_explicit_mapping_preserves_model_labels_and_normalizes_targets(self):
        card = {**CARD, 'format': 'onnx'}
        body = ext.install_body({'card_id': CARD['card_id'], 'concept': 'pothole',
                                 'label_map': {'LABEL_0': 'Potholes'}, 'consent': {'download': True}},
                                [card], 'pothole', 'fixture_server')
        self.assertEqual(body['label_map'], {'LABEL_0': 'pothole'})

    def test_terms_accept_future_version_and_preserve_exact_copy_not_invent_missing_terms(self):
        self.assertEqual(ext.server_terms(TERMS),TERMS)
        for patch in ({'terms_version':None},{'consents':{}}, {'consents':dict(TERMS['consents'], collect={})}):
            with self.assertRaises(ValueError): ext.server_terms(dict(TERMS,**patch))
        self.assertEqual(ext.server_terms(TERMS)['consents']['identity']['title'],_KO["text_62286fd53634"])

    def test_fourth_terms_preserves_copy_and_requires_typed_confirmation_with_legacy_compatibility(self):
        self.assertEqual(ext.server_terms(TERMS4), TERMS4)
        self.assertNotIn('collected_realtime', ext.server_terms(TERMS)['consents'])
        for typed in (None, '', False):
            broken = copy.deepcopy(TERMS4); broken['consents']['collected_realtime']['typed'] = typed
            with self.assertRaises(ValueError): ext.server_terms(broken)

    def test_collection_external_search_only_with_explicit_ready_sources_and_limit(self):
        body=ext.collection_start_body(_KO["text_ebad47cee83e"],['commons'],[],COLLECT)
        self.assertEqual(body,{'query':_KO["text_ebad47cee83e"],'providers':['commons']})
        for sources,urls in (([],[]),(['brave'],[]),(['urls'],[]),(['commons'],['https://example.test/image'])):
            with self.assertRaises(ValueError):ext.collection_start_body(_KO["text_ebad47cee83e"],sources,urls,COLLECT)
        for info in (dict(COLLECT,enabled=False),dict(COLLECT,limits={'daily_collections':20,'collections_last_24h':20})):
            with self.assertRaises(ValueError):ext.collection_start_body(_KO["text_ebad47cee83e"],['commons'],[],info)
        self.assertEqual(ext.collection_start_body(_KO["text_ebad47cee83e"],['urls'],['https://example.test/image'],COLLECT)['urls'],['https://example.test/image'])
        for url in ('file:///private','https://secret@host/image','javascript:evil'):
            with self.assertRaises(ValueError):ext.collection_start_body(_KO["text_ebad47cee83e"],['urls'],[url],COLLECT)

    def test_collection_suggestion_never_becomes_selection_and_usable_face_is_explicit(self):
        candidates=[{'candidate_id':'candidate_1','suggested_face_index':0,'faces':[{'face_index':0,'usable':True},{'face_index':1,'usable':False}]}]
        for selected in ({},{'candidate_1':None},{'candidate_1':1},{'unseen':0},{'candidate_1':True}):
            with self.assertRaises(ValueError):ext.collection_selection(candidates,selected)
        self.assertEqual(ext.collection_selection(candidates,{'candidate_1':0}),[{'candidate_id':'candidate_1','face_index':0}])

    def test_roboflow_obligations_and_hosted_reason_are_preserved_without_image_urls(self):
        card=ext.model_card(dict(CARD, source='roboflow', obligations=[_KO["text_37cd61d0a423"]],why_not=_KO["text_6fab55fb0947"],
                                has_hosted_model=True,classes=['test'],class_count=1,thumbnail='https://external.test/private'))
        self.assertEqual(card['obligations'],[_KO["text_37cd61d0a423"]]);self.assertEqual(card['why_not'],_KO["text_6fab55fb0947"])
        self.assertTrue(card['has_hosted_model']);self.assertNotIn('thumbnail',card)

    def test_search_only_advertised_source_english_noun_and_plural_normalization(self):
        self.assertEqual(ext.search_body({'concept':'potholes','source':'hf'})['concept'],'pothole')
        for value in ({'concept':_KO["text_72449fbd0804"],'source':'hf'},{'concept':'dog; rm','source':'hf'},
                      {'concept':'dog','source':'arbitrary'},{'concept':'dog','url':'https://elsewhere'}):
            with self.assertRaises(ValueError):ext.search_body(value)

    def test_model_card_strips_private_fields_and_unsafe_links_preserves_license_kind(self):
        for use in ('allowed','conditional','noncommercial','unknown'):
            card=ext.model_card(dict(CARD,commercial_use=use,url='javascript:alert(1)',path='/private/cache'))
            self.assertEqual(card['commercial_use'],use)
            self.assertNotIn('url',card);self.assertNotIn('path',card);self.assertNotIn('private_secret',card)
        self.assertEqual(ext.model_card(dict(CARD,license_entry={'commercial_use':'conditional'},commercial_use=None))['commercial_use'],'conditional')

    def test_install_pins_seen_candidate_concept_mapping_consent_server(self):
        body={'card_id':CARD['card_id'],'concept':'pothole','consent':{'download':True}}
        actual=ext.install_body(body,[CARD],'pothole','fixture_server')
        self.assertEqual(actual['expected_server_instance_id'],'fixture_server')
        self.assertEqual(actual['label_map'],{'LABEL_0':'pothole'})
        for patch in ({'consent':{'download':False}},{'concept':'dog'},{'card_id':'hf:unseen/model'},
                      {'label_map':{'OTHER':'pothole'}},{'score_min':float('nan')},{'score_min':True}):
            with self.assertRaises(ValueError):ext.install_body(dict(body,**patch),[CARD],'pothole','fixture_server')
        for candidate in (dict(CARD,runnable=False),dict(CARD,source='kaggle')):
            with self.assertRaises(ValueError):ext.install_body(body,[candidate],'pothole','fixture_server')

    def test_missing_real_labels_supports_explicit_generic_LABEL_mapping(self):
        card=dict(CARD,labels=[])
        body={'card_id':CARD['card_id'],'concept':'pothole','label_map':{'LABEL_0':'pothole'},'consent':{'download':True}}
        self.assertEqual(ext.install_body(body,[card],'pothole','fixture_server')['label_map'],body['label_map'])

    def test_anonymous_identity_omits_faces_labels_source_modelpaths_embeddings(self):
        data={'enabled':True,'collected_realtime_enabled':False,'models':{'ready':True,'dir':'private','recognizer':{'path':'private'}},
              'persons':[{'person_id':'person_fixture','label':'private name','expires_at':'future',
                          'references':[{'ref_id':'ref_1','source_note':'private note','embedding':[1,2]}]}]}
        text=json.dumps(ext.anonymous_status(data))
        for private in ('private name','private note','embedding','private','recognizer'):self.assertNotIn(private,text)
        self.assertEqual(ext.anonymous_status(data)['persons'][0]['reference_count'],1)
        self.assertIs(ext.anonymous_status(data)['collected_realtime_enabled'],False)


class NativeBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=QWidget();self.parent.connection_profile={'method':'local'};self.parent.connection_transport=None
        self.api=SimpleNamespace(origin='http://127.0.0.1:1234',identity='fixture',transport_available=True)
        self.photos=Photos();self.bridge=ext.TaskExtensions(self.api,self.photos,self.temp.name,self.parent,allow_write=True)
        self.addCleanup(self.bridge.close);self.addCleanup(self.parent.close)

    def test_model_failure_keeps_original_receipt_beside_localized_guidance(self):
        self.addCleanup(ext._locale.set_language, 'ko')
        original = {'code': 'format_not_supported', 'message': 'ONNX segmentation output — not supported.',
                    'status': 400, 'retryable': False, 'details': {'output_shape': [1, 32, 8400],
                                                                'layout': 'segmentation', 'future': {'value': 'keep exact'}}}
        ext._locale.set_language('en');self.bridge._model_failure(original)
        error = self.bridge.state['error']
        self.assertEqual(error['server_error'], original)
        self.assertEqual(error['code'], original['code'])
        self.assertIn('output structure', error['message'])
        self.assertNotIn('export', error['message'])
        self.assertEqual(error['message_key'], 'te.native.model.format_not_supported')
        original['details']['future']['value'] = 'mutated elsewhere'
        self.assertEqual(error['server_error']['details']['future']['value'], 'keep exact')

    def test_registration_target_survives_same_card_refresh_but_not_revision_or_server_change(self):
        row = {**CARD, 'classes': ['car', 'pothole'], 'revision': 'fixture_revision',
               'registration_concept': 'pothole', 'sha256': 'a' * 64}
        self.bridge.state['detectors'] = [row]
        self.bridge._detectors({'detectors': [row]})
        self.assertEqual(self.bridge.state['detectors'][0]['registration_concept'], 'pothole')
        self.bridge._detectors({'detectors': [{**row, 'revision': 'changed'}]})
        self.assertNotIn('registration_concept', self.bridge.state['detectors'][0])
        self.bridge._sid = 'previous_server';self.bridge._photo_changed()
        self.assertEqual(self.bridge.state['detectors'], [])

    def test_authoritative_registry_refresh_clears_stale_installed_candidate_flag(self):
        self.bridge.state['candidates'] = [{**CARD, 'installed': True}]
        self.bridge._detectors({'detectors': []})
        self.assertIs(self.bridge.state['candidates'][0]['installed'], False)
        self.bridge._detectors({'detectors': [{**CARD, 'classes': ['pothole']}]})
        self.assertIs(self.bridge.state['candidates'][0]['installed'], True)
        def removed(method, path, callback, body, **_): callback({'removed': CARD['card_id']})
        self.bridge._request = removed
        self.bridge.removeModel(json.dumps({'card_id': CARD['card_id'], 'confirmed': True}))
        self.assertIs(self.bridge.state['candidates'][0]['installed'], False)

    def test_direct_remote_forwarded_and_unbound_ssh_never_fetch_admin_token(self):
        called=[];self.bridge._request=lambda *args,**kwargs:called.append(args)
        for origin,method in [('http://10.1.2.3:1234','local'),('http://127.0.0.1:1234','forwarded'),('http://127.0.0.1:1234','ssh')]:
            self.bridge.origin=self.api.origin=origin;self.parent.connection_profile={'method':method}
            self.bridge._with_token(lambda token:self.fail('token must not be delivered'))
        self.assertEqual(called,[])
        self.assertNotIn('token_file',self.bridge.getState());self.assertNotIn('X-Efantas-Token',self.bridge.getState())

    def test_dynamic_collect_consent_keeps_server_copy_bold_responsibility_and_requires_typing(self):
        seen=[]
        def interact():
            dialog=APP.activeModalWidget();self.assertIsInstance(dialog,QDialog)
            checkbox=dialog.findChild(QCheckBox,'consent-checkbox');typed=dialog.findChild(QLineEdit,'consent-typed')
            apply=dialog.findChild(QPushButton, 'consent-accept')
            labels=dialog.findChildren(QLabel)
            seen.append(dialog.windowTitle()==TERMS['consents']['collect']['title'])
            seen.append(any(label.text()==_KO["text_599e6c7d4d59"] and label.font().bold() and label.textFormat()==Qt.TextFormat.PlainText for label in labels))
            seen.append(any(label.text()==_KO["text_39c4564d032b"] for label in labels))
            seen.append(not apply.isEnabled());checkbox.setChecked(True);seen.append(not apply.isEnabled())
            typed.setText(_KO["text_345b04d9d7dc"]);seen.append(not apply.isEnabled());typed.setText(_KO["text_eb613054f6c6"]);seen.append(apply.isEnabled());apply.click()
        QTimer.singleShot(0,interact)
        result=self.bridge._consent_dialog(self.parent,'collect',TERMS)
        self.assertEqual(result,{'terms_version':'fixture-v9','collect':True,'typed':_KO["text_eb613054f6c6"]})
        self.assertTrue(all(seen))

    def test_fourth_consent_uses_server_a4_text_and_exact_typing(self):
        seen=[]
        def interact():
            dialog=APP.activeModalWidget();self.assertIsInstance(dialog,QDialog)
            checkbox=dialog.findChild(QCheckBox,'consent-checkbox');typed=dialog.findChild(QLineEdit,'consent-typed')
            apply=dialog.findChild(QPushButton, 'consent-accept')
            item=TERMS4['consents']['collected_realtime'];labels=dialog.findChildren(QLabel)
            seen.append(dialog.windowTitle()==item['title'] and checkbox.accessibleName()==item['checkbox'])
            seen.append(all(any(label.text()==text and label.font().bold() for label in labels) for text in item['responsibility']))
            seen.append(not checkbox.isChecked() and not apply.isEnabled());checkbox.setChecked(True)
            for text in (_KO["text_b2d76834cd99"],_KO["text_4962ea09642b"]):typed.setText(text);seen.append(not apply.isEnabled())
            typed.setText(item['typed']);seen.append(apply.isEnabled());apply.click()
        QTimer.singleShot(0,interact)
        result=self.bridge._consent_dialog(self.parent,'collected_realtime',TERMS4)
        self.assertEqual(result,{'terms_version':'fixture-v9','collected_realtime':True,'typed':_KO["text_3fcac7aa34d1"]})
        self.assertTrue(all(seen))

    def settings_dialog(self, status, terms=TERMS4):
        self.bridge._native_identity=lambda callback:callback('fixture-token',status)
        calls=[]
        def request(method,path,callback,body=None,**kwargs):
            calls.append((method,path,copy.deepcopy(body)))
            if path=='/api/v1/identity/terms':callback({'terms':terms})
            elif method=='POST' and path=='/api/v1/identity/settings':
                status.update({k:v for k,v in body.items() if k!='consent'});callback({'identity':copy.deepcopy(status)})
        self.bridge._request=request;self.bridge.openIdentitySettings()
        dialog=next(d for d in self.bridge._dialogs if d.windowTitle()==_KO["text_9503a495bdeb"])
        checks={key:dialog.findChild(QCheckBox,'identity-'+key) for key in ('enabled','realtime','collect','collected-realtime')}
        save=next(b for b in dialog.findChildren(QPushButton) if b.text()==_KO["text_59aa86cd78a3"])
        return dialog,checks,save,calls

    def test_fifth_terms_preserve_server_copy_and_allow_null_typed(self):
        terms=copy.deepcopy(TERMS4)
        terms['consents']['person_phrases']=dict(TERMS['consents']['identity'],consent_key='person_phrases',appendix='A-5',title=_KO["text_419b89cfa078"],typed=None)
        self.assertEqual(ext.server_terms(terms),terms)
        self.assertNotIn('person_phrases',ext.server_terms(TERMS4)['consents'])

    def test_fifth_switch_independent_default_off_server_terms_and_separate_reconsent(self):
        terms=copy.deepcopy(TERMS4)
        terms['consents']['person_phrases']=dict(TERMS['consents']['identity'],consent_key='person_phrases',appendix='A-5',title=_KO["text_419b89cfa078"],typed=None)
        status={'enabled':False,'realtime_enabled':False,'collect_enabled':False,'person_phrases_enabled':False,'person_phrases_needs_reconsent':True,'needs_reconsent':False,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status,terms)
        phrases=dialog.findChild(QCheckBox,'identity-person-phrases')
        self.assertFalse(phrases.isChecked());self.assertTrue(phrases.isEnabled())
        phrases.setChecked(True);seen=[]
        def agreed(parent,kind,snapshot):
            seen.append(kind);self.assertEqual(snapshot['consents'][kind]['appendix'],'A-5');return {'terms_version':snapshot['terms_version'],kind:True}
        self.bridge._consent_dialog=agreed;save.click()
        sent=next(body for method,path,body in calls if method=='POST')
        self.assertEqual(seen,['person_phrases']);self.assertTrue(sent['person_phrases_enabled']);self.assertEqual(sent['consent'],{'terms_version':'fixture-v9','person_phrases':True})
        self.assertNotIn('enabled',sent);self.assertTrue(self.bridge.state['identity']['person_phrases_enabled']);dialog.reject()

    def test_missing_fifth_consent_cannot_enable_but_existing_setting_can_disable(self):
        status={'enabled':False,'person_phrases_enabled':False,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status,TERMS4)
        phrases=dialog.findChild(QCheckBox,'identity-person-phrases');self.assertFalse(phrases.isEnabled())
        phrases.setChecked(True);save.click();self.assertFalse(any(method=='POST' for method,path,body in calls));dialog.reject()
        status={'enabled':False,'person_phrases_enabled':True,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status,TERMS4)
        phrases=dialog.findChild(QCheckBox,'identity-person-phrases');self.assertTrue(phrases.isEnabled());phrases.setChecked(False);save.click()
        sent=next(body for method,path,body in calls if method=='POST');self.assertIs(sent['person_phrases_enabled'],False);self.assertNotIn('consent',sent);dialog.reject()

    def test_fourth_switch_waits_for_realtime_and_has_separate_typed_consent(self):
        status={'enabled':True,'realtime_enabled':False,'collect_enabled':True,'collected_realtime_enabled':False,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status)
        self.assertFalse(checks['collected-realtime'].isEnabled());checks['realtime'].setChecked(True)
        self.assertTrue(checks['collected-realtime'].isEnabled());self.assertFalse(checks['collected-realtime'].isChecked())
        checks['collected-realtime'].setChecked(True);kinds=[]
        def agreed(parent,kind,terms):
            kinds.append(kind);result={'terms_version':terms['terms_version'],kind:True}
            if terms['consents'][kind].get('typed'):result['typed']=terms['consents'][kind]['typed']
            return result
        self.bridge._consent_dialog=agreed;save.click()
        sent=next(body for method,path,body in calls if method=='POST')
        self.assertEqual(kinds,['realtime','collected_realtime']);self.assertTrue(sent['collected_realtime_enabled'])
        self.assertEqual(sent['consent'],{'terms_version':'fixture-v9','realtime':True,'collected_realtime':True,'typed':_KO["text_3fcac7aa34d1"]})
        self.assertIs(self.bridge.state['identity']['collected_realtime_enabled'],True);dialog.reject()

    def test_realtime_disable_unchecks_dependent_switch_and_saves_both_without_consent(self):
        status={'enabled':True,'realtime_enabled':True,'collect_enabled':True,'collected_realtime_enabled':True,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status)
        self.assertTrue(checks['collected-realtime'].isChecked());checks['realtime'].setChecked(False)
        self.assertFalse(checks['collected-realtime'].isChecked());self.assertFalse(checks['collected-realtime'].isEnabled())
        self.bridge._consent_dialog=lambda *args:self.fail('Turning off must not ask to enable')
        save.click();sent=next(body for method,path,body in calls if method=='POST')
        self.assertIs(sent['realtime_enabled'],False);self.assertIs(sent['collected_realtime_enabled'],False)
        self.assertNotIn('consent',sent);self.assertTrue(status['collect_enabled']);dialog.reject()

    def test_identity_disable_clears_all_three_dependents_with_one_destructive_confirmation(self):
        status={'enabled':True,'realtime_enabled':True,'collect_enabled':True,'collected_realtime_enabled':True,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status);checks['enabled'].setChecked(False)
        self.assertTrue(all(not checks[key].isChecked() for key in ('realtime','collect','collected-realtime')))
        with patch.object(ext.QMessageBox,'question',return_value=ext.QMessageBox.StandardButton.Yes) as confirm:
            save.click()
        self.assertEqual(confirm.call_count,1)
        sent=next(body for method,path,body in calls if method=='POST')
        self.assertTrue(all(sent[key] is False for key in ('enabled','realtime_enabled','collect_enabled','collected_realtime_enabled')))
        self.assertNotIn('consent',sent);dialog.reject()

    def test_old_three_terms_disables_only_fourth_feature(self):
        status={'enabled':True,'realtime_enabled':True,'collect_enabled':False,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status,TERMS)
        self.assertTrue(checks['enabled'].isEnabled());self.assertTrue(checks['realtime'].isEnabled());self.assertTrue(checks['collect'].isEnabled())
        self.assertFalse(checks['collected-realtime'].isEnabled());self.assertFalse(checks['collected-realtime'].isChecked())
        checks['collected-realtime'].setChecked(True);save.click()
        self.assertFalse(any(method=='POST' for method,path,body in calls));dialog.reject()

    def test_settings_dialog_cannot_send_to_server_changed_during_consent(self):
        status={'enabled':True,'realtime_enabled':True,'collect_enabled':False,'collected_realtime_enabled':False,'models':{'ready':True}}
        dialog,checks,save,calls=self.settings_dialog(status);checks['collected-realtime'].setChecked(True)
        def changed(parent,kind,terms):
            self.photos.state['server_instance_id']='different_server'
            return {'terms_version':terms['terms_version'],kind:True,'typed':_KO["text_3fcac7aa34d1"]}
        self.bridge._consent_dialog=changed;save.click()
        self.assertFalse(any(method=='POST' for method,path,body in calls))
        self.assertTrue(any(_KO["text_872c6633b513"] in label.text() for label in dialog.findChildren(QLabel)));dialog.reject()

    def test_missing_legacy_terms_cannot_enable_identity_and_does_not_invent_copy(self):
        self.bridge._native_identity=lambda callback:callback('fixture-token',{'enabled':False,'realtime_enabled':False,'collect_enabled':False,'models':{'ready':True}})
        calls=[]
        def request(method,path,callback,body=None,**kwargs):
            calls.append((method,path,body))
            if path=='/api/v1/identity/terms':kwargs['failed']({'code':'not_found'})
        self.bridge._request=request;self.bridge.openIdentitySettings()
        dialog=next(d for d in self.bridge._dialogs if d.windowTitle()==_KO["text_9503a495bdeb"])
        enabled=dialog.findChild(QCheckBox,'identity-enabled')
        self.assertFalse(enabled.isEnabled());enabled.setChecked(True)
        next(b for b in dialog.findChildren(QPushButton) if b.text()==_KO["text_59aa86cd78a3"]).click()
        self.assertFalse(any(method=='POST' for method,_,_ in calls))
        self.assertTrue(any(_KO["text_9e9fbe534230"] in label.text() for label in dialog.findChildren(QLabel)))
        dialog.reject()

    def test_final_post_gate_does_not_send_after_nested_modal_run_change_or_pending_uncertain(self):
        sent=[];self.bridge.network.sendCustomRequest=lambda *args:sent.append(args)
        self.assertTrue(self.bridge._writable())
        modal=QDialog(self.parent)
        def changed_while_confirming():
            self.photos.state['run']={'state':'running'};modal.accept()
        QTimer.singleShot(0,changed_while_confirming);modal.exec()
        self.bridge._request('POST','/api/v1/identity/collections',lambda _:self.fail('must not complete'),{'query':'fixture person'})
        self.photos.state['run']=None;self.bridge._pending.add('synthetic-pending')
        self.bridge._request('POST','/api/v1/identity/collections',lambda _:self.fail('must not complete'),{'query':'fixture person'})
        self.bridge._pending.clear();self.bridge._uncertain=True
        self.bridge._request('POST','/api/v1/identity/collections',lambda _:self.fail('must not complete'),{'query':'fixture person'})
        self.assertEqual(sent,[]);self.assertFalse(self.bridge._journal.exists())

    def test_external_preparation_guard_blocks_mutations_without_blocking_inspection(self):
        self.bridge.mutation_guard=lambda:True
        self.assertFalse(self.bridge._writable());self.assertTrue(self.bridge._available())
        sent=[];self.bridge.network.sendCustomRequest=lambda *args:sent.append(args)
        self.bridge._request('POST','/api/v1/identity/settings',lambda _:None,{'enabled':False})
        self.assertEqual(sent,[]);self.assertFalse(self.bridge._journal.exists())
        self.assertEqual(self.bridge.state['error']['code'],'write_unavailable')

    def test_explicit_download_is_required_and_no_unseen_card_install(self):
        called=[];self.bridge._request=lambda *args,**kwargs:called.append((args,kwargs))
        self.bridge.state.update(candidates=[CARD],concept='pothole')
        self.bridge.installModel(json.dumps({'card_id':CARD['card_id'],'concept':'pothole'}));self.assertEqual(called,[])
        self.bridge.installModel(json.dumps({'card_id':CARD['card_id'],'concept':'pothole','consent':{'download':True}}))
        self.assertEqual(len(called),1);self.assertEqual(called[0][0][:2],('POST','/api/v1/models/extra'))
        self.assertEqual(called[0][0][3]['expected_server_instance_id'],'fixture_server')

    def test_uncertain_journal_blocks_write_after_restart_and_ack_never_replays(self):
        self.bridge._journal.write_text('{"path":"/api/v1/models/extra"}')
        other=ext.TaskExtensions(self.api,self.photos,self.temp.name,self.parent,allow_write=True);self.addCleanup(other.close)
        self.assertTrue(other._uncertain);self.assertFalse(other._writable())
        calls=[];other._request=lambda *args,**kwargs:calls.append(args)
        other.acknowledgeUncertain();self.assertEqual(calls,[]);self.assertFalse(other._journal.exists())

    def test_active_run_prevents_model_or_identity_writes(self):
        self.photos.state['run']={'state':'running'}
        calls=[];self.bridge._request=lambda *args,**kwargs:calls.append(args)
        self.bridge.openIdentitySettings();self.bridge.installModel('{}')
        self.assertTrue(all(call[0]=='GET' for call in calls))

    def test_server_change_discards_anonymous_cached_persons_and_cards(self):
        self.bridge._sid='old_server';self.bridge.state.update(candidates=[CARD],identity={'persons':[{'person_id':'old'}]})
        self.bridge._photo_changed()
        self.assertEqual(self.bridge.state['candidates'],[]);self.assertIsNone(self.bridge.state['identity'])

    def test_uncertain_admin_action_can_be_read_without_retrying_mutation(self):
        self.bridge._uncertain=True
        calls=[];self.bridge._request=lambda *args,**kwargs:calls.append(args)
        self.bridge._with_token=lambda callback:callback('synthetic-only')
        self.bridge._native_identity(lambda *args:None)
        self.assertEqual(calls[0][:2],('GET','/api/v1/identity'))
        self.assertFalse(self.bridge._writable())

    def test_public_audit_uses_no_token_and_redacts_even_private_claim(self):
        self.bridge.allow_write=False; calls=[]
        def request(method,path,callback,body=None,**kwargs):
            calls.append((method,path,kwargs))
            callback({'view':'private','audit':[{'at':'fixture','event':'collected','query':'PRIVATE FIXTURE QUERY','sources':['PRIVATE FIXTURE SOURCE']}]})
        self.bridge._request=request;self.bridge.openAudit()
        dialog=next(d for d in self.bridge._dialogs if d.windowTitle()==_KO["text_9c471f1c092a"])
        view=dialog.findChild(ext.QTextEdit,'identity-audit-records')
        self.assertIn(_KO["text_cbf1576ece8f"],view.toPlainText())
        self.assertNotIn('PRIVATE FIXTURE',view.toPlainText());self.assertNotIn('token',calls[0][2])
        self.assertNotIn('QUERY',self.bridge.getState());dialog.reject()

    def test_private_audit_query_stays_in_native_token_window(self):
        self.bridge._native_identity=lambda callback:callback('fixture-token',{})
        tokens=[]
        def request(method,path,callback,body=None,**kwargs):
            tokens.append(kwargs.get('token'))
            callback({'view':'private','audit':[{'at':'fixture','event':'collected','query':'PRIVATE FIXTURE QUERY'}]})
        self.bridge._request=request;self.bridge.openAudit()
        dialog=next(d for d in self.bridge._dialogs if d.windowTitle()==_KO["text_9c471f1c092a"])
        self.assertIn('PRIVATE FIXTURE QUERY',dialog.findChild(ext.QTextEdit,'identity-audit-records').toPlainText())
        self.assertEqual(tokens,['fixture-token']);self.assertNotIn('PRIVATE FIXTURE QUERY',self.bridge.getState());dialog.reject()

    def test_scaled_drag_maps_to_original_and_clears_image(self):
        pixmap=QPixmap(100,50);canvas=ext.ReferenceRegion(pixmap,1000,500)
        canvas.resize(400,300);rect=canvas.image_rect()
        canvas.start=QPointF(rect.left()+rect.width()*.1,rect.top()+rect.height()*.2)
        canvas.end=QPointF(rect.left()+rect.width()*.5,rect.top()+rect.height()*.8)
        self.assertEqual(canvas.selection(),[100,100,500,400])
        canvas.clear();self.assertTrue(canvas.image.isNull());self.assertIsNone(canvas.selection())


    @staticmethod
    def pending_status():
        states = {}
        for key, _ in ext.IDENTITY_SWITCHES:
            states[key] = {'stored': True, 'effective': False, 'pending': True,
                           'consented_version': 'old-version',
                           'blocked_by': list(ext.IDENTITY_PREREQUISITES.get(key, ()))}
        return {'enabled': False, 'realtime_enabled': False, 'collect_enabled': False,
                'collected_realtime_enabled': False, 'person_phrases_enabled': False,
                'needs_reconsent': True, 'person_phrases_needs_reconsent': True,
                'terms_version': 'fixture-v9', 'settings_revision': 'fixture-revision-1',
                'switches': states, 'cleanup_incomplete': None, 'models': {'ready': True},
                'retention_days': 7, 'blur_target': False, 'persons': []}

    def test_pending_stored_choices_survive_unrelated_save_without_new_consent(self):
        status = self.pending_status()
        dialog, checks, save, calls = self.settings_dialog(status)
        self.bridge._consent_dialog = lambda *_: self.fail('Unchanged pending consent must not be prompted')
        self.assertTrue(checks['enabled'].isChecked())
        self.assertTrue(dialog.findChild(QPushButton, 'identity-reconfirm-enabled').isEnabled())
        self.assertFalse(dialog.findChild(QPushButton, 'identity-reconfirm-realtime_enabled').isEnabled())
        save.click()
        sent = [body for method, path, body in calls if method == 'POST']
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]['expected_settings_revision'], 'fixture-revision-1')
        self.assertNotIn('consent', sent[0])
        for key, _ in ext.IDENTITY_SWITCHES: self.assertNotIn(key, sent[0])
        self.assertTrue(self.bridge.state['identity']['switches']['enabled']['pending'])
        dialog.reject()

    def test_pending_explicit_off_is_not_mistaken_for_unchanged_effective_false(self):
        dialog, checks, save, calls = self.settings_dialog(self.pending_status())
        self.bridge._consent_dialog = lambda *_: self.fail('Turning off must not request consent')
        checks['enabled'].setChecked(False)
        with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.Yes): save.click()
        body = next(body for method, _, body in calls if method == 'POST')
        self.assertIs(body['enabled'], False)
        self.assertIs(body['collect_enabled'], False)
        self.assertNotIn('person_phrases_enabled', body)
        self.assertNotIn('consent', body)
        dialog.reject()

    def test_reconfirm_sends_only_the_selected_switch_and_current_revision(self):
        dialog, checks, save, calls = self.settings_dialog(self.pending_status())
        seen = []
        def agree(parent, kind, terms):
            seen.append(kind); return {'terms_version': terms['terms_version'], kind: True}
        self.bridge._consent_dialog = agree
        dialog.findChild(QPushButton, 'identity-reconfirm-enabled').click()
        body = next(body for method, _, body in calls if method == 'POST')
        self.assertEqual(seen, ['identity'])
        self.assertEqual(body, {'enabled': True, 'expected_settings_revision': 'fixture-revision-1',
                                'consent': {'terms_version': 'fixture-v9', 'identity': True}})
        dialog.reject()

    def test_unchecked_pending_switch_cannot_be_reconfirmed(self):
        dialog, checks, save, calls = self.settings_dialog(self.pending_status())
        checks['collect'].setChecked(False)
        button = dialog.findChild(QPushButton, 'identity-reconfirm-collect_enabled')
        self.assertFalse(button.isEnabled())
        self.bridge._consent_dialog = lambda *_: self.fail('Unchecked intent must not enable')
        button.click()
        self.assertFalse(any(method == 'POST' for method, _, _ in calls))
        dialog.reject()

    def test_revision_conflict_reads_fresh_state_and_never_retries_write(self):
        initial = self.pending_status(); fresh = copy.deepcopy(initial)
        fresh['settings_revision'] = 'fixture-revision-2'
        fresh['switches']['enabled'].update(stored=False, pending=False, consented_version=None)
        dialog, checks, save, calls = self.settings_dialog(initial)
        def request(method, path, callback, body=None, **kwargs):
            calls.append((method, path, copy.deepcopy(body)))
            if method == 'POST': kwargs['failed']({'code': 'settings_conflict', 'details': {'settings_revision': 'fixture-revision-2'}})
            elif path == '/api/v1/identity': callback({'identity': fresh})
        self.bridge._request = request
        save.click()
        self.assertEqual(sum(method == 'POST' for method, _, _ in calls), 1)
        self.assertEqual(self.bridge.state['identity']['settings_revision'], 'fixture-revision-2')
        self.assertFalse(checks['enabled'].isChecked())
        self.assertTrue(any(_KO["text_4576323ddd9c"] in label.text() for label in dialog.findChildren(QLabel)))
        dialog.reject()

    def test_cleanup_refresh_reports_observation_instead_of_saved_or_complete(self):
        initial = self.pending_status(); initial['cleanup_incomplete'] = {'reference_files': 2}
        dialog, checks, save, calls = self.settings_dialog(initial)
        def request(method, path, callback, body=None, **kwargs):
            calls.append((method, path, copy.deepcopy(body)))
            self.assertEqual(method, 'GET'); callback({'identity': copy.deepcopy(initial)})
        self.bridge._request = request
        dialog.findChild(QPushButton, 'identity-check-cleanup').click()
        self.assertFalse(any(method == 'POST' for method, _, _ in calls))
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertTrue(any(_KO["text_5d92e60dbd2b"] in label for label in labels))
        self.assertFalse(any(_KO["text_ebb32b594caf"] in label for label in labels))
        self.assertTrue(dialog.findChild(QLabel, 'identity-cleanup-status').text())
        dialog.reject()

    def test_cleanup_refresh_does_not_overlap_an_inflight_settings_request(self):
        status = self.pending_status(); status['cleanup_incomplete'] = {'reference_files': 1}
        dialog, checks, save, calls = self.settings_dialog(status)
        marker = object(); self.bridge._pending.add(marker)
        try:
            before = len(calls)
            dialog.findChild(QPushButton, 'identity-check-cleanup').click()
            self.assertEqual(len(calls), before)
            self.assertEqual(status['settings_revision'], 'fixture-revision-1')
        finally:
            self.bridge._pending.discard(marker); dialog.reject()

    def test_pending_metadata_stays_anonymous_and_rejects_invalid_contract_fields(self):
        status = self.pending_status()
        status['switches']['enabled']['private_label'] = 'PRIVATE FACE LABEL'
        public = ext.anonymous_status(status)
        self.assertNotIn('PRIVATE FACE LABEL', json.dumps(public))
        self.assertEqual(public['switches']['enabled']['consented_version'], 'old-version')
        for field, value in [('settings_revision', ''), ('cleanup_incomplete', {'reference_files': True}), ('switches', {})]:
            malformed = copy.deepcopy(status); malformed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): ext.anonymous_status(malformed)

    def test_english_typed_confirmation_only_uses_explicit_server_advertisement(self):
        terms = copy.deepcopy(TERMS4)
        terms['typed_confirms'] = {'ko': _KO["text_3fcac7aa34d1"], 'en': 'I agree'}
        self.addCleanup(ext._locale.set_language, 'ko'); ext._locale.set_language('en')
        seen = []
        def interact():
            dialog = APP.activeModalWidget()
            checkbox = dialog.findChild(QCheckBox, 'consent-checkbox'); typed = dialog.findChild(QLineEdit, 'consent-typed')
            apply = dialog.findChild(QPushButton, 'consent-accept')
            checkbox.setChecked(True); typed.setText('i agree'); seen.append(not apply.isEnabled())
            typed.setText(' I agree '); seen.append(apply.isEnabled()); apply.click()
        QTimer.singleShot(0, interact)
        result = self.bridge._consent_dialog(self.parent, 'collected_realtime', terms)
        self.assertEqual(result['typed'], 'I agree'); self.assertTrue(all(seen))
        self.assertNotIn('typed_confirms', ext.server_terms(TERMS4))

    def test_retention_counts_stay_anonymous_ignore_future_keys_and_reject_bad_known_counts(self):
        raw = {'retention_incomplete': {'persons': 2, 'runs': 3, 'collections': 1, 'check_failed': 1,
                                        'future_private_note': 'PRIVATE PATH'}}
        public = ext.anonymous_status(raw)
        self.assertEqual(public['retention_incomplete'], {'persons': 2, 'runs': 3, 'collections': 1, 'check_failed': 1})
        self.assertNotIn('PRIVATE', json.dumps(public))
        self.assertIsNone(ext.identity_retention({}))
        self.assertIsNone(ext.identity_retention({'retention_incomplete': None}))
        for bad in ([], True, '2', {'runs': True}, {'persons': -1}, {'check_failed': None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ext.anonymous_status({'retention_incomplete': bad})

    def test_retention_notice_is_separate_from_disabled_cleanup_counts_and_refreshes_read_only(self):
        status = self.pending_status()
        status['retention_incomplete'] = {'persons': 2, 'runs': 3, 'collections': 1, 'check_failed': 1}
        status['cleanup_incomplete'] = {'persons': 2}
        dialog, checks, save, calls = self.settings_dialog(status)
        label = dialog.findChild(QLabel, 'identity-retention-status')
        self.assertIn(_KO["text_c10a63d39abb"], label.text())
        self.assertIn(_KO["text_f8715524870f"], label.text())
        self.assertIn(_KO["text_736933aac3c6"], label.text())
        self.assertNotIn(_KO["text_149df7a8bd3e"], label.text())
        def request(method, path, callback, body=None, **kwargs):
            calls.append((method, path, body)); self.assertEqual(method, 'GET')
            callback({'identity': {**copy.deepcopy(status), 'retention_incomplete': None, 'cleanup_incomplete': None}})
        self.bridge._request = request
        dialog.findChild(QPushButton, 'identity-check-cleanup').click()
        self.assertEqual(label.text(), '')
        self.assertFalse(any(method == 'POST' for method, _, _ in calls))
        dialog.reject()

    def test_removed_counts_use_only_server_fields_without_filling_missing_counts_with_zero(self):
        for response, expected, absent in (
            ({'persons_removed': 3, 'collected_removed': {}}, _KO["text_344b2abb8a1c"], _KO["text_349b0c8bba4f"]),
            ({'collected_removed': {'collected_references_removed': 2}}, _KO["text_b2b248dfc7f3"], _KO["text_0d3c5b82dc2b"]),
            ({'collected_removed': {'collected_persons_removed': 0}}, _KO["text_279f841bda78"], _KO["text_a16fb3d2631c"])):
            status = {'enabled': False, 'models': {'ready': True}}
            dialog, checks, save, calls = self.settings_dialog(status)
            def request(method, path, callback, body=None, **kwargs):
                callback({'identity': copy.deepcopy(status), **response})
            self.bridge._request = request; save.click()
            labels = '\n'.join(label.text() for label in dialog.findChildren(QLabel))
            self.assertIn(expected, labels); self.assertNotIn(absent, labels)
            dialog.reject()

    def test_temporary_parent_off_on_keeps_pending_child_intent_without_reconsent(self):
        dialog, checks, save, calls = self.settings_dialog(self.pending_status())
        checks['enabled'].setChecked(False)
        self.assertFalse(checks['realtime'].isChecked())
        checks['enabled'].setChecked(True)
        self.assertTrue(all(checks[key].isChecked() for key in ('realtime', 'collect', 'collected-realtime')))
        self.bridge._consent_dialog = lambda *_: self.fail('Restored unchanged intent must not prompt')
        save.click()
        sent = next(body for method, _, body in calls if method == 'POST')
        for key, _ in ext.IDENTITY_SWITCHES: self.assertNotIn(key, sent)
        self.assertNotIn('consent', sent)
        dialog.reject()

    def test_saved_cascade_off_does_not_restore_children_when_parent_is_enabled_later(self):
        status = {'enabled': True, 'realtime_enabled': True, 'collect_enabled': True,
                  'collected_realtime_enabled': True, 'models': {'ready': True}}
        dialog, checks, save, calls = self.settings_dialog(status)
        checks['realtime'].setChecked(False); save.click()
        checks['realtime'].setChecked(True)
        self.assertFalse(checks['collected-realtime'].isChecked())
        dialog.reject()

    def test_failed_settings_reports_stop_requests_after_reading_authoritative_cleanup_state(self):
        status = self.pending_status()
        dialog, checks, save, calls = self.settings_dialog(status)
        def request(method, path, callback, body=None, **kwargs):
            calls.append((method, path, body))
            if method == 'POST':
                kwargs['failed']({'code': 'cleanup_incomplete', 'details': {'runs_stopping': ['run_fixture']}})
            else: callback({'identity': {**copy.deepcopy(status), 'cleanup_incomplete': {'reference_files': 1}}})
        self.bridge._request = request; save.click()
        feedback = '\n'.join(label.text() for label in dialog.findChildren(QLabel))
        self.assertIn(_KO["text_5443a584ef59"], feedback)
        self.assertIn(_KO["text_270f7c9c462a"], feedback)
        self.assertNotIn(_KO["text_42ea8e0bc6cc"], feedback)
        self.assertEqual(sum(method == 'POST' for method, _, _ in calls), 1)
        dialog.reject()

    def test_future_typed_confirmation_languages_do_not_change_supported_language_copy(self):
        terms = copy.deepcopy(TERMS4)
        terms['typed_confirms'] = {'ko': _KO["text_3fcac7aa34d1"], 'en': 'I agree', 'ja': '同意します', 'future': {'private': 'drop'}}
        self.assertEqual(ext.server_terms(terms)['typed_confirms'], {'ko': _KO["text_3fcac7aa34d1"], 'en': 'I agree'})
        for bad in ({'ja': '同意します'}, {'ko': True, 'en': 'I agree'}, {'ko': _KO["text_3fcac7aa34d1"], 'en': ''}):
            terms['typed_confirms'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError): ext.server_terms(terms)

    def test_person_removal_cleanup_failure_reconciles_list_and_never_reposts(self):
        self._check_reference_removal(cleanup_failure=True, still_listed=False)

    def test_person_removal_failure_keeps_card_when_fresh_list_still_contains_person(self):
        self._check_reference_removal(cleanup_failure=True, still_listed=True)

    def test_successful_person_removal_shows_run_stop_request_without_claiming_stop_finished(self):
        self._check_reference_removal(cleanup_failure=False, still_listed=False)

    def _check_reference_removal(self, *, cleanup_failure, still_listed):
        status = {'enabled': True, 'models': {'ready': True}, 'persons': [{'person_id': 'person_fixture', 'references': []}]}
        self.photos.state['task_options'] = {'identity': 'person_fixture'}
        self.bridge._native_identity = lambda callback: callback('fixture-token', copy.deepcopy(status))
        self.bridge._identity_refresh = lambda: None
        calls = []
        def request(method, path, callback, body=None, **kwargs):
            calls.append((method, path))
            if method == 'POST':
                if cleanup_failure:
                    kwargs['failed']({'code': 'cleanup_incomplete', 'details': {'runs_stopping': ['run_fixture']}})
                else: callback({'removed': 'person_fixture', 'runs_stopping': ['run_fixture']})
            else:
                fresh = copy.deepcopy(status)
                if not still_listed: fresh['persons'] = []
                fresh['cleanup_incomplete'] = {'reference_files': 1}
                callback({'identity': fresh})
        self.bridge._request = request; self.bridge.openReferences()
        dialog = next(d for d in self.bridge._dialogs if d.windowTitle() == _KO["text_c0f6a432858b"])
        card = dialog.findChild(QWidget, 'identity-reference-person_fixture')
        remove = next(b for b in card.findChildren(QPushButton) if b.text() == _KO["text_53aacf735dc6"])
        with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.Yes): remove.click()
        feedback = dialog.findChild(QLabel, 'identity-reference-feedback').text()
        self.assertEqual(sum(method == 'POST' for method, _ in calls), 1)
        self.assertIn(_KO["text_6a72e885970e"], feedback); self.assertNotIn(_KO["text_42ea8e0bc6cc"], feedback)
        if still_listed:
            self.assertFalse(card.isHidden()); self.assertIn(_KO["text_cef182ed1e10"], feedback)
            self.assertFalse(self.photos.options)
        else:
            self.assertTrue(card.isHidden()); self.assertEqual(self.photos.options[-1]['identity'], None)
            if cleanup_failure: self.assertIn(_KO["text_5443a584ef59"], feedback)
        self.assertEqual(sum(method == 'GET' for method, _ in calls), int(cleanup_failure))
        dialog.reject()


if __name__=='__main__':unittest.main()
