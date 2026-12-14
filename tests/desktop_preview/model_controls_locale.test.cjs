'use strict';
const koFixtures = require('./fixtures/ko/model_controls_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop'),plain=v=>JSON.parse(JSON.stringify(v)),visible=html=>html.replace(/<[^>]*>/g,'');
function signal(){const listeners=new Set();return{connect:fn=>listeners.add(fn),disconnect:fn=>listeners.delete(fn),emit:value=>listeners.forEach(fn=>fn(JSON.stringify(value)))};}
class Element{
  constructor(){this.events=new Map();this.nodes=new Map();this.open=false;this.html='';this.checked=false;this.disabled=false;}
  setAttribute(){} addEventListener(type,fn){this.events.set(type,fn);}removeEventListener(type){this.events.delete(type);}focus(){}remove(){}scrollIntoView(){}
  set innerHTML(value){this.html=value;this.nodes.clear();for(const m of value.matchAll(/<(?:input|button|p)[^>]*id="([^"]+)"[^>]*>/g)){const node=new Element();node.disabled=/\bdisabled\b/.test(m[0]);node.checked=/\bchecked\b/.test(m[0]);this.nodes.set('#'+m[1],node);}}
  get innerHTML(){return this.html;}querySelector(selector){if(!this.nodes.has(selector))this.nodes.set(selector,new Element());return this.nodes.get(selector);}showModal(){this.open=true;}close(){this.open=false;}
  fire(type,target){this.events.get(type)?.({target,preventDefault(){}});}
}
function harness(){
  const main=new Element(),dialogs=[],records=new Map(),writes=[],requests=[],events=new Map();let redraws=0;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],querySelector:selector=>selector==='#main'?main:null,createElement:()=>{const dialog=new Element();dialogs.push(dialog);return dialog;},body:{append(){}},addEventListener:(name,fn)=>events.set(name,fn),dispatchEvent:event=>events.get(event.type)?.(event)};
  const context=vm.createContext({document,console,Date,Intl,URL,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},fetch(){requests.push(['fetch']);throw Error('Locale rendering must not fetch.');}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','chain-controls.js','model-deploy.js','model-registration.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const preferences={get:(key,fallback)=>plain(records.has(key)?records.get(key):fallback),set:(key,value)=>{writes.push(['set',key,plain(value)]);records.set(key,plain(value));},getStored:key=>plain(records.get(key)??null),setStored:(key,value)=>{writes.push(['stored',key,plain(value)]);records.set(key,plain(value));}};
  const bridge={stateChanged:signal(),commandChanged:signal(),prepare:raw=>requests.push(['prepare',JSON.parse(raw)]),submit:value=>requests.push(['submit',value]),refresh:()=>requests.push(['refresh']),cancel:()=>requests.push(['cancel']),archiveLegacyDeployment:value=>requests.push(['archive',value]),deploySlots:JSON.stringify({matcher:{name:'matcher',label:'Matcher',families:['clip']}})};
  const click=action=>main.fire('click',{closest:()=>({dataset:{action}})});
  return{context,locale:context.EfantasLocale,chain:context.EfantasChainControls,deploy:context.EfantasModelDeploy,registration:context.EfantasModelRegistration,preferences,bridge,main,dialogs,writes,requests,records,click,redraw:()=>{redraws++;},redraws:()=>redraws};
}
function fixture(){
  const card={id:'hf:sample/new',family:'clip',tier:'production',source:'hf',compatible:null,extensions:{adapter:'clip'},deploySource:{family:'clip',known_limits:[]}};
  return{status:'ready',selected:card.id,value:{cards:[card],job:{running:false},deploySlots:{matcher:{}},layers:[{name:'matcher',type:'attribute',enabled:true,base:true,targets:[]},{name:'extra',type:'detect',enabled:true,base:false,targets:['parcel']}],editSource:{chain:['matcher','extra'],layers:{matcher:{card_id:'hf:sample/old'},extra:{card_id:'hf:sample/detect'}}},adapters:{status:'ready',supported:[{id:'clip',roles:['attribute'],role:'attribute',needs:['engine'],note:''}]}}};
}
function responseFor(request){return{request_id:request.request_id,status:'ready',received_at:'2026-10-16T00:00:00Z',message:'',result:{card_id:'hf:'+request.draft.name,exists:false,declared:{family:'declared'},resolved:{family:'clip'},candidate:{card_id:'hf:'+request.draft.name,family:'clip',task:'object-detection',license:'apache-2.0',adapter:'clip',known_limits:[],license_tier:'production',export_supported:true},compat:{ok:true},conflicts:[],missing:[],prepare_token:'review-token'}};}

test('chain editing, stale draft guidance, disabled controls and cached state localize without writes or commands',()=>{
  const h=harness(),value=fixture(),controller=h.chain.create(h.bridge,h.preferences,'https://device.example',()=>value,()=>true,h.redraw);
  const before=JSON.stringify(value);assert.match(controller.panel(),new RegExp(koFixtures.chain_editing_stale_draft_guidance_disabled_controls.pattern));h.locale.setLanguage('en');assert.doesNotMatch(visible(controller.panel()),new RegExp(koFixtures.chain_editing_stale_draft_guidance_disabled_controls.pattern_2));assert.match(controller.panel(),/Edit execution stages/);
  const cached=JSON.stringify(controller.snapshot());h.locale.setLanguage('ko');controller.panel();h.locale.setLanguage('en');controller.panel();assert.equal(JSON.stringify(controller.snapshot()),cached);assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);assert.equal(JSON.stringify(value),before);
  value.value.editSource.layers.extra.card_id='hf:sample/changed';const stale=controller.panel();assert.match(stale,/Your draft is retained/);assert.match(stale,/data-action="chain-review" disabled/);controller.destroy();
});

test('chain confirmation keeps opening language, checkbox consent and reviewed source while surrounding panels change language',()=>{
  const h=harness(),value=fixture(),controller=h.chain.create(h.bridge,h.preferences,'https://device.example',()=>value,()=>true,h.redraw);controller.panel();h.locale.setLanguage('en');h.click('chain-review');
  assert.equal(h.requests.length,1);assert.match(controller.panel(),/Reviewing changes before saving/);h.locale.setLanguage('ko');assert.match(controller.panel(),new RegExp(koFixtures.chain_confirmation_keeps_opening_language_checkbox_consent.pattern));
  const review={action:'set_layer',command:{name:'matcher'},source:plain(value.value.editSource),token:'review-token',chain:{before:['matcher'],after:['matcher']},changes:[{name:'matcher',field:'enabled',before:true,after:false}]};
  h.bridge.stateChanged.emit({outcome:'review',action:'set_layer',review});const dialog=h.dialogs[0];assert.match(dialog.innerHTML,new RegExp(koFixtures.chain_confirmation_keeps_opening_language_checkbox_consent.pattern_2));assert.equal(dialog.querySelector('#chain-save').disabled,true);
  dialog.querySelector('#chain-accept').checked=true;dialog.fire('change',{});assert.equal(dialog.querySelector('#chain-save').disabled,false);
  const pinned=dialog.innerHTML;h.locale.setLanguage('en');controller.panel();controller.sync();assert.equal(dialog.innerHTML,pinned);assert.equal(dialog.querySelector('#chain-accept').checked,true);assert.equal(h.requests.length,1);
  value.value.editSource.layers.matcher.card_id='changed';controller.sync();assert.equal(dialog.querySelector('#chain-save').disabled,true);dialog.fire('submit',{});assert.equal(h.requests.length,1);controller.destroy();
});

test('deployment reason predicates remain language independent, including default repair of an already selected model',()=>{
  const h=harness(),value=fixture(),card=value.value.cards[0],slot={name:'matcher',key:'matcher'};value.value.editSource.layers.matcher.card_id=card.id;
  const raw=h.deploy.reason(card,value.value,slot);h.locale.setLanguage('en');assert.equal(h.deploy.reason(card,value.value,slot),raw);assert.match(raw,/already configured/);assert.equal(h.deploy.reasonCode(card,value.value,slot),'same_model');h.locale.setLanguage('ko');assert.match(h.deploy.reason(card,value.value,slot,true),new RegExp(koFixtures.deployment_reason_predicates_remain_language_independent_including.pattern));h.locale.setLanguage('en');assert.match(h.deploy.reason(card,value.value,slot,true),/already configured/);
  const controller=h.deploy.create(h.bridge,h.preferences,'https://device.example',()=>value,()=>true,h.redraw);
  assert.equal(controller.reviewDefault(card.id,'matcher',false),false);assert.deepEqual(h.requests,[]);assert.equal(controller.reviewDefault(card.id,'matcher',true),true);assert.equal(h.requests.length,1);assert.equal(h.requests[0][1].setup_repair,true);
  const before=JSON.stringify(controller.snapshot()),requests=JSON.stringify(h.requests),writes=JSON.stringify(h.writes);assert.match(controller.statusPanel(),/Checking the default model/);h.locale.setLanguage('ko');controller.statusPanel();assert.equal(JSON.stringify(controller.snapshot()),before);assert.equal(JSON.stringify(h.requests),requests);assert.equal(JSON.stringify(h.writes),writes);controller.destroy();
});

test('deployment review preserves impact warnings, raw resource basis and limits, consent and source checks in either language',()=>{
  const h=harness(),value=fixture(),controller=h.deploy.create(h.bridge,h.preferences,'https://device.example',()=>value,()=>true,h.redraw);h.locale.setLanguage('en');assert.doesNotMatch(visible(controller.panel()),new RegExp(koFixtures.deployment_review_preserves_impact_warnings_raw_resource.pattern));h.click('deploy-review');assert.equal(h.requests.length,1);
  const raw=koFixtures.deployment_review_preserves_impact_warnings_raw_resource.raw,review={mode:'replace',device:'device',slot_label:'Matcher',command:{card:value.selected,layer:'matcher'},source:plain(value.value.editSource),card_source:plain(value.value.cards[0].deploySource),current:{card_id:'old'},resource_review:{low_mb:1024,high_mb:2048,unknown:['one'],risk:'high',basis:raw,note:raw},token:'review-token'};review.card_source.known_limits=[raw];value.value.cards[0].deploySource=plain(review.card_source);
  h.bridge.stateChanged.emit({outcome:'review',action:'deploy',review});const dialog=h.dialogs[0];assert.match(dialog.innerHTML,/Replace this model\?/);assert.match(dialog.innerHTML,/1 items of unknown size/);assert.match(dialog.innerHTML,/The current search may stop/);assert.match(dialog.innerHTML,new RegExp(koFixtures.deployment_review_preserves_impact_warnings_raw_resource.pattern_2));assert.doesNotMatch(dialog.innerHTML,/NaN|<script>/);assert.equal(dialog.querySelector('#deploy-confirm').disabled,true);
  dialog.querySelector('#deploy-accept').checked=true;dialog.fire('change',{});assert.equal(dialog.querySelector('#deploy-confirm').disabled,false);const pinned=dialog.innerHTML;h.locale.setLanguage('ko');controller.panel();controller.sync();assert.equal(dialog.innerHTML,pinned);assert.equal(h.requests.length,1);
  value.value.cards[0].deploySource.family='changed';controller.sync();assert.equal(dialog.querySelector('#deploy-confirm').disabled,true);dialog.fire('submit',{});assert.equal(h.requests.length,1);controller.destroy();
});

test('server chain and deployment status, progress, revisions and slot labels remain escaped raw text',()=>{
  for(const kind of ['chain','deploy']){const h=harness(),value=fixture(),raw=koFixtures.server_chain_and_deployment_status_progress_revisions.raw,controller=h[kind].create(h.bridge,h.preferences,'https://device.example',()=>value,()=>true,h.redraw);h.locale.setLanguage('en');
    h.bridge.stateChanged.emit({outcome:'unknown',action:'deploy',unresolved:true,busy:false,message:raw,saved_revision:raw,progress:[{t:raw,msg:raw}],app_message_key:'model_controls.'+(kind==='chain'?'chain.c040':'deploy.c061')});
    const html=kind==='chain'?controller.panel():controller.statusPanel();assert.match(html,new RegExp(koFixtures.server_chain_and_deployment_status_progress_revisions.pattern));assert.doesNotMatch(html,/<script>/);assert.equal(controller.snapshot().message,raw);controller.destroy();}
});

test('registration forms, local source, validation and locally generated saved messages repaint without changing draft storage',()=>{
  const h=harness(),value=fixture(),store=h.registration.createStore(h.preferences,'https://device.example',h.bridge,h.bridge);store.open();h.locale.setLanguage('en');assert.doesNotMatch(visible(h.registration.render(store.snapshot(),value,true)),new RegExp(koFixtures.registration_forms_local_source_validation_and_locally.pattern));
  for(const source of ['hf','ngc','local_training']){store.update('source',source);assert.doesNotMatch(visible(h.registration.render(store.snapshot(),value,true)),new RegExp(koFixtures.registration_forms_local_source_validation_and_locally.pattern));}
  store.update('source','hf');store.update('name','sample/new');store.update('family','clip');assert.equal(store.save(),true);const before=JSON.stringify(store.snapshot()),records=JSON.stringify([...h.records]),requests=JSON.stringify(h.requests),writes=h.writes.length;
  assert.match(h.registration.render(store.snapshot(),value,true),/The draft was saved in this app/);h.locale.setLanguage('ko');assert.match(h.registration.render(store.snapshot(),value,true),new RegExp(koFixtures.registration_forms_local_source_validation_and_locally.pattern_2));h.locale.setLanguage('en');h.registration.render(store.snapshot(),value,true);
  assert.equal(JSON.stringify(store.snapshot()),before);assert.equal(JSON.stringify([...h.records]),records);assert.equal(JSON.stringify(h.requests),requests);assert.equal(h.writes.length,writes);assert.equal(records.includes('app_message_key'),false);store.destroy();
});

test('registration preparation and consent survive locale changes but edits invalidate the token and never submit automatically',()=>{
  const h=harness(),value=fixture(),store=h.registration.createStore(h.preferences,'https://device.example',h.bridge,h.bridge);store.open();store.update('name','sample/new');h.locale.setLanguage('en');assert.equal(store.prepare(true),true);assert.match(h.registration.render(store.snapshot(),value,true),/Retrieving model source/);
  const result=responseFor(h.requests[0][1]);h.bridge.stateChanged.emit(result);assert.equal(store.review(true),true);const before=JSON.stringify(store.snapshot()),requests=JSON.stringify(h.requests);
  const html=h.registration.render(store.snapshot(),value,true);assert.match(html,/Register this model on the server\?/);assert.match(html,/Compare input, source, and proposed registration values/);assert.match(html,/do not establish model performance/);assert.doesNotMatch(visible(html),new RegExp(koFixtures.registration_preparation_and_consent_survive_locale_changes.pattern));
  h.locale.setLanguage('ko');h.registration.render(store.snapshot(),value,true);h.locale.setLanguage('en');assert.equal(JSON.stringify(store.snapshot()),before);assert.equal(JSON.stringify(h.requests),requests);assert.deepEqual(h.writes,[]);
  store.update('note','edited');assert.equal(store.snapshot().confirmation,null);assert.equal(store.submit(true),false);assert.equal(h.requests.some(([name])=>name==='submit'),false);store.destroy();
});

test('server registration explanations, comparison values, license strings and limitations stay verbatim and escaped',()=>{
  const h=harness(),value=fixture(),store=h.registration.createStore(h.preferences,'https://device.example',h.bridge,h.bridge);store.open();store.update('name','sample/new');store.prepare(true);const reply=responseFor(h.requests[0][1]),raw=koFixtures.server_registration_explanations_comparison_values_license_strings.raw;reply.message=raw;reply.app_message_key='model_controls.registration.c015';reply.result.candidate.license=raw;reply.result.candidate.known_limits=[raw];reply.result.missing=[{field:raw,why:raw}];reply.result.conflicts=[{field:raw,declared:raw,resolved:raw}];h.bridge.stateChanged.emit(reply);h.locale.setLanguage('en');const before=JSON.stringify(store.snapshot()),html=h.registration.render(store.snapshot(),value,true);assert.match(html,new RegExp(koFixtures.server_registration_explanations_comparison_values_license_strings.pattern));assert.doesNotMatch(html,/<script>/);assert.equal(store.snapshot().preparation.message,raw);assert.equal(store.snapshot().preparation.app_message_key,null);assert.equal(JSON.stringify(store.snapshot()),before);
  h.bridge.commandChanged.emit({outcome:'unknown',unresolved:true,busy:false,message:raw,app_message_key:'model_controls.registration.c016'});assert.match(h.registration.render(store.snapshot(),value,true),new RegExp(koFixtures.server_registration_explanations_comparison_values_license_strings.pattern));assert.equal(store.submit(true),false);store.destroy();
});
