'use strict';
const koFixtures = require('./fixtures/ko/notice_selection.test.json');
const test=require('node:test'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const source=fs.readFileSync(path.join(desktop,'task-extensions.js'),'utf8');
const catalog=['en.js','ko.js','catalog.js'].map(file=>fs.readFileSync(path.join(desktop,'locales',file),'utf8')).join('\n');
const clone=v=>JSON.parse(JSON.stringify(v)),sha=v=>crypto.createHash('sha256').update(v,'utf8').digest('hex');
const before={version:'fixture-v1',kind:'copyleft',consent_key:'license_notice_copyleft',license:'AGPL-3.0',file_license:null,
 target:{hf_id:'fixture/detector',revision:'fixture-revision',file:'a.onnx'},text:'Original terms — keep  spaces\n<literal> 🧪'};
const after={...before,file_license:'AGPL-3.0+',text:'Additional embedded obligations.'};
function harness({language='ko',notices=[before],review=true}={}){
 const context=vm.createContext({console,URL,document:{addEventListener(){},getElementById(){return null;}}});vm.runInContext(catalog,context);
 context.EfantasLocale={t(key,values={},fallback){const s=context.EfantasLocaleCatalog.messages[key]?.[language]??fallback;return s.replace(/\{([A-Za-z0-9_]+)\}/g,(all,k)=>values[k]??all);}};
 vm.runInContext(source,context);const ext=context.EfantasTaskExtensions,calls=[];
 ext.install({taskExtensions:{getState(){},watch(){},stateChanged:{connect(){}},installModel:raw=>calls.push(JSON.parse(raw)),registerServerModel:raw=>calls.push(JSON.parse(raw))}});
 const card={card_id:'hf:fixture/detector',source:'hf',format:'onnx',runnable:true,revision:'fixture-revision',
 onnx:{file:'a.onnx',files:[{file:'a.onnx',mb:1},{file:'b.onnx',mb:2}]},license_notice:clone(before)};
 const state={server_instance_id:'notice-selection-fixture',can_write:true,busy:false,concept:'pothole',sources:[],detectors:[],model_ack_forms:['object','list'],candidates:[card],
 model_review:review?{mode:'hf',card_id:card.card_id,concept:'pothole',file:'a.onnx',notices:clone(notices)}:null};
 ext.accept(state);const draft=ext.snapshot().draft;
 const check=rows=>{draft.consents.add(card.card_id);for(const n of rows)draft.noticeConsents.add(JSON.stringify([card.card_id,n]));};
 const html=()=>{const current=ext.snapshot().state;return ext.renderCard(current.candidates.find(c=>c.card_id===card.card_id)||card,current,draft);};
 return {ext,card,state,draft,calls,check,html};
}
for(const language of ['ko','en'])test(language+': another selected file shows original read-only terms before a correctly labelled explicit request',()=>{
 const h=harness({language,review:false});h.ext.action('onnx-file',JSON.stringify([h.card.card_id,'b.onnx']));h.draft.consents.add(h.card.card_id);
 let html=h.html();assert.ok(html.includes('Original terms — keep  spaces\n&lt;literal&gt; 🧪'));
 assert.match(html,/te-license-preview/);assert.match(html,/data-preserve-text/);assert.doesNotMatch(html,/data-extension-notice=/);
 assert.ok(html.includes(language==='en'?'Check selected file terms':koFixtures.shared.text));
 assert.ok(html.includes('a.onnx'));assert.deepEqual(h.calls,[]);
 h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[{card_id:h.card.card_id,concept:'pothole',file:'b.onnx',consent:{download:true}}]);
 const selected={...before,target:{...before.target,file:'b.onnx'}},next={...h.state,model_review:{mode:'hf',card_id:h.card.card_id,concept:'pothole',file:'b.onnx',notices:[selected]}};
 h.ext.accept(next);html=h.html();assert.doesNotMatch(html,/te-license-preview/);assert.match(html,/data-extension-notice=/);
 h.draft.consents.add(h.card.card_id);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 h.check([selected]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,2);
 assert.deepEqual(h.calls[1].consent.license_notice_copyleft,{version:selected.version,target:selected.target,text_sha256:sha(selected.text)});h.ext.destroy();
});
test('a new post-download notice retains the already checked unchanged pre-download notice',()=>{
 const h=harness();h.check([before]);const next=clone(h.state);next.model_review.notices.push(after);h.ext.accept(next);
 assert.equal(h.draft.noticeConsents.size,1);let html=h.html();assert.equal((html.match(/data-extension-notice="[^"]+" checked/g)||[]).length,1);
 assert.equal((html.match(/data-extension-notice=/g)||[]).length,2);h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[]);
 h.check([after]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 assert.deepEqual(h.calls[0].consent.license_notice_copyleft,[before,after].map(n=>({version:n.version,target:n.target,text_sha256:sha(n.text)})));h.ext.destroy();
});
test('changed notice metadata loses only its own check while unchanged notice stays checked',()=>{
 const h=harness({notices:[before,after]});h.check([before,after]);const next=clone(h.state);next.model_review.notices[1]={...after,file_license:'new obligations'};h.ext.accept(next);
 assert.equal(h.draft.noticeConsents.size,1);assert.equal(JSON.parse([...h.draft.noticeConsents][0])[1].text,before.text);
 h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('removed server-file notices are discarded without clearing another unchanged notice',()=>{
 const h=harness(),one={...before,target:{sha256:'a'.repeat(64)}},two={...after,consent_key:'license_notice_unclear',kind:'unclear',target:{sha256:'a'.repeat(64)}};
 h.draft.serverPath='/synthetic/detector.onnx';h.draft.serverConcept='pothole';const current={...h.state,candidates:[],model_review:{mode:'file',path:h.draft.serverPath,concept:'pothole',notices:[one,two]}};h.ext.accept(current);
 for(const n of [one,two])h.draft.noticeConsents.add(JSON.stringify(['server-file',n]));
 h.ext.accept({...current,model_review:{...current.model_review,notices:[two]}});
 assert.equal(h.draft.noticeConsents.size,1);assert.equal(JSON.parse([...h.draft.noticeConsents][0])[1].consent_key,two.consent_key);h.ext.destroy();
});
for(const change of [s=>s.server_instance_id='other-server',s=>s.concept='other',s=>s.candidates[0].revision='other-revision'])test('a model/server scope change still clears prior notice checks '+change,()=>{
 const h=harness();h.check([before]);const next=clone(h.state);change(next);h.ext.accept(next);assert.equal(h.draft.noticeConsents.size,0);h.ext.destroy();
});
test('native pending requests can revoke write readiness without losing an unchanged bound notice',()=>{
 const h=harness(),review={...h.state.model_review,notices:[before,after]};h.check([before]);h.ext.accept({...h.state,can_write:false,busy:true,model_review:review});
 assert.equal(h.draft.noticeConsents.size,1);h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[]);
 h.ext.accept({...h.state,model_review:review});assert.equal(h.draft.noticeConsents.size,1);assert.equal(h.draft.consents.size,0);
 h.draft.consents.add(h.card.card_id);h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[]);
 h.check([after]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 assert.equal(h.calls[0].consent.license_notice_copyleft.length,2);h.ext.destroy();
});
test('a superseding server revision drops old target checks even when text is identical',()=>{
 const h=harness();h.check([before]);const changed={...before,target:{...before.target,revision:'new-revision'}},next={...h.state,model_review:{...h.state.model_review,notices:[changed]}};h.ext.accept(next);
 assert.equal(h.draft.noticeConsents.size,0);h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('legacy bad_request with the current single-file list keeps a replacement picker until explicit reselection',()=>{
 const h=harness(),next=clone(h.state);next.candidates[0].onnx.files=[{file:'a.onnx',mb:1}];next.error={code:'bad_request',details:{files:[{file:'renamed.onnx',mb:3}]}};h.ext.accept(next);
 let html=h.html();assert.match(html,/te-file-picker/);assert.ok(html.includes('renamed.onnx'));assert.ok(html.includes(koFixtures.legacy_bad_request_with_the_current_single.includes_text));
 h.draft.consents.add(h.card.card_id);h.ext.action('install-model',h.card.card_id);assert.deepEqual(h.calls,[]);
 h.ext.action('onnx-file',JSON.stringify([h.card.card_id,'renamed.onnx']));html=h.html();assert.ok(html.includes('renamed.onnx'));assert.match(html,/aria-pressed="true"/);assert.deepEqual(h.calls,[]);
 h.draft.consents.add(h.card.card_id);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls[0].file,'renamed.onnx');h.ext.destroy();
});
test('malformed server file choices cannot offer or select a fabricated file',()=>{
 const h=harness(),next=clone(h.state);next.error={code:'bad_request',details:{files:[{file:42},{file:'not-an-onnx.txt'}]}};h.ext.accept(next);h.ext.action('onnx-file',JSON.stringify([h.card.card_id,'not-an-onnx.txt']));
 assert.equal(h.draft.files.has(h.card.card_id),false);assert.ok(!h.html().includes('not-an-onnx.txt'));h.ext.destroy();
});
