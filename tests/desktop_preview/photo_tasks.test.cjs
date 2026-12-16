'use strict';
const koFixtures = require('./fixtures/ko/photo_tasks.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const responses=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const error=name=>structuredClone(responses[name].body.error);
const ready=(extra={})=>({connection:'ready',supported:true,can_write:true,busy:false,input:data('inputs.register_path').input,...extra});
function harness(extra={}) {
  const calls=[];
  const bridge={};
  for(const method of ['refresh','chooseImage','chooseInput','registerServerPath','registerInputPath','submitText','submitClarificationWithProfile','submitForm','confirmTask','startRun','cancelRun','selectRun','resendCommand','replaceLegacyCancel','resetDraft','watch','loadEvidence','getImprovementOptions','startImprovement','getImprovement','editPlan','confirmPlan','getImprovementCrop','recoverImprovementCommand','loadMoreEvidence','refreshTimeline','captureInput','useCapturedSource','setTaskOptions','chooseReference','refreshSessionSources','startSession','refreshSession','loadSessionPreview','stopSession','captureSession','selectSessionInput','quoteQuickAnswer','startQuickAnswer','refreshQuickAnswer','listQuickAnswers','recoverQuickAnswerCommand','refreshSessions','selectSession','exportEvidence','chooseScreenRegion','recoverSessionCommand','acknowledgeInterruptedSessionCommand'])bridge[method]=(...args)=>calls.push([method,...args]);
  const controller=ui.create(bridge);controller.accept(ready(extra));
  return {controller,calls,bridge,html:()=>controller.render('api','all')};
}

test('assistant request fills only the local draft, preserves input and history, and invalidates old consent',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,runs:[data('runs.succeeded').run]});h.controller.setDraft('confirmed',true);
  const previous=h.controller.snapshot().state;
  assert.equal(h.controller.prepareRequest(koFixtures.assistant_request_fills_only_the_local_draft.prepare_request_text),true);
  const next=h.controller.snapshot();assert.deepEqual(next.state,previous);assert.deepEqual(h.calls,[]);
  assert.equal(next.draft.confirmed,false);assert.equal(next.draft.changed,true);assert.match(h.html(),new RegExp(koFixtures.assistant_request_fills_only_the_local_draft.pattern));
  h.controller.action('confirm-task');h.controller.action('start-run');assert.deepEqual(h.calls,[]);
});

test('assistant draft changes are blocked during active runs, pending commands, no permission or background requests',()=>{
  for(const extra of [{run:{state:'running'}},{run:{state:'queued'}},{run:{state:'preparing'}},{run:{state:'cancelling'}},{pending_command:{uncertain:true}},{busy:true},{can_write:false},{connection:'checking'},{supported:false}]){
    const h=harness(extra),before=h.controller.snapshot().state;
    assert.equal(h.controller.prepareRequest(koFixtures.assistant_draft_changes_are_blocked_during_active.prepare_request_text),false);assert.equal(h.controller.snapshot().draft.requestText,'');assert.deepEqual(h.controller.snapshot().state,before);assert.deepEqual(h.calls,[]);
  }
});

test('assistant never overwrites unsent local work and rejects blank, oversized or disposed requests',()=>{
  const h=harness();h.controller.setDraft('requestText',koFixtures.assistant_never_overwrites_unsent_local_work_and.set_draft_text);assert.equal(h.controller.prepareRequest(koFixtures.assistant_never_overwrites_unsent_local_work_and.prepare_request_text),false);assert.equal(h.controller.snapshot().draft.requestText,koFixtures.assistant_never_overwrites_unsent_local_work_and.expected);
  assert.equal(h.controller.prepareRequest(koFixtures.assistant_never_overwrites_unsent_local_work_and.prepare_request_text_2),true);assert.deepEqual(h.calls,[]);
  assert.equal(h.controller.prepareRequest('  '),false);assert.equal(h.controller.prepareRequest('a'.repeat(8001)),false);
  const revised=harness({...data('tasks.create'),request_text:koFixtures.assistant_never_overwrites_unsent_local_work_and.request_text});revised.controller.setDraft('requestText',koFixtures.assistant_never_overwrites_unsent_local_work_and.set_draft_text_2);assert.equal(revised.controller.prepareRequest(koFixtures.assistant_never_overwrites_unsent_local_work_and.prepare_request_text_3),false);assert.equal(revised.controller.snapshot().draft.requestText,koFixtures.assistant_never_overwrites_unsent_local_work_and.expected_2);
  h.controller.destroy();assert.equal(h.controller.prepareRequest(koFixtures.assistant_never_overwrites_unsent_local_work_and.prepare_request_text_4),false);
});

test('natural request and explicit confirmation never start a run automatically',()=>{
  const h=harness();h.controller.setDraft('requestText',koFixtures.natural_request_and_explicit_confirmation_never_start.set_draft_text);h.controller.action('submit-text');
  assert.deepEqual(h.calls,[['submitText',koFixtures.natural_request_and_explicit_confirmation_never_start.text]]);
  const interpreted=data('sample.tasks.interpret_people');h.controller.accept(ready(interpreted));
  h.controller.action('confirm-task');assert.equal(h.calls.length,1);
  h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');assert.equal(h.calls[1][0],'confirmTask');
  h.controller.accept(ready({...interpreted,...data('plans.ready'),task_confirmed:true}));
  assert.equal(h.calls.length,2);h.controller.action('start-run');assert.equal(h.calls[2][0],'startRun');
});

test('changed input invalidates both local confirmation and stale plan execution',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true});
  h.controller.setDraft('confirmed',true);h.controller.setDraft('requestText',koFixtures.changed_input_invalidates_both_local_confirmation_and.set_draft_text);h.controller.action('confirm-task');h.controller.action('start-run');
  assert.deepEqual(h.calls,[]);assert.equal(h.controller.snapshot().draft.changed,true);assert.match(h.html(),new RegExp(koFixtures.changed_input_invalidates_both_local_confirmation_and.pattern));
  const revised={...data('tasks.create').task,task_id:'new-task'};h.controller.accept(ready({task:revised}));assert.equal(h.controller.snapshot().draft.changed,false);assert.equal(h.controller.snapshot().draft.confirmed,false);
});

test('input, task, and plan revision changes remove prior checkbox consent',()=>{
  const task=data('tasks.create').task,plan=data('plans.ready').plan,h=harness({task,plan});
  h.controller.setDraft('confirmed',true);h.controller.accept(ready({task,plan:{...plan,plan_revision:plan.plan_revision+1}}));
  assert.equal(h.controller.snapshot().draft.confirmed,false);
  h.controller.setDraft('confirmed',true);h.controller.accept(ready({task,plan,input:{input_id:'other'}}));assert.equal(h.controller.snapshot().draft.confirmed,false);
});

test('clarification choices keep original text and require an explicit send',()=>{
  const clarification=data('sample.tasks.interpret_clarify'),h=harness({...clarification,request_text:koFixtures.clarification_choices_keep_original_text_and_require.request_text});
  h.controller.action('clarification-choice',koFixtures.clarification_choices_keep_original_text_and_require.action_text);assert.equal(h.calls.length,0);
  h.controller.setDraft('clarificationReply',koFixtures.clarification_choices_keep_original_text_and_require.set_draft_text);h.controller.action('clarification-submit');
  assert.deepEqual(h.calls,[['submitClarificationWithProfile',koFixtures.clarification_choices_keep_original_text_and_require.text,koFixtures.clarification_choices_keep_original_text_and_require.text_2,'auto']]);
  h.controller.accept(ready({...clarification,request_text:koFixtures.clarification_choices_keep_original_text_and_require.request_text}));
  h.controller.setDraft('clarificationReply',koFixtures.clarification_choices_keep_original_text_and_require.set_draft_text_2);h.controller.action('clarification-submit');
  assert.deepEqual(h.calls[1],['submitClarificationWithProfile',koFixtures.clarification_choices_keep_original_text_and_require.text,koFixtures.clarification_choices_keep_original_text_and_require.text_3,'auto']);
});

test('periodic native snapshots preserve unsent text and form choices',()=>{
  const h=harness();h.controller.setDraft('requestText',koFixtures.periodic_native_snapshots_preserve_unsent_text_and.set_draft_text);h.controller.action('form-kind','plate');h.controller.setDraft('plateText',koFixtures.periodic_native_snapshots_preserve_unsent_text_and.set_draft_text_2);h.controller.action('form-operator','equals');h.controller.action('form-action','count');
  h.controller.accept(ready({message:koFixtures.periodic_native_snapshots_preserve_unsent_text_and.message}));assert.match(h.html(),new RegExp(koFixtures.periodic_native_snapshots_preserve_unsent_text_and.pattern));assert.match(h.html(),new RegExp(koFixtures.periodic_native_snapshots_preserve_unsent_text_and.pattern_2));
  h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'plate',text:koFixtures.periodic_native_snapshots_preserve_unsent_text_and.text,operator:'equals',action:'count'});
});

test('people fallback uses count without requiring an LLM',()=>{
  const h=harness();h.controller.action('submit-form');assert.equal(h.calls[0][0],'submitForm');assert.equal(JSON.parse(h.calls[0][1]).kind,'people');assert.equal(JSON.parse(h.calls[0][1]).action,'count');
});

test('quota exhausted has no retry and LLM failure permits only explicit retry',()=>{
  const quota=error('error.llm_quota_exhausted');assert.match(ui.renderError(quota),new RegExp(koFixtures.quota_exhausted_has_no_retry_and_llm.pattern));assert.doesNotMatch(ui.renderError(quota),/data-photo-action="retry-text"/);
  const h=harness({error:quota,request_text:koFixtures.quota_exhausted_has_no_retry_and_llm.request_text});h.controller.action('retry-text');assert.equal(h.calls.length,0);
  h.controller.accept(ready({error:{code:'llm_failed',message:koFixtures.quota_exhausted_has_no_retry_and_llm.message,retryable:true},request_text:koFixtures.quota_exhausted_has_no_retry_and_llm.request_text}));assert.match(h.html(),new RegExp(koFixtures.quota_exhausted_has_no_retry_and_llm.pattern_2));assert.equal(h.calls.length,0);h.controller.action('retry-text');assert.deepEqual(h.calls,[['submitText',koFixtures.quota_exhausted_has_no_retry_and_llm.text]]);
});

test('unsupported plans retain reasons and alternatives while blocking execution',()=>{
  const d=data('plans.unsupported'),h=harness({...d,task:data('tasks.create').task,task_confirmed:true});
  const html=h.html();assert.match(html,new RegExp(koFixtures.unsupported_plans_retain_reasons_and_alternatives_while.pattern));for(const reason of d.readiness.reasons)assert.ok(html.includes(reason.code));assert.match(html,new RegExp(koFixtures.unsupported_plans_retain_reasons_and_alternatives_while.pattern_2));
  h.controller.action('start-run');assert.equal(h.calls.length,0);
});

test('collected reference policy refusal preserves server reason and provides two native-only next actions',()=>{
  const refused=data('plans.identity_collected_realtime_disabled');
  const html=ui.renderPlan(refused.plan,refused.readiness);
  assert.match(html,/policy_identity_collected_realtime_disabled/);
  assert.match(html,new RegExp(koFixtures.collected_reference_policy_refusal_preserves_server_reason.pattern));
  assert.match(html,new RegExp(koFixtures.collected_reference_policy_refusal_preserves_server_reason.pattern_2));
  assert.match(html,new RegExp(koFixtures.collected_reference_policy_refusal_preserves_server_reason.pattern_3));
  assert.match(html,new RegExp(koFixtures.collected_reference_policy_refusal_preserves_server_reason.pattern_4));
  const previousExtension=globalThis.EfantasTaskExtensions;
  const ext=require('../../deploy/ops_web/static/desktop/task-extensions.js'),calls=[];
  ext.install({taskExtensions:{getState:()=>{},watch:()=>{},stateChanged:{connect:()=>{}},openIdentitySettings:()=>calls.push('settings'),openReferences:()=>calls.push('references')}},null);
  const h=harness({...refused,task:data('tasks.create').task,task_confirmed:true});
  h.controller.action('start-run');assert.deepEqual(h.calls,[]);
  h.controller.action('identity-settings');h.controller.action('identity-references');
  assert.deepEqual(calls,['settings','references']);assert.deepEqual(h.calls,[]);
  h.controller.accept({...ready(),connection:'checking'});h.controller.action('identity-references');assert.equal(calls.length,2);
  const errorHTML=ui.renderError({code:'policy_identity_collected_realtime_disabled',message:koFixtures.collected_reference_policy_refusal_preserves_server_reason.message});
  assert.ok(errorHTML.includes(koFixtures.collected_reference_policy_refusal_preserves_server_reason.includes_text));assert.match(errorHTML,new RegExp(koFixtures.collected_reference_policy_refusal_preserves_server_reason.pattern_2));
  ext.destroy();globalThis.EfantasTaskExtensions=previousExtension;
});

test('plan quality prominently quotes collected reference exclusions without inventing a count',()=>{
  const quality={confirmed:false,basis:'none',scope:koFixtures.plan_quality_prominently_quotes_collected_reference_exclusions.scope};
  const html=ui.renderReadiness(null,quality,'video');
  assert.match(html,/pt-collected-exclusion/);assert.match(html,new RegExp(koFixtures.plan_quality_prominently_quotes_collected_reference_exclusions.pattern));
  assert.match(html,new RegExp(koFixtures.plan_quality_prominently_quotes_collected_reference_exclusions.pattern_2));
  assert.doesNotMatch(html,new RegExp(koFixtures.plan_quality_prominently_quotes_collected_reference_exclusions.pattern_3));
  assert.doesNotMatch(ui.renderReadiness(null,{...quality,scope:koFixtures.plan_quality_prominently_quotes_collected_reference_exclusions.scope_2}),/pt-collected-exclusion/);
  const hostile=ui.renderReadiness(null,{...quality,scope:koFixtures.plan_quality_prominently_quotes_collected_reference_exclusions.scope_3});
  assert.ok(!hostile.includes('<script>'));assert.ok(hostile.includes('&lt;script&gt;'));
});

test('live camera and screen input are not mislabeled as registered photos',()=>{
  for(const [kind,name] of [['camera',koFixtures.live_camera_and_screen_input_are_not.text],['screen',koFixtures.live_camera_and_screen_input_are_not.text_2]]){
    const html=ui.renderInput({input:{kind,name:'Synthetic session'},capabilities:{}},{serverPath:''},false);
    assert.match(html,new RegExp(koFixtures.live_camera_and_screen_input_are_not.pattern));assert.ok(html.includes(name));
    assert.match(html,new RegExp(koFixtures.live_camera_and_screen_input_are_not.pattern_2));assert.doesNotMatch(html,new RegExp(koFixtures.live_camera_and_screen_input_are_not.pattern_3));
  }
});

test('tracking choices follow advertised input and condition kinds instead of a hidden stale action',()=>{
  const capabilities=data('capabilities.stage5'),h=harness({capabilities,input:{kind:'video',input_id:'in_video'}});
  h.controller.action('form-kind','video');h.controller.action('form-action','track');
  assert.equal(h.controller.snapshot().draft.videoAction,'track');
  h.controller.action('form-kind','attributes');assert.equal(h.controller.snapshot().draft.videoAction,'track');
  h.controller.action('form-kind','plate');assert.equal(h.controller.snapshot().draft.videoAction,'count');
  h.controller.action('form-action','track');assert.equal(h.controller.snapshot().draft.videoAction,'count');
  const camera=harness({capabilities,input:{kind:'camera',input_id:'in_camera'}});
  camera.controller.action('form-kind','video');camera.controller.action('form-action','track');
  assert.equal(camera.controller.snapshot().draft.videoAction,'count');
  assert.ok(!camera.html().includes(koFixtures.tracking_choices_follow_advertised_input_and_condition.includes_text));
});

test('missing appearance scope does not claim advertised clothing and text features are unavailable',()=>{
  const caps=data('capabilities.stage5');caps.actions.count.scopes=['unique_tracks'];
  const h=harness({capabilities:caps,input:{kind:'video',input_id:'in_video'}});
  assert.match(h.html(),new RegExp(koFixtures.missing_appearance_scope_does_not_claim_advertised.pattern));assert.match(h.html(),new RegExp(koFixtures.missing_appearance_scope_does_not_claim_advertised.pattern_2));
  assert.match(h.html(),new RegExp(koFixtures.missing_appearance_scope_does_not_claim_advertised.pattern_3));
  assert.doesNotMatch(h.html(),new RegExp(koFixtures.missing_appearance_scope_does_not_claim_advertised.pattern_4));
});

test('task review preserves every role, condition, strict match, assumption and constraint',()=>{
  const interpreted=data('sample.tasks.interpret_plate_count');interpreted.task.constraints={commercial_only:true,max_memory_mb:4000};interpreted.interpretation.repairs=[koFixtures.task_review_preserves_every_role_condition_strict.text];
  const html=ui.renderTask(interpreted.task,interpreted.interpretation);
  for(const role of interpreted.task.roles)assert.ok(html.includes(role.role_id));for(const condition of interpreted.task.conditions){assert.ok(html.includes(condition.condition_id));assert.ok(html.includes(condition.value));}
  assert.match(html,new RegExp(koFixtures.task_review_preserves_every_role_condition_strict.pattern));assert.match(html,new RegExp(koFixtures.task_review_preserves_every_role_condition_strict.pattern_2));assert.match(html,/4000/);assert.match(html,new RegExp(koFixtures.task_review_preserves_every_role_condition_strict.pattern_3));assert.match(html,new RegExp(koFixtures.task_review_preserves_every_role_condition_strict.pattern_4));assert.match(html,new RegExp(koFixtures.task_review_preserves_every_role_condition_strict.pattern_5));
});

test('ready and unconfirmed quality are shown together; live node states highlight exact node',()=>{
  const plan=data('plans.ready').plan,run=data('runs.succeeded').run;run.node_states[0].state='running';
  const html=ui.renderPlan(plan,plan.readiness,run);assert.match(html,new RegExp(koFixtures.ready_and_unconfirmed_quality_are_shown_together.pattern));assert.match(html,new RegExp(koFixtures.ready_and_unconfirmed_quality_are_shown_together.pattern_2));assert.match(html,/pt-node running/);assert.match(html,new RegExp(koFixtures.ready_and_unconfirmed_quality_are_shown_together.pattern_3));
  for(const node of plan.nodes)assert.ok(html.includes(node.node_id));
});

test('successful zero remains zero and complete; incomplete results stay partial',()=>{
  const run=data('runs.succeeded_zero').run,h=harness({run});assert.match(h.html(),new RegExp(koFixtures.successful_zero_remains_zero_and_complete_incomplete.pattern));assert.match(h.html(),/<strong>0<\/strong>/);assert.match(h.html(),new RegExp(koFixtures.successful_zero_remains_zero_and_complete_incomplete.pattern_2));
  run.state='cancelled';run.result.complete=false;run.result.data.items.find(i=>i.kind==='count').complete=false;h.controller.accept(ready({run}));assert.match(h.html(),new RegExp(koFixtures.successful_zero_remains_zero_and_complete_incomplete.pattern_3));assert.match(h.html(),new RegExp(koFixtures.successful_zero_remains_zero_and_complete_incomplete.pattern_4));
});

test('plate groups associate by full input/frame/object reference and show unknown exclusion',()=>{
  const run=data('runs.plate_count_098').run,groups=ui.resultGroups(run);
  assert.equal(groups.unknown,4);assert.equal(groups.counts[0].value,1);assert.equal(groups.groups.length,5);
  const matched=groups.groups.find(g=>g.predicate.value==='true');assert.equal(matched.children[0].texts[0].text,'001:098');
  const html=ui.renderResult({run,evidence:[],images:{}});assert.match(html,new RegExp(koFixtures.plate_groups_associate_by_full_input_frame.pattern));assert.match(html,new RegExp(koFixtures.plate_groups_associate_by_full_input_frame.pattern_2));assert.match(html,/plate_not_found/);assert.match(html,/001:098/);
  const child=matched.children[0].detection;run.result.data.items.push({kind:'text',object_ref:{...child.object_ref,input_id:'other-input'},status:'read',text:'WRONG'});
  assert.equal(ui.resultGroups(run).groups.find(g=>g.predicate.value==='true').children[0].texts.some(t=>t.text==='WRONG'),false);
});

test('crop joins reject mismatched parents, frames, inputs, and runs',()=>{
  const run=data('runs.plate_find_098').run,evidence=data('runs.plate_evidence').evidence;
  const valid=ui.resultGroups(run,evidence),crop=evidence.find(e=>e.kind==='crop');assert.equal(valid.groups.reduce((n,g)=>n+g.children.reduce((m,c)=>m+c.evidence.length,0),0),2);
  for(const mutation of [{run_id:'wrong'},{parent_ref:{...crop.parent_ref,object_id:'other'}},{frame_index:99},{input_id:'other'}]){
    const groups=ui.resultGroups(run,[{...crop,...mutation}]);assert.equal(groups.groups.some(g=>g.children.some(c=>c.evidence.length)),false);
  }
});

test('images display only native data URLs tied to current run and result evidence IDs',()=>{
  const run=data('runs.plate_find_098').run,evidence=data('runs.plate_evidence').evidence,image=evidence[0],state={run,evidence,images:{[image.evidence_id]:'data:image/jpeg;base64,YWJj'}};
  assert.match(ui.renderResult(state),/<img src="data:image\/jpeg;base64,YWJj"/);
  for(const url of ['http://example.org/img.jpg','file:///tmp/private.png','data:image/svg+xml;base64,YWJj','data:image/jpeg;base64,YWJj" onerror="x']){state.images[image.evidence_id]=url;assert.equal(ui.safeImage(state,image),'');}
  state.images[image.evidence_id]='data:image/png;base64,YWJj';assert.equal(ui.safeImage(state,{...image,run_id:'other'}),'');
  run.result.evidence_ids=[];assert.equal(ui.safeImage(state,image),'');
});

test('unloaded evidence is explicitly readable with read-only access, but only for the selected run',()=>{
  const run=data('runs.plate_find_098').run,evidence=data('runs.plate_evidence').evidence,h=harness({run,evidence,can_write:false});
  assert.match(h.html(),/data-photo-action="load-evidence"/);h.controller.action('load-evidence',evidence[0].evidence_id);assert.deepEqual(h.calls,[['loadEvidence',evidence[0].evidence_id]]);
  h.controller.action('load-evidence','not-listed');assert.equal(h.calls.length,1);
  h.controller.accept(ready({run:{...run,run_id:'other'},evidence}));h.controller.action('load-evidence',evidence[0].evidence_id);assert.equal(h.calls.length,1);
});

test('literal request, comparison value and OCR text preserve punctuation',()=>{
  const task=data('sample.tasks.interpret_plate_count').task;task.request=koFixtures.literal_request_comparison_value_and_ocr_text.request;task.conditions[0].value='A—B';assert.match(ui.renderTask(task),new RegExp(koFixtures.literal_request_comparison_value_and_ocr_text.pattern));assert.match(ui.renderTask(task),new RegExp(koFixtures.literal_request_comparison_value_and_ocr_text.pattern_2));
  const run=data('runs.plate_count_098').run;run.result.data.items.find(i=>i.kind==='text').text='A—B';assert.match(ui.renderResult({run,evidence:[]}),/<strong>A—B<\/strong>/);
});

test('remote HTML and scripts remain text and no direct browser network is introduced',()=>{
  const task=data('tasks.create').task;task.request='<img src=x onerror=alert(1)>';task.roles[0].concept='<script>alert(1)</script>';
  const html=ui.renderTask(task,{summary:'<svg onload=alert(1)>',assumptions:['<b>unsafe</b>'],repairs:[]});assert.doesNotMatch(html,/<img|<script|<svg|<b>/);assert.match(html,/&lt;img/);
  const source=fs.readFileSync(path.join(__dirname,'../../deploy/ops_web/static/desktop/photo-tasks.js'),'utf8');assert.doesNotMatch(source,/\bfetch\s*\(|XMLHttpRequest|WebSocket|<select/);
});

test('read-only, old-server, disconnected and busy states refuse all writes',()=>{
  for(const patch of [{can_write:false},{supported:false},{connection:'error'},{busy:true}]){
    const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,...patch});h.controller.setDraft('requestText','request');h.controller.setDraft('serverPath','/image.png');h.controller.setDraft('confirmed',true);
    for(const action of ['choose-image','server-path','submit-text','submit-form','confirm-task','start-run','cancel-run','reset'])h.controller.action(action);
    assert.equal(h.calls.length,0);
  }
  assert.match(harness({supported:false}).html(),new RegExp(koFixtures.read_only_old_server_disconnected_and_busy.pattern));assert.match(harness({can_write:false}).html(),new RegExp(koFixtures.read_only_old_server_disconnected_and_busy.pattern_2));
});

test('every workspace role uses the native connection state',()=>{
  const h=harness();for(const mode of ['beginner','general','developer','researcher'])assert.doesNotMatch(h.controller.render(mode),new RegExp(koFixtures.every_workspace_role_uses_the_native_connection.pattern));
  h.controller.accept(ready({connection:'unavailable'}));assert.match(h.controller.render('researcher'),new RegExp(koFixtures.every_workspace_role_uses_the_native_connection.pattern));
});

test('cancelling is not complete and cannot issue another cancel; interrupted never auto-runs',()=>{
  const run=data('runs.succeeded').run;run.state='cancelling';const h=harness({run});h.controller.action('cancel-run');assert.equal(h.calls.length,0);assert.match(h.html(),new RegExp(koFixtures.cancelling_is_not_complete_and_cannot_issue.pattern));
  run.state='running';h.controller.accept(ready({run}));h.controller.action('cancel-run');assert.deepEqual(h.calls,[['cancelRun']]);run.state='interrupted';h.controller.accept(ready({run}));assert.match(h.html(),new RegExp(koFixtures.cancelling_is_not_complete_and_cannot_issue.pattern_2));assert.equal(h.calls.length,1);
});

test('reconnection and history only select existing runs; uncertain commands retain native identity',()=>{
  const h=harness({pending_command:{kind:'start',command_id:'original-id',uncertain:true,can_resend:true}});h.controller.action('select-run','existing');h.controller.action('resend');
  assert.deepEqual(h.calls,[['selectRun','existing'],['resendCommand']]);assert.match(h.html(),new RegExp(koFixtures.reconnection_and_history_only_select_existing_runs.pattern));
});

// Attribute choices remain independent of the server's published interpretation contract.
const attributeCapabilities=()=>({interpretation:data('capabilities.interpretation').interpretation,attributes:{targets:{person:{'headwear.type':['hat','helmet','none'],'top.color':['black','red'],'outerwear.type':['jacket','shirt']},vehicle:{color:['white','black'],body_type:['SUV','sedan']}},operators:['equals','not_equals']}});
function setCondition(h,field,value,index=0){const row_id=h.controller.snapshot().draft.conditions[index].row_id;h.controller.action('attribute-'+field,JSON.stringify({row_id,value}));}
function attributeRun(){
  const run=data('runs.succeeded').run,input_id=run.input_ids[0],model={card_id:'fixture:clip-vit-l',revision:'r1',runtime:'torch'};
  const ref=object_id=>({input_id,frame_index:0,object_id});
  const observation=(object_id,condition_id,truth,value,reason_code)=>({kind:'attribute',object_ref:ref(object_id),condition_id,attribute:condition_id==='hat'?'headwear.type':'top.color',value,truth,score:0.41,score_kind:'similarity',threshold:0.85,model_ref:model,...(reason_code?{reason_code,reason:koFixtures.shared.reason}:{})});
  run.result.data.items=['a','b','c'].flatMap(object_id=>[{kind:'detection',object_ref:ref(object_id),role_id:'person',label:'person',bbox:[1,2,30,40]},{kind:'predicate',object_ref:ref(object_id),value:object_id==='c'?'unknown':'false',condition_results:[{condition_id:'hat',value:object_id==='a'?'true':object_id==='c'?'unknown':'false'},{condition_id:'color',value:object_id==='b'?'true':'false'}]}]);
  run.result.data.items.push(observation('a','hat','true','hat'),observation('a','color','false','white'),observation('b','hat','false','none'),observation('b','color','true','black'),observation('c','hat','unknown','hat','attribute_unreliable'),observation('c','color','false','white','unmeasured'));
  return {run,ref,observation};
}

test('attribute observations remain with the exact same object and final predicate',()=>{
  const {run,observation}=attributeRun();
  run.result.data.items.push({...observation('a','hat','true','other-frame'),object_ref:{...observation('a','hat','true','x').object_ref,frame_index:8}});
  run.result.data.items.push({...observation('a','hat','true','other-input'),object_ref:{...observation('a','hat','true','x').object_ref,input_id:'different'}});
  const groups=ui.resultGroups(run).groups;assert.equal(groups.length,3);assert.deepEqual(groups.map(g=>g.predicate.value),['false','false','unknown']);
  assert.deepEqual(groups[0].attributes.map(a=>a.value),['hat','white']);assert.deepEqual(groups[1].attributes.map(a=>a.value),['none','black']);assert.equal(groups[2].attributes[1].truth,'false');
  for(const group of groups)for(const attribute of group.attributes)assert.equal(ui.equalRef(attribute.object_ref,group.predicate.object_ref),true);
  const html=ui.renderResult({run,evidence:[]});assert.equal((html.match(/data-photo-attribute=/g)||[]).length,6);assert.match(html,new RegExp(koFixtures.attribute_observations_remain_with_the_exact_same.pattern));assert.match(html,new RegExp(koFixtures.attribute_observations_remain_with_the_exact_same.pattern_2));assert.match(html,/unmeasured/);assert.match(html,new RegExp(koFixtures.attribute_observations_remain_with_the_exact_same.pattern_3));assert.match(html,new RegExp(koFixtures.attribute_observations_remain_with_the_exact_same.pattern_4));assert.match(html,/fixture:clip-vit-l/);assert.match(html,/0.41/);assert.match(html,/0.85/);assert.match(html,new RegExp(koFixtures.attribute_observations_remain_with_the_exact_same.pattern_5));
});

test('quality table distinguishes measured precision, unreliable, unmeasured and unrelated numeric metrics',()=>{
  const quality={basis:'measured',confirmed:false,scope:koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.scope,metrics:{'hat:headwear=none':0.98,'color:top_color=pink':'unreliable(best 0.53)','car:color=white':'unmeasured',ocr_7_samples:60}};
  const html=ui.renderReadiness({state:'ready',reasons:[]},quality);assert.match(html,/pt-quality-metrics/);assert.match(html,new RegExp(koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.pattern));assert.match(html,/0.98/);assert.match(html,new RegExp(koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.pattern_2));assert.match(html,/unreliable\(best 0.53\)/);assert.match(html,new RegExp(koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.pattern_3));assert.match(html,new RegExp(koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.pattern_4));assert.match(html,new RegExp(koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.pattern_5));
  const unrelated=ui.renderQualityMetrics({ocr_7_samples:60});assert.match(unrelated,new RegExp(koFixtures.quality_table_distinguishes_measured_precision_unreliable_unmeasured.pattern_6));assert.doesNotMatch(unrelated,/>60%/);
  assert.doesNotMatch(ui.renderQualityMetrics({'<img src=x>':'<svg onload=x>'}),/<img|<svg/);
});

test('profile selection sends the literal choice and keeps it for clarification and retry',()=>{
  const h=harness({capabilities:attributeCapabilities()});h.bridge.submitTextWithProfile=(...args)=>h.calls.push(['submitTextWithProfile',...args]);
  h.controller.setDraft('requestText',koFixtures.profile_selection_sends_the_literal_choice_and.set_draft_text);h.controller.action('llm-profile','local');h.controller.action('submit-text');assert.deepEqual(h.calls[0],['submitTextWithProfile',koFixtures.profile_selection_sends_the_literal_choice_and.text,'local']);
  h.controller.accept(ready({capabilities:attributeCapabilities(),request_text:koFixtures.profile_selection_sends_the_literal_choice_and.request_text,clarification:{question:koFixtures.profile_selection_sends_the_literal_choice_and.question,options:[koFixtures.profile_selection_sends_the_literal_choice_and.options_text]}}));h.controller.action('clarification-choice',koFixtures.profile_selection_sends_the_literal_choice_and.action_text);h.controller.action('clarification-submit');assert.deepEqual(h.calls[1],['submitClarificationWithProfile',koFixtures.profile_selection_sends_the_literal_choice_and.text,koFixtures.profile_selection_sends_the_literal_choice_and.text_2,'local']);
  h.controller.accept(ready({capabilities:attributeCapabilities(),request_text:koFixtures.profile_selection_sends_the_literal_choice_and.request_text_2,error:{code:'llm_failed',message:koFixtures.profile_selection_sends_the_literal_choice_and.message}}));h.controller.action('llm-profile','external');h.controller.action('retry-text');assert.deepEqual(h.calls[2],['submitTextWithProfile',koFixtures.profile_selection_sends_the_literal_choice_and.text_3,'external']);
  h.controller.action('llm-profile','local');assert.match(h.html(),new RegExp(koFixtures.profile_selection_sends_the_literal_choice_and.pattern));
});

test('old servers do not silently ignore an explicit LLM choice',()=>{
  const h=harness();h.bridge.submitTextWithProfile=(...args)=>h.calls.push(args);h.controller.setDraft('requestText',koFixtures.old_servers_do_not_silently_ignore_an.set_draft_text);h.controller.action('llm-profile','local');assert.equal(h.controller.snapshot().draft.llmProfile,'auto');
  h.controller.setDraft('llmProfile','external');h.controller.action('submit-text');assert.equal(h.calls.length,0);assert.match(h.html(),new RegExp(koFixtures.old_servers_do_not_silently_ignore_an.pattern));assert.match(h.html(),/llm_profile_not_supported/);
  h.controller.action('llm-profile','auto');h.controller.action('submit-text');assert.deepEqual(h.calls,[[koFixtures.old_servers_do_not_silently_ignore_an.text,'auto']]);
});

test('profiles use the published interpretation contract independently of attribute support',()=>{
  const interpretation=data('capabilities.interpretation').interpretation;
  const h=harness({capabilities:{interpretation}});h.bridge.submitTextWithProfile=(...args)=>h.calls.push(args);
  h.controller.setDraft('requestText',koFixtures.profiles_use_the_published_interpretation_contract_independently.set_draft_text);h.controller.action('llm-profile','local');h.controller.action('submit-text');
  assert.deepEqual(h.calls,[[koFixtures.profiles_use_the_published_interpretation_contract_independently.text,'local']]);assert.match(h.html(),new RegExp(interpretation.local_model.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')));
  assert.match(h.html(),new RegExp(koFixtures.profiles_use_the_published_interpretation_contract_independently.pattern));
  const old=harness({capabilities:{attributes:attributeCapabilities().attributes}});old.controller.action('llm-profile','local');
  assert.equal(old.controller.snapshot().draft.llmProfile,'auto');assert.doesNotMatch(old.html(),/data-value="local"/);
});

test('unavailable local profile is disabled and links to local preparation without fallback substitution',()=>{
  const interpretation=data('capabilities.interpretation').interpretation;interpretation.available.local=false;
  const h=harness({capabilities:{interpretation}});h.bridge.submitTextWithProfile=(...args)=>h.calls.push(args);
  assert.match(h.html(),/data-photo-action="llm-profile" disabled data-value="local"/);assert.match(h.html(),/href="#settings" data-local-llm-open/);
  h.controller.setDraft('llmProfile','local');h.controller.setDraft('requestText',koFixtures.unavailable_local_profile_is_disabled_and_links.set_draft_text);h.controller.action('submit-text');
  assert.equal(h.calls.length,0);assert.equal(h.controller.snapshot().draft.llmProfile,'local');assert.equal(h.controller.snapshot().state.error.code,'local_llm_unavailable');
});

test('sample allows only auto and unknown or malformed capability profiles are never invented',()=>{
  const sample={profiles:['auto','local','external'],available:{auto:true,local:true,external:true},sample:true};
  const h=harness({capabilities:{interpretation:sample}});assert.doesNotMatch(h.html(),/data-value="local"|data-value="external"/);assert.match(h.html(),new RegExp(koFixtures.sample_allows_only_auto_and_unknown_or.pattern));
  h.controller.action('llm-profile','local');assert.equal(h.controller.snapshot().draft.llmProfile,'auto');
  for(const interpretation of [{profiles:['future'],available:{future:true}}, {profiles:['local'],available:[]}, {profiles:'local',available:{local:true}}]){
    const x=harness({capabilities:{interpretation}});x.controller.setDraft('requestText',koFixtures.sample_allows_only_auto_and_unknown_or.set_draft_text);x.controller.action('submit-text');assert.equal(x.calls.length,0);assert.match(x.html(),/llm_profile_not_supported/);
  }
});

test('legacy unbound cancel requires explicit server verification and cannot resend old command',()=>{
  const h=harness({pending_command:{kind:'cancel',legacy_unbound:true,uncertain:true,can_resend:false,can_replace:true}});
  assert.match(h.html(),new RegExp(koFixtures.legacy_unbound_cancel_requires_explicit_server_verification.pattern));assert.doesNotMatch(h.html(),/data-photo-action="resend"/);
  h.controller.action('resend');assert.deepEqual(h.calls,[]);h.controller.action('replace-cancel');assert.deepEqual(h.calls,[['replaceLegacyCancel']]);
  h.controller.accept(ready({pending_command:{legacy_unbound:true,uncertain:true,can_replace:false}}));h.controller.action('replace-cancel');assert.equal(h.calls.length,1);
});

test('published cancel mismatch preserves its explanation and never auto retries',()=>{
  const mismatch=error('runs.cancel_server_mismatch'),h=harness({error:mismatch});
  assert.match(h.html(),/server_instance_mismatch/);assert.match(h.html(),new RegExp(koFixtures.published_cancel_mismatch_preserves_its_explanation_and.pattern));assert.deepEqual(h.calls,[]);
});

test('response labels use actual profile, model and fallback reason, not the selected preference',()=>{
  const quota=ui.renderInterpretation({profile:'local',model:'Qwen2.5-7B',fallback:{from:'external',reason:'llm_quota_exhausted',message:'credit absent'}});assert.match(quota,new RegExp(koFixtures.response_labels_use_actual_profile_model_and.pattern));assert.match(quota,/Qwen2.5-7B/);assert.match(quota,new RegExp(koFixtures.response_labels_use_actual_profile_model_and.pattern_2));assert.match(quota,/llm_quota_exhausted/);
  const network=ui.renderInterpretation({profile:'local',model:'m',fallback:{from:'external',reason:'llm_failed',message:'network failed'}});assert.match(network,new RegExp(koFixtures.response_labels_use_actual_profile_model_and.pattern_3));assert.doesNotMatch(network,new RegExp(koFixtures.response_labels_use_actual_profile_model_and.pattern_2));
  assert.match(ui.renderInterpretation({model:'m'}),new RegExp(koFixtures.response_labels_use_actual_profile_model_and.pattern_4));assert.doesNotMatch(ui.renderInterpretation({model:'<img src=x>'}),/<img/);
  assert.match(ui.renderError({code:'local_llm_unavailable',message:'model_missing',details:{action:'prepare'}}),new RegExp(koFixtures.response_labels_use_actual_profile_model_and.pattern_5));
});

test('attribute form submits exact capability values as a single target all-conditions payload',()=>{
  const h=harness({capabilities:attributeCapabilities()});h.controller.action('form-kind','attributes');h.controller.action('attribute-add');setCondition(h,'name','headwear.type');setCondition(h,'value','none');setCondition(h,'operator','not_equals');
  h.controller.action('attribute-add');setCondition(h,'name','top.color',1);setCondition(h,'value','black',1);h.controller.action('form-action','count');h.controller.action('submit-form');
  assert.equal(h.calls.length,1);assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'attributes',target:'person',action:'count',conditions:[{attribute:'headwear.type',operator:'not_equals',value:'none'},{attribute:'top.color',operator:'equals',value:'black'}]});
  assert.match(h.html(),new RegExp(koFixtures.attribute_form_submits_exact_capability_values_as.pattern));assert.match(h.html(),new RegExp(koFixtures.attribute_form_submits_exact_capability_values_as.pattern_2));assert.match(h.html(),/black/);assert.doesNotMatch(h.html(),/<select/);
});

test('unsupported values cannot be widened or silently dropped',()=>{
  const h=harness({capabilities:attributeCapabilities()});h.controller.action('form-kind','attributes');h.controller.action('attribute-add');setCondition(h,'name','headwear.type');setCondition(h,'value','beanie');
  assert.equal(h.controller.snapshot().draft.conditions[0].value,'');h.controller.action('submit-form');assert.equal(h.calls.length,0);
  setCondition(h,'value','hat');setCondition(h,'name','outerwear.material');assert.equal(h.controller.snapshot().draft.conditions[0].attribute,'headwear.type');
  h.controller.accept(ready({capabilities:{attributes:{targets:{person:{'top.color':['red']}},operators:['equals']}}}));h.controller.action('submit-form');assert.equal(h.calls.length,0);assert.match(h.html(),new RegExp(koFixtures.unsupported_values_cannot_be_widened_or_silently.pattern));
});

test('changing target preserves the draft for explicit correction instead of broadening conditions',()=>{
  const h=harness({capabilities:attributeCapabilities()});h.controller.action('form-kind','attributes');h.controller.action('attribute-add');setCondition(h,'name','headwear.type');setCondition(h,'value','hat');
  h.controller.action('attribute-target','vehicle');assert.equal(h.controller.snapshot().draft.conditions[0].attribute,'headwear.type');h.controller.action('submit-form');assert.equal(h.calls.length,0);
  setCondition(h,'name','color');assert.equal(h.controller.snapshot().draft.conditions[0].value,'');setCondition(h,'value','white');h.controller.action('submit-form');assert.equal(JSON.parse(h.calls[0][1]).target,'vehicle');
});

test('new condition and profile edits invalidate prior consent and survive native polling',()=>{
  const h=harness({capabilities:attributeCapabilities(),...data('tasks.create'),...data('plans.ready'),task_confirmed:true});h.controller.setDraft('confirmed',true);h.controller.action('llm-profile','local');h.controller.action('start-run');assert.equal(h.calls.length,0);assert.equal(h.controller.snapshot().draft.changed,true);
  h.controller.action('form-kind','attributes');h.controller.action('attribute-add');setCondition(h,'name','top.color');setCondition(h,'value','red');
  h.controller.accept(ready({capabilities:attributeCapabilities(),...data('tasks.create'),...data('plans.ready'),task_confirmed:true}));assert.equal(h.controller.snapshot().draft.conditions[0].value,'red');assert.equal(h.controller.snapshot().draft.llmProfile,'local');assert.equal(h.controller.snapshot().draft.changed,true);
});

test('attribute row count and malformed capabilities cannot bypass supported forms',()=>{
  const h=harness({capabilities:attributeCapabilities()});h.controller.action('form-kind','attributes');for(let n=0;n<40;n++)h.controller.action('attribute-add');assert.equal(h.controller.snapshot().draft.conditions.length,32);h.controller.action('submit-form');assert.equal(h.calls.length,0);
  for(const caps of [{},{attributes:{targets:[],operators:['equals']}},{attributes:{targets:{person:{color:['red',null]}},operators:['equals']}}])assert.equal(ui.attributeVocabulary(caps).available,false);
});

test('person and vehicle crop evidence is shown with a neutral caption and exact object association',()=>{
  const {run,ref}=attributeRun(),evidence={evidence_id:'person-crop',run_id:run.run_id,input_id:run.input_ids[0],frame_index:0,kind:'crop',object_ref:ref('a')};run.result.evidence_ids.push(evidence.evidence_id);
  const state={run,evidence:[evidence],images:{'person-crop':'data:image/jpeg;base64,YWJj'},connection:'ready'};
  const groups=ui.resultGroups(run,[evidence]).groups;assert.equal(groups[0].evidence.length,1);assert.equal(groups[1].evidence.length,0);
  const html=ui.renderResult(state);assert.match(html,new RegExp(koFixtures.person_and_vehicle_crop_evidence_is_shown.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.person_and_vehicle_crop_evidence_is_shown.pattern_2));
  assert.equal(ui.resultGroups(run,[{...evidence,frame_index:8}]).groups[0].evidence.length,0);
});

test('text and profile edits made while interpretation is in flight keep its old reply unapproved',()=>{
  const caps=attributeCapabilities(),h=harness({capabilities:caps});h.bridge.submitTextWithProfile=(...args)=>h.calls.push(['submitTextWithProfile',...args]);
  h.controller.setDraft('requestText',koFixtures.text_and_profile_edits_made_while_interpretation.set_draft_text);h.controller.action('submit-text');h.controller.accept(ready({capabilities:caps,busy:true,task:null,phase:'request'}));
  h.controller.setDraft('requestText',koFixtures.text_and_profile_edits_made_while_interpretation.set_draft_text_2);h.controller.action('llm-profile','local');
  h.controller.accept(ready({capabilities:caps,...data('sample.tasks.interpret_people')}));h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');
  assert.equal(h.controller.snapshot().draft.changed,true);assert.equal(h.calls.length,1);assert.match(h.html(),new RegExp(koFixtures.text_and_profile_edits_made_while_interpretation.pattern));
  h.controller.action('submit-text');assert.deepEqual(h.calls[1],['submitTextWithProfile',koFixtures.text_and_profile_edits_made_while_interpretation.text,'local']);assert.equal(h.controller.snapshot().draft.changed,true);
  h.controller.accept(ready({capabilities:caps,busy:true,task:null}));h.controller.accept(ready({capabilities:caps,task:{...data('tasks.create').task,task_id:'new-text-task'}}));
  assert.equal(h.controller.snapshot().draft.changed,false);h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');assert.equal(h.calls[2][0],'confirmTask');
});

test('attribute edits made while a form request is in flight cannot approve its previous values',()=>{
  const caps=attributeCapabilities(),h=harness({capabilities:caps});h.controller.action('form-kind','attributes');h.controller.action('attribute-add');setCondition(h,'name','top.color');setCondition(h,'value','black');h.controller.action('submit-form');
  h.controller.accept(ready({capabilities:caps,busy:true,task:null}));setCondition(h,'value','red');
  const task={...data('tasks.create').task,conditions:[{condition_id:'color',role_id:'person',kind:'attribute',attribute:'top.color',operator:'equals',value:'black'}]};
  h.controller.accept(ready({capabilities:caps,task}));h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');assert.equal(h.calls.length,1);assert.equal(h.controller.snapshot().draft.changed,true);assert.equal(h.controller.snapshot().draft.conditions[0].value,'red');
  h.controller.action('submit-form');assert.equal(JSON.parse(h.calls[1][1]).conditions[0].value,'red');
  h.controller.accept(ready({capabilities:caps,busy:true,task:null}));h.controller.accept(ready({capabilities:caps,task:{...task,task_id:'red-task',conditions:[{...task.conditions[0],value:'red'}]}}));assert.equal(h.controller.snapshot().draft.changed,false);
  h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');assert.equal(h.calls[2][0],'confirmTask');
});

test('history selection, reset and new input clear stale submission bookkeeping',()=>{
  const caps=attributeCapabilities(),h=harness({capabilities:caps});h.controller.setDraft('requestText','old');h.controller.action('submit-text');h.controller.setDraft('requestText','changed');h.controller.accept(ready({capabilities:caps,...data('tasks.create')}));assert.equal(h.controller.snapshot().draft.changed,true);
  h.controller.action('select-run','history-run');h.controller.accept(ready({capabilities:caps,task:{...data('tasks.create').task,task_id:'history-task'}}));assert.equal(h.controller.snapshot().draft.changed,false);
  h.controller.action('reset');assert.equal(h.controller.snapshot().draft.changed,false);assert.equal(h.controller.snapshot().draft.requestText,'');
  h.controller.setDraft('requestText','new');h.controller.action('submit-text');h.controller.setDraft('requestText','changed again');h.controller.accept(ready({capabilities:caps,input:{input_id:'new-image'},task:null}));assert.equal(h.controller.snapshot().draft.changed,false);
});

test('native submission rejection cannot revive the previously approved plan',()=>{
  const approved={...data('tasks.plate_find_7'),...data('plans.plate_find_7'),task_confirmed:true},h=harness(approved);
  h.controller.action('form-kind','plate');h.controller.setDraft('plateText','7'.repeat(129));h.controller.action('submit-form');assert.equal(h.calls[0][0],'submitForm');
  h.controller.accept(ready({...approved,error:{code:'form_invalid',message:koFixtures.native_submission_rejection_cannot_revive_the_previously.message}}));
  assert.equal(h.controller.snapshot().draft.changed,true);h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');h.controller.action('start-run');assert.equal(h.calls.length,1);
  h.controller.setDraft('plateText','098');h.controller.action('submit-form');assert.equal(h.controller.snapshot().draft.changed,true);
  h.controller.accept(ready({task:null,busy:true}));h.controller.accept(ready({task:{...approved.task,task_id:'accepted-new-task'}}));assert.equal(h.controller.snapshot().draft.changed,false);
});

test('a bridge exception during resubmission also keeps stale approval blocked',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true});h.bridge.submitText=()=>{throw Error('bridge failed');};
  h.controller.setDraft('requestText','changed request');h.controller.action('submit-text');assert.equal(h.controller.snapshot().state.error.code,'bridge_failed');assert.equal(h.controller.snapshot().draft.changed,true);
  h.controller.action('start-run');assert.equal(h.calls.length,0);
});


test('interpretation warnings precede consent, escape remote text and survive same-task polling',()=>{
  const interpreted=data('sample.tasks.interpret_people');
  interpreted.interpretation.warnings=[{code:'concept_not_covered',message:koFixtures.interpretation_warnings_precede_consent_escape_remote_text.message,path:'/roles'},{code:'constraint_not_covered',message:koFixtures.interpretation_warnings_precede_consent_escape_remote_text.message_2,path:'/constraints'}];
  const h=harness(interpreted),html=h.html();
  assert.ok(html.indexOf(koFixtures.interpretation_warnings_precede_consent_escape_remote_text.index_of_text)<html.indexOf('id="photo-confirm-task"'));
  assert.match(html,new RegExp(koFixtures.interpretation_warnings_precede_consent_escape_remote_text.pattern));assert.match(html,new RegExp(koFixtures.interpretation_warnings_precede_consent_escape_remote_text.pattern_2));assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img src=x/);
  h.controller.setDraft('confirmed',true);h.controller.accept(ready({task:interpreted.task}));
  assert.match(h.html(),new RegExp(koFixtures.interpretation_warnings_precede_consent_escape_remote_text.pattern_3));assert.equal(h.controller.snapshot().draft.confirmed,true);
  h.controller.action('confirm-task');assert.deepEqual(h.calls,[['confirmTask']]);
  h.controller.accept(ready({task:{...interpreted.task,task_id:'different-task'}}));
  assert.doesNotMatch(h.html(),/pt-interpretation-warnings/);assert.equal(h.controller.snapshot().draft.confirmed,false);
  assert.equal(ui.renderInterpretationWarnings({warnings:[]}), '');
});

test('new interpretation warnings revoke old consent for the same task',()=>{
  const interpreted=data('sample.tasks.interpret_people'),h=harness(interpreted);h.controller.setDraft('confirmed',true);
  h.controller.accept(ready({...interpreted,interpretation:{...interpreted.interpretation,warnings:[{code:'concept_not_covered',message:koFixtures.new_interpretation_warnings_revoke_old_consent_for.message}]}}));
  assert.equal(h.controller.snapshot().draft.confirmed,false);h.controller.action('confirm-task');assert.equal(h.calls.length,0);
});

test('a new warning on an already prepared plan requires renewed review before execution',()=>{
  const interpreted=data('sample.tasks.interpret_people'),plan=data('plans.ready').plan;
  const h=harness({...interpreted,plan,task_confirmed:true});
  const warned={...interpreted,plan,task_confirmed:true,interpretation:{...interpreted.interpretation,warnings:[{code:'constraint_not_covered',message:koFixtures.a_new_warning_on_an_already_prepared.message}]}};
  h.controller.accept(ready(warned));h.controller.action('start-run');assert.equal(h.calls.length,0);
  assert.match(h.html(),/data-photo-action="start-run" aria-disabled="true" data-blocked-message=/);
  h.controller.accept(ready({...interpreted,plan,task_confirmed:true}));h.controller.action('start-run');assert.equal(h.calls.length,0);
  h.controller.setDraft('confirmed',true);h.controller.action('confirm-task');assert.deepEqual(h.calls,[['confirmTask']]);
  h.controller.accept(ready({...warned,plan:{...plan,plan_revision:plan.plan_revision+1}}));
  h.controller.action('start-run');assert.equal(h.calls[1][0],'startRun');
});

const openVocabularyCapabilities=()=>({...attributeCapabilities(),models:[{block:'detect.open',card_id:'fixture:owlv2',available:false,open_vocabulary:{language:'en',pattern:'^[a-z][a-z \\-]{0,40}$',example:'tumbler',note:koFixtures.shared.note}}],attributes:{targets:{...attributeCapabilities().attributes.targets,object:{color:['pink','white']},person:{...attributeCapabilities().attributes.targets.person,'headwear.type':['beanie','knit cap','brimmed hat','bucket hat'],'outerwear.material':['leather','denim','puffer','fleece']}},operators:['equals','not_equals']}});

test('open vocabulary plan names, English queries and object noun appear without changing params',()=>{
  const plan=data('plans.open_vocab_color').plan,before=structuredClone(plan),html=ui.renderPlan(plan,plan.readiness);
  assert.match(html,new RegExp(koFixtures.open_vocabulary_plan_names_english_queries_and.pattern));assert.match(html,new RegExp(koFixtures.open_vocabulary_plan_names_english_queries_and.pattern_2));assert.match(html,new RegExp(koFixtures.open_vocabulary_plan_names_english_queries_and.pattern_3));assert.deepEqual(plan,before);
});

test('new object color form follows server capability and submits exact noun and color',()=>{
  const h=harness({capabilities:openVocabularyCapabilities()});h.controller.action('form-kind','attributes');h.controller.action('attribute-target','object');h.controller.setDraft('objectNoun','tumbler');h.controller.action('attribute-add');setCondition(h,'name','color');setCondition(h,'value','pink');
  const html=h.html();assert.match(html,new RegExp(koFixtures.new_object_color_form_follows_server_capability.pattern));assert.match(html,/fixture:owlv2/);assert.match(html,new RegExp(koFixtures.new_object_color_form_follows_server_capability.pattern_2));assert.match(html,new RegExp(koFixtures.new_object_color_form_follows_server_capability.pattern_3));
  h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'attributes',target:'object',object_noun:'tumbler',action:'find',conditions:[{attribute:'color',operator:'equals',value:'pink'}]});
  assert.equal(h.calls.some(c=>c[0]==='startRun'),false);
});

test('object nouns are not translated, lowercased, injected or broadened from malformed capabilities',()=>{
  for(const noun of [koFixtures.object_nouns_are_not_translated_lowercased_injected.text,'Tumbler','<img src=x>','cup.*','a'.repeat(42),'','person','vehicle','car','truck','bus','motorcycle'])assert.equal(ui.objectNounValid(noun,openVocabularyCapabilities()),false);
  const caps=openVocabularyCapabilities();assert.equal(ui.objectNounValid('water bottle',caps),true);caps.models[0].open_vocabulary.pattern='.*';assert.equal(ui.objectNounValid('tumbler',caps),false);
  caps.models=[{block:'detect',concepts:['cup']}];assert.equal(ui.objectNounValid('cup',caps),true);assert.equal(ui.objectNounValid('tumbler',caps),false);
  const h=harness({capabilities:openVocabularyCapabilities()});h.controller.action('form-kind','attributes');h.controller.action('attribute-target','object');h.controller.action('attribute-add');setCondition(h,'name','color');setCondition(h,'value','pink');h.controller.setDraft('objectNoun',koFixtures.object_nouns_are_not_translated_lowercased_injected.set_draft_text);h.controller.action('submit-form');assert.deepEqual(h.calls,[]);assert.equal(h.controller.snapshot().draft.objectNoun,koFixtures.object_nouns_are_not_translated_lowercased_injected.expected);
});

test('beanie and material values remain capability driven and preserve exact values',()=>{
  const h=harness({capabilities:openVocabularyCapabilities()});h.controller.action('form-kind','attributes');h.controller.action('attribute-add');setCondition(h,'name','headwear.type');setCondition(h,'value','beanie');h.controller.action('attribute-add');setCondition(h,'name','outerwear.material',1);setCondition(h,'value','leather',1);
  assert.match(h.html(),new RegExp(koFixtures.beanie_and_material_values_remain_capability_driven.pattern));assert.match(h.html(),new RegExp(koFixtures.beanie_and_material_values_remain_capability_driven.pattern_2));assert.match(h.html(),new RegExp(koFixtures.beanie_and_material_values_remain_capability_driven.pattern_3));h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[0][1]).conditions,[{attribute:'headwear.type',operator:'equals',value:'beanie'},{attribute:'outerwear.material',operator:'equals',value:'leather'}]);
  assert.equal(JSON.parse(h.calls[0][1]).object_noun,undefined);
});

test('dataset source and extended unreliable reasons stay visible and escaped',()=>{
  const html=ui.renderQualityMetrics({'beanie:headwear_style=beanie':'unreliable(best 0.36, CUHK-PEDES)'});assert.match(html,new RegExp(koFixtures.dataset_source_and_extended_unreliable_reasons_stay.pattern));assert.match(html,/CUHK-PEDES/);
  const {run}=attributeRun();run.result.data.items.find(i=>i.kind==='attribute').dataset='<img src=x>';const result=ui.renderResult({run,evidence:[]});assert.match(result,new RegExp(koFixtures.dataset_source_and_extended_unreliable_reasons_stay.pattern_2));assert.match(result,/&lt;img src=x&gt;/);assert.doesNotMatch(result,/<img src=x/);
});

function improvementFixture() {
  const {run}=attributeRun();run.result.evidence_ids=['review-frame'];
  const task={task_id:run.task_id,request:koFixtures.shared.request,roles:[{role_id:'person',concept:'person'}],conditions:[{condition_id:'hat',role_id:'person',kind:'attribute',attribute:'headwear.type',operator:'equals',value:'hat'}]};
  const evidence=[{evidence_id:'review-frame',run_id:run.run_id,input_id:run.input_ids[0],frame_index:0,kind:'overlay',frame_size:{width:100,height:80}}];
  const improvement_options={run_id:run.run_id,targets:[{object_id:'c',condition_id:'hat',attribute:'headwear.type',value:'hat',reason_code:'attribute_unreliable'}],policy:koFixtures.shared.policy,options:[{option_id:'vlm_verify',title:koFixtures.shared.title,available:true,sends_external:true,consent_required:'external_send',what_is_sent:koFixtures.shared.what_is_sent,quote_id:'a'.repeat(64),quote:{provider:'fixture-provider',model:'fixture-vlm',url_host:'fixture.test',targets:1,estimate:{calls:1,cost_usd:0}},estimate:{cost_usd:0,seconds:35,calls:1,basis:koFixtures.shared.basis},evidence:{model:'fixture-vlm',label:'beanie',yes_precision:1,no_precision:0.56,samples:{positives:80,negatives:80}}},{option_id:'user_review',title:koFixtures.shared.title_2,available:true,sends_external:false,estimate:{user_minutes:1},collected:{'person/headwear_style=beanie':{yes:12,no:8}}}]};
  return {run,task,evidence,images:{'review-frame':'data:image/png;base64,YWJj'},input:{input_id:run.input_ids[0],probe:{width:100,height:80}},improvement_options,server_instance_id:'server-one'};
}
function improvementAction(h,name,payload={}){h.controller.action(name,JSON.stringify({...payload,scope:ui.improvementScope(h.controller.snapshot().state)}));}
function consentEvent(h,checked,scope=ui.improvementScope(h.controller.snapshot().state)) {
  const previous=global.document,events={},container={contains:()=>true,addEventListener:(name,handler)=>events[name]=handler,querySelectorAll:()=>[]};
  global.document={getElementById:id=>id==='photo-tasks-view'?container:null,activeElement:null};
  try {h.controller.afterRender();events.change({target:{id:'photo-improvement-consent',checked,dataset:{improvementScope:scope}}});}
  finally {global.document=previous;}
}

test('improvement options costs and trial evidence render without any GET or POST until click',()=>{
  const fixture=improvementFixture(),h=harness(fixture),original=structuredClone(fixture.run);const html=h.html();
  assert.match(html,new RegExp(koFixtures.improvement_options_costs_and_trial_evidence_render.pattern));assert.match(html,new RegExp(koFixtures.improvement_options_costs_and_trial_evidence_render.pattern_2));assert.match(html,new RegExp(koFixtures.improvement_options_costs_and_trial_evidence_render.pattern_3));assert.match(html,new RegExp(koFixtures.improvement_options_costs_and_trial_evidence_render.pattern_4));assert.match(html,new RegExp(koFixtures.improvement_options_costs_and_trial_evidence_render.pattern_5));assert.match(html,new RegExp(koFixtures.improvement_options_costs_and_trial_evidence_render.pattern_6));assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-options',{run_id:fixture.run.run_id});assert.deepEqual(h.calls,[['getImprovementOptions',fixture.run.run_id]]);assert.deepEqual(h.controller.snapshot().state.run,original);
});

test('external VLM requires selected method, real consent event and explicit start; duplicate start is blocked',()=>{
  const fixture=improvementFixture(),h=harness(fixture);
  improvementAction(h,'improvement-start',{option_id:'vlm_verify'});improvementAction(h,'improvement-select',{option_id:'vlm_verify'});improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);
  consentEvent(h,true);assert.equal(h.calls.length,0);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.equal(h.calls.length,1);assert.deepEqual(JSON.parse(h.calls[0][2]),{option_id:'vlm_verify',consent:{external_send:true},expected_quote_id:'a'.repeat(64)});assert.equal(h.calls[0][1],fixture.run.run_id);
  improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.equal(h.calls.length,1);
});

test('consent clears when run, server or option contract changes and stale UI clicks are rejected',()=>{
  const changedOptions=improvementFixture().improvement_options;changedOptions.options[0].quote_id='b'.repeat(64);
  for(const change of [{server_instance_id:'server-two'},{run:{...improvementFixture().run,run_id:'other-run'}},{improvement_options:changedOptions}]){
    const fixture=improvementFixture(),h=harness(fixture),scope=ui.improvementScope(h.controller.snapshot().state);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);h.controller.accept(ready({...fixture,...change}));
    assert.equal(h.controller.snapshot().improvementDraft.externalConsent,false);h.controller.action('improvement-start',JSON.stringify({scope,option_id:'vlm_verify'}));assert.deepEqual(h.calls,[]);
  }
});

test('identical polling keeps current consent and edited local text intact',()=>{
  const fixture=improvementFixture(),h=harness(fixture);h.controller.setDraft('requestText',koFixtures.identical_polling_keeps_current_consent_and_edited.set_draft_text);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);h.controller.accept(ready({...fixture,message:koFixtures.identical_polling_keeps_current_consent_and_edited.message}));
  assert.equal(h.controller.snapshot().improvementDraft.externalConsent,true);assert.equal(h.controller.snapshot().draft.requestText,koFixtures.identical_polling_keeps_current_consent_and_edited.expected);assert.deepEqual(h.calls,[]);
});

test('same-frame annotated preview uses original bbox with one image and direct review posts selected labels only',()=>{
  const fixture=improvementFixture(),h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'user_review'});const html=h.html();
  assert.match(html,new RegExp(koFixtures.same_frame_annotated_preview_uses_original_bbox.pattern));assert.match(html,/viewBox="0 0 100 80"/);assert.match(html,/rect x="1" y="2" width="29" height="38"/);assert.match(html,new RegExp(koFixtures.same_frame_annotated_preview_uses_original_bbox.pattern_2));assert.match(html,new RegExp(koFixtures.same_frame_annotated_preview_uses_original_bbox.pattern_3));
  improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'no'});assert.equal(h.calls.length,0);improvementAction(h,'improvement-start',{option_id:'user_review'});
  assert.deepEqual(JSON.parse(h.calls[0][2]),{option_id:'user_review',labels:[{object_id:'c',condition_id:'hat',answer:'no'}]});assert.deepEqual(h.controller.snapshot().state.run,fixture.run);
});

test('negative comparison is shown as requested predicate rather than inverted property',()=>{
  const fixture=improvementFixture();fixture.task.conditions[0].operator='not_equals';const h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'user_review'});assert.match(h.html(),new RegExp(koFixtures.negative_comparison_is_shown_as_requested_predicate.pattern));assert.match(h.html(),new RegExp(koFixtures.negative_comparison_is_shown_as_requested_predicate.pattern_2));
  improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'yes'});improvementAction(h,'improvement-start',{option_id:'user_review'});assert.equal(JSON.parse(h.calls[0][2]).labels[0].answer,'yes');
});

test('different frame/input/run, duplicate objects, stale task and unsupported reasons never become review targets',()=>{
  for(const mutate of [f=>f.run.result.data.items.find(i=>i.kind==='detection'&&i.object_ref.object_id==='c').object_ref.frame_index=1,f=>f.run.result.data.items.find(i=>i.kind==='detection'&&i.object_ref.object_id==='c').object_ref.input_id='other',f=>f.improvement_options.run_id='other',f=>f.run.result.data.items.push(structuredClone(f.run.result.data.items.find(i=>i.kind==='detection'&&i.object_ref.object_id==='c'))),f=>f.task.task_id='other',f=>f.improvement_options.targets[0].reason_code='occluded',f=>f.improvement_options.targets[0].value='helmet']){
    const fixture=improvementFixture();mutate(fixture);const h=harness(fixture);assert.deepEqual(ui.improvementTargets(h.controller.snapshot().state),[]);improvementAction(h,'improvement-select',{option_id:'user_review'});improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'yes'});improvementAction(h,'improvement-start',{option_id:'user_review'});assert.deepEqual(h.calls,[]);
  }
});

test('missing, mismatched or unsafe evidence blocks direct answers, but clean exact crop is accepted',()=>{
  for(const mutate of [f=>f.images={},f=>f.evidence[0].frame_index=7,f=>f.evidence[0].run_id='other',f=>f.evidence[0].frame_size.width=20,f=>f.images['review-frame']='https://example.test/secret.jpg']){
    const fixture=improvementFixture();mutate(fixture);const h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'user_review'});improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'yes'});improvementAction(h,'improvement-start',{option_id:'user_review'});assert.deepEqual(h.calls,[]);
  }
  const fixture=improvementFixture(),detection=fixture.run.result.data.items.find(i=>i.kind==='detection'&&i.object_ref.object_id==='c');fixture.evidence[0]={...fixture.evidence[0],kind:'crop',object_ref:detection.object_ref,bbox:detection.bbox};assert.equal(ui.targetPreview(fixture,ui.improvementTargets(fixture)[0]).kind,'crop');
  fixture.evidence[0].object_ref={...detection.object_ref,object_id:'plate-child'};fixture.evidence[0].parent_ref=detection.object_ref;assert.equal(ui.targetPreview(fixture,ui.improvementTargets(fixture)[0]),null);
});

test('review targets paginate 24 conditions and embed a single active image at most',()=>{
  const fixture=improvementFixture(),observation=fixture.run.result.data.items.find(i=>i.kind==='attribute'&&i.object_ref.object_id==='c'),condition=fixture.task.conditions[0];fixture.task.conditions=[];fixture.improvement_options.targets=[];fixture.run.result.data.items=fixture.run.result.data.items.filter(i=>i.kind!=='attribute');
  for(let i=0;i<80;i++){fixture.task.conditions.push({...condition,condition_id:'c'+i});fixture.improvement_options.targets.push({object_id:'c',condition_id:'c'+i,attribute:'headwear.type',value:'hat',reason_code:'attribute_unreliable'});fixture.run.result.data.items.push({...observation,condition_id:'c'+i});}
  const h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'user_review'});const html=h.html();assert.equal((html.match(/data-review-target=/g)||[]).length,24);assert.equal((html.match(/<image href=/g)||[]).length,1);assert.match(html,new RegExp(koFixtures.review_targets_paginate_24_conditions_and_embed.pattern));
  improvementAction(h,'improvement-page',{page:1});assert.match(h.html(),new RegExp(koFixtures.review_targets_paginate_24_conditions_and_embed.pattern_2));assert.equal((h.html().match(/<image href=/g)||[]).length,1);
});

test('writes are blocked for read-only, disconnected, busy, pending or running improvement states',()=>{
  for(const patch of [{can_write:false},{connection:'checking'},{busy:true},{pending_command:{uncertain:true}},{improvement:{run_id:improvementFixture().run.run_id,state:'running'}}]){
    const fixture=improvementFixture(),h=harness({...fixture,...patch});improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);
  }
});

test('receipt-only history shows unknown state, permits explicit GET and never infers success or POST',()=>{
  const fixture=improvementFixture(),receipt={improvement_id:'imp-one',run_id:fixture.run.run_id},h=harness({...fixture,can_write:false,improvement_history:[receipt]});
  assert.match(h.html(),new RegExp(koFixtures.receipt_only_history_shows_unknown_state_permits.pattern));assert.doesNotMatch(h.html(),new RegExp(koFixtures.receipt_only_history_shows_unknown_state_permits.pattern_2));improvementAction(h,'improvement-record',{improvement_id:'imp-one'});assert.deepEqual(h.calls,[['getImprovement','imp-one']]);improvementAction(h,'improvement-record',{improvement_id:'unlisted'});assert.equal(h.calls.length,1);
});

test('VLM answers and reviewed results stay separate from original, no is not reapplied and error remains error',()=>{
  const fixture=improvementFixture(),original=structuredClone(fixture.run),record={improvement_id:'imp-one',run_id:fixture.run.run_id,option_id:'vlm_verify',state:'succeeded',answers:[{object_id:'c',condition_id:'hat',claim:'hat?',answer:'no',applied:false,reason:'<img src=x>'},{object_id:'b',condition_id:'hat',answer:'error',applied:false,reason:'timeout'}],reviewed:[{object_id:'c',original:'unknown',reviewed:'true',changed_by:['hat']}]};
  const h=harness({...fixture,improvement:record}),html=h.html();assert.match(html,new RegExp(koFixtures.vlm_answers_and_reviewed_results_stay_separate.pattern));assert.match(html,new RegExp(koFixtures.vlm_answers_and_reviewed_results_stay_separate.pattern_2));assert.match(html,new RegExp(koFixtures.vlm_answers_and_reviewed_results_stay_separate.pattern_3));assert.match(html,new RegExp(koFixtures.vlm_answers_and_reviewed_results_stay_separate.pattern_4));assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img src=x/);assert.deepEqual(h.controller.snapshot().state.run,original);
  record.run_id='other';assert.equal(ui.renderImprovementRecord(fixture,record),'');
});

test('old same-run cost consent and method clicks cannot authorize a newly refreshed option',()=>{
  const fixture=improvementFixture(),h=harness(fixture),scope=ui.improvementScope(h.controller.snapshot().state);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);
  const updated=structuredClone(fixture);updated.improvement_options.options[0].estimate.cost_usd=2;updated.improvement_options.options[0].quote_id='b'.repeat(64);h.controller.accept(ready(updated));
  h.controller.action('improvement-select',JSON.stringify({scope,option_id:'vlm_verify'}));assert.equal(h.controller.snapshot().improvementDraft.option,'');
  improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true,scope);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);
});

test('unknown saved statuses block a new costly start and active improvement prevents switching to older records',()=>{
  const fixture=improvementFixture(),receipt={run_id:fixture.run.run_id,improvement_id:'older'},h=harness({...fixture,improvement_history:[receipt]});improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);assert.match(h.html(),new RegExp(koFixtures.unknown_saved_statuses_block_a_new_costly.pattern));
  const current={run_id:fixture.run.run_id,improvement_id:'active',state:'running',option_id:'vlm_verify'};h.controller.accept(ready({...fixture,improvement_history:[receipt,current],improvement:current}));improvementAction(h,'improvement-record',{improvement_id:'older'});assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-record',{improvement_id:'active'});assert.deepEqual(h.calls,[['getImprovement','active']]);
});

const editCapabilities=()=>({plan_edits:{allowed:{detector:{values:['coco','open'],meaning:koFixtures.shared.meaning},score_min:{min:0.1,max:0.9,meaning:koFixtures.shared.meaning_2},verifier:{values:[true,false],meaning:koFixtures.shared.meaning_3}}}});
function planAction(h,name,payload){h.controller.action(name,name==='plan-edit-choice'?JSON.stringify({scope:ui.planScope(h.controller.snapshot().state),...payload}):ui.planScope(h.controller.snapshot().state));}
function scoreEvent(h,value,scope=ui.planScope(h.controller.snapshot().state)) {
  const previous=global.document,events={},container={contains:()=>true,addEventListener:(name,handler)=>events[name]=handler,querySelectorAll:()=>[]};
  global.document={getElementById:id=>id==='photo-tasks-view'?container:null,activeElement:null};
  try{h.controller.afterRender();events.input({target:{value,dataset:{planEditField:'score_min',planScope:scope}}});}
  finally{global.document=previous;}
}
function planFixture(){return {...data('tasks.create'),...data('plans.ready'),capabilities:editCapabilities(),task_confirmed:true,plan_confirmed:true,server_instance_id:'server-one'};}

test('plan editing offers only declared safe fields, exact allowed options and no raw model-path inputs',()=>{
  const h=harness(planFixture()),html=h.html();assert.match(html,new RegExp(koFixtures.plan_editing_offers_only_declared_safe_fields.pattern));assert.match(html,new RegExp(koFixtures.plan_editing_offers_only_declared_safe_fields.pattern_2));assert.match(html,new RegExp(koFixtures.plan_editing_offers_only_declared_safe_fields.pattern_3));assert.match(html,/min="0.1" max="0.9"/);assert.match(html,new RegExp(koFixtures.plan_editing_offers_only_declared_safe_fields.pattern_4));assert.match(html,new RegExp(koFixtures.plan_editing_offers_only_declared_safe_fields.pattern_5));assert.deepEqual(h.calls,[]);
  assert.doesNotMatch(ui.renderPlanEditor({plan:planFixture().plan,capabilities:{plan_edits:{allowed:{shell:{values:['command']},model_path:{values:['/private']}}}}},{}),/data-photo-action="plan-edit-choice"/);
  const narrowed={plan_edits:{allowed:{detector:{values:['open','danger']},score_min:{min:0.3,max:0.8},verifier:{values:[false,'true']}}}};assert.deepEqual(ui.planEditSupport(narrowed).detector.values,['open']);assert.deepEqual(ui.planEditSupport(narrowed).verifier.values,[false]);assert.equal(ui.planEditSupport({plan_edits:{allowed:{score_min:{min:0,max:1}}}}).score_min,undefined);
});

test('one plan edit submits the full supported current configuration and requires explicit apply',()=>{
  const fixture=planFixture();fixture.plan.nodes.find(n=>n.block==='detect').params.score_min=0.73;const h=harness(fixture);
  planAction(h,'plan-edit-choice',{name:'detector',value:'open'});assert.deepEqual(h.calls,[]);h.controller.action('start-run');assert.deepEqual(h.calls,[]);
  planAction(h,'plan-edit-apply');assert.deepEqual(JSON.parse(h.calls[0][1]),{detector:'open',score_min:0.73,verifier:false});assert.equal(h.calls[0][0],'editPlan');assert.deepEqual(h.controller.snapshot().state.task,fixture.task);
});

test('plan verifier uses strict booleans, persists true current verifier and rejects unsupported paths',()=>{
  const fixture=planFixture();fixture.plan.nodes.push({node_id:'attr',block:'attribute.clip',params:{verifier:{card_id:'fixture:vit-l'}}});const h=harness(fixture);
  for(const payload of [{name:'verifier',value:'false'},{name:'model_path',value:'/private'},{name:'detector',value:'other'}])planAction(h,'plan-edit-choice',payload);
  assert.deepEqual(h.controller.snapshot().planOverrides,{});scoreEvent(h,'0.4');planAction(h,'plan-edit-apply');assert.equal(JSON.parse(h.calls[0][1]).verifier,true);
  planAction(h,'plan-edit-choice',{name:'verifier',value:false});planAction(h,'plan-edit-apply');assert.equal(JSON.parse(h.calls[1][1]).verifier,false);
});

test('out-of-range, blank and non-finite score values block plan mutation; boundaries remain literal',()=>{
  for(const value of ['','0.09','0.91','NaN','Infinity']){const h=harness(planFixture());scoreEvent(h,value);planAction(h,'plan-edit-apply');assert.deepEqual(h.calls,[]);assert.match(h.html(),/data-photo-action="plan-edit-apply" disabled/);}
  for(const value of ['0.1','0.9']){const h=harness(planFixture());scoreEvent(h,value);planAction(h,'plan-edit-apply');assert.equal(JSON.parse(h.calls[0][1]).score_min,Number(value));}
});

test('plan edits remain local on polls, clear at new revision and reject stale scope events',()=>{
  const fixture=planFixture(),h=harness(fixture),scope=ui.planScope(h.controller.snapshot().state);scoreEvent(h,'0.63');h.controller.accept(ready({...fixture,message:koFixtures.plan_edits_remain_local_on_polls_clear.message}));assert.equal(h.controller.snapshot().planOverrides.score_min,0.63);
  h.controller.accept(ready({...fixture,plan:{...fixture.plan,plan_revision:fixture.plan.plan_revision+1},plan_confirmed:false}));assert.deepEqual(h.controller.snapshot().planOverrides,{});
  h.controller.action('plan-edit-choice',JSON.stringify({scope,name:'detector',value:'open'}));scoreEvent(h,'0.3',scope);h.controller.action('plan-edit-apply',scope);assert.deepEqual(h.calls,[]);
});

test('new plan approval is an explicit action; start never falls through after editing or conflict',()=>{
  const fixture=planFixture(),h=harness({...fixture,plan_confirmed:false,error:{code:'plan_revision_conflict',message:koFixtures.new_plan_approval_is_an_explicit_action.message,details:{latest_revision:2}}});h.controller.action('start-run');assert.deepEqual(h.calls,[]);assert.match(h.html(),new RegExp(koFixtures.new_plan_approval_is_an_explicit_action.pattern));
  planAction(h,'confirm-plan');assert.deepEqual(h.calls,[['confirmPlan']]);h.controller.action('start-run');assert.equal(h.calls.length,1);
  h.controller.accept(ready({...fixture,plan_confirmed:true}));h.controller.action('start-run');assert.equal(h.calls[1][0],'startRun');
});

test('a plan-null unsupported edit has readable readiness and never offers undefined or premature approval',()=>{
  const fixture=planFixture(),h=harness({...fixture,plan:null,readiness:{state:'unsupported',reasons:[{code:'edit_not_possible',message:koFixtures.a_plan_null_unsupported_edit_has_readable.message}]},plan_confirmed:false});
  assert.match(h.html(),new RegExp(koFixtures.a_plan_null_unsupported_edit_has_readable.pattern));assert.doesNotMatch(h.html(),new RegExp(koFixtures.a_plan_null_unsupported_edit_has_readable.pattern_2));planAction(h,'confirm-plan');h.controller.action('start-run');assert.deepEqual(h.calls,[]);
  const plan={...fixture.plan,readiness:{state:'needs_setup',reasons:[]}},pending=harness({...fixture,plan,plan_confirmed:false});assert.match(pending.html(),/data-photo-action="confirm-plan" aria-disabled="true" data-blocked-message=/);planAction(pending,'confirm-plan');assert.deepEqual(pending.calls,[]);
});

test('discarding unapplied edits restores prior confirmed plan without a network request',()=>{
  const h=harness(planFixture());scoreEvent(h,'0.7');planAction(h,'plan-edit-discard');assert.deepEqual(h.controller.snapshot().planOverrides,{});assert.deepEqual(h.calls,[]);h.controller.action('start-run');assert.deepEqual(h.calls,[['startRun']]);
});

test('plan writes and confirmation stay blocked for read-only, pending, busy, changed draft and active run',()=>{
  for(const patch of [{can_write:false},{pending_command:{kind:'start'}},{busy:true},{run:{state:'running'}},{connection:'checking'}]){const h=harness({...planFixture(),plan_confirmed:false,...patch});planAction(h,'plan-edit-choice',{name:'detector',value:'open'});scoreEvent(h,'0.6');planAction(h,'plan-edit-apply');planAction(h,'confirm-plan');assert.deepEqual(h.calls,[]);}
  const h=harness({...planFixture(),plan_confirmed:false});h.controller.setDraft('requestText',koFixtures.plan_writes_and_confirmation_stay_blocked_for.set_draft_text);planAction(h,'plan-edit-choice',{name:'detector',value:'open'});planAction(h,'confirm-plan');assert.deepEqual(h.calls,[]);
});

test('config changes explain the blocked old run and direct users to make and confirm a new plan',()=>{
  const fixture=planFixture(),run={...data('runs.succeeded').run,state:'failed',result:null,error:{code:'config_changed',message:koFixtures.config_changes_explain_the_blocked_old_run.message}};const h=harness({...fixture,run});assert.match(h.html(),new RegExp(koFixtures.config_changes_explain_the_blocked_old_run.pattern));assert.match(h.html(),new RegExp(koFixtures.config_changes_explain_the_blocked_old_run.pattern_2));assert.match(h.html(),new RegExp(koFixtures.config_changes_explain_the_blocked_old_run.pattern_3));assert.deepEqual(h.calls,[]);
});

function cleanImprovementFixture(){
  const fixture=improvementFixture(),detection=fixture.run.result.data.items.find(item=>item.kind==='detection'&&item.object_ref.object_id==='c');detection.frame_ref={input_id:detection.object_ref.input_id,frame_index:0,pts_s:0,width:100,height:80};
  const target=fixture.improvement_options.targets[0];Object.assign(target,{operator:'equals',object_ref:structuredClone(detection.object_ref),frame_ref:structuredClone(detection.frame_ref),bbox:[...detection.bbox],crop_uri:`/api/v1/runs/${fixture.run.run_id}/objects/c/crop.jpg`});
  fixture.improvement_options.server_instance_id=fixture.server_instance_id;fixture.improvement_options.records=[];fixture.improvement_images={};return fixture;
}

test('declared clean crop never falls back to annotated evidence and loads only after an explicit GET click',()=>{
  const fixture=cleanImprovementFixture(),h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'user_review'});assert.match(h.html(),new RegExp(koFixtures.declared_clean_crop_never_falls_back_to.pattern));assert.doesNotMatch(h.html(),/<svg|<image href=/);
  improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'yes'});improvementAction(h,'improvement-start',{option_id:'user_review'});assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-crop',{object_id:'c',condition_id:'hat'});assert.deepEqual(h.calls,[['getImprovementCrop',fixture.run.run_id,'c']]);
  const target=fixture.improvement_options.targets[0];h.controller.accept(ready({...fixture,improvement_images:{[target.crop_uri]:'data:image/jpeg;base64,YWJj'}}));assert.match(h.html(),new RegExp(koFixtures.declared_clean_crop_never_falls_back_to.pattern_2));assert.doesNotMatch(h.html(),/<svg/);
  improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'yes'});improvementAction(h,'improvement-start',{option_id:'user_review'});assert.equal(h.calls[1][0],'startImprovement');
});

test('clean crop rejects mismatched input/frame/box/operator/object, foreign server and arbitrary URI',()=>{
  for(const mutate of [f=>f.improvement_options.targets[0].object_ref.input_id='wrong',f=>f.improvement_options.targets[0].frame_ref.width=200,f=>f.improvement_options.targets[0].frame_ref.pts_s=3,f=>f.improvement_options.targets[0].frame_ref.captured_at='different-time',f=>f.improvement_options.targets[0].bbox[0]=5,f=>f.improvement_options.targets[0].operator='not_equals',f=>f.improvement_options.targets[0].crop_uri='https://private.test/picture',f=>f.improvement_options.targets[0].crop_uri=`/api/v1/runs/${f.run.run_id}/objects/other/crop.jpg`,f=>f.improvement_options.server_instance_id='other']){const fixture=cleanImprovementFixture();mutate(fixture);const h=harness(fixture);assert.deepEqual(ui.improvementTargets(h.controller.snapshot().state),[]);improvementAction(h,'improvement-crop',{object_id:'c',condition_id:'hat'});assert.deepEqual(h.calls,[]);}
});

test('clean crop images must be safe native data URLs keyed to the exact crop URI',()=>{
  const fixture=cleanImprovementFixture(),target=fixture.improvement_options.targets[0];
  for(const url of ['https://private.test/crop.jpg','file:///private.jpg','data:image/svg+xml;base64,YWJj','data:image/jpeg;base64,YWJj" onerror="bad']){fixture.improvement_images={[target.crop_uri]:url};assert.equal(ui.targetPreview(fixture,ui.improvementTargets(fixture)[0]),null);}
  fixture.improvement_images={'other/crop.jpg':'data:image/jpeg;base64,YWJj'};assert.equal(ui.targetPreview(fixture,ui.improvementTargets(fixture)[0]),null);
});

test('changed quotes clear consent, show fresh estimate, and require explicit options refresh before any new POST',()=>{
  const fixture=improvementFixture(),h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);
  const improvement_error={code:'quote_changed',message:koFixtures.changed_quotes_clear_consent_show_fresh_estimate.message,details:{quote_id:'b'.repeat(64),quote:{provider:'changed-provider',model:'changed-vlm',url_host:'changed.test',targets:1,estimate:{calls:1,cost_usd:2}}}};
  h.controller.accept(ready({...fixture,improvement_error}));assert.equal(h.controller.snapshot().improvementDraft.externalConsent,false);assert.match(h.html(),/changed-provider/);assert.match(h.html(),new RegExp(koFixtures.changed_quotes_clear_consent_show_fresh_estimate.pattern));assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-options',{run_id:fixture.run.run_id});assert.deepEqual(h.calls,[['getImprovementOptions',fixture.run.run_id]]);
  fixture.improvement_options.options[0].quote_id='b'.repeat(64);h.controller.accept(ready({...fixture,improvement_error:null}));improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.equal(JSON.parse(h.calls[1][2]).expected_quote_id,'b'.repeat(64));
});

test('missing and malformed VLM quotes cannot authorize external calls',()=>{
  for(const quote of [undefined,'','old-id','A'.repeat(64),'a'.repeat(63)]){const fixture=improvementFixture();fixture.improvement_options.options[0].quote_id=quote;const h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);assert.match(h.html(),new RegExp(koFixtures.missing_and_malformed_vlm_quotes_cannot_authorize.pattern));}
});

test('translated quote error messages preserve manual choices but changed quote details reset them',()=>{
  const fixture=improvementFixture(),error={code:'quote_changed',message:koFixtures.translated_quote_error_messages_preserve_manual_choices.message,details:{quote_id:'b'.repeat(64)},retryable:false};
  const h=harness({...fixture,improvement_error:error});
  improvementAction(h,'improvement-select',{option_id:'user_review'});
  improvementAction(h,'improvement-answer',{object_id:'c',condition_id:'hat',answer:'yes'});
  const before=structuredClone(h.controller.snapshot().improvementDraft),generation=h.controller.snapshot().state.client_improvement_generation;
  assert.equal(before.option,'user_review');
  for(const message of ['The quote has changed.',koFixtures.translated_quote_error_messages_preserve_manual_choices.text]){
    h.controller.accept(ready({...fixture,improvement_error:{...error,message}}));
    assert.deepEqual(h.controller.snapshot().improvementDraft,before);
    assert.equal(h.controller.snapshot().state.client_improvement_generation,generation);
    assert.deepEqual(h.calls,[]);
  }
  h.controller.accept(ready({...fixture,improvement_error:{...error,message:'The quote has changed.',details:{quote_id:'c'.repeat(64)}}}));
  assert.equal(h.controller.snapshot().improvementDraft.option,'');
  assert.equal(h.controller.snapshot().state.client_improvement_generation,generation+1);
  assert.deepEqual(h.calls,[]);
});

test('quote-only contract changes invalidate old consent even with unchanged run and price',()=>{
  const fixture=improvementFixture(),h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);const next=structuredClone(fixture);next.improvement_options.options[0].quote_id='c'.repeat(64);h.controller.accept(ready(next));assert.equal(h.controller.snapshot().improvementDraft.externalConsent,false);assert.deepEqual(h.calls,[]);
});

test('server improvement records are visible without local receipts and explicit GET works read-only',()=>{
  const fixture=improvementFixture();fixture.improvement_options.records=[{improvement_id:'mcp-one',run_id:fixture.run.run_id,option_id:'user_review',state:'succeeded',command_id:null}];const h=harness({...fixture,can_write:false});assert.match(h.html(),new RegExp(koFixtures.server_improvement_records_are_visible_without_local.pattern));improvementAction(h,'improvement-record',{improvement_id:'mcp-one'});assert.deepEqual(h.calls,[['getImprovement','mcp-one']]);assert.equal((h.html().match(/data-improvement-id="mcp-one"/g)||[]).length,1);
});

test('legacy improvement records remain readable but do not claim verified server and quote binding',()=>{
  const fixture=improvementFixture(),record={improvement_id:'legacy',run_id:fixture.run.run_id,option_id:'vlm_verify',state:'succeeded',binding_unavailable:true},h=harness({...fixture,improvement:record});
  assert.match(h.html(),new RegExp(koFixtures.legacy_improvement_records_remain_readable_but_do.pattern));assert.match(h.html(),new RegExp(koFixtures.legacy_improvement_records_remain_readable_but_do.pattern_2));assert.deepEqual(h.calls,[]);
});

test('interrupted improvements stay terminal, explain restart and never auto-retry; deliberate new selection remains possible',()=>{
  const fixture=improvementFixture();fixture.improvement_options.records=[{improvement_id:'interrupted-one',run_id:fixture.run.run_id,option_id:'vlm_verify',state:'interrupted',error:{code:'server_restarted',message:koFixtures.interrupted_improvements_stay_terminal_explain_restart_and.message}}];const h=harness(fixture);assert.match(h.html(),new RegExp(koFixtures.interrupted_improvements_stay_terminal_explain_restart_and.pattern));assert.match(h.html(),new RegExp(koFixtures.interrupted_improvements_stay_terminal_explain_restart_and.pattern_2));assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.equal(h.calls[0][0],'startImprovement');
});

test('a failed review record folds its error code for general and beginner users',()=>{
  const fixture=improvementFixture();fixture.improvement_options.records=[{improvement_id:'failed-one',run_id:fixture.run.run_id,option_id:'vlm_verify',state:'failed',error:{code:'record_code_probe',message:''}}];
  const h=harness(fixture);
  const record=role=>{const html=h.controller.render(role,'results');const start=html.indexOf('data-improvement-id="failed-one"');assert.ok(start>=0,role);return html.slice(start,html.indexOf('</article>',start));};
  for(const role of ['general','beginner'])assert.match(record(role),/<details data-photo-disclosure="error-code"[^]*record_code_probe[^]*<\/details>/,role);
  for(const role of ['developer','api'])assert.doesNotMatch(record(role),/data-photo-disclosure="error-code"/,role);
  assert.deepEqual(h.calls,[]);
});

test('running server-side records block costly starts and switching to a different receipt',()=>{
  const fixture=improvementFixture();fixture.improvement_options.records=[{improvement_id:'server-active',run_id:fixture.run.run_id,state:'running'},{improvement_id:'old-one',run_id:fixture.run.run_id,state:'succeeded'}];const h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'vlm_verify'});consentEvent(h,true);improvementAction(h,'improvement-start',{option_id:'vlm_verify'});improvementAction(h,'improvement-record',{improvement_id:'old-one'});assert.deepEqual(h.calls,[]);improvementAction(h,'improvement-record',{improvement_id:'server-active'});assert.deepEqual(h.calls,[['getImprovement','server-active']]);
});

test('lost improvement receipt offers read-only by-command recovery without automatic replay or legacy replacement',()=>{
  const h=harness({pending_command:{kind:'improvement',uncertain:true,can_recover:true,legacy_unbound:true},can_write:false});assert.match(h.html(),new RegExp(koFixtures.lost_improvement_receipt_offers_read_only_by.pattern));assert.doesNotMatch(h.html(),/data-photo-action="replace-cancel"/);assert.deepEqual(h.calls,[]);h.controller.action('recover-improvement');assert.deepEqual(h.calls,[['recoverImprovementCommand']]);h.controller.action('resend');assert.equal(h.calls.length,1);
  h.controller.accept(ready({pending_command:{kind:'improvement',uncertain:true,can_recover:false}}));h.controller.action('recover-improvement');assert.equal(h.calls.length,1);
});

function videoFixture() {
  const input=data('inputs.register_video').input,task=data('tasks.video_unique_tracks').task,plan=data('plans.video_unique_tracks').plan,run=data('runs.video_unique_tracks').run,evidence=data('runs.video_evidence').evidence;
  const capabilities={...openVocabularyCapabilities(),...editCapabilities(),inputs:{kinds:['image','video'],extensions:['.jpg','.png'],video:{extensions:['.mp4','.webm','.mkv','.avi','.mov','.ogv','.m4v'],upload_max_bytes:536870912,max_bytes:8589934592,note:koFixtures.shared.note_2}},models:[{block:'detect',concepts:['dog','person','cup'],classes:['dog','person','cup']},...openVocabularyCapabilities().models]};
  capabilities.plan_edits.allowed.score_min.defaults={coco:0.5,open:0.3};
  return {input,task,plan,run,evidence,images:{},capabilities,server_instance_id:run.server_instance_id,task_confirmed:true,plan_confirmed:true};
}

test('video input extension and upload limits follow server capability and offer native path registration',()=>{
  const f=videoFixture(),h=harness({...f,task:null,plan:null,run:null}),html=h.html();
  assert.match(html,new RegExp(koFixtures.video_input_extension_and_upload_limits_follow.pattern));assert.match(html,/\.mp4, \.webm/);assert.match(html,new RegExp(koFixtures.video_input_extension_and_upload_limits_follow.pattern_2));assert.match(html,new RegExp(koFixtures.video_input_extension_and_upload_limits_follow.pattern_3));assert.match(html,/9\.07/);assert.match(html,/30/);assert.match(html,/1920 × 1080/);
  h.controller.action('choose-input');h.controller.setDraft('serverPath','/media/server/sample.mkv');h.controller.action('input-path');
  assert.deepEqual(h.calls,[['chooseInput'],['registerInputPath','/media/server/sample.mkv']]);
  const caps={inputs:{kinds:['video'],video:{extensions:['https://bad.test','.mp4','<script>'],upload_max_bytes:-1}}};assert.deepEqual(ui.videoInputSupport(caps).extensions,['.mp4']);assert.equal(ui.videoInputSupport(caps).upload_max_bytes,null);
  const photoOnly=harness({capabilities:{inputs:{kinds:['image']}}});assert.doesNotMatch(photoOnly.html(),/data-photo-action="choose-input"/);assert.match(photoOnly.html(),/data-photo-action="choose-image"/);
});

test('video upload progress reflects measured bytes only and never an invented processing percentage',()=>{
  const f=videoFixture(),h=harness({...f,input_upload:{sent:1048576,total:4194304},busy:true});
  assert.match(h.html(),/photo-input-upload.*max="4194304" value="1048576"/);assert.match(h.html(),/1 \/ 4 MB/);assert.doesNotMatch(h.html(),/25%/);
  for(const progress of [{sent:2,total:1},{sent:-1,total:100},{fraction:0.5},null]){h.controller.accept(ready({...f,input_upload:progress}));assert.doesNotMatch(h.html(),/id="photo-input-upload"/);}
});

test('video form submits exact generic target with no attributes and keeps count/find separate from photos',()=>{
  const f=videoFixture(),h=harness({...f,task:null,plan:null,run:null});h.controller.setDraft('videoTarget','german shepherd');h.controller.action('submit-form');
  assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'video',target:'german shepherd',action:'count'});assert.equal(h.calls[0][0],'submitForm');
  h.controller.action('form-action','find');h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[1][1]),{kind:'video',target:'german shepherd',action:'find'});
  assert.match(h.html(),new RegExp(koFixtures.video_form_submits_exact_generic_target_with.pattern));assert.match(h.html(),new RegExp(koFixtures.video_form_submits_exact_generic_target_with.pattern_2));assert.match(h.html(),new RegExp(koFixtures.video_form_submits_exact_generic_target_with.pattern_3));assert.doesNotMatch(h.html(),/id="photo-plate-text"|data-photo-action="attribute-add"/);
  h.controller.action('form-kind','attributes');assert.equal(h.controller.snapshot().draft.kind,'people');assert.deepEqual(h.controller.snapshot().draft.conditions,[]);
});

test('video target capability rejects unsafe or translated nouns without changing user text',()=>{
  const f=videoFixture();for(const value of [koFixtures.video_target_capability_rejects_unsafe_or_translated.text,'Dog','<img src=x>','dog.*','a'.repeat(42),'']){
    const h=harness({...f,task:null,plan:null,run:null});h.controller.setDraft('videoTarget',value);h.controller.action('submit-form');assert.deepEqual(h.calls,[]);assert.equal(h.controller.snapshot().draft.videoTarget,value);
  }
  const caps={models:[{block:'detect',concepts:['dog']}]};assert.equal(ui.videoTargetValid('dog',caps),true);assert.equal(ui.videoTargetValid('german shepherd',caps),false);assert.equal(ui.videoTargetValid('person',f.capabilities),true);
  const h=harness({...f,capabilities:{...f.capabilities,inputs:{kinds:['image']}},task:null,plan:null,run:null});h.controller.action('submit-form');assert.deepEqual(h.calls,[]);
});

test('video natural language keeps original request and does not rewrite unsupported appearance requests',()=>{
  const f=videoFixture(),h=harness({...f,task:null,plan:null,run:null});h.controller.setDraft('requestText',koFixtures.video_natural_language_keeps_original_request_and.set_draft_text);h.controller.action('submit-text');assert.deepEqual(h.calls,[['submitText',koFixtures.video_natural_language_keeps_original_request_and.text]]);
  const unsupported=data('plans.video_frame_scope_unsupported');h.controller.accept(ready({...f,...unsupported}));const html=h.html();assert.match(html,new RegExp(koFixtures.video_natural_language_keeps_original_request_and.pattern));for(const reason of unsupported.readiness.reasons)assert.ok(html.includes(reason.code));h.controller.action('start-run');assert.equal(h.calls.length,1);
});

test('video block view shows sample cap and tracking parameters and hides ignored verifier edits',()=>{
  const f=videoFixture(),html=ui.renderPlan(f.plan,f.plan.readiness,f.run),editor=ui.renderPlanEditor(f,{});
  for(const label of [koFixtures.video_block_view_shows_sample_cap_and.text,koFixtures.video_block_view_shows_sample_cap_and.text_2,koFixtures.video_block_view_shows_sample_cap_and.text_3,koFixtures.video_block_view_shows_sample_cap_and.text_4,koFixtures.video_block_view_shows_sample_cap_and.text_5,koFixtures.video_block_view_shows_sample_cap_and.text_6,koFixtures.video_block_view_shows_sample_cap_and.text_7])assert.ok(html.includes(label));assert.match(html,/3000/);assert.match(html,new RegExp(koFixtures.video_block_view_shows_sample_cap_and.pattern));assert.match(html,new RegExp(koFixtures.video_block_view_shows_sample_cap_and.pattern_2));assert.doesNotMatch(editor,new RegExp(koFixtures.video_block_view_shows_sample_cap_and.pattern_3));assert.match(editor,new RegExp(koFixtures.video_block_view_shows_sample_cap_and.pattern_4));
  const h=harness(f);planAction(h,'plan-edit-choice',{name:'verifier',value:true});assert.deepEqual(h.controller.snapshot().planOverrides,{});planAction(h,'plan-edit-choice',{name:'detector',value:'open'});assert.match(h.html(),/id="photo-plan-score"[^>]*value="0.3"/);planAction(h,'plan-edit-apply');assert.deepEqual(JSON.parse(h.calls[0][1]),{detector:'open',score_min:0.3});
});

test('detector defaults switch both directions while preserving explicitly edited score in same pending edit',()=>{
  const f=planFixture();f.capabilities.plan_edits.allowed.score_min.defaults={coco:0.5,open:0.3};
  const h=harness(f);planAction(h,'plan-edit-choice',{name:'detector',value:'open'});assert.equal(h.controller.snapshot().planOverrides.score_min,0.3);planAction(h,'plan-edit-choice',{name:'detector',value:'coco'});assert.equal(h.controller.snapshot().planOverrides.score_min,0.5);
  scoreEvent(h,'0.66');planAction(h,'plan-edit-choice',{name:'detector',value:'open'});planAction(h,'plan-edit-apply');assert.equal(JSON.parse(h.calls[0][1]).score_min,0.66);
  planAction(h,'plan-edit-discard');planAction(h,'plan-edit-choice',{name:'detector',value:'open'});scoreEvent(h,'0.61');planAction(h,'plan-edit-choice',{name:'detector',value:'coco'});assert.equal(h.controller.snapshot().planOverrides.score_min,0.61);
});

test('default automatic score survives polls and manual score flag resets at a new plan revision',()=>{
  const f=videoFixture(),h=harness(f);scoreEvent(h,'0.67');h.controller.accept(ready({...f,message:koFixtures.default_automatic_score_survives_polls_and_manual.message}));planAction(h,'plan-edit-choice',{name:'detector',value:'open'});assert.equal(h.controller.snapshot().planOverrides.score_min,0.67);
  const next=structuredClone(f);next.plan.plan_revision++;h.controller.accept(ready(next));planAction(h,'plan-edit-choice',{name:'detector',value:'open'});assert.equal(h.controller.snapshot().planOverrides.score_min,0.3);
  const malformed=structuredClone(f.capabilities);malformed.plan_edits.allowed.score_min.defaults={coco:1,open:'0.3',unknown:0.4};assert.deepEqual(ui.planEditSupport(malformed).score_min.defaults,{});
});

test('video count and task scope explicitly mean distinct tracks rather than distinct actual individuals',()=>{
  const f=videoFixture(),html=ui.renderResult(f);assert.match(html,/<strong>20<\/strong>/);assert.match(html,new RegExp(koFixtures.video_count_and_task_scope_explicitly_mean.pattern));assert.match(html,new RegExp(koFixtures.video_count_and_task_scope_explicitly_mean.pattern_2));assert.match(html,new RegExp(koFixtures.video_count_and_task_scope_explicitly_mean.pattern_3));assert.match(html,new RegExp(koFixtures.video_count_and_task_scope_explicitly_mean.pattern_4));assert.match(ui.renderTask(f.task),new RegExp(koFixtures.video_count_and_task_scope_explicitly_mean.pattern_5));
  const zero=structuredClone(f);zero.run.result.data.items=zero.run.result.data.items.filter(i=>i.kind==='count');zero.run.result.data.items[0].value=0;assert.match(ui.renderResult(zero),/<strong>0<\/strong>/);assert.match(ui.renderResult(zero),new RegExp(koFixtures.video_count_and_task_scope_explicitly_mean.pattern_6));
});

test('video tracks join evidence by exact run input session track object frame timestamp and bbox',()=>{
  const f=videoFixture(),group=ui.videoTrackGroups(f)[0];assert.equal(group.evidence.length,1);const evidence=group.evidence[0],d=group.detection;assert.equal(evidence.pts_s,d.frame_ref.pts_s);
  const mutations=[{run_id:'other'},{input_id:'other'},{track_ref:{...evidence.track_ref,session_id:'other'}},{track_ref:{...evidence.track_ref,track_id:'other'}},{track_ref:{...evidence.track_ref,input_id:'other'}},{frame_index:999},{pts_s:evidence.pts_s+1},{frame_size:{width:1,height:1}},{bbox:[0,0,1,1]},{object_ref:{...evidence.object_ref,object_id:'wrong'}}];
  for(const patch of mutations){const changed={...f,evidence:[{...evidence,...patch}],images:{[evidence.evidence_id]:'data:image/png;base64,YWJj'}};assert.equal(ui.videoTrackGroups(changed)[0].evidence.length,0);assert.equal(ui.safeImage(changed,changed.evidence[0]),'');assert.doesNotMatch(ui.renderResult(changed),/<img/);}
});

test('video evidence loads only on user click, never rendering all images or issuing model/external calls',()=>{
  const f=videoFixture(),h=harness(f),e=ui.videoTrackGroups(f)[0].evidence[0];assert.equal((h.html().match(/data-video-track=/g)||[]).length,20);assert.match(h.html(),new RegExp(koFixtures.video_evidence_loads_only_on_user_click.pattern));assert.match(h.html(),new RegExp(koFixtures.video_evidence_loads_only_on_user_click.pattern_2));assert.deepEqual(h.calls,[]);
  h.controller.action('load-evidence',e.evidence_id);assert.deepEqual(h.calls,[['loadEvidence',e.evidence_id]]);h.controller.action('load-evidence','unlisted');assert.equal(h.calls.length,1);
  h.controller.accept(ready({...f,images:{[e.evidence_id]:'data:image/jpeg;base64,YWJj'}}));assert.equal((h.html().match(/<img /g)||[]).length,1);assert.match(h.html(),new RegExp(koFixtures.video_evidence_loads_only_on_user_click.pattern_3));assert.equal(h.calls.length,1);
});

test('a shown evidence image offers one named in-app "view larger" control bound to that image, and none before it loads',()=>{
  const f=videoFixture(),h=harness(f),e=ui.videoTrackGroups(f)[0].evidence[0],t=key=>globalThis.EfantasLocale.t(key);
  assert.doesNotMatch(h.html(),/data-image-viewer-open|data-viewer-key|data-image-viewer/);
  h.controller.accept(ready({...f,images:{[e.evidence_id]:'data:image/jpeg;base64,YWJj'}}));
  const html=h.html(),figure=html.match(/<figure class="pt-evidence[^"]*" data-viewer-key="([^"]+)" data-viewer-caption="([^"]+)"><img [^>]*data-image-viewer>[\s\S]*?<\/figure>/);
  assert.ok(figure,'the figure carries the viewer key and caption');assert.equal(figure[1],'evidence:'+e.evidence_id);
  assert.equal((html.match(/data-image-viewer-open/g)||[]).length,1);
  const control=figure[0].match(/<button type="button" class="pt-view-large iv-open" data-image-viewer-open aria-label="([^"]+)"><span class="iv-open-icon" aria-hidden="true"><\/span><span>([^<]+)<\/span><\/button><\/figcaption>/);
  assert.ok(control,'the control sits at the end of the caption');
  assert.equal(control[2],t('analysis.evidence.view_large'));assert.ok(control[1].startsWith(control[2]),'the visible words begin the accessible name');
  assert.ok(control[1].includes(figure[2]),'the name says which image opens');
  assert.doesNotMatch(figure[0],/<svg/);assert.equal(h.calls.length,0,'rendering the control asks the bridge for nothing');
});

test('video evidence retrieval is read-only but refuses foreign detections and cross-run selections',()=>{
  const f=videoFixture(),h=harness({...f,can_write:false}),e=ui.videoTrackGroups(f)[0].evidence[0];h.controller.action('load-evidence',e.evidence_id);assert.equal(h.calls.length,1);
  const wrong=structuredClone(f);wrong.run.result.data.items.find(i=>i.kind==='detection').track_ref.session_id='foreign';h.controller.accept(ready({...wrong,can_write:false}));h.controller.action('load-evidence',e.evidence_id);assert.equal(h.calls.length,1);
  h.controller.accept(ready({...f,run:{...f.run,run_id:'foreign'}}));h.controller.action('load-evidence',e.evidence_id);assert.equal(h.calls.length,1);
});

test('video progress exposes actual block state and completed server measurements without guessed percentages',()=>{
  const f=videoFixture();f.run.state='running';f.run.node_states.find(n=>n.node_id==='trk').state='running';f.events=[{run_id:f.run.run_id,node_id:'src',state:'succeeded',info:{effective_fps:2.5,duration_s:9.07}}];
  const html=ui.renderRunProgress(f);assert.match(html,new RegExp(koFixtures.video_progress_exposes_actual_block_state_and.pattern));assert.match(html,new RegExp(koFixtures.video_progress_exposes_actual_block_state_and.pattern_2));assert.match(html,/2.5/);assert.match(html,new RegExp(koFixtures.video_progress_exposes_actual_block_state_and.pattern_3));assert.doesNotMatch(html,/\d+%|value="\d/);
  f.run.state='succeeded';f.events.push({run_id:f.run.run_id,node_id:'trk',state:'succeeded',info:{frames_read:272,sampled:23,seconds:1.1}});assert.match(ui.renderRunProgress(f),/272/);assert.match(ui.renderRunProgress(f),/23/);assert.match(ui.renderRunProgress(f),/1.1/);
  f.events=[{run_id:'foreign',node_id:'src',state:'succeeded',info:{effective_fps:999}}];assert.doesNotMatch(ui.renderRunProgress(f),/999/);
});

test('video result keeps photo-only improvements hidden and refuses their actions',()=>{
  const f=videoFixture(),review=improvementFixture(),h=harness({...f,improvement_options:{...review.improvement_options,run_id:f.run.run_id},improvement_history:[{...review,run_id:f.run.run_id}]});assert.doesNotMatch(h.html(),new RegExp(koFixtures.video_result_keeps_photo_only_improvements_hidden.pattern));h.controller.action('improvement-options',JSON.stringify({scope:ui.improvementScope(h.controller.snapshot().state),run_id:f.run.run_id}));assert.deepEqual(h.calls,[]);
});

test('video writes remain blocked under unavailable permissions and stop/history retain existing native identity',()=>{
  const f=videoFixture();for(const patch of [{can_write:false},{supported:false},{connection:'error'},{busy:true}]){const h=harness({...f,...patch});h.controller.setDraft('serverPath','/video.mp4');for(const action of ['choose-input','input-path','submit-form'])h.controller.action(action);assert.deepEqual(h.calls,[]);}
  f.run.state='running';const h=harness(f);h.controller.action('cancel-run');h.controller.action('select-run',f.run.run_id);assert.deepEqual(h.calls,[['cancelRun'],['selectRun',f.run.run_id]]);
});

test('video track pagination renders at most 24 rows and rejects stale cross-run page commands',()=>{
  const f=videoFixture(),original=ui.videoTrackGroups(f)[0],d=original.detection,e=original.evidence[0];f.run.result.data.items=[];f.evidence=[];f.run.result.evidence_ids=[];
  for(let i=0;i<80;i++){
    const track_ref={...d.track_ref,track_id:'t'+i},object_ref={...d.object_ref,object_id:'dog_t'+i},evidence_id=f.run.run_id+'.pagination'+i;
    f.run.result.data.items.push({...d,track_ref,object_ref});f.evidence.push({...e,track_ref,object_ref,evidence_id});f.run.result.evidence_ids.push(evidence_id);
  }
  const h=harness(f);assert.equal((h.html().match(/data-video-track=/g)||[]).length,24);assert.match(h.html(),new RegExp(koFixtures.video_track_pagination_renders_at_most_24.pattern));assert.deepEqual(h.calls,[]);
  const scope=ui.videoScope(h.controller.snapshot().state);h.controller.action('video-page',JSON.stringify({scope,page:1}));assert.match(h.html(),new RegExp(koFixtures.video_track_pagination_renders_at_most_24.pattern_2));assert.equal((h.html().match(/data-video-track=/g)||[]).length,24);
  h.controller.action('video-page',JSON.stringify({scope,page:9}));assert.match(h.html(),/25~48/);
  h.controller.accept(ready({...f,run:{...f.run,run_id:'new-run'}}));h.controller.action('video-page',JSON.stringify({scope,page:2}));assert.doesNotMatch(h.html(),/49~72/);assert.deepEqual(h.calls,[]);
});

test('invalid video representative geometry cannot become clickable evidence',()=>{
  const f=videoFixture(),d=ui.videoTrackGroups(f)[0].detection,e=ui.videoTrackGroups(f)[0].evidence[0];
  for(const patch of [{bbox:[0,0,3000,4000]},{bbox:[0,0,-1,5]},{frame_ref:{...d.frame_ref,pts_s:-1}},{object_ref:{...d.object_ref,frame_index:999}}]){
    const changed=structuredClone(f);Object.assign(changed.run.result.data.items[0],patch);changed.images[e.evidence_id]='data:image/png;base64,YWJj';assert.equal(ui.safeImage(changed,changed.evidence[0]),'');const h=harness(changed);h.controller.action('load-evidence',e.evidence_id);assert.deepEqual(h.calls,[]);
  }
});

function advancedVideoFixture(name='video_appearances_color',timeline='video_timeline') {
  const base=videoFixture(),run=data('runs.'+name).run,plan=data('plans.video_appearances_color').plan;
  const input={...base.input,input_id:run.input_ids[0]},task={...base.task,aggregate:{kind:'count',of:'dog',scope:'appearances'},inputs:[{input_id:input.input_id,kind:'video'}]};
  const capabilities={...base.capabilities,actions:{count:{scopes:['frame','unique_tracks','appearances'],condition_kinds:['attribute','text']},find:{condition_kinds:['attribute','text']},track:{inputs:['video']}},capture:{how:'supported'},sessions:{kinds:['screen','camera'],screen_modes:['full','window','region']},quick_answer:{how:'supported'}};
  return {...base,input,task,plan,run,capabilities,timeline:data('runs.'+timeline).timeline,server_instance_id:run.server_instance_id,evidence:data('runs.video_appearances_evidence').evidence};
}

test('bound timeline renders segment times, appearance scope, monochrome and actual partial range',()=>{
  const f=advancedVideoFixture();f.timeline.monochrome=true;f.timeline.scene_cuts=[2.5];f.timeline.processed={samples:40,frames_read:240,first_pts_s:0,last_pts_s:7.8,target_fps:5,effective_fps:4.9,complete:false,stopped:'max_samples'};
  const html=ui.renderResult(f);assert.match(html,new RegExp(koFixtures.bound_timeline_renders_segment_times_appearance_scope.pattern));assert.match(html,/pt-time-axis/);assert.match(html,new RegExp(koFixtures.bound_timeline_renders_segment_times_appearance_scope.pattern_2));assert.match(html,new RegExp(koFixtures.bound_timeline_renders_segment_times_appearance_scope.pattern_3));assert.match(html,new RegExp(koFixtures.bound_timeline_renders_segment_times_appearance_scope.pattern_4));assert.match(html,new RegExp(koFixtures.bound_timeline_renders_segment_times_appearance_scope.pattern_5));assert.match(html,new RegExp(koFixtures.bound_timeline_renders_segment_times_appearance_scope.pattern_6));assert.match(html,/4.9/);assert.doesNotMatch(html,/<img/);
  for(const patch of [{run_id:'foreign'},{input_id:'foreign'},{session_id:'foreign'}])assert.equal(ui.timelineFor({...f,timeline:{...f.timeline,...patch}}),null);
});

test('secondary segment evidence needs exact timeline frame time bbox and run input session binding',()=>{
  const f=advancedVideoFixture(),track=f.timeline.tracks[0],original=f.evidence.find(e=>e.evidence_id===track.segments[0].evidence_id);
  assert.ok(original);const e={...original,evidence_id:'secondary-frame',frame_index:600,pts_s:20,object_ref:{...original.object_ref,frame_index:600}};
  track.segments.push({start_s:19,end_s:21,frame_index:600,pts_s:20,bbox:e.bbox,evidence_id:e.evidence_id});f.evidence.push(e);f.run.result.evidence_ids.push(e.evidence_id);f.images={[e.evidence_id]:'data:image/jpeg;base64,YWJj'};
  assert.equal(ui.videoTrackGroups(f)[0].evidence.includes(e),false);assert.equal(ui.timelineEvidenceBound(f,e),true);assert.equal(ui.safeImage(f,e),f.images[e.evidence_id]);
  for(const patch of [{kind:'crop'},{run_id:'other'},{input_id:'other'},{frame_index:599},{pts_s:20.1},{bbox:[0,0,1,1]},{track_ref:{...e.track_ref,session_id:'other'}},{track_ref:{...e.track_ref,track_id:'other'}},{object_ref:{...e.object_ref,object_id:'other'}},{frame_size:{width:1,height:1}}]){
    const changed={...e,...patch};assert.equal(ui.safeImage({...f,evidence:[changed]},changed),'');
  }
  const trackOnly={...e};delete trackOnly.object_ref;assert.equal(ui.timelineEvidenceBound(f,trackOnly),true);
});

test('timeline is capped at 24 tracks per page and segment geometry cannot inject layout or image actions',()=>{
  const f=advancedVideoFixture(),track=f.timeline.tracks[0];f.timeline.tracks=Array.from({length:70},(_,i)=>({...structuredClone(track),track_ref:{...track.track_ref,track_id:'t'+(i+1)},object_id:'dog_t'+(i+1)}));
  const h=harness(f);assert.equal((h.html().match(/data-timeline-track=/g)||[]).length,24);assert.deepEqual(h.calls,[]);
  h.controller.action('video-page',JSON.stringify({scope:ui.videoScope(h.controller.snapshot().state),page:2}));assert.equal((h.html().match(/data-timeline-track=/g)||[]).length,22);
  h.controller.action('video-page',JSON.stringify({scope:'foreign',page:0}));assert.equal((h.html().match(/data-timeline-track=/g)||[]).length,22);
  f.timeline.tracks[0].segments=[{start_s:'0;evil',end_s:3,frame_index:0,pts_s:0,bbox:[0,0,2,2],evidence_id:'fake'}];assert.doesNotMatch(ui.renderTimeline(f),/evil/);
});

test('progress uses largest seq with exact session and input; unknown total stays indeterminate',()=>{
  const f=advancedVideoFixture('track_selected','track_selected_timeline'),events=data('runs.track_progress_events').events;
  f.events=[...events.filter(e=>e.type==='progress').reverse(),{...events.find(e=>e.type==='progress'),seq:999,input_id:'foreign',done:1,total:1}];
  assert.equal(ui.validProgress(f).seq,8);assert.match(ui.renderRunProgress(f),new RegExp(koFixtures.progress_uses_largest_seq_with_exact_session.pattern));assert.doesNotMatch(ui.renderRunProgress(f),/100%/);
  const p={...events.find(e=>e.type==='progress'),seq:10,total:null};f.events=[p];assert.match(ui.renderRunProgress(f),new RegExp(koFixtures.progress_uses_largest_seq_with_exact_session.pattern_2));assert.match(ui.renderRunProgress(f),/<progress id="photo-video-progress"><\/progress>/);
  for(const patch of [{done:-1},{done:302,total:301},{done:NaN},{total:0},{session_id:'other'},{seq:-1}])assert.equal(ui.validProgress({...f,events:[{...p,...patch}]}),undefined);
});

test('evidence pages are metadata-only user actions and read-only connections can retrieve them',()=>{
  const f=advancedVideoFixture(),h=harness({...f,evidence_total:300,evidence_next_cursor:'100',can_write:false});assert.match(h.html(),new RegExp(koFixtures.evidence_pages_are_metadata_only_user_actions.pattern));assert.deepEqual(h.calls,[]);
  h.controller.action('evidence-more');h.controller.action('timeline-refresh');assert.deepEqual(h.calls,[['loadMoreEvidence'],['refreshTimeline']]);
  h.controller.accept(ready({...f,evidence_next_cursor:null}));h.controller.action('evidence-more');assert.equal(h.calls.length,2);
});

test('appearance form preserves explicit scope and allows only server advertised video conditions',()=>{
  const f=advancedVideoFixture(),h=harness({...f,task:null,plan:null,run:null});h.controller.action('video-scope','appearances');h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'video',target:'person',action:'count',scope:'appearances'});
  h.controller.action('form-kind','plate');h.controller.setDraft('plateText','7');h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[1][1]),{kind:'plate',text:'7',operator:'contains',action:'count',scope:'appearances'});
  h.controller.action('form-kind','video');h.controller.action('form-action','track');h.controller.action('submit-form');assert.equal(JSON.parse(h.calls[2][1]).action,'track');
  h.controller.action('video-scope','frame');assert.equal(h.controller.snapshot().draft.videoScope,'appearances');h.controller.action('form-action','count');assert.match(h.html(),new RegExp(koFixtures.appearance_form_preserves_explicit_scope_and_allows.pattern));
});

test('other domain vocabulary stays literal, clears old conditions and submits only advertised values',()=>{
  const f=advancedVideoFixture();f.capabilities.attributes.other_domains={warehouse_demo:{version:'demo1',targets:{person:{helmet:['helmet','no helmet'],vest:['vest','no vest']}}}};
  const h=harness({...f,task:null,plan:null,run:null});h.controller.action('form-kind','attributes');h.controller.action('attribute-domain','warehouse_demo');h.controller.action('attribute-add');const row=h.controller.snapshot().draft.conditions[0].row_id;
  h.controller.action('attribute-name',JSON.stringify({row_id:row,value:'helmet'}));h.controller.action('attribute-value',JSON.stringify({row_id:row,value:'no helmet'}));h.controller.action('submit-form');const body=JSON.parse(h.calls[0][1]);assert.equal(body.domain,'warehouse_demo');assert.deepEqual(body.conditions,[{attribute:'helmet',operator:'equals',value:'no helmet'}]);assert.match(h.html(),new RegExp(koFixtures.other_domain_vocabulary_stays_literal_clears_old.pattern));
  h.controller.action('attribute-domain','urban_street');assert.deepEqual(h.controller.snapshot().draft.conditions,[]);h.controller.action('attribute-domain','unknown');assert.equal(h.controller.snapshot().draft.attributeDomain,'urban_street');
});

test('pixel heuristic and similarity scores remain distinct from accuracy and retain observation reasons',()=>{
  const f=advancedVideoFixture(),items=f.run.result.data.items,attribute=items.find(i=>i.kind==='attribute');assert.ok(attribute);
  assert.match(ui.renderResult(f),new RegExp(koFixtures.pixel_heuristic_and_similarity_scores_remain_distinct.pattern));assert.match(ui.renderPlan(f.plan),new RegExp(koFixtures.pixel_heuristic_and_similarity_scores_remain_distinct.pattern_2));assert.doesNotMatch(ui.renderPlan(f.plan),new RegExp(koFixtures.pixel_heuristic_and_similarity_scores_remain_distinct.pattern_3));
  const ex=data('runs.find_by_example').run;assert.match(ui.renderResult({run:ex,task:data('tasks.find_by_example').task,evidence:[],images:{}}),new RegExp(koFixtures.pixel_heuristic_and_similarity_scores_remain_distinct.pattern_4));assert.match(ui.renderResult({run:ex,task:data('tasks.find_by_example').task,evidence:[],images:{}}),new RegExp(koFixtures.pixel_heuristic_and_similarity_scores_remain_distinct.pattern_5));
});

test('capture is a deliberate frame request and never starts a task or run',()=>{
  const f=advancedVideoFixture(),h=harness({...f,task:null,plan:null,run:null});h.controller.setDraft('captureTime','4.2');h.controller.action('capture-input');assert.deepEqual(h.calls,[['captureInput','{"pts_s":4.2}']]);
  h.controller.setDraft('captureTime','-1');h.controller.action('capture-input');h.controller.setDraft('captureTime','NaN');h.controller.action('capture-input');assert.equal(h.calls.length,1);assert.match(h.html(),new RegExp(koFixtures.capture_is_a_deliberate_frame_request_and.pattern));
  h.controller.setDraft('captureTime','3');h.controller.action('capture-reference');assert.deepEqual(JSON.parse(h.calls[1][1]),{pts_s:3,reference:true});
});

test('numbered capture selection is bound to current run input object and preserves explicit execution',()=>{
  const input=data('inputs.capture_from_video').input,run=data('runs.capture_find_numbered').run,h=harness({input,run,capabilities:advancedVideoFixture().capabilities,server_instance_id:run.server_instance_id});const d=ui.numberedDetections(h.controller.snapshot().state)[0];assert.ok(d);
  const scope=ui.videoScope(h.controller.snapshot().state),payload={scope,object_id:d.object_ref.object_id,input_id:input.input_id,run_id:run.run_id};assert.match(h.html(),new RegExp(koFixtures.numbered_capture_selection_is_bound_to_current.pattern));assert.deepEqual(h.calls,[]);
  h.controller.action('select-object',JSON.stringify({...payload,run_id:'other'}));assert.deepEqual(h.calls,[]);h.controller.action('select-object',JSON.stringify(payload));assert.deepEqual(h.calls,[['setTaskOptions',JSON.stringify({selection:run.run_id+':'+d.object_ref.object_id})]]);
  h.controller.action('captured-source');assert.equal(h.calls[1][0],'useCapturedSource');h.controller.action('capture-find-all');assert.deepEqual(JSON.parse(h.calls[2][1]),{kind:'objects',target:'anything',action:'find'});assert.ok(!h.calls.some(c=>c[0]==='startRun'));
});

function sessionFixture() {
  const f=advancedVideoFixture(),session=data('sessions.start_camera').session,sources=data('sessions.sources');
  return {...f,session_sources:sources,session:null,sessions:[],task:null,plan:null,run:null,server_instance_id:session.server_instance_id};
}

test('session start requires explicit matching source consent and does not capture app-PC implicitly',()=>{
  const f=sessionFixture(),h=harness(f);h.controller.action('session-start');assert.deepEqual(h.calls,[]);h.controller.setDraft('captureConsent',true);h.controller.action('session-start');
  assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'screen',source:{mode:'full',monitor:'all'},fps:5,buffer_s:15,consent:{capture:true}});assert.match(h.html(),new RegExp(koFixtures.session_start_requires_explicit_matching_source_consent.pattern));assert.match(h.html(),new RegExp(koFixtures.session_start_requires_explicit_matching_source_consent.pattern_2));assert.equal(h.controller.snapshot().draft.captureConsent,false);
  h.controller.setDraft('captureConsent',true);h.controller.action('session-choice',JSON.stringify({name:'screenMode',value:'window'}));assert.equal(h.controller.snapshot().draft.captureConsent,false);h.controller.action('session-start');assert.equal(h.calls.length,1);
});

test('screen window and region use advertised server IDs and bounded server coordinates',()=>{
  const f=sessionFixture(),h=harness(f);h.controller.action('session-choice',JSON.stringify({name:'screenMode',value:'window'}));h.controller.action('session-choice',JSON.stringify({name:'sessionWindow',value:f.session_sources.screen.windows[0].window_id}));h.controller.setDraft('captureConsent',true);h.controller.action('session-start');assert.deepEqual(JSON.parse(h.calls[0][1]).source,{mode:'window',window_id:f.session_sources.screen.windows[0].window_id});assert.match(h.html(),new RegExp(koFixtures.screen_window_and_region_use_advertised_server.pattern));
  h.controller.action('session-choice',JSON.stringify({name:'screenMode',value:'region'}));for(const [key,value] of Object.entries({regionX:'5',regionY:'6',regionW:'100',regionH:'200'}))h.controller.setDraft(key,value);h.controller.setDraft('captureConsent',true);h.controller.action('session-start');assert.deepEqual(JSON.parse(h.calls[1][1]).source,{mode:'region',rect:[5,6,100,200]});assert.match(h.html(),new RegExp(koFixtures.screen_window_and_region_use_advertised_server.pattern_2));
  for(const [key,value] of [['regionW','-1'],['regionX','100000'],['regionH','2.5']]){h.controller.setDraft(key,value);h.controller.setDraft('captureConsent',true);h.controller.action('session-start');assert.equal(h.calls.length,2);}
});

test('camera source needs an advertised device and cannot start from fabricated selection',()=>{
  const f=sessionFixture();f.session_sources.camera={available:true,devices:[{device:0,path:'/dev/video0',name:'USB camera'}]};const h=harness(f);h.controller.action('session-choice',JSON.stringify({name:'sessionKind',value:'camera'}));h.controller.action('session-choice',JSON.stringify({name:'sessionDevice',value:'999'}));h.controller.setDraft('captureConsent',true);h.controller.action('session-start');assert.deepEqual(h.calls,[]);
  h.controller.action('session-choice',JSON.stringify({name:'sessionDevice',value:'0'}));h.controller.setDraft('captureConsent',true);h.controller.action('session-start');assert.deepEqual(JSON.parse(h.calls[0][1]).source,{device:0});
  f.session_sources.screen.available=false;f.session_sources.screen.reason='Wayland is not supported';assert.match(ui.renderSessions(f,h.controller.snapshot().draft,false),/USB camera/);
});

test('active session has visible capture stop and explicit now last-N future-N actions',()=>{
  const f=sessionFixture(),session=data('sessions.start_camera').session,h=harness({...f,session});assert.match(h.html(),new RegExp(koFixtures.active_session_has_visible_capture_stop_and.pattern));assert.deepEqual(h.calls,[]);
  h.controller.action('session-preview');h.controller.action('session-capture');h.controller.action('session-reference');h.controller.setDraft('sessionClip','3');h.controller.action('session-clip');h.controller.setDraft('sessionDuration','30');h.controller.action('session-live');h.controller.action('session-stop');
  assert.deepEqual(h.calls,[['loadSessionPreview',0],['captureSession','{"seconds_ago":0}'],['captureSession','{"seconds_ago":0,"reference":true}'],['captureSession','{"clip_s":3}'],['selectSessionInput'],['stopSession']]);assert.match(h.html(),new RegExp(koFixtures.active_session_has_visible_capture_stop_and.pattern_2));assert.ok(!h.calls.some(c=>c[0]==='startRun'));
  h.controller.accept(ready({...f,session:{...session,state:'stalled'},session_preview:'data:image/jpeg;base64,YWJj'}));assert.match(h.html(),new RegExp(koFixtures.active_session_has_visible_capture_stop_and.pattern_3));assert.doesNotMatch(h.html(),/<img/);h.controller.action('session-preview');assert.equal(h.calls.length,6);
});

test('future-N choice stages only matching session plan and still requires revision confirmation',()=>{
  const f=sessionFixture(),session=data('sessions.start_camera').session,h=harness({...f,session});h.controller.setDraft('sessionDuration','30');h.controller.action('session-live');
  const input={input_id:session.input_id,kind:'camera',session_id:session.session_id},plan={...f.plan,nodes:[{node_id:'src',block:'source.session',params:{duration_s:20}},{node_id:'trk',block:'track.video',params:{score_min:.5,detector:'coco'}}],readiness:{state:'ready'}};f.capabilities.plan_edits.allowed.duration_s={min:5,max:600};
  h.controller.accept(ready({...f,session,input,plan,task:f.task,task_confirmed:true,plan_confirmed:true}));assert.equal(h.controller.snapshot().planOverrides.duration_s,30);h.controller.action('start-run');assert.equal(h.calls.length,1);h.controller.action('plan-edit-apply',ui.planScope(h.controller.snapshot().state));assert.equal(h.calls[1][0],'editPlan');assert.equal(JSON.parse(h.calls[1][1]).duration_s,30);
  h.controller.accept(ready({...f,session,input,plan:{...plan,plan_revision:plan.plan_revision+1,nodes:[{...plan.nodes[0],params:{duration_s:30}},plan.nodes[1]]},task:f.task,task_confirmed:true,plan_confirmed:false}));h.controller.action('start-run');assert.equal(h.calls.length,2);assert.match(h.html(),new RegExp(koFixtures.future_n_choice_stages_only_matching_session.pattern));
});

test('external quick question requires exact quote input text server and explicit cost consent',()=>{
  const f=advancedVideoFixture(),q=data('quick_answers.quote'),h=harness({...f,input:{...f.input,input_id:q.input_id},server_instance_id:q.server_instance_id,quick_quote:q,task:null,plan:null,run:null});h.controller.setDraft('quickText',q.text);assert.equal(ui.quickQuoteBound(h.controller.snapshot().state,h.controller.snapshot().draft),true);
  assert.match(h.html(),/0.00331/);assert.match(h.html(),new RegExp(koFixtures.external_quick_question_requires_exact_quote_input.pattern));assert.deepEqual(h.calls,[]);h.controller.action('quick-start');assert.deepEqual(h.calls,[]);h.controller.setDraft('quickConsent',true);h.controller.action('quick-start');assert.deepEqual(h.calls,[['startQuickAnswer',JSON.stringify({consent:{external_send:true},expected_quote_id:q.quote_id})]]);assert.equal(h.controller.snapshot().draft.quickConsent,false);
  h.controller.setDraft('quickConsent',true);h.controller.setDraft('quickText',koFixtures.external_quick_question_requires_exact_quote_input.set_draft_text);h.controller.action('quick-start');assert.equal(h.calls.length,1);assert.equal(h.controller.snapshot().draft.quickConsent,false);
  for(const patch of [{input_id:'foreign'},{server_instance_id:'foreign'},{text:'foreign'},{quote_id:'short'},{available:false}])assert.equal(ui.quickQuoteBound({...h.controller.snapshot().state,quick_quote:{...q,...patch}},{quickText:q.text}),false);
});

test('quote changes invalidate consent and quick answer is separate ungrounded result without auto replay',()=>{
  const q=data('quick_answers.quote'),answer=data('quick_answers.succeeded').quick_answer,f=advancedVideoFixture(),state={...f,input:{...f.input,input_id:q.input_id},server_instance_id:q.server_instance_id,quick_quote:q,quick_answer:answer,task:null,plan:null,run:null},h=harness(state);h.controller.setDraft('quickText',q.text);h.controller.setDraft('quickConsent',true);h.controller.accept(ready({...state,quick_quote:{...q,quote_id:'f'.repeat(64)}}));assert.equal(h.controller.snapshot().draft.quickConsent,false);assert.match(h.html(),new RegExp(koFixtures.quote_changes_invalidate_consent_and_quick_answer.pattern));assert.doesNotMatch(h.html(),/—/);assert.deepEqual(h.calls,[]);h.controller.action('quick-refresh');assert.deepEqual(h.calls,[['refreshQuickAnswer']]);
  h.controller.accept(ready({...state,pending_command:{kind:'quick_answer',uncertain:true},can_write:false}));h.controller.action('quick-recover');assert.deepEqual(h.calls.at(-1),['recoverQuickAnswerCommand']);h.controller.action('quick-start');assert.equal(h.calls.length,2);
});

test('same-identity timeline is labeled uncertain identity and photo improvements are hidden',()=>{
  const run=data('runs.identity_video').run,plan=data('plans.identity_video').plan,task=data('tasks.identity_video').task,timeline=data('runs.identity_video_timeline').timeline,f=advancedVideoFixture();Object.assign(f,{run,plan,task,timeline,input:{...f.input,input_id:run.input_ids[0]}});const html=ui.renderResult(f);assert.match(html,new RegExp(koFixtures.same_identity_timeline_is_labeled_uncertain_identity.pattern));assert.match(html,new RegExp(koFixtures.same_identity_timeline_is_labeled_uncertain_identity.pattern_2));assert.match(html,new RegExp(koFixtures.same_identity_timeline_is_labeled_uncertain_identity.pattern_3));assert.match(html,/<strong>5<\/strong>/);assert.doesNotMatch(html,new RegExp(koFixtures.same_identity_timeline_is_labeled_uncertain_identity.pattern_4));
  const photo=harness({run:data('runs.identity_photo').run,plan:data('plans.identity_photo').plan,task:data('tasks.identity_photo').task});assert.doesNotMatch(photo.html(),/data-photo-action="improvement-options"/);photo.controller.action('improvement-options','{}');assert.deepEqual(photo.calls,[]);
});

test('extension reference APIs only stage exact native options and cannot change active approved runs',()=>{
  const h=harness();assert.equal(h.controller.chooseReference(),true);assert.equal(h.controller.setTaskOptions({example:'ref_input',identity:null}),true);assert.deepEqual(h.calls,[['chooseReference'],['setTaskOptions','{"example":"ref_input","identity":null}']]);assert.ok(!Object.hasOwn(h.controller.extensionSnapshot().state,'images'));
  h.controller.accept(ready({run:{state:'running'}}));assert.equal(h.controller.chooseReference(),false);assert.equal(h.controller.setTaskOptions({identity:'person_private'}),false);assert.equal(h.calls.length,2);
});

test('identity plan displays server-pinned centroid or max rule and reference count without claiming accuracy',()=>{
  const plan=data('plans.identity_collected_centroid').plan,html=ui.renderPlan(plan);assert.match(html,new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern));assert.match(html,new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern_2));assert.ok(html.includes(plan.nodes.find(n=>n.block==='identity.face').params.terms_version));assert.match(html,new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern_3));assert.match(html,new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern_4));
  const one=structuredClone(plan),node=one.nodes.find(n=>n.block==='identity.face');node.params.reference_rule='max';node.params.references=node.params.references.slice(0,1);assert.match(ui.renderPlan(one),new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern_5));assert.match(ui.renderPlan(one),new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern_6));
  node.params.reference_rule='server-custom';assert.match(ui.renderPlan(one),/server-custom/);assert.doesNotMatch(ui.renderPlan(one),new RegExp(koFixtures.identity_plan_displays_server_pinned_centroid_or.pattern_7));
});

test('identity counts use pinned plan grouping instead of nonexistent task same_identity field',()=>{
  const f=advancedVideoFixture(),run=data('runs.identity_video').run,plan=data('plans.identity_video').plan,task=data('tasks.identity_video').task;Object.assign(f,{run,plan,task,input:{...f.input,input_id:run.input_ids[0]},timeline:null});const count=f.run.result.data.items.find(i=>i.kind==='count');assert.equal(task.aggregate.same_identity,undefined);assert.equal(count.track_refs.length,10);assert.equal(count.value,5);assert.equal(ui.sameIdentityCount(f,count),true);assert.match(ui.renderResult(f),new RegExp(koFixtures.identity_counts_use_pinned_plan_grouping_instead.pattern));
  count.scope='unique_tracks';count.value=1;plan.nodes.find(n=>n.block==='aggregate.count').params.scope='unique_tracks';task.aggregate.scope='unique_tracks';assert.match(ui.renderResult(f),new RegExp(koFixtures.identity_counts_use_pinned_plan_grouping_instead.pattern_2));assert.doesNotMatch(ui.renderResult(f),new RegExp(koFixtures.identity_counts_use_pinned_plan_grouping_instead.pattern_3));
  plan.nodes.find(n=>n.block==='aggregate.count').params.same_identity=false;task.aggregate.same_identity=true;assert.equal(ui.sameIdentityCount(f,count),false);assert.match(ui.renderResult(f),new RegExp(koFixtures.identity_counts_use_pinned_plan_grouping_instead.pattern_3));
});


test('safe evidence export is explicit, run bound and limited without anonymous guarantee',()=>{
  const run=data('runs.plate_find_098').run,evidence=data('runs.plate_evidence').evidence,h=harness({run,evidence,can_write:false});
  assert.match(h.html(),new RegExp(koFixtures.safe_evidence_export_is_explicit_run_bound.pattern));assert.match(h.html(),new RegExp(koFixtures.safe_evidence_export_is_explicit_run_bound.pattern_2));assert.deepEqual(h.calls,[]);
  h.controller.action('export-evidence',evidence[0].evidence_id);assert.deepEqual(h.calls,[['exportEvidence',evidence[0].evidence_id]]);
  h.controller.action('export-evidence','foreign');assert.equal(h.calls.length,1);
  h.controller.accept(ready({run,evidence,evidence_export:{state:'checking'}}));h.controller.action('export-evidence',evidence[0].evidence_id);assert.equal(h.calls.length,1);
  h.controller.accept(ready({run:{...run,run_id:'other'},evidence}));h.controller.action('export-evidence',evidence[0].evidence_id);assert.equal(h.calls.length,1);
});

test('screen region preview needs a click and consent; coordinates arrive without image or auto start',()=>{
  const f=sessionFixture();f.capabilities.sessions.preview='POST /api/v1/sessions/preview';const h=harness(f);h.controller.setDraft('screenMode','region');
  h.controller.action('screen-region');assert.deepEqual(h.calls,[]);h.controller.setDraft('captureConsent',true);h.controller.action('screen-region');
  assert.deepEqual(h.calls,[['chooseScreenRegion',JSON.stringify({source:{mode:'full',monitor:'all'},consent:{capture:true}})]]);
  h.controller.accept(ready({...f,screen_region:{selection_id:'region-one',server_instance_id:f.server_instance_id,rect:[10,20,300,200]}}));
  assert.equal(h.controller.snapshot().draft.regionX,'10');assert.equal(h.controller.snapshot().draft.regionH,'200');assert.equal(h.controller.snapshot().draft.captureConsent,false);assert.equal(h.calls.length,1);
  h.controller.accept(ready({...f,screen_region:{selection_id:'region-other',server_instance_id:'foreign',rect:[99,99,99,99]}}));assert.equal(h.controller.snapshot().draft.regionX,'10');
});

test('session receipt recovery reads only and distinguishes interrupted from not received',()=>{
  const f=sessionFixture(),pending_session_command={command_id:'session-cmd',kind:'session.start'},h=harness({...f,pending_session_command,session_command_status:{state:'interrupted'}});
  assert.match(h.html(),new RegExp(koFixtures.session_receipt_recovery_reads_only_and_distinguishes.pattern));assert.match(h.html(),new RegExp(koFixtures.session_receipt_recovery_reads_only_and_distinguishes.pattern_2));h.controller.action('session-recover');h.controller.action('session-acknowledge');
  assert.deepEqual(h.calls,[['recoverSessionCommand'],['acknowledgeInterruptedSessionCommand']]);
  h.controller.accept(ready({...f,session_command_status:{state:'not_received'}}));assert.match(h.html(),new RegExp(koFixtures.session_receipt_recovery_reads_only_and_distinguishes.pattern_3));h.controller.action('session-recover');assert.equal(h.calls.length,2);
});


test('focused views preserve one shared draft and expose all analysis functions without dispatch',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),...data('runs.succeeded'),task_confirmed:true,plan_confirmed:true,runs:[data('runs.succeeded').run]});
  h.controller.setDraft('requestText',koFixtures.focused_views_preserve_one_shared_draft_and.set_draft_text);
  const before=h.controller.snapshot();
  for(const role of ['beginner','general','developer','researcher'])for(const view of ['compose','activity','results','models','identity','references']){
    const html=h.controller.render(role,view);assert.ok(html.includes('data-analysis-view="'+view+'"'));assert.ok(html.includes('data-analysis-role="'+role+'"'));
  }
  assert.deepEqual(h.controller.snapshot(),before);assert.deepEqual(h.calls,[]);
  assert.match(h.controller.render('general','results'),new RegExp(koFixtures.focused_views_preserve_one_shared_draft_and.pattern));
  assert.match(h.controller.render('general','activity'),new RegExp(koFixtures.focused_views_preserve_one_shared_draft_and.pattern_2));
  assert.doesNotMatch(h.controller.render('general','compose'),new RegExp(koFixtures.focused_views_preserve_one_shared_draft_and.pattern));
});

test('compose marks current mandatory stage and defers inaccessible later stages',()=>{
  const h=harness({input:null});const html=h.controller.render('beginner');
  assert.match(html,/data-photo-section="input"/);assert.match(html,new RegExp(koFixtures.compose_marks_current_mandatory_stage_and_defers.pattern));assert.match(html,new RegExp(koFixtures.compose_marks_current_mandatory_stage_and_defers.pattern_2));
  assert.match(html,/data-value="request"[^>]*disabled/);assert.doesNotMatch(html,/id="photo-confirm-task"/);
  assert.deepEqual(h.calls,[]);
});

test('completed compose stages fold while the current review retains controls',()=>{
  const h=harness({...data('tasks.create')});const html=h.controller.render('beginner','compose');
  assert.match(html,/<details id="photo-confirm"[^>]* open>/);
  assert.doesNotMatch(html,/<details id="photo-input"[^>]* open>/);
  assert.doesNotMatch(html,/<details id="photo-request"[^>]* open>/);
  assert.match(html,/data-photo-section="interpretation"/);
  assert.match(html,/id="photo-confirm-task"/);
});

test('moving to an earlier stage does not discard approval or issue any native operation',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true});
  h.controller.setDraft('confirmed',true);const before=h.controller.snapshot();
  assert.equal(h.controller.revealSection('request'),true);
  const html=h.controller.render('developer','compose');assert.match(html,/<details id="photo-request"[^>]* open>/);
  assert.deepEqual(h.controller.snapshot(),before);assert.deepEqual(h.calls,[]);assert.equal(h.controller.revealSection('unknown'),false);
});

test('explicit stage focus takes precedence over the previously focused card during redraw',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true});
  const previous=global.document,focused=[];
  const container={contains:()=>true,addEventListener:()=>{},querySelectorAll:()=>[]};
  const card=id=>({id,focus:()=>focused.push(id),scrollIntoView:()=>{}}),old=card('photo-plan'),target=card('photo-request');
  global.document={activeElement:old,getElementById:id=>id==='photo-tasks-view'?container:id==='photo-request'?target:id==='photo-plan'?old:null};
  try{h.controller.revealSection('request');h.controller.render('general','compose');h.controller.afterRender();assert.deepEqual(focused,['photo-request']);assert.deepEqual(h.calls,[]);}
  finally{global.document=previous;}
});

test('unsupported plans still provide an explicit new-analysis reset control',()=>{
  const h=harness({...data('tasks.create'),task_confirmed:true,plan:null,readiness:{state:'unsupported'}});
  const html=h.controller.render('general','compose');assert.match(html,/data-photo-action="reset"/);assert.deepEqual(h.calls,[]);
});

test('results keep completed zero, quality and evidence separate from active block status',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),...data('runs.succeeded')});
  const result=h.controller.render('researcher','results');assert.match(result,/data-photo-section="results"/);assert.match(result,/pt-count/);assert.match(result,new RegExp(koFixtures.results_keep_completed_zero_quality_and_evidence.pattern));
  assert.doesNotMatch(result,/id="photo-active-blocks"/);
  const activity=h.controller.render('researcher','activity');assert.match(activity,/id="photo-active-blocks"/);assert.doesNotMatch(activity,/id="photo-result"/);
});

test('live source choice is a local selection without capture consent or automatic requests',()=>{
  const caps=data('capabilities.stage5'),h=harness({capabilities:caps,input:null});
  h.controller.action('input-mode','live');assert.equal(h.controller.snapshot().draft.inputMode,'live');assert.equal(h.controller.snapshot().draft.captureConsent,false);
  assert.match(h.controller.render('general','compose'),new RegExp(koFixtures.live_source_choice_is_a_local_selection.pattern));assert.deepEqual(h.calls,[]);
});

test('camera source_invalid surfaces actual server devices without fabricated retries',()=>{
  const caps=data('capabilities.stage5'),h=harness({capabilities:caps,session_error:{code:'source_invalid',message:koFixtures.camera_source_invalid_surfaces_actual_server_devices.message,details:{cameras:[{device:0,path:'/dev/video0',name:koFixtures.camera_source_invalid_surfaces_actual_server_devices.name}]}},session_sources:{camera:{available:true,devices:[{device:0,path:'/dev/video0',name:koFixtures.camera_source_invalid_surfaces_actual_server_devices.name}]}}});
  h.controller.setDraft('sessionKind','camera');h.controller.setDraft('inputMode','live');
  const html=h.controller.render('general','compose');assert.match(html,new RegExp(koFixtures.camera_source_invalid_surfaces_actual_server_devices.pattern));assert.match(html,new RegExp(koFixtures.camera_source_invalid_surfaces_actual_server_devices.pattern_2));assert.deepEqual(h.calls,[]);
});

test('all four roles reach common execution and approval controls',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true});
  for(const role of ['beginner','general','developer','researcher']){
    const html=h.controller.render(role,'compose');assert.match(html,/data-photo-section="plan"/);assert.match(html,/data-photo-section="run"/);assert.match(html,new RegExp(koFixtures.all_four_roles_reach_common_execution_and.pattern));
  }
  assert.deepEqual(h.calls,[]);
});

test('completed bound run shows its answer and evidence before all preparation stages and history',()=>{
  const input=data('inputs.register_path').input,task=data('tasks.create').task,plan=data('plans.ready').plan,run=data('runs.succeeded').run;
  const evidence={evidence_id:run.result.evidence_ids[0],run_id:run.run_id,input_id:input.input_id,kind:'overlay'};
  const h=harness({input,task,plan,run,evidence:[evidence],images:{[evidence.evidence_id]:'data:image/jpeg;base64,AA=='},runs:Array.from({length:30},(_,i)=>({...run,run_id:'history-'+i}))});
  assert.equal(h.controller.currentStage(),'execute');assert.equal(h.controller.assistantSnapshot().current_stage,'execute');
  const compose=h.controller.render('general','compose');assert.ok(compose.indexOf('data-answer-summary')<compose.indexOf('pt-step-nav'));assert.match(compose,/pt-primary-evidence/);
  assert.doesNotMatch(compose,/<details id="photo-confirm"[^>]* open>/);assert.doesNotMatch(compose,/<details id="photo-execute"[^>]* open>/);
  const results=h.controller.render('general','results');assert.ok(results.indexOf('data-answer-summary')<results.indexOf('id="photo-history"'));assert.ok(results.indexOf('pt-primary-evidence')<results.indexOf('id="photo-history"'));
  assert.doesNotMatch(results,/<details id="photo-history"[^>]* open>/);
  h.controller.action('start-run');assert.deepEqual(h.calls,[]); // History navigation is not execution consent.
});

test('restored completion requires exact task plan revision input and server, while local edits return to request',()=>{
  const bound={input:data('inputs.register_path').input,task:data('tasks.create').task,plan:data('plans.ready').plan,run:data('runs.succeeded').run};
  const h=harness(bound);assert.equal(h.controller.currentStage(),'execute');h.controller.setDraft('requestText',koFixtures.restored_completion_requires_exact_task_plan_revision.set_draft_text);assert.equal(h.controller.currentStage(),'request');assert.deepEqual(h.calls,[]);
  for(const mutation of [{task_id:'wrong'},{plan_id:'wrong'},{plan_revision:100},{input_ids:['other']},{server_instance_id:'other'}]){
    const other=harness({...bound,server_instance_id:bound.run.server_instance_id,run:{...bound.run,...mutation}});assert.equal(other.controller.currentStage(),'confirm');assert.doesNotMatch(other.controller.render('general','compose'),/id="photo-answer"/);assert.deepEqual(other.calls,[]);
  }
});

test('history uses optional validated label sidecar and timestamp metadata with safe older-server fallback',()=>{
  const run=data('runs.succeeded').run,h=harness({runs:[{...run,created_at:'2026-10-11T07:20:00Z'}],run_labels:{[run.run_id]:{request:koFixtures.history_uses_optional_validated_label_sidecar_and.request,private:false,inputs:[{input_id:run.input_ids[0],name:koFixtures.history_uses_optional_validated_label_sidecar_and.name,kind:'image'}]}}});
  let html=h.controller.render('general','results');assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern));assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_2));assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_3));assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_4));
  h.controller.action('select-run',run.run_id);assert.deepEqual(h.calls,[['selectRun',run.run_id]]);
  html=ui.renderHistory({runs:[{run_id:'older',state:'succeeded',result:{summary:koFixtures.history_uses_optional_validated_label_sidecar_and.summary}}]});assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_5));assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_6));assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_7));
  html=ui.renderHistory({runs:[run],run_labels:{[run.run_id]:{request:'<script>x</script>',private:false,inputs:[{input_id:'wrong',name:'MISBOUND'}]}}});assert.doesNotMatch(html,/<script>|MISBOUND/);assert.match(html,/&lt;script&gt;/);
  html=ui.renderHistory({runs:[run],task:{task_id:run.task_id,request:'DO NOT REVEAL'},run_labels:{[run.run_id]:{request:'DO NOT REVEAL',private:true,inputs:[]}}});assert.doesNotMatch(html,/DO NOT REVEAL/);assert.match(html,new RegExp(koFixtures.history_uses_optional_validated_label_sidecar_and.pattern_8));
});

test('positive counts omit the zero helper and a real zero retains it',()=>{
  const positive=data('runs.succeeded').run;positive.result.data.items.find(i=>i.kind==='count').value=11;
  assert.doesNotMatch(ui.renderResult({run:positive}),new RegExp(koFixtures.positive_counts_omit_the_zero_helper_and.pattern));
  assert.match(ui.renderResult({run:data('runs.succeeded_zero').run}),new RegExp(koFixtures.positive_counts_omit_the_zero_helper_and.pattern));
});

test('primary evidence cannot cross run input result binding or unsafe browser URLs',()=>{
  const run=data('runs.succeeded').run,e={evidence_id:run.result.evidence_ids[0],run_id:run.run_id,input_id:run.input_ids[0],kind:'overlay'};
  const state={run,evidence:[e],images:{[e.evidence_id]:'data:image/png;base64,AA=='}};assert.match(ui.renderAnswer(state,'general'),/<img /);
  for(const wrong of [{run_id:'other'},{input_id:'other'},{evidence_id:'other'}])assert.doesNotMatch(ui.renderAnswer({...state,evidence:[{...e,...wrong}]},'general'),/<img /);
  assert.doesNotMatch(ui.renderAnswer({...state,images:{[e.evidence_id]:'https://example.invalid/remote.jpg'}},'general'),/<img /);
});

test('session buffer attributes reject malformed server values and cannot dispatch a clip',()=>{
  for(const bad of ['15" autofocus onfocus="alert(1)',Infinity,NaN,-1,0,601,null]){
    const f=sessionFixture(),h=harness({...f,session:{...data('sessions.start_camera').session,buffer_s:bad}});
    const html=h.controller.render('general','activity');assert.doesNotMatch(html,/autofocus|onfocus=/);assert.match(html,/id="photo-session-clip"[^>]*max=""/);
    h.controller.action('session-clip');assert.deepEqual(h.calls,[]);
  }
});

test('ordinary result explanations fold reason codes and native coordinates without altering outcome',()=>{
  const run=data('runs.plate_count_098').run,html=ui.renderResult({run},0,{role:'general'});
  assert.match(html,new RegExp(koFixtures.ordinary_result_explanations_fold_reason_codes_and.pattern));assert.match(html,new RegExp(koFixtures.ordinary_result_explanations_fold_reason_codes_and.pattern_2));assert.match(html,new RegExp(koFixtures.ordinary_result_explanations_fold_reason_codes_and.pattern_3));assert.match(html,new RegExp(koFixtures.ordinary_result_explanations_fold_reason_codes_and.pattern_4));
  assert.doesNotMatch(html,/<code>plate_not_found<\/code>/);assert.match(html,/plate_not_found/);
});

test('inexpressible and incomplete replies show limits without treating the user as ambiguous',()=>{
  for(const [code,title]of [['inexpressible_request',koFixtures.inexpressible_and_incomplete_replies_show_limits_without.text],['interpretation_incomplete',koFixtures.inexpressible_and_incomplete_replies_show_limits_without.text_2],['ambiguous_request',koFixtures.inexpressible_and_incomplete_replies_show_limits_without.text_3]]){
    const h=harness({clarification:{question:koFixtures.inexpressible_and_incomplete_replies_show_limits_without.question,options:[koFixtures.inexpressible_and_incomplete_replies_show_limits_without.options_text]},request_text:koFixtures.inexpressible_and_incomplete_replies_show_limits_without.request_text,readiness:{state:'needs_clarification',reasons:[{code}]}});
    assert.ok(h.html().includes(title));assert.ok(h.controller.render('beginner','compose').includes(title));
    h.controller.action('clarification-choice',koFixtures.inexpressible_and_incomplete_replies_show_limits_without.action_text);assert.deepEqual(h.calls,[]);h.controller.action('clarification-submit');
    assert.deepEqual(h.calls,[['submitClarificationWithProfile',koFixtures.inexpressible_and_incomplete_replies_show_limits_without.text_4,koFixtures.inexpressible_and_incomplete_replies_show_limits_without.text_5,'auto']]);
  }
});

test('missing reply transport cannot silently concatenate or send a new request',()=>{
  const h=harness({clarification:{question:koFixtures.missing_reply_transport_cannot_silently_concatenate_or.question},request_text:koFixtures.missing_reply_transport_cannot_silently_concatenate_or.request_text});delete h.bridge.submitClarificationWithProfile;
  h.controller.setDraft('clarificationReply',koFixtures.missing_reply_transport_cannot_silently_concatenate_or.set_draft_text);h.controller.action('clarification-submit');assert.deepEqual(h.calls,[]);assert.match(h.html(),new RegExp(koFixtures.missing_reply_transport_cannot_silently_concatenate_or.pattern));
});

test('live frame scope is advertised and submitted explicitly while videos cannot use it',()=>{
  const base=advancedVideoFixture(),h=harness({...base,input:{...base.input,kind:'camera'},task:null,plan:null,run:null});
  h.controller.action('video-scope','frame');assert.match(h.html(),new RegExp(koFixtures.live_frame_scope_is_advertised_and_submitted.pattern));h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'video',target:'person',action:'count',scope:'frame'});
  const stored=harness({...base,task:null,plan:null,run:null});stored.controller.action('video-scope','frame');assert.equal(stored.controller.snapshot().draft.videoScope,'unique_tracks');
  const unavailable=harness({...base,input:{...base.input,kind:'screen'},capabilities:{...base.capabilities,actions:{count:{scopes:['unique_tracks']}}},task:null,plan:null,run:null});unavailable.controller.action('video-scope','frame');assert.equal(unavailable.controller.snapshot().draft.videoScope,'unique_tracks');
});

function currentFrameFixture(){
  const inputId='in_live',ref={input_id:inputId,frame_index:47,pts_s:2.5,width:640,height:480,captured_at:'2026-10-12T01:02:03Z'},obj=object_id=>({input_id:inputId,frame_index:47,object_id});
  const detection=(id,label,role,parent)=>({kind:'detection',object_ref:obj(id),frame_ref:{...ref},role_id:role,label,bbox:[10,20,100,120],score:.8,...(parent?{parent_ref:obj(parent)}:{})});
  const items=[detection('sign_1','sign','sign'),detection('text_1','text','text','sign_1'),{kind:'text',object_ref:obj('text_1'),status:'read',text:'EXIT',score:.9},detection('text_2','text','text'),{kind:'text',object_ref:obj('text_2'),status:'unreadable',reason_code:'ocr_low_confidence',score:.1},detection('vehicle_1','vehicle','car'),{kind:'attribute',object_ref:obj('vehicle_1'),condition_id:'blue',attribute:'color',truth:'unknown',reason_code:'attribute_low_confidence'}, {kind:'predicate',object_ref:obj('vehicle_1'),value:'unknown',condition_results:[{condition_id:'blue',value:'unknown'}]}];
  const evidence={evidence_id:'frame1',run_id:'run_live',input_id:inputId,frame_index:47,kind:'overlay',frame_size:{width:640,height:480}};
  return {input:{input_id:inputId,kind:'camera'},task:{task_id:'task_live',output:{role_id:'text'},conditions:[{condition_id:'blue',role_id:'car',kind:'attribute',attribute:'color',operator:'equals',value:'blue'}]},plan:{nodes:[{node_id:'src',block:'source.session_frame'},{node_id:'txt',block:'detect.text',params:{role_id:'text'}}]},run:{run_id:'run_live',state:'succeeded',input_ids:[inputId],quality:{confirmed:false,scope:koFixtures.shared.scope},result:{complete:true,summary:koFixtures.shared.summary,evidence_ids:['frame1'],data:{items}}},evidence:[evidence],images:{frame1:'data:image/jpeg;base64,YWJj'}};
}

test('nonzero live snapshot frames show evidence actual capture time and text objects',()=>{
  const state=currentFrameFixture(),answer=ui.renderAnswer(state,'beginner'),html=ui.renderResult(state);
  assert.equal(ui.videoRun(state),false);assert.match(answer,/<img /);assert.match(answer,/47/);assert.match(answer,/2026-10-12T01:02:03Z/);assert.match(answer,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern));
  assert.match(html,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_2));assert.match(html,/EXIT/);assert.match(html,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_3));assert.match(html,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_4));assert.doesNotMatch(html,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_5));assert.match(html,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_6));assert.match(html,new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_7));
  assert.match(ui.renderPlan(state.plan,{state:'ready'}),new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_8));assert.match(ui.renderPlan(state.plan,{state:'ready'}),new RegExp(koFixtures.nonzero_live_snapshot_frames_show_evidence_actual.pattern_9));
});

test('a live current-scene result says it is one scene analysed once, reads in local time, and offers a guarded re-run',()=>{
  const t=(key,values)=>globalThis.EfantasLocale.t(key,values),base=currentFrameFixture();
  base.plan={...base.plan,plan_id:'plan_live',plan_revision:1,readiness:{state:'ready'},inputs:[{input_id:'in_live',kind:'camera'}],nodes:base.plan.nodes.map(n=>n.block==='source.session_frame'?{...n,params:{input_id:'in_live',session_id:'sess_live'}}:n)};
  base.run={...base.run,plan_id:'plan_live',plan_revision:1};
  assert.deepEqual(ui.runMode(base),{kind:'frame'});
  const answer=ui.renderAnswer(base,'beginner');
  assert.ok(answer.includes('<span class="pt-badge pt-run-mode">'+t('analysis.mode.frame')+'</span>'),'the answer heading names the run mode');
  assert.match(answer,/<time datetime="2026-10-12T01:02:03Z">[^<]+<\/time>/);assert.doesNotMatch(answer,/>2026-10-12T01:02:03Z</,'the raw server time is not the visible text');
  assert.ok(answer.includes(t('analysis.frame.note')));
  assert.equal(ui.runMode({...base,plan:{...base.plan,plan_revision:2}}),null,'another plan revision never labels this run');
  assert.equal(ui.runMode({...base,plan:{...base.plan,plan_id:'other'}}),null);
  const watch={...base,plan:{...base.plan,nodes:[{node_id:'src',block:'source.session',params:{duration_s:30}}]}};
  assert.deepEqual(ui.runMode(watch),{kind:'watch',seconds:30});
  assert.ok(ui.renderAnswer(watch,'beginner').includes(t('analysis.mode.watched',{seconds:30})));
  assert.ok(ui.renderAnswer({...watch,run:{...watch.run,state:'running'}},'beginner').includes(t('analysis.mode.watching')));
  const approved={...base,task_confirmed:true,plan_confirmed:true,session:{session_id:'sess_live',input_id:'in_live',state:'active'}},starts=h=>h.calls.filter(c=>c[0]==='startRun').length;
  let h=harness(approved),html=h.controller.render('general','results');
  const rerun=html.match(/<div class="pt-rerun"><button type="button" data-photo-action="start-run"([^>]*)>([^<]+)<\/button>/);
  assert.ok(rerun,'a finished current-scene result offers a re-run');assert.equal(rerun[2],t('analysis.rerun.button'));assert.doesNotMatch(rerun[1],/disabled/);
  assert.ok(html.includes(t('analysis.rerun.note')));
  h.controller.action('start-run');assert.equal(starts(h),1,'the same approved plan starts once more');
  // The capture comes first: even when stopping it also dropped the plan approval, the reason given is the capture. The reason
  // names what helps: a stalled capture is still on; another selected capture needs the plan's own (still on) one selected again.
  const listed=[{session_id:'sess_live',input_id:'in_live',state:'active'},{session_id:'sess_other',input_id:'in_other',state:'active'}],other={...approved.session,session_id:'sess_other',input_id:'in_other'};
  for(const [session,extra,reason] of [[{...approved.session,state:'stopped'},{},'capture_off'],[{...approved.session,state:'stopped'},{plan_confirmed:false},'capture_off'],[{...approved.session,state:'failed'},{},'capture_off'],
    [{...approved.session,state:'stalled'},{},'capture_stalled'],[{...approved.session,state:'stalled'},{plan_confirmed:false},'capture_stalled'],
    [other,{sessions:listed},'capture_other'],[{...other,state:'stopped'},{sessions:listed},'capture_other'],[other,{},'capture_off'],[other,{sessions:[{...listed[0],state:'stopped'},listed[1]]},'capture_off'],[null,{},'capture_off']]){
    h=harness({...approved,...extra,session});html=h.controller.render('general','results');
    assert.ok(html.includes('<div class="pt-rerun"><button type="button" data-photo-action="start-run" aria-disabled="true" data-blocked-message="'+t('analysis.rerun.'+reason)+'"'),JSON.stringify([session,extra,reason]));
    h.controller.action('start-run');assert.equal(starts(h),0,'the capture this plan reads gives no new scene now: nothing is sent');
  }
  // Unapplied plan edits block the re-run as they block the start button, so its look and its click agree.
  const editable={...approved,capabilities:editCapabilities(),plan:{...approved.plan,nodes:[approved.plan.nodes[0],{node_id:'det',block:'detect',params:{role_id:'car',classes:['car'],score_min:.4}}]}};
  h=harness(editable);planAction(h,'plan-edit-choice',{name:'detector',value:'open'});
  assert.ok(Object.keys(h.controller.snapshot().planOverrides).length,'an unapplied plan edit');
  html=h.controller.render('general','results');
  assert.ok(html.includes('<div class="pt-rerun"><button type="button" data-photo-action="start-run" aria-disabled="true" data-blocked-message="'+t('analysis.guard.plan_edits')+'"'),'the re-run shows the plan-edit reason');
  h.controller.action('start-run');assert.equal(starts(h),0,'and its click sends nothing');
  assert.doesNotMatch(harness({...approved,run:{...approved.run,state:'running'}}).controller.render('general','results'),/pt-rerun/,'no re-run while it runs');
  assert.doesNotMatch(harness({...approved,plan:{...approved.plan,nodes:[{node_id:'src',block:'source.image'}]}}).controller.render('general','results'),/pt-rerun|pt-run-mode/,'a photo result has neither');
});

test('parentless ambiguous text retains its own reading and is never assigned another parent',()=>{
  const state=currentFrameFixture(),items=state.run.result.data.items,text=items.find(item=>item.kind==='detection'&&item.object_ref.object_id==='text_2');state.task.roles=[{role_id:'sign',concept:'sign'},{role_id:'text',concept:'text',parent_role_id:'sign'}];
  const h=ui.renderResult(state);assert.match(h,new RegExp(koFixtures.parentless_ambiguous_text_retains_its_own_reading.pattern));assert.match(h,new RegExp(koFixtures.parentless_ambiguous_text_retains_its_own_reading.pattern_2));assert.match(ui.renderResult({...state,run:{...state.run,result:{...state.run.result,data:{items:items.filter(item=>item.kind!=='predicate'&&item.kind!=='attribute')}}}}),new RegExp(koFixtures.parentless_ambiguous_text_retains_its_own_reading.pattern_3));
});

test('unexpressed requests stay near the answer and survive immutable task polls',()=>{
  const state=currentFrameFixture(),h=harness({...state,interpretation:{unexpressed:[koFixtures.unexpressed_requests_stay_near_the_answer_and.unexpressed_text],warnings:[]},task_confirmed:true});
  assert.match(h.controller.render('beginner','results'),new RegExp(koFixtures.unexpressed_requests_stay_near_the_answer_and.pattern));assert.match(h.html(),new RegExp(koFixtures.unexpressed_requests_stay_near_the_answer_and.pattern_2));
  h.controller.accept(ready({...state,task_confirmed:true}));assert.deepEqual(h.controller.snapshot().state.interpretation.unexpressed,[koFixtures.unexpressed_requests_stay_near_the_answer_and.text]);assert.match(h.controller.render('general','results'),new RegExp(koFixtures.unexpressed_requests_stay_near_the_answer_and.pattern_3));
});

test('reading forms require capability and use current scene only for live input',()=>{
  const declaration={what:koFixtures.reading_forms_require_capability_and_use_current.what,shapes:['text'],scripts:koFixtures.reading_forms_require_capability_and_use_current.scripts,quality:koFixtures.reading_forms_require_capability_and_use_current.quality};
  for(const kind of ['image','camera','screen']){const h=harness({input:{input_id:'read_input',kind},capabilities:{reading:declaration}});h.controller.action('form-kind','reading');h.controller.action('submit-form');assert.deepEqual(JSON.parse(h.calls[0][1]),{kind:'reading',...(kind==='image'?{}:{scope:'frame'})});assert.match(h.html(),new RegExp(koFixtures.reading_forms_require_capability_and_use_current.pattern));}
  for(const state of [{input:{kind:'video'},capabilities:{reading:declaration}},{input:{kind:'image'},capabilities:{}},{input:{kind:'image'},capabilities:{reading:{}}}]){const h=harness(state);h.controller.action('form-kind','reading');assert.equal(h.controller.snapshot().draft.kind,'people');assert.equal(ui.readingSupported(state),false);}
});


test('collected-reference exclusions follow their declared cause without reviving absent counts',()=>{
  const plan={plan_id:'plan_facts',plan_revision:2},facts={...plan,excluded_references:3};
  const scope={scope:koFixtures.collected_reference_exclusions_follow_their_declared_cause.scope};
  const output=excluded_by=>ui.renderCollectedExclusion(scope,plan,{plan_facts:{...facts,excluded_by}});
  assert.match(output('collect_enabled'),new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern));
  assert.match(output('collect_enabled'),new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_2));
  assert.doesNotMatch(output('collect_enabled'),new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_3));
  assert.match(output('collected_realtime_enabled'),new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_4));
  for(const value of [null,'future_reason',[],{},true,7]){
    const html=output(value);assert.match(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_5));assert.match(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_6));
    assert.doesNotMatch(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_7));
  }
  for(const facts of [null,{}, {...plan,excluded_by:'collect_enabled'}, {...plan,excluded_references:0,excluded_by:'collect_enabled'}, {...plan,excluded_references:3,plan_revision:1,excluded_by:'collect_enabled'}]){
    assert.equal(ui.renderCollectedExclusion(scope,plan,{plan_facts:facts}),'');
  }
  for(const context of [{plan_facts:facts},{},null]){
    const html=ui.renderCollectedExclusion(scope,plan,context);
    assert.match(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_5));assert.match(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern));
    assert.match(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_6));
    assert.doesNotMatch(html,new RegExp(koFixtures.collected_reference_exclusions_follow_their_declared_cause.pattern_8));
  }
});

test('a disabled collection policy does not promise collected references work on photos',()=>{
  const html=ui.renderReadiness({state:'needs_setup',reasons:[{code:'policy_collect_disabled',message:'Collection is disabled'}]},null);
  assert.match(html,new RegExp(koFixtures.a_disabled_collection_policy_does_not_promise.pattern));
  assert.match(html,new RegExp(koFixtures.a_disabled_collection_policy_does_not_promise.pattern_2));
  assert.doesNotMatch(html,new RegExp(koFixtures.a_disabled_collection_policy_does_not_promise.pattern_3));
});


test('plan quality keeps a short accuracy caution visible before its folded details',()=>{
  const quality={confirmed:false,basis:'none',scope:'No measured accuracy for this input'};
  const html=ui.renderReadiness({state:'ready',reasons:[]},quality);
  assert.match(html,new RegExp(koFixtures.plan_quality_keeps_a_short_accuracy_caution.pattern));
  assert.ok(html.indexOf('data-quality-notice')<html.indexOf('data-photo-disclosure="plan-quality"'));
  assert.match(html,new RegExp(koFixtures.plan_quality_keeps_a_short_accuracy_caution.pattern_2));assert.match(html,/No measured accuracy for this input/);
  assert.doesNotMatch(html,/<details[^>]*data-photo-disclosure="plan-quality"[^>]* open/);
});

test('face blur annotations use validated server labels and never claim full anonymization',()=>{
  for(const blur of ['all','partial','none']){
    const html=ui.renderFaceBlur({blur,rule:'app_identity'});
    assert.match(html,new RegExp('data-face-blur="'+blur+'"'));
    assert.match(html,/face-blur-settings/);
    if(blur!=='none')assert.match(html,new RegExp(koFixtures.face_blur_annotations_use_validated_server_labels.pattern));
  }
  for(const value of [null,{}, {blur:'all'}, {blur:'partial',rule:'<script>'}, {blur:'original',rule:'app_general'}]){
    assert.match(ui.renderFaceBlur(value),/data-face-blur="unknown"/);
    assert.doesNotMatch(ui.renderFaceBlur(value),/data-face-blur="all"|<script>/);
  }
});

test('face blur unavailable reasons stay actionable and retain server details without unsafe fallback',()=>{
  for(const [reason,text] of [['models_missing',koFixtures.face_blur_unavailable_reasons_stay_actionable_and.text],['anonymized_copy_missing',koFixtures.face_blur_unavailable_reasons_stay_actionable_and.text_2],['processing_failed',koFixtures.face_blur_unavailable_reasons_stay_actionable_and.text_3],['future_reason',koFixtures.face_blur_unavailable_reasons_stay_actionable_and.text_4]]){
    const html=ui.renderError({code:'face_safe_unavailable',message:koFixtures.face_blur_unavailable_reasons_stay_actionable_and.message,details:{reason,original_returned:false}});
    assert.match(html,new RegExp(text));assert.match(html,/face-blur-settings/);
    assert.match(html,/original_returned/);assert.match(html,new RegExp(koFixtures.face_blur_unavailable_reasons_stay_actionable_and.pattern));
    assert.doesNotMatch(html,/<script>|face_safe=original|data-photo-action="retry-text"/);
  }
});

test('quick answer sends the exact blur-specific quote only after existing external consent',()=>{
  const fixture={input:{input_id:'input_photo',kind:'image'},quick_quote:{server_instance_id:'server_fixture',input_id:'input_photo',text:koFixtures.quick_answer_sends_the_exact_blur_specific.text,available:true,sends_external:true,consent_required:'external_send',quote_id:'a'.repeat(64),provider:'synthetic',what_is_sent:koFixtures.quick_answer_sends_the_exact_blur_specific.what_is_sent,face_blur:{applied:true,note:'quick note <script>unsafe</script>'}}};
  const html=ui.renderQuickAnswer({connection:'ready',supported:true,can_write:true,capabilities:{quick_answer:{}},server_instance_id:'server_fixture',...fixture},{quickText:koFixtures.quick_answer_sends_the_exact_blur_specific.quick_text,quickConsent:false});
  assert.match(html,/quick note &lt;script&gt;/);assert.match(html,new RegExp(koFixtures.quick_answer_sends_the_exact_blur_specific.pattern));assert.match(html,/face-blur-settings/);
  assert.match(html,/quick-start"[^>]*aria-disabled="true"/);assert.doesNotMatch(html,/<script>/);
});

test('user and external improvement options expose their actual notes without calling crops original',()=>{
  const fixture=cleanImprovementFixture();
  fixture.improvement_options.options.find(o=>o.option_id==='vlm_verify').face_blur={applied:true,note:'outbound note <b>plain</b>'};
  fixture.improvement_options.options.find(o=>o.option_id==='user_review').face_blur={applied:true,note:'user review headwear may be hidden'};
  const target=fixture.improvement_options.targets[0];fixture.improvement_images={[target.crop_uri]:'data:image/jpeg;base64,YWJj'};
  fixture.improvement_image_blur={[target.crop_uri]:{blur:'all',rule:'app_general'}};
  const h=harness(fixture);improvementAction(h,'improvement-select',{option_id:'user_review'});
  const html=h.html();assert.match(html,/outbound note &lt;b&gt;plain&lt;\/b&gt;/);assert.match(html,/user review headwear may be hidden/);assert.match(html,/data-face-blur="all"/);
  assert.match(html,new RegExp(koFixtures.user_and_external_improvement_options_expose_their.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.user_and_external_improvement_options_expose_their.pattern_2));assert.deepEqual(h.calls,[]);
});

test('face blurring settings action opens only the native settings route and never sends analysis',()=>{
  const previous=globalThis.EfantasPlatform,previousExtensions=globalThis.EfantasTaskExtensions,calls=[];
  globalThis.EfantasPlatform={taskExtensions:{openFaceBlurSettings:()=>calls.push('settings')}};
  globalThis.EfantasTaskExtensions={snapshot:()=>({state:{can_open_face_blur:true,busy:false,identity:{face_blur:{}}}})};
  try {const h=harness();h.controller.action('face-blur-settings');assert.deepEqual(calls,['settings']);assert.deepEqual(h.calls,[]);} finally {globalThis.EfantasPlatform=previous;globalThis.EfantasTaskExtensions=previousExtensions;}
});
