
const koFixtures = require('./fixtures/ko/task_extensions.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const ext=require('../../deploy/ops_web/static/desktop/task-extensions.js');
const card={card_id:'hf:fixture/model',source:'hf',title:'<script>bad</script>',license:'apache-2.0',commercial_use:'allowed',runnable:true,labels:['LABEL_0'],label_map_suggestion:{LABEL_0:'pothole'}};
const form={concept:'pothole',source:'hf',consents:new Set(),maps:new Map(),region:['','','','']};
test('model cards escape text and untrusted URLs, explain license/quality',()=>{
 const html=ext.renderCard({...card,url:'javascript:alert(1)'},{can_write:true,busy:false},form);
 assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('javascript:'));
 assert.ok(html.includes(koFixtures.model_cards_escape_text_and_untrusted_urls.includes_text));assert.ok(html.includes('disabled'));
});
test('download requires explicit selection and is unavailable for search-only sources',()=>{
 const denied=ext.renderCard({...card,source:'kaggle',runnable:false,why_not:koFixtures.download_requires_explicit_selection_and_is_unavailable.why_not},{can_write:true,busy:false},form);
 assert.ok(denied.includes(koFixtures.download_requires_explicit_selection_and_is_unavailable.includes_text));assert.ok(!denied.includes('data-extension-consent'));assert.ok(!denied.includes(koFixtures.download_requires_explicit_selection_and_is_unavailable.includes_text_2));
 const accepted=ext.renderCard(card,{can_write:true,busy:false},{...form,consents:new Set([card.card_id])});
 assert.ok(accepted.includes(' checked'));assert.ok(accepted.includes(koFixtures.download_requires_explicit_selection_and_is_unavailable.includes_text_3));
});
test('candidate model file size is readable before download consent without inventing measured or estimated provenance',()=>{
 for(const [weights_mb,text] of [[125.25,'125.25 MB'],[2500,'2.5 GB'],[0,'0 MB'],[0.005,koFixtures.candidate_model_file_size_is_readable_before.text]]){
   const html=ext.renderCard({...card,weights_mb},{can_write:true,busy:false},form);
   assert.ok(html.includes(koFixtures.candidate_model_file_size_is_readable_before.text_2+text+'</dd>'));
   assert.ok(html.indexOf(koFixtures.candidate_model_file_size_is_readable_before.index_of_text)<html.indexOf('data-extension-consent'));
   assert.ok(html.includes(koFixtures.candidate_model_file_size_is_readable_before.includes_text));assert.ok(html.includes(koFixtures.candidate_model_file_size_is_readable_before.includes_text_2));
   assert.ok(!html.includes(koFixtures.candidate_model_file_size_is_readable_before.includes_text_3));assert.ok(!html.includes(koFixtures.candidate_model_file_size_is_readable_before.includes_text_4));
   assert.match(html,/data-extension-action="install-model"[^>]*disabled/);
 }
 const searchOnly=ext.renderCard({...card,source:'kaggle',runnable:false,weights_mb:50},{can_write:true},form);
 assert.ok(searchOnly.includes('<dd>50 MB</dd>'));assert.ok(!searchOnly.includes('data-extension-consent'));
});
test('missing or malformed weights sizes stay unknown rather than becoming zero or injected text',()=>{
 for(const weights_mb of [undefined,null,-1,NaN,Infinity,-Infinity,'25',true,{},'<script>size</script>']){
   const html=ext.renderCard({...card,weights_mb},{can_write:true,busy:false},form);
   assert.ok(html.includes(koFixtures.missing_or_malformed_weights_sizes_stay_unknown.includes_text));
   assert.ok(html.includes(koFixtures.missing_or_malformed_weights_sizes_stay_unknown.includes_text_2));
   assert.ok(!html.includes('<dd>0 MB</dd>'));assert.ok(!html.includes('<script>'));
 }
});
test('registered model removal preserves cache notice and offers test request',()=>{
 const html=ext.renderModels({sources:[],candidates:[],detectors:[{...card,classes:['pothole']}],can_write:true,busy:false},form);
 assert.ok(html.includes(koFixtures.registered_model_removal_preserves_cache_notice_and.includes_text));assert.ok(html.includes(koFixtures.registered_model_removal_preserves_cache_notice_and.includes_text_2));assert.ok(html.includes(koFixtures.registered_model_removal_preserves_cache_notice_and.includes_text_3));
});
test('download-time license notice is shown before consent without granting it',()=>{
 const html=ext.renderCard({...card,license_notice_after_download:true},{can_write:true,busy:false},form);
 assert.ok(html.includes(koFixtures.download_time_license_notice_is_shown_before.includes_text));
 assert.ok(html.indexOf('te-license-after-download')<html.indexOf('data-extension-consent'));
 assert.match(html,/data-extension-action="install-model"[^>]*disabled/);
 assert.ok(!ext.renderCard({...card,license_notice_after_download:false},{can_write:true},form).includes('te-license-after-download'));
});
test('registered candidate remains inspectable but cannot register again or mutate the server automatically',()=>{
 const calls=[],base={server_instance_id:'fixture-registered',can_write:true,busy:false,concept:'pothole',candidates:[card],detectors:[]};
 ext.install({taskExtensions:{watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}},installModel:v=>calls.push(JSON.parse(v))}},null);
 ext.accept(base);ext.snapshot().draft.consents.add(card.card_id);
 ext.accept({...base,detectors:[{...card,classes:['crack','pothole'],registration_concept:'pothole'}]});
 const html=ext.renderCard(card,ext.snapshot().state,ext.snapshot().draft);
 assert.ok(html.includes(koFixtures.registered_candidate_remains_inspectable_but_cannot_register.includes_text));assert.ok(html.includes(koFixtures.registered_candidate_remains_inspectable_but_cannot_register.includes_text_2));
 assert.ok(!html.includes('data-extension-action="install-model"'));assert.ok(!html.includes('data-extension-consent'));
 ext.action('install-model',card.card_id);assert.deepEqual(calls,[]);
 // Removal changes the presentation from current registry data only; it does not install anything.
 ext.accept(base);assert.ok(ext.renderCard(card,base,ext.snapshot().draft).includes('data-extension-action="install-model"'));assert.deepEqual(calls,[]);
 ext.accept({...base,candidates:[{...card,installed:true}]});ext.snapshot().draft.consents.add(card.card_id);ext.action('install-model',card.card_id);assert.deepEqual(calls,[]);ext.destroy();
});
test('model test uses the confirmed target and offers explicit alternatives when an older receipt has none',()=>{
 const calls=[],model={...card,classes:['crack','pothole'],registration_concept:'pothole'};
 ext.install({taskExtensions:{watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}}}},{prepareRequest:v=>calls.push(v)});
 const base={can_write:true,busy:false,candidates:[],detectors:[model],concept:'crack'};ext.accept(base);
 let html=ext.renderModels(base,form);
 assert.match(html,/data-extension-action="test-model" data-value="pothole"/);
 assert.ok(!html.includes('data-extension-action="test-model" data-value="crack"'));
 ext.action('test-model','pothole');assert.deepEqual(calls,[koFixtures.model_test_uses_the_confirmed_target_and.text]);
 ext.action('test-model','not-registered');assert.equal(calls.length,1);
 const older={...base,concept:'another target',detectors:[{...model,registration_concept:undefined}]};ext.accept(older);html=ext.renderModels(older,form);
 for(const target of ['crack','pothole'])assert.ok(html.includes('data-extension-action="test-model" data-value="'+target+'"'));
 assert.ok(html.includes(koFixtures.model_test_uses_the_confirmed_target_and.includes_text));assert.equal(calls.length,1);
 ext.accept({...older,busy:true});ext.action('test-model','crack');assert.equal(calls.length,1);ext.destroy();
});
test('registration errors keep original message code and complete escaped diagnostics below app guidance',()=>{
 const original={code:'format_not_supported',message:'Unsupported ONNX — coordinates are normalized.\n<script>reason</script>',details:{notice:{text:'Original terms — do not translate',version:'v3'},output_shape:[1,7,8400],backend_reason:'<img src=x>',future:{value:'unchanged'}}};
 ext.accept({can_write:true,busy:false,candidates:[],detectors:[],error:{code:original.code,message:koFixtures.registration_errors_keep_original_message_code_and.message,server_error:original}});
 const before=JSON.stringify(ext.snapshot().state),html=ext.render({task_options:{}},'models');
 assert.ok(html.indexOf(koFixtures.registration_errors_keep_original_message_code_and.index_of_text)<html.indexOf('Unsupported ONNX — coordinates are normalized.'));
 assert.ok(html.includes('te-server-error-message" data-preserve-text'));assert.ok(html.includes(koFixtures.registration_errors_keep_original_message_code_and.includes_text));
 assert.ok(html.includes('Original terms — do not translate'));assert.ok(html.includes('&lt;script&gt;reason&lt;/script&gt;'));assert.ok(html.includes('&lt;img src=x&gt;'));assert.ok(html.includes('unchanged'));
 assert.ok(!html.includes('<script>'));assert.ok(!html.includes('<img src=x>'));assert.equal(JSON.stringify(ext.snapshot().state),before);ext.destroy();
});
test('reference coordinates reject missing/outside/tiny regions and keep full image default',()=>{
 const photo={reference_input:{kind:'image',input_id:'in_reference',probe:{width:100,height:80}}};
 assert.equal(ext.regionValue(photo,form),'in_reference');
 assert.equal(ext.regionValue(photo,{...form,region:['0','0','100','80']}),'in_reference#0,0,100,80');
 for(const region of [['0','','30','30'],['0','0','101','50'],['5','5','10','20'],['-1','0','50','50'],['0','0','NaN','50']])assert.equal(ext.regionValue(photo,{...form,region}),null);
});
test('identity default off and anonymous choices never expose private labels',()=>{
 const html=ext.renderReferences({can_write:true,busy:false,task_options:{}},{can_write:true,busy:false,identity:{enabled:false,persons:[]}},form);
 assert.ok(html.includes(koFixtures.identity_default_off_and_anonymous_choices_never.includes_text));assert.ok(html.includes(koFixtures.identity_default_off_and_anonymous_choices_never.includes_text_2));assert.ok(html.includes(koFixtures.identity_default_off_and_anonymous_choices_never.includes_text_3));
 assert.ok(html.includes(koFixtures.identity_default_off_and_anonymous_choices_never.includes_text_4));assert.ok(!html.includes('data-extension-field="person"'));
});
test('expired identity cleanup counts remain visible while disabled and never sum overlapping categories',()=>{
 const html=ext.renderReferences({task_options:{}},{identity:{enabled:false,
   cleanup_incomplete:{persons:2},retention_incomplete:{persons:2,runs:3,collections:1,check_failed:1,future:'<img src=x>'}}},form);
 for(const message of ['te-retention',koFixtures.expired_identity_cleanup_counts_remain_visible_while.text,koFixtures.expired_identity_cleanup_counts_remain_visible_while.text_2,koFixtures.expired_identity_cleanup_counts_remain_visible_while.text_3,koFixtures.expired_identity_cleanup_counts_remain_visible_while.text_4,koFixtures.expired_identity_cleanup_counts_remain_visible_while.text_5])assert.ok(html.includes(message),message);
 assert.ok(!html.includes('<img'));assert.ok(!html.includes(koFixtures.expired_identity_cleanup_counts_remain_visible_while.includes_text));assert.ok(!html.includes(koFixtures.expired_identity_cleanup_counts_remain_visible_while.includes_text_2));
});
test('absent zero or malformed retention state does not invent remaining data or inject future fields',()=>{
 for(const retention_incomplete of [undefined,null,{},[],{runs:0},{unknown:'<script>x</script>'},{runs:true},{persons:-1}]){
   const html=ext.renderReferences({task_options:{}},{identity:{enabled:false,retention_incomplete}},form);
   assert.ok(!html.includes('te-retention'));assert.ok(!html.includes('<script>'));
 }
});
test('face-blur card explains five current categories and stays read-only until explicit authorized activation',()=>{
 const calls=[],categories=Object.fromEntries(['app_others','app_target','app_general','out_identity','out_general'].map(key=>[key,{blur:key!=='app_target',pending:key==='out_identity'}]));
 const identity={face_blur:{categories,detector_ready:false}};
 ext.install({taskExtensions:{watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}},openFaceBlurSettings:()=>calls.push('open')}},null);
 ext.accept({can_admin:true,can_open_face_blur:true,busy:false,identity});
 const html=ext.renderFaceBlurSettings();
 for(const value of ['data-key="face-blur-settings"',koFixtures.face_blur_card_explains_five_current_categories.text,koFixtures.face_blur_card_explains_five_current_categories.text_2,koFixtures.face_blur_card_explains_five_current_categories.text_3,koFixtures.face_blur_card_explains_five_current_categories.text_4])assert.ok(html.includes(value),value);
 assert.equal((html.match(/<dt>/g)||[]).length,5);
 assert.deepEqual(calls,[]);assert.ok(!html.includes('<input'));
 ext.action('face-blur-settings');assert.deepEqual(calls,['open']);
 for(const state of [{can_admin:false,identity},{can_admin:true,can_open_face_blur:true,busy:true,identity},{can_admin:true,can_open_face_blur:true,identity:{}}]){
   ext.accept(state);assert.match(ext.renderFaceBlurSettings(),/data-extension-action="face-blur-settings"[^>]*disabled/);ext.action('face-blur-settings');
 }
 assert.deepEqual(calls,['open']);ext.destroy();
});
test('face-blur settings explains native blockers and rejected actions without granting access',()=>{
 const identity={face_blur:{categories:{},detector_ready:false}};
 for(const [face_blur_open_blocker,message] of [['unavailable',koFixtures.face_blur_settings_explains_native_blockers_and.text],['admin_required',koFixtures.face_blur_settings_explains_native_blockers_and.text_2],['request_pending',koFixtures.face_blur_settings_explains_native_blockers_and.text_3],['unresolved',koFixtures.face_blur_settings_explains_native_blockers_and.text_4]]){
   const html=ext.renderFaceBlurSettings({can_admin:true,can_open_face_blur:false,face_blur_open_blocker,identity});
   assert.ok(html.includes(message));assert.match(html,/data-extension-action="face-blur-settings"[^>]*disabled/);
 }
 const html=ext.renderFaceBlurSettings({identity,error:{code:'admin_token_unavailable',message:'<token unavailable>'}});
 assert.ok(html.includes('&lt;token unavailable&gt;'));assert.ok(!html.includes('<token unavailable>'));
});
test('plugin sends writes only after user action and exact candidate consent',()=>{
 const calls=[],controller={extensionSnapshot:()=>({state:{can_write:true,task_options:{}}}),setTaskOptions:value=>calls.push(['options',value])};
 const bridge={watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}},installModel:value=>calls.push(['install',JSON.parse(value)]),searchModels:value=>calls.push(['search',JSON.parse(value)])};
 ext.install({taskExtensions:bridge},controller);ext.accept({can_write:true,busy:false,concept:'pothole',sources:[],candidates:[card],detectors:[]});
 assert.deepEqual(calls,[]);ext.action('install-model',card.card_id);assert.deepEqual(calls,[]);
 ext.snapshot().draft.consents.add(card.card_id);ext.action('install-model',card.card_id);
 assert.equal(calls.length,1);assert.equal(calls[0][1].consent.download,true);assert.equal(calls[0][1].card_id,card.card_id);
 ext.action('install-model',card.card_id);assert.equal(calls.length,1);ext.destroy();
});
test('safe card URLs permit HTTPS only without embedded credentials',()=>{
 assert.equal(ext.safeURL('https://huggingface.co/a/b'),'https://huggingface.co/a/b');
 for(const url of ['http://a','file:///tmp/a','https://user:pass@a','javascript:alert(1)'])assert.equal(ext.safeURL(url),null);
});
test('Roboflow cards display license obligations hosted model fields and exact external reason',()=>{
 const html=ext.renderCard({...card,source:'roboflow',runnable:false,images:27,class_count:2,classes:['dog','cat'],author:'author',has_hosted_model:true,model_count:1,latest_version:3,license_tag:'cc-by',obligations:[koFixtures.roboflow_cards_display_license_obligations_hosted_model.obligations_text],why_not:koFixtures.roboflow_cards_display_license_obligations_hosted_model.why_not},{can_write:true},form);
 for(const word of [koFixtures.roboflow_cards_display_license_obligations_hosted_model.text,'27',koFixtures.roboflow_cards_display_license_obligations_hosted_model.text_2,'dog, cat',koFixtures.roboflow_cards_display_license_obligations_hosted_model.text_3,koFixtures.roboflow_cards_display_license_obligations_hosted_model.text_4,koFixtures.roboflow_cards_display_license_obligations_hosted_model.text_5])assert.ok(html.includes(word));
 assert.ok(!html.includes('data-extension-consent'));assert.ok(!html.includes('<img'));
});
test('collection is default off native-only and audit cannot open on remote admin-ineligible origin',()=>{
 const html=ext.renderReferences({can_write:true,task_options:{}},{can_admin:false,identity:{enabled:false,collect_enabled:false}},form);
 assert.ok(html.includes(koFixtures.collection_is_default_off_native_only_and.includes_text));assert.ok(html.includes(koFixtures.collection_is_default_off_native_only_and.includes_text_2));
 assert.match(html,/data-extension-action="identity-collections"[^>]+disabled/);
 assert.match(html,/data-extension-action="identity-audit"[^>]+disabled/);
 assert.ok(!html.includes('collection-query'));assert.ok(!html.includes('candidate-select'));assert.ok(!html.includes('<img'));
});
test('collection user action invokes native dialog without serializing query or sources',()=>{
 const calls=[];const bridge={watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}},openCollections:()=>calls.push('native-collection')};
 ext.install({taskExtensions:bridge},{extensionSnapshot:()=>({state:{task_options:{}}})});
 assert.deepEqual(calls,[]);ext.action('identity-collections');assert.deepEqual(calls,['native-collection']);ext.destroy();
});
test('four identity status values are informational and collected realtime starts off separately',()=>{
 const html=ext.renderReferences({can_write:true,task_options:{}},{can_admin:true,identity:{enabled:true,realtime_enabled:true,collect_enabled:true,collected_realtime_enabled:false,persons:[]}},form);
 assert.ok(html.includes(koFixtures.four_identity_status_values_are_informational_and.includes_text));
 assert.match(html,new RegExp(koFixtures.four_identity_status_values_are_informational_and.pattern));
 assert.ok(html.includes(koFixtures.four_identity_status_values_are_informational_and.includes_text_2));assert.ok(html.includes(koFixtures.four_identity_status_values_are_informational_and.includes_text_3));
 assert.ok(!html.includes('data-extension-field="collected_realtime"'));
});
test('same-server status updates retain model consent but changed candidate or server removes it',()=>{
 const base={server_instance_id:'srv_same',can_write:true,busy:false,concept:'pothole',sources:[],candidates:[card],detectors:[]};
 ext.accept(base);ext.snapshot().draft.consents.add(card.card_id);
 ext.accept({...base,message:koFixtures.same_server_status_updates_retain_model_consent.message});assert.ok(ext.snapshot().draft.consents.has(card.card_id));
 ext.accept({...base,candidates:[{...card,license:'cc-by'}]});assert.equal(ext.snapshot().draft.consents.size,0);
 ext.snapshot().draft.consents.add(card.card_id);ext.accept({...base,server_instance_id:'srv_other'});assert.equal(ext.snapshot().draft.consents.size,0);
 ext.snapshot().draft.consents.add(card.card_id);ext.accept({...base,server_instance_id:'srv_other',can_write:false});assert.equal(ext.snapshot().draft.consents.size,0);
 ext.destroy();
});
test('new reference image resets previous pixel selection rather than reusing old crop coordinates',()=>{
 ext.accept({server_instance_id:'srv_reference',can_write:true});
 const photo={can_write:true,task_options:{},reference_input:{kind:'image',input_id:'in_first',probe:{width:300,height:200}}};
 ext.renderReferences(photo);ext.snapshot().draft.region=['0','0','100','100'];
 ext.renderReferences(photo);assert.equal(ext.regionValue(photo),'in_first#0,0,100,100');
 ext.renderReferences({...photo,reference_input:{...photo.reference_input,input_id:'in_second'}});
 assert.deepEqual(ext.snapshot().draft.region,['','','','']);ext.destroy();
});
test('command recovery is explicit and async never presents fake progress or cancel',()=>{
 const calls=[];ext.install({taskExtensions:{watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}},checkCommand:()=>calls.push('lookup'),cancelCommand:()=>calls.push('cancel')}},{extensionSnapshot:()=>({state:{task_options:{}}})});
 ext.accept({busy:false,can_write:false,command:{command_id:'fixture_command',kind:'model.install',state:'interrupted'},sources:[],candidates:[],detectors:[]});
 const html=ext.render({task_options:{}});assert.ok(html.includes(koFixtures.command_recovery_is_explicit_and_async_never.includes_text));assert.ok(html.includes(koFixtures.command_recovery_is_explicit_and_async_never.includes_text_2));
 assert.equal(calls.length,0);ext.action('check-command');assert.deepEqual(calls,['lookup']);
 ext.accept({busy:true,can_write:false,command:{command_id:'fixture_command',kind:'model.install',state:'started'},sources:[],candidates:[],detectors:[]});
 const running=ext.render({task_options:{}});assert.ok(running.includes(koFixtures.command_recovery_is_explicit_and_async_never.includes_text_3));
 assert.ok(!running.includes('<progress'));assert.ok(!running.includes('data-extension-action="cancel'));   // Do not invent progress when the server does not provide it.
 ext.action('cancel-command');assert.deepEqual(calls,['lookup']);
 // Show the progress bar and cancel button only when advertised by the server (2026-10-11).
 ext.accept({busy:true,can_write:false,can_cancel:true,command:{command_id:'fixture_command',kind:'model.install',state:'started'},
   command_progress:{phase:'downloading',bytes_done:4e8,bytes_total:1e9,percent:40,files_done:1,files_total:3,rate_bytes_per_s:5e7,eta_s:12,cancellable:true,cancel_requested:false},sources:[],candidates:[],detectors:[]});
 const progress=ext.render({task_options:{}});
 assert.ok(progress.includes('<progress max="100" value="40.0"'));assert.ok(progress.includes('400.0 MB / 1000.0 MB'));assert.ok(progress.includes(koFixtures.command_recovery_is_explicit_and_async_never.includes_text_4));
 assert.ok(progress.includes('data-extension-action="cancel-command"'));
 ext.action('cancel-command');assert.deepEqual(calls,['lookup','cancel']);
 ext.accept({busy:true,can_write:false,can_cancel:false,command:{command_id:'fixture_command',kind:'model.install',state:'started'},
   command_progress:{phase:'verifying',bytes_done:1e9,bytes_total:1e9,percent:100,files_done:3,files_total:3,rate_bytes_per_s:null,eta_s:null,cancellable:false,cancel_requested:false},sources:[],candidates:[],detectors:[]});
 const checking=ext.render({task_options:{}});assert.ok(checking.includes(koFixtures.command_recovery_is_explicit_and_async_never.includes_text_5));assert.ok(!checking.includes('data-extension-action="cancel'));
 ext.accept({busy:false,can_write:true,command:{command_id:'fixture_command',kind:'model.install',state:'cancelled'},sources:[],candidates:[],detectors:[]});
 assert.ok(ext.render({task_options:{}}).includes(koFixtures.command_recovery_is_explicit_and_async_never.includes_text_6));ext.destroy();
});
test('read-only connection may inspect redacted audit while private settings remain disabled',()=>{
 const html=ext.renderReferences({task_options:{}},{can_read:true,can_admin:false,busy:false,identity:{enabled:false}},form);
 assert.match(html,/data-extension-action="identity-settings"[^>]+disabled/);
 assert.match(html,/data-extension-action="identity-audit"[^>]*>/);
 assert.ok(!/data-extension-action="identity-audit"[^>]*disabled/.test(html));
});


test('extension views keep model preparation, identity controls and candidates separate',()=>{
  ext.accept({busy:false,can_write:true,can_admin:true,can_read:true,sources:[{source:'hf',name:'Hugging Face',search:true}],candidates:[card],detectors:[],identity:{enabled:false,persons:[]}});
  const photo={can_write:true,busy:false,task_options:{}};
  const model=ext.render(photo,'models');assert.ok(model.includes('task-model-library'));assert.ok(!model.includes('task-identity'));assert.ok(!model.includes('identity-collections'));
  const identity=ext.render(photo,'identity');assert.ok(identity.includes(koFixtures.extension_views_keep_model_preparation_identity_controls.includes_text));assert.ok(identity.includes('identity-settings'));assert.ok(!identity.includes('task-model-library'));assert.ok(!identity.includes('identity-collections'));
  const references=ext.render(photo,'references');assert.ok(references.includes('choose-reference'));assert.ok(references.includes('identity-collections'));assert.ok(!references.includes('identity-settings'));
  const activity=ext.render(photo,'activity');assert.ok(!activity.includes('task-model-library'));assert.ok(!activity.includes('task-references'));
  assert.ok(model.includes('data-extension-view="models"'));assert.ok(!model.includes('<select'));
  ext.destroy();
});

test('source button changes only the local search source and does not search or download',()=>{
  const calls=[];ext.install({taskExtensions:{getState:()=>{},watch:()=>{},stateChanged:{connect:()=>{}},searchModels:r=>calls.push(r)}},null);
  ext.accept({can_write:true,busy:false,sources:[{source:'hf',search:true},{source:'roboflow',search:true},{source:'kaggle',search:false}],candidates:[],detectors:[]});
  ext.action('source-choice','roboflow');assert.equal(ext.snapshot().draft.source,'roboflow');assert.deepEqual(calls,[]);
  ext.action('source-choice','kaggle');assert.equal(ext.snapshot().draft.source,'roboflow');ext.destroy();
});

const onnxCard={...card,title:'ONNX fixture',format:'onnx',runtime:'onnxruntime',labels:[],label_map_suggestion:undefined,
  onnx:{file:null,files:[{file:'small.onnx',mb:1},{file:'large.onnx',mb:2}]}};
const notice={consent_key:'future_model_notice',text:koFixtures.shared.text,version:'fixture-v1',future_field:{language:'ko'}};
function modelBridge(){const calls=[];ext.destroy();ext.install({taskExtensions:{watch:()=>{},getState:()=>{},stateChanged:{connect:()=>{}},
  installModel:v=>calls.push(['install',JSON.parse(v)]),registerServerModel:v=>calls.push(['file',JSON.parse(v)]),copyExportExample:v=>calls.push(['copy',v])}},null);
  const state={server_instance_id:'srv_onnx',can_write:true,busy:false,concept:'pothole',sources:[],candidates:[onnxCard],detectors:[]};ext.accept(state);return {calls,state,draft:ext.snapshot().draft};}
test('ONNX empty metadata is sent without an invented score, labels or mapping',()=>{
  const {calls,draft}=modelBridge();ext.action('onnx-file',JSON.stringify([onnxCard.card_id,'small.onnx']));draft.consents.add(onnxCard.card_id);
  ext.action('install-model',onnxCard.card_id);assert.equal(calls.length,1);assert.equal(calls[0][1].file,'small.onnx');
  for(const key of ['label_map','labels','score_min'])assert.ok(!Object.hasOwn(calls[0][1],key));ext.destroy();
});
test('post-download notice is exact escaped copy and requires a new manual check',()=>{
  const {calls,state,draft}=modelBridge();draft.files.set(onnxCard.card_id,'small.onnx');
  const review={mode:'hf',card_id:onnxCard.card_id,concept:'pothole',file:'small.onnx',notices:[notice]};
  ext.accept({...state,model_review:review,error:{code:'consent_required',message:koFixtures.post_download_notice_is_exact_escaped_copy.message,details:{notice,consent_key:notice.consent_key}}});
  const html=ext.renderCard(onnxCard,ext.snapshot().state,draft);assert.ok(html.includes(koFixtures.post_download_notice_is_exact_escaped_copy.includes_text));
  assert.ok(!html.includes('<script>'));draft.consents.add(onnxCard.card_id);ext.action('install-model',onnxCard.card_id);assert.equal(calls.length,0);
  draft.noticeConsents.add(JSON.stringify([onnxCard.card_id,notice]));ext.action('install-model',onnxCard.card_id);
  assert.equal(calls.length,1);assert.equal(calls[0][1].consent.future_model_notice,true);ext.destroy();
});
test('candidate notice composition does not mutate the recorded server review during rendering',()=>{
  const {state,draft}=modelBridge();draft.files.set(onnxCard.card_id,'small.onnx');
  const current={...state,candidates:[{...onnxCard,license_notice:notice}],model_review:{mode:'hf',card_id:onnxCard.card_id,concept:'pothole',file:'small.onnx',notices:[]}};
  ext.accept(current);const before=JSON.stringify(current);const html=ext.renderCard(current.candidates[0],current,draft);
  assert.ok(html.includes(koFixtures.candidate_notice_composition_does_not_mutate_the.includes_text));assert.equal(JSON.stringify(current),before);ext.destroy();
});
test('changing file clears old post-download notice and sends the new file without old consent',()=>{
  const {calls,state,draft}=modelBridge();draft.files.set(onnxCard.card_id,'small.onnx');
  ext.accept({...state,model_review:{mode:'hf',card_id:onnxCard.card_id,concept:'pothole',file:'small.onnx',notices:[notice]},error:{code:'consent_required',details:{notice}}});
  draft.noticeConsents.add(JSON.stringify([onnxCard.card_id,notice]));ext.action('onnx-file',JSON.stringify([onnxCard.card_id,'large.onnx']));
  assert.equal(draft.noticeConsents.size,0);assert.ok(!ext.renderCard(onnxCard,ext.snapshot().state,draft).includes(koFixtures.changing_file_clears_old_post_download_notice.includes_text));
  draft.consents.add(onnxCard.card_id);ext.action('install-model',onnxCard.card_id);assert.equal(calls[0][1].file,'large.onnx');
  assert.deepEqual(calls[0][1].consent,{download:true});ext.destroy();
});
test('class count error shows actual contract field and manual names and mapping survive updates',()=>{
  const {calls,state,draft}=modelBridge();draft.files.set(onnxCard.card_id,'small.onnx');draft.labels.set(onnxCard.card_id,'crack\npothole');draft.maps.set(onnxCard.card_id,'{"pothole":"pothole"}');
  ext.accept({...state,model_review:{mode:'hf',card_id:onnxCard.card_id,concept:'pothole',file:'small.onnx',notices:[]},
    error:{code:'labels_required',message:koFixtures.class_count_error_shows_actual_contract_field.message,details:{class_count_candidates:[2,3],output_shape:[1,7,8400]}}});
  const html=ext.renderCard(onnxCard,ext.snapshot().state,draft);assert.ok(html.includes(koFixtures.class_count_error_shows_actual_contract_field.includes_text));assert.ok(html.includes('crack\npothole'));
  draft.consents.add(onnxCard.card_id);ext.action('install-model',onnxCard.card_id);assert.deepEqual(calls[0][1].labels,['crack','pothole']);assert.deepEqual(calls[0][1].label_map,{pothole:'pothole'});ext.destroy();
});
test('server file registration is explicit, carries a server path and never a local upload',()=>{
  const {calls,draft}=modelBridge();draft.serverPath='/server/models/test.onnx';draft.serverConcept='pothole';
  ext.action('register-server-model');assert.equal(calls.length,0);draft.serverConsent=true;ext.action('register-server-model');assert.equal(calls.length,1);
  assert.equal(calls[0][0],'file');assert.equal(calls[0][1].path,'/server/models/test.onnx');assert.equal(calls[0][1].consent.register,true);
  assert.ok(!Object.hasOwn(calls[0][1],'card_id'));assert.ok(!Object.hasOwn(calls[0][1].consent,'download'));assert.equal(draft.serverConsent,false);ext.destroy();
});
test('normalized server-file target still shows the exact license notice and requires its explicit consent',()=>{
  for(const [requested,normalized] of [['potholes','pothole'],['POTHOLES','pothole'],['ROAD  DEFECTS','road defect']]){
    const {calls,state,draft}=modelBridge();draft.serverPath='/server/models/test.onnx';draft.serverConcept=requested;
    ext.accept({...state,model_review:{mode:'file',path:draft.serverPath,concept:normalized,notices:[notice]},error:{code:'consent_required',message:koFixtures.normalized_server_file_target_still_shows_the.message,details:{notice}}});
    const html=ext.renderServerFile(ext.snapshot().state,draft);assert.ok(html.includes(koFixtures.normalized_server_file_target_still_shows_the.includes_text),requested);assert.equal(draft.serverConcept,requested);
    draft.serverConsent=true;ext.action('register-server-model');assert.equal(calls.length,0);
    draft.noticeConsents.add(JSON.stringify(['server-file',notice]));ext.action('register-server-model');
    assert.equal(calls.length,1);assert.equal(calls[0][1].concept,requested);assert.equal(calls[0][1].consent.future_model_notice,true);ext.destroy();
  }
});
test('server switch removes server-file registration and notice checks even with no candidates',()=>{
  const {state,draft}=modelBridge();ext.accept({...state,candidates:[]});draft.serverConsent=true;draft.noticeConsents.add(JSON.stringify(['server-file',notice]));
  ext.accept({...state,server_instance_id:'srv_new',candidates:[]});assert.equal(draft.serverConsent,false);assert.equal(draft.noticeConsents.size,0);ext.destroy();
});
test('pt export example is escaped, copy-only, and does not offer installation',()=>{
  const {calls,state}=modelBridge(),pt={...card,runnable:false,format:'pt',export_hint:{what:koFixtures.pt_export_example_is_escaped_copy_only.what,caution:koFixtures.pt_export_example_is_escaped_copy_only.caution,example:'yolo export model=fixture.pt format=onnx'}};
  ext.accept({...state,candidates:[pt]});const html=ext.renderCard(pt,ext.snapshot().state,ext.snapshot().draft);
  for(const text of [koFixtures.pt_export_example_is_escaped_copy_only.text,koFixtures.pt_export_example_is_escaped_copy_only.text_2,koFixtures.pt_export_example_is_escaped_copy_only.text_3,koFixtures.pt_export_example_is_escaped_copy_only.text_4])assert.ok(html.includes(text));
  assert.ok(!html.includes('data-extension-action="install-model"'));assert.equal(calls.length,0);ext.action('copy-export',pt.card_id);assert.deepEqual(calls,[['copy',pt.card_id]]);ext.destroy();
});
