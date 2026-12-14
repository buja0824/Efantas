'use strict';
const koFixtures = require('./fixtures/ko/photo_action_feedback.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const responses=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const ready=(extra={})=>({connection:'ready',supported:true,can_write:true,busy:false,input:data('inputs.register_path').input,...extra});
function harness(extra={}){
  const calls=[],notices=[],bridge={};
  for(const method of ['chooseImage','chooseInput','submitText','submitForm','confirmTask','confirmPlan','startRun','startSession','quoteQuickAnswer','startQuickAnswer','resetDraft'])bridge[method]=(...args)=>calls.push([method,...args]);
  const previous=global.EfantasActionNotice;global.EfantasActionNotice={show:value=>notices.push(value)};
  const controller=ui.create(bridge);controller.accept(ready(extra));
  return {controller,calls,notices,restore(){global.EfantasActionNotice=previous;controller.destroy();}};
}
const buttonTag=(html,name)=>html.match(new RegExp('<button\\b[^>]*data-photo-action="'+name+'"[^>]*>'))?.[0]||'';

test('missing input names the previous stage in every role and stays focusable',()=>{
  const h=harness({input:null});
  try{
    for(const role of ['beginner','general','developer','researcher']){
      const html=h.controller.render(role,'compose'),nav=html.match(/<button\b[^>]*data-photo-action="compose-step"[^>]*data-value="request"[^>]*>/)?.[0];
      assert.match(nav,/aria-disabled="true"/);assert.match(nav,new RegExp(koFixtures.missing_input_names_the_previous_stage_in.pattern));assert.match(nav,/data-blocked-selector="#photo-input"/);assert.doesNotMatch(nav,/\sdisabled(?:\s|>)/);
    }
    h.controller.action('compose-step','request');h.controller.action('submit-text');h.controller.action('start-run');
    assert.equal(h.notices.length,3);assert.ok(h.notices.every(n=>n.message.includes(koFixtures.missing_input_names_the_previous_stage_in.includes_text)));assert.deepEqual(h.calls,[]);
  }finally{h.restore();}
});

test('empty request shows a direct input action and never invokes interpretation',()=>{
  const h=harness();
  try{
    const tag=buttonTag(h.controller.render('general','compose'),'submit-text');assert.match(tag,/aria-disabled="true"/);assert.match(tag,/data-blocked-selector="#photo-request-text"/);
    h.controller.action('submit-text');assert.match(h.notices[0].message,new RegExp(koFixtures.empty_request_shows_a_direct_input_action.pattern));assert.equal(typeof h.notices[0].onAction,'function');assert.deepEqual(h.calls,[]);
    h.controller.setDraft('requestText',koFixtures.empty_request_shows_a_direct_input_action.set_draft_text);h.controller.action('submit-text');assert.deepEqual(h.calls,[['submitText',koFixtures.empty_request_shows_a_direct_input_action.text]]);
  }finally{h.restore();}
});
test('missing input in the results screen offers a return to input selection without a command',()=>{
  const h=harness({input:null,capabilities:{quick_answer:true}});
  try{
    h.controller.setDraft('quickText',koFixtures.missing_input_in_the_results_screen_offers.set_draft_text);
    const tag=buttonTag(h.controller.render('general','results'),'quick-quote');
    assert.match(tag,/data-blocked-selector="#photo-input"/);
    assert.match(tag,/data-blocked-target="#photo-tasks"/);
    h.controller.action('quick-quote');assert.deepEqual(h.calls,[]);
    assert.match(h.notices.at(-1).message,new RegExp(koFixtures.missing_input_in_the_results_screen_offers.pattern));
  }finally{h.restore();}
});

test('transport failures explain connection permission or work in progress without posting',()=>{
  const scenarios=[
    [{connection:'unavailable'},new RegExp(koFixtures.transport_failures_explain_connection_permission_or_work.pattern),'#connections'],
    [{connection:'checking'},new RegExp(koFixtures.transport_failures_explain_connection_permission_or_work.pattern_2),'#connections'],
    [{supported:false},new RegExp(koFixtures.transport_failures_explain_connection_permission_or_work.pattern_3),'#connections'],
    [{can_write:false},new RegExp(koFixtures.transport_failures_explain_connection_permission_or_work.pattern_4),'#connections'],
    [{can_write:false,mutation_blocker:koFixtures.transport_failures_explain_connection_permission_or_work.mutation_blocker},new RegExp(koFixtures.transport_failures_explain_connection_permission_or_work.pattern_5),'#connections'],
    [{busy:true},new RegExp(koFixtures.transport_failures_explain_connection_permission_or_work.pattern_6),null],
  ];
  for(const [patch,message,target]of scenarios){
    const h=harness(patch);try{
      h.controller.action('choose-image');assert.match(h.notices[0].message,message);assert.deepEqual(h.calls,[]);
      const tag=buttonTag(h.controller.render('general','compose'),'choose-image');assert.match(tag,/aria-disabled="true"/);assert.doesNotMatch(tag,/\sdisabled(?:\s|>)/);
      if(target)assert.ok(tag.includes('data-blocked-target="'+target+'"'));
    }finally{h.restore();}
  }
});

test('request review and plan approval name the unfinished step without giving consent',()=>{
  const task=data('tasks.create').task,plan=data('plans.ready').plan;
  const h=harness({task,plan,task_confirmed:false,plan_confirmed:false});
  try{
    const before=h.controller.snapshot();h.controller.action('confirm-task');assert.match(h.notices.at(-1).message,new RegExp(koFixtures.request_review_and_plan_approval_name_the.pattern));assert.equal(h.controller.snapshot().draft.confirmed,false);
    h.controller.action('start-run');assert.match(h.notices.at(-1).message,new RegExp(koFixtures.request_review_and_plan_approval_name_the.pattern_2));assert.deepEqual(h.calls,[]);
    h.controller.accept(ready({task,plan,task_confirmed:true,plan_confirmed:false}));h.controller.action('start-run');assert.match(h.notices.at(-1).message,new RegExp(koFixtures.request_review_and_plan_approval_name_the.pattern_3));assert.deepEqual(h.calls,[]);
    assert.deepEqual(before.state.task,h.controller.snapshot().state.task);
    h.controller.action('confirm-plan',ui.planScope(h.controller.snapshot().state));assert.deepEqual(h.calls,[['confirmPlan']]);
    h.controller.accept(ready({task,plan,task_confirmed:true,plan_confirmed:true}));h.controller.action('start-run');assert.deepEqual(h.calls,[['confirmPlan'],['startRun']]);
  }finally{h.restore();}
});

test('model setup links to preparation while unsupported requests return to request review',()=>{
  for(const [state,target,selector]of [['needs_setup','#preparation',null],['unsupported',null,'#photo-request'],['needs_clarification',null,'#photo-request']]){
    const h=harness({...data('tasks.create'),task_confirmed:true,plan:{...data('plans.ready').plan,readiness:{state,reasons:[{message:koFixtures.model_setup_links_to_preparation_while_unsupported.message}]}},plan_confirmed:false});
    try{
      const tag=buttonTag(h.controller.render('general','compose'),'start-run');assert.match(tag,new RegExp(koFixtures.model_setup_links_to_preparation_while_unsupported.pattern));if(target)assert.ok(tag.includes('data-blocked-target="'+target+'"'));if(selector)assert.ok(tag.includes('data-blocked-selector="'+selector+'"'));
      h.controller.action('start-run');assert.deepEqual(h.calls,[]);assert.equal(h.notices.length,1);
    }finally{h.restore();}
  }
});

test('pending command and active run offer state review without replay or auto-cancellation',()=>{
  for(const [patch,message]of [[{pending_command:{command_id:'old'}},new RegExp(koFixtures.pending_command_and_active_run_offer_state.pattern)],[{pending_session_command:{command_id:'capture'}},new RegExp(koFixtures.pending_command_and_active_run_offer_state.pattern)],[{run:{state:'running'}},new RegExp(koFixtures.pending_command_and_active_run_offer_state.pattern_2)],[{run:{state:'cancelling'}},new RegExp(koFixtures.pending_command_and_active_run_offer_state.pattern_3)]]){
    const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true,...patch});try{
      h.controller.action('start-run');assert.match(h.notices[0].message,message);assert.deepEqual(h.calls,[]);assert.match(buttonTag(h.controller.render('general','compose'),'start-run'),/data-blocked-target="#activity"/);
    }finally{h.restore();}
  }
});

test('camera choice then capture consent are distinct requirements',()=>{
  const state=ready({capabilities:{sessions:{kinds:['camera']}},session_sources:{camera:{available:true,devices:[{device:0,name:'USB camera'}]},limits:{fps:[1,10],buffer_s:[2,60]}}});
  const h=harness(state);try{
    h.controller.setDraft('sessionKind','camera');h.controller.action('session-start');assert.match(h.notices.at(-1).message,new RegExp(koFixtures.camera_choice_then_capture_consent_are_distinct.pattern));assert.deepEqual(h.calls,[]);
    h.controller.setDraft('sessionDevice','0');h.controller.action('session-start');assert.match(h.notices.at(-1).message,new RegExp(koFixtures.camera_choice_then_capture_consent_are_distinct.pattern_2));assert.deepEqual(h.calls,[]);
    h.controller.setDraft('captureConsent',true);h.controller.action('session-start');assert.equal(h.calls[0][0],'startSession');assert.equal(JSON.parse(h.calls[0][1]).consent.capture,true);
  }finally{h.restore();}
});

test('read-only connection permits visiting already available stages and folding content',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),can_write:false});try{
    for(const step of ['input','request','confirm','plan','execute'])h.controller.action('compose-step',step);
    assert.equal(h.notices.length,0);assert.deepEqual(h.calls,[]);
    assert.doesNotMatch(h.controller.render('general','compose'),/<summary[^>]*data-blocked-message/);
  }finally{h.restore();}
});

test('notice action focuses a missing field only after the user selects that action',()=>{
  const h=harness(),previous=global.document,previousNavigation=global.EfantasPaneNavigation,focused=[];
  const parent={tagName:'DETAILS',open:false,parentElement:null},field={parentElement:parent,scrollIntoView(){throw Error('Do not scroll hidden ancestors')},focus(options){assert.deepEqual(options,{preventScroll:true});focused.push('focus')}};
  global.EfantasPaneNavigation={reveal(node,options){assert.equal(node,field);assert.equal(options.block,'center');focused.push('pane-reveal')}};
  global.document={querySelector:selector=>selector==='#photo-request-text'?field:null};
  try{
    h.controller.action('submit-text');assert.deepEqual(focused,[]);assert.equal(parent.open,false);assert.deepEqual(h.calls,[]);
    h.notices[0].onAction();assert.deepEqual(focused,['pane-reveal','focus']);assert.equal(parent.open,true);assert.deepEqual(h.calls,[]);
  }finally{global.document=previous;global.EfantasPaneNavigation=previousNavigation;h.restore();}
});

test('new blocked labels escape server prose and do not introduce executable attributes',()=>{
  const h=harness({can_write:false,mutation_blocker:'<script>x</script> " onfocus="bad'});try{
    const tag=buttonTag(h.controller.render('general','compose'),'choose-image');assert.match(tag,/&lt;script&gt;/);assert.match(tag,/&quot; onfocus=&quot;/);assert.doesNotMatch(tag,/<script|\sonfocus="/);
  }finally{h.restore();}
});

test('typing the first character clears stale empty-field blocking without waiting for a server poll',()=>{
  const previous=global.document,events={},container={contains:()=>true,addEventListener:(name,handler)=>events[name]=handler,querySelectorAll:()=>[]};
  let renders=0;const controller=ui.create({},()=>renders++);controller.accept(ready());
  global.document={getElementById:id=>id==='photo-tasks-view'?container:null,activeElement:null};
  try{
    controller.render('general','compose');controller.afterRender();renders=0;
    events.input({target:{value:koFixtures.typing_the_first_character_clears_stale_empty.value,dataset:{photoField:'requestText'}}});assert.equal(renders,1);assert.doesNotMatch(buttonTag(controller.render('general','compose'),'submit-text'),/aria-disabled/);
    events.input({target:{value:'',dataset:{photoField:'requestText'}}});assert.equal(renders,2);assert.match(buttonTag(controller.render('general','compose'),'submit-text'),/aria-disabled="true"/);
    for(const field of ['serverPath','clarificationReply','plateText']){controller.setDraft(field,'');const before=renders;events.input({target:{value:'7',dataset:{photoField:field}}});assert.equal(renders,before+1);}
  }finally{global.document=previous;controller.destroy();}
});
