'use strict';
const koFixtures = require('./fixtures/ko/local_progress.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const calls=[],context=vm.createContext({Intl,console,document:{documentElement:{lang:'ko'},querySelectorAll:()=>[],getElementById:()=>null,dispatchEvent(){}},Event:class{},MutationObserver:class{observe(){}disconnect(){}},fetch(){throw Error('Presentation must not use the network');}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','local-llm.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const bridge=Object.fromEntries(['install','remove','installVision','cancelInstall','acknowledgeUnknown','refresh','watch'].map(name=>[name,(...args)=>calls.push([name,...args])]));
  return {api:context.EfantasLocalLLM,locale:context.EfantasLocale,controller:context.EfantasLocalLLM.create(bridge),calls};
}
function packet(code,raw,values={}){return {connection:'ready',message:raw,message_presentation:{key:'local_models.progress.'+code,source:raw,values}};}

test('known app progress follows current renderer language while state remains original',()=>{
  const h=harness(),state=packet('installing',koFixtures.known_app_progress_follows_current_renderer_language.packet_text);
  h.controller.accept(state);const original=JSON.stringify(h.controller.snapshot());
  h.locale.setLanguage('ko');assert.match(h.controller.render(),new RegExp(koFixtures.known_app_progress_follows_current_renderer_language.pattern));
  h.locale.setLanguage('en');assert.match(h.controller.render(),/The server is installing the model\./);
  h.locale.setLanguage('ko');assert.match(h.controller.render(),new RegExp(koFixtures.known_app_progress_follows_current_renderer_language.pattern));
  assert.equal(JSON.stringify(h.controller.snapshot()),original);assert.deepEqual(h.calls,[]);
});

test('zero, decimal and scientific removal amounts retain numeric provenance',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const [value,source] of [[0,'0'],[0,'0.0'],[1.25,'1.25'],[1e-7,'1e-07']]){
    const state=packet('removed',`${koFixtures.zero_decimal_and_scientific_removal_amounts_retain.template_prefix}${source} MB.`,{freed_mb:value});
    assert.match(h.api.progressMessage(state),/Model removed\. Actual space freed:/);
  }
  for(const value of ['3',true,-1,Infinity,NaN,null]){
    const state=packet('removed',koFixtures.zero_decimal_and_scientific_removal_amounts_retain.packet_text,{freed_mb:value});
    assert.equal(h.api.progressMessage(state),state.message);
  }
  const mismatch=packet('removed',koFixtures.zero_decimal_and_scientific_removal_amounts_retain.packet_text,{freed_mb:4});
  assert.equal(h.api.progressMessage(mismatch),mismatch.message);assert.deepEqual(h.calls,[]);
});

test('missing, stale, malformed and unknown presentation metadata leaves raw text exact',()=>{
  const h=harness();h.locale.setLanguage('en');const good=packet('installing',koFixtures.missing_stale_malformed_and_unknown_presentation_metadata.packet_text);
  for(const changed of [
    {message_presentation:null},
    {message_presentation:{...good.message_presentation,key:'local_models.progress.future'}},
    {message_presentation:{...good.message_presentation,source:koFixtures.missing_stale_malformed_and_unknown_presentation_metadata.source}},
    {message_presentation:{...good.message_presentation,values:{unexpected:true}}},
    {message_presentation:{...good.message_presentation,values:[]}},
    {message:koFixtures.missing_stale_malformed_and_unknown_presentation_metadata.message},
    {error:{code:'server_error',message:koFixtures.missing_stale_malformed_and_unknown_presentation_metadata.message_2}}
  ]){
    const value={...good,...changed},before=JSON.stringify(value);
    assert.equal(h.api.progressMessage(value),value.message);assert.equal(JSON.stringify(value),before);
  }
  assert.deepEqual(h.calls,[]);
});

test('raw server errors, state, logs and details preserve dashes and remain escaped',()=>{
  const h=harness();h.locale.setLanguage('en');const original=koFixtures.raw_server_errors_state_logs_and_details.original;
  h.controller.accept({...packet('installing',original),error:{code:'original_error',message:original,details:{reason:original}},job:{kind:'local_llm',running:true,stage:'download'},lines:[{t:'10:00',msg:original}]});
  const before=JSON.stringify(h.controller.snapshot()),html=h.controller.render();
  assert.ok(html.includes(koFixtures.raw_server_errors_state_logs_and_details.includes_text));
  assert.match(html,new RegExp(koFixtures.raw_server_errors_state_logs_and_details.pattern));
  const outcome=h.api.renderResult({receipt:{state:'failed',error:original}});
  assert.ok(outcome.includes(koFixtures.raw_server_errors_state_logs_and_details.includes_text));
  assert.doesNotMatch(html,/<value>/);assert.equal(JSON.stringify(h.controller.snapshot()),before);assert.deepEqual(h.calls,[]);
});

test('progress rendering leaves write, unresolved receipt and cancellation guards unchanged',()=>{
  const h=harness(),state={...packet('installing',koFixtures.progress_rendering_leaves_write_unresolved_receipt_and.packet_text),busy:true,can_write:false,unresolved:true,can_cancel:false,job:{kind:'local_llm',running:true,stage:'commit'},overview:{mode:'sample',install_supported:false,models:[{id:'fixture',active:false,installed:true,fit:{verdict:'cpu',disk_ok:true}}]}};
  h.controller.accept(state);const before=JSON.stringify(h.controller.snapshot());
  for(const language of ['ko','en']){h.locale.setLanguage(language);h.controller.render();for(const name of ['install','remove','vision','cancel','acknowledge'])h.controller.action(name,'fixture');}
  assert.equal(JSON.stringify(h.controller.snapshot()),before);assert.deepEqual(h.calls,[]);
});
