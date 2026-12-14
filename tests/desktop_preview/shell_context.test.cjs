
const koFixtures = require('./fixtures/ko/shell_context.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const assistant=require('../../deploy/ops_web/static/desktop/assistant.js');
const steps=require('../../deploy/ops_web/static/desktop/role-steps.js');
const workflow=require('../../deploy/ops_web/static/desktop/workflow.js');
const lifecycle=require('../../deploy/ops_web/static/desktop/lifecycle.js');

test('disconnected assistant defaults closed while explicit saved choices survive restarts',()=>{
  assert.equal(assistant.initialVisibility(null,false,false),false);
  assert.equal(assistant.initialVisibility(null,true,false),true);
  assert.equal(assistant.initialVisibility(null,true,true),false);
  assert.equal(assistant.initialVisibility(true,false,false),true);
  assert.equal(assistant.initialVisibility(false,true,false),false);
});
test('common sidebar follows the observed stage instead of the last clicked subtopic',()=>{
  for(const [stage,id] of Object.entries({input:'input',request:'ask',confirm:'confirmTask',plan:'confirmPlan',execute:'runAnalysis'}))assert.equal(steps.observedStep({current_stage:stage},'photo-tasks'),id);
  assert.equal(steps.observedStep({phase:'confirm',current_stage:'execute'},'photo-tasks'),'runAnalysis');
  assert.equal(steps.observedStep({run:{run_id:'done'}},'analysis-results'),'runEvidence');
  assert.equal(steps.observedStep({},'analysis-results'),'runHistory');
  assert.equal(steps.observedStep({},'chain'),null);
});
test('non-search screens never inherit a search prompt, request or logs in the lower guidance',()=>{
  const context={state:{connected:true,task:{status:'running',request:'LEGACY_REQUEST'}},photo:{connection:'ready',phase:'plan'}};
  for(const route of ['preparation','connections','settings','monitor','task-documents','experiments','tools']){
    const html=workflow.progress(context,route);
    assert.match(html,new RegExp('data-context-summary="'+route+'"'));
    assert.doesNotMatch(html,new RegExp(koFixtures.non_search_screens_never_inherit_a_search.pattern));
  }
  assert.match(workflow.progress({...context,state:{connected:false}},'monitor'),new RegExp(koFixtures.non_search_screens_never_inherit_a_search.pattern_2));
  assert.doesNotMatch(workflow.progress(context,'photo-tasks'),new RegExp(koFixtures.non_search_screens_never_inherit_a_search.pattern_3));
});
test('restored completion routes its common shortcut to execution instead of stale interpretation',()=>{
  const html=workflow.progress({photo:{connection:'ready',phase:'confirm',current_stage:'execute'}},'photo-tasks');
  assert.match(html,/data-work-section="run"/);assert.doesNotMatch(html,/data-work-section="interpretation"/);
});
test('neutral toolbar hides idle search controls while active search keeps its stop affordance',()=>{
  for(const route of ['preparation','connections','settings','task-documents','experiments']){
    const idle=lifecycle.viewState({status:'unknown',reason:koFixtures.neutral_toolbar_hides_idle_search_controls_while.reason},{},'#'+route);
    assert.equal(idle.hideStop,true);assert.doesNotMatch(idle.status,new RegExp(koFixtures.neutral_toolbar_hides_idle_search_controls_while.pattern));
    const active=lifecycle.viewState({status:'running',can_stop:true},{},'#'+route);
    assert.equal(active.canStop,true);
  }
  const common=lifecycle.viewState({}, {connection:'ready',supported:true,phase:'input',message:'LONG_DUPLICATE_INSTRUCTION'},'#photo-tasks');
  assert.equal(common.hideStop,true);assert.doesNotMatch(common.status,/LONG_DUPLICATE_INSTRUCTION/);
});

test('an active common run keeps its own stop control on preparation and settings screens',()=>{
  const photo={connection:'ready',supported:true,can_write:true,selected_run_id:'r',run:{run_id:'r',state:'running'}};
  for(const route of ['preparation','connections','settings','task-documents','experiments','task-models','identity','references']){
    const view=lifecycle.viewState({status:'unknown'},photo,'#'+route);
    assert.equal(view.isPhoto,true);assert.equal(view.canStop,true);assert.notEqual(view.hideStop,true);
  }
});
