'use strict';
const koFixtures = require('./fixtures/ko/run_failure_locale.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data),plain=value=>JSON.parse(JSON.stringify(value));
function harness(state){
  const calls=[],handlers={},container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,fn)=>handlers[name]=fn};
  const root=vm.createContext({Intl,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},
    document:{querySelectorAll:()=>[],getElementById:id=>id==='photo-tasks-view'?container:null,addEventListener(){},removeEventListener(){},dispatchEvent(){}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(base,name),'utf8'),root,{filename:name});
  const bridge={};for(const name of ['startRun','cancelRun','submitTextWithProfile','startQuickAnswer'])bridge[name]=(...args)=>calls.push([name,...args]);
  const ui=root.EfantasPhotoTasks.create(bridge),accept=value=>ui.accept(structuredClone(value));accept(state);ui.render('researcher','results');ui.afterRender();
  return {ui,locale:root.EfantasLocale,calls,accept,consent(){handlers.change({target:{id:'photo-quick-consent',checked:true,dataset:{}}});}};
}
for(const role of ['beginner','general','developer','researcher'])test('6b translated run fields retain bindings, original metadata and quote consent for '+role,()=>{
  const quote=data('quick_answers.quote'),run=data('runs.succeeded').run;
  run.state='failed';run.result=null;run.error={code:'model_load_failed',message:koFixtures.shared.message,retryable:true,node_id:'det'};
  run.node_states=[{node_id:'det',state:'failed',error:structuredClone(run.error)}];run.recovery={state:'none',attempt:0,limit:0,reason:koFixtures.shared.reason};
  quote.input_id=run.input_ids[0];
  const state={connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:quote.server_instance_id,
    input:{input_id:quote.input_id,kind:'image'},capabilities:{quick_answer:{available:true}},run,runs:[structuredClone(run)],quick_quote:quote};
  const h=harness(state);h.ui.setDraft('quickText',quote.text);h.consent();assert.equal(h.ui.snapshot().draft.quickConsent,true);
  const ko=h.ui.render(role,'activity');assert.ok(ko.includes(koFixtures.shared.includes_text));
  const before=plain(h.ui.snapshot()),next=structuredClone(state);
  next.run.error.message='Could not load the detector: RuntimeError: CUDA error';next.run.node_states[0].error.message=next.run.error.message;
  next.run.recovery.reason='v0 does not retry automatically';next.runs=[structuredClone(next.run)];
  h.locale.setLanguage('en');h.accept(next);
  const en=h.ui.render(role,'activity');assert.ok(en.includes(next.run.error.message));assert.doesNotMatch(en,/data-photo-action="retry-text"/);
  const after=plain(h.ui.snapshot());assert.equal(after.state.run.run_id,before.state.run.run_id);assert.equal(after.state.server_instance_id,before.state.server_instance_id);
  assert.deepEqual(after.state.run.node_states,next.run.node_states);assert.deepEqual(after.state.run.recovery,next.run.recovery);
  assert.deepEqual(after.draft,before.draft);assert.deepEqual(after.state.quick_quote,before.state.quick_quote);assert.equal(after.draft.quickConsent,true);
  assert.equal(after.state.selected_run_id,before.state.selected_run_id);assert.equal(after.state.pending_command,before.state.pending_command);
  assert.deepEqual(h.calls,[]);assert.deepEqual(state.run.error.message,run.error.message);h.ui.destroy();
});

test('historical untranslated error text remains visible in English and safely escaped',()=>{
  const run=data('runs.succeeded').run;run.state='interrupted';run.result=null;run.error={code:'server_restarted',message:koFixtures.historical_untranslated_error_text_remains_visible_in.message,retryable:true};
  const h=harness({connection:'ready',supported:true,run,server_instance_id:'fixture',input:{input_id:run.input_ids[0],kind:'image'}});h.locale.setLanguage('en');
  assert.ok(h.ui.render('researcher','results').includes(koFixtures.historical_untranslated_error_text_remains_visible_in.includes_text));
  assert.equal(h.ui.snapshot().state.run.error.message,run.error.message);assert.deepEqual(h.calls,[]);h.ui.destroy();
});
