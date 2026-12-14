'use strict';
const koFixtures = require('./fixtures/ko/confirmation.test.json');
require('./fixtures/locale_harness.cjs').install();
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const api=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const packet=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'))).responses['runs.confirmation_local_available'].body;
const info=packet.data.confirmation;
const task={task_id:'task_fixture',conditions:info.conditions.map(c=>({...c,kind:'attribute',role_id:'vehicle'}))};
const items=info.targets.flatMap(t=>[{kind:'detection',role_id:'vehicle',label:'vehicle',object_ref:t.object_ref,frame_ref:t.frame_ref,bbox:t.bbox},{kind:'attribute',object_ref:t.object_ref,condition_id:t.condition_id,truth:'unknown',reason_code:'needs_confirmation'}]);
items.push({kind:'count',role_id:'vehicle',scope:'frame',value:0,complete:false});
const state={server_instance_id:packet.server_instance_id,connection:'ready',can_write:true,busy:false,task,run:{run_id:info.run_id,task_id:task.task_id,input_ids:[info.targets[0].object_ref.input_id],state:'succeeded',result:{data:{items},evidence_ids:[],complete:false}},confirmation:info,confirmation_images:{},confirmation_can_user:true};
assert.equal(api.confirmationTargets(state).length,5);
let html=api.renderConfirmation(state,'beginner');
assert.match(html,new RegExp(koFixtures.shared.pattern));assert.match(html,new RegExp(koFixtures.shared.pattern_2));assert.match(html,/Qwen3.5 9B/);assert.match(html,new RegExp(koFixtures.shared.pattern_3));assert.match(html,new RegExp(koFixtures.shared.pattern_4));
assert.match(html,/photo-confirmation-consent/);assert.match(html,/confirmation-local/);assert.match(html,/confirmation-external[^>]*disabled/);assert.match(html,/confirmation-review[^>]*disabled/);
assert.match(api.renderResult(state),new RegExp(koFixtures.shared.pattern_5));assert.doesNotMatch(api.renderResult(state),/<strong>0<\/strong>/);
const loaded=structuredClone(state);loaded.confirmation_images[info.targets[0].crop_uri]='data:image/jpeg;base64,YQ==';assert.match(api.renderConfirmation(loaded),/confirmation-review"[^>]*data-value/);
const person=structuredClone(state);person.confirmation.about='person';assert.match(api.renderConfirmation(person),new RegExp(koFixtures.shared.pattern_6));
const foreign=structuredClone(state);foreign.confirmation.server_instance_id='other';assert.equal(api.confirmationTargets(foreign).length,0);assert.doesNotMatch(api.renderConfirmation(foreign),/confirmation-local/);
const moved=JSON.parse(JSON.stringify(state));moved.confirmation.targets[0].frame_ref.frame_index=2;assert.equal(api.confirmationTargets(moved).length,4);
const hinted=structuredClone(state);hinted.confirmation.targets[0].hint={by:'local_vlm',answer:'no'};assert.match(api.renderConfirmation(hinted),new RegExp(koFixtures.shared.pattern_7));
const denied=structuredClone(state);denied.confirmation.derived.count={scope:'appearances',value:null,complete:false,note:koFixtures.shared.note};assert.match(api.renderConfirmation(denied),new RegExp(koFixtures.shared.pattern_8));
console.log('Confirmation UI: refs, pending counts, three methods, distinct person notice and provenance passed.');

const final=structuredClone(state);final.confirmation.derived.count={scope:"frame",value:2,complete:true};assert.match(api.renderResult(final),/<strong>2<\/strong>/);assert.match(api.renderResult(final),new RegExp(koFixtures.shared.pattern_9));assert.doesNotMatch(api.renderResult(final),new RegExp(koFixtures.shared.pattern_5));

const calls=[];const bridge=new Proxy({}, {get:(_,name)=>(...args)=>calls.push([name,...args])});
const controller=api.create(bridge);controller.accept({...state,supported:true});
assert.deepEqual(calls,[]);const scope=JSON.stringify([state.server_instance_id,state.run.run_id,state.run.plan_id,state.run.plan_revision]);
controller.action('confirmation-external',scope);assert.deepEqual(calls,[]);
controller.action('confirmation-local','stale-scope');assert.deepEqual(calls,[]);
controller.action('confirmation-local',scope);assert.equal(calls[0][0],'startConfirmation');assert.deepEqual(JSON.parse(calls[0][1]),{method:'local_vlm'});
calls.length=0;controller.accept({...state,supported:true,can_write:false});controller.action('confirmation-local',scope);assert.deepEqual(calls,[]);
controller.accept({...state,supported:true,confirmation_can_user:true});controller.action('confirmation-review',JSON.stringify({scope,object_id:info.targets[0].object_id,condition_id:info.targets[0].condition_id,verdict:'true'}));assert.deepEqual(calls,[]);
controller.action('confirmation-bruh',scope);assert.deepEqual(calls,[]);controller.destroy();

// Readiness reasons and runtime errors share one explicit policy navigation.
for(const [code,action] of [['policy_person_phrase_disabled','identity-settings'],['person_description_in_concept','new-plan-review'],['person_targets_in_object_plan','new-plan-review']]){
  const readiness=api.renderReadiness({state:'unsupported',reasons:[{code,message:'fixture reason'}],alternatives:[]});
  const error=api.renderError({code,message:'fixture reason'});
  for(const markup of [readiness,error]){
    assert.equal((markup.match(new RegExp('data-photo-action="'+action+'"','g'))||[]).length,1);
    assert.doesNotMatch(markup,/data-photo-action="(?:start-run|confirmation-local|confirmation-external)"/);
  }
}
assert.match(api.renderReadiness({state:'needs_setup',reasons:[{code:'policy_person_phrase_disabled',message:'fixture'}]}),new RegExp(koFixtures.shared.pattern_10));
assert.match(api.renderError({code:'person_targets_in_object_plan',message:'fixture'}),new RegExp(koFixtures.shared.pattern_11));
const navigationCalls=[],previousLocation=globalThis.location,previousExtensions=globalThis.EfantasTaskExtensions;
globalThis.location={hash:'#activity'};
globalThis.EfantasTaskExtensions={action:name=>navigationCalls.push(name)};
const navigation=api.create(bridge);navigation.accept({...state,supported:true});navigation.render('general','activity');
calls.length=0;navigation.action('identity-settings');assert.deepEqual(navigationCalls,['identity-settings']);assert.deepEqual(calls,[]);
navigation.action('new-plan-review');assert.equal(globalThis.location.hash,'#photo-tasks');assert.deepEqual(calls,[]);
navigation.destroy();globalThis.location=previousLocation;globalThis.EfantasTaskExtensions=previousExtensions;
console.log('Readiness/error links: separate person settings and request-review route, no execution passed.');
