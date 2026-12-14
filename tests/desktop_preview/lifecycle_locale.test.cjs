'use strict';
const koFixtures = require('./fixtures/ko/lifecycle_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const handlers=new Map(),rootHandlers={},receivers={},calls=[],elements={};
  const element=()=>({hidden:false,disabled:false,textContent:'',attributes:{},listeners:{},setAttribute(key,value){this.attributes[key]=value;},addEventListener(key,fn){this.listeners[key]=fn;},prepend(...children){this.children=children;}});
  const bar=element();bar.querySelector=selector=>elements[selector]??=element();let created=0;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],createElement:()=>created++===0?bar:element(),querySelector:()=>({after(){}}),addEventListener(name,fn){handlers.set(name,[...(handlers.get(name)||[]),fn]);},dispatchEvent(event){for(const fn of handlers.get(event.type)||[])fn(event);}};
  const context=vm.createContext({document,Intl,console,module:{exports:{}},location:{hash:'#search'},MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},addEventListener:(name,fn)=>rootHandlers[name]=fn});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','lifecycle.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
  const platform={lifecycleApi:{stateChanged:{connect:fn=>receivers.legacy=fn},...Object.fromEntries(['refresh','requestStop','requestExit','cancelPreparation','requestCancelDeployment'].map(name=>[name,()=>calls.push(name)]))},photoTasks:{stateChanged:{connect:fn=>receivers.photo=fn},getState(){calls.push('getState');},cancelRun(){calls.push('cancelRun');}},screenCapture:{stateChanged:{connect:fn=>receivers.capture=fn},refresh(){calls.push('capture.refresh');},stopCapture(){calls.push('stopCapture');}}};
  const api=context.module.exports;api.install(platform);calls.length=0;
  return {context,api,bar,elements,receivers,calls,locale:context.EfantasLocale,route(hash){context.location.hash=hash;rootHandlers.hashchange();},click(action){bar.listeners.click({target:{closest:()=>({dataset:{lifecycle:action}})}});}};
}
const active={connection:'ready',supported:true,can_write:true,phase:'running',selected_run_id:'fixture-run',run:{run_id:'fixture-run',state:'running'}};
test('locale changes repaint cached toolbar status, buttons and aria without bridge requests',()=>{
  const h=harness();h.receivers.legacy(JSON.stringify({status:'running',can_stop:true,can_cancel:true,can_cancel_deploy:true}));
  assert.equal(h.elements['.lifecycle-status'].textContent,koFixtures.locale_changes_repaint_cached_toolbar_status_buttons.expected);h.locale.setLanguage('en');
  assert.equal(h.elements['.lifecycle-status'].textContent,'Search running');
  assert.equal(h.elements['[data-lifecycle=stop]'].textContent,'■ Stop search');
  assert.equal(h.elements['[data-lifecycle=cancel]'].textContent,'Cancel next step');
  assert.equal(h.elements['[data-lifecycle=deploy]'].textContent,'Cancel deployment…');
  assert.equal(h.elements['[data-lifecycle=exit]'].textContent,'Exit app…');
  assert.equal(h.bar.attributes['aria-label'],'Search and app controls');
  assert.equal(h.elements['[data-lifecycle=stop]'].disabled,false);assert.equal(h.elements['[data-lifecycle=cancel]'].hidden,false);
  h.locale.setLanguage('ko');assert.equal(h.elements['.lifecycle-status'].textContent,koFixtures.locale_changes_repaint_cached_toolbar_status_buttons.expected);assert.deepEqual(h.calls,[]);
});
test('context routes and all media states use English copy with unchanged guards',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const [route,title] of Object.entries({preparation:'Analysis preparation',connections:'Device connection',settings:'App and LLM settings','task-documents':'Task documents',experiments:'Experiments','task-models':'Analysis models',identity:'Person comparison',references:'References'})){
    const value=h.api.viewState({status:'unknown'}, {}, '#'+route);assert.equal(value.status,title);assert.equal(value.canStop,false);assert.equal(value.hideStop,true);
  }
  for(const kind of ['photo','video','screen','camera']){
    const media=kind==='photo'?'photo':'video';
    for(const state of ['queued','preparing','running','cancelling','succeeded','failed','cancelled','interrupted']){
      const packet={...active,input:{kind},run:{...active.run,state}};
      const view=h.api.viewState({},packet,'#photo-tasks');assert.ok(view.status.includes(media));assert.doesNotMatch(view.status,new RegExp(koFixtures.context_routes_and_all_media_states_use.pattern));
      assert.equal(view.stopLabel,'■ Stop '+media+' analysis');assert.equal(view.canStop,['queued','preparing','running'].includes(state));
    }
    for(const phase of ['connecting','input','request','clarification','confirm','planning','plan','running','result','unknown']){
      const view=h.api.viewState({}, {connection:'ready',supported:true,input:{kind},phase}, '#photo-tasks');assert.doesNotMatch(view.status,new RegExp(koFixtures.context_routes_and_all_media_states_use.pattern));assert.equal(view.canStop,false);assert.equal(view.hideStop,true);
    }
  }
  assert.deepEqual(h.calls,[]);
});
test('raw legacy errors, reasons and recovery detection stay unchanged',()=>{
  const h=harness();h.locale.setLanguage('en');
  const raw=koFixtures.raw_legacy_errors_reasons_and_recovery_detection.raw;
  let value=h.api.viewState({status:'running',status_message:koFixtures.raw_legacy_errors_reasons_and_recovery_detection.status_message,reason:raw,can_stop:false},{},'#search');
  assert.equal(value.status,'Recovering the search automatically · '+raw);assert.equal(value.stopTitle,raw);assert.equal(value.canStop,false);
  value=h.api.viewState({status:'error',deploy_cancel_message:raw,message:'ignored',reason:'ignored'},{},'#search');assert.equal(value.status,'Check search status · '+raw);
  value=h.api.viewState({status:'unknown',message:raw},{},'#search');assert.equal(value.status,'Checking search status · '+raw);
  assert.deepEqual(h.calls,[]);
});
test('capture forwarding copy changes with locale while labels and failure messages remain raw',()=>{
  const h=harness(),label=koFixtures.capture_forwarding_copy_changes_with_locale_while.label,raw=koFixtures.capture_forwarding_copy_changes_with_locale_while.raw;
  h.receivers.capture(JSON.stringify({active:true,ready:true,label,fps_limit:7}));
  assert.equal(h.bar.children[0].textContent,label+koFixtures.capture_forwarding_copy_changes_with_locale_while.text);
  h.locale.setLanguage('en');assert.equal(h.bar.children[0].textContent,'Streaming '+label+': up to 7 FPS');assert.equal(h.bar.children[1].textContent,'Stop screen capture');
  h.receivers.capture(JSON.stringify({active:true,ready:false,message:raw}));h.locale.setLanguage('ko');h.locale.setLanguage('en');
  assert.equal(h.bar.children[0].textContent,raw);assert.equal(h.bar.children[0].hidden,false);assert.deepEqual(h.calls,[]);
  h.bar.children[1].listeners.click();assert.deepEqual(h.calls,['stopCapture']);
});
test('language changes preserve run cancellation scope, disabled state and action dispatch',()=>{
  const h=harness();h.receivers.legacy(JSON.stringify({status:'running',can_stop:true,can_cancel:true,can_cancel_deploy:true}));h.receivers.photo(JSON.stringify(active));h.route('#photo-tasks');h.locale.setLanguage('en');
  assert.equal(h.bar.attributes['aria-label'],'Photo, video, and app controls');assert.equal(h.elements['.lifecycle-status'].textContent,'Analyzing photo');
  h.click('stop');h.click('cancel');h.click('deploy');assert.deepEqual(h.calls,['cancelRun']);h.calls.length=0;
  h.receivers.photo(JSON.stringify({...active,pending_command:{kind:'cancel'}}));h.locale.setLanguage('ko');h.locale.setLanguage('en');
  assert.equal(h.elements['[data-lifecycle=stop]'].disabled,true);h.click('stop');assert.deepEqual(h.calls,[]);
  h.receivers.photo(JSON.stringify({...active,run:null}));h.route('#search');h.click('stop');h.click('cancel');h.click('deploy');h.click('exit');
  assert.deepEqual(h.calls,['requestStop','cancelPreparation','requestCancelDeployment','requestExit']);
});
test('unknown presentation states use safe fallbacks and never create write permissions',()=>{
  const h=harness();h.locale.setLanguage('en');
  const value=h.api.viewState({status:'constructor'}, {connection:'ready',phase:'constructor',run:{state:'constructor'}}, '#photo-tasks');
  assert.equal(value.status,'Checking photo analysis status');assert.equal(value.canStop,false);
  const legacy=h.api.viewState({status:'constructor'}, {}, '#search');assert.equal(legacy.status,'Idle');assert.equal(legacy.canStop,false);
  assert.deepEqual(h.calls,[]);
});
test('native presentation keys repaint cached reasons without changing stop permissions',()=>{
  const h=harness(),raw=koFixtures.native_presentation_keys_repaint_cached_reasons_without.raw;
  h.receivers.legacy(JSON.stringify({status:'running',reason:raw,message:raw,app_reason_key:'lifecycle.native.request_pending',app_reason_args:{},app_message_key:'lifecycle.native.photo_stop_pending',app_message_args:{},can_stop:false,can_cancel:true}));
  assert.match(h.elements['[data-lifecycle=stop]'].title,new RegExp(koFixtures.native_presentation_keys_repaint_cached_reasons_without.pattern));
  h.locale.setLanguage('en');
  assert.equal(h.elements['[data-lifecycle=stop]'].title,'Checking the previous request. You can cancel the next steps.');
  assert.equal(h.elements['.lifecycle-status'].textContent,'Search running · Checking the stop result. The app stays open until the stop is confirmed.');
  assert.equal(h.elements['[data-lifecycle=stop]'].disabled,true);
  h.click('stop');assert.deepEqual(h.calls,[]);
  h.click('cancel');assert.deepEqual(h.calls,['cancelPreparation']);
});
test('unkeyed, unknown-key and unrelated-key native messages remain raw',()=>{
  const h=harness();h.locale.setLanguage('en');const raw=koFixtures.unkeyed_unknown_key_and_unrelated_key_native.raw;
  for(const key of [undefined,'lifecycle.native.unknown_future','notice.missing_choice']){
    const result=h.api.viewState({status:'error',reason:raw,message:raw,app_reason_key:key,app_message_key:key}, {}, '#search');
    assert.equal(result.stopTitle,raw);assert.equal(result.status,'Check search status · '+raw);assert.equal(result.canStop,false);
  }
  assert.deepEqual(h.calls,[]);
});
