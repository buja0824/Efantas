'use strict';
const koFixtures = require('./fixtures/ko/preview_view.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const calls=[],prefs=new Map();let receive;
  const main={addEventListener(){},removeEventListener(){},querySelector(){return null},querySelectorAll(){return []}};
  const context=vm.createContext({Intl,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},
    document:{querySelector:()=>main,querySelectorAll:()=>[],addEventListener(){},removeEventListener(){},dispatchEvent(){}},location:{hash:''}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workflow-guide.js','prompt-flow.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
  context.EfantasSearchOptions={defaults:{},render:()=>''};context.EfantasSearchInsights={humanSummary:()=>'',conditionGroups:()=>'',coverageWarnings:()=>''};
  const bridge={stateChanged:{connect:fn=>receive=fn,disconnect(){}},refresh:()=>calls.push('refresh'),start:()=>calls.push('start'),prepare:()=>calls.push('prepare')};
  const flow=context.EfantasPromptFlow.create(bridge,{preferences:{get:(_key,fallback)=>fallback,set:(key,value)=>prefs.set(key,structuredClone(value))}},'fixture',()=>{});
  return {flow,locale:context.EfantasLocale,photo:context.EfantasPhotoTasks,calls,prefs,send:value=>receive(JSON.stringify(value)),render:()=>flow.render({connected:true})};
}
for(const code of ['interpretation_failed','sllm_not_ready','bad_request','request_empty','domain_invalid','domain_version_mismatch','llm_profile_invalid'])test('code-specific preview guidance redraws without side effects: '+code,()=>{
  const h=harness(),key='prompt.native.preview_'+code,state={phase:'error',message:'App message captured in an earlier locale',preview_message_key:key,
    preview_error:{http_status:code==='domain_version_mismatch'?409:code==='sllm_not_ready'?503:code==='interpretation_failed'?502:400,code,message:koFixtures.shared.message},history:[]};
  h.send(state);const before=JSON.stringify(h.flow.snapshot()),saved=JSON.stringify([...h.prefs]);
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);const html=h.render();assert.ok(html.includes(h.locale.t(key)));
    assert.ok(html.includes(koFixtures.shared.includes_text));assert.doesNotMatch(html,/<script>raw/);
    assert.equal(JSON.stringify(h.flow.snapshot()),before);assert.equal(JSON.stringify([...h.prefs]),saved);assert.deepEqual(h.calls,[]);
  }
  h.flow.destroy();
});
test('all app-owned reason codes have English guidance while stable data and raw diagnostics survive',()=>{
  const h=harness(),source=fs.readFileSync(path.join(desktop,'photo-tasks.js'),'utf8');
  const reasons=vm.runInNewContext('({'+source.match(/const reasons = \{([\s\S]*?)\};/)[1]+'})',{uiText:(key)=>h.locale.tFor('ko',key)});
  h.locale.setLanguage('en');
  for(const [code,ko] of Object.entries(reasons)){
    const key='analysis.reason.'+code,text=h.locale.t(key);assert.notEqual(text,key);assert.notEqual(text,ko);
  }
  const input={state:'needs_setup',reasons:[{code:'model_weights_missing',message:'Server original <script>detail</script>',required_capability:'detect'}]};
  const before=JSON.stringify(input),html=h.photo.renderReadiness(input,{confirmed:false});
  assert.ok(html.includes('Prepare the model files.'));assert.ok(html.includes('Server original &lt;script&gt;detail&lt;/script&gt;'));
  assert.equal(JSON.stringify(input),before);assert.deepEqual(h.calls,[]);h.flow.destroy();
});
