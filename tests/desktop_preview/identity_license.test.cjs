'use strict';
const koFixtures = require('./fixtures/ko/identity_license.test.json');
const test=require('node:test'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.resolve(__dirname,'../../deploy/ops_web/static/desktop/task-extensions.js'),'utf8');
const clone=value=>JSON.parse(JSON.stringify(value));
const target={hf_id:'fixture/detector',revision:'synthetic-revision',file:'fixture.onnx'};
const before={version:'2026-10-24',kind:'copyleft',consent_key:'license_notice_copyleft',license:'AGPL-3.0',file_license:null,target,text:koFixtures.shared.text};
const after={...before,file_license:'AGPL-3.0+',text:koFixtures.shared.text_2};
const card={card_id:'hf:fixture/detector',source:'hf',revision:'synthetic-revision',format:'onnx',runnable:true,
  onnx:{file:'fixture.onnx',files:[{file:'fixture.onnx',mb:1}]},license_notice:before};
const digest=text=>crypto.createHash('sha256').update(text,'utf8').digest('hex');
function harness(forms=['object','list'],notices=[before]){
  const context=vm.createContext({console,URL,document:{addEventListener(){},getElementById(){return null;}}});
  require('./fixtures/locale_harness.cjs').install(context);
  vm.runInContext(source,context);const ext=context.EfantasTaskExtensions,calls=[];
  ext.install({taskExtensions:{getState(){},watch(){},stateChanged:{connect(){}},
    installModel:raw=>calls.push(JSON.parse(raw)),registerServerModel:raw=>calls.push(JSON.parse(raw))}});
  const state={server_instance_id:'identity-license-fixture',can_write:true,busy:false,concept:'pothole',sources:[],detectors:[],
    model_ack_forms:forms,candidates:[clone(card)],model_review:{mode:'hf',card_id:card.card_id,concept:'pothole',file:'fixture.onnx',notices:clone(notices)}};
  ext.accept(state);const draft=ext.snapshot().draft;
  function check(rows=notices){draft.consents.add(card.card_id);for(const notice of rows)draft.noticeConsents.add(JSON.stringify([card.card_id,notice]));}
  return {ext,calls,state,draft,check};
}

test('notice UTF8 SHA256 agrees with the platform hash for ASCII, Korean, emoji and long text',()=>{
  const h=harness();for(const value of ['', 'abc', koFixtures.notice_utf8_sha256_agrees_with_the_platform.text, '🧪汉字Café', 'x'.repeat(100000)])assert.equal(h.ext.sha256UTF8(value),digest(value));
  assert.throws(()=>h.ext.sha256UTF8('\ud800'));h.ext.destroy();
});
test('advertised object acknowledgement binds the actual displayed text and target',()=>{
  const h=harness();h.check();h.ext.action('install-model',card.card_id);
  assert.deepEqual(h.calls[0].consent,{download:true,license_notice_copyleft:{version:before.version,target,text_sha256:digest(before.text)}});
  assert.notEqual(h.calls[0].consent.license_notice_copyleft.text_sha256,digest(before.text.replace('—',':')));h.ext.destroy();
});
test('same-key pre-download and post-download notices both remain visible and are sent as a list',()=>{
  const h=harness(['object','list'],[before,after]);h.check([before,after]);
  const html=h.ext.renderCard(card,h.state,h.draft);assert.ok(html.includes(koFixtures.same_key_pre_download_and_post_download.includes_text));assert.ok(html.includes(after.text));
  h.ext.action('install-model',card.card_id);
  assert.deepEqual(h.calls[0].consent.license_notice_copyleft,[before,after].map(n=>({version:n.version,target:n.target,text_sha256:digest(n.text)})));h.ext.destroy();
});
test('a missing second notice check prevents installation',()=>{
  const h=harness(['object','list'],[before,after]);h.check([before]);h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('list-only advertisement uses a list even for one notice',()=>{
  const h=harness(['list']);h.check();h.ext.action('install-model',card.card_id);
  assert.equal(h.calls[0].consent.license_notice_copyleft.length,1);h.ext.destroy();
});
test('object-only advertisement cannot silently discard a second same-key notice',()=>{
  const h=harness(['object'],[before,after]);h.check([before,after]);h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('unadvertised old servers retain explicit true acknowledgement compatibility',()=>{
  const h=harness([]);h.check();h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls[0].consent,{license_notice_copyleft:true,download:true});h.ext.destroy();
});
test('translated text preserves the existing check but hashes the copy currently shown',()=>{
  const h=harness();h.check();const next=clone(h.state);next.candidates[0].license_notice.text='Translated notice: preserve  spacing 🧪';next.model_review.notices[0].text=next.candidates[0].license_notice.text;
  h.ext.accept(next);assert.equal(h.draft.noticeConsents.size,1);h.ext.action('install-model',card.card_id);
  assert.equal(h.calls[0].consent.license_notice_copyleft.text_sha256,digest(next.candidates[0].license_notice.text));h.ext.destroy();
});
for(const [name,change] of Object.entries({version:n=>n.version='new-version',target:n=>n.target.file='changed.onnx',file_license:n=>n.file_license='different obligation'}))test(name+' changes invalidate the previous acknowledgement',()=>{
  const h=harness();h.check();const next=clone(h.state);change(next.candidates[0].license_notice);change(next.model_review.notices[0]);h.ext.accept(next);
  assert.equal(h.draft.noticeConsents.size,0);h.ext.action('install-model',card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('server-file acknowledgement uses the shown local-file target instead of a repository target',()=>{
  const h=harness(),notice={...before,target:{sha256:'a'.repeat(64)}};
  h.draft.serverPath='/synthetic/detector.onnx';h.draft.serverConcept='pothole';
  h.ext.accept({...h.state,candidates:[],model_review:{mode:'file',path:h.draft.serverPath,concept:'pothole',notices:[notice]}});
  h.draft.serverConsent=true;h.draft.noticeConsents.add(JSON.stringify(['server-file',notice]));h.ext.action('register-server-model');
  assert.deepEqual(h.calls[0].consent.license_notice_copyleft,{version:notice.version,target:notice.target,text_sha256:digest(notice.text)});h.ext.destroy();
});
test('selecting another ONNX file excludes the default-file notice and retains the server supplied selected-file notice',()=>{
  const h=harness(),selected={...after,target:{...target,file:'other.onnx'}};
  h.draft.files.set(card.card_id,'other.onnx');
  const available={...card,onnx:{...card.onnx,files:[...card.onnx.files,{file:'other.onnx',mb:1}]}};
  h.ext.accept({...h.state,candidates:[available],model_review:{...h.state.model_review,file:'other.onnx',notices:[selected]}});
  h.check([selected]);const html=h.ext.renderCard(available,h.ext.snapshot().state,h.draft);
  assert.ok(!html.includes(koFixtures.selecting_another_onnx_file_excludes_the_default.includes_text));assert.ok(html.includes(selected.text));
  h.ext.action('install-model',card.card_id);
  assert.equal(h.calls[0].file,'other.onnx');
  assert.deepEqual(h.calls[0].consent.license_notice_copyleft,{version:selected.version,target:selected.target,text_sha256:digest(selected.text)});
  h.ext.destroy();
});
for(const execution of [{device:'cuda',provider:'CUDAExecutionProvider',basis:'expected'},{device:'cpu',provider:'CPUExecutionProvider',basis:'expected'},{device:null,provider:null,basis:'unavailable'},null])test('installed ONNX describes expected/unavailable execution '+JSON.stringify(execution),()=>{
  const h=harness(),html=h.ext.renderModels({...h.state,detectors:[{card_id:'file:fixture',runtime:'onnxruntime',classes:['pothole'],execution}]},h.draft);
  assert.ok(!html.includes(koFixtures.shared.includes_text));
  if(execution?.basis==='expected'){assert.ok(html.includes(execution.provider));assert.ok(html.includes(koFixtures.shared.includes_text_2));}
  else assert.ok(html.includes(execution?koFixtures.shared.text_3:koFixtures.shared.text_4));
  h.ext.destroy();
});
