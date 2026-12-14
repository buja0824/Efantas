'use strict';
const koFixtures = require('./fixtures/ko/capabilities.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const clone=value=>JSON.parse(JSON.stringify(value));

// Exact capability.sessions.* pairs from deploy/pc_tools/i18n/{ko,en}.json.
// Keep these fixtures inline: the app tests must also run without the backend
// catalogue.
const copy={
  ko:{
    'app_capture.source.label':koFixtures.shared.app_capture_source_label,
    'app_capture.source.mode':koFixtures.shared.app_capture_source_mode,
    'app_capture.how':koFixtures.shared.app_capture_how,
    'app_capture.ingest':koFixtures.shared.app_capture_ingest,
    how:koFixtures.shared.how,
    'use.0':koFixtures.shared.use_0,
    'use.1':koFixtures.shared.use_1,
    'use.2':koFixtures.shared.use_2,
    'use.3':koFixtures.shared.use_3,
    consent:koFixtures.shared.consent,
    preview:koFixtures.shared.preview,
    storage:koFixtures.shared.storage
  },
  en:{
    'app_capture.source.label':'Display name (optional)',
    'app_capture.source.mode':'full|window|region (screen, optional)',
    'app_capture.how':"When a session is started with source.from = 'app', the server opens nothing. The app sends JPEG frames as given by ingest (path, token) in the response; captures, clips and runs work the same as with a session the server captures itself. It does not depend on the server's OS or display environment.",
    'app_capture.ingest':'app.ingest of GET /api/v1/sessions/sources',
    how:"GET /api/v1/sessions/sources (monitors, windows, cameras) → POST /api/v1/sessions {kind, source, fps?, buffer_s?, consent: {capture: true}} → use session.input_id in the task spec's inputs (kind camera|screen). Stop: POST /api/v1/sessions/{id}/stop",
    'use.0':'POST /api/v1/inputs {from_session, seconds_ago?} → a photo input from the moment of the question',
    'use.1':'POST /api/v1/inputs {from_session, clip_s} → a video input of the last N seconds (analyzed on the video path)',
    'use.2':'A count, find or track plan on the session input → source.session watches for duration_s (a plan edit; default 20 seconds)',
    'use.3':"count + aggregate.scope frame on the session input → source.session_frame captures one 'now' scene and counts it on the photo path (the captured scene is kept only as evidence of a successful run; the result's frame_index is the session's frame number)",
    consent:'A session starts only when the user turns it on in the app (consent.capture=true). MCP has no start tool.',
    preview:'POST /api/v1/sessions/preview {source, consent: {capture: true}, max_side?, select?} → one screen image (JPEG, not stored) + the X-Efantas-Preview header (screen_rect, preview_size, scale, region_rect). It is for choosing a region; up to 6 per minute',
    storage:'Frames are kept only in a memory buffer; only scenes chosen as captures, clips or run evidence are stored. Sessions turn themselves off after 5 idle minutes or 60 minutes at most'
  }
};
const paths=Object.keys(copy.ko);
const owner=(value,key)=>key.split('.').slice(0,-1).reduce((row,part)=>row[part],value);
const last=key=>key.split('.').at(-1);
const set=(value,key,item)=>owner(value,key)[last(key)]=item;
function sessions(language='ko'){
  const caps={kinds:['camera','screen'],screen_modes:['full','window','region'],
    app_capture:{supported:true,source:{from:'app',label:'',mode:''},how:'',ingest:''},
    how:'',use:['','','',''],consent:'',preview:'',storage:''};
  for(const key of paths)set(caps,key,copy[language][key]);
  return caps;
}
function packet(language='ko'){
  return {connection:'ready',supported:true,can_write:true,busy:false,request_text:'',server_instance_id:'fixture-server',
    capabilities:{sessions:sessions(language),capture:{how:'Capture a selected frame',then:'Choose a target'}},
    session_sources:{screen:{available:true,type:'x11',display:':0',modes:['full','window','region'],
      monitors:[{index:0,name:'fixture-monitor',primary:true,rect:[0,0,1280,720]}],
      windows:[{window_id:'0x123',title:'Fixture window',rect:[10,20,640,480]}]},
      camera:{available:true,devices:[{device:0,path:'/dev/video0',name:'Fixture camera'}],also:koFixtures.shared.also},
      app:{available:true,kinds:['screen','camera'],how:koFixtures.shared.how_2,note:koFixtures.shared.note,ingest:{note:koFixtures.shared.note_2,fps:5}},
      limits:{fps:[1,10],buffer_s:[2,60]},storage:koFixtures.shared.storage_2}};
}
function freeze(value){if(value&&typeof value==='object'){Object.values(value).forEach(freeze);Object.freeze(value);}return value;}
function harness(state=packet()){
  const events=new Map(),handlers={},calls=[];
  const container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,fn)=>handlers[name]=fn};
  const document={documentElement:{lang:'ko'},activeElement:null,querySelectorAll:()=>[],
    getElementById:id=>id==='photo-tasks-view'?container:null,
    addEventListener(name,fn){events.set(name,[...(events.get(name)||[]),fn]);},
    removeEventListener(name,fn){events.set(name,(events.get(name)||[]).filter(row=>row!==fn));},
    dispatchEvent(event){for(const fn of events.get(event.type)||[])fn(event);}};
  const root=vm.createContext({document,Intl,console,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  const bridge={};
  for(const name of ['startRun','startConfirmation','startQuickAnswer','startImprovement','startSession','chooseScreenRegion','captureSession','stopSession','refresh','refreshSessionSources','watch'])bridge[name]=(...args)=>calls.push([name,...args]);
  const ui=root.EfantasPhotoTasks,controller=ui.create(bridge);
  controller.accept(state);controller.render('researcher','compose');controller.afterRender();
  return {ui,controller,calls,locale:root.EfantasLocale,
    accept:next=>controller.accept(next),
    check:()=>handlers.change({target:{id:'photo-capture-consent',checked:true,dataset:{}}}),
    selected:()=>controller.snapshot().draft.captureConsent,
    camera(){controller.action('session-choice',JSON.stringify({name:'sessionKind',value:'camera'}));controller.action('session-choice',JSON.stringify({name:'sessionDevice',value:'0'}));}};
}

for(const key of paths)test('translated capability.sessions.'+key+' retains explicit capture consent',()=>{
  assert.notEqual(copy.ko[key],copy.en[key]);
  const original=freeze(packet()),next=packet();set(next.capabilities.sessions,key,copy.en[key]);freeze(next);
  const before=JSON.stringify([original,next]),h=harness(original);h.camera();h.check();
  h.accept(next);assert.equal(h.selected(),true);assert.deepEqual(h.calls,[]);
  assert.equal(h.ui.captureConsentBinding(original),h.ui.captureConsentBinding(next));
  assert.equal(JSON.stringify([original,next]),before);h.controller.destroy();
});

test('combined locale and capability/source refresh retains selected controls and sends only on a direct start',()=>{
  const original=freeze(packet()),next=packet('en');
  Object.assign(next.session_sources.camera,{also:'Camera guidance'});
  Object.assign(next.session_sources.app,{how:'App source method',note:'App guidance'});
  next.session_sources.app.ingest.note='Send guidance';next.session_sources.storage='Storage guidance';freeze(next);
  const before=JSON.stringify([original,next]),h=harness(original);h.camera();h.check();
  const draft=clone(h.controller.snapshot().draft);
  for(const [language,state] of [['en',next],['ko',original],['en',next]]){
    h.locale.setLanguage(language);h.accept(state);h.controller.render('researcher','compose');h.controller.afterRender();
    assert.deepEqual(clone(h.controller.snapshot().draft),draft);assert.deepEqual(h.calls,[]);
    assert.deepEqual(clone(h.controller.snapshot().state.capabilities.sessions),state.capabilities.sessions);
  }
  assert.equal(JSON.stringify([original,next]),before);
  h.controller.action('session-start');
  assert.deepEqual(h.calls,[['startSession',JSON.stringify({kind:'camera',source:{device:0},fps:5,buffer_s:15,consent:{capture:true}})]]);
  assert.equal(h.selected(),false);h.controller.destroy();
});
test('translated refresh never creates an unchecked capture consent or starts capture',()=>{
  const h=harness();h.camera();h.locale.setLanguage('en');h.accept(packet('en'));
  assert.equal(h.selected(),false);h.controller.action('session-start');assert.deepEqual(h.calls,[]);h.controller.destroy();
});

const changes={
  'server instance':s=>s.server_instance_id='other-server',
  'camera capability membership':s=>s.capabilities.sessions.kinds.pop(),
  'screen capability mode':s=>s.capabilities.sessions.screen_modes.pop(),
  'app capture support':s=>s.capabilities.sessions.app_capture.supported=false,
  'app source from':s=>s.capabilities.sessions.app_capture.source.from='other',
  'camera availability':s=>s.session_sources.camera.available=false,
  'camera ID':s=>s.session_sources.camera.devices[0].device=1,
  'camera path':s=>s.session_sources.camera.devices[0].path='/dev/video1',
  'camera name':s=>s.session_sources.camera.devices[0].name='Other hardware',
  'camera membership':s=>s.session_sources.camera.devices.push({device:1,name:'Other hardware'}),
  'screen availability':s=>s.session_sources.screen.available=false,
  'screen backend':s=>s.session_sources.screen.type='other',
  'screen display':s=>s.session_sources.screen.display=':1',
  'screen modes':s=>s.session_sources.screen.modes.pop(),
  'monitor index':s=>s.session_sources.screen.monitors[0].index=1,
  'monitor name':s=>s.session_sources.screen.monitors[0].name='Other monitor',
  'monitor primary flag':s=>s.session_sources.screen.monitors[0].primary=false,
  'monitor geometry':s=>s.session_sources.screen.monitors[0].rect[2]++,
  'monitor membership':s=>s.session_sources.screen.monitors.pop(),
  'window ID':s=>s.session_sources.screen.windows[0].window_id='0x456',
  'window title':s=>s.session_sources.screen.windows[0].title='Other window',
  'window geometry':s=>s.session_sources.screen.windows[0].rect[0]++,
  'window membership':s=>s.session_sources.screen.windows.pop(),
  'app source availability':s=>s.session_sources.app.available=false,
  'app source kinds':s=>s.session_sources.app.kinds.pop(),
  'app ingest rate':s=>s.session_sources.app.ingest.fps=6,
  'fps limit':s=>s.session_sources.limits.fps[1]--,
  'buffer limit':s=>s.session_sources.limits.buffer_s[1]--,
  'unknown session field':s=>s.capabilities.sessions.future_notice='new policy',
  'unknown app capability field':s=>s.capabilities.sessions.app_capture.future_notice='new policy',
  'unknown source capability field':s=>s.capabilities.sessions.app_capture.source.future_notice='new policy',
  'unknown sources field':s=>s.session_sources.future_notice='new policy',
  'unknown screen field':s=>s.session_sources.screen.future_permission={granted:false},
  'unknown camera field':s=>s.session_sources.camera.future_notice='new policy',
  'unknown device field':s=>s.session_sources.camera.devices[0].serial='new serial',
  'unknown app source field':s=>s.session_sources.app.future_notice='new policy',
  'unknown ingest field':s=>s.session_sources.app.ingest.future_notice='new policy',
  'use list addition':s=>s.capabilities.sessions.use.push('Added policy'),
  'use list removal':s=>s.capabilities.sessions.use.pop()
};
for(const [name,change] of Object.entries(changes))test('changed '+name+' revokes capture consent without commands',()=>{
  const original=freeze(packet()),next=packet('en');change(next);freeze(next);
  const before=JSON.stringify([original,next]),h=harness(original);h.camera();h.check();h.accept(next);
  assert.notEqual(h.ui.captureConsentBinding(original),h.ui.captureConsentBinding(next));
  assert.equal(h.selected(),false);h.controller.action('session-start');assert.deepEqual(h.calls,[]);
  assert.equal(JSON.stringify([original,next]),before);h.controller.destroy();
});

const sourcePaths=['storage','camera.also','app.how','app.note','app.ingest.note'];
for(const [scope,keys] of [['capabilities.sessions',paths],['session_sources',sourcePaths]]){
  for(const key of keys)test(scope+'.'+key+' still binds field presence and non-string types',()=>{
    const original=freeze(packet()),h=harness(original);h.camera();
    for(const value of [undefined,null,false,0,[],{},['policy'],{policy:'changed'}]){
      h.accept(original);h.check();const next=packet('en'),target=scope.split('.').reduce((row,part)=>row[part],next);
      if(value===undefined)delete owner(target,key)[last(key)];else set(target,key,value);freeze(next);
      assert.notEqual(h.ui.captureConsentBinding(original),h.ui.captureConsentBinding(next),key+' '+JSON.stringify(value));
      h.accept(next);assert.equal(h.selected(),false,key+' '+JSON.stringify(value));
      h.controller.action('session-start');assert.deepEqual(h.calls,[]);
    }
    h.controller.destroy();
  });
}
for(const key of ['capabilities.sessions','capabilities.sessions.app_capture','capabilities.sessions.app_capture.source','capabilities.sessions.use','session_sources','session_sources.camera','session_sources.app','session_sources.app.ingest']){
  test(key+' retains missing/null/record/list distinctions',()=>{
    const original=freeze(packet()),h=harness(original);h.camera();
    for(const value of [undefined,null,false,0,'invalid',[],{}]){
      h.accept(original);h.check();const next=packet('en');
      if(value===undefined)delete owner(next,key)[last(key)];else set(next,key,value);freeze(next);
      assert.notEqual(h.ui.captureConsentBinding(original),h.ui.captureConsentBinding(next),key+' '+JSON.stringify(value));
      h.accept(next);assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);
    }
    h.controller.destroy();
  });
}
test('use preserves non-string items and their unknown metadata while masking neighboring prose',()=>{
  const original=packet();original.capabilities.sessions.use=[copy.ko['use.0'],null,false,3,{future_policy:'old'},['old']];freeze(original);
  const translated=clone(original);translated.capabilities.sessions.use[0]=copy.en['use.0'];freeze(translated);
  const h=harness(original);h.camera();h.check();h.accept(translated);assert.equal(h.selected(),true);
  for(const [index,value] of [[1,false],[2,true],[3,4],[4,{future_policy:'new'}],[5,['new']]]){
    h.accept(original);h.check();const next=clone(translated);next.capabilities.sessions.use[index]=value;freeze(next);
    assert.notEqual(h.ui.captureConsentBinding(original),h.ui.captureConsentBinding(next));h.accept(next);assert.equal(h.selected(),false);
  }
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});
test('unknown fields retain values even when named like translated leaf fields',()=>{
  const original=packet();original.capabilities.sessions.future={how:'policy',storage:'policy'};freeze(original);
  const h=harness(original);h.camera();h.check();const next=clone(original);next.capabilities.sessions.future.how='changed policy';freeze(next);
  h.accept(next);assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.destroy();
});
test('legacy capability documents do not acquire absent guidance fields or mutate on comparison',()=>{
  const original=packet();original.capabilities.sessions={kinds:['camera'],app_capture:{supported:true}};freeze(original);
  const before=JSON.stringify(original),h=harness(original);h.camera();h.check();h.accept(original);
  assert.equal(h.selected(),true);assert.equal(JSON.stringify(original),before);
  for(const key of ['how','consent','preview','storage','use'])assert.equal(Object.hasOwn(original.capabilities.sessions,key),false);
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});
test('capture guidance outside the existing session consent scope does not revoke capture consent',()=>{
  const original=freeze(packet()),next=clone(original);next.capabilities.capture={how:koFixtures.capture_guidance_outside_the_existing_session_consent.how,then:koFixtures.capture_guidance_outside_the_existing_session_consent.then_text};freeze(next);
  const h=harness(original);h.camera();h.check();h.accept(next);assert.equal(h.selected(),true);assert.deepEqual(h.calls,[]);h.controller.destroy();
});
