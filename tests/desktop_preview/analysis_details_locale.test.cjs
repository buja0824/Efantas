'use strict';
const koFixtures = require('./fixtures/ko/analysis_details_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const safe=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function harness(){
  const events=new Map(),calls=[];
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],getElementById:()=>null,
    addEventListener(name,fn){events.set(name,[...(events.get(name)||[]),fn]);},
    removeEventListener(name,fn){events.set(name,(events.get(name)||[]).filter(row=>row!==fn));},
    dispatchEvent(event){for(const fn of events.get(event.type)||[])fn(event);}};
  const root=vm.createContext({document,Intl,console,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  const bridge=new Proxy({}, {get:(_,name)=>(...args)=>calls.push([name,...args])});
  const ui=root.EfantasPhotoTasks,locale=root.EfantasLocale,controller=ui.create(bridge);
  return {root,ui,locale,controller,calls};
}
const ready=extra=>({connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:'detail-fixture',input:data('inputs.register_path').input,...extra});

test('quality labels switch language while metric keys, values, scope, and readiness explanations stay literal',()=>{
  const h=harness(),metrics={[koFixtures.quality_labels_switch_language_while_metric_keys.key]:0.876,other:'unreliable(n=3)',unknown:'unmeasured',count:0};
  const readiness={state:'needs_setup',reasons:[{code:'dependency_missing',required_capability:'ocr.text',message:koFixtures.quality_labels_switch_language_while_metric_keys.message}]};
  const quality={confirmed:false,basis:'measured',scope:koFixtures.quality_labels_switch_language_while_metric_keys.scope,metrics};
  const before=JSON.stringify({readiness,quality});h.locale.setLanguage('en');
  const html=h.ui.renderReadiness(readiness,quality,'image');
  for(const text of ['Condition or metric','Measurement status','Value','No measurement evidence','Accuracy for this image is unverified','Unreliable measurement','Prepare OCR on the server'])assert.ok(html.includes(text),text);
  for(const text of [safe(readiness.reasons[0].message),safe(quality.scope),koFixtures.quality_labels_switch_language_while_metric_keys.text,'0.876','unreliable(n=3)','<td>0</td>','dependency_missing','ocr.text'])assert.ok(html.includes(text),text);
  assert.doesNotMatch(html,/<script>|\{input\}/);assert.equal(JSON.stringify({readiness,quality}),before);assert.deepEqual(h.calls,[]);
});

test('plan settings translate only app labels and retain model IDs, params, licenses, limits, and pending edits',()=>{
  const h=harness(),plan=data('plans.ready').plan;
  plan.quality={confirmed:false,basis:'none',scope:koFixtures.plan_settings_translate_only_app_labels_and.scope};
  plan.licenses=[{card_id:koFixtures.plan_settings_translate_only_app_labels_and.card_id,license:koFixtures.plan_settings_translate_only_app_labels_and.license,commercial_use:'conditional',obligations:[koFixtures.plan_settings_translate_only_app_labels_and.obligations_text],evidence:[{url:'https://example.invalid/license',description:koFixtures.plan_settings_translate_only_app_labels_and.description}]}];
  const state=ready({plan,capabilities:{plan_edits:{allowed:{detector:{values:['coco','open'],meaning:koFixtures.plan_settings_translate_only_app_labels_and.meaning},score_min:{min:0.1,max:0.9,meaning:koFixtures.plan_settings_translate_only_app_labels_and.meaning_2},verifier:{values:[true,false],meaning:koFixtures.plan_settings_translate_only_app_labels_and.meaning_3}}}}}),overrides={score_min:0.6};
  const before=JSON.stringify({state,overrides});h.locale.setLanguage('en');
  const html=h.ui.renderPlan(plan,plan.readiness,null)+h.ui.renderPlanEditor(state,overrides);
  for(const text of ['Model licenses (1)','Recorded as conditional','Execution settings','Apply edits and create a plan','unapplied edits','Allowed range: 0.1–0.9'])assert.ok(html.includes(text),text);
  for(const text of [plan.plan_id,koFixtures.plan_settings_translate_only_app_labels_and.text,safe(plan.licenses[0].license),safe(plan.licenses[0].obligations[0]),koFixtures.plan_settings_translate_only_app_labels_and.text_2,'value="0.6"'])assert.ok(html.includes(text),text);
  assert.equal(JSON.stringify({state,overrides}),before);assert.deepEqual(h.calls,[]);
});

test('interpretation details translate warnings and known labels without translating requests, claims, or server text',()=>{
  const h=harness(),task=data('tasks.create').task;
  task.request=koFixtures.interpretation_details_translate_warnings_and_known_labels.request;task.roles=[{role_id:'p',concept:'person'}];task.output={role_id:'p',kind:'matches'};
  task.conditions=[{condition_id:'color-id',role_id:'p',attribute:'top.color',value:'red',operator:'equals'}];
  const interpretation={profile:'external',model:koFixtures.interpretation_details_translate_warnings_and_known_labels.model,summary:koFixtures.interpretation_details_translate_warnings_and_known_labels.summary,unexpressed:[koFixtures.interpretation_details_translate_warnings_and_known_labels.unexpressed_text],warnings:[{code:'concept_not_covered',message:koFixtures.interpretation_details_translate_warnings_and_known_labels.message,path:'roles.0'}],assumptions:[koFixtures.interpretation_details_translate_warnings_and_known_labels.assumptions_text]};
  const before=JSON.stringify({task,interpretation});h.locale.setLanguage('en');
  const html=h.ui.renderTask(task,interpretation,'researcher');
  for(const text of ['LLM interpretation','Objects and conditions','Condition ID','Top color','Red','Check for omitted request details','A requested object may be missing'])assert.ok(html.includes(text),text);
  for(const text of [safe(task.request),interpretation.model,interpretation.summary,koFixtures.interpretation_details_translate_warnings_and_known_labels.text,safe(interpretation.warnings[0].message),koFixtures.interpretation_details_translate_warnings_and_known_labels.text_2])assert.ok(html.includes(text),text);
  assert.equal(JSON.stringify({task,interpretation}),before);assert.deepEqual(h.calls,[]);
});

test('OCR and captured-frame details preserve literal text, score and object associations across languages',()=>{
  const h=harness(),inputId='frame-input',object={input_id:inputId,frame_index:4,object_id:koFixtures.ocr_and_captured_frame_details_preserve_literal.object_id};
  const target={label:'text',object_ref:object,frame_ref:{captured_at:'2026-10-13T00:00:00Z'},role_id:'line'};
  const group={target,texts:[{status:'read',text:koFixtures.ocr_and_captured_frame_details_preserve_literal.text,score:0.91}],parent:null,evidence:[]};
  const state={plan:{nodes:[{block:'source.session_frame'},{block:'detect.text',params:{role_id:'line'}}]},task:{roles:[{role_id:'line',concept:'text'}],output:{role_id:'line'}},run:{input_ids:[inputId]}};
  const before=JSON.stringify({state,group});h.locale.setLanguage('en');
  const html=h.ui.renderReadObjects(state,{readings:[group]},'general');
  assert.match(html,/<h3>Read text<\/h3>/);assert.match(html,/Reading score/);assert.match(html,/0.91/);assert.ok(html.includes(safe(group.texts[0].text)));assert.ok(html.includes(koFixtures.ocr_and_captured_frame_details_preserve_literal.includes_text));
  assert.doesNotMatch(html,/<img>/);assert.equal(JSON.stringify({state,group}),before);assert.deepEqual(h.calls,[]);
});

test('timeline and progress show the real partial range and retain exact evidence actions across languages',()=>{
  const h=harness(),run=data('runs.video_appearances_color').run,plan=data('plans.video_appearances_color').plan;
  const state={input:{kind:'video',input_id:run.input_ids[0]},run,plan,timeline:data('runs.video_timeline').timeline,evidence:data('runs.video_appearances_evidence').evidence};
  state.timeline.processed={samples:40,frames_read:240,first_pts_s:0,last_pts_s:7.8,target_fps:5,effective_fps:4.9,complete:false,stopped:'max_samples'};
  const before=JSON.stringify(state),ko=h.ui.renderTimeline(state);h.locale.setLanguage('en');const en=h.ui.renderTimeline(state);
  for(const text of ['Appearance timeline','Partial result processed only through 7.80s','Maximum sampled frames reached','Target sample rate','Appearance events in time order'])assert.ok(en.includes(text),text);
  assert.ok(ko.includes(koFixtures.timeline_and_progress_show_the_real_partial.includes_text));assert.match(en,/4.9/);
  const actions=html=>Array.from(html.matchAll(/data-photo-action="([^"]+)"/g),m=>m[1]);assert.deepEqual(actions(en),actions(ko));
  assert.equal(JSON.stringify(state),before);assert.deepEqual(h.calls,[]);
});

test('candidate reviews localize consent labels while keeping claims, provider notes, images and approval guards',()=>{
  const h=harness(),packet=responses['runs.confirmation_local_available'].body,info=structuredClone(packet.data.confirmation);
  const task={task_id:'task-detail',conditions:info.conditions.map(c=>({...c,kind:'attribute',role_id:'vehicle'}))};
  const items=info.targets.flatMap(t=>[{kind:'detection',role_id:'vehicle',label:'vehicle',object_ref:t.object_ref,frame_ref:t.frame_ref,bbox:t.bbox},{kind:'attribute',object_ref:t.object_ref,condition_id:t.condition_id,truth:'unknown',reason_code:'needs_confirmation'}]);
  const state=ready({server_instance_id:packet.server_instance_id,task,run:{run_id:info.run_id,task_id:task.task_id,input_ids:[info.targets[0].object_ref.input_id],state:'succeeded',result:{data:{items},evidence_ids:[],complete:false}},confirmation:info,confirmation_images:{},confirmation_can_user:true});
  const before=JSON.stringify(state);h.locale.setLanguage('en');const html=h.ui.renderConfirmation(state,'general');
  for(const text of ['Review candidates','Current reviewed result','Review with the server’s local vision model','I agree to send','Review candidates with a local model','Candidate 1'])assert.ok(html.includes(text),text);
  assert.match(html,/confirmation-external[^>]*disabled/);assert.match(html,/confirmation-review[^>]*disabled/);
  assert.ok(html.includes(safe(info.conditions[0].claim)));assert.equal(JSON.stringify(state),before);assert.deepEqual(h.calls,[]);
});

test('language-only renders preserve draft, pending plan edits, every consent and state, with zero bridge operations',()=>{
  const h=harness(),state=ready({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true,plan_review_token:'approved-fixture',capabilities:{plan_edits:{allowed:{detector:{values:['coco','open']},score_min:{min:0.1,max:0.9}}}}});
  h.controller.accept(state);
  h.controller.action('plan-edit-choice',JSON.stringify({scope:h.ui.planScope(h.controller.snapshot().state),name:'detector',value:'open'}));
  h.controller.setDraft('requestText',koFixtures.language_only_renders_preserve_draft_pending_plan.set_draft_text);h.controller.setDraft('confirmed',true);h.controller.setDraft('captureConsent',true);h.controller.setDraft('quickConsent',true);
  assert.equal(h.controller.snapshot().planOverrides.detector,'open');
  for(const key of ['confirmed','captureConsent','quickConsent'])assert.equal(h.controller.snapshot().draft[key],true);
  const before=JSON.stringify(h.controller.snapshot());
  for(const language of ['en','ko','en']){h.locale.setLanguage(language);for(const view of ['compose','activity','results'])h.controller.render('researcher',view);assert.equal(JSON.stringify(h.controller.snapshot()),before);}
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('missing locale support still formats fallback counts rather than exposing placeholders',()=>{
  const root=vm.createContext({Intl}),source=fs.readFileSync(path.join(desktop,'photo-tasks.js'),'utf8');vm.runInContext(source,root);
  const html=root.EfantasPhotoTasks.renderReadiness(null,{confirmed:false,basis:'none'},'image');
  assert.ok(html.includes('Accuracy for this image is unverified'));assert.doesNotMatch(html,/\{input\}/);
});

test('blocked actions translate next-step guidance while keeping selectors, permissions and native reasons unchanged',()=>{
  const h=harness(),draft={...h.controller.snapshot().draft,screenMode:'window'};
  const cases=[
    [ready({input:null}),'compose-step','request',/Complete input selection/],
    [ready({input:null}),'submit-form','',/Choose a photo/],
    [ready({task:data('tasks.create').task,task_confirmed:true,plan:data('plans.ready').plan}),'confirm-task','',/confirmation checkbox/],
    [ready({pending_command:{uncertain:true}}),'reset','',/previous request result/],
    [ready({run:{state:'running'}}),'reset','',/Analysis is running/],
    [ready({session_sources:{screen:{windows:[]}}}),'session-start','',/Select a window/],
    [ready({capabilities:{quick_answer:{how:'supported'}}}),'quick-start','',/estimated cost/],
  ];
  for(const [state,action,value,expected] of cases){
    const before=JSON.stringify({state,draft}),ko=h.ui.photoActionBlock(state,draft,action,value);h.locale.setLanguage('en');
    const en=h.ui.photoActionBlock(state,draft,action,value);assert.match(en.message,expected);
    for(const key of ['selector','target','profileUnavailable'])assert.equal(en[key],ko[key]);
    assert.equal(JSON.stringify({state,draft}),before);h.locale.setLanguage('ko');
  }
  h.locale.setLanguage('en');const native=koFixtures.blocked_actions_translate_next_step_guidance_while.native;
  assert.equal(h.ui.photoActionBlock(ready({can_write:false,mutation_blocker:native}),draft,'reset').message,native);
  assert.deepEqual(h.calls,[]);
});

test('server capture labels and dynamic camera coordinates translate without changing source IDs or consent',()=>{
  const h=harness(),state=ready({capabilities:{sessions:{kinds:['camera','screen'],preview:true}},session_sources:{camera:{available:true,devices:[{device:0,name:koFixtures.server_capture_labels_and_dynamic_camera_coordinates.name}]},screen:{available:true,modes:['full','region'],monitors:[{name:koFixtures.server_capture_labels_and_dynamic_camera_coordinates.name_2,rect:[0,0,1920,1080]}],windows:[]},limits:{fps:[1,10],buffer_s:[2,60]},storage:koFixtures.server_capture_labels_and_dynamic_camera_coordinates.storage}});
  const draft={...h.controller.snapshot().draft,sessionKind:'camera',sessionDevice:'0',sessionFps:'5',sessionBuffer:'15',captureConsent:true};
  const before=JSON.stringify({state,draft}),ko=h.ui.renderSessions(state,draft,false);h.locale.setLanguage('en');const en=h.ui.renderSessions(state,draft,false);
  for(const text of ['View a camera or screen live','Start capture session','Capture rate (frames/second)','I agree to capture','Server PC camera'])assert.ok(en.includes(text),text);
  assert.ok(en.includes(koFixtures.server_capture_labels_and_dynamic_camera_coordinates.includes_text));assert.ok(en.includes(koFixtures.server_capture_labels_and_dynamic_camera_coordinates.includes_text_2));
  assert.match(en,/photo-capture-consent[^>]+checked/);
  const values=html=>Array.from(html.matchAll(/data-value="([^"]*)"/g),m=>m[1]);assert.deepEqual(values(en),values(ko));
  assert.equal(JSON.stringify({state,draft}),before);assert.deepEqual(h.calls,[]);
});

test('quick external questions keep the exact quote, text and transfer consent when changing display language',()=>{
  const h=harness(),state=ready({capabilities:{quick_answer:{how:'supported'}}}),draft={...h.controller.snapshot().draft,quickText:koFixtures.quick_external_questions_keep_the_exact_quote.quick_text,quickConsent:true};
  state.quick_quote={input_id:state.input.input_id,server_instance_id:state.server_instance_id,text:draft.quickText,available:true,sends_external:true,consent_required:'external_send',quote_id:'a'.repeat(64),provider:koFixtures.quick_external_questions_keep_the_exact_quote.provider,provider_model:koFixtures.quick_external_questions_keep_the_exact_quote.provider_model,what_is_sent:koFixtures.quick_external_questions_keep_the_exact_quote.what_is_sent,privacy:koFixtures.quick_external_questions_keep_the_exact_quote.privacy,note:koFixtures.quick_external_questions_keep_the_exact_quote.note,estimate:{cost_usd:0.001,basis:koFixtures.quick_external_questions_keep_the_exact_quote.basis}};
  state.quick_answer={state:'succeeded',answer:koFixtures.quick_external_questions_keep_the_exact_quote.answer,note:koFixtures.quick_external_questions_keep_the_exact_quote.note_2,cost_usd:0.001,seconds:2,sent:koFixtures.quick_external_questions_keep_the_exact_quote.sent};
  const before=JSON.stringify({state,draft});h.locale.setLanguage('en');const html=h.ui.renderQuickAnswer(state,draft,false);
  for(const text of ['Ask an external LLM directly','Review data and estimated cost','Agree and send the question','No block evidence','Actual cost (USD)','I agree to send'])assert.ok(html.includes(text),text);
  for(const text of [safe(draft.quickText),koFixtures.quick_external_questions_keep_the_exact_quote.text,koFixtures.quick_external_questions_keep_the_exact_quote.text_2,koFixtures.quick_external_questions_keep_the_exact_quote.text_3,koFixtures.quick_external_questions_keep_the_exact_quote.text_4,safe(state.quick_answer.answer),koFixtures.quick_external_questions_keep_the_exact_quote.text_5,'0.001'])assert.ok(html.includes(text),text);
  assert.match(html,/photo-quick-consent[^>]+checked/);assert.equal(JSON.stringify({state,draft}),before);assert.deepEqual(h.calls,[]);
});

test('attribute and video forms localize labels while preserving raw vocabulary values, comparisons and scope options',()=>{
  const h=harness(),capabilities={attributes:{domain:'urban_street',targets:{person:{'top.color':['red','black']}},operators:['equals','not_equals']},models:[{block:'detect',concepts:['person']},{block:'detect.open',card_id:koFixtures.attribute_and_video_forms_localize_labels_while.card_id,open_vocabulary:{language:'en',pattern:'^[a-z][a-z \\-]{0,40}$',example:'cup',note:koFixtures.attribute_and_video_forms_localize_labels_while.note}}],inputs:{kinds:['image','video'],video:{extensions:['.mp4'],upload_max_bytes:1048576,note:koFixtures.attribute_and_video_forms_localize_labels_while.note_2}},actions:{count:{scopes:['frame','unique_tracks','appearances'],condition_kinds:['attribute','text']},find:{condition_kinds:['attribute','text']},track:{inputs:['video']}}};
  const draft={...h.controller.snapshot().draft,kind:'video',videoAction:'count',videoScope:'appearances',videoTarget:'person',attributeDomain:'urban_street',attributeTarget:'person',conditions:[{row_id:'row1',attribute:'top.color',value:'red',operator:'not_equals'}]};
  const state=ready({input:{kind:'camera',input_id:'video-fixture'},capabilities});
  const before=JSON.stringify({state,draft}),ko=h.ui.renderAttributeForm(draft,capabilities)+h.ui.renderVideoForm(state,draft,false);h.locale.setLanguage('en');const en=h.ui.renderAttributeForm(draft,capabilities)+h.ui.renderVideoForm(state,draft,false);
  for(const text of ['Condition 1','Attribute: Top color','Value: Red (red)','Red (red)','Add an attribute condition','English object name','Count appearances','One current frame','Example: dog, person, german shepherd'])assert.ok(en.includes(text),text);
  const values=html=>Array.from(html.matchAll(/data-value="([^"]*)"/g),m=>m[1]);assert.deepEqual(values(en),values(ko));
  assert.equal(JSON.stringify({state,draft}),before);assert.deepEqual(h.calls,[]);
});

test('identity policy navigation translates UI guidance while keeping policy codes and exclusion statements intact',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const [code,expected] of [['policy_person_phrase_disabled','Check free-text person settings'],['person_description_in_concept','Review the request as a person search'],['policy_identity_collected_realtime_disabled','Choose one of these options']]){
    const readiness={state:'unsupported',reasons:[{code,message:koFixtures.identity_policy_navigation_translates_ui_guidance_while.message}]},before=JSON.stringify(readiness),html=h.ui.renderReadiness(readiness,null);
    assert.ok(html.includes(expected));assert.ok(html.includes(code));assert.ok(html.includes(koFixtures.identity_policy_navigation_translates_ui_guidance_while.includes_text));
    assert.doesNotMatch(html,/data-photo-action="(?:start-run|confirmation-local|confirmation-external)"/);assert.equal(JSON.stringify(readiness),before);
  }
  const scope=koFixtures.identity_policy_navigation_translates_ui_guidance_while.scope;
  const quality={confirmed:false,basis:'none',scope},plan={plan_id:'locale-exclusions',plan_revision:2};
  const facts={...plan,excluded_references:3},before=JSON.stringify({quality,plan,facts});
  for(const [language,neutral,unknown,live,specific,collection] of [
    ['en','Some references were excluded from this analysis','The exclusion reason is unavailable.','Some references were excluded from this live analysis','Only references you added directly are used.','collection is disabled or its consent is pending'],
    ['ko',koFixtures.identity_policy_navigation_translates_ui_guidance_while.text,koFixtures.identity_policy_navigation_translates_ui_guidance_while.text_2,koFixtures.identity_policy_navigation_translates_ui_guidance_while.text_3,koFixtures.identity_policy_navigation_translates_ui_guidance_while.text_4,koFixtures.identity_policy_navigation_translates_ui_guidance_while.text_5],
  ]){
    h.locale.setLanguage(language);
    for(const context of [undefined,{plan_facts:facts}]){
      const html=h.ui.renderReadiness(null,quality,'video',plan,context);
      assert.ok(html.includes(neutral));assert.ok(html.includes(unknown));
      assert.ok(html.includes(scope));assert.doesNotMatch(html,/data-photo-action="(?:start-run|confirmation-local|confirmation-external)"/);
      assert.ok(html.includes('data-photo-action="identity-settings"'));assert.ok(!html.includes(live));assert.ok(!html.includes(specific));
      if(!context)assert.ok(html.includes(koFixtures.identity_policy_navigation_translates_ui_guidance_while.includes_text_2));
    }
    const declared=h.ui.renderReadiness(null,quality,'video',plan,{plan_facts:{...facts,excluded_by:'collected_realtime_enabled'}});
    assert.ok(declared.includes(live));assert.ok(declared.includes(specific));assert.ok(declared.includes(scope));assert.ok(!declared.includes(unknown));
    const collected=h.ui.renderReadiness(null,quality,'video',plan,{plan_facts:{...facts,excluded_by:'collect_enabled'}});
    assert.ok(collected.includes(neutral));assert.ok(collected.includes(collection));assert.ok(collected.includes(scope));assert.ok(!collected.includes(live));
  }
  assert.equal(JSON.stringify({quality,plan,facts}),before);
  assert.deepEqual(h.calls,[]);
});
