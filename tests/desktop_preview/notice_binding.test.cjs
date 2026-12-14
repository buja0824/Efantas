'use strict';
const koFixtures = require('./fixtures/ko/notice_binding.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const crypto=require('node:crypto');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const clone=value=>JSON.parse(JSON.stringify(value));
const notice={version:'fixture-notice-v1',kind:'copyleft',consent_key:'license_notice_copyleft',license:'AGPL-3.0',file_license:'AGPL-3.0',text:koFixtures.shared.text};
const card={card_id:'hf:fixture/detector',source:'hf',revision:'fixture-revision',title:'Synthetic detector',license:'AGPL-3.0',commercial_use:'conditional',runnable:true,format:'onnx',runtime:'onnxruntime',weights_mb:2,
  why_not:koFixtures.shared.why_not,label_map_basis:koFixtures.shared.label_map_basis,quality:koFixtures.shared.quality,license_note:koFixtures.shared.license_note,obligations:[koFixtures.shared.obligations_text,koFixtures.shared.obligations_text_2],
  onnx:{file:'fixture.onnx',files:[{file:'fixture.onnx',mb:2}],check:koFixtures.shared.check},export_hint:{what:koFixtures.shared.what,caution:koFixtures.shared.caution,example:'fixture export --onnx'},license_notice:notice};
const translated=value=>{const next=clone(value),c=next.candidates[0];
  Object.assign(c,{why_not:'Server guidance',label_map_basis:'from class names',quality:'Not measured',license_note:'Terms guidance',obligations:['Keep notices','Share alike']});
  c.onnx.check='Check after downloading';c.export_hint.what='Preparation method';c.export_hint.caution='Check before running';c.license_notice.text='Model terms — please read them.';
  return next;};
function harness(bound=false){
  const calls=[],events={},panel={addEventListener:(name,fn)=>events[name]=fn,querySelectorAll:()=>[],querySelector:()=>null};
  const context=vm.createContext({console,URL,document:{getElementById:()=>null,addEventListener(){}}});
  vm.runInContext(fs.readFileSync(path.join(desktop,'task-extensions.js'),'utf8'),context);
  const ext=context.EfantasTaskExtensions;
  ext.install({taskExtensions:{getState(){},watch(){},stateChanged:{connect(){}},installModel:raw=>calls.push(['install',JSON.parse(raw)]),registerServerModel:raw=>calls.push(['register',JSON.parse(raw)])}});
  const state={server_instance_id:'fixture-server',can_write:true,busy:false,concept:'pothole',sources:[],candidates:[clone(card)],detectors:[]};
  if(bound){
    const examples=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
    state.model_ack_forms=clone(examples['capabilities.current'].body.data.model_library.license_notice.ack.forms);
    state.candidates[0].license_notice.target={hf_id:'fixture/detector',revision:'fixture-revision',file:'fixture.onnx'};
  }
  ext.accept(state);
  context.document.getElementById=()=>panel;ext.install({});context.document.getElementById=()=>null;
  const draft=ext.snapshot().draft;
  const checked=(key,n,check=true)=>events.change({target:{dataset:{extensionNotice:JSON.stringify([key,n])},checked:check}});
  const acknowledge=()=>{draft.consents.add(card.card_id);checked(card.card_id,state.candidates[0].license_notice);draft.serverConsent=true;};
  return {ext,calls,state,draft,checked,acknowledge,html:()=>ext.renderModels(ext.snapshot().state,draft)};
}
test('legacy server translated copy retains bool consent and submits only on click',()=>{
  const h=harness();h.acknowledge();const original=JSON.stringify(h.state),next=translated(h.state),before=JSON.stringify(next);
  for(const state of [next,h.state,next]){
    h.ext.accept(state);assert.equal(h.draft.consents.has(card.card_id),true);assert.equal(h.draft.serverConsent,true);
    assert.match(h.html(),/data-extension-notice="[^"]+" checked/);assert.deepEqual(h.calls,[]);
  }
  assert.equal(JSON.stringify(h.state),original);assert.equal(JSON.stringify(next),before);
  assert.ok(h.html().includes('Model terms — please read them.'));
  h.ext.action('install-model',card.card_id);assert.equal(h.calls.length,1);
  assert.deepEqual(h.calls[0],['install',{card_id:card.card_id,concept:'pothole',file:'fixture.onnx',consent:{license_notice_copyleft:true,download:true}}]);
  h.ext.destroy();
});
test('current server copy preserves explicit checks and hashes the exact currently shown UTF8 text',()=>{
  const h=harness(true);h.acknowledge();const next=translated(h.state);h.ext.accept(next);
  assert.deepEqual(h.calls,[]);assert.match(h.html(),/data-extension-notice="[^\"]+" checked/);
  h.ext.action('install-model',card.card_id);assert.equal(h.calls.length,1);
  const n=next.candidates[0].license_notice;
  assert.deepEqual(h.calls[0],['install',{card_id:card.card_id,concept:'pothole',file:'fixture.onnx',consent:{
    license_notice_copyleft:{version:n.version,target:n.target,text_sha256:crypto.createHash('sha256').update(n.text,'utf8').digest('hex')},download:true}}]);
  h.ext.destroy();
});
test('translated notice stays unchecked until a user checks it and can be unchecked across languages',()=>{
  const h=harness(),next=translated(h.state);h.draft.consents.add(card.card_id);h.ext.accept(next);
  assert.doesNotMatch(h.html(),/data-extension-notice="[^"]+" checked/);h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls,[]);
  h.checked(card.card_id,next.candidates[0].license_notice);h.ext.accept(h.state);
  assert.match(h.html(),/data-extension-notice="[^"]+" checked/);
  h.checked(card.card_id,h.state.candidates[0].license_notice,false);
  assert.equal(h.draft.noticeConsents.size,0);h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});

const changes={
  'notice consent key':c=>c.license_notice.consent_key='license_notice_unclear',
  'notice version':c=>c.license_notice.version='fixture-notice-v2',
  'notice kind':c=>c.license_notice.kind='unclear',
  'notice license':c=>c.license_notice.license='GPL-3.0',
  'notice file license':c=>c.license_notice.file_license='GPL-3.0',
  'unknown notice metadata':c=>c.license_notice.future={policy:'new'},
  'unknown notice language':c=>c.license_notice.language='en',
  'notice removal':c=>delete c.license_notice,
  'model ID':c=>c.card_id='hf:fixture/other',
  'model revision':c=>c.revision='fixture-revision-2',
  'model license':c=>c.license='GPL-3.0',
  'model commercial policy':c=>c.commercial_use='noncommercial',
  'model source':c=>c.source='file',
  'model runtime':c=>c.runtime='other-runtime',
  'model availability':c=>c.runnable=false,
  'model installation':c=>c.installed=true,
  'model file':c=>c.onnx.file='other.onnx',
  'execution example':c=>c.export_hint.example='fixture changed-command',
  'unknown model field':c=>c.future={policy:'new'},
  'unknown ONNX field':c=>c.onnx.future={check:'new'},
  'display field missing':c=>delete c.why_not,
  'display field type':c=>c.why_not={message:'new'},
  'notice text type':c=>c.license_notice.text=['invalid'],
  'obligation added':c=>c.obligations.push('new obligation'),
  'obligation removed':c=>c.obligations.pop(),
  'obligation item type':c=>c.obligations[0]={message:'new'},
  'obligation field type':c=>c.obligations={message:'new'},
};
for(const [name,change] of Object.entries(changes))test(name+' revokes previous model and notice consent',()=>{
  const h=harness();h.acknowledge();const next=translated(h.state);change(next.candidates[0]);h.ext.accept(next);
  assert.equal(h.draft.consents.size,0);assert.equal(h.draft.noticeConsents.size,0);assert.equal(h.draft.serverConsent,false);
  h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('adding a notice requires a new explicit model acknowledgement',()=>{
  const h=harness(),without=clone(h.state);delete without.candidates[0].license_notice;h.ext.accept(without);h.draft.consents.add(card.card_id);
  h.ext.accept(h.state);assert.equal(h.draft.consents.size,0);assert.doesNotMatch(h.html(),/data-extension-notice="[^"]+" checked/);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('candidate list changes keep the existing conservative consent scope',()=>{
  const h=harness();h.acknowledge();h.ext.accept({...h.state,candidates:[...h.state.candidates,{card_id:'hf:fixture/second',source:'hf'}]});
  assert.equal(h.draft.consents.size,0);assert.equal(h.draft.noticeConsents.size,0);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('unversioned notices retain exact-text consent binding',()=>{
  const h=harness(),old=clone(h.state);delete old.candidates[0].license_notice.version;h.ext.accept(old);h.draft.consents.add(card.card_id);h.checked(card.card_id,old.candidates[0].license_notice);
  const next=clone(old);next.candidates[0].license_notice.text='Changed unversioned notice';h.ext.accept(next);
  assert.equal(h.draft.consents.size,0);assert.equal(h.draft.noticeConsents.size,0);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('post-download notice updates retain unchanged checks, require added notice checks and revoke removed or changed notices',()=>{
  const h=harness();h.draft.serverPath='/synthetic/fixture.onnx';h.draft.serverConcept='pothole';
  const review={mode:'file',path:h.draft.serverPath,concept:'pothole',notices:[clone(notice)]};
  const current={...h.state,model_review:review};h.ext.accept(current);h.draft.serverConsent=true;h.checked('server-file',notice);
  const next=clone(current);next.model_review.notices[0].text='Translated post-download notice';h.ext.accept(next);
  assert.equal(h.draft.serverConsent,true);assert.match(h.ext.renderServerFile(next,h.draft),/data-extension-notice="[^"]+" checked/);assert.deepEqual(h.calls,[]);
  for(const [update,kept] of [[r=>r.notices.push({...notice,consent_key:'license_notice_unclear'}),1],[r=>r.notices.pop(),0],[r=>r.notices[0].version='new-version',0]]){
    h.ext.accept(current);h.draft.serverConsent=true;h.checked('server-file',notice);const changed=clone(current);update(changed.model_review);h.ext.accept(changed);
    assert.equal(h.draft.serverConsent,false);assert.equal(h.draft.noticeConsents.size,kept);assert.deepEqual(h.calls,[]);
    if(kept){const html=h.ext.renderServerFile(changed,h.draft);assert.equal((html.match(/data-extension-notice="[^"]+" checked/g)||[]).length,1);assert.equal((html.match(/data-extension-notice=/g)||[]).length,2);}
  }
  h.ext.destroy();
});
