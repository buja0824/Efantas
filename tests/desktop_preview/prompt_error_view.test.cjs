'use strict';
const koFixtures = require('./fixtures/ko/prompt_error_view.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function harness(){
  const calls=[],prefs=new Map(),handlers={};let receive;
  const main={addEventListener:(name,fn)=>handlers[name]=fn,removeEventListener(){},querySelector(){return null},querySelectorAll(){return []}};
  const context=vm.createContext({Intl,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},
    document:{querySelector:()=>main,querySelectorAll:()=>[],addEventListener(){},removeEventListener(){},dispatchEvent(){}},location:{hash:''}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workflow-guide.js','prompt-flow.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
  context.EfantasSearchOptions={defaults:{},render:()=>''};context.EfantasSearchInsights={humanSummary:()=>'',conditionGroups:()=>'',coverageWarnings:()=>''};
  const bridge={stateChanged:{connect:fn=>receive=fn,disconnect(){}},refresh:()=>calls.push('refresh'),start:()=>calls.push('start'),prepare:()=>calls.push('prepare')};
  const platform={preferences:{get:(_key,fallback)=>fallback,set:(key,value)=>prefs.set(key,structuredClone(value))}};
  const flow=context.EfantasPromptFlow.create(bridge,platform,'fixture',()=>{});
  return {flow,locale:context.EfantasLocale,calls,prefs,send:value=>receive(JSON.stringify(value)),render:()=>flow.render({connected:true})};
}
const detail='Original server failure — <script>alert(1)</script> : model.gguf';
const packet=(key='prompt.native.preview_llm_unreachable')=>({phase:'error',title:koFixtures.shared.title,message:'Native display at request time',request:koFixtures.shared.request,
  llm_connection_error:key==='prompt.native.preview_llm_unreachable',preview_message_key:key,
  preview_error:{http_status:502,code_present:true,code:'llm_unreachable',message:detail},history:[]});

for(const key of ['prompt.native.preview_llm_unreachable','prompt.native.preview_failed'])test(key+' changes app guidance and keeps the exact server detail',()=>{
  const h=harness(),state=packet(key);h.send(state);const before=h.flow.snapshot(),saved=JSON.stringify([...h.prefs]);
  const ko=h.render();h.locale.setLanguage('en');const en=h.render();
  assert.match(ko,new RegExp(koFixtures.shared.pattern));assert.match(en,/View the original server error/);
  assert.match(en,key.endsWith('llm_unreachable')?/The server could not reach its request interpretation LLM/:/The request could not be interpreted/);
  for(const html of [ko,en]){
    assert.ok(html.includes('<pre>'+escape(detail)+'</pre>'));
    assert.ok(html.includes('<dd>502</dd>'));assert.ok(html.includes('<dd>llm_unreachable</dd>'));
    const opening=html.match(/<details id="prompt-server-error"[^>]*>/)?.[0];
    assert.ok(opening);assert.match(opening,/\bdata-preserve-open(?:\s|>)/);
    assert.match(opening,/\bdata-preserve-text(?:\s|>)/);
    assert.doesNotMatch(html,/<script>|<details id="prompt-server-error"[^>]*\sopen(?:\s|>)/);
  }
  assert.equal(h.flow.snapshot().preview_error.message,detail);
  assert.deepEqual(h.flow.snapshot(),before);assert.deepEqual(h.calls,[]);assert.equal(JSON.stringify([...h.prefs]),saved);h.flow.destroy();
});

test('unrecognized keys and original server messages are never matched to the app catalog',()=>{
  const h=harness(),state=packet('analysis.error.llm_failed');state.message=koFixtures.unrecognized_keys_and_original_server_messages_are.message;h.send(state);h.locale.setLanguage('en');
  const html=h.render();assert.ok(html.includes(escape(state.message)));assert.doesNotMatch(html,/The server could not reach its request interpretation LLM/);
  assert.deepEqual(h.flow.snapshot().message,state.message);assert.deepEqual(h.calls,[]);h.flow.destroy();
});

test('error diagnostics and stale error keys do not replace a later processing message',()=>{
  const h=harness(),state={...packet(),phase:'running',active:true,message:'Raw processing message',title:koFixtures.error_diagnostics_and_stale_error_keys_do.title};h.send(state);h.locale.setLanguage('en');
  const before=h.flow.snapshot(),html=h.render();assert.ok(html.includes('Raw processing message'));
  assert.doesNotMatch(html,/prompt-server-error|The server could not reach its request interpretation LLM/);
  assert.deepEqual(h.flow.snapshot(),before);assert.deepEqual(h.calls,[]);h.flow.destroy();
});

test('old packets without preview diagnostics keep their original guidance and no new commands',()=>{
  const h=harness(),state={phase:'error',title:koFixtures.old_packets_without_preview_diagnostics_keep_their.title,message:koFixtures.old_packets_without_preview_diagnostics_keep_their.message,history:[]};h.send(state);h.locale.setLanguage('en');
  assert.ok(h.render().includes(state.message));assert.doesNotMatch(h.render(),/prompt-server-error/);
  assert.deepEqual(JSON.parse(JSON.stringify(h.flow.snapshot())),state);assert.deepEqual(h.calls,[]);h.flow.destroy();
});

test('malformed optional detail objects cannot create an executable fragment',()=>{
  const h=harness();for(const value of [null,[],false,'<script>bad</script>']){
    h.send({...packet(),preview_error:value});assert.doesNotMatch(h.render(),/prompt-server-error|<script>/);
  }
  assert.deepEqual(h.calls,[]);h.flow.destroy();
});
