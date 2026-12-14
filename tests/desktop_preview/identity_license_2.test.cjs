'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.resolve(__dirname,'../../deploy/ops_web/static/desktop/task-extensions.js'),'utf8');
const catalog=['en.js','ko.js','catalog.js'].map(file=>fs.readFileSync(path.resolve(__dirname,'../../deploy/ops_web/static/desktop/locales',file),'utf8')).join('\n');
const clone=v=>JSON.parse(JSON.stringify(v));
const sha=text=>crypto.createHash('sha256').update(text,'utf8').digest('hex');
const notice=(format='onnx',kind='copyleft',revision='before')=>({version:'2026-10-24',kind,consent_key:'license_notice_'+kind,
 license:kind==='copyleft'?'AGPL-3.0':'unknown',file_license:null,target:{hf_id:'fixture/detector',revision,file:format==='onnx'?'fixture.onnx':'model.safetensors'},text:'Original license: '+kind+'\n  Verbatim 🧪'});
function harness({format='onnx',kind='copyleft',language='ko',before=notice(format,kind),rows=[]}={}){
 const context=vm.createContext({console,URL,document:{addEventListener(){},getElementById(){return null;}}});vm.runInContext(catalog,context);
 context.EfantasLocale={t(key,values={},fallback){const s=context.EfantasLocaleCatalog.messages[key]?.[language]??fallback;return s.replace(/\{([A-Za-z0-9_]+)\}/g,(all,k)=>values[k]??all);}};
 vm.runInContext(source,context);const ext=context.EfantasTaskExtensions,calls=[];
 ext.install({taskExtensions:{getState(){},watch(){},stateChanged:{connect(){}},installModel:raw=>calls.push(JSON.parse(raw))}});
 const card={card_id:'hf:fixture/detector',source:'hf',format,runnable:true,revision:'before',license_notice:clone(before),...(format==='onnx'?{onnx:{file:'fixture.onnx'}}:{})};
 const state={server_instance_id:'fixture-server',can_write:true,busy:false,concept:'pothole',sources:[],detectors:[],model_ack_forms:['object','list'],candidates:[card],
 model_review:rows.length?{mode:'hf',card_id:card.card_id,concept:'pothole',file:format==='onnx'?'fixture.onnx':undefined,notices:clone(rows)}:null};
 ext.accept(state);const draft=ext.snapshot().draft;
 const check=rows=>{draft.consents.add(card.card_id);for(const n of rows)draft.noticeConsents.add(JSON.stringify([card.card_id,n]));};
 return {ext,calls,card,state,draft,check};
}
for(const language of ['ko','en'])for(const kind of ['copyleft','unclear'])test(language+' '+kind+' safetensors displays an explicit original notice and bound confirmation before installation',()=>{
 const h=harness({format:'safetensors',kind,language});h.draft.consents.add(h.card.card_id);
 let html=h.ext.renderCard(h.card,h.state,h.draft);assert.match(html,/te-license-notice/);assert.match(html,/data-extension-notice/);
 assert.ok(html.includes(h.card.license_notice.text));assert.match(html,/data-extension-action="install-model"[^>]* disabled/);
 h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,0);
 h.check([h.card.license_notice]);html=h.ext.renderCard(h.card,h.state,h.draft);assert.doesNotMatch(html,/data-extension-action="install-model"[^>]* disabled/);
 h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 assert.deepEqual(h.calls[0].consent['license_notice_'+kind],{version:h.card.license_notice.version,target:h.card.license_notice.target,text_sha256:sha(h.card.license_notice.text)});
 assert.equal(h.calls[0].file,undefined);h.ext.destroy();
});
for(const format of ['onnx','safetensors'])for(const newKind of ['copyleft','unclear'])test(format+' '+newKind+' server revision notice replaces a stale search-card notice and requires a fresh explicit check',()=>{
 const before=notice(format),after=notice(format,newKind,'after'),h=harness({format,before,rows:[after]});h.check([before]);
 const html=h.ext.renderCard(h.card,h.state,h.draft);assert.equal((html.match(/te-license-notice/g)||[]).length,1);
 assert.ok(!html.includes('&quot;revision&quot;:&quot;before&quot;'));h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,0);
 h.check([after]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 assert.deepEqual(h.calls[0].consent[after.consent_key],{version:after.version,target:after.target,text_sha256:sha(after.text)});h.ext.destroy();
});
test('a same-text bound server notice supersedes a targetless candidate without duplicate confirmation',()=>{
 const before=notice();delete before.target;const after=notice(),h=harness({before,rows:[after]});
 const html=h.ext.renderCard(h.card,h.state,h.draft);assert.equal((html.match(/te-license-notice/g)||[]).length,1);
 h.check([after]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 assert.deepEqual(h.calls[0].consent.license_notice_copyleft,{version:after.version,target:after.target,text_sha256:sha(after.text)});h.ext.destroy();
});
test('same-target pre and post download notices with distinct file information remain separately required',()=>{
 const before=notice(),after={...notice(),file_license:'AGPL-3.0+',text:'File obligations remain distinct.'},h=harness({before,rows:[before,after]});
 assert.equal((h.ext.renderCard(h.card,h.state,h.draft).match(/te-license-notice/g)||[]).length,2);
 h.check([after]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,0);
 h.check([before]);h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,1);
 assert.equal(h.calls[0].consent.license_notice_copyleft.length,2);h.ext.destroy();
});
