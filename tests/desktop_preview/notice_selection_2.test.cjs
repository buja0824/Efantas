'use strict';
const koFixtures = require('./fixtures/ko/notice_selection_2.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const source=fs.readFileSync(path.join(desktop,'task-extensions.js'),'utf8');
const catalog=['en.js','ko.js','catalog.js'].map(file=>fs.readFileSync(path.join(desktop,'locales',file),'utf8')).join('\n');
const clone=value=>JSON.parse(JSON.stringify(value));
function harness({language='ko',defaultFile='old.onnx',files=['old.onnx','other.onnx']}={}){
 const context=vm.createContext({console,URL,document:{addEventListener(){},getElementById(){return null;}}});vm.runInContext(catalog,context);
 context.EfantasLocale={t(key,values={},fallback){return (context.EfantasLocaleCatalog.messages[key]?.[language]??fallback).replace(/\{([A-Za-z0-9_]+)\}/g,(all,k)=>values[k]??all);}};
 vm.runInContext(source,context);const ext=context.EfantasTaskExtensions,calls=[];
 ext.install({taskExtensions:{getState(){},watch(){},stateChanged:{connect(){}},installModel:raw=>calls.push(['install',JSON.parse(raw)]),searchModels(raw){
  const value=JSON.parse(raw);calls.push(['search',value]);const current=clone(ext.snapshot().state);
  // Mirror native searchModels: invalid input keeps the model context; an
  // accepted search clears candidates/review before the GET response arrives.
  if(!/^[a-z][a-z -]{0,40}$/.test(value.concept))ext.accept({...current,error:{code:'invalid_search'}});
  else ext.accept({...current,concept:value.concept,source:value.source,candidates:[],model_review:null,error:null,busy:true,can_write:false});
 }}});
 const card={card_id:'hf:fixture/notice-model',source:'hf',format:'onnx',runnable:true,revision:'revision-1',onnx:{file:defaultFile,files:files.map(file=>({file,mb:1}))}};
 const state={server_instance_id:'notice-selection-server',concept:'pothole',sources:[],detectors:[],candidates:[card],can_write:true,busy:false,model_ack_forms:['object','list'],model_review:{mode:'hf',card_id:card.card_id,concept:'pothole',file:defaultFile,notices:[]}};
 ext.accept(state);const draft=ext.snapshot().draft;
 const accept=patch=>ext.accept({...clone(state),...clone(patch)});
 const list=(names,code='file_required')=>({error:{code,details:{files:names.map(file=>({file,mb:2}))}}});
 const html=()=>{const current=ext.snapshot().state;return ext.renderCard(current.candidates.find(c=>c.card_id===card.card_id)||card,current,draft);};
 const choose=file=>ext.action('onnx-file',JSON.stringify([card.card_id,file]));
 const install=()=>{draft.consents.add(card.card_id);ext.action('install-model',card.card_id);};
 const pickerFiles=()=>[...html().matchAll(/data-extension-action="onnx-file" data-value="([^\"]*)"/g)].map(m=>JSON.parse(m[1].replace(/&quot;/g,'"'))[1]);
 return {ext,card,state,draft,calls,accept,list,html,choose,install,pickerFiles};
}
for(const language of ['ko','en'])test(language+': an unselected multiple-file repository asks for a first choice, without claiming a file disappeared',()=>{
 const h=harness({language,defaultFile:null});h.accept(h.list(['new-a.onnx','new-b.onnx']));
 const html=h.html();assert.ok(html.includes(language==='ko'?koFixtures.shared.text:'Select the ONNX file to use.'));
 assert.ok(!html.includes(language==='ko'?koFixtures.shared.text_2:'no longer in the current list'));
 assert.equal((html.match(/aria-pressed="true"/g)||[]).length,0);h.install();assert.deepEqual(h.calls,[]);
 h.choose('new-b.onnx');assert.deepEqual(h.calls,[]);h.install();assert.equal(h.calls.length,1);assert.equal(h.calls[0][1].file,'new-b.onnx');h.ext.destroy();
});
test('an unselected search card is blocked before its first request and offers its only file explicitly',()=>{
 const h=harness({defaultFile:null,files:['only.onnx']});assert.match(h.html(),/te-file-picker/);assert.match(h.html(),new RegExp(koFixtures.an_unselected_search_card_is_blocked_before.pattern));
 h.install();assert.deepEqual(h.calls,[]);h.choose('only.onnx');h.install();assert.equal(h.calls[0][1].file,'only.onnx');h.ext.destroy();
});
for(const code of ['file_required','bad_request'])test(code+': a vanished selected file remains distinct from a first selection',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx'],code));assert.match(h.html(),new RegExp(koFixtures.shared.pattern));h.install();assert.deepEqual(h.calls,[]);
 h.choose('old.onnx');assert.equal(h.draft.files.has(h.card.card_id),false);h.choose('renamed.onnx');assert.match(h.html(),/aria-pressed="true"/);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
for(const code of ['file_required','bad_request'])test(code+': the latest server file list survives a following consent receipt and never resurrects removed search files',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx','new.onnx'],code));h.choose('renamed.onnx');h.install();assert.equal(h.calls[0][1].file,'renamed.onnx');
 const notice={version:'fixture-1',kind:'copyleft',consent_key:'license_notice_copyleft',text:'Exact unaltered — terms  \n<original>',target:{hf_id:'fixture/notice-model',revision:'revision-2',file:'renamed.onnx'}};
 const review={...h.state.model_review,file:'renamed.onnx',notices:[notice]};h.accept({model_review:review,error:{code:'consent_required',details:{notice}}});
 assert.deepEqual(h.pickerFiles(),['renamed.onnx','new.onnx']);assert.match(h.html(),/aria-pressed="true"/);assert.doesNotMatch(h.html(),new RegExp(koFixtures.shared.pattern));
 h.choose('old.onnx');assert.equal(h.draft.files.get(h.card.card_id),'renamed.onnx');h.install();assert.equal(h.calls.length,1);
 h.draft.noticeConsents.add(JSON.stringify([h.card.card_id,notice]));h.install();assert.equal(h.calls.length,2);
 assert.equal(h.calls[1][1].file,'renamed.onnx');assert.equal(h.calls[1][1].consent.license_notice_copyleft.target.revision,'revision-2');h.ext.destroy();
});
test('pending permission transitions and later non-file errors keep the latest valid choices without installing',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.choose('renamed.onnx');
 h.accept({can_write:false,busy:true,error:null});assert.deepEqual(h.pickerFiles(),['renamed.onnx']);h.install();assert.deepEqual(h.calls,[]);
 h.accept({error:{code:'labels_required',details:{labels:['pothole']}}});assert.deepEqual(h.pickerFiles(),['renamed.onnx']);assert.match(h.html(),/aria-pressed="true"/);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('new valid server choices replace the preceding revision list',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.choose('renamed.onnx');h.accept(h.list(['newest.onnx']));assert.deepEqual(h.pickerFiles(),['newest.onnx']);assert.match(h.html(),new RegExp(koFixtures.new_valid_server_choices_replace_the_preceding.pattern));
 h.install();assert.deepEqual(h.calls,[]);h.choose('renamed.onnx');assert.equal(h.draft.files.get(h.card.card_id),'renamed.onnx');h.choose('newest.onnx');h.install();assert.equal(h.calls[0][1].file,'newest.onnx');h.ext.destroy();
});
test('malformed later server choices cannot erase the last valid current list or add invalid files',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.accept({error:{code:'file_required',details:{files:[{file:'bad.txt'},{file:'\u0000x.onnx'}]}}});
 assert.deepEqual(h.pickerFiles(),['renamed.onnx']);h.choose('bad.txt');assert.equal(h.draft.files.has(h.card.card_id),false);h.ext.destroy();
});
test('explicit new search invalidates cached server choices even for the same card and revision',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.draft.concept='pothole';h.ext.action('search-models');assert.deepEqual(clone(h.ext.snapshot().state.candidates),[]);h.accept({error:null,model_review:null});
 assert.deepEqual(h.pickerFiles(),['old.onnx','other.onnx']);assert.equal(h.calls.length,1);assert.equal(h.calls[0][0],'search');h.ext.destroy();
});
for(const change of ['server','concept','revision','metadata','missing-card'])test(change+': remembered file choices cannot cross a changed model context',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));const next={error:null,model_review:null};
 if(change==='server')next.server_instance_id='different-server';else if(change==='concept')next.concept='person';else if(change==='missing-card')next.candidates=[];
 else {next.candidates=[clone(h.card)];if(change==='revision')next.candidates[0].revision='revision-2';else next.candidates[0].license='new-license';}
 h.accept(next);h.accept({error:null,model_review:null});assert.deepEqual(h.pickerFiles(),['old.onnx','other.onnx']);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('presentation-only translated metadata keeps file choices for the same model identity',()=>{
 const h=harness();h.state.candidates[0].quality='Korean explanation';h.ext.accept(clone(h.state));h.accept(h.list(['renamed.onnx']));
 const cards=clone(h.state.candidates);cards[0].quality='English explanation';h.accept({candidates:cards,error:null});assert.deepEqual(h.pickerFiles(),['renamed.onnx']);h.ext.destroy();
});
test('a successful detector registration clears the cached choices',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.accept({detectors:[{...h.card,installed:true}],error:null,model_review:null});
 h.accept({error:null,model_review:null});assert.deepEqual(h.pickerFiles(),['old.onnx','other.onnx']);assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('destroying the renderer removes cached file choices before a new install',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.ext.destroy();h.ext.accept({...h.state,error:null,model_review:null});assert.deepEqual(h.pickerFiles(),['old.onnx','other.onnx']);
});

for(const language of ['ko','en'])for(const invalid of [koFixtures.shared.text_3,'Pothole'])test(language+': rejected '+invalid+' search preserves latest choices, selected file and bound confirmations',()=>{
 const h=harness({language});h.accept(h.list(['renamed.onnx','new.onnx']));h.choose('renamed.onnx');
 const notice={version:'fixture-search',kind:'copyleft',consent_key:'license_notice_copyleft',text:'Exact terms  \n<literal>',target:{hf_id:'fixture/notice-model',revision:'revision-2',file:'renamed.onnx'}};
 h.accept({model_review:{...h.state.model_review,file:'renamed.onnx',notices:[notice]},error:{code:'consent_required',details:{notice}}});
 h.draft.noticeConsents.add(JSON.stringify([h.card.card_id,notice]));h.draft.consents.add(h.card.card_id);h.draft.concept=invalid;h.ext.action('search-models');
 assert.equal(h.ext.snapshot().state.error.code,'invalid_search');assert.deepEqual(h.pickerFiles(),['renamed.onnx','new.onnx']);
 assert.equal(h.draft.files.get(h.card.card_id),'renamed.onnx');assert.match(h.html(),/aria-pressed="true"/);assert.doesNotMatch(h.html(),/old.onnx/);
 assert.ok(h.draft.noticeConsents.has(JSON.stringify([h.card.card_id,notice])));assert.ok(h.draft.consents.has(h.card.card_id));assert.equal(h.calls.length,1);
 h.ext.action('install-model',h.card.card_id);assert.equal(h.calls.length,2);assert.equal(h.calls[1][0],'install');assert.equal(h.calls[1][1].file,'renamed.onnx');
 assert.equal(h.calls[1][1].consent.license_notice_copyleft.text_sha256,h.ext.sha256UTF8(notice.text));h.ext.destroy();
});

for(const language of ['ko','en'])test(language+': accepted same-card search shows an absent old selection and requires a visible explicit choice',()=>{
 const h=harness({language});h.accept(h.list(['renamed.onnx','new.onnx']));h.choose('renamed.onnx');
 h.draft.concept='pothole';h.ext.action('search-models');h.accept({error:null,model_review:null});
 assert.deepEqual(h.pickerFiles(),['old.onnx','other.onnx']);assert.equal(h.draft.files.get(h.card.card_id),'renamed.onnx');
 let html=h.html();assert.ok(html.includes(language==='ko'?koFixtures.shared.text_4:'The selected file is no longer in the current list.'));
 assert.equal((html.match(/aria-pressed="true"/g)||[]).length,0);assert.match(html.match(/<button[^>]+data-extension-action="install-model"[^>]*>/)[0],/ disabled/);
 h.install();assert.equal(h.calls.length,1);assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);
 h.choose('renamed.onnx');assert.equal((h.html().match(/aria-pressed="true"/g)||[]).length,0);assert.equal(h.calls.length,1);
 h.choose('other.onnx');assert.equal((h.html().match(/aria-pressed="true"/g)||[]).length,1);assert.equal(h.calls.length,1);
 h.install();assert.equal(h.calls.length,2);assert.equal(h.calls[1][0],'install');assert.equal(h.calls[1][1].file,'other.onnx');h.ext.destroy();
});
test('a retained file beyond the visible twelve choices cannot be installed through action or options',()=>{
 const names=Array.from({length:13},(_,i)=>'model-'+String(i+1).padStart(2,'0')+'.onnx');
 const h=harness({defaultFile:names[0],files:names});h.choose(names[12]);h.draft.concept='pothole';h.ext.action('search-models');
 const cards=[clone(h.card)];cards[0].onnx.files=cards[0].onnx.files.slice(0,12);h.accept({candidates:cards,error:null,model_review:null});
 assert.deepEqual(h.pickerFiles(),names.slice(0,12));assert.equal(h.draft.files.get(h.card.card_id),names[12]);assert.match(h.html(),new RegExp(koFixtures.a_retained_file_beyond_the_visible_twelve.pattern));
 h.install();assert.equal(h.calls.length,1);assert.throws(()=>h.ext.modelOptions(h.card.card_id,cards[0]),/selected ONNX file/);
 h.choose(names[12]);h.install();assert.equal(h.calls.length,1);h.choose(names[11]);h.install();assert.equal(h.calls[1][1].file,names[11]);h.ext.destroy();
});
test('the current server default outside a truncated first-twelve list is visible, selected and installable',()=>{
 const names=Array.from({length:12},(_,i)=>'checkpoints/epoch_'+String(i+1).padStart(2,'0')+'.onnx');
 const h=harness({defaultFile:'model.onnx',files:names});h.card.onnx.more_files=1;h.card.weights_mb=42.5;h.ext.accept(clone(h.state));
 assert.deepEqual(h.pickerFiles(),[...names,'model.onnx']);const html=h.html();assert.match(html,/model.onnx \(42.5 MB\)/);assert.doesNotMatch(html,new RegExp(koFixtures.the_current_server_default_outside_a_truncated.pattern));
 const pressed=html.match(/<button[^>]*aria-pressed="true"[^>]*>/g)||[];assert.equal(pressed.length,1);assert.match(pressed[0],/model.onnx/);
 assert.deepEqual(h.calls,[]);assert.equal(h.ext.modelOptions(h.card.card_id,h.card).file,'model.onnx');
 h.install();assert.equal(h.calls.length,1);assert.equal(h.calls[0][1].file,'model.onnx');h.ext.destroy();
});
test('a truncated list which already contains its current default never duplicates that row',()=>{
 const names=['model.onnx',...Array.from({length:11},(_,i)=>'checkpoints/epoch_'+String(i+1).padStart(2,'0')+'.onnx')];
 const h=harness({defaultFile:'model.onnx',files:names});h.card.onnx.more_files=1;h.ext.accept(clone(h.state));
 assert.deepEqual(h.pickerFiles(),names);assert.equal(h.pickerFiles().filter(file=>file==='model.onnx').length,1);
 assert.equal((h.html().match(/aria-pressed="true"/g)||[]).length,1);h.install();assert.equal(h.calls[0][1].file,'model.onnx');h.ext.destroy();
});
test('legacy cards without an enumerated list retain their known default without choosing an arbitrary file',()=>{
 const h=harness({defaultFile:'legacy.onnx',files:[]});assert.equal(h.ext.modelOptions(h.card.card_id,h.card).file,'legacy.onnx');h.install();assert.equal(h.calls[0][1].file,'legacy.onnx');h.ext.destroy();
});
test('an absent legacy draft offers the known default for manual reselection only',()=>{
 const h=harness({defaultFile:'legacy.onnx',files:[]});h.draft.files.set(h.card.card_id,'old-hidden.onnx');
 assert.deepEqual(h.pickerFiles(),['legacy.onnx']);assert.match(h.html(),new RegExp(koFixtures.an_absent_legacy_draft_offers_the_known.pattern));h.install();assert.deepEqual(h.calls,[]);
 assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);h.choose('legacy.onnx');assert.deepEqual(h.calls,[]);h.install();assert.equal(h.calls[0][1].file,'legacy.onnx');h.ext.destroy();
});
test('changing an ONNX card to safetensors does not apply an obsolete filename draft',()=>{
 const h=harness();h.choose('other.onnx');const card={...h.card,format:'safetensors',labels:['LABEL_0'],label_map_suggestion:{LABEL_0:'pothole'}};delete card.onnx;
 h.accept({candidates:[card],error:null,model_review:null});h.install();assert.equal(h.calls.length,1);assert.equal('file' in h.calls[0][1],false);h.ext.destroy();
});
test('an empty unknown-default card cannot encode a retained unlisted filename',()=>{
 const h=harness({defaultFile:null,files:[]});h.draft.files.set(h.card.card_id,'hidden.onnx');assert.match(h.html(),new RegExp(koFixtures.an_empty_unknown_default_card_cannot_encode.pattern));
 h.install();assert.deepEqual(h.calls,[]);assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);assert.equal((h.html().match(/aria-pressed="true"/g)||[]).length,0);h.ext.destroy();
});

for(const language of ['ko','en'])test(language+': a previous unlisted draft does not get replaced by the newly visible current default',()=>{
 const names=Array.from({length:12},(_,i)=>'checkpoints/epoch_'+String(i+1).padStart(2,'0')+'.onnx');
 const h=harness({language,defaultFile:'prior.onnx',files:['prior.onnx','stale.onnx']});h.choose('stale.onnx');
 h.draft.concept='pothole';h.ext.action('search-models');const card={...clone(h.card),revision:'revision-2',onnx:{file:'model.onnx',files:names.map(file=>({file,mb:1})),more_files:1}};
 h.accept({candidates:[card],model_review:null,error:null});assert.deepEqual(h.pickerFiles(),[...names,'model.onnx']);assert.equal(h.draft.files.get(h.card.card_id),'stale.onnx');
 const html=h.html();assert.ok(html.includes(language==='ko'?koFixtures.shared.text_4:'The selected file is no longer in the current list.'));
 assert.equal((html.match(/aria-pressed="true"/g)||[]).length,0);h.install();assert.equal(h.calls.length,1);assert.throws(()=>h.ext.modelOptions(h.card.card_id,card),/selected ONNX file/);
 h.choose('model.onnx');assert.equal(h.calls.length,1);h.install();assert.equal(h.calls.length,2);assert.equal(h.calls[1][1].file,'model.onnx');h.ext.destroy();
});
for(const code of ['file_required','bad_request'])test(code+': a later current-server list can remove the truncated card default without resurrecting it',()=>{
 const names=Array.from({length:12},(_,i)=>'checkpoints/epoch_'+String(i+1).padStart(2,'0')+'.onnx');
 const h=harness({defaultFile:'model.onnx',files:names});h.card.onnx.more_files=1;h.ext.accept(clone(h.state));
 assert.ok(h.pickerFiles().includes('model.onnx'));h.accept(h.list(['replacement.onnx'],code));assert.deepEqual(h.pickerFiles(),['replacement.onnx']);
 assert.match(h.html(),new RegExp(koFixtures.shared.pattern));h.install();assert.deepEqual(h.calls,[]);assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);
 h.accept({error:null});assert.deepEqual(h.pickerFiles(),['replacement.onnx']);h.install();assert.deepEqual(h.calls,[]);
 h.choose('model.onnx');assert.equal(h.draft.files.has(h.card.card_id),false);h.choose('replacement.onnx');h.install();assert.equal(h.calls[0][1].file,'replacement.onnx');h.ext.destroy();
});
test('an explicit empty current-server file list remains authoritative until an accepted new search',()=>{
 const h=harness();h.card.onnx.more_files=1;h.ext.accept(clone(h.state));h.accept(h.list([]));
 assert.deepEqual(h.pickerFiles(),[]);assert.match(h.html(),new RegExp(koFixtures.an_explicit_empty_current_server_file_list.pattern));h.install();assert.deepEqual(h.calls,[]);assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);
 h.accept({error:{code:'consent_required',details:{}}});assert.deepEqual(h.pickerFiles(),[]);h.install();assert.deepEqual(h.calls,[]);
 h.accept({error:null});assert.deepEqual(h.pickerFiles(),[]);h.choose('old.onnx');h.install();assert.deepEqual(h.calls,[]);
 h.draft.concept='pothole';h.ext.action('search-models');h.accept({error:null,model_review:null});assert.deepEqual(h.pickerFiles(),['old.onnx','other.onnx']);h.install();assert.equal(h.calls.length,2);h.ext.destroy();
});
test('a formerly valid server list can become empty and cannot be replaced by stale card choices',()=>{
 const h=harness();h.accept(h.list(['renamed.onnx']));h.choose('renamed.onnx');h.accept(h.list([]));
 assert.deepEqual(h.pickerFiles(),[]);assert.match(h.html(),new RegExp(koFixtures.a_formerly_valid_server_list_can_become.pattern));h.install();assert.deepEqual(h.calls,[]);
 h.accept({error:null});assert.deepEqual(h.pickerFiles(),[]);h.install();assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('truncation metadata does not make invalid default filenames selectable',()=>{
 for(const filename of ['weights.gguf','\u0000model.onnx','x'.repeat(4097)+'.onnx']){
  const h=harness({defaultFile:filename,files:['visible.onnx']});h.card.onnx.more_files=1;h.ext.accept(clone(h.state));
  assert.deepEqual(h.pickerFiles(),['visible.onnx']);h.install();assert.deepEqual(h.calls,[]);assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);h.ext.destroy();
 }
});
test('an inconsistent complete list does not claim its omitted default is a truncated recommendation',()=>{
 for(const more of [undefined,0,-1,1.5,'1',true]){
  const h=harness({defaultFile:'unlisted.onnx',files:['visible.onnx']});h.card.onnx.more_files=more;h.ext.accept(clone(h.state));
  assert.deepEqual(h.pickerFiles(),['visible.onnx']);h.install();assert.deepEqual(h.calls,[]);h.ext.destroy();
 }
});
for(const language of ['ko','en'])test(language+': ONNX to safetensors retains only the new server notice despite an old ONNX file draft',()=>{
 const h=harness({language});h.choose('other.onnx');
 const original={version:'sft-old',kind:'copyleft',consent_key:'license_notice_copyleft',text:'Old search terms',target:{hf_id:'fixture/notice-model',revision:'sft-revision-1',file:'model.safetensors'}};
 const current={...clone(original),version:'sft-current',text:'Current original terms  \n<literal>',target:{...original.target,revision:'sft-revision-2'}};
 const card={...clone(h.card),format:'safetensors',revision:'sft-revision-1',labels:['LABEL_0'],label_map_suggestion:{LABEL_0:'pothole'},license_notice:original};delete card.onnx;
 h.accept({candidates:[card],model_review:null,error:null});h.draft.noticeConsents.add(JSON.stringify([card.card_id,original]));h.install();assert.equal(h.calls.length,1);assert.equal('file' in h.calls[0][1],false);
 h.accept({candidates:[card],model_review:{mode:'hf',card_id:card.card_id,concept:'pothole',file:null,notices:[current]},error:{code:'consent_required',details:{notice:current}}});
 const html=h.html();assert.ok(html.includes('Current original terms'));assert.ok(!html.includes('Old search terms'));assert.equal((html.match(/data-extension-notice=/g)||[]).length,1);
 assert.equal(h.draft.files.get(card.card_id),'other.onnx');assert.ok(!h.draft.noticeConsents.has(JSON.stringify([card.card_id,original])));
 h.install();assert.equal(h.calls.length,1);h.draft.noticeConsents.add(JSON.stringify([card.card_id,current]));h.install();assert.equal(h.calls.length,2);
 const body=h.calls[1][1];assert.equal('file' in body,false);assert.equal(body.consent.license_notice_copyleft.version,'sft-current');
 assert.equal(body.consent.license_notice_copyleft.target.revision,'sft-revision-2');assert.equal(body.consent.license_notice_copyleft.text_sha256,h.ext.sha256UTF8(current.text));h.ext.destroy();
});

// A current server response can name a default beyond its capped
// list. The displayed selection, outgoing filename and notice scope must agree.
for(const language of ['ko','en'])test(language+': a renamed server default outside twelve is selected and sent without borrowing stale search size',()=>{
 const h=harness({language});h.card.weights_mb=777;h.ext.accept(clone(h.state));
 const names=Array.from({length:12},(_,i)=>'checkpoints/epoch_'+String(i+1).padStart(2,'0')+'.onnx');
 const details={files:names.map(file=>({file,mb:2})),more_files:1,default_file:'model_final.onnx'};
 h.accept({error:{code:'file_required',details}});
 assert.deepEqual(h.pickerFiles(),[...names,'model_final.onnx']);const html=h.html();
 assert.match(html,language==='ko'?new RegExp(koFixtures.shared.pattern_2):/model_final.onnx \(Unknown\)/);
 const pressed=html.match(/<button[^>]*aria-pressed="true"[^>]*>/g)||[];assert.equal(pressed.length,1);assert.match(pressed[0],/model_final.onnx/);
 assert.doesNotMatch(html,new RegExp(koFixtures.shared.pattern_3));
 assert.equal(h.draft.files.has(h.card.card_id),false);assert.equal(h.ext.modelOptions(h.card.card_id,h.card).file,'model_final.onnx');
 h.install();assert.equal(h.calls.length,1);assert.equal(h.calls[0][1].file,'model_final.onnx');h.ext.destroy();
});
for(const language of ['ko','en'])test(language+': a removed explicit choice leaves the server default visible but requires manual reselection',()=>{
 const h=harness({language});h.choose('other.onnx');
 h.accept({error:{code:'file_required',details:{files:[{file:'replacement.onnx',mb:3}],more_files:1,default_file:'model.onnx'}}});
 assert.deepEqual(h.pickerFiles(),['replacement.onnx','model.onnx']);assert.equal(h.draft.files.get(h.card.card_id),'other.onnx');
 assert.equal((h.html().match(/aria-pressed="true"/g)||[]).length,0);h.install();assert.deepEqual(h.calls,[]);
 assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);
 h.choose('model.onnx');assert.deepEqual(h.calls,[]);h.install();assert.equal(h.calls[0][1].file,'model.onnx');h.ext.destroy();
});
for(const code of ['labels_required','consent_required'])test(code+': the complete server choices and renamed default survive subsequent non-file receipts',()=>{
 const h=harness();h.accept({error:{code:'file_required',details:{files:[{file:'other-current.onnx',mb:2}],more_files:1,default_file:'model_final.onnx'}}});
 h.accept({error:{code,details:{labels:['pothole']}}});
 assert.deepEqual(h.pickerFiles(),['other-current.onnx','model_final.onnx']);assert.equal(h.ext.modelOptions(h.card.card_id,h.card).file,'model_final.onnx');
 assert.match(h.html().match(/<button[^>]*aria-pressed="true"[^>]*>/)[0],/model_final.onnx/);
 h.install();assert.equal(h.calls[0][1].file,'model_final.onnx');h.ext.destroy();
});
test('a current server default drives the bound consent receipt and never revives the search-card notice',()=>{
 const h=harness();
 const old={version:'old',kind:'copyleft',consent_key:'license_notice_copyleft',text:'Old card notice',target:{hf_id:'fixture/notice-model',revision:'revision-1',file:'old.onnx'}};
 const current={version:'current',kind:'copyleft',consent_key:'license_notice_copyleft',text:'Current exact notice',target:{hf_id:'fixture/notice-model',revision:'revision-2',file:'model_final.onnx'}};
 h.card.license_notice=old;h.ext.accept(clone(h.state));
 h.accept({error:{code:'file_required',details:{files:[{file:'other-current.onnx'}],more_files:1,default_file:'model_final.onnx'}}});
 h.accept({model_review:{...h.state.model_review,file:'model_final.onnx',notices:[current]},error:{code:'consent_required',details:{notice:current}}});
 assert.match(h.html(),/Current exact notice/);assert.doesNotMatch(h.html(),/Old card notice/);h.install();assert.deepEqual(h.calls,[]);
 h.draft.noticeConsents.add(JSON.stringify([h.card.card_id,current]));h.install();assert.equal(h.calls.length,1);
 assert.equal(h.calls[0][1].file,'model_final.onnx');assert.equal(h.calls[0][1].consent.license_notice_copyleft.target.file,'model_final.onnx');h.ext.destroy();
});
for(const names of [[],['visible.onnx']])test('explicit server null default overrides the old search default with '+names.length+' current choices',()=>{
 const h=harness();h.accept({error:{code:'file_required',details:{files:names.map(file=>({file,mb:2})),more_files:0,default_file:null}}});
 assert.deepEqual(h.pickerFiles(),names);assert.equal((h.html().match(/aria-pressed="true"/g)||[]).length,0);
 assert.match(h.html(),new RegExp(koFixtures.shared.pattern_4));assert.doesNotMatch(h.html(),new RegExp(koFixtures.shared.pattern));
 h.install();assert.deepEqual(h.calls,[]);assert.throws(()=>h.ext.modelOptions(h.card.card_id,h.card),/selected ONNX file/);
 h.accept({error:null});assert.deepEqual(h.pickerFiles(),names);h.install();assert.deepEqual(h.calls,[]);
 if(names.length){h.choose(names[0]);h.install();assert.equal(h.calls[0][1].file,names[0]);}h.ext.destroy();
});
test('a new server list replaces the cached default including an explicit absent default',()=>{
 const h=harness();h.accept({error:{code:'file_required',details:{files:[],more_files:1,default_file:'model_final.onnx'}}});
 assert.deepEqual(h.pickerFiles(),['model_final.onnx']);assert.equal(h.ext.modelOptions(h.card.card_id,h.card).file,'model_final.onnx');
 h.accept({error:{code:'file_required',details:{files:[{file:'visible.onnx'}],more_files:0,default_file:null}}});
 assert.deepEqual(h.pickerFiles(),['visible.onnx']);h.choose('model_final.onnx');assert.equal(h.draft.files.has(h.card.card_id),false);
 h.install();assert.deepEqual(h.calls,[]);h.accept({error:null});assert.deepEqual(h.pickerFiles(),['visible.onnx']);h.install();assert.deepEqual(h.calls,[]);h.ext.destroy();
});
test('server row sizes are retained and a listed default is not duplicated or replaced with the card size',()=>{
 const h=harness();h.card.weights_mb=777;h.ext.accept(clone(h.state));
 h.accept({error:{code:'file_required',details:{files:[{file:'old.onnx',mb:2}],more_files:0,default_file:'old.onnx'}}});
 assert.deepEqual(h.pickerFiles(),['old.onnx']);assert.match(h.html(),/old.onnx \(2 MB\)/);assert.doesNotMatch(h.html(),/old.onnx \(777 MB\)/);h.ext.destroy();
});
for(const metadata of [{default_file:'not-onnx.txt',more_files:1},{default_file:'\u0000bad.onnx',more_files:1},{default_file:4,more_files:1},{default_file:null,more_files:'1'},{default_file:null,more_files:-1}])test('malformed current-server metadata cannot erase cached valid choices: '+JSON.stringify(metadata),()=>{
 const h=harness();h.accept({error:{code:'file_required',details:{files:[{file:'visible.onnx'}],more_files:1,default_file:'current.onnx'}}});
 h.accept({error:{code:'file_required',details:{files:[{file:'untrusted.onnx'}],...metadata}}});
 assert.deepEqual(h.pickerFiles(),['visible.onnx','current.onnx']);assert.equal(h.ext.modelOptions(h.card.card_id,h.card).file,'current.onnx');h.ext.destroy();
});
for(const size of [0,42.5,null,-1,'42.5'])test('search appended default size uses only a finite nonnegative numeric card size: '+JSON.stringify(size),()=>{
 const h=harness({defaultFile:'model.onnx',files:['other.onnx']});h.card.onnx.more_files=1;h.card.weights_mb=size;h.ext.accept(clone(h.state));
 const expected=typeof size==='number'&&size>=0?size+' MB':koFixtures.shared.expected_text;
 assert.ok(h.html().includes('model.onnx ('+expected+')'));h.ext.destroy();
});
