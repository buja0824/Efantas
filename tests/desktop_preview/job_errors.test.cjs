'use strict';
const koFixtures = require('./fixtures/ko/job_errors.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const safe=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ready=extra=>({connection:'ready',supported:true,can_write:true,busy:false,...extra});
function harness(state={}){
  const events=new Map(),handlers={},calls=[];
  const container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,handler)=>handlers[name]=handler};
  const document={documentElement:{lang:'ko'},activeElement:null,querySelectorAll:()=>[],getElementById:id=>id==='photo-tasks-view'?container:null,
    addEventListener(name,handler){events.set(name,[...(events.get(name)||[]),handler]);},
    removeEventListener(name,handler){events.set(name,(events.get(name)||[]).filter(row=>row!==handler));},
    dispatchEvent(event){for(const handler of events.get(event.type)||[])handler(event);}};
  const root=vm.createContext({document,Intl,console,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  const bridge={};
  for(const method of ['submitText','submitTextWithProfile','startQuickAnswer','quoteQuickAnswer','refreshQuickAnswer','listQuickAnswers','startRun'])bridge[method]=(...args)=>calls.push([method,...args]);
  const ui=root.EfantasPhotoTasks,controller=ui.create(bridge);controller.accept(ready(structuredClone(state)));controller.render('researcher','results');controller.afterRender();
  return {ui,controller,calls,locale:root.EfantasLocale,
    accept:next=>controller.accept(ready(structuredClone(next))),
    consent(){handlers.change({target:{id:'photo-quick-consent',checked:true,dataset:{}}});},
    quick(role='researcher'){const current=controller.snapshot();return ui.renderQuickAnswer(current.state,current.draft,false,role);}};
}
function quickFixture(error){
  const quote=data('quick_answers.quote'),answer=data('quick_answers.succeeded').quick_answer;
  answer.state='failed';answer.answer='';answer.error=structuredClone(error);
  return {server_instance_id:quote.server_instance_id,input:{input_id:quote.input_id,kind:'image'},capabilities:{quick_answer:{available:true}},quick_quote:quote,quick_answer:answer};
}
const jobErrors=[
  ['input_decode_failed',false],['input_decode_failed',true],['frame_encode_failed',false],['llm_failed',true],
  ['llm_failed',false],['server_restarted',true],['server_restarted',false],['unknown_future_error',undefined],
];
for(const [code,retryable] of jobErrors)for(const role of ['beginner','researcher'])test('HTTP-success '+code+' job displays its error and server retryability for '+role+' without interpretation retry',()=>{
  const error={code,message:'Stored job detail <script>must stay text</script>',details:{scope:'quick-answer',value:'<img src=x>'},...(retryable===undefined?{}:{retryable})};
  const state=quickFixture(error),h=harness(state);h.controller.setDraft('quickText',state.quick_quote.text);
  const before=h.controller.snapshot(),ko=h.quick(role);h.locale.setLanguage('en');const en=h.quick(role);
  for(const html of [ko,en]){
    assert.ok(html.includes(safe(error.message)));assert.ok(html.includes(code));assert.ok(html.includes('&lt;img src=x&gt;'));
    assert.match(html,/<aside class="pt-error" role="alert">/);assert.doesNotMatch(html,/<script>|<img src=x>|data-photo-action="retry-text"/);
    assert.doesNotMatch(html,new RegExp(koFixtures.shared.pattern));
  }
  if(retryable===undefined){assert.doesNotMatch(en,/Server retry classification|Not retryable/);}
  else{assert.match(en,/Server retry classification/);assert.match(en,retryable?/<dd>Retryable<\/dd>/:/<dd>Not retryable<\/dd>/);}
  assert.deepEqual(h.controller.snapshot(),before);assert.deepEqual(h.calls,[]);
  // Merely having a failed quick job must never route a click into the main interpreter.
  h.controller.action('retry-text');h.controller.action('quick-start');assert.deepEqual(h.calls,[]);
  h.controller.action('quick-refresh');assert.deepEqual(h.calls,[['refreshQuickAnswer']]);h.controller.destroy();
});

test('HTTP-level quick llm_failed also has no unrelated main-interpretation action',()=>{
  const state=quickFixture({code:'input_decode_failed',message:'Could not read the input',retryable:false});delete state.quick_answer;
  state.quick_error={code:'llm_failed',message:'Quick request provider unavailable',retryable:true};
  const h=harness(state);assert.match(h.quick(),/Quick request provider unavailable/);assert.doesNotMatch(h.quick(),/data-photo-action="retry-text"/);
  h.locale.setLanguage('en');assert.match(h.quick(),/<dd>Retryable<\/dd>/);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('reading a translated failed job preserves quote authorization and still requires a separate deliberate send',()=>{
  const state=quickFixture({code:'llm_failed',message:koFixtures.reading_a_translated_failed_job_preserves_quote.message,retryable:true}),h=harness(state);h.controller.setDraft('quickText',state.quick_quote.text);
  h.consent();assert.equal(h.controller.snapshot().draft.quickConsent,true);
  const next=structuredClone(state);next.quick_answer.error.message='The provider connection failed.';next.quick_answer.note='A translated job note.';
  h.locale.setLanguage('en');h.accept(next);assert.match(h.quick(),/The provider connection failed/);
  assert.equal(h.controller.snapshot().draft.quickConsent,true);assert.deepEqual(h.calls,[]);
  h.controller.action('quick-start');
  assert.deepEqual(h.calls,[['startQuickAnswer',JSON.stringify({consent:{external_send:true},expected_quote_id:state.quick_quote.quote_id})]]);
  assert.equal(h.controller.snapshot().draft.quickConsent,false);h.controller.destroy();
});

test('main interpretation retains its own retry action and exact main request',()=>{
  const state=quickFixture({code:'llm_failed',message:'Quick job failed',retryable:true});state.error={code:'llm_failed',message:'Main interpretation failed',retryable:true};state.request_text=koFixtures.main_interpretation_retains_its_own_retry_action.request_text;
  const h=harness(state);assert.match(h.ui.renderError(state.error),/data-photo-action="retry-text"/);assert.doesNotMatch(h.quick(),/data-photo-action="retry-text"/);
  h.controller.action('retry-text');assert.deepEqual(h.calls,[['submitTextWithProfile',koFixtures.main_interpretation_retains_its_own_retry_action.text,'auto']]);h.controller.destroy();
});

function resultFixture(code,truth='unknown'){
  const run=data('runs.succeeded').run,target=structuredClone(run.result.data.items.find(row=>row.kind==='detection')),ref=target.object_ref;
  const detail='Server detail <reason>: score 0.73, observations true=3 false=2; threshold=0.70';
  const attribute={kind:'attribute',object_ref:ref,condition_id:'c',attribute:'headwear.type',value:'hat',truth,score:0.73,threshold:0.7,reason_code:code,reason:detail};
  run.result={complete:false,summary:'Server result summary',data:{items:[target,attribute,{kind:'predicate',object_ref:ref,value:truth,reason_code:code,reason:detail,condition_results:[{condition_id:'c',value:truth,reason_code:code,reason:detail}]},{kind:'count',role_id:target.role_id,value:truth==='true'?1:0,scope:'frame',complete:false}]},evidence_ids:[]};
  return {run,task:{task_id:run.task_id,roles:[{role_id:target.role_id,concept:'person'}],conditions:[{condition_id:'c',role_id:target.role_id,kind:'attribute',attribute:'headwear.type',value:'hat',operator:'equals'}]},evidence:[],detail};
}
const reasonLabels={
  majority_vote:[koFixtures.shared.majority_vote_text,'Observations differed; the result was selected by majority vote.'],
  insufficient:[koFixtures.shared.insufficient_text,'There is not enough evidence to decide.'],
  condition_not_covered:[koFixtures.shared.condition_not_covered_text,'Some requested conditions are missing from the interpretation.'],
  format_mismatch:[koFixtures.shared.format_mismatch_text,'The recognized text has fewer characters than required.'],
};
for(const [code,[ko,en]] of Object.entries(reasonLabels))test(code+' displays its exact meaning in KO/EN while retaining raw evidence, score and truth',()=>{
  const state=resultFixture(code,code==='majority_vote'?'true':'unknown'),before=JSON.stringify(state),h=harness(state);
  const korean=h.ui.renderResult(state,0,{role:'beginner'});assert.ok(korean.includes(ko));assert.ok(korean.includes(safe(state.detail)));
  h.locale.setLanguage('en');const english=h.ui.renderResult(state,0,{role:'researcher'});
  assert.ok(english.includes(en));assert.ok(english.includes(safe(state.detail)));assert.ok(english.includes('0.73'));assert.ok(english.includes(code));
  assert.doesNotMatch(english,new RegExp(koFixtures.shared.pattern_2));
  assert.equal(JSON.stringify(state),before);assert.deepEqual(h.calls,[]);
  if(code==='majority_vote'){
    assert.equal(h.ui.resultGroups(state.run).unknown,0);assert.match(english,/>Matches<\/span>/);assert.doesNotMatch(english,/Cannot determine/);
    assert.equal(state.run.result.complete,false);assert.equal(state.run.result.data.items.find(row=>row.kind==='count').value,1);
  }
  h.controller.destroy();
});

test('uncovered condition appears as an interpretation coverage warning, with the server explanation intact',()=>{
  const interpretation={warnings:[{code:'condition_not_covered',message:'Requested material <leather> was omitted.',path:'conditions'}]},h=harness();
  assert.match(h.ui.renderInterpretationWarnings(interpretation),new RegExp(koFixtures.uncovered_condition_appears_as_an_interpretation_coverage.pattern));
  h.locale.setLanguage('en');const html=h.ui.renderInterpretationWarnings(interpretation);
  assert.match(html,/Some requested conditions are missing from the interpretation/);assert.ok(html.includes(safe(interpretation.warnings[0].message)));assert.match(html,/condition_not_covered/);
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});
