'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const clone=value=>JSON.parse(JSON.stringify(value));
function fixture(){
  return {connection:'ready',can_write:true,supported:true,busy:false,server_instance_id:'fixture',
    capabilities:{sessions:{kinds:['camera','screen'],camera_streams:{supported:true,how:'Korean guidance'}}},
    session_sources:{camera:{available:false,devices:[]},screen:{available:false,reason_code:'no_display',reason:'No display'},
      limits:{fps:[1,10],buffer_s:[2,60]},streams:{available:true,how:'Korean source guidance',items:[
        {source_id:'stream:cam',name:'cam',in_use:false},{source_id:'stream:alternate',name:'alternate',in_use:false},
        {source_id:'stream:busy',name:'busy',in_use:true}]}},sessions:[]};
}
function setup(initial=fixture()){
  const handlers={},calls=[];
  const container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(key,fn)=>handlers[key]=fn};
  const document={documentElement:{lang:'en'},querySelectorAll:()=>[],activeElement:null,
    getElementById:id=>id==='photo-tasks-view'?container:null,addEventListener(){},removeEventListener(){},dispatchEvent(){}};
  const root=vm.createContext({Intl,URL,console,document,Event:class{},MutationObserver:class{observe(){}disconnect(){}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  root.EfantasLocale.setLanguage('en');
  const bridge={startSession:body=>calls.push(JSON.parse(body)),watch(){}};
  const ui=root.EfantasPhotoTasks,controller=ui.create(bridge);
  controller.accept(initial);controller.render('researcher','compose');controller.afterRender();
  return {ui,controller,calls,locale:root.EfantasLocale,
    choose(value){controller.action('session-choice',JSON.stringify({name:'sessionDevice',value}));},
    consent(){handlers.change({target:{id:'photo-capture-consent',checked:true,dataset:{}}});},
    selected:()=>controller.snapshot().draft.captureConsent};
}
const draft={sessionKind:'camera',sessionDevice:'stream:cam',sessionFps:'5',sessionBuffer:'15',captureConsent:false};

test('headless screen starts explain the actual unavailable display before asking for consent or window selection',()=>{
  const h=setup(),state=fixture();
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);
    for(const screenMode of ['full','window','region']){
      const reason=h.ui.photoActionBlock(state,{...draft,sessionKind:'screen',screenMode},'session-start');
      assert.ok(reason.message.includes(h.locale.t('analysis.session.no_server_screen')));
      assert.ok(reason.message.includes(h.locale.t('analysis.session.no_server_screen_help')));
      assert.equal(reason.selector,'.pt-capture-unavailable');
      assert.notEqual(reason.message,h.locale.t('analysis.guard.capture_consent'));
    }
  }
  h.controller.destroy();
});

test('node inputs remain selectable without a misleading all-camera warning and expose each busy description',()=>{
  const h=setup(),html=h.ui.renderSessions(fixture(),draft,false);
  assert.ok(html.includes(h.locale.t('analysis.session.no_direct_camera')));
  assert.ok(!html.includes(h.locale.t('analysis.session.no_camera')));
  assert.match(html,/<fieldset class="pt-camera-streams"><legend>/);
  assert.match(html,/<button[^>]*aria-describedby="pt-stream-busy-status"[^>]* disabled|<button[^>]* disabled[^>]*aria-describedby="pt-stream-busy-status"/);
  assert.match(html,/<p class="pt-muted" id="pt-stream-busy-status">Another analysis/);
  assert.match(html,/stream:cam[^>]*aria-pressed="true"/);
  h.controller.destroy();
});

test('this active capture has a distinct occupancy explanation, while other sessions remain blocked',()=>{
  const h=setup(),state=fixture();state.session_sources.streams.items[0].in_use=true;
  for(const status of ['starting','active','stalled']){
    state.session={session_id:'session_1',server_instance_id:'fixture',kind:'camera',source:{device:'stream:cam'},state:status};
    const html=h.ui.renderSessions(state,draft,false);
    const own=html.match(/<div class="pt-stream-option" data-stream-current="true">(.*?)<\/div>/s)?.[1];
    assert.ok(own);assert.ok(own.includes(h.locale.t('analysis.session.stream_own')));
    assert.ok(!own.includes(h.locale.t('analysis.session.stream_in_use')));
    assert.match(own,/disabled/);
    assert.ok(html.includes(h.locale.t('analysis.session.stream_in_use')));
    assert.equal(h.ui.sessionStartBody(state,{...draft,captureConsent:true}),null);
  }
  state.session.server_instance_id='another-server';
  assert.doesNotMatch(h.ui.renderSessions(state,draft,false),/data-stream-current/);
  state.session.state='stopped';state.session.server_instance_id='fixture';
  assert.doesNotMatch(h.ui.renderSessions(state,draft,false),/data-stream-current/);
  h.controller.destroy();
});

test('translated node instructions preserve consent without mutating the source documents',()=>{
  const state=fixture(),before=JSON.stringify(state),h=setup(state);
  h.controller.setDraft('sessionKind','camera');h.choose('stream:cam');h.consent();assert.equal(h.selected(),true);
  const translated=clone(state);translated.capabilities.sessions.camera_streams.how='English guidance';translated.session_sources.streams.how='English source guidance';
  assert.equal(h.ui.captureConsentBinding(state),h.ui.captureConsentBinding(translated));
  h.controller.accept(translated);assert.equal(h.selected(),true);
  assert.equal(JSON.stringify(state),before);
  h.controller.action('session-start');assert.equal(h.calls.length,1);assert.equal(h.calls[0].source.device,'stream:cam');
  h.controller.destroy();
});

test('input IDs, occupancy, availability, limits, server and unknown node fields still invalidate explicit consent',()=>{
  const changes=[
    state=>state.server_instance_id='other-server',
    state=>state.session_sources.streams.items[0].in_use=true,
    state=>state.session_sources.streams.items[0]={source_id:'stream:new',name:'new',in_use:false},
    state=>state.session_sources.streams.available=false,
    state=>state.capabilities.sessions.camera_streams.supported=false,
    state=>state.session_sources.limits.fps=[1,4],
    state=>state.session_sources.streams.future_permission=true,
    state=>state.capabilities.sessions.camera_streams.future_permission=true,
  ];
  for(const change of changes){
    const state=fixture(),h=setup(state);h.controller.setDraft('sessionKind','camera');h.choose('stream:cam');h.consent();assert.equal(h.selected(),true);
    const next=clone(state);change(next);
    assert.notEqual(h.ui.captureConsentBinding(state),h.ui.captureConsentBinding(next));
    h.controller.accept(next);assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.destroy();
  }
});

test('selecting a different valid node clears previously enabled consent and never starts capture',()=>{
  const h=setup();h.controller.setDraft('sessionKind','camera');h.choose('stream:alternate');h.consent();assert.equal(h.selected(),true);
  h.choose('stream:cam');assert.equal(h.controller.snapshot().draft.sessionDevice,'stream:cam');assert.equal(h.selected(),false);
  h.controller.action('session-start');assert.deepEqual(h.calls,[]);h.controller.destroy();
});
