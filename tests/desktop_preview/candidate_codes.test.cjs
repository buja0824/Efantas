'use strict';
const koFixtures = require('./fixtures/ko/candidate_codes.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
const stamp='2026-10-16T02:03:04Z';
const codes={
  candidate_file_not_found:['candidate_file_not_found','Candidate file not found.'],
  candidate_permission_denied:['no_permission_to_read_the_candidate_file','No permission to read the candidate file.'],
  candidate_unapproved:['the_candidate_has_no_approval_record','The candidate has no approval record.'],
  candidate_invalid:['check_the_candidate_file_format_or_contents','Check the candidate file format or contents.'],
  candidate_check_failed:['the_server_could_not_verify_the_candidate_file_and','The server could not verify the candidate file and approval record.'],
};
const generic='device_operations.the_server_could_not_verify_the_candidate_file_and';
function data(candidate){return{configured:true,enabled:true,compound:true,runner_mode:'auto',query_id:'query-fixture',generation:0,at:'server-time',search_status:'running',
  requested:{enabled:true,runner_mode:'auto'},applied:{runner_mode:'auto',query_id:'query-fixture',started_at:'start-time',channels:['camera-fixture']},in_sync:true,
  attached:{candidate_id:'already-attached',approved_by:'recorded-approver',tau:0,delta:0,valid_s:5},candidate};}
function failed(code,error='Translated failure: private candidate location /private-do-not-store/model.json'){
  return{configured:true,ok:false,error,error_code:code};
}
function harness(){
  const root=vm.createContext({console,Intl,Date}),calls=[];let receive;
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','operations.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),root,{filename:file});
  const bridge={operationsReady:{connect(fn){receive=fn;},disconnect(){receive=null;}},watchOperations(value){calls.push(['watchOperations',value]);}};
  const ui=root.EfantasOperations,store=ui.createStore(bridge);store.setVisible(true);
  return{ui,store,calls,locale:root.EfantasLocale,
    send(candidate){receive(JSON.stringify({name:'aux',status:'ready',data:data(candidate),receivedAt:stamp}));},
    html(){return ui.render(store.snapshot(),{id:'query-fixture'},true,{aux:true});}};
}
function noPrivate(value){assert.doesNotMatch(typeof value==='string'?value:JSON.stringify(value),/private-do-not-store|exception-secret|\/private\/|C:\\\\private|src=x|onerror=/);}

for(const [code,[key,english]] of Object.entries(codes))test('explicit '+code+' controls the displayed reason independently of KO/EN exception wording',()=>{
  const h=harness(),candidate=failed(code),original=plain(candidate);h.send(candidate);
  const normalized=h.store.snapshot().aux.value.candidate;
  assert.equal(normalized.appReasonKey,'device_operations.'+key);assert.equal(normalized.errorCode,code);assert.equal(normalized.ok,false);assert.equal(normalized.configured,true);
  const before=plain(h.store.snapshot()),calls=plain(h.calls),korean=h.html();h.locale.setLanguage('en');const englishHtml=h.html();
  assert.ok(englishHtml.includes(english));assert.doesNotMatch(englishHtml,/Server check passed/);noPrivate(englishHtml);noPrivate(before);
  h.locale.setLanguage('ko');assert.equal(h.html(),korean);assert.deepEqual(plain(h.store.snapshot()),before);assert.deepEqual(h.calls,calls);assert.deepEqual(candidate,original);
  // A refresh may change only translated error prose; it cannot change the
  // normalized reason, approval facts, numeric thresholds or cached state.
  h.send({...candidate,error:koFixtures.shared.error});
  assert.deepEqual(plain(h.store.snapshot()),before);assert.deepEqual(h.calls,calls);noPrivate(h.store.snapshot());
  assert.equal(h.store.snapshot().aux.value.attached.tau,0);assert.equal(h.store.snapshot().aux.value.attached.delta,0);h.store.destroy();
});

test('a structured invalid code overrides misleading unapproved legacy wording',()=>{
  const h=harness();h.send(failed('candidate_invalid',koFixtures.a_structured_invalid_code_overrides_misleading_unapproved.failed_text));
  h.locale.setLanguage('en');assert.match(h.html(),/Check the candidate file format or contents/);assert.doesNotMatch(h.html(),/The candidate has no approval record/);
  assert.equal(h.store.snapshot().aux.value.candidate.ok,false);noPrivate(h.store.snapshot());h.store.destroy();
});

for(const code of [null,'candidate_future_error','Candidate_file_not_found','__proto__','candidate_file_not_found /private-do-not-store/model.json','<img src=x onerror=bad()>',false,0,[],{},['candidate_file_not_found'],{code:'candidate_file_not_found',private:'exception-secret'}])test('explicit unknown/null/malformed '+JSON.stringify(code)+' uses only a generic failed-verification reason',()=>{
  const h=harness();h.send(failed(code,'FileNotFoundError: /private-do-not-store/model.json'));
  const snapshot=h.store.snapshot();assert.equal(snapshot.aux.status,'ready');assert.equal(snapshot.aux.value.candidate.appReasonKey,generic);assert.equal(snapshot.aux.value.candidate.ok,false);
  if(code===null)assert.equal(snapshot.aux.value.candidate.errorCode,null);else assert.equal(Object.hasOwn(snapshot.aux.value.candidate,'errorCode'),false);
  h.locale.setLanguage('en');const html=h.html();assert.match(html,/The server could not verify the candidate file and approval record/);
  assert.doesNotMatch(html,/Candidate file not found\.|No permission to read|The candidate has no approval record\.|Server check passed/);
  noPrivate(html);noPrivate(snapshot);assert.deepEqual(h.calls,[['watchOperations',true]]);h.store.destroy();
});

test('an explicit undefined field also cannot trigger legacy inference in direct normalization',()=>{
  const h=harness(),candidate=failed(undefined,'FileNotFoundError: /private-do-not-store/model.json');
  const normalized=h.ui.normalizeAux(data(candidate)).candidate;assert.equal(normalized.appReasonKey,generic);assert.equal(normalized.ok,false);noPrivate(normalized);h.store.destroy();
});

for(const [error,expected] of [
  ['FileNotFoundError: /private-do-not-store/model.json','candidate_file_not_found'],
  ['PermissionError: /private-do-not-store/model.json','no_permission_to_read_the_candidate_file'],
  [koFixtures.shared.text,'the_candidate_has_no_approval_record'],
  ['JSONDecodeError: exception-secret','check_the_candidate_file_format_or_contents'],
  ['UnicodeDecodeError: exception-secret','check_the_candidate_file_format_or_contents'],
  ['ValueError: exception-secret','check_the_candidate_file_format_or_contents'],
  ['RuntimeError: exception-secret','the_server_could_not_verify_the_candidate_file_and'],
])test('only a missing error_code retains legacy prefix handling for '+error.split(':')[0],()=>{
  const h=harness(),candidate={configured:true,ok:false,error};h.send(candidate);
  const normalized=h.store.snapshot().aux.value.candidate;assert.equal(normalized.appReasonKey,'device_operations.'+expected);assert.equal(Object.hasOwn(normalized,'errorCode'),false);
  h.locale.setLanguage('en');noPrivate(h.html());noPrivate(h.store.snapshot());assert.deepEqual(h.calls,[['watchOperations',true]]);h.store.destroy();
});

for(const explicit of [true,false])test((explicit?'explicit null':'legacy missing code')+' success retains the server approval facts without inventing running state',()=>{
  const h=harness(),candidate={configured:true,ok:true,error:null,candidate_id:'checked-candidate',approved_by:'recorded-approval',kind:'clip',...(explicit?{error_code:null}:{})};
  h.send(candidate);const normalized=h.store.snapshot().aux.value.candidate;
  assert.equal(normalized.ok,true);assert.equal(normalized.appReasonKey,null);assert.equal(normalized.reason,'');assert.equal(normalized.id,'checked-candidate');assert.equal(normalized.approvedBy,'recorded-approval');
  if(explicit)assert.equal(normalized.errorCode,null);else assert.equal(Object.hasOwn(normalized,'errorCode'),false);
  const before=plain(h.store.snapshot());h.locale.setLanguage('en');const html=h.html();assert.match(html,/Server check passed/);assert.match(html,/does not confirm current execution use/);
  assert.deepEqual(plain(h.store.snapshot()),before);assert.deepEqual(h.calls,[['watchOperations',true]]);h.store.destroy();
});

for(const code of [...Object.keys(codes),'candidate_unknown',false,{},[]])test('contradictory successful candidate with non-null code '+JSON.stringify(code)+' cannot be accepted as approval',()=>{
  const h=harness(),candidate={configured:true,ok:true,error:null,candidate_id:'new-candidate',approved_by:'not-assumed',error_code:code};
  h.send(failed('candidate_check_failed'));const previous=plain(h.store.snapshot().aux.value);
  h.send(candidate);const state=h.store.snapshot();assert.equal(state.aux.status,'invalid');assert.deepEqual(plain(state.aux.value),previous);assert.equal(state.aux.value.candidate.ok,false);
  h.locale.setLanguage('en');assert.match(h.html(),/server response format could not be verified/i);assert.doesNotMatch(h.html(),/Server check passed/);
  noPrivate(state);assert.deepEqual(h.calls,[['watchOperations',true]]);h.store.destroy();
});

test('unconfigured explicit-null response keeps the distinct no-candidate state',()=>{
  const h=harness(),value=data({configured:false,ok:false,error:null,error_code:null});value.configured=false;
  const normalized=h.ui.normalizeAux(value);assert.equal(normalized.configured,false);assert.equal(normalized.candidate.ok,false);assert.equal(normalized.candidate.appReasonKey,null);assert.equal(normalized.candidate.errorCode,null);h.store.destroy();
});

test('existing candidate error type validation is retained and malformed text never reaches cached state',()=>{
  const h=harness();h.send(failed('candidate_permission_denied'));const before=plain(h.store.snapshot().aux.value);
  h.send({...failed('candidate_permission_denied'),error:{private:'exception-secret'}});
  assert.equal(h.store.snapshot().aux.status,'invalid');assert.deepEqual(plain(h.store.snapshot().aux.value),before);noPrivate(h.store.snapshot());h.store.destroy();
});
