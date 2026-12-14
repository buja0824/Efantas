'use strict';
const koFixtures = require('./fixtures/ko/feature_capture_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const ready={connection:'ready',can_write:true,busy:false,server_instance_id:'fixture',capabilities:{sessions:{app_capture:{supported:true}}}};
const preview={status:'preview',revision:4,preview:'data:image/jpeg;base64,c3ludGhldGlj',selection:{id:'camera:fixture',kind:'camera',label:koFixtures.shared.label},sources:[{id:'camera:fixture',kind:'camera',label:koFixtures.shared.label}]};

function harness(){
  const listeners=new Map(),calls=[],start={disabled:true},consent={checked:false},next={textContent:''},globalStatus={hidden:true,innerHTML:''};
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],
    querySelector:selector=>selector==='[data-app-capture-action="start"]'?start:selector==='.ac-next'?next:null,
    getElementById:id=>id==='app-capture-consent'?consent:id==='app-capture-global'?globalStatus:null,
    addEventListener(name,fn){const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},
    dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
  const context=vm.createContext({document,Intl,URL,Event:class{constructor(type){this.type=type;}},
    MutationObserver:class{observe(){}disconnect(){}},console});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workbench.js','feature-hub.js','app-capture.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const hub=context.EfantasFeatureHub,capture=context.EfantasAppCapture,locale=context.EfantasLocale;
  const platform={appCapture:{stateChanged:{connect(){}},getState(callback){callback(preview);},
    selectSource:id=>calls.push(['select',id]),refreshSources:()=>calls.push(['refresh']),
    endPreview:()=>calls.push(['preview-stop']),stopCapture:()=>calls.push(['stop']),recoverToken:()=>calls.push(['recover']),setRegion:body=>calls.push(['region',body])},
    photoTasks:{startAppCaptureSession:body=>calls.push(['start',JSON.parse(body)])}};
  capture.afterRender(platform,ready);
  const emit=(type,target)=>document.dispatchEvent({type,target});
  const action=name=>emit('click',{closest:()=>({disabled:false,dataset:{appCaptureAction:name}})});
  return {context,document,hub,capture,locale,calls,platform,emit,action,start,consent,next,globalStatus};
}

test('feature library and shortcuts support KO/EN search without executing a request',()=>{
  const f=harness();
  assert.match(f.hub.render('beginner'),new RegExp(koFixtures.feature_library_and_shortcuts_support_ko_en.pattern));
  f.locale.setLanguage('en');
  for(const role of ['beginner','general','developer','researcher']){
    const html=f.hub.render(role);
    assert.equal((html.match(/data-feature-card=/g)||[]).length,22);
    assert.match(html,/Search features/);assert.match(html,/Links open a screen/);
    assert.doesNotMatch(html,new RegExp(koFixtures.feature_library_and_shortcuts_support_ko_en.pattern_2));
  }
  for(const [query,id] of [['screen capture','app-capture'],['local LLM','local-llm-install'],['license','task-model-library'],['ground truth','server-tool-review'],[koFixtures.feature_library_and_shortcuts_support_ko_en.text,'app-capture'],[koFixtures.feature_library_and_shortcuts_support_ko_en.text_2,'server-tool-review']]){
    assert.ok(f.hub.search(query).some(row=>row.matchingSections.some(section=>section.id===id)),query);
  }
  assert.equal(f.hub.resolve('photo-input').title,'Choose a photo or video');
  assert.equal(f.hub.resolve('page-preparation').title,f.locale.t('route.preparation.title'));
  assert.deepEqual(f.calls,[]);
});

test('related navigation starts folded with a stable route key and remains navigation only',()=>{
  const f=harness();
  const ko=f.hub.context('photo-tasks');f.locale.setLanguage('en');const en=f.hub.context('photo-tasks');
  for(const html of [ko,en]){
    assert.match(html,/^<details class="feature-context" data-key="feature-related-photo-tasks" data-preserve-open>/);
    assert.equal((html.match(/data-feature-open=/g)||[]).length,4);
    assert.doesNotMatch(html,/<details[^>]+\sopen(?:\s|>)|data-photo-action|data-app-capture-action|data-extension-action/);
  }
  assert.match(en,/Optional: related settings and results/);assert.doesNotMatch(en,new RegExp(koFixtures.related_navigation_starts_folded_with_a_stable.pattern));
  assert.deepEqual(f.calls,[]);
});

test('capture separates required consent and optional settings from native source labels and errors',()=>{
  const f=harness(),original={message:koFixtures.capture_separates_required_consent_and_optional_settings.message};
  f.locale.setLanguage('en');
  const html=f.capture.renderPanel(ready,{...preview,message:koFixtures.capture_separates_required_consent_and_optional_settings.message_2,error:original});
  for(const text of ['Required:','optional','Send the selected scene','Nothing is being sent yet','another device',koFixtures.capture_separates_required_consent_and_optional_settings.text,koFixtures.capture_separates_required_consent_and_optional_settings.text_2,koFixtures.capture_separates_required_consent_and_optional_settings.text_3])assert.ok(html.includes(text),text);
  assert.doesNotMatch(html,/<script>|app-capture-action="start">/);
  assert.match(html,/data-app-capture-action="start" disabled/);assert.match(html,/data-app-capture-action="preview-stop"/);
  assert.equal((html.match(/id="app-capture-consent"/g)||[]).length,1);
  assert.deepEqual(f.calls,[]);
  for(const [changes,pattern] of [[{status:'sending'},/Next, write your analysis request/],[{status:'starting'},/Wait for the capture connection/],[{status:'stalled'},/Check whether the server/]]){
    const running=f.capture.renderPanel(ready,{...preview,...changes,frames_sent:8});
    assert.match(running,pattern);assert.match(running,/Confirmed frames: 8/);
    assert.match(running,/data-app-capture-action="stop"/);assert.doesNotMatch(running,/app-capture-consent/);
  }
});

test('language changes keep consent and never send frames; source revision changes require consent again',()=>{
  const f=harness();
  f.emit('change',{id:'app-capture-consent',checked:true});assert.equal(f.start.disabled,false);
  for(const language of ['en','ko','en']){
    f.locale.setLanguage(language);f.capture.afterRender(f.platform,ready);
    assert.equal(f.start.disabled,false);assert.match(f.capture.renderPanel(ready),/id="app-capture-consent" type="checkbox" checked/);
    assert.deepEqual(f.calls,[]);
  }
  f.action('start');assert.deepEqual(f.calls,[['start',{revision:4,fps:5,buffer_s:15,consent:{capture:true}}]]);
  assert.equal(f.start.disabled,true);
  f.capture.accept({...preview,revision:5});assert.equal(f.start.disabled,true);
  f.action('start');assert.equal(f.calls.length,1);
  f.emit('change',{id:'app-capture-consent',checked:true});f.action('start');assert.equal(f.calls.length,2);assert.equal(f.calls[1][1].revision,5);
});

test('invalid optional values and missing prerequisites give a clear next action without writes',()=>{
  const f=harness();f.locale.setLanguage('en');
  f.emit('input',{id:'app-capture-fps',value:'99'});
  assert.match(f.next.textContent,/1–10 frames/);assert.equal(f.start.disabled,true);
  f.emit('change',{id:'app-capture-consent',checked:true});f.action('start');assert.deepEqual(f.calls,[]);
  f.emit('input',{id:'app-capture-fps',value:'5'});
  assert.match(f.next.textContent,/select the sending consent/);
  assert.match(f.capture.nextAction({...ready,connection:'checking'},preview),/Connect to an analysis server first/);
  assert.match(f.capture.nextAction({...ready,can_write:false},preview),/write permission/);
  assert.match(f.capture.nextAction({...ready,pending_command:{}},preview),/already sent/);
  assert.match(f.capture.nextAction({...ready,session:{state:'active'}},preview),/Stop the existing capture/);
  assert.match(f.capture.nextAction(ready,{...preview,selection:null}),/choose a camera or screen/);
  assert.deepEqual(f.calls,[]);
});
