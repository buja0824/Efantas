'use strict';
const koFixtures = require('./fixtures/ko/lifecycle_codes.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');

// Load the production renderer and catalogs. This fixture supplies only DOM and
// bridge events; it does not reproduce recovery classification or permissions.
function harness(){
  const events=new Map(),routes={},receivers={},calls=[],elements={};
  const element=()=>({hidden:false,disabled:false,textContent:'',attributes:{},listeners:{},setAttribute(k,v){this.attributes[k]=v;},addEventListener(k,fn){this.listeners[k]=fn;},prepend(...children){this.children=children;}});
  const bar=element();bar.querySelector=s=>elements[s]??=element();let count=0;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],createElement:()=>count++===0?bar:element(),querySelector:()=>({after(){}}),addEventListener(k,fn){events.set(k,[...(events.get(k)||[]),fn]);},dispatchEvent(event){for(const fn of events.get(event.type)||[])fn(event);}};
  const context=vm.createContext({document,Intl,console,module:{exports:{}},location:{hash:'#search'},MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},addEventListener:(name,fn)=>routes[name]=fn});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','lifecycle.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
  const platform={lifecycleApi:{stateChanged:{connect:fn=>receivers.legacy=fn},...Object.fromEntries(['refresh','requestStop','requestExit','cancelPreparation','requestCancelDeployment'].map(name=>[name,()=>calls.push(name)]))},photoTasks:{stateChanged:{connect:fn=>receivers.photo=fn},getState(){calls.push('getState');},cancelRun(){calls.push('cancelRun');}}};
  const api=context.module.exports;api.install(platform);calls.length=0;
  return {context,api,bar,elements,calls,receivers,locale:context.EfantasLocale,
    state(packet){receivers.legacy(JSON.stringify(packet));},
    route(hash){context.location.hash=hash;routes.hashchange();},
    click(action){bar.listeners.click({target:{closest:()=>({dataset:{lifecycle:action}})}});},
    status(){return elements['.lifecycle-status'].textContent;}};
}
const codes=['runner_crashed_recovering','runner_restart_pending'];
const active={connection:'ready',supported:true,can_write:true,selected_run_id:'selected-run',run:{run_id:'selected-run',state:'running'},input:{kind:'screen'}};

for(const code of codes)test('known code '+code+' selects recovery independently from KO/EN server prose',()=>{
  const h=harness();
  for(const raw of [koFixtures.shared.text,'Normal search status',koFixtures.shared.text_2,'<script>untrusted()</script>']){
    const packet={status:'running',status_message_code:code,status_message:raw,can_stop:false};
    const before=JSON.stringify(packet);
    h.state(packet);assert.equal(h.status(),koFixtures.shared.expected);
    h.locale.setLanguage('en');assert.equal(h.status(),'Recovering the search automatically');
    h.locale.setLanguage('ko');assert.equal(h.status(),koFixtures.shared.expected);
    assert.equal(JSON.stringify(packet),before);assert.deepEqual(h.calls,[]);
  }
});

test('explicit null and unknown or malformed codes never infer recovery from Korean prose',()=>{
  const h=harness();
  for(const code of [null,'','future_recovery','constructor','runner_restart_pending ',false,true,0,1,[],['runner_restart_pending'],{code:'runner_restart_pending'}]){
    for(const raw of [koFixtures.explicit_null_and_unknown_or_malformed_codes.text,koFixtures.explicit_null_and_unknown_or_malformed_codes.text_2]){
      h.state({status:'running',status_message_code:code,status_message:raw});
      assert.equal(h.status(),koFixtures.explicit_null_and_unknown_or_malformed_codes.expected);h.locale.setLanguage('en');
      assert.equal(h.status(),'Search running');h.locale.setLanguage('ko');
    }
  }
  assert.deepEqual(h.calls,[]);
});

test('omitted code alone retains legacy matching without extending English text heuristics',()=>{
  const h=harness();
  for(const raw of [koFixtures.omitted_code_alone_retains_legacy_matching_without.text,koFixtures.omitted_code_alone_retains_legacy_matching_without.text_2]){
    h.state({status:'running',status_message:raw});assert.equal(h.status(),koFixtures.omitted_code_alone_retains_legacy_matching_without.expected);
  }
  h.state({status:'running',status_message:'Runner crashed and recovering'});
  assert.equal(h.status(),koFixtures.omitted_code_alone_retains_legacy_matching_without.expected_2);assert.deepEqual(h.calls,[]);
});

test('recovery code never overrides the received lifecycle status',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const code of codes)for(const [status,label] of Object.entries({unknown:'Checking search status',error:'Check search status',stopped:'Search stopped',ended:'Search ended',deploying:'Preparing the search',constructor:'Idle'})){
    h.state({status,status_message_code:code,status_message:koFixtures.recovery_code_never_overrides_the_received_lifecycle.status_message});
    assert.equal(h.status(),label);
  }
  assert.deepEqual(h.calls,[]);
});

test('a replacement search packet clears the previous code rather than merging it',()=>{
  const h=harness();
  h.state({status:'running',status_message_code:codes[0],query_id:'old-query'});
  assert.equal(h.status(),koFixtures.a_replacement_search_packet_clears_the_previous.expected);
  for(const replacement of [{status:'running',query_id:'new-query'}, {status:'unknown',status_message:''}, {status:'running',status_message_code:null}]){
    h.state(replacement);assert.doesNotMatch(h.status(),new RegExp(koFixtures.a_replacement_search_packet_clears_the_previous.pattern));
  }
  h.locale.setLanguage('en');assert.equal(h.status(),'Search running');assert.deepEqual(h.calls,[]);
});

test('code alone cannot open stop, preparation cancellation or deployment cancellation permissions',()=>{
  const h=harness();
  for(const code of [...codes,null,'future']){
    h.state({status:'running',status_message_code:code});
    assert.equal(h.elements['[data-lifecycle=stop]'].disabled,true);
    assert.equal(h.elements['[data-lifecycle=cancel]'].hidden,true);
    assert.equal(h.elements['[data-lifecycle=deploy]'].hidden,true);
    for(const action of ['stop','cancel','deploy'])h.click(action);
    h.locale.setLanguage('en');h.locale.setLanguage('ko');
  }
  assert.deepEqual(h.calls,[]);
});

test('explicit native permission flags remain the only legacy dispatch gates',()=>{
  const h=harness();
  for(const code of [...codes,null,'future']){
    h.state({status:'running',status_message_code:code,can_stop:true,can_cancel:true,can_cancel_deploy:true});
    for(const action of ['stop','cancel','deploy'])h.click(action);
    assert.deepEqual(h.calls,['requestStop','cancelPreparation','requestCancelDeployment']);h.calls.length=0;
  }
  h.click('exit');assert.deepEqual(h.calls,['requestExit']);
});

test('common run selection and consent guards stay independent from legacy recovery codes',()=>{
  const h=harness();h.state({status:'running',status_message_code:codes[0],can_stop:true,can_cancel:true,can_cancel_deploy:true});h.route('#photo-tasks');
  const patches=[{selected_run_id:'other-run'},{can_write:false},{connection:'error'},{supported:false},{busy:true},{pending_command:{kind:'cancel'}},{run:{run_id:'selected-run',state:'cancelling'}}];
  for(const patch of patches){
    h.receivers.photo(JSON.stringify({...active,...patch}));h.locale.setLanguage('en');
    assert.equal(h.elements['[data-lifecycle=stop]'].disabled,true);
    for(const action of ['stop','cancel','deploy'])h.click(action);
    h.locale.setLanguage('ko');
  }
  assert.deepEqual(h.calls,[]);
  h.receivers.photo(JSON.stringify(active));h.click('stop');assert.deepEqual(h.calls,['cancelRun']);
});

test('cached state, raw diagnostics and malformed code are displayed as text without bridge work',()=>{
  const h=harness(),raw=koFixtures.cached_state_raw_diagnostics_and_malformed_code.raw;
  h.state({status:'running',status_message_code:codes[1],message:raw,reason:raw});
  assert.equal(h.status(),koFixtures.cached_state_raw_diagnostics_and_malformed_code.text+raw);assert.equal(h.elements['[data-lifecycle=stop]'].title,raw);
  h.locale.setLanguage('en');assert.equal(h.status(),'Recovering the search automatically · '+raw);
  h.state({status:'running',status_message_code:'<script>untrusted()</script>',status_message:koFixtures.cached_state_raw_diagnostics_and_malformed_code.status_message});
  assert.equal(h.status(),'Search running');assert.deepEqual(h.calls,[]);
});
