'use strict';
const koFixtures = require('./fixtures/ko/quote_bindings.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const quoteA='a'.repeat(64),quoteB='b'.repeat(64);
const ready=extra=>({connection:'ready',supported:true,can_write:true,busy:false,...extra});

function harness(state){
  const events=new Map(),handlers={},calls=[];
  const container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,handler)=>handlers[name]=handler};
  const document={documentElement:{lang:'ko'},activeElement:null,querySelectorAll:()=>[],
    getElementById:id=>id==='photo-tasks-view'?container:null,
    addEventListener(name,handler){events.set(name,[...(events.get(name)||[]),handler]);},
    removeEventListener(name,handler){events.set(name,(events.get(name)||[]).filter(row=>row!==handler));},
    dispatchEvent(event){for(const handler of events.get(event.type)||[])handler(event);}};
  const root=vm.createContext({document,Intl,console,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  // Omit native getState/stateChanged: accepting a fixture must never emit a request.
  const bridge={};
  for(const method of ['startConfirmation','startQuickAnswer','startImprovement','getImprovementOptions','refreshConfirmation','watch'])bridge[method]=(...args)=>calls.push([method,...args]);
  const ui=root.EfantasPhotoTasks,controller=ui.create(bridge);
  controller.accept(ready(structuredClone(state)));controller.render('researcher','results');controller.afterRender();
  return {ui,controller,calls,locale:root.EfantasLocale,
    html:()=>controller.render('researcher','results'),
    accept:next=>controller.accept(ready(structuredClone(next))),
    change(id,checked=true,dataset={}){handlers.change({target:{id,checked,dataset}});}};
}
function confirmationFixture(){
  const packet=responses['runs.confirmation_local_available'].body,info=structuredClone(packet.data.confirmation);
  const task={task_id:'quote-task',conditions:info.conditions.map(condition=>({...condition,kind:'attribute',role_id:'vehicle'}))};
  const items=info.targets.flatMap(target=>[
    {kind:'detection',role_id:'vehicle',label:'vehicle',object_ref:target.object_ref,frame_ref:target.frame_ref,bbox:target.bbox},
    {kind:'attribute',object_ref:target.object_ref,condition_id:target.condition_id,truth:'unknown',reason_code:'needs_confirmation'},
  ]);
  return {server_instance_id:packet.server_instance_id,input:{input_id:info.targets[0].object_ref.input_id,kind:'image'},task,
    run:{run_id:info.run_id,task_id:task.task_id,plan_id:'quote-plan',plan_revision:1,input_ids:[info.targets[0].object_ref.input_id],state:'succeeded',result:{data:{items},evidence_ids:[],complete:false}},
    confirmation:info,confirmation_images:{},confirmation_can_user:true};
}
const confirmationScope=state=>JSON.stringify([state.server_instance_id,state.run.run_id,state.run.plan_id,state.run.plan_revision]);
const checked=(html,id)=>new RegExp('<input[^>]*id="'+id+'"[^>]*\\bchecked\\b').test(html);
function translateConfirmation(state){
  const next=structuredClone(state),info=next.confirmation;
  for(const key of ['summary','policy','note'])info[key]='Translated '+key;
  info.derived.count.note='Translated count note';
  for(const method of info.methods){
    for(const key of ['title','why_unavailable','effect','what_is_sent','evidence_note'])method[key]='Translated '+key;
    method.estimate={...method.estimate,basis:'Translated estimate basis'};
  }
  if(info.blocked)info.blocked.message='Translated blocked message';
  return next;
}

test('translated confirmation responses preserve explicit consent and send only after the user starts',()=>{
  const state=confirmationFixture(),h=harness(state),external=state.confirmation.methods.find(method=>method.method==='external_vlm');
  h.change('photo-confirmation-consent');assert.equal(checked(h.html(),'photo-confirmation-consent'),true);
  h.locale.setLanguage('en');h.accept(translateConfirmation(state));
  assert.equal(checked(h.html(),'photo-confirmation-consent'),true);assert.deepEqual(h.calls,[]);
  assert.match(h.html(),/Translated what_is_sent/);
  h.controller.action('confirmation-external',confirmationScope(state));
  assert.deepEqual(h.calls,[['startConfirmation',JSON.stringify({method:'external_vlm',consent:{external_send:true},expected_quote_id:external.quote_id})]]);
  assert.equal(checked(h.html(),'photo-confirmation-consent'),false);h.controller.destroy();
});

for(const [name,mutate] of [
  ['quote ID',next=>next.confirmation.methods.find(method=>method.method==='external_vlm').quote_id=quoteB],
  ['availability',next=>next.confirmation.methods.find(method=>method.method==='external_vlm').available=false],
  ['blocked code',next=>next.confirmation.blocked={code:'config_changed',message:'New blocker'}],
  ['server',next=>{next.server_instance_id='other-server';next.confirmation.server_instance_id='other-server';}],
  ['run',next=>{next.run.run_id='other-run';next.confirmation.run_id='other-run';}],
  ['plan revision',next=>next.run.plan_revision++],
])test('confirmation consent clears when '+name+' changes, without replaying a request',()=>{
  const state=confirmationFixture(),h=harness(state),next=structuredClone(state);
  h.change('photo-confirmation-consent');mutate(next);h.accept(next);
  assert.equal(checked(h.html(),'photo-confirmation-consent'),false);assert.deepEqual(h.calls,[]);
  h.controller.action('confirmation-external',confirmationScope(next));assert.deepEqual(h.calls,[]);h.controller.destroy();
});

function quickFixture(){
  const quote=data('quick_answers.quote');
  return {server_instance_id:quote.server_instance_id,input:{input_id:quote.input_id,kind:'image'},capabilities:{quick_answer:{how:'supported'}},quick_quote:quote};
}
test('quick-answer consent survives translated quote text and retains the exact question and quote',()=>{
  const state=quickFixture(),h=harness(state),next=structuredClone(state);
  h.controller.setDraft('quickText',state.quick_quote.text);h.change('photo-quick-consent');
  Object.assign(next.quick_quote,{what_is_sent:'Translated send notice',note:'Translated note',privacy:'Translated privacy',why_unavailable:'Translated unavailability'});
  next.quick_quote.estimate.basis='Translated estimate basis';h.locale.setLanguage('en');h.accept(next);
  assert.equal(h.controller.snapshot().draft.quickConsent,true);assert.equal(h.controller.snapshot().draft.quickText,state.quick_quote.text);assert.deepEqual(h.calls,[]);
  h.controller.action('quick-start');
  assert.deepEqual(h.calls,[['startQuickAnswer',JSON.stringify({consent:{external_send:true},expected_quote_id:state.quick_quote.quote_id})]]);
  assert.equal(h.controller.snapshot().draft.quickConsent,false);h.controller.destroy();
});
for(const [name,mutate] of [
  ['quote ID',next=>next.quick_quote.quote_id=quoteB],
  ['availability',next=>next.quick_quote.available=false],
  ['input',next=>next.quick_quote.input_id='other-input'],
  ['question',next=>next.quick_quote.text='Different literal question'],
  ['server',next=>{next.server_instance_id='other-server';next.quick_quote.server_instance_id='other-server';}],
  ['missing unavailable quote ID',next=>{delete next.quick_quote.quote_id;next.quick_quote.available=false;}],
])test('quick-answer consent clears when '+name+' changes',()=>{
  const state=quickFixture(),h=harness(state),next=structuredClone(state);
  h.controller.setDraft('quickText',state.quick_quote.text);h.change('photo-quick-consent');mutate(next);h.accept(next);
  assert.equal(h.controller.snapshot().draft.quickConsent,false);h.controller.action('quick-start');assert.deepEqual(h.calls,[]);h.controller.destroy();
});

function improvementFixture(){
  const run=data('runs.succeeded').run,input_id=run.input_ids[0],object_ref={input_id,frame_index:0,object_id:'candidate'},bbox=[1,2,30,40];
  const condition={condition_id:'hat',role_id:'person',kind:'attribute',attribute:'headwear.type',operator:'equals',value:'hat'};
  run.result.data.items=[{kind:'detection',object_ref,role_id:'person',label:'person',bbox},{kind:'attribute',object_ref,condition_id:'hat',attribute:condition.attribute,value:'hat',truth:'unknown',reason_code:'attribute_unreliable'}];
  run.result.evidence_ids=['review-frame'];
  return {server_instance_id:'improvement-server',input:{input_id,kind:'image',probe:{width:100,height:80}},run,
    task:{task_id:run.task_id,roles:[{role_id:'person',concept:'person'}],conditions:[condition]},
    evidence:[{evidence_id:'review-frame',run_id:run.run_id,input_id,frame_index:0,kind:'overlay',frame_size:{width:100,height:80}}],images:{'review-frame':'data:image/png;base64,YWJj'},
    improvement_options:{run_id:run.run_id,policy:koFixtures.shared.policy,note:koFixtures.shared.note,targets:[{object_id:'candidate',condition_id:'hat',attribute:condition.attribute,value:'hat',reason_code:'attribute_unreliable'}],options:[
      {option_id:'vlm_verify',title:koFixtures.shared.title,available:true,sends_external:true,consent_required:'external_send',quote_id:quoteA,what_is_sent:koFixtures.shared.what_is_sent,estimate:{calls:1,cost_usd:0.001,basis:koFixtures.shared.basis},quote:{provider:'fixture',model:'fixture-vlm',url_host:'example.invalid',targets:1,estimate:{calls:1,cost_usd:0.001}}},
      {option_id:'user_review',title:koFixtures.shared.title_2,available:true,sends_external:false,quote_id:'manual-quote',estimate:{user_minutes:1}},
    ]}};
}
function improvementAction(h,name,payload={}){h.controller.action(name,JSON.stringify({scope:h.ui.improvementScope(h.controller.snapshot().state),...payload}));}
function selectExternal(h){improvementAction(h,'improvement-select',{option_id:'vlm_verify'});h.change('photo-improvement-consent',true,{improvementScope:h.ui.improvementScope(h.controller.snapshot().state)});assert.equal(h.controller.snapshot().improvementDraft.externalConsent,true);}
function selectManual(h){
  improvementAction(h,'improvement-select',{option_id:'user_review'});
  improvementAction(h,'improvement-answer',{object_id:'candidate',condition_id:'hat',answer:'yes'});
  assert.equal(Object.keys(h.controller.snapshot().improvementDraft.labels).length,1);
}
test('translated improvement options retain the selected method and consent, then use the unchanged quote on explicit start',()=>{
  const state=improvementFixture(),h=harness(state),next=structuredClone(state);selectExternal(h);
  const before=h.controller.snapshot().improvementDraft,generation=h.controller.snapshot().state.client_improvement_generation;
  next.improvement_options.policy='Translated policy';next.improvement_options.note='Translated note';
  for(const option of next.improvement_options.options){for(const key of ['title','why_unavailable','effect','what_is_sent'])option[key]='Translated '+key;option.estimate.basis='Translated estimate basis';}
  h.locale.setLanguage('en');h.accept(next);
  assert.deepEqual(h.controller.snapshot().improvementDraft,before);assert.equal(h.controller.snapshot().state.client_improvement_generation,generation);assert.deepEqual(h.calls,[]);
  improvementAction(h,'improvement-start',{option_id:'vlm_verify'});
  assert.deepEqual(h.calls,[['startImprovement',state.run.run_id,JSON.stringify({option_id:'vlm_verify',consent:{external_send:true},expected_quote_id:quoteA})]]);h.controller.destroy();
});
for(const [name,mutate] of [
  ['option quote',next=>next.improvement_options.options[0].quote_id=quoteB],
  ['option availability',next=>next.improvement_options.options[0].available=false],
  ['option list',next=>next.improvement_options.options.pop()],
  ['options run',next=>next.improvement_options.run_id='other-run'],
  ['server',next=>next.server_instance_id='other-server'],
])test('improvement consent and draft clear when '+name+' changes',()=>{
  const state=improvementFixture(),h=harness(state),next=structuredClone(state);selectExternal(h);
  const generation=h.controller.snapshot().state.client_improvement_generation;mutate(next);h.accept(next);
  assert.equal(h.controller.snapshot().improvementDraft.externalConsent,false);assert.equal(h.controller.snapshot().improvementDraft.option,'');assert.equal(h.controller.snapshot().state.client_improvement_generation,generation+1);
  improvementAction(h,'improvement-start',{option_id:'vlm_verify'});assert.deepEqual(h.calls,[]);h.controller.destroy();
});

function errorFixture(withQuoteId=true){
  const state=improvementFixture();
  state.improvement_error={code:'quote_changed',message:koFixtures.shared.message,retryable:false,details:{...(withQuoteId?{quote_id:quoteB}:{}),estimate:{calls:1,cost_usd:0.002,basis:koFixtures.shared.basis},what_is_sent:koFixtures.shared.what_is_sent_2,quote:{provider:'fixture',model:'fixture-vlm',url_host:'example.invalid',targets:1,estimate:{calls:1,cost_usd:0.002}}}};
  return state;
}
for(const withQuoteId of [true,false])test('translated error notice fields preserve manual labels '+(withQuoteId?'with a quote ID':'for a legacy error without a quote ID'),()=>{
  const state=errorFixture(withQuoteId),h=harness(state),next=structuredClone(state);selectManual(h);
  const before=h.controller.snapshot().improvementDraft,generation=h.controller.snapshot().state.client_improvement_generation;
  next.improvement_error.message='Please review the quote.';next.improvement_error.details.estimate.basis='Translated basis';next.improvement_error.details.what_is_sent='Crop';
  h.locale.setLanguage('en');h.accept(next);
  assert.deepEqual(h.controller.snapshot().improvementDraft,before);assert.equal(h.controller.snapshot().state.client_improvement_generation,generation);assert.deepEqual(h.calls,[]);h.controller.destroy();
});
for(const [name,mutate] of [
  ['quote ID',error=>error.details.quote_id='c'.repeat(64)],
  ['cost',error=>error.details.estimate.cost_usd=0.5],
  ['provider',error=>error.details.quote.provider='other-provider'],
  ['model',error=>error.details.quote.model='other-model'],
  ['calls',error=>error.details.quote.estimate.calls=2],
  ['target count',error=>error.details.quote.targets=2],
  ['error code',error=>error.code='quote_required'],
  ['other top-level field',error=>error.retryable=true],
  ['new structured detail',error=>error.details.revision=2],
])test('a changed error '+name+' invalidates manual labels despite unchanged translated text',()=>{
  const state=errorFixture(),h=harness(state),next=structuredClone(state);selectManual(h);
  const generation=h.controller.snapshot().state.client_improvement_generation;mutate(next.improvement_error);h.accept(next);
  assert.equal(h.controller.snapshot().improvementDraft.option,'');assert.equal(Object.keys(h.controller.snapshot().improvementDraft.labels).length,0);assert.equal(h.controller.snapshot().state.client_improvement_generation,generation+1);assert.deepEqual(h.calls,[]);h.controller.destroy();
});
