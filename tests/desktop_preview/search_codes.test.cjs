
const koFixtures = require('./fixtures/ko/search_codes.test.json');
require('./fixtures/locale_harness.cjs').install();
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {normalize,createProvider,searchPresentation}=require('../../deploy/ops_web/static/desktop/api-data.js');

const codes=['runner_crashed_recovering','runner_restart_pending'];
const legacy=koFixtures.shared.legacy;

function packet(search) {
  return {home:{backend:'fixture',cams:{fixture:{frame_age:0}},device:{runner:true,sllm:false},device_age:0},
    state:{search_generation:7,search,events:[{id:1,query_id:'fixture-query',score:0,report_status:'done'}]},
    receivedAt:'2026-10-16T12:00:00Z'};
}

function search(extra={}) {
  return {query_id:'fixture-query',run_id:'fixture-run',generation:7,request:koFixtures.shared.request,
    status:'running',message:'Server original message <raw>& — do not rewrite.',
    channels:[{id:'fixture',source:'0'}],deployed_at:'2026-10-16T11:59:00Z',...extra};
}

function fixture() {
  const signal=()=>{const handlers=new Set();return {connect:fn=>handlers.add(fn),disconnect:fn=>handlers.delete(fn),
    emit:(...args)=>handlers.forEach(fn=>fn(...args))};};
  const calls=[],writes=[];
  const bridge={snapshotReady:signal(),connectionChanged:signal(),thumbnailReady:signal(),
    start:()=>calls.push('start'),stop:()=>calls.push('stop'),refresh:()=>calls.push('refresh'),
    readThumbnail:id=>calls.push(['thumbnail',id])};
  const preferences={get:(_key,fallback)=>fallback,set:(key,value)=>writes.push([key,value])};
  const provider=createProvider({bridge,preferences,origin:'http://127.0.0.1:9876'});
  return {bridge,provider,calls,writes,send:search=>bridge.snapshotReady.emit(JSON.stringify(packet(search)))};
}

test('known recovery codes take precedence over contradictory words and preserve raw stage',()=>{
  for(const message_code of codes) {
    const input=search({message_code,message:koFixtures.known_recovery_codes_take_precedence_over_contradictory.message});
    const before=JSON.stringify(input);
    const result=searchPresentation(input);
    assert.equal(result.recovering,true);
    assert.equal(result.stage,input.message);
    assert.equal(result.statusLabel,koFixtures.known_recovery_codes_take_precedence_over_contradictory.expected);
    assert.equal(result.messageCodePresent,true);
    assert.equal(result.messageCode,message_code);
    assert.equal(JSON.stringify(input),before);
  }
});

test('known codes are never recovery when the exact search state is not running',()=>{
  for(const status of ['deploying','stopped','ended','error','unknown',null,[],true]) {
    for(const message_code of codes) {
      const result=searchPresentation({status,message_code,message:legacy});
      assert.equal(result.recovering,false);
      assert.equal(result.stage,legacy);
      assert.equal(result.messageCode,message_code);
    }
  }
});

test('present null, unknown and malformed codes never fall back to Korean message guessing',()=>{
  for(const message_code of [null,undefined,'',false,0,[],{},['runner_crashed_recovering'],
      {code:'runner_crashed_recovering'},'unknown_future_code','http://private.invalid:1234/secret',
      'runner_crashed_recovering\n']) {
    const result=searchPresentation(search({message_code,message:legacy}));
    assert.equal(result.messageCodePresent,true);
    assert.equal(result.messageCode,null);
    assert.equal(result.recovering,false);
    assert.equal(result.stage,legacy);
    assert.equal(result.statusLabel,koFixtures.present_null_unknown_and_malformed_codes_never.expected);
    assert.doesNotMatch(JSON.stringify(result),/private.invalid|secret/);
  }
});

test('old servers without the field retain the existing regex and wording compatibility',()=>{
  for(const message of [legacy,koFixtures.old_servers_without_the_field_retain_the.text]) {
    const result=searchPresentation(search({message}));
    assert.equal(result.messageCodePresent,false);
    assert.equal(result.messageCode,null);
    assert.equal(result.recovering,true);
    assert.equal(result.statusLabel,koFixtures.old_servers_without_the_field_retain_the.expected);
    assert.doesNotMatch(result.stage,/—/);
    assert.notEqual(result.stage,message);
  }
  const resumed=searchPresentation(search({message:koFixtures.old_servers_without_the_field_retain_the.message}));
  assert.equal(resumed.recovering,false);
  assert.match(resumed.stage,new RegExp(koFixtures.old_servers_without_the_field_retain_the.pattern));
  assert.equal(searchPresentation(search({status:'stopped',message:legacy})).recovering,false);
});

test('a coded null keeps even legacy-looking server messages unchanged',()=>{
  for(const message of [legacy,koFixtures.a_coded_null_keeps_even_legacy_looking.text,
      koFixtures.a_coded_null_keeps_even_legacy_looking.text_2,koFixtures.a_coded_null_keeps_even_legacy_looking.text_3]) {
    const result=searchPresentation(search({message_code:null,message}));
    assert.equal(result.recovering,false);
    assert.equal(result.stage,message);
  }
});

test('GET snapshot and subsequent SSE-triggered read can clear recovery with an explicit null',()=>{
  const f=fixture();
  // ReadApiClient publishes the same snapshotReady shape after initial GETs
  // and after a state SSE event causes a fresh GET. No second JS transport exists.
  f.send(search({message_code:'runner_crashed_recovering',message:legacy}));
  const first=f.provider.snapshot();
  assert.equal(first.task.recovering,true);
  assert.equal(first.task.status,'running');
  f.send(search({message_code:null,message:koFixtures.get_snapshot_and_subsequent_sse_triggered_read.message}));
  const recovered=f.provider.snapshot();
  assert.equal(recovered.task.recovering,false);
  assert.equal(recovered.task.messageCodePresent,true);
  assert.equal(recovered.task.messageCode,null);
  assert.equal(recovered.task.stage,koFixtures.get_snapshot_and_subsequent_sse_triggered_read.expected);
  assert.equal(recovered.task.status,'running');
  assert.equal(recovered.task.id,first.task.id);
  assert.equal(recovered.task.runId,first.task.runId);
  assert.equal(recovered.task.request,first.task.request);
  assert.equal(recovered.searchGeneration,7);
  assert.equal(recovered.events[0].score,0);
  assert.deepEqual(recovered.deviceObservation,{age:0,runner:'runner',sllm:false});
  assert.deepEqual(f.calls,[]);
  assert.deepEqual(f.writes,[]);
});

test('null after a pending code and a later terminal state never retain a previous recovery flag',()=>{
  const f=fixture();
  f.send(search({message_code:'runner_restart_pending',message:koFixtures.null_after_a_pending_code_and_a.message}));
  assert.equal(f.provider.snapshot().task.recovering,true);
  f.send(search({message_code:null,message:legacy}));
  assert.equal(f.provider.snapshot().task.recovering,false);
  f.send(search({status:'ended',message_code:'runner_crashed_recovering',message:legacy}));
  assert.equal(f.provider.snapshot().task.recovering,false);
  assert.equal(f.provider.snapshot().task.status,'ended');
  assert.equal(f.provider.snapshot().task.statusLabel,koFixtures.null_after_a_pending_code_and_a.expected);
});

test('disconnect, malformed snapshots and disposed providers preserve their existing stale guards',()=>{
  const f=fixture();
  f.send(search({message_code:'runner_restart_pending',message:legacy}));
  const original=f.provider.snapshot();
  f.bridge.connectionChanged.emit(JSON.stringify({status:'offline',stream:'retrying'}));
  assert.equal(f.provider.snapshot().connected,false);
  assert.deepEqual(f.provider.snapshot().task,original.task);
  f.bridge.snapshotReady.emit(JSON.stringify({home:{},state:{}}));
  f.bridge.connectionChanged.emit(JSON.stringify({status:'ready',stream:'connected'}));
  assert.equal(f.provider.snapshot().connection,'invalid');
  assert.equal(f.provider.snapshot().connected,false);
  const before=f.provider.snapshot();
  f.provider.destroy();
  f.send(search({message_code:null}));
  assert.deepEqual(f.provider.snapshot(),before);
  assert.deepEqual(f.calls,['stop']);
});

test('KO/EN presentation changes do not rewrite coded stage or issue new operations',()=>{
  const handlers=new Map(),events=[],calls=[];
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],
    dispatchEvent(event){events.push(event.type);for(const fn of handlers.get(event.type)||[])fn(event);},
    addEventListener(name,fn){if(!handlers.has(name))handlers.set(name,[]);handlers.get(name).push(fn);}};
  const context=vm.createContext({Intl,document,MutationObserver:class{observe(){}disconnect(){}},
    Event:class{constructor(type){this.type=type;}},
    EfantasCapability:{fromSearch:value=>({request:value.request})},EfantasFeedback:{normalize:()=>({})},
    fetch:()=>calls.push('unexpected HTTP')});
  for(const relative of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','api-data.js'])
    vm.runInContext(fs.readFileSync('deploy/ops_web/static/desktop/'+relative,'utf8'),context);
  const input=search({message_code:'runner_crashed_recovering',message:koFixtures.ko_en_presentation_changes_do_not_rewrite.message});
  const original=JSON.stringify(input);
  let baseline;
  for(const language of ['ko','en','ko']) {
    context.EfantasLocale.setLanguage(language);
    const result=JSON.parse(JSON.stringify(context.EfantasApi.searchPresentation(input)));
    assert.equal(result.stage,input.message);
    assert.equal(result.recovering,true);
    if(baseline)assert.deepEqual(result,baseline);else baseline=result;
  }
  assert.equal(JSON.stringify(input),original);
  assert.deepEqual(events,['app-locale-changed','app-locale-changed']);
  assert.deepEqual(calls,[]);
});

test('normalization does not expose unknown raw code values or alter identity, counts or raw request',()=>{
  const input=search({message_code:{private_path:'synthetic/private/location'},message:legacy});
  const p=packet(input),before=JSON.stringify(p);
  const normalized=normalize(p.home,p.state);
  assert.equal(normalized.task.recovering,false);
  assert.equal(normalized.task.messageCode,null);
  assert.equal(normalized.task.messageCodePresent,true);
  assert.equal(normalized.task.stage,legacy);
  assert.equal(normalized.task.matches,1);
  assert.equal(normalized.task.id,'fixture-query');
  assert.equal(normalized.task.runId,'fixture-run');
  assert.equal(normalized.task.request,koFixtures.normalization_does_not_expose_unknown_raw_code.expected);
  assert.equal(normalized.searchGeneration,7);
  assert.doesNotMatch(JSON.stringify(normalized),/synthetic\/private\/location|private_path/);
  assert.equal(JSON.stringify(p),before);
});
