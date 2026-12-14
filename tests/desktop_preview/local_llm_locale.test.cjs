'use strict';
const koFixtures = require('./fixtures/ko/local_llm_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop'),clone=value=>JSON.parse(JSON.stringify(value));
function harness(){
  const calls=[],context=vm.createContext({Intl,console,document:{documentElement:{lang:'ko'},querySelectorAll:()=>[],getElementById:()=>null,dispatchEvent(){}},Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},fetch(){calls.push(['fetch']);throw Error('No network access in presentation.');}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','local-llm.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const method=name=>(...args)=>calls.push([name,...args]);
  const bridge={install:method('install'),installVision:method('installVision'),remove:method('remove'),cancelInstall:method('cancel'),acknowledgeUnknown:method('acknowledge'),refresh:method('refresh'),watch:method('watch')};
  return {context,calls,bridge,locale:context.EfantasLocale,api:context.EfantasLocalLLM,controller:context.EfantasLocalLLM.create(bridge)};
}
const measured={device:'Test CPU / GPU',date:'2026-10-13',build:'b123',load_s:1.2,tokens_per_s:10,interpret:{passed:2,total:3,avg_s:62,failures:['Test request']},compat:{passed:2,total:3,date:'2026-10-13',purposes:{query_compile:{passed:1,total:2,failures:['Test request']}}}};
function model(){return {id:'fixture/model',title:'Fixture model',hf_id:'fixture/model',file:'model.gguf',size_mb:2000,license:'Apache-2.0',quant:'Q4',quantized_by:'Fixture',min_build:'b123',fit:{verdict:'gpu',disk_ok:true,disk_need_mb:3000,need_vram_mb:2500,need_ram_mb:3500,cv_reserve_mb:1000},measured:{...clone(measured),cpu:clone(measured)},vision:{supported:true,installed:false,size_mb:100,file:'mmproj.gguf',measured:{yes_precision:0.7,n:4}}};}
function state(){return {connection:'ready',can_write:true,busy:false,unresolved:false,overview:{mode:'pc_local',install_supported:true,server:{instance_id:'server'},hardware:{os:'Linux',arch:'x86_64',cpu_threads:8,ram_mb:16000,ram_available_mb:12000,disk_free_mb:40000,driver_cuda:'12',gpus:[{name:'Fixture GPU',vram_mb:8000,used_mb:2000,driver:'fixture'}]},runtime:{installed:{build:'b123'},tag:'b123',variant:'fixture',variant_why:'native reason',download_mb:50,license:'MIT'},recommended:{id:'fixture/model'},models:[model()]},job:null,lines:[],receipt:null,result:null};}
const controls=html=>[...html.matchAll(/<button[^>]+>/g)].map(row=>row[0]);
test('local model overview, fit, measurements, and controls resolve the current language on each render',()=>{
  const h=harness();
  for(const verdict of ['gpu','gpu_shared','cpu','too_big','unknown'])for(const mode of ['pc_local','remote_device','sample']){
    const value=state();value.overview.mode=mode;value.overview.models[0].fit.verdict=verdict;const before=JSON.stringify(value);h.controller.accept(value);
    h.locale.setLanguage('ko');const ko=h.controller.render(),snapshot=JSON.stringify(h.controller.snapshot());h.locale.setLanguage('en');const en=h.controller.render();
    assert.doesNotMatch(en,new RegExp(koFixtures.local_model_overview_fit_measurements_and_controls.pattern));assert.deepEqual(controls(en),controls(ko));assert.equal(JSON.stringify(h.controller.snapshot()),snapshot);assert.equal(JSON.stringify(value),before);
  }
  assert.equal(h.api.seconds(3.2),'3.2 s');assert.equal(h.api.seconds(61),'2 min');assert.equal(h.api.mb(null),'Not available');assert.deepEqual(h.calls,[]);
});
test('model names, paths, license, fit text, recommendation, native errors, and logs remain original escaped values',()=>{
  const h=harness(),value=state();h.locale.setLanguage('en');
  Object.assign(value.overview.models[0],{title:koFixtures.model_names_paths_license_fit_text_recommendation.title,license:koFixtures.model_names_paths_license_fit_text_recommendation.license,file:koFixtures.model_names_paths_license_fit_text_recommendation.file,note:koFixtures.model_names_paths_license_fit_text_recommendation.note});
  value.overview.models[0].fit.label=koFixtures.model_names_paths_license_fit_text_recommendation.label;
  value.overview.recommended.why=koFixtures.model_names_paths_license_fit_text_recommendation.why;
  value.message=koFixtures.model_names_paths_license_fit_text_recommendation.message;value.error={code:'response_invalid',message:koFixtures.model_names_paths_license_fit_text_recommendation.message_2,details:{reason:koFixtures.model_names_paths_license_fit_text_recommendation.reason}};
  value.job={kind:'local_llm',running:true,stage:'download',command_id:'cmd',progress:{pct:20,label:koFixtures.model_names_paths_license_fit_text_recommendation.label_2}};value.lines=[{t:'10:00',msg:koFixtures.model_names_paths_license_fit_text_recommendation.msg}];
  const before=JSON.stringify(value);h.controller.accept(value);const html=h.controller.render();
  for(const text of [koFixtures.model_names_paths_license_fit_text_recommendation.text,koFixtures.model_names_paths_license_fit_text_recommendation.text_2,koFixtures.model_names_paths_license_fit_text_recommendation.text_3,koFixtures.model_names_paths_license_fit_text_recommendation.text_4,koFixtures.model_names_paths_license_fit_text_recommendation.text_5,koFixtures.model_names_paths_license_fit_text_recommendation.text_6,koFixtures.model_names_paths_license_fit_text_recommendation.text_7,koFixtures.model_names_paths_license_fit_text_recommendation.text_8,koFixtures.model_names_paths_license_fit_text_recommendation.text_9,koFixtures.model_names_paths_license_fit_text_recommendation.text_10,koFixtures.model_names_paths_license_fit_text_recommendation.text_11])assert.ok(html.includes(text),text);
  assert.doesNotMatch(html,/<script|<img|<b>/);assert.equal(JSON.stringify(value),before);assert.deepEqual(h.calls,[]);
});
test('installation stage changes keep percentages, cancellation permissions, and original quick-check text',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const stage of ['runtime','download','verify','restart','record','commit']){
    const value={...state(),can_cancel:stage!=='commit',job:{kind:'local_llm',running:true,stage,command_id:'cmd',progress:{pct:35,rate_mb_s:2,eta_s:63,done_mb:35,total_mb:100}}};h.controller.accept(value);const snapshot=JSON.stringify(h.controller.snapshot()),html=h.controller.render();assert.doesNotMatch(html,new RegExp(koFixtures.installation_stage_changes_keep_percentages_cancellation_permissions.pattern));assert.equal(JSON.stringify(h.controller.snapshot()),snapshot);if(['runtime','download'].includes(stage))assert.match(html,/value="35"/);else assert.doesNotMatch(html,/value="35"/);if(stage==='commit')assert.match(html,/data-local-llm="cancel" disabled/);
  }
  const value={...state(),receipt:{state:'done'},result:{title:koFixtures.installation_stage_changes_keep_percentages_cancellation_permissions.title,license:'MIT',quick_check:{passed:1,total:2,rows:[{pass:false,text:koFixtures.installation_stage_changes_keep_percentages_cancellation_permissions.text,seconds:3,why:koFixtures.installation_stage_changes_keep_percentages_cancellation_permissions.why}]}}};h.controller.accept(value);const html=h.controller.render();assert.match(html,/Installation complete/);assert.match(html,/some interpretation checks failed/);assert.match(html,new RegExp(koFixtures.installation_stage_changes_keep_percentages_cancellation_permissions.pattern_2));assert.match(html,new RegExp(koFixtures.installation_stage_changes_keep_percentages_cancellation_permissions.pattern_3));assert.deepEqual(h.calls,[]);
});
test('language changes preserve model preparation, removal, and uncertain-result guards',()=>{
  const h=harness();
  for(const changes of [{can_write:false},{busy:true},{unresolved:true},{overview:{...state().overview,mode:'sample'}},{job:{kind:'local_llm',running:true}},{overview:{...state().overview,models:[{...model(),fit:{verdict:'too_big',disk_ok:true}}]}},{overview:{...state().overview,models:[{...model(),fit:{verdict:'gpu',disk_ok:false}}]}}]){
    h.controller.accept({...state(),...changes});h.locale.setLanguage('ko');const before=JSON.stringify(h.controller.snapshot());h.locale.setLanguage('en');h.controller.render();h.controller.action('install','fixture/model');h.controller.action('vision','fixture/model');h.controller.action('remove','fixture/model');assert.equal(JSON.stringify(h.controller.snapshot()),before);assert.deepEqual(h.calls,[]);
  }
  h.controller.accept(state());h.controller.action('install','fixture/model');assert.deepEqual(h.calls,[['install','fixture/model']]);
  h.calls.length=0;h.controller.accept({...state(),unresolved:true});h.locale.setLanguage('ko');h.locale.setLanguage('en');h.controller.render();assert.deepEqual(h.calls,[]);h.controller.action('acknowledge');assert.deepEqual(h.calls,[['acknowledge']]);
});
test('app-produced errors translate on render while identical native error envelopes remain original',()=>{
  const h=harness();h.controller.accept(state());h.controller.accept('{invalid');const ko=JSON.stringify(h.controller.snapshot());h.locale.setLanguage('en');assert.match(h.controller.render(),/The local LLM state could not be read/);assert.equal(JSON.stringify(h.controller.snapshot()),ko);
  const native={...state(),error:{code:'response_invalid',message:koFixtures.app_produced_errors_translate_on_render_while.message}};h.controller.accept(native);assert.match(h.controller.render(),new RegExp(koFixtures.app_produced_errors_translate_on_render_while.pattern));assert.equal(h.controller.snapshot().error.message,native.error.message);assert.deepEqual(h.calls,[]);
});
test('removal space and restoration outcomes remain distinct across languages',()=>{
  const h=harness();h.locale.setLanguage('en');const zero={...state(),removal:{id:'fixture/model',freed_mb:0,links_removed:[koFixtures.removal_space_and_restoration_outcomes_remain_distinct.links_removed_text]}};h.controller.accept(zero);assert.match(h.controller.render(),/Removal reclaimed 0 MB/);assert.match(h.controller.render(),new RegExp(koFixtures.removal_space_and_restoration_outcomes_remain_distinct.pattern));
  for(const [restored,pattern] of [[true,/confirmed restoration/],[false,/could not be restored/],['not_needed',/restoration was unnecessary/],['no_previous',/no previous model/],[undefined,/restoration.*unconfirmed/i]]){
    const value={...state(),receipt:{state:'failed',restored_previous:restored,error:koFixtures.removal_space_and_restoration_outcomes_remain_distinct.error,active_model:{configured:koFixtures.removal_space_and_restoration_outcomes_remain_distinct.configured,running:koFixtures.removal_space_and_restoration_outcomes_remain_distinct.running}}};h.controller.accept(value);const before=JSON.stringify(h.controller.snapshot());assert.match(h.controller.render(),pattern);h.locale.setLanguage('ko');h.controller.render();h.locale.setLanguage('en');assert.equal(JSON.stringify(h.controller.snapshot()),before);
  }
  assert.deepEqual(h.calls,[]);
});

test('unknown-model rejection has a localized action and a single unchanged diagnostic code',()=>{
  const h=harness(),value={...state(),receipt:{state:'rejected',reason:'unknown_model'}},before=JSON.stringify(value);
  h.controller.accept(value);h.locale.setLanguage('ko');const ko=h.controller.render();
  assert.match(ko,new RegExp(koFixtures.unknown_model_rejection_has_a_localized_action.pattern));assert.equal((ko.match(/unknown_model/g)||[]).length,1);
  h.locale.setLanguage('en');const en=h.controller.render();assert.match(en,/selected model is not available on this server/i);assert.equal((en.match(/unknown_model/g)||[]).length,1);
  assert.equal(JSON.stringify(value),before);assert.equal(h.controller.snapshot().receipt.reason,'unknown_model');assert.deepEqual(h.calls,[]);
});
