
const koFixtures = require('./fixtures/ko/prompt_feedback.test.json');
/* Exercise controller guards even without the shell's capture listener. */
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const guide=require('../../deploy/ops_web/static/desktop/workflow-guide.js');
function fixture({enabled=true,source=null}={}){
 const listeners={},notices=[],calls=[],graph={dirty:false};let receive;
 const main={addEventListener:(type,fn)=>(listeners[type]??=[]).push(fn),removeEventListener(){},querySelector:()=>null,querySelectorAll:()=>[]};
 const signal={connect:fn=>{receive=fn},disconnect(){}};
 const composer={dirty:()=>graph.dirty,receive(){},render:()=>'',destroy(){}};
 const context={document:{querySelector:()=>main,addEventListener(){},removeEventListener(){}},location:{hash:''},requestAnimationFrame(){},
  EfantasLocale:globalThis.EfantasLocale,EfantasWorkflowGuide:guide,EfantasActionNotice:{show:n=>notices.push(n)},
  EfantasSearchOptions:{defaults:{},render:()=>''},EfantasSearchInsights:{humanSummary:()=>'',conditionGroups:()=>'',coverageWarnings:()=>''},
  EfantasGraphComposer:{create:()=>composer}};
 vm.createContext(context);vm.runInContext(fs.readFileSync('deploy/ops_web/static/desktop/prompt-flow.js','utf8'),context);
 const bridge=enabled?{stateChanged:signal,prepare:value=>calls.push(['prepare',value]),start:()=>calls.push(['start']),refresh(){}}:null;
 const platform={preferences:{get:()=>({}),set(){}}};let receiveSource;
 if(source)platform.sourcePicker={stateChanged:{connect:fn=>{receiveSource=fn},disconnect(){}},refresh(){}};
 const flow=context.EfantasPromptFlow.create(bridge,platform,'fixture',()=>{});
 const emit=state=>receive(JSON.stringify(state));
 const click=(selector,dataset)=>{const target={dataset,closest:s=>s===selector?target:null};for(const fn of listeners.click||[])fn({target,preventDefault(){}});};
 const submit=()=>listeners.submit[0]({target:{id:'prompt-form'},preventDefault(){}});
 const accept=checked=>listeners.change[0]({target:{id:'prompt-accept-interpretation',checked,dataset:{},matches:()=>false}});
 const review={phase:'review',title:koFixtures.shared.title,history:[],plan:{selection:{label:koFixtures.shared.label,context:koFixtures.shared.context},source:'fixture=0',models:[],steps:[],llm:{},preview:{preview_token:'one',interpretation:{summary:koFixtures.shared.summary}}}};
 return {flow,notices,calls,graph,context,emit,review,click,submit,accept,source:state=>receiveSource(JSON.stringify(state))};
}
test('empty and disconnected preparation attempts show a specific notice without a command',()=>{
 const f=fixture();f.submit();assert.equal(f.calls.length,0);assert.match(f.notices.at(-1).message,new RegExp(koFixtures.empty_and_disconnected_preparation_attempts_show_a.pattern));
 assert.match(f.flow.launcher(),/aria-disabled="true" data-blocked-message=/);
 const disconnected=fixture({enabled:false});assert.equal(disconnected.flow.prepareRequest(koFixtures.empty_and_disconnected_preparation_attempts_show_a.prepare_request_text),false);assert.equal(disconnected.calls.length,0);assert.match(disconnected.notices.at(-1).message,new RegExp(koFixtures.empty_and_disconnected_preparation_attempts_show_a.pattern_2));
});
test('source checks refuse preparation and report the reason rather than silently dropping it',()=>{
 const f=fixture({source:true});f.source({busy:true,selection:null});
 assert.equal(f.flow.prepareRequest(koFixtures.source_checks_refuse_preparation_and_report_the.prepare_request_text),false);assert.equal(f.calls.length,0);assert.match(f.notices.at(-1).message,new RegExp(koFixtures.source_checks_refuse_preparation_and_report_the.pattern));
 f.source({busy:false,selection:{usable:false,source:'fixture',label:koFixtures.source_checks_refuse_preparation_and_report_the.label}});
 f.submit();assert.equal(f.calls.length,0);assert.match(f.notices.at(-1).message,new RegExp(koFixtures.source_checks_refuse_preparation_and_report_the.pattern_2));
});
test('missing consent and unvalidated blocks remain guarded when the shell is absent',()=>{
 const f=fixture();assert.equal(f.flow.prepareRequest(koFixtures.missing_consent_and_unvalidated_blocks_remain_guarded.prepare_request_text),true);f.emit(f.review);
 let html=f.flow.render({connected:true});assert.match(html,/id="prompt-run"[^>]*aria-disabled="true"/);
 assert.match(html,/data-blocked-selector="#prompt-accept-interpretation"/);
 f.click('[data-prompt-action]',{promptAction:'run'});assert.equal(f.calls.filter(c=>c[0]==='start').length,0);assert.match(f.notices.at(-1).message,new RegExp(koFixtures.missing_consent_and_unvalidated_blocks_remain_guarded.pattern));
 f.accept(true);f.graph.dirty=true;f.click('[data-prompt-action]',{promptAction:'run'});assert.match(f.notices.at(-1).message,new RegExp(koFixtures.missing_consent_and_unvalidated_blocks_remain_guarded.pattern_2));assert.equal(f.calls.filter(c=>c[0]==='start').length,0);
 f.graph.dirty=false;f.click('[data-prompt-action]',{promptAction:'run'});assert.equal(f.calls.filter(c=>c[0]==='start').length,1);
});
test('changed requests require another plan and busy state cannot send start',()=>{
 const f=fixture();f.flow.prepareRequest(koFixtures.changed_requests_require_another_plan_and_busy.prepare_request_text);f.emit(f.review);f.accept(true);
 f.flow.setRequest(koFixtures.changed_requests_require_another_plan_and_busy.set_request_text);f.click('[data-prompt-action]',{promptAction:'run'});assert.match(f.notices.at(-1).message,new RegExp(koFixtures.changed_requests_require_another_plan_and_busy.pattern));assert.equal(f.calls.filter(c=>c[0]==='start').length,0);
 f.emit({...f.review,active:true});f.click('[data-prompt-action]',{promptAction:'run'});assert.match(f.notices.at(-1).message,new RegExp(koFixtures.changed_requests_require_another_plan_and_busy.pattern_2));assert.equal(f.calls.filter(c=>c[0]==='start').length,0);
});
test('skipped stages show feedback, while reading blocks and monitoring remain available',()=>{
 const f=fixture();f.click('[data-prompt-step]',{promptStep:'3'});assert.match(f.notices.at(-1).message,new RegExp(koFixtures.skipped_stages_show_feedback_while_reading_blocks.pattern));assert.equal(f.calls.length,0);
 f.flow.prepareRequest(koFixtures.skipped_stages_show_feedback_while_reading_blocks.prepare_request_text);f.emit(f.review);const count=f.notices.length;
 f.click('[data-prompt-step]',{promptStep:'3'});assert.equal(f.notices.length,count);assert.equal(f.calls.filter(c=>c[0]==='start').length,0);
 f.emit({...f.review,phase:'running',active:true});f.click('[data-prompt-step]',{promptStep:'5'});assert.equal(f.context.location.hash,'monitor');assert.equal(f.notices.length,count);
});
