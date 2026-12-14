'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function setup(){
  const context=vm.createContext({Intl,URL,console,document:{documentElement:{lang:'en'},dispatchEvent(){}},Event:class{},MutationObserver:class{observe(){}disconnect(){}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context);
  context.EfantasLocale.setLanguage('en');
  const state={connection:'ready',can_write:true,supported:true,server_instance_id:'fixture',capabilities:{sessions:{kinds:['camera'],camera_streams:{supported:true}}},
    session_sources:{camera:{available:false,devices:[]},screen:{available:false},limits:{fps:[1,10],buffer_s:[2,60]},streams:{available:true,items:[
      {source_id:'stream:cam',name:'cam',in_use:false},{source_id:'stream:busy',name:'busy',in_use:true}]}},sessions:[]};
  const draft={sessionKind:'camera',sessionDevice:'stream:cam',sessionFps:'5',sessionBuffer:'15',captureConsent:true};
  return {api:context.EfantasPhotoTasks,state,draft};
}
test('registered stream is a camera source only after explicit consent, with the exact source identifier',()=>{
  const {api,state,draft}=setup();
  assert.equal(JSON.stringify(api.sessionStartBody(state,draft)),JSON.stringify({kind:'camera',source:{device:'stream:cam'},fps:5,buffer_s:15,consent:{capture:true}}));
  assert.equal(api.sessionStartBody(state,{...draft,captureConsent:false}),null);
  assert.equal(api.sessionStartBody(state,{...draft,sessionDevice:'stream:unknown'}),null);
  assert.equal(api.sessionStartBody(state,{...draft,sessionDevice:'stream:busy'}),null);
  assert.equal(api.sessionStartBody({...state,capabilities:{sessions:{kinds:['camera']}}},draft),null);
});
test('camera-node list is separate, busy input remains visible with a reason, and old servers hide it',()=>{
  const {api,state,draft}=setup(),html=api.renderSessions(state,draft,false);
  assert.match(html,/Camera inputs from other devices/);assert.match(html,/Another analysis is using this input/);
  const busy=html.match(/<button[^>]*data-value="[^"]*stream:busy[^"]*"[^>]*>/)?.[0];
  assert.ok(busy);assert.match(busy,/disabled/);
  assert.doesNotMatch(api.renderSessions({...state,capabilities:{sessions:{kinds:['camera']}}},draft,false),/Camera inputs from other devices/);
});
test('stale, malformed and duplicate stream lists cannot authorize a start',()=>{
  const {api,state,draft}=setup();
  for(const items of [[{source_id:'stream:../cam',name:'../cam',in_use:false}],
    [{source_id:'stream:cam',name:'cam',in_use:'false'}],
    [state.session_sources.streams.items[0],state.session_sources.streams.items[0]],[]]){
    const changed={...state,session_sources:{...state.session_sources,streams:{available:true,items}}};
    assert.equal(api.sessionStartBody(changed,draft),null);
  }
  const moved={...state,session_sources:{...state.session_sources,streams:{available:false,items:state.session_sources.streams.items}}};
  assert.equal(api.sessionStartBody(moved,draft),null);
});
test('stalled and recovered stream status reflects server state without sending capture requests',()=>{
  const {api,state,draft}=setup();
  const session={session_id:'fixture_session',kind:'camera',source:{device:'stream:cam'},state:'stalled',error:'stream_no_data',frames:4,buffered:4};
  assert.match(api.renderSessions({...state,session},draft,false),/Input stalled/);
  const active=api.renderSessions({...state,session:{...session,state:'active',error:null,frames:5}},draft,false);
  assert.doesNotMatch(active,/Past frames/);assert.match(active,/Receiving frames/);
});
