'use strict';
const koFixtures = require('./fixtures/ko/photo_preparation_flow.test.json');
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const responses=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const base=(extra={})=>({connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:'server-one',input:data('inputs.register_path').input,...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true,...extra});

function harness(extra={}) {
  const calls=[],listeners=new Map(),originalDocument=globalThis.document,originalLocation=globalThis.location;
  globalThis.location={hash:'#photo-tasks'};
  globalThis.document={addEventListener:(name,handler)=>listeners.set(name,handler),removeEventListener:(name,handler)=>{if(listeners.get(name)===handler)listeners.delete(name);},getElementById:()=>null};
  const bridge={};
  for(const method of ['refresh','refreshCapabilities','confirmTask','confirmPlan','startRun','editPlan','watch','submitText','submitForm','resetDraft','selectRun','chooseInput'])bridge[method]=(...args)=>calls.push([method,...args]);
  const controller=ui.create(bridge);controller.accept(base(extra));
  return {controller,calls,events:listeners,state:()=>controller.snapshot(),open:(payload={route:'preparation',item:'ocr'})=>controller.action('open-preparation',JSON.stringify(payload)),restore(){controller.destroy();globalThis.document=originalDocument;globalThis.location=originalLocation;}};
}

function withHarness(extra,body) {const h=harness(extra);try{return body(h);}finally{h.restore();}}
const targetIDs=targets=>targets.map(target=>[target.route,target.item||null]);

test('preparation links follow stable missing capabilities for every supported model family',()=>{
  for(const [capability,route,item] of [
    ['detect','preparation','detector'],['detect.open','preparation','open_detector'],
    ['detect.within','preparation','plate_detector'],['ocr.text','preparation','ocr'],
    ['detect.text','preparation','ocr'],['attribute.clip','preparation','attribute_matcher'],
    ['attribute.phrase','preparation','attribute_matcher'],['detect.example','preparation','attribute_matcher'],
    ['detect.hf','task-models',null]
  ]){
    const targets=ui.preparationTargets({readiness:{state:'needs_setup',reasons:[{code:'model_weights_missing',required_capability:capability}]}});
    assert.ok(targetIDs(targets).some(([actualRoute,actualItem])=>actualRoute===route&&actualItem===item),capability);
  }
});

test('preparation navigation ignores prototype names from unknown capability fields',()=>{
  for(const required_capability of ['__proto__','constructor','toString'])assert.deepEqual(targetIDs(ui.preparationTargets({readiness:{state:'needs_setup',reasons:[{code:'unknown',required_capability}]}})),[['preparation',null]]);
});

test('a preparation target that arrives after loading is highlighted once',()=>withHarness({},h=>{
  let row=null,focused=0,revealed=0;const previousNavigation=globalThis.EfantasPaneNavigation;
  globalThis.EfantasPaneNavigation={reveal(node,options){assert.equal(node,row);assert.equal(options.block,'center');revealed++;}};
  try{
    globalThis.document.querySelector=()=>row;
    h.open();h.controller.afterPreparationRender('preparation');
    row={classList:{add(){}},setAttribute(){},parentElement:null,scrollIntoView(){throw Error('Do not scroll hidden ancestors')},focus(options){assert.deepEqual(options,{preventScroll:true});focused++;}};
    h.controller.afterPreparationRender('preparation');h.controller.afterPreparationRender('preparation');
    assert.equal(focused,1);assert.equal(revealed,1);assert.deepEqual(h.calls,[]);
  }finally{globalThis.EfantasPaneNavigation=previousNavigation;}
}));

test('a queued preparation highlight cannot jump to a page the user left',()=>withHarness({},h=>{
  const original=globalThis.requestAnimationFrame,queue=[];let focused=0;
  globalThis.requestAnimationFrame=callback=>queue.push(callback);
  globalThis.document.querySelector=()=>({classList:{add(){}},setAttribute(){},parentElement:null,scrollIntoView(){},focus(){focused++;}});
  try{h.open();h.controller.afterPreparationRender('preparation');globalThis.location.hash='#activity';queue.forEach(callback=>callback());assert.equal(focused,0);assert.deepEqual(h.calls,[]);}
  finally{globalThis.requestAnimationFrame=original;}
}));

test('missing node links use its block when capability was not supplied',()=>{
  const targets=ui.preparationTargets({plan:{nodes:[{node_id:'read',block:'ocr.text'}]},readiness:{state:'needs_setup',reasons:[{code:'ocr_model_missing',node_id:'read'}]}});
  assert.ok(targetIDs(targets).some(([route,item])=>route==='preparation'&&item==='ocr'));
});

test('dependency reasons without stable capability keep the general preparation overview',()=>{
  const targets=ui.preparationTargets({readiness:{state:'needs_setup',reasons:[{code:'dependency_missing',message:koFixtures.dependency_reasons_without_stable_capability_keep_the.message}]}});
  assert.deepEqual(targetIDs(targets),[['preparation',null]]);
});

test('localized or malicious display text cannot select an unrelated model operation',()=>{
  for(const message of [koFixtures.localized_or_malicious_display_text_cannot_select.text,'Missing OCR and face model','<img src=x onerror=alert(1)> detector download']){
    const targets=ui.preparationTargets({readiness:{state:'needs_setup',reasons:[{code:'unknown',message,required_capability:'future.unsupported'}]}});
    assert.deepEqual(targetIDs(targets),[['preparation',null]]);
  }
});

test('duplicate missing blocks create one preparation destination and ready plans need none',()=>{
  const reasons=[{code:'ocr_model_missing',required_capability:'ocr.text'},{code:'dependency_missing',required_capability:'detect.text'}];
  assert.deepEqual(targetIDs(ui.preparationTargets({readiness:{state:'needs_setup',reasons}})),[['preparation','ocr']]);
  assert.deepEqual(ui.preparationTargets({readiness:{state:'ready',reasons:[]}}),[]);
});

test('navigation to preparation and back preserves selected input, request, plan, results and consents',()=>{
  const run=data('runs.succeeded').run;
  withHarness({run,runs:[run],request_text:koFixtures.navigation_to_preparation_and_back_preserves_selected.request_text},h=>{
    h.controller.setDraft('confirmed',true);
    const before=h.state();h.open();
    assert.equal(globalThis.location.hash,'#preparation');
    const preparation=h.controller.preparationSnapshot();assert.equal(preparation.active,true);assert.equal(preparation.route,'preparation');assert.equal(preparation.item,'ocr');
    assert.deepEqual(h.state().state,before.state);assert.deepEqual(h.state().draft,before.draft);assert.deepEqual(h.state().planOverrides,before.planOverrides);
    h.controller.action('return-analysis');assert.equal(globalThis.location.hash,'#photo-tasks');
    assert.deepEqual(h.state().state,before.state);assert.deepEqual(h.state().draft,before.draft);assert.deepEqual(h.state().planOverrides,before.planOverrides);assert.deepEqual(h.calls,[]);
  });
});

test('draft-only request survives a model detour without implicit interpretation or registration',()=>withHarness({task:null,plan:null,readiness:null,task_confirmed:false},h=>{
  h.controller.setDraft('requestText',koFixtures.draft_only_request_survives_a_model_detour.set_draft_text);
  const before=h.state();h.open({route:'task-models'});
  assert.equal(globalThis.location.hash,'#task-models');
  h.controller.action('return-analysis');assert.equal(h.state().draft.requestText,before.draft.requestText);assert.equal(h.state().state.input.input_id,before.state.input.input_id);assert.deepEqual(h.calls,[]);
}));

test('unapplied plan parameter edits remain local through a preparation detour',()=>withHarness({capabilities:{plan_edits:{allowed:{detector:{values:['coco','open']}}}}},h=>{
  h.controller.action('plan-edit-choice',JSON.stringify({scope:ui.planScope(h.state().state),name:'detector',value:'open'}));
  assert.equal(h.state().planOverrides.detector,'open');
  h.open({route:'preparation',item:'open_detector'});h.controller.action('return-analysis');
  assert.equal(h.state().planOverrides.detector,'open');assert.deepEqual(h.calls,[]);
}));

test('model readiness refreshed during a detour does not approve or rebuild the old plan',()=>withHarness({},h=>{
  const old=structuredClone(h.state().state);old.plan.readiness={state:'needs_setup',reasons:[{code:'ocr_model_missing',required_capability:'ocr.text'}]};old.readiness=old.plan.readiness;h.controller.accept(old);
  h.open();h.controller.accept({...old,capabilities:{models:[{block:'ocr.text',available:true}]}});h.controller.action('return-analysis');
  assert.equal(h.state().state.plan.readiness.state,'needs_setup');assert.deepEqual(h.calls,[]);
  h.controller.action('start-run');assert.deepEqual(h.calls,[]);
}));

test('same-server polling and locale-only repaints retain the scoped continuation without writes',()=>withHarness({},h=>{
  h.open();const before=h.state();
  h.controller.accept({...before.state,message:'Updated server display message'});
  h.events.get('app-locale-changed')?.();
  assert.equal(h.controller.preparationSnapshot().active,true);
  for(const role of ['beginner','general','developer','researcher'])h.controller.render(role,'models');
  assert.equal(h.controller.preparationSnapshot().active,true);assert.deepEqual(h.calls,[]);
}));

for(const [name,mutate] of [
  ['server instance',state=>({...state,server_instance_id:'server-two'})],
  ['selected input',state=>({...state,input:{...state.input,input_id:'other-input'}})],
  ['interpreted task',state=>({...state,task:{...state.task,task_id:'other-task'}})]
])test('a changed '+name+' invalidates the previous return context',()=>withHarness({},h=>{
  h.open();h.controller.accept(mutate(h.state().state));assert.equal(h.controller.preparationSnapshot().active,false);
  h.controller.action('return-analysis');assert.deepEqual(h.calls,[]);assert.equal(globalThis.location.hash,'#preparation');
}));

test('editing an analysis request invalidates its previous preparation continuation',()=>withHarness({},h=>{
  h.open();h.controller.setDraft('requestText',koFixtures.editing_an_analysis_request_invalidates_its_previous.set_draft_text);assert.equal(h.controller.preparationSnapshot().active,false);
  h.controller.action('return-analysis');assert.deepEqual(h.calls,[]);assert.equal(globalThis.location.hash,'#preparation');
}));

test('invalid or unrecognized routes and items cannot direct a preparation action',()=>withHarness({},h=>{
  for(const value of ['not json',JSON.stringify({route:'https://attacker.invalid'}),JSON.stringify({route:'models'}),JSON.stringify({route:'preparation',item:'<img src=x>'}),JSON.stringify({route:'preparation',item:'not_supported'})]){
    h.controller.action('open-preparation',value);assert.equal(h.controller.preparationSnapshot().active,false);assert.equal(globalThis.location.hash,'#photo-tasks');
  }
  assert.deepEqual(h.calls,[]);
}));

test('preparation return banner is scoped, escapes names and never contains a run or install control',()=>withHarness({input:{...data('inputs.register_path').input,name:'<img src=x onerror=alert(1)>.jpg'}},h=>{
  assert.equal(h.controller.renderPreparationReturn('preparation'),'');h.open();
  const html=h.controller.renderPreparationReturn('preparation');
  assert.match(html,/data-analysis-preparation="return"|data-photo-action="return-analysis"/);
  assert.ok(!html.includes('<img src=x onerror=alert(1)>'));
  assert.doesNotMatch(html,/data-photo-action="(?:start-run|confirm-task)"|data-first-setup="(?:download|deploy)"/);
  assert.deepEqual(h.calls,[]);
}));

test('preparation navigation stays read-only while busy or active and cannot replan those analyses',()=>{
  for(const extra of [{busy:true},{pending_command:{uncertain:true}},{pending_session_command:{uncertain:true}},{run:{state:'running'}},{run:{state:'queued'}},{run:{state:'cancelling'}}])withHarness(extra,h=>{
    h.controller.setDraft('confirmed',true);const before=h.state();
    h.open();assert.equal(h.controller.preparationSnapshot().active,true);assert.equal(globalThis.location.hash,'#preparation');
    h.controller.action('return-analysis');assert.equal(globalThis.location.hash,'#photo-tasks');assert.deepEqual(h.state().state,before.state);assert.deepEqual(h.calls,[]);
    h.controller.action('confirm-task');assert.deepEqual(h.calls,[]);
  });
});

test('read-only access permits preparation navigation without enabling a write',()=>withHarness({can_write:false},h=>{
  h.open();assert.equal(h.controller.preparationSnapshot().active,true);h.controller.action('return-analysis');assert.equal(globalThis.location.hash,'#photo-tasks');
  h.controller.action('confirm-task');assert.deepEqual(h.calls,[]);
}));
