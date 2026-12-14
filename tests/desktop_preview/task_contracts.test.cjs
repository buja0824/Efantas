'use strict';
const koFixtures = require('./fixtures/ko/task_contracts.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const clarificationId='clar_'+'a'.repeat(24),optionId='opt_'+'b'.repeat(12);
const clarification=()=>({question:'Choose a target',origin:'server',reason:'unused_role',clarification_id:clarificationId,
  options:[koFixtures.shared.options_text],choices:[{option_id:optionId,label:'Count only bicycles'}]});
const packet=(extra={})=>({connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:'server',
  input:{input_id:'input',kind:'image',name:'photo'},request_text:'Original request',
  capabilities:{interpretation:{profiles:['auto'],available:{auto:true},clarification:{version:1,choices:true}}},
  clarification:clarification(),...extra});
function harness(extra={}){
  const calls=[],bridge={submitClarificationChoiceWithProfile:(...args)=>calls.push(['choice',...args]),
    submitClarificationWithProfile:(...args)=>calls.push(['legacy',...args]),submitTextWithProfile:(...args)=>calls.push(['original',...args])};
  const controller=ui.create(bridge);controller.accept(packet(extra));return {controller,calls};
}
test('v1 choice displays its label but sends its ID and only the user explanation after an explicit click',()=>{
  const {controller:c,calls}=harness();assert.match(c.render('api','all'),/Count only bicycles/);
  c.action('clarification-option',optionId);assert.deepEqual(calls,[]);c.setDraft('clarificationReply','Include hidden objects');
  c.action('clarification-submit');assert.deepEqual(calls,[['choice','Original request',JSON.stringify({clarification_id:clarificationId,option_id:optionId,reply:'Include hidden objects'}),'auto']]);
});
test('v1 accepts choice-only and free explanation without copying the display label',()=>{
  const {controller:c,calls}=harness();c.action('clarification-option',optionId);c.action('clarification-submit');
  assert.deepEqual(JSON.parse(calls[0][2]),{clarification_id:clarificationId,option_id:optionId});
  const h=harness();h.controller.setDraft('clarificationReply','Custom answer');h.controller.action('clarification-submit');
  assert.deepEqual(JSON.parse(h.calls[0][2]),{clarification_id:clarificationId,reply:'Custom answer'});
});
test('same clarification and option IDs retain unsent selection and explanation across translated snapshots',()=>{
  const {controller:c,calls}=harness();c.action('clarification-option',optionId);c.setDraft('clarificationReply','My addition');
  const next=packet();next.clarification.question=koFixtures.same_clarification_and_option_ids_retain_unsent.question;next.clarification.choices[0].label=koFixtures.same_clarification_and_option_ids_retain_unsent.label;next.input.name='Translated display name';
  c.accept(next);assert.equal(c.snapshot().draft.clarificationOption,optionId);assert.equal(c.snapshot().draft.clarificationReply,'My addition');
  assert.match(c.render('api','all'),/aria-pressed="true"/);assert.deepEqual(calls,[]);
});
test('translated warnings for the same server clarification preserve review state while changed safety facts revoke confirmation',()=>{
  const warning={code:'request_part_not_expressed',path:'roles',severity:'warning',message:koFixtures.translated_warnings_for_the_same_server_clarification.message};
  const {controller:c}=harness({task:null,interpretation:{warnings:[warning]}});
  c.setDraft('warningReviewRequired',true);c.setDraft('confirmed',true);
  const translated=packet({task:null,interpretation:{warnings:[{...warning,message:'Translated warning'}]}});
  translated.clarification.choices[0].label=koFixtures.translated_warnings_for_the_same_server_clarification.label;c.accept(translated);
  assert.equal(c.snapshot().draft.warningReviewRequired,true);assert.equal(c.snapshot().draft.confirmed,true);
  const changed=structuredClone(translated);changed.interpretation.warnings[0].severity='critical';c.accept(changed);
  assert.equal(c.snapshot().draft.confirmed,false);
});
test('changed clarification, choice IDs or original context reset both unsent answer fields',()=>{
  for(const change of [p=>p.clarification.clarification_id='clar_'+'c'.repeat(24),p=>p.clarification.choices[0].option_id='opt_'+'d'.repeat(12),
    p=>p.input.input_id='other',p=>p.request_text='Different',p=>p.task_options={selection:'run:object'},p=>p.task_options={example:'reference'},
    p=>p.task_options={identity:'person'},p=>p.reference_input={input_id:'reference'},p=>p.server_instance_id='other']){
    const {controller:c}=harness();c.action('clarification-option',optionId);c.setDraft('clarificationReply','Extra');const p=packet();change(p);c.accept(p);
    assert.equal(c.snapshot().draft.clarificationOption,'');assert.equal(c.snapshot().draft.clarificationReply,'');
  }
});
test('editing the local original request invalidates the old clarification even if an answer is then typed',()=>{
  const {controller:c,calls}=harness();c.action('clarification-option',optionId);c.setDraft('requestText','Changed');c.setDraft('clarificationReply','Extra');c.action('clarification-submit');assert.deepEqual(calls,[]);
});
test('a request edited while the native response was pending cannot answer the earlier clarification',()=>{
  const {controller:c,calls}=harness({clarification:null});c.setDraft('requestText','A newer unsent request');
  c.accept(packet());c.setDraft('clarificationReply','Extra');c.action('clarification-submit');assert.deepEqual(calls,[]);
});
test('missing or malformed capabilities and IDs use original options and legacy reply only',()=>{
  for(const modify of [p=>delete p.capabilities.interpretation.clarification,p=>p.capabilities.interpretation.clarification.version=2,
    p=>p.capabilities.interpretation.clarification.version=true,p=>p.capabilities.interpretation.clarification.choices='true',
    p=>delete p.clarification.clarification_id,p=>p.clarification.clarification_id+='\n',p=>delete p.clarification.choices,
    p=>p.clarification.choices[0].option_id+='\n',p=>p.clarification.choices.push({...p.clarification.choices[0]})]){
    const p=packet();modify(p);const {controller:c,calls}=harness(p);assert.equal(ui.clarificationChoices(p),null);assert.match(c.render('api','all'),new RegExp(koFixtures.missing_or_malformed_capabilities_and_ids_use.pattern));
    c.action('clarification-choice',koFixtures.missing_or_malformed_capabilities_and_ids_use.action_text);c.action('clarification-submit');assert.deepEqual(calls,[['legacy','Original request',koFixtures.missing_or_malformed_capabilities_and_ids_use.text,'auto']]);
  }
});
test('not-found, expired and context errors require an explicit original resubmit and never reuse IDs',()=>{
  for(const code of ['clarification_not_found','clarification_expired','clarification_mismatch']){
    const {controller:c,calls}=harness();c.action('clarification-option',optionId);c.accept(packet({error:{code,message:'server text',retryable:true}}));
    assert.deepEqual(calls,[]);assert.equal(c.snapshot().draft.clarificationOption,'');assert.match(c.render('api','all'),/clarification-resubmit/);
    c.action('clarification-submit');assert.deepEqual(calls,[]);c.action('clarification-resubmit');assert.deepEqual(calls,[['original','Original request','auto']]);
  }
});
test('201 reply metadata is displayed without parsing or changing the immutable request',()=>{
  const request=koFixtures.text_201_reply_metadata_is_displayed_without.request;
  const html=ui.renderTask({request,roles:[],conditions:[],inputs:[]},{reply:{text:'Canonical answer',label:'Translated choice'}});
  assert.match(html,/Canonical answer/);assert.match(html,/Translated choice/);assert.ok(html.includes(request));
});
test('plan facts require the shown plan ID and revision and positive integer count; absence alone permits old prose fallback',()=>{
  const plan={plan_id:'plan',plan_revision:2},quality={scope:koFixtures.plan_facts_require_the_shown_plan_id.scope};
  assert.match(ui.renderCollectedExclusion(quality,plan,{}),/pt-collected-exclusion/);
  for(const f of [null,{}, {plan_id:'plan',plan_revision:2}, {plan_id:'plan',plan_revision:2,excluded_references:0},
    {plan_id:'other',plan_revision:2,excluded_references:3},{plan_id:'plan',plan_revision:1,excluded_references:3},
    {plan_id:'plan',plan_revision:2,excluded_references:true},{plan_id:'plan',plan_revision:2,excluded_references:-1}]){
    assert.equal(ui.renderCollectedExclusion(quality,plan,{plan_facts:f}),'');
  }
  assert.match(ui.renderCollectedExclusion({scope:'English scope'},plan,{plan_facts:{...plan,excluded_references:3}}),/3/);
});
test('negative metric suffix is display-only and unmeasured with detail is not classified as measured',()=>{
  const previous=globalThis.EfantasLocale;globalThis.EfantasLocale={t:(key,values,fallback)=>key==='analysis.quality.negative_suffix'?' (not)':previous.t(key,values,fallback)};
  try{const metrics={[koFixtures.negative_metric_suffix_is_display_only_and.key]:'unmeasured(judged without the verifier)'};const html=ui.renderQualityMetrics(metrics);
    assert.match(html,/person:hat=cap \(not\)/);assert.doesNotMatch(html,new RegExp(koFixtures.negative_metric_suffix_is_display_only_and.pattern));assert.match(html,new RegExp(koFixtures.negative_metric_suffix_is_display_only_and.pattern_2));assert.equal(Object.keys(metrics)[0],koFixtures.negative_metric_suffix_is_display_only_and.expected);
  }finally{globalThis.EfantasLocale=previous;}
});
test('session IDs and source controls retain capture consent across documented source guidance translations',()=>{
  const p=packet({session_sources:{screen:{available:true,modes:['full'],monitors:[{name:'HDMI',rect:[0,0,640,480]}]},
    camera:{available:true,devices:[{device:0,name:'Camera'}],also:koFixtures.session_ids_and_source_controls_retain_capture.also},app:{available:true,kinds:['screen'],how:koFixtures.session_ids_and_source_controls_retain_capture.how,note:koFixtures.session_ids_and_source_controls_retain_capture.note,ingest:{note:koFixtures.session_ids_and_source_controls_retain_capture.note_2,fps:5}},storage:koFixtures.session_ids_and_source_controls_retain_capture.storage},
    capabilities:{sessions:{kinds:['screen']}}});
  const en=structuredClone(p);en.session_sources.camera.also='Guidance';en.session_sources.app.how='How';en.session_sources.app.note='Note';en.session_sources.app.ingest.note='Ingest';en.session_sources.storage='Storage';
  assert.equal(ui.captureConsentBinding(p),ui.captureConsentBinding(en));
  for(const change of [s=>s.session_sources.screen.monitors[0].rect[2]=800,s=>s.session_sources.app.ingest.fps=10,s=>s.session_sources.camera.devices[0].device=1,s=>s.session_sources.app.available=false,s=>s.session_sources.storage={policy:'different'}]){
    const changed=structuredClone(en);change(changed);assert.notEqual(ui.captureConsentBinding(p),ui.captureConsentBinding(changed));
  }
});
test('source guidance translation preserves consent but field absence and non-string types revoke it',()=>{
  const p=packet({session_sources:{camera:{available:true,devices:[],also:koFixtures.source_guidance_translation_preserves_consent_but_field.also},
    app:{available:true,how:koFixtures.source_guidance_translation_preserves_consent_but_field.how,note:koFixtures.source_guidance_translation_preserves_consent_but_field.note,ingest:{note:koFixtures.source_guidance_translation_preserves_consent_but_field.note_2}},storage:koFixtures.source_guidance_translation_preserves_consent_but_field.storage},
    capabilities:{sessions:{kinds:['screen']}}});
  const fields=[['storage'],['camera','also'],['app','how'],['app','note'],['app','ingest','note']];
  for(const path of fields){
    const {controller:c}=harness(p);c.setDraft('captureConsent',true);
    const translated=structuredClone(p),parent=path.slice(0,-1).reduce((value,key)=>value[key],translated.session_sources),key=path.at(-1);
    parent[key]='Translated guidance';c.accept(translated);assert.equal(c.snapshot().draft.captureConsent,true);
    for(const value of [undefined,null,0,false,[],{}]){
      const changed=structuredClone(p),owner=path.slice(0,-1).reduce((value,name)=>value[name],changed.session_sources);
      if(value===undefined)delete owner[key];else owner[key]=value;
      c.setDraft('captureConsent',true);c.accept(p);c.setDraft('captureConsent',true);c.accept(changed);
      assert.equal(c.snapshot().draft.captureConsent,false,path.join('.')+' must bind presence and type');
    }
  }
  const changed=structuredClone(p);changed.session_sources.future_notice='A new policy';
  assert.notEqual(ui.captureConsentBinding(p),ui.captureConsentBinding(changed));
});
