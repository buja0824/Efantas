'use strict';
const koFixtures = require('./fixtures/ko/models_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const clone=value=>JSON.parse(JSON.stringify(value));
function harness(){
  const events=new Map(),writes=[],requests=[],submissions=[],preferences={};let redraws=0;
  const main={addEventListener:(name,fn)=>events.set(name,fn),removeEventListener:(name,fn)=>{if(events.get(name)===fn)events.delete(name);},querySelector:()=>null};
  const context=vm.createContext({console,Intl,Date,fetch(){requests.push('fetch');throw Error('No network allowed.');},
    document:{documentElement:{lang:'ko'},querySelector:selector=>selector==='#main'?main:null,querySelectorAll:()=>[],dispatchEvent:event=>events.get(event.type)?.(event)},
    Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','models.js','graph-composer.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const platform={preferences:{get:(key,fallback)=>Object.hasOwn(preferences,key)?clone(preferences[key]):fallback,set:(key,value)=>{preferences[key]=clone(value);writes.push({key,value:clone(value)});}}};
  const controller=context.EfantasGraphComposer.create(platform,'https://device.example',()=>{redraws++;},value=>submissions.push(JSON.parse(value)));
  const click=(action,dataset={})=>{const node={dataset:{composer:action,...dataset}};events.get('click')?.({target:{closest:selector=>selector==='[data-composer]'?node:null}});};
  return {context,locale:context.EfantasLocale,models:context.EfantasModels,controller,events,writes,requests,submissions,preferences,click,redraws:()=>redraws};
}
function snapshotRaw(){return {cards:[
  {card_id:'cv-test',source:'local',family:'custom',task:'object-detection',license:'Apache-2.0',tier:'test_only',compat_ok:null,adapter:'custom',targets:{person:['person']},known_limits:[]},
  {card_id:'llm-test',source:'local',family:'gguf',task:'text-generation',license:'MIT',tier:'production',compat_ok:true}],
  chain:{device:'device-test',updated_at:'saved-at-test',chain_names:['detector'],chain:[{name:'detector',card_id:'cv-test',model:'cv-test',type:'detect',enabled:true,when:'always',target_types:[]}],layers:{report:{type:'llm',card_id:'llm-test',enabled:true}}},
  adapters:{supported:{custom:{role:'detect',needs:[],note:''}},layers:{detector:{family:'custom',unsupported:''}}},remote:{manifest:{layers:{}}},manifest_synced:true,job:{running:false}};}
function modelState(h,raw=snapshotRaw()){return {status:'ready',value:h.models.normalize(raw),selected:'cv-test',query:'',task:'',updatedAt:'2026-10-16T00:00:00Z'};}
function graphState(){return {phase:'review',loading:false,plan:{request:'request-test',revision:1,source:'source-test',llm:{report:'report-test'},composition:[{name:'detector',card:'org/cv-a',enabled:true}],
  graph:{note:'Metadata from the server.',nodes:[{name:'detector',label:'Detector metadata',kind:'detect',slot:'detector',editable:true,required:true,enabled:true,parameters:{conf_thresh:0,image_size:[640,640]},when:'always'}],
    palette:[{name:'detector',label:'Detector metadata',slot:'detector',cards:['org/cv-a','org/cv-b']},{name:'verifier',label:'Verifier metadata',slot:'verifier',cards:['org/verifier']}]}}};}

test('cached model cards and chain translate fixed labels and app fallbacks without rewriting metadata',()=>{
  const h=harness(),state=modelState(h),before=JSON.stringify(state);
  assert.match(h.models.render(state,'models',true),new RegExp(koFixtures.cached_model_cards_and_chain_translate_fixed.pattern));
  h.locale.setLanguage('en');
  const library=h.models.render(state,'models',true),chain=h.models.render(state,'chain',true);
  for(const html of [library,chain])assert.doesNotMatch(html,new RegExp(koFixtures.cached_model_cards_and_chain_translate_fixed.pattern_2));
  assert.match(library,/Object detection/);assert.match(library,/Testing only/);assert.match(library,/No compatibility check recorded/);assert.match(library,/Models: 2 \/ 2/);
  assert.match(chain,/No reason provided/);assert.match(chain,/Stages: 1/);assert.match(chain,/not confirm model loading or execution/);
  state.selected='llm-test';assert.match(h.models.render(state,'models',true),/Edge reporting sLLM/);
  state.selected='cv-test';assert.equal(JSON.stringify(state),before);
  h.locale.setLanguage('ko');assert.match(h.models.render(state,'chain',true),new RegExp(koFixtures.cached_model_cards_and_chain_translate_fixed.pattern_3));
  assert.deepEqual(h.requests,[]);assert.deepEqual(h.submissions,[]);assert.deepEqual(h.writes,[]);
});

test('known status enums translate but unknown task, license, roles, notes, limits and failure reasons remain escaped raw text',()=>{
  const h=harness(),raw=snapshotRaw(),original=koFixtures.known_status_enums_translate_but_unknown_task.original;
  raw.cards[0].task=original;raw.cards[0].license=original;raw.cards[0].known_limits=[original];raw.cards[0].targets={[original]:[original]};
  raw.chain.chain[0].role=original;raw.chain.chain[0].when=original;
  raw.adapters.supported.custom={role:original,needs:[original],note:original};raw.adapters.layers.detector.unsupported=koFixtures.known_status_enums_translate_but_unknown_task.unsupported;
  const state=modelState(h,raw),before=JSON.stringify(state);h.locale.setLanguage('en');
  for(const route of ['models','chain']){const html=h.models.render(state,route,true);assert.match(html,new RegExp(koFixtures.known_status_enums_translate_but_unknown_task.pattern));assert.doesNotMatch(html,/<raw>/);}
  assert.match(h.models.render(state,'chain',true),new RegExp(koFixtures.known_status_enums_translate_but_unknown_task.pattern_2));
  assert.equal(JSON.stringify(state),before);assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);
});

test('language changes preserve model selection and filters without another GET or preference write',()=>{
  const h=harness(),calls=[];let receive;
  const store=h.models.createStore({modelsReady:{connect:fn=>receive=fn,disconnect(){}},watchModels:value=>calls.push(value)});
  store.setVisible(true);receive(JSON.stringify({status:'ready',data:snapshotRaw(),receivedAt:'2026-10-16T00:00:00Z'}));store.filter('llm','text-generation');
  const before=JSON.stringify(store.snapshot());for(const lang of ['en','ko','en']){h.locale.setLanguage(lang);h.models.render(store.snapshot(),'models',true);}
  assert.equal(JSON.stringify(store.snapshot()),before);assert.deepEqual(calls,[true]);assert.deepEqual(h.writes,[]);assert.deepEqual(h.requests,[]);
});

test('all model loading, denied, stale, missing and invalid adapter states have English guidance without inventing success',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const status of ['loading','unsupported','denied','offline','invalid']){
    const state=modelState(h);state.status=status;const html=h.models.render(state,'models',false);assert.doesNotMatch(html,new RegExp(koFixtures.all_model_loading_denied_stale_missing_and.pattern));assert.match(html,/Check the server connection/);assert.match(html,/may be out of date/);
  }
  for(const adapters of [undefined,{supported:[],layers:{}},{supported:{},layers:{}}]){const raw=snapshotRaw();raw.adapters=adapters;const html=h.models.render(modelState(h,raw),'chain',true);assert.doesNotMatch(html,new RegExp(koFixtures.all_model_loading_denied_stale_missing_and.pattern_2));assert.doesNotMatch(html,/server check did not report/);}
  const state=modelState(h);state.value=null;for(const route of ['models','chain'])assert.doesNotMatch(h.models.render(state,route,true),new RegExp(koFixtures.all_model_loading_denied_stale_missing_and.pattern_2));
});

test('canvas language changes preserve the draft, selected model, open picker, positions and pending state without a command',()=>{
  const h=harness(),state=graphState();h.controller.render(state,'researcher');h.click('model-picker');h.click('add-picker');
  const before=JSON.stringify(h.controller.snapshot()),saved=JSON.stringify(h.preferences),writes=h.writes.length;
  h.locale.setLanguage('en');const html=h.controller.render(state,'researcher');
  assert.doesNotMatch(html.replace(koFixtures.canvas_language_changes_preserve_the_draft_selected.replace_text,''),new RegExp(koFixtures.canvas_language_changes_preserve_the_draft_selected.pattern));assert.match(html,/aria-expanded="true"/);assert.match(html,/data-composer-model="org\/cv-b"/);assert.match(html,/data-composer-add="verifier"/);assert.match(html,/Detection threshold/);assert.match(html,/Choose model \(2\)/);
  assert.equal(JSON.stringify(h.controller.snapshot()),before);assert.equal(JSON.stringify(h.preferences),saved);assert.equal(h.writes.length,writes);assert.deepEqual(h.submissions,[]);
  h.click('pick-model',{composerModel:'org/cv-b',slot:'detector'});assert.equal(h.controller.snapshot().rows[0].card,'org/cv-b');assert.equal(h.controller.dirty(),true);
  h.click('validate');assert.equal(h.submissions.length,1);const pending=JSON.stringify(h.controller.snapshot());const pendingWrites=h.writes.length;
  h.locale.setLanguage('ko');h.controller.render(state,'researcher');h.locale.setLanguage('en');assert.match(h.controller.render(state,'researcher'),/Checking the block configuration/);
  assert.equal(JSON.stringify(h.controller.snapshot()),pending);assert.equal(h.writes.length,pendingWrites);assert.equal(h.submissions.length,1);assert.deepEqual(h.requests,[]);
});

test('app preset statuses follow locale while identically worded server graph errors stay raw',()=>{
  const h=harness(),state=graphState();h.controller.render(state,'developer');h.click('save');
  assert.match(h.controller.render(state,'developer'),new RegExp(koFixtures.app_preset_statuses_follow_locale_while_identically.pattern));const writes=h.writes.length;
  h.locale.setLanguage('en');assert.match(h.controller.render(state,'developer'),/The preset is saved/);assert.equal(h.writes.length,writes);assert.equal(h.controller.dirty(),true);
  h.click('validate');state.graph_error=koFixtures.app_preset_statuses_follow_locale_while_identically.graph_error;h.controller.receive(state);
  assert.match(h.controller.render(state,'developer'),new RegExp(koFixtures.app_preset_statuses_follow_locale_while_identically.pattern_2));assert.equal(h.controller.snapshot().error,state.graph_error);assert.equal(h.submissions.length,1);
  h.click('recommended');assert.equal(h.controller.snapshot().error,'');h.click('load');assert.match(h.controller.render(state,'developer'),/block configuration/);
  assert.deepEqual(h.requests,[]);
});

test('raw graph labels, note, model identifiers and parameter values are escaped and retained in English',()=>{
  const h=harness(),state=graphState(),raw=koFixtures.raw_graph_labels_note_model_identifiers_and.raw;
  state.plan.graph.note=raw;state.plan.graph.nodes[0].label=raw;state.plan.graph.nodes[0].parameters.custom=raw;state.plan.composition[0].card=raw;state.plan.graph.palette[0].cards=[raw];
  const before=JSON.stringify(state);h.locale.setLanguage('en');const html=h.controller.render(state,'developer');
  assert.match(html,new RegExp(koFixtures.raw_graph_labels_note_model_identifiers_and.pattern));assert.doesNotMatch(html,/<raw>/);assert.match(html,/Model configuration draft/);assert.equal(JSON.stringify(state),before);assert.deepEqual(h.submissions,[]);assert.deepEqual(h.requests,[]);
});
