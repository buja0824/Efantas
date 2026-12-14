
const koFixtures = require('./fixtures/ko/task_extensions_locale.test.json');
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const originalNotice={consent_key:'future_terms',text:koFixtures.shared.text,version:'fixture-v2',language:'ko',extra:{digest:'fixture'}};
const card={card_id:'hf:fixture/onnx',title:'fixture.onnx',source:'hf',format:'onnx',runtime:'onnxruntime',runnable:true,
  license:'apache-2.0',commercial_use:'allowed',weights_mb:1500,license_notice:originalNotice,
  onnx:{file:'detector.onnx',files:[{file:'detector.onnx',mb:1500},{file:'small.onnx',mb:100}]}};
const unescape=value=>value.replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&');

function harness(){
  const listeners=new Map(),calls=[];
  const document={activeElement:null,documentElement:{lang:'ko'},querySelectorAll:()=>[],
    addEventListener:(name,fn)=>{const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},
    dispatchEvent:event=>{for(const fn of listeners.get(event.type)||[])fn(event);},
    getElementById:id=>id==='task-extensions-panel'?panel:null};
  // These small DOM objects exercise renderer focus and disclosure restoration without a browser dependency.
  const panel={events:{},fields:[],details:[],html:'',
    addEventListener(name,fn){this.events[name]=fn;},contains:node=>node?.panel===panel,
    querySelectorAll(selector){
      if(selector==='details[data-preserve-open]')return this.details;
      const attribute=selector.match(/^\[(data-extension-[a-z-]+)\]$/)?.[1];
      return attribute?this.fields.filter(node=>node.hasAttribute(attribute)):[];
    },
    set innerHTML(html){
      this.html=html;this.fields=[];this.details=[];
      for(const row of html.matchAll(/<(input|textarea)\b([^>]+)>(?:([^<]*)<\/textarea>)?/g)){
        const attrs=Object.fromEntries([...row[2].matchAll(/([a-z-]+)="([^"]*)"/g)].map(m=>[m[1],unescape(m[2])]));
        if(!Object.keys(attrs).some(key=>key.startsWith('data-extension-')))continue;
        const node={panel,tagName:row[1].toUpperCase(),type:attrs.type||'text',value:row[1]==='textarea'?unescape(row[3]||''):attrs.value||'',scrollTop:0,
          selectionStart:0,selectionEnd:0,hasAttribute:key=>Object.hasOwn(attrs,key),getAttribute:key=>attrs[key],
          focus(){document.activeElement=this;},setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;}};
        this.fields.push(node);
      }
      for(const row of html.matchAll(/<details\b([^>]+)>/g)){
        if(!row[1].includes('data-preserve-open'))continue;
        const attrs=Object.fromEntries([...row[1].matchAll(/([a-z-]+)="([^"]*)"/g)].map(m=>[m[1],unescape(m[2])]));
        this.details.push({panel,id:attrs.id,dataset:{extensionDisclosure:attrs['data-extension-disclosure']},open:/\bopen\b/.test(row[1].replace(/data-preserve-open/g,'')),matches:()=>true});
      }
    },get innerHTML(){return this.html;}};
  const context=vm.createContext({Intl,URL,Event:class Event{constructor(type){this.type=type;}},document,
    MutationObserver:class{observe(){}disconnect(){}},console});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','task-extensions.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const ext=context.EfantasTaskExtensions,locale=context.EfantasLocale;
  const bridge={getState:()=>{},watch:()=>{},stateChanged:{connect:()=>{}},installModel:value=>calls.push(['install',JSON.parse(value)]),
    registerServerModel:value=>calls.push(['register',JSON.parse(value)]),refresh:()=>calls.push(['refresh']),copyExportExample:value=>calls.push(['copy',value])};
  ext.install({taskExtensions:bridge},null);
  const state={server_instance_id:'fixture-server',can_write:true,busy:false,concept:'pothole',
    sources:[{source:'hf',name:'Hugging Face',search:true}],candidates:[card],detectors:[]};
  ext.accept(state);panel.innerHTML=ext.render({task_options:{}},'models');ext.afterRender();
  return {ext,locale,panel,document,calls,state,context};
}

test('KO/EN model search and ONNX controls use catalog keys and keep identifiers and original notices',()=>{
  const {ext,locale,panel,calls}=harness();
  assert.match(panel.innerHTML,new RegExp(koFixtures.ko_en_model_search_and_onnx_controls.pattern));assert.match(panel.innerHTML,new RegExp(koFixtures.ko_en_model_search_and_onnx_controls.pattern_2));
  locale.setLanguage('en');
  for(const text of ['Prepare additional models','Search models','Register this model','Class names and target mapping','Register an existing ONNX file','Commercial use allowed','1.5 GB'])assert.ok(panel.innerHTML.includes(text),text);
  assert.match(panel.innerHTML,new RegExp(koFixtures.ko_en_model_search_and_onnx_controls.pattern_3));
  assert.match(panel.innerHTML,/data-preserve-text/);assert.match(panel.innerHTML,/hf:fixture\/onnx/);
  assert.deepEqual(calls,[]);assert.equal(locale.setLanguage('ja'),false);assert.equal(locale.setLanguage('zh-Hans'),false);
  locale.setLanguage('ko');assert.match(panel.innerHTML,new RegExp(koFixtures.ko_en_model_search_and_onnx_controls.pattern_2));assert.deepEqual(calls,[]);ext.destroy();
});

test('changing language retains draft labels, exact consent, selected files, disclosure state and caret without writes',()=>{
  const {ext,locale,panel,document,calls,state}=harness(),draft=ext.snapshot().draft;
  draft.concept='pothole';draft.files.set(card.card_id,'detector.onnx');draft.labels.set(card.card_id,'crack\npothole');
  draft.maps.set(card.card_id,'{"pothole":"pothole"}');draft.consents.add(card.card_id);
  draft.noticeConsents.add(JSON.stringify([card.card_id,originalNotice]));draft.serverPath=koFixtures.changing_language_retains_draft_labels_exact_consent.server_path;
  draft.serverConcept='pothole';draft.serverConsent=true;
  panel.innerHTML=ext.render({task_options:{}},'models');ext.afterRender();
  const classes=panel.details.find(row=>row.dataset.extensionDisclosure==='onnx-classes:'+card.card_id);
  classes.open=true;
  panel.events.click({target:{closest:selector=>selector==='summary'?{parentElement:classes}:null}});
  classes.open=false;
  const server=panel.details.find(row=>row.id==='task-server-model');server.open=true;
  const textarea=panel.fields.find(row=>row.getAttribute('data-extension-labels')===card.card_id);
  textarea.focus();textarea.setSelectionRange(2,8);textarea.scrollTop=19;
  for(const code of ['en','ko','en']){
    locale.setLanguage(code);
    assert.equal(draft.consents.has(card.card_id),true);assert.equal(draft.noticeConsents.has(JSON.stringify([card.card_id,originalNotice])),true);
    assert.equal(draft.files.get(card.card_id),'detector.onnx');assert.equal(draft.serverConsent,true);
    assert.equal(draft.serverPath,koFixtures.changing_language_retains_draft_labels_exact_consent.expected);assert.equal(draft.labels.get(card.card_id),'crack\npothole');
    assert.equal(draft.maps.get(card.card_id),'{"pothole":"pothole"}');
    assert.equal(panel.details.find(row=>row.id==='task-server-model').open,true);
    assert.equal(panel.details.find(row=>row.dataset.extensionDisclosure==='onnx-classes:'+card.card_id).open,false);
    assert.equal(document.activeElement.getAttribute('data-extension-labels'),card.card_id);
    assert.equal(document.activeElement.selectionStart,2);assert.equal(document.activeElement.selectionEnd,8);assert.equal(document.activeElement.scrollTop,19);
    assert.deepEqual(calls,[]);assert.equal(ext.snapshot().state,state);
  }
  ext.action('install-model',card.card_id);assert.equal(calls.length,1);
  assert.deepEqual(calls[0][1].consent,{download:true,future_terms:true});assert.deepEqual(calls[0][1].labels,['crack','pothole']);
  assert.equal(calls[0][1].file,'detector.onnx');ext.destroy();
});

test('download phases and cancellation are localized while server errors remain unchanged',()=>{
  const {ext,locale,panel,calls,state}=harness();locale.setLanguage('en');
  ext.accept({...state,busy:true,can_cancel:true,error:{code:'fixture',message:koFixtures.download_phases_and_cancellation_are_localized_while.message},
    command:{state:'started',command_id:'command_fixture'},command_progress:{phase:'downloading',bytes_done:5e6,bytes_total:1e7,percent:50,eta_s:12,cancel_requested:true}});
  for(const text of ['Processing on the server','Downloading','About 12 sec remaining','Cancellation requested','Cancel download','Command ID: command_fixture',koFixtures.download_phases_and_cancellation_are_localized_while.text])assert.ok(panel.innerHTML.includes(text),text);
  locale.setLanguage('ko');assert.match(panel.innerHTML,new RegExp(koFixtures.download_phases_and_cancellation_are_localized_while.pattern));assert.match(panel.innerHTML,new RegExp(koFixtures.download_phases_and_cancellation_are_localized_while.pattern_2));assert.deepEqual(calls,[]);ext.destroy();
});
test('localized registration guidance keeps the exact server cause and diagnostics on every repaint without writes',()=>{
  const {ext,locale,panel,calls,state}=harness();
  const original={code:'format_not_supported',message:koFixtures.localized_registration_guidance_keeps_the_exact_server.message,details:{output_shape:[1,6,8400],notice:{text:'License — original',version:'v4'},file:'detector.onnx'}};
  const error={code:original.code,message:koFixtures.localized_registration_guidance_keeps_the_exact_server.message_2,message_key:'te.native.model.format_not_supported',server_error:original};
  ext.accept({...state,candidates:[{...card,license_notice_after_download:true}],error});
  const before=JSON.stringify(ext.snapshot().state);
  for(const language of ['en','ko','en']){
    locale.setLanguage(language);
    const html=panel.innerHTML;
    assert.ok(html.includes(koFixtures.localized_registration_guidance_keeps_the_exact_server.includes_text));
    assert.ok(html.includes('License — original'));assert.ok(html.includes('detector.onnx'));
    assert.ok(!html.includes('<script>'));assert.ok(!html.includes(koFixtures.localized_registration_guidance_keeps_the_exact_server.includes_text_2));
    if(language==='en')for(const text of ['Error code','Technical details','additional terms','This model format or output structure is not supported yet.'])assert.ok(html.includes(text),text);
    assert.deepEqual(calls,[]);assert.equal(JSON.stringify(ext.snapshot().state),before);
  }
  ext.destroy();
});

test('export example is unchanged and stays copy-only after a language switch',()=>{
  const {ext,locale,panel,calls,state}=harness();const example=koFixtures.export_example_is_unchanged_and_stays_copy.example;
  ext.accept({...state,candidates:[{...card,format:'pt',runnable:false,export_hint:{what:koFixtures.export_example_is_unchanged_and_stays_copy.what,caution:koFixtures.export_example_is_unchanged_and_stays_copy.caution,example}}]});
  locale.setLanguage('en');
  for(const text of ['Prepare an ONNX file','Copy example command','does not run this command',koFixtures.export_example_is_unchanged_and_stays_copy.text,koFixtures.export_example_is_unchanged_and_stays_copy.text_2,example.replace(/"/g,'&quot;')])assert.ok(panel.innerHTML.includes(text),text);
  assert.ok(!panel.innerHTML.includes('data-extension-action="install-model"'));assert.deepEqual(calls,[]);
  ext.action('copy-export',card.card_id);assert.deepEqual(calls,[['copy',card.card_id]]);ext.destroy();
});

test('English reference and person screens retain anonymous choices and separate privacy consent instructions',()=>{
  const {ext,locale,state,calls}=harness();locale.setLanguage('en');
  const current={...state,can_admin:true,identity:{enabled:true,collect_enabled:false,collected_realtime_enabled:false,persons:[{person_id:'fixture-person'}]}};
  const html=ext.renderReferences({can_write:true,task_options:{}},current,ext.snapshot().draft);
  for(const text of ['Find from a reference image','Person comparison settings','Online collection is off by default.','Reference person 1 (fixture-person)','type the confirmation phrase','not sent to an LLM'])assert.ok(html.includes(text),text);
  assert.deepEqual(calls,[]);ext.destroy();
});
