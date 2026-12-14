'use strict';
const koFixtures = require('./fixtures/ko/sllm_preparation_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
async function harness(){
  const handlers=new Map(),calls=[];let receive;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],addEventListener(name,fn){handlers.set(name,[...(handlers.get(name)||[]),fn]);},dispatchEvent(event){for(const fn of handlers.get(event.type)||[])fn(event);}};
  const bridge={stateChanged:{connect(fn){receive=fn;}},...Object.fromEntries(['refresh','prepare','reviewPolicy','applyPolicy','dismissReview','cancel'].map(name=>[name,(...args)=>calls.push([name,...args])]))};
  const root=vm.createContext({document,Intl,console,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},EfantasPlatform:{ready:Promise.resolve(),sllmApi:bridge},EfantasLLMSetup:{snapshot:()=>({server:{profile:'local',message:koFixtures.shared.message}})}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','sllm-preparation.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  await Promise.resolve();assert.deepEqual(calls,[['refresh']]);calls.length=0;
  return {root,calls,locale:root.EfantasLocale,ui:root.EfantasSllmPreparation,accept:packet=>receive(JSON.stringify(packet))};
}
const settings=()=>({ready:true,sllm_preferences:{request_server:'on_demand',analysis_device:'manual',idle_minutes:0}});
const policy=()=>({request_server:{mode:'on_demand',idle_minutes:0},analysis_device:{mode:'manual',idle_minutes:0}});
const runtime=()=>({supported:true,fresh:true,allow_policy:true,allow_prepare:true,policy_matches:false,snapshot:{same_runtime:true,policy:policy(),targets:{request_server:{state:'ready',model_matches:true,model:koFixtures.shared.model,consumers:0},analysis_device:{state:'loading',model:'device-model',consumers:2,job:{state:'loading'}}}},review:{origin:'https://server.example',instance_id:'synthetic-server',before:policy(),after:policy()}});
test('automatic preparation labels, review and progress switch KO/EN without changing state or invoking actions',async()=>{
  const h=await harness(),packet=runtime();h.accept(packet);
  const before=JSON.stringify(h.ui.snapshot()),ko=h.ui.render(settings(),true);
  assert.match(ko,new RegExp(koFixtures.automatic_preparation_labels_review_and_progress_switch.pattern));h.locale.setLanguage('en');
  const en=h.ui.render(settings(),true);
  for(const text of ['Local LLM preparation','Request interpretation server','Analysis device local LLM','Prepare when needed','Start manually','Keep running','Active tasks: 0','Apply these changes to the server?','Confirm and apply',koFixtures.automatic_preparation_labels_review_and_progress_switch.text])assert.ok(en.includes(text),text);
  assert.match(h.ui.progress(),/Local LLM preparation status/);assert.doesNotMatch(en,/<img>/);
  assert.equal(JSON.stringify(h.ui.snapshot()),before);assert.deepEqual(h.calls,[]);
});
test('server errors and local status notes remain literal even when they resemble translatable app copy',async()=>{
  const h=await harness(),packet=runtime();packet.message=koFixtures.server_errors_and_local_status_notes_remain.message;packet.snapshot.targets.request_server.error={action:koFixtures.server_errors_and_local_status_notes_remain.action};h.accept(packet);h.locale.setLanguage('en');
  const html=h.ui.render(settings(),true);assert.ok(html.includes(koFixtures.server_errors_and_local_status_notes_remain.includes_text));assert.ok(html.includes(koFixtures.server_errors_and_local_status_notes_remain.includes_text_2));assert.doesNotMatch(html,/<script>|<img>/);assert.deepEqual(h.calls,[]);
});
test('busy, pending, read-only and browser controls retain guards after language changes',async()=>{
  const h=await harness();h.locale.setLanguage('en');
  for(const patch of [{busy:true},{checking:true},{allow_prepare:false,allow_policy:false},{pending:{job_id:'fixture-job',cancel_sent:true}}]){
    h.accept({...runtime(),...patch});const before=JSON.stringify(h.ui.snapshot()),html=h.ui.render(settings(),true);
    assert.match(html,/data-sllm-prepare="request_server" disabled/);assert.match(html,/data-sllm-action="review" disabled/);assert.equal(JSON.stringify(h.ui.snapshot()),before);
  }
  const html=h.ui.render({...settings(),pending:true},false);assert.match(html,/<fieldset disabled>/);assert.match(html,/Save preparation preferences in the desktop app/);assert.deepEqual(h.calls,[]);
});
test('only explicit review, preparation, apply and cancellation clicks invoke their existing bridge methods',async()=>{
  const h=await harness();h.accept(runtime());h.locale.setLanguage('en');h.ui.render(settings(),true);assert.deepEqual(h.calls,[]);
  const dispatch=target=>h.root.document.dispatchEvent({type:'click',target:{closest(selector){return selector==='[data-sllm-action]'?{dataset:{sllmAction:target}}:null;}}});
  dispatch('review');dispatch('apply');dispatch('dismiss');dispatch('cancel');
  h.root.document.dispatchEvent({type:'click',target:{closest(selector){return selector==='[data-sllm-prepare]'?{dataset:{sllmPrepare:'analysis_device'}}:null;}}});
  assert.deepEqual(h.calls,[['reviewPolicy'],['applyPolicy'],['dismissReview'],['cancel'],['prepare','analysis_device']]);
});
test('unknown or stale runtime never claims readiness and sample observations never become real model evidence',async()=>{
  const h=await harness();h.locale.setLanguage('en');h.accept({supported:false,fresh:false});assert.equal(h.ui.progress(),'');assert.match(h.ui.render(settings(),true),/Automatic preparation is unavailable/);
  const rows=h.ui.observations({profile:'sample',local_sllm:{ready:true}},{fresh:false,edge_llm:{observed:{up:true}}});assert.match(rows[0].status,/sample server does not use a real local LLM/);assert.match(rows[1].status,/has not been checked/);assert.deepEqual(h.calls,[]);
});
