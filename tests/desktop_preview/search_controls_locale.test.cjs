'use strict';
const koFixtures = require('./fixtures/ko/search_controls_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
function node(){return{listeners:{},open:false,hidden:false,disabled:false,checked:false,innerHTML:'',attributes:{},children:new Map(),setAttribute(k,v){this.attributes[k]=v;},addEventListener(k,fn){this.listeners[k]=fn;},removeEventListener(k){delete this.listeners[k];},showModal(){this.open=true;},close(){this.open=false;},focus(){},remove(){this.removed=true;},querySelector(selector){if(!this.children.has(selector))this.children.set(selector,{disabled:selector.endsWith('-confirm'),checked:false,hidden:true,focus(){}});return this.children.get(selector);}};}
function harness(kind='restart'){
  const main=node(),dialogs=[],calls=[],writes=[];const document={querySelector:s=>s==='#main'?main:null,createElement:()=>node(),body:{append:element=>dialogs.push(element)}};
  const context=vm.createContext({document,console,Date,Intl,module:{exports:{}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','search-restart.js','search-stop.js','capability.js']){
    if(file==='locale.js'){delete context.document;vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});context.document=document;}
    else vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  }
  context.EfantasDesktop={provider:{refresh:()=>calls.push(['provider.refresh'])}};
  context.EfantasSearchInsights={humanSummary:v=>v||'',coverageWarnings:()=>'',previewRequirements:()=>''};
  let receive;const bridge={allowRestart:true,allowSearch:true,allowStop:true,stateChanged:{connect(fn){receive=fn;},disconnect(){receive=null;}},prepare:body=>calls.push(['prepare',JSON.parse(body)]),submit:token=>calls.push(['submit',token]),refresh:()=>calls.push(['refresh'])};
  const snapshot={connected:true,searchGeneration:4,task:{id:'query-1',request:'Find a person',status:'running'}};
  const config={status:'ready',deviceStatus:'ready',value:{requested:{revision:'revision-1'},device:{query:{usable:true}}}};
  let redraws=0;const options={origin:'fixture-origin',preferences:{get:()=>({request:'Find a person',source:'front=0'}),set:(k,v)=>writes.push([k,plain(v)])},...(kind==='fresh'?{domains:{choice:()=>({ready:true,params:{domain:'traffic',domain_version:'1'}}),picker:()=>'<p>Domain draft</p>'}}:{})};
  const control=kind==='stop'?context.EfantasSearchStop.create(bridge,()=>snapshot,()=>redraws++):context.EfantasSearchRestart.create(bridge,()=>config,()=>snapshot,()=>redraws++,options);
  const prefix={stop:'stop',fresh:'new-search',restart:'restart'}[kind],action={stop:'stop_search',fresh:'start_search',restart:'restart_search'}[kind];
  function click(name){main.listeners.click({target:{closest:()=>({dataset:{action:prefix+'-'+name}})}});}
  function review(){return{token:'fixture-token',device:'Fixture device',command:{baseline:{revision:'revision-1',generation:4,query_id:'query-1',request:'Find a person',status:'running',body:{request:'Find a person'},aux_mode:'auto'},body:{request:'Find a person',source:'front=0',domain:'traffic',domain_version:'1',max_persons:2}},preview:{executable:true,blockers:[],interpretation:{summary:'Raw server interpretation'}}};}
  return{context,locale:context.EfantasLocale,control,dialog:dialogs[0],main,bridge,snapshot,config,calls,writes,prefix,action,click,review,emit:value=>receive(JSON.stringify(value)),redraws:()=>redraws};
}
function englishOnly(value){assert.doesNotMatch(value,new RegExp(koFixtures.shared.pattern));assert.doesNotMatch(value,/undefined|\{(?:count|name)\}/);}
function clickSubmit(h){h.dialog.listeners.submit({preventDefault(){}});}

test('cached restart, new-search and stop panels localize without changing drafts, request identity, permissions or bridge traffic',()=>{
  for(const kind of ['restart','fresh','stop']){
    const h=harness(kind),before=plain(h.control.snapshot()),ko=h.control.panel(),calls=plain(h.calls),writes=plain(h.writes);assert.match(ko,new RegExp(koFixtures.cached_restart_new_search_and_stop_panels.pattern));
    h.locale.setLanguage('en');englishOnly(h.control.panel());assert.deepEqual(plain(h.control.snapshot()),before);assert.deepEqual(h.calls,calls);assert.deepEqual(h.writes,writes);
    h.locale.setLanguage('ko');assert.equal(h.control.panel(),ko);assert.deepEqual(h.calls,calls);
    h.bridge[kind==='stop'?'allowStop':kind==='fresh'?'allowSearch':'allowRestart']=false;h.locale.setLanguage('en');assert.match(h.control.panel(),/disabled/);h.click('review');assert.deepEqual(h.calls,calls);
  }
});

test('only typed app-generated checking messages translate; identical native messages remain raw and escaped',()=>{
  for(const kind of ['restart','fresh','stop']){
    const h=harness(kind);h.click('review');const checking=plain(h.control.snapshot());assert.ok(checking.app_message_key);assert.equal(h.calls.length,1);assert.equal(h.calls[0][0],'prepare');
    h.locale.setLanguage('en');englishOnly(h.control.panel());assert.deepEqual(plain(h.control.snapshot()),checking);assert.equal(h.calls.length,1);
    const raw=koFixtures.only_typed_app_generated_checking_messages_translate.raw;h.emit({action:h.action,outcome:'checking',message:raw,busy:true});const panel=h.control.panel();assert.ok(panel.includes(koFixtures.only_typed_app_generated_checking_messages_translate.includes_text));assert.doesNotMatch(panel,/<img/);
    h.locale.setLanguage('ko');h.control.panel();h.locale.setLanguage('en');h.control.panel();assert.equal(h.calls.length,1);
  }
});

test('all native outcome labels use the current panel language without translating command or query metadata',()=>{
  for(const kind of ['restart','fresh','stop']){
    const h=harness(kind);h.locale.setLanguage('en');const outcomes=kind==='stop'?['stopped','stop_failed','unknown','stopping','rejected','checking','sending','review','future-outcome']:['accepted','started','observed','execution_error','unknown','rejected','checking','sending','review','future-outcome'];
    for(const outcome of outcomes){h.emit({action:h.action,outcome,message:'Raw native response',command_id:'command-1',query_id:'query-1',generation:0});englishOnly(h.control.panel());assert.match(h.control.panel(),/command-1/);assert.deepEqual(h.calls,[]);}
    h.emit({action:'another-action',outcome:'sending',message:'Another response',busy:true});englishOnly(h.control.panel());assert.deepEqual(h.calls,[]);
  }
});

test('open confirmations retain their opening language and consent; generation changes block submit without resending',()=>{
  for(const kind of ['restart','fresh','stop']){
    const h=harness(kind);h.locale.setLanguage('en');h.click('review');h.emit({action:h.action,outcome:'review',review:h.review()});assert.equal(h.dialog.open,true);englishOnly(h.dialog.innerHTML);
    const confirmation=h.dialog.innerHTML,accept=h.dialog.querySelector('#'+h.prefix+'-accept'),confirm=h.dialog.querySelector('#'+h.prefix+'-confirm');assert.equal(accept.checked,false);assert.equal(confirm.disabled,true);
    h.locale.setLanguage('ko');h.control.panel();h.control.sync();assert.equal(h.dialog.innerHTML,confirmation);assert.equal(accept.checked,false);assert.equal(confirm.disabled,true);assert.equal(h.calls.length,1);
    clickSubmit(h);assert.equal(h.calls.length,1);accept.checked=true;h.control.sync();assert.equal(confirm.disabled,false);
    h.snapshot.searchGeneration++;h.control.sync();assert.equal(confirm.disabled,true);clickSubmit(h);assert.equal(h.calls.length,1);assert.equal(h.dialog.querySelector('#'+h.prefix+'-error').hidden,false);
    h.snapshot.searchGeneration--;h.control.sync();assert.equal(confirm.disabled,false);clickSubmit(h);assert.deepEqual(h.calls.at(-1),['submit','fixture-token']);assert.equal(h.dialog.open,false);assert.equal(h.calls.length,2);
    clickSubmit(h);assert.equal(h.calls.length,2);
  }
});

test('unresolved outcomes, request drift and revision drift cannot become a new authorization on a language change',()=>{
  for(const kind of ['restart','fresh','stop']){
    const h=harness(kind);h.emit({action:h.action,outcome:'unknown',unresolved:true,message:'No confirmed result'});h.locale.setLanguage('en');h.click('review');assert.deepEqual(h.calls,[]);assert.match(h.control.panel(),/disabled/);
    h.emit({action:h.action,outcome:'idle'});h.click('review');h.emit({action:h.action,outcome:'review',review:h.review()});h.dialog.querySelector('#'+h.prefix+'-accept').checked=true;h.control.sync();
    if(kind==='stop'||kind==='restart')h.snapshot.task.id='another-query';else h.config.value.requested.revision='another-revision';
    h.locale.setLanguage('ko');h.control.sync();assert.equal(h.dialog.querySelector('#'+h.prefix+'-confirm').disabled,true);clickSubmit(h);assert.equal(h.calls.length,1);
    h.control.hide();h.locale.setLanguage('en');h.control.panel();assert.equal(h.dialog.open,false);assert.equal(h.calls.length,1);
  }
});

function capabilityData(){return{query_id:'query-1',verdict:'degraded',summary:'Raw summary',chain:{detectors:['detector-a','detector-b'],attribute_matcher:'matcher-a'},tags:[{tag:'weak_group',severity:'high',detail:'Raw detail',effect:'Raw effect',target_type:'person',group:'clothes',relation:'near',layer:'review',evidence:{accuracy:0,n:0,dataset:'Fixture dataset',date:'measurement-date',source:'/private-record/measure.json',detector:'detector-a',card_id:'card-a',hf_id:'model-a'}}]};}
test('capability labels, evidence and unavailable states translate without changing verdicts, measurements or search state',()=>{
  const h=harness(),api=h.context.EfantasCapability,state={connected:true,lastUpdated:'2026-10-16T01:00:00Z',task:{status:'running'}},record=api.fromSearch({query_id:'query-1',capability:capabilityData()}),before=plain(record);
  assert.match(api.render(record,state),new RegExp(koFixtures.capability_labels_evidence_and_unavailable_states_translate.pattern));h.locale.setLanguage('en');let html=api.render(record,state);englishOnly(html);assert.match(html,/Low-accuracy condition/);assert.match(html,/Impact: High/);assert.match(html,/Sample count<\/dt><dd>0/);assert.match(html,/0%/);assert.match(html,/measure.json/);assert.doesNotMatch(html,/private-record/);assert.deepEqual(plain(record),before);
  for(const status of ['absent','unavailable','invalid','mismatch','unbound'])englishOnly(api.render({status,value:null},state));assert.equal(api.render({status:'no_query',value:null},state),'');
  for(const verdict of ['cannot','degraded','ok','future-verdict']){const data=capabilityData();data.verdict=verdict;const value=api.fromSearch({query_id:'query-1',capability:data}),saved=plain(value);englishOnly(api.render(value,state));englishOnly(api.render(value,{connected:false,task:{status:'stopped'}}));assert.deepEqual(plain(value),saved);assert.equal(state.task.status,'running');}
  h.locale.setLanguage('ko');assert.match(api.render(record,state),new RegExp(koFixtures.capability_labels_evidence_and_unavailable_states_translate.pattern));assert.deepEqual(plain(record),before);assert.deepEqual(h.calls,[]);
});

test('app-synthesized detector gaps translate separately from identical raw model names and server explanations',()=>{
  const h=harness(),api=h.context.EfantasCapability,data=capabilityData();data.chain.detectors=[null,'',koFixtures.app_synthesized_detector_gaps_translate_separately_from.text];const raw=koFixtures.app_synthesized_detector_gaps_translate_separately_from.raw;data.summary=raw;data.tags[0].detail=raw;data.tags[0].effect=raw;data.tags[0].tag='future-tag';data.tags[0].severity='future-severity';data.tags[0].evidence.dataset=raw;
  const record=api.fromSearch({query_id:'query-1',capability:data}),before=plain(record);h.locale.setLanguage('en');const html=api.render(record,{connected:true,task:{status:'running'}});
  assert.equal((html.match(/Model information not provided/g)||[]).length,2);assert.ok(html.includes(koFixtures.app_synthesized_detector_gaps_translate_separately_from.includes_text));assert.ok(html.includes(koFixtures.app_synthesized_detector_gaps_translate_separately_from.includes_text_2));assert.match(html,/future-tag/);assert.match(html,/future-severity/);assert.doesNotMatch(html,/<img/);assert.deepEqual(plain(record),before);h.locale.setLanguage('ko');api.render(record,{connected:true});assert.deepEqual(plain(record),before);
});
