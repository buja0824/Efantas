'use strict';
const koFixtures = require('./fixtures/ko/controls_source.test.json');
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
const source=name=>fs.readFileSync(path.join(base,name),'utf8');
function signal(){const listeners=new Set();return{connect:fn=>listeners.add(fn),disconnect:fn=>listeners.delete(fn),emit:value=>listeners.forEach(fn=>fn(JSON.stringify(value)))};}
class Element {
 constructor(){this.listeners=new Map();this.nodes=new Map();this.open=false;this.checked=false;this.disabled=false;}
 addEventListener(name,fn){if(!this.listeners.has(name))this.listeners.set(name,[]);this.listeners.get(name).push(fn);}
 removeEventListener(){}setAttribute(){}remove(){}focus(){}showModal(){this.open=true;}close(){this.open=false;}
 querySelector(name){if(!this.nodes.has(name))this.nodes.set(name,new Element());return this.nodes.get(name);}
 querySelectorAll(){return [];}
 fire(name,event){for(const fn of this.listeners.get(name)||[])fn(event);}
}
function harness(files,{locale=true,globals={}}={}){
 const main=new Element(),document=new Element(),dialogs=[];
 Object.assign(document,{documentElement:{lang:'ko'},body:{append(){}},createElement:()=>{const e=new Element();dialogs.push(e);return e;},querySelector:selector=>selector==='#main'?main:null,dispatchEvent(event){this.fire(event.type,event);}});
 const context=vm.createContext({document,console,Date,Intl,URL,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},requestAnimationFrame(){},location:{hash:''},...globals});
 if(locale)for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'])vm.runInContext(source(name),context,{filename:name});
 for(const name of files)vm.runInContext(source(name),context,{filename:name});
 return{context,main,document,dialogs,locale:context.EfantasLocale};
}
function click(node,selector,dataset){const target={dataset,closest:s=>s===selector?target:null};node.fire('click',{target,preventDefault(){}});}

test('without a locale service, controls render English while deployment decisions retain typed codes',()=>{
 const h=harness(['model-deploy.js','server-tools.js','local-llm.js','assistant.js'],{locale:false,globals:{EfantasPlatform:{ready:Promise.resolve()}}}),c=h.context;
 const card={id:'local:fixture',source:'local',tier:'blocked',compatible:true,extensions:{adapter:'rtdetr'}};
 assert.equal(c.EfantasModelDeploy.reasonCode(card,{editSource:{layers:{}}},{name:'detector'}),'policy_not_production');
 assert.match(c.EfantasModelDeploy.reason(card,{editSource:{layers:{}}},{name:'detector'}),/policy/);
 assert.equal(c.EfantasServerTools.groups('beginner').length,7);
 assert.doesNotMatch(JSON.stringify(c.EfantasServerTools.groups('beginner')),new RegExp(koFixtures.without_a_locale_service_controls_render_english.pattern));
 const panel=c.EfantasLLMSetup.render({routing:{},server:{}});
 assert.match(panel,/Choose a local LLM/);assert.doesNotMatch(panel,new RegExp(koFixtures.without_a_locale_service_controls_render_english.pattern));
});

test('server tool labels switch live; bilingual discovery does not change tool IDs or role recommendations',()=>{
 const h=harness(['server-tools.js']),tools=h.context.EfantasServerTools,before=JSON.stringify(tools.catalog);
 const ids=rows=>rows.map(({id,recommended})=>[id,recommended]);
 const original=plain(ids(tools.groups('researcher')));
 assert.ok(tools.groups('researcher',koFixtures.server_tool_labels_switch_live_bilingual_discovery.groups_text).some(row=>row.id==='review'));
 assert.match(tools.groups('beginner').find(row=>row.id==='offline').title,new RegExp(koFixtures.server_tool_labels_switch_live_bilingual_discovery.pattern));
 h.locale.setLanguage('en');
 assert.deepEqual(plain(ids(tools.groups('researcher'))),original);
 assert.ok(tools.groups('researcher',koFixtures.server_tool_labels_switch_live_bilingual_discovery.groups_text).some(row=>row.id==='review'));
 assert.ok(tools.groups('researcher','review').some(row=>row.id==='review'));
 assert.doesNotMatch(JSON.stringify(tools.groups('researcher')),new RegExp(koFixtures.server_tool_labels_switch_live_bilingual_discovery.pattern_2));
 h.locale.setLanguage('ko');assert.match(tools.groups('researcher','review')[0].title,new RegExp(koFixtures.server_tool_labels_switch_live_bilingual_discovery.pattern_3));
 assert.equal(JSON.stringify(tools.catalog),before);
});

test('model discovery labels and pending notices change language without changing raw candidates or issuing commands',()=>{
 const received=signal(),calls=[];
 const platform={ready:{then:fn=>fn()},modelDiscovery:{stateChanged:received,refresh:()=>calls.push('refresh'),explore:q=>calls.push(['explore',q])}};
 const h=harness(['model-discovery.js'],{globals:{EfantasPlatform:platform}}),api=h.context.EfantasModelDiscovery;
 const raw={busy:false,rows:[{id:'hf:fixture/model',name:koFixtures.model_discovery_labels_and_pending_notices_change.name,source:'hf',status:'needs_registration',family:'rtdetr',reason:koFixtures.model_discovery_labels_and_pending_notices_change.reason,discovery:{llm_ranked:true}}],message:koFixtures.model_discovery_labels_and_pending_notices_change.message};
 received.emit(raw);const before=JSON.stringify(api.snapshot()),count=calls.length;
 assert.equal(api.origin(raw.rows[0]).label,koFixtures.model_discovery_labels_and_pending_notices_change.expected);assert.match(api.render(),new RegExp(koFixtures.model_discovery_labels_and_pending_notices_change.pattern));
 click(h.document,'[data-discovery]',{discovery:'search'});
 assert.match(api.render(),new RegExp(koFixtures.model_discovery_labels_and_pending_notices_change.pattern_2));
 h.locale.setLanguage('en');const html=api.render();
 assert.equal(api.origin(raw.rows[0]).label,'LLM recommendation');assert.match(html,/Enter the target or model name/);
 assert.match(html,new RegExp(koFixtures.model_discovery_labels_and_pending_notices_change.pattern_3));assert.match(html,new RegExp(koFixtures.model_discovery_labels_and_pending_notices_change.pattern));assert.doesNotMatch(html,/<script>/);
 h.locale.setLanguage('ko');assert.match(api.render(),new RegExp(koFixtures.model_discovery_labels_and_pending_notices_change.pattern_2));
 assert.equal(JSON.stringify(api.snapshot()),before);assert.equal(calls.length,count);
});

function promptHarness(){
 const signalState=signal(),calls=[],writes=[],notices=[];
 const h=harness(['workflow-guide.js','prompt-flow.js'],{globals:{EfantasActionNotice:{show:n=>notices.push(n)},
 EfantasSearchOptions:{defaults:{},render:()=>''},EfantasSearchInsights:{humanSummary:()=>'',conditionGroups:()=>'',coverageWarnings:()=>''},
 EfantasGraphComposer:{create:()=>({dirty:()=>false,receive(){},render:()=>'',destroy(){}})}}});
 const bridge={stateChanged:signalState,prepare:raw=>calls.push(['prepare',raw]),start:()=>calls.push(['start']),refresh(){}};
 const platform={preferences:{get:()=>({}),set:(...args)=>writes.push(args)}};
 const flow=h.context.EfantasPromptFlow.create(bridge,platform,'fixture',()=>{});
 return{...h,flow,calls,writes,notices,emit:state=>signalState.emit(state)};
}
test('prompt timeline has readable localized labels, and skipping missing planning remains blocked in both languages',()=>{
 const h=promptHarness(),initial=JSON.stringify(h.flow.snapshot());
 const ko=h.flow.render({connected:false});assert.match(ko,new RegExp(koFixtures.prompt_timeline_has_readable_localized_labels_and.pattern));assert.match(ko,new RegExp(koFixtures.prompt_timeline_has_readable_localized_labels_and.pattern_2));
 click(h.main,'[data-prompt-step]',{promptStep:'3'});assert.match(h.notices.at(-1).message,new RegExp(koFixtures.prompt_timeline_has_readable_localized_labels_and.pattern_3));
 h.locale.setLanguage('en');const en=h.flow.render({connected:false});
 assert.match(en,/aria-label="Go to step 1: Device and video"/);assert.match(en,/data-current-label=" · Current step"/);
 assert.match(en,/Finish the previous request input/);assert.doesNotMatch(en,new RegExp(koFixtures.prompt_timeline_has_readable_localized_labels_and.pattern_4));
 click(h.main,'[data-prompt-step]',{promptStep:'3'});assert.match(h.notices.at(-1).message,/Finish the previous request/);
 assert.equal(JSON.stringify(h.flow.snapshot()),initial);assert.deepEqual(h.calls,[]);assert.deepEqual(h.writes,[]);h.flow.destroy();
});

test('current runtime titles cannot inherit the idle title key, and native explanation remains escaped verbatim',()=>{
 const h=promptHarness();
 const raw=koFixtures.current_runtime_titles_cannot_inherit_the_idle.raw;
 const ko=h.flow.render({connected:true,task:{status:'running',stage:raw}});
 assert.match(ko,new RegExp(koFixtures.current_runtime_titles_cannot_inherit_the_idle.pattern));assert.match(ko,new RegExp(koFixtures.current_runtime_titles_cannot_inherit_the_idle.pattern_2));
 h.locale.setLanguage('en');assert.match(h.flow.render({connected:true,task:{status:'running',stage:raw}}),/>Searching</);
 h.emit({phase:'error',title:koFixtures.current_runtime_titles_cannot_inherit_the_idle.title,message:raw,history:[]});
 const html=h.flow.render({connected:true});assert.match(html,new RegExp(koFixtures.current_runtime_titles_cannot_inherit_the_idle.pattern_3));assert.match(html,new RegExp(koFixtures.current_runtime_titles_cannot_inherit_the_idle.pattern_2));assert.doesNotMatch(html,/<script>/);
 assert.deepEqual(h.calls,[]);h.flow.destroy();
});

test('restoration controls localize app-authored status and preserve server outcome text without changing intent',()=>{
 const changed=signal(),calls=[],h=harness(['config-changes.js','restore-controls.js']);
 const snapshot=()=>({status:'ready',deviceStatus:'ready',selected:'d',value:{requested:{revision:'rev'},history:{items:[{name:'d',token:'old',engine:'old.engine',preview:{status:'ready',revision:'rev',changes:{layer:{},chain:null}}}]}}});
 const bridge={stateChanged:changed,refresh:()=>calls.push('refresh'),restore:()=>calls.push('restore')};
 const ui=h.context.EfantasRestoreControls.create(bridge,snapshot,()=>true,()=>{});
 assert.match(ui.panel(),new RegExp(koFixtures.restoration_controls_localize_app_authored_status_and.pattern));h.locale.setLanguage('en');assert.match(ui.panel(),/Checking the restoration practice server/);
 changed.emit({available:true,outcome:'unknown',unresolved:true,message:koFixtures.restoration_controls_localize_app_authored_status_and.message});
 for(const language of ['ko','en']){h.locale.setLanguage(language);const html=ui.panel();assert.match(html,new RegExp(koFixtures.restoration_controls_localize_app_authored_status_and.pattern_2));assert.match(html,/data-action="restore-review" disabled/);assert.doesNotMatch(html,/<script>/);}
 assert.deepEqual(calls,[]);ui.destroy();
});

test('source-bound local LLM progress accepts only the exact native message and rejects edited receipts',()=>{
 const h=harness(['local-llm.js']),api=h.context.EfantasLocalLLM;
 const raw=koFixtures.source_bound_local_llm_progress_accepts_only.raw;
 const packet={message:raw,message_presentation:{key:'local_models.progress.removed',source:raw,values:{freed_mb:12}}};
 h.locale.setLanguage('en');const translated=api.progressMessage(packet);assert.match(translated,/12/);assert.doesNotMatch(translated,new RegExp(koFixtures.source_bound_local_llm_progress_accepts_only.pattern));
 for(const invalid of [{...packet,message:raw+' changed'},{...packet,message_presentation:{...packet.message_presentation,source:'different'}},{...packet,message_presentation:{...packet.message_presentation,values:{freed_mb:13}}}])assert.equal(api.progressMessage(invalid),invalid.message);
 assert.equal(packet.message,raw);
});
