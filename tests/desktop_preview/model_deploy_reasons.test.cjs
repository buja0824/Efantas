'use strict';
const koFixtures = require('./fixtures/ko/model_deploy_reasons.test.json');
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const directory=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const originalSource=fs.readFileSync(path.join(directory,'model-deploy.js'),'utf8');
const plain=value=>JSON.parse(JSON.stringify(value));
const sameModelCopy='The same model is already configured in this stage.';
function signal(){const listeners=new Set();return{connect:fn=>listeners.add(fn),disconnect:fn=>listeners.delete(fn),emit:value=>listeners.forEach(fn=>fn(JSON.stringify(value)))};}
class Element{
  constructor(){this.events=new Map();this.nodes=new Map();this.checked=false;this.disabled=false;this.open=false;}
  setAttribute(){}addEventListener(name,callback){this.events.set(name,callback);}removeEventListener(name){this.events.delete(name);}remove(){}focus(){}scrollIntoView(){}
  querySelector(name){if(!this.nodes.has(name))this.nodes.set(name,new Element());return this.nodes.get(name);}
  showModal(){this.open=true;}close(){this.open=false;}
}
function fixture(current={card_id:'hf:fixture/matcher'}){
  const card={id:'hf:fixture/matcher',family:'clip',source:'hf',tier:'production',compatible:null,extensions:{adapter:'clip'},deploySource:{family:'clip',known_limits:['Server supplied <script>&']}};
  return{status:'ready',selected:card.id,value:{cards:[card],job:{running:false},deploySlots:{matcher:{},verifier:{}},editSource:{layers:{attribute_matcher:current,verifier:current}},adapters:{status:'ready',supported:[]}}};
}
function harness(source=originalSource,language='ko',value=fixture()){
  const main=new Element(),requests=[],writes=[],listeners=new Map(),dialogs=[];let connected=true,permission=true;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],querySelector:selector=>selector==='#main'?main:null,createElement:()=>{const element=new Element();dialogs.push(element);return element;},body:{append(){}},addEventListener:(name,callback)=>listeners.set(name,callback),dispatchEvent:event=>listeners.get(event.type)?.(event)};
  const context=vm.createContext({document,console,Date,Intl,URL,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},EfantasCompatibility:{snapshot:()=>({target:{permissions:{deploy:permission}}})}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'])vm.runInContext(fs.readFileSync(path.join(directory,file),'utf8'),context,{filename:file});
  vm.runInContext(source,context,{filename:'model-deploy.js'});
  const bridge={stateChanged:signal(),deploySlots:JSON.stringify({matcher:{name:'attribute_matcher',families:['clip'],label:'Matcher'},verifier:{name:'verifier',families:['clip'],label:'Verifier'},detector:{name:'detector',families:['rtdetr','owlvit'],label:'Detector'},detector2:{name:'detector2',families:['rtdetr','owlvit'],label:'Extra detector'}}),prepare:raw=>requests.push(JSON.parse(raw)),refresh:()=>requests.push('refresh'),submit:token=>requests.push(['submit',token])};
  const preferences={get:(name,fallback)=>fallback,set:(name,value)=>writes.push([name,value])};
  context.EfantasLocale.setLanguage(language);
  const controller=context.EfantasModelDeploy.create(bridge,preferences,'https://device.example',()=>value,()=>connected,()=>{});
  return{ui:context.EfantasModelDeploy,locale:context.EfantasLocale,controller,value,bridge,requests,writes,dialog:dialogs[0],setConnected:next=>connected=next,setPermission:next=>permission=next};
}
const matcher={key:'matcher',name:'attribute_matcher'},card=fixture().value.cards[0];

test('ordered app blockers stay typed while existing display messages are preserved',()=>{
  const h=harness(),value=h.value.value;
  const cases=[
    [null,value,matcher,'configuration_missing',koFixtures.ordered_app_blockers_stay_typed_while_existing.cases_text],
    [card,value,null,'slot_unsupported',koFixtures.ordered_app_blockers_stay_typed_while_existing.cases_text_2],
    [{...card,tier:'blocked'},value,matcher,'policy_not_production',koFixtures.ordered_app_blockers_stay_typed_while_existing.cases_text_3],
    [{...card,compatible:false},value,matcher,'model_incompatible',koFixtures.ordered_app_blockers_stay_typed_while_existing.cases_text_4],
    [{...card,extensions:{}},value,matcher,'adapter_missing',koFixtures.ordered_app_blockers_stay_typed_while_existing.cases_text_5],
    [card,value,matcher,'same_model',koFixtures.ordered_app_blockers_stay_typed_while_existing.cases_text_6]
  ];
  for(const [selected,state,slot,code,message] of cases){assert.equal(h.ui.reasonCode(selected,state,slot),code);assert.equal(h.ui.reason(selected,state,slot,true),message);}
  const owl={...card,family:'owlvit'},open={editSource:{layers:{detector:{open_vocab:true}}}};
  assert.equal(h.ui.reasonCode(owl,open,{key:'detector2',name:'detector2'}),'open_detector_already_present');
  assert.match(h.ui.reason(owl,open,{key:'detector2',name:'detector2'},true),new RegExp(koFixtures.ordered_app_blockers_stay_typed_while_existing.pattern));
  assert.equal(h.ui.reasonCode(card,{editSource:{layers:{}}},matcher),'');
  assert.equal(h.ui.reason(card,{editSource:{layers:{}}},matcher),'');
  assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);h.controller.destroy();
});

test('same-model matcher repair survives KO/EN and an edited fallback without changing the command',()=>{
  for(const language of ['ko','en'])for(const copy of [sameModelCopy,'The selected model is already installed in this stage.'])for(const current of [{card_id:card.id},{hf_id:'fixture/matcher'}]){
    const source=originalSource.replace(sameModelCopy,copy),h=harness(source,language,fixture(current));
    const before=JSON.stringify(h.value);
    assert.equal(h.ui.reasonCode(h.value.value.cards[0],h.value.value,matcher),'same_model');
    assert.equal(h.ui.reason(h.value.value.cards[0],h.value.value,matcher),copy);
    assert.equal(h.controller.reviewDefault(card.id,'matcher',false),false);
    assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);
    h.locale.setLanguage(language==='ko'?'en':'ko');h.controller.panel();
    assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);
    assert.equal(h.controller.reviewDefault(card.id,'matcher',true),true);
    assert.deepEqual(plain(h.requests),[{action:'deploy',card:card.id,layer:'matcher',source:plain(h.value.value.editSource),card_source:plain(h.value.value.cards[0].deploySource),setup_repair:true}]);
    assert.equal(JSON.stringify(h.value),before);h.controller.destroy();
  }
});

test('same-card identity and even a misleading same-model message never bypass earlier blockers',()=>{
  const source=originalSource.replace("The card's import policy does not allow device deployment.",'Same model: blocked by policy.');
  for(const language of ['ko','en'])for(const [patch,expected] of [[{tier:'blocked'},'policy_not_production'],[{compatible:false},'model_incompatible'],[{extensions:{}},'adapter_missing']]){
    const value=fixture();Object.assign(value.value.cards[0],patch);const h=harness(source,language,value);
    assert.equal(h.ui.reasonCode(value.value.cards[0],value.value,matcher),expected);
    assert.equal(h.controller.reviewDefault(card.id,'matcher',true),false);
    assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);h.controller.destroy();
  }
});

test('repair exception remains restricted to matcher with all readiness, selection and permission guards',()=>{
  const cases=[
    h=>{h.value.value.job.running=true;},h=>{h.value.status='loading';},h=>{h.setConnected(false);},h=>{h.setPermission(false);},
    h=>{h.value.selected='hf:fixture/other';},h=>{h.bridge.stateChanged.emit({outcome:'unknown',unresolved:true,busy:false,message:koFixtures.repair_exception_remains_restricted_to_matcher_with.message});}
  ];
  for(const change of cases){const h=harness();change(h);assert.equal(h.controller.reviewDefault(card.id,'matcher',true),false);assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);h.controller.destroy();}
  const h=harness();assert.equal(h.controller.reviewDefault(card.id,'verifier',true),false);assert.deepEqual(h.requests,[]);h.controller.destroy();
});

test('server wording remains raw and escaped and cannot supply an app blocker code',()=>{
  const h=harness(),raw=koFixtures.server_wording_remains_raw_and_escaped_and.raw;
  h.bridge.stateChanged.emit({outcome:'unknown',action:'deploy',unresolved:true,busy:false,message:raw,reason_code:'same_model'});
  h.locale.setLanguage('en');const html=h.controller.statusPanel();
  assert.match(html,new RegExp(koFixtures.server_wording_remains_raw_and_escaped_and.pattern));assert.doesNotMatch(html,/<script>/);
  assert.equal(h.controller.snapshot().message,raw);assert.equal(h.controller.reviewDefault(card.id,'matcher',true),false);
  assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);h.controller.destroy();
});

function detectorFixture(){
  const value=fixture();const selected=value.value.cards[0];
  Object.assign(selected,{id:'hf:fixture/detector',family:'rtdetr',extensions:{adapter:'rtdetr'},deploySource:{family:'rtdetr',license:'Apache-2.0 <raw>',provenance:{revision:'a'.repeat(40)},known_limits:[]}});
  value.selected=selected.id;value.value.deploySlots={detector:{}};value.value.editSource={layers:{detector:{card_id:selected.id,engine:'missing.engine'}}};return value;
}

test('same detector engine repair is explicit across languages and cannot bypass any preexisting policy guard',()=>{
  for(const language of ['ko','en']){
    const h=harness(originalSource,language,detectorFixture()),id=h.value.selected,before=JSON.stringify(h.value);
    assert.equal(h.controller.reviewDefault(id,'detector',false),false);assert.deepEqual(h.requests,[]);
    assert.equal(h.controller.reviewDefault(id,'detector',true),true);
    assert.equal(h.requests.length,1);assert.equal(h.requests[0].setup_repair,true);assert.equal(h.requests[0].layer,'detector');
    assert.equal(JSON.stringify(h.value),before);assert.ok(!h.dialog.open);assert.ok(!h.requests.some(v=>Array.isArray(v)&&v[0]==='submit'));h.controller.destroy();
  }
  const cases=[h=>h.setPermission(false),h=>h.setConnected(false),h=>h.value.status='loading',h=>h.value.value.job.running=true,
    h=>h.value.value.cards[0].tier='blocked',h=>h.value.value.cards[0].compatible=false,h=>h.value.value.cards[0].extensions={},
    h=>h.value.selected='hf:other',h=>h.value.value.deploySlots={},h=>h.bridge.stateChanged.emit({outcome:'unknown',unresolved:true})];
  for(const mutate of cases){const h=harness(originalSource,'en',detectorFixture());mutate(h);assert.equal(h.controller.reviewDefault('hf:fixture/detector','detector',true),false);assert.deepEqual(h.requests,[]);h.controller.destroy();}
  for(const invalid of ['true',1,null]){const h=harness(originalSource,'ko',detectorFixture());assert.equal(h.controller.reviewDefault(h.value.selected,'detector',invalid),false);assert.deepEqual(h.requests,[]);h.controller.destroy();}
});

test('detector repair shows bound license and revision and waits for the real confirmation checkbox',()=>{
  const h=harness(originalSource,'en',detectorFixture()),card=h.value.value.cards[0];
  try{
    assert.equal(h.controller.reviewDefault(card.id,'detector',true),true);
    const review={token:'reviewed-token',mode:'repair',command:{layer:'detector',card:card.id},source:h.value.value.editSource,card_source:card.deploySource,current:{card_id:card.id},slot_label:'Detector'};
    h.bridge.stateChanged.emit({outcome:'review',action:'deploy',review});
    assert.ok(h.dialog.open);assert.ok(h.dialog.querySelector('#deploy-confirm').disabled);
    assert.match(h.dialog.innerHTML,/License/);assert.match(h.dialog.innerHTML,/Apache-2.0 &lt;raw&gt;/);assert.match(h.dialog.innerHTML,new RegExp('a'.repeat(40)));
    assert.match(h.dialog.innerHTML,/same detector engine/i);assert.ok(!h.requests.some(v=>Array.isArray(v)&&v[0]==='submit'));
    h.dialog.events.get('submit')({preventDefault(){}});assert.equal(h.requests.length,1);
    h.dialog.querySelector('#deploy-accept').checked=true;h.dialog.events.get('change')();assert.equal(h.dialog.querySelector('#deploy-confirm').disabled,false);
    card.deploySource.license='Changed';h.controller.sync();assert.equal(h.dialog.querySelector('#deploy-confirm').disabled,true);
    card.deploySource.license='Apache-2.0 <raw>';h.controller.sync();assert.equal(h.dialog.querySelector('#deploy-confirm').disabled,false);
    h.dialog.events.get('submit')({preventDefault(){}});assert.deepEqual(plain(h.requests[1]),['submit','reviewed-token']);assert.equal(h.dialog.open,false);
  }finally{h.controller.destroy();}
});
