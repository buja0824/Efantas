'use strict';
const koFixtures = require('./fixtures/ko/preview_view_2.test.json');
// Synthetic native packets only. No backend, API key, provider, or command runs.
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const raw=koFixtures.shared.raw;
const cases=[
  ['llm_unreachable',502],['interpretation_failed',502],['sllm_not_ready',503],
  ['bad_request',400],['request_empty',400],['domain_invalid',400],
  ['domain_version_mismatch',409],['llm_profile_invalid',400],['failed',500]
];
function element(){return {listeners:{},children:new Map(),open:false,hidden:false,disabled:false,checked:false,innerHTML:'',attributes:{},
  setAttribute(k,v){this.attributes[k]=v;},addEventListener(k,fn){this.listeners[k]=fn;},removeEventListener(k){delete this.listeners[k];},
  showModal(){this.open=true;},close(){this.open=false;},focus(){},remove(){this.removed=true;},
  querySelector(selector){if(!this.children.has(selector))this.children.set(selector,{disabled:selector.endsWith('-confirm'),checked:false,hidden:true,focus(){}});return this.children.get(selector);},
  querySelectorAll(){return [];}};}
function environment(files){
  const main=element(),dialogs=[],events=[];
  const document={querySelector:selector=>selector==='#main'?main:null,querySelectorAll:()=>[],createElement:()=>element(),
    body:{append:node=>dialogs.push(node)},addEventListener(){},removeEventListener(){},dispatchEvent:event=>events.push(event.type)};
  const context=vm.createContext({document,console,Date,Intl,module:{exports:{}},location:{hash:''},
    MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js',...files])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  return {context,main,dialogs,events,locale:context.EfantasLocale};
}
function manual(kind){
  const h=environment(['search-restart.js']),calls=[],writes=[];let receive;
  h.context.EfantasDesktop={provider:{refresh:()=>calls.push(['provider.refresh'])}};
  h.context.EfantasSearchInsights={humanSummary:value=>value||'',coverageWarnings:()=>'',previewRequirements:()=>''};
  const bridge={allowRestart:true,allowSearch:true,stateChanged:{connect:fn=>receive=fn,disconnect(){}},
    prepare:body=>calls.push(['prepare',JSON.parse(body)]),submit:token=>calls.push(['submit',token]),refresh:()=>calls.push(['refresh'])};
  const observed={connected:true,searchGeneration:4,task:{id:'fixture-query',request:'Unchanged previous request',status:'running'}};
  const configuration={status:'ready',deviceStatus:'ready',value:{requested:{revision:'fixture-revision'},device:{query:{usable:true}}}};
  const options={origin:'fixture-origin',preferences:{get:()=>({request:koFixtures.shared.request,source:'fixture://source'}),
    set:(key,value)=>writes.push([key,plain(value)])},...(kind==='fresh'?{domains:{choice:()=>({ready:true,params:{domain:'fixture-domain',domain_version:'1'}}),picker:()=>'<p>Fixture domain</p>'}}:{})};
  const control=h.context.EfantasSearchRestart.create(bridge,()=>configuration,()=>observed,()=>{},options);
  const prefix=kind==='fresh'?'new-search':'restart',action=kind==='fresh'?'start_search':'restart_search';
  return {...h,kind,control,bridge,observed,configuration,calls,writes,prefix,action,dialog:h.dialogs[0],
    emit:packet=>receive(JSON.stringify(packet)),render:()=>control.panel(),
    click:name=>h.main.listeners.click({target:{closest:()=>({dataset:{action:prefix+'-'+name}})}}),
    setDraft:(id,value)=>h.main.listeners.input({target:{id,value}}),
    review:()=>({token:'fixture-token',device:'Fixture device',
      command:{baseline:{revision:'fixture-revision',generation:4,query_id:'fixture-query',request:'Unchanged previous request',status:'running',body:{request:'Unchanged previous request'},aux_mode:'auto'},
        body:{request:koFixtures.shared.request,source:'fixture://source',domain:'fixture-domain',domain_version:'1',max_persons:2}},
      preview:{executable:true,blockers:[],interpretation:{summary:'Raw server interpretation'}}})};
}
function automatic(){
  const h=environment(['workflow-guide.js','prompt-flow.js']),calls=[],writes=[];let receive;
  h.context.EfantasSearchOptions={defaults:{},render:()=>''};
  h.context.EfantasSearchInsights={humanSummary:()=>'',conditionGroups:()=>'',coverageWarnings:()=>''};
  const bridge={stateChanged:{connect:fn=>receive=fn,disconnect(){}},refresh:()=>calls.push('refresh'),start:()=>calls.push('start'),prepare:()=>calls.push('prepare')};
  const flow=h.context.EfantasPromptFlow.create(bridge,{preferences:{get:(_key,fallback)=>fallback,set:(key,value)=>writes.push([key,plain(value)])}},'fixture-origin',()=>{});
  return {...h,flow,calls,writes,emit:packet=>receive(JSON.stringify(packet)),render:()=>flow.render({connected:true})};
}
function packet(h,name,status,extra={}){
  return {action:h.action,outcome:'rejected',message:koFixtures.shared.message,app_message_key:'prompt.native.preview_'+name,
    preview_error:{http_status:status,code_present:true,code:name==='failed'?'future_error':name,message:raw},...extra};
}
function detail(html,prefix){
  const matches=[...html.matchAll(/<details\b[^>]*>[\s\S]*?<\/details>/g)].filter(match=>match[0].includes('id="'+prefix+'-server-error"'));
  assert.equal(matches.length,1,'one stable folded diagnostic area');
  return matches[0][0];
}
function assertRawDetails(html,prefix,state,language,locale){
  const area=detail(html,prefix),opening=area.slice(0,area.indexOf('>')+1);
  assert.ok(opening.includes('data-key="'+prefix+'-server-error"'));
  assert.match(opening,/\bdata-preserve-open(?:\s|>)/);
  assert.doesNotMatch(opening,/\sopen(?:\s|=|>)/,'new diagnostics remain folded');
  assert.ok(area.includes(escape(locale.t('prompt.preview.server_details'))),language+' summary follows the app locale');
  assert.ok(area.includes('<dt>HTTP</dt><dd>'+state.preview_error.http_status+'</dd>'));
  assert.ok(area.includes('<dd>'+escape(state.preview_error.code)+'</dd>'));
  assert.ok(area.includes(escape(raw)),'complete raw diagnostics are escaped and retain punctuation');
  assert.ok(/\bdata-preserve-text(?:\s|>)/.test(opening)||/<pre\b[^>]*\bdata-preserve-text(?:\s|>)/.test(area),'display-copy and term helper cannot rewrite the raw message or a protected ancestor');
  assert.doesNotMatch(area,/<script>|<model>/);
  return area;
}

for(const kind of ['fresh','restart'])for(const [name,status] of cases)test(kind+' search preview '+name+' uses the current-language guidance and exact folded diagnostics',()=>{
  const h=manual(kind),state=packet(h,name,status);h.emit(state);
  const before=plain(h.control.snapshot()),observed=plain(h.observed),configuration=plain(h.configuration),writes=plain(h.writes);
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);const html=h.render();
    assert.ok(html.includes(escape(h.locale.t(state.app_message_key))),language+' app guidance uses a stable key');
    assertRawDetails(html,h.prefix,state,language,h.locale);
    assert.deepEqual(plain(h.control.snapshot()),before);assert.deepEqual(h.observed,observed);assert.deepEqual(h.configuration,configuration);
    assert.deepEqual(h.writes,writes);assert.deepEqual(h.calls,[],'failed previews and locale events cannot prepare, submit, or refresh');
  }
  assert.deepEqual(h.events,['app-locale-changed','app-locale-changed']);h.control.destroy();
});

for(const [name,status] of cases)test('automatic preview '+name+' retains the same complete raw diagnostics on locale changes',()=>{
  const h=automatic(),source=packet({},name,status),state={phase:'error',title:'Fixture error',message:source.message,
    preview_message_key:source.app_message_key,preview_error:source.preview_error,history:[]};h.emit(state);
  const before=plain(h.flow.snapshot()),writes=plain(h.writes);
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);const html=h.render();
    assert.ok(html.includes(escape(h.locale.t(state.preview_message_key))));
    assertRawDetails(html,'prompt',state,language,h.locale);
    assert.deepEqual(plain(h.flow.snapshot()),before);assert.deepEqual(h.writes,writes);assert.deepEqual(h.calls,[]);
  }
  h.flow.destroy();
});

test('LLM profile guidance is shared across purposes and does not tell all callers to change the interpretation-only profile',()=>{
  const h=manual('fresh');
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);const text=h.locale.t('prompt.native.preview_llm_profile_invalid');
    assert.notEqual(text,'prompt.native.preview_llm_profile_invalid');
    assert.doesNotMatch(text,new RegExp(koFixtures.llm_profile_guidance_is_shared_across_purposes.pattern, "i"));
  }
  h.control.destroy();
});

for(const kind of ['fresh','restart'])test(kind+' manual preview details never leak into foreign command status or other outcomes',()=>{
  const h=manual(kind);
  for(const extra of [{action:'another-action',busy:true},{outcome:'checking'},{outcome:'started'},{outcome:'unknown',unresolved:true}]){
    h.emit(packet(h,'bad_request',400,extra));assert.ok(!h.render().includes('id="'+h.prefix+'-server-error"'));
  }
  for(const malformed of [null,[],17,'error']){
    h.emit(packet(h,'bad_request',400,{preview_error:malformed}));assert.ok(!h.render().includes('id="'+h.prefix+'-server-error"'));
  }
  assert.deepEqual(h.calls,[]);h.control.destroy();
});

for(const kind of ['fresh','restart'])for(const key of [undefined,'prompt.native.preview_future_unknown'])test(kind+' legacy or unknown app key falls back to exact native text: '+String(key),()=>{
  const h=manual(kind),state=packet(h,'failed',500,{message:raw,app_message_key:key});h.emit(state);
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);const html=h.render();
    assert.match(html,new RegExp(koFixtures.shared.pattern));
    assertRawDetails(html,h.prefix,state,language,h.locale);assert.deepEqual(h.calls,[]);
  }
  h.control.destroy();
});

for(const key of [undefined,'prompt.native.preview_future_unknown'])test('automatic legacy or unknown app key preserves the native header: '+String(key),()=>{
  const h=automatic(),state={phase:'error',title:'Fixture error',message:raw,preview_message_key:key,
    preview_error:{http_status:500,code_present:true,code:'future_error',message:raw},history:[]};h.emit(state);
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);const html=h.render();
    assert.match(html,new RegExp(koFixtures.shared.pattern));
    assertRawDetails(html,'prompt',state,language,h.locale);assert.deepEqual(h.calls,[]);
  }
  h.flow.destroy();
});

test('fresh-search native failure preserves an edited unsent draft and makes no implicit retry',()=>{
  const h=manual('fresh'),request=koFixtures.fresh_search_native_failure_preserves_an_edited.request,source='fixture://another-source';
  h.setDraft('new-search-request',request);h.setDraft('new-search-source',source);h.click('review');
  assert.equal(h.calls.length,1);assert.deepEqual(h.calls[0],['prepare',{action:'start_search',expected_revision:'fixture-revision',domain:'fixture-domain',domain_version:'1',request,source}]);
  h.emit(packet(h,'domain_version_mismatch',409));const calls=plain(h.calls),writes=plain(h.writes);
  for(const language of ['en','ko']){
    h.locale.setLanguage(language);const html=h.render();
    assert.ok(html.includes('>'+escape(request)+'</textarea>'));assert.ok(html.includes('value="'+escape(source)+'"'));
    assert.equal(h.dialog.open,false);assert.deepEqual(h.calls,calls);assert.deepEqual(h.writes,writes);
  }
  h.control.destroy();
});

for(const kind of ['fresh','restart'])test(kind+' explicit confirmation remains untouched on a locale event and is not authorized by error presentation',()=>{
  const h=manual(kind);h.click('review');h.emit({action:h.action,outcome:'review',review:h.review()});
  assert.equal(h.dialog.open,true);const accept=h.dialog.querySelector('#'+h.prefix+'-accept');
  assert.equal(accept.checked,false);assert.equal(h.dialog.querySelector('#'+h.prefix+'-confirm').disabled,true);
  const confirmation=h.dialog.innerHTML,calls=plain(h.calls);
  for(const language of ['en','ko']){
    h.locale.setLanguage(language);h.render();h.control.sync();
    assert.equal(h.dialog.innerHTML,confirmation);assert.equal(accept.checked,false);
    assert.equal(h.dialog.querySelector('#'+h.prefix+'-confirm').disabled,true);assert.deepEqual(h.calls,calls);
  }
  h.control.hide();h.emit(packet(h,'bad_request',400));
  h.locale.setLanguage('en');h.render();assert.equal(h.dialog.open,false);assert.deepEqual(h.calls,calls);
  h.control.destroy();
});

test('actual display formatter respects diagnostic protection while still normalizing app-owned punctuation',()=>{
  const h=manual('fresh');h.emit(packet(h,'failed',500,{message:raw,app_message_key:undefined}));
  const html=h.render(),area=detail(html,h.prefix),preserved=/<(?:details|pre)\b[^>]*data-preserve-text/.test(area);
  assert.ok(preserved);
  const original={data:raw,parentElement:{closest:selector=>selector.includes('[data-preserve-text]')&&preserved?{}:null}};
  const appOwned={data:'App owned — punctuation',parentElement:{closest:()=>null}};
  const context=vm.createContext({document:{body:{isConnected:true},createTreeWalker(){let index=0;const nodes=[original,appOwned];return {nextNode:()=>nodes[index++]||null};}},
    NodeFilter:{SHOW_TEXT:4},MutationObserver:class{observe(){}}});
  vm.runInContext(fs.readFileSync(path.join(desktop,'display-copy.js'),'utf8'),context,{filename:'display-copy.js'});
  assert.equal(original.data,raw);assert.equal(appOwned.data,'App owned · punctuation');h.control.destroy();
});
