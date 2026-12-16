'use strict';
const koFixtures = require('./fixtures/ko/lifecycle_ui.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const {viewState,dispatch,install}=require('../../deploy/ops_web/static/desktop/lifecycle.js');
const legacy={status:'running',can_stop:true,can_cancel:true,can_cancel_deploy:true};
const photo={connection:'ready',supported:true,can_write:true,busy:false,phase:'running',selected_run_id:'photo-run',run:{run_id:'photo-run',state:'running'}};

test('photo status and stop are independent from legacy state',()=>{
  const view=viewState({status:'unknown'},photo,'#photo-tasks');
  assert.equal(view.status,koFixtures.photo_status_and_stop_are_independent_from.expected);assert.equal(view.stopLabel,koFixtures.photo_status_and_stop_are_independent_from.expected_2);assert.equal(view.canStop,true);assert.equal(view.canCancel,false);assert.equal(view.canCancelDeploy,false);
  const calls=[],bridge={requestStop:()=>calls.push('legacy-stop'),requestExit:()=>calls.push('exit')};
  dispatch('stop',view,bridge,{cancelRun:()=>calls.push('photo-stop')});dispatch('exit',view,bridge,{});assert.deepEqual(calls,['photo-stop','exit']);
});

test('photo stop requires current active run and a ready writable connection',()=>{
  for(const patch of [{can_write:false},{busy:true},{pending_command:{kind:'cancel'}},{supported:false},{connection:'error'},{selected_run_id:'other'},{run:{run_id:'photo-run',state:'cancelling'}},{run:{run_id:'photo-run',state:'succeeded'}},{run:null}]){
    const view=viewState(legacy,{...photo,...patch},'#photo-tasks');assert.equal(view.canStop,false);dispatch('stop',view,{requestStop(){throw Error('legacy stop');}},{cancelRun(){throw Error('photo stop');}});
  }
  assert.match(viewState(legacy,{...photo,run:{...photo.run,state:'cancelling'}},'#photo-tasks').status,new RegExp(koFixtures.photo_stop_requires_current_active_run_and.pattern));
  assert.match(viewState(legacy,{connection:'unavailable'},'#photo-tasks').status,new RegExp(koFixtures.photo_stop_requires_current_active_run_and.pattern_2));
  assert.match(viewState(legacy,{connection:'ready',supported:true,phase:'confirm'},'#photo-tasks').status,new RegExp(koFixtures.photo_stop_requires_current_active_run_and.pattern_3));
});

test('legacy route retains recovery, deployment and stop behavior',()=>{
  const view=viewState({...legacy,status_message:koFixtures.legacy_route_retains_recovery_deployment_and_stop.status_message,deploy_cancel_message:koFixtures.legacy_route_retains_recovery_deployment_and_stop.deploy_cancel_message},photo,'#search');assert.equal(view.status,koFixtures.legacy_route_retains_recovery_deployment_and_stop.expected);assert.equal(view.canCancel,true);assert.equal(view.canCancelDeploy,true);
  const calls=[],bridge={requestStop:()=>calls.push('stop'),cancelPreparation:()=>calls.push('cancel'),requestCancelDeployment:()=>calls.push('deploy')};
  for(const action of ['stop','cancel','deploy'])dispatch(action,view,bridge,{cancelRun(){throw Error('wrong run');}});assert.deepEqual(calls,['stop','cancel','deploy']);
  for(const action of ['cancel','deploy'])dispatch(action,viewState(legacy,photo,'#photo-tasks'),{cancelPreparation(){throw Error('hidden');},requestCancelDeployment(){throw Error('hidden');}},{});
});

test('bridge updates and hash changes repaint cached state and preserve capture controls',()=>{
  const original={document:global.document,location:global.location,addEventListener:global.addEventListener};
  const listeners={},callbacks={},elements={};
  const element=()=>({hidden:false,textContent:'',listeners:{},setAttribute(){},addEventListener(name,callback){this.listeners[name]=callback;},prepend(...children){this.children=children;}});
  const bar=element();bar.querySelector=selector=>elements[selector]??=element();let created=0;
  global.document={createElement:()=>created++===0?bar:element(),querySelector:()=>({after(){}})};
  global.location={hash:'#search'};global.addEventListener=(event,callback)=>listeners[event]=callback;
  const calls=[],platform={lifecycleApi:{stateChanged:{connect:cb=>callbacks.legacy=cb},refresh(){},requestStop:()=>calls.push('legacy'),requestExit:()=>calls.push('exit')},photoTasks:{stateChanged:{connect:cb=>callbacks.photo=cb},getState:cb=>cb(JSON.stringify(photo)),cancelRun:()=>calls.push('photo')},screenCapture:{stateChanged:{connect:cb=>callbacks.capture=cb},refresh(){},stopCapture:()=>calls.push('capture')}};
  try{
    install(platform);callbacks.legacy(JSON.stringify(legacy));assert.equal(elements['.lifecycle-status'].textContent,koFixtures.bridge_updates_and_hash_changes_repaint_cached.expected);
    global.location.hash='#photo-tasks';listeners.hashchange();assert.equal(elements['.lifecycle-status'].textContent,koFixtures.bridge_updates_and_hash_changes_repaint_cached.expected_2);assert.equal(elements['[data-lifecycle=cancel]'].hidden,true);
    callbacks.legacy(JSON.stringify({status:'unknown'}));assert.equal(elements['.lifecycle-status'].textContent,koFixtures.bridge_updates_and_hash_changes_repaint_cached.expected_2);
    callbacks.photo(JSON.stringify({...photo,run:{...photo.run,state:'cancelling'}}));assert.match(elements['.lifecycle-status'].textContent,new RegExp(koFixtures.bridge_updates_and_hash_changes_repaint_cached.pattern));assert.equal(elements['[data-lifecycle=stop]'].disabled,true);
    callbacks.capture(JSON.stringify({active:true,ready:true,label:koFixtures.bridge_updates_and_hash_changes_repaint_cached.label,fps_limit:5}));assert.equal(bar.children[0].hidden,false);assert.match(bar.children[0].textContent,new RegExp(koFixtures.bridge_updates_and_hash_changes_repaint_cached.pattern_2));bar.children[1].listeners.click();assert.deepEqual(calls,['capture']);
    global.location.hash='#search';listeners.hashchange();assert.equal(elements['.lifecycle-status'].textContent,koFixtures.bridge_updates_and_hash_changes_repaint_cached.expected_3);
  }finally{for(const [key,value]of Object.entries(original)){if(value===undefined)delete global[key];else global[key]=value;}}
});

test('recovered video history waits for connection checks and keeps its media-specific controls',()=>{
  const value={...photo,connection:'checking',task:{inputs:[{input_id:'video',kind:'video'}]}};
  let view=viewState(legacy,value,'#photo-tasks');assert.equal(view.canStop,false);assert.match(view.status,new RegExp(koFixtures.recovered_video_history_waits_for_connection_checks.pattern));
  view=viewState(legacy,{...value,connection:'ready'},'#photo-tasks');assert.equal(view.canStop,true);assert.equal(view.stopLabel,koFixtures.recovered_video_history_waits_for_connection_checks.expected);
  const calls=[];dispatch('stop',view,{requestStop:()=>calls.push('legacy')},{cancelRun:()=>calls.push('common')});assert.deepEqual(calls,['common']);
});

test('live camera and screen keep video status and stop labels from input or restored task/plan',()=>{
  for(const kind of ['camera','screen'])for(const source of ['input','task','plan']){
    const selected=source==='input'?{input:{kind}}:{[source]:{inputs:[{kind}]}};
    const view=viewState(legacy,{...photo,...selected},'#photo-tasks');
    assert.equal(view.status,koFixtures.live_camera_and_screen_keep_video_status.expected);assert.equal(view.stopLabel,koFixtures.live_camera_and_screen_keep_video_status.expected_2);assert.equal(view.canStop,true);
    const checking=viewState(legacy,{...photo,...selected,connection:'checking'},'#photo-tasks');
    assert.match(checking.status,new RegExp(koFixtures.live_camera_and_screen_keep_video_status.pattern));assert.equal(checking.canStop,false);
    const calls=[];dispatch('stop',view,{requestStop:()=>calls.push('legacy')},{cancelRun:()=>calls.push('live')});assert.deepEqual(calls,['live']);
  }
});


test('all common workspace routes retain the common run cancel scope',()=>{
 const legacy={status:'running',can_stop:true},photo={connection:'ready',supported:true,can_write:true,selected_run_id:'common-run',run:{run_id:'common-run',state:'running'}};
 for(const route of ['photo-tasks','activity','analysis-results','task-models','identity','references']){
   const value=viewState(legacy,photo,'#'+route);assert.equal(value.isPhoto,true);assert.equal(value.canStop,true);assert.match(value.stopLabel,new RegExp(koFixtures.all_common_workspace_routes_retain_the_common.pattern));
 }
 assert.equal(viewState(legacy,photo,'#results').isPhoto,false);
});


test('home offers the common cancel scope and still mentions an active device search',()=>{
 const value=viewState({status:'running',can_stop:true},{connection:'ready',supported:true,can_write:true,selected_run_id:'r',run:{run_id:'r',state:'running'}},'#home');
 assert.equal(value.isPhoto,true);assert.match(value.status,new RegExp(koFixtures.home_offers_the_common_cancel_scope_and.pattern));
});

test('interpretation waiting requires a connected supported server before exposing the stop control',()=>{
  const interpreting={connection:'ready',supported:true,busy:true,phase:'interpreting'};
  assert.equal(viewState({},interpreting,'#photo-tasks').canStopWaiting,true);
  for(const patch of [{connection:'error'},{connection:'unavailable'},{connection:'checking'},{supported:false},{supported:null},{busy:false},{phase:'request'}]){
    const view=viewState({}, {...interpreting,...patch},'#photo-tasks');assert.equal(view.canStopWaiting,false);
    dispatch('wait',view,{}, {stopWaitingForInterpretation(){throw Error('stale wait control');}});
  }
});

test('a running analysis is named and stoppable on every page, and a second running kind gets its own stop',()=>{
  const {otherStops,runningNow}=require('../../deploy/ops_web/static/desktop/lifecycle.js');
  const idleSearch={status:'stopped',can_stop:false};
  for(const route of ['#roadmap','#features','#settings','#home']){
    const view=viewState(idleSearch,{...photo,supported:true},route);
    assert.equal(view.isPhoto,true,route);assert.equal(view.canStop,true,route);assert.equal(view.hideStop,false,route);assert.doesNotMatch(view.stopLabel,/■/);
    assert.equal(otherStops(view,idleSearch,photo).run,null,route);
  }
  // A device-search page keeps its own search view; the run gets its own stop that calls the guarded run cancel only.
  const searchPage={...viewState(idleSearch,photo,'#search'),canStopWaiting:false};searchPage.others=otherStops(searchPage,idleSearch,photo);
  assert.equal(searchPage.isPhoto,false);assert.equal(searchPage.others.run.canStop,true);assert.doesNotMatch(searchPage.others.run.label,/■/);assert.ok(searchPage.others.run.title.length>0);
  const calls=[],bridge={requestStop:()=>calls.push('search')},common={cancelRun:()=>calls.push('run')};
  dispatch('stop-run',searchPage,bridge,common);dispatch('stop-search',searchPage,bridge,common);assert.deepEqual(calls,['run']);
  for(const patch of [{busy:true},{can_write:false},{selected_run_id:'other'},{pending_command:{kind:'cancel'}},{run:{run_id:'photo-run',state:'cancelling'}}]){
    const value={...photo,...patch},view=viewState(idleSearch,value,'#monitor');view.others=otherStops(view,idleSearch,value);
    assert.ok(view.others.run,'a run still in progress stays named');assert.equal(view.others.run.canStop,false);
    dispatch('stop-run',view,bridge,{cancelRun(){throw Error('unguarded run cancel');}});
  }
  const finished={...photo,run:{run_id:'photo-run',state:'succeeded'}},doneView=viewState(idleSearch,finished,'#search');assert.equal(otherStops(doneView,idleSearch,finished).run,null);
  // An analysis page with a device search running offers the search stop, which keeps its native confirmation.
  const running={status:'running',can_stop:true},photoView=viewState(running,photo,'#photo-tasks');photoView.others=otherStops(photoView,running,photo);
  assert.equal(photoView.isPhoto,true);assert.equal(photoView.others.search.canStop,true);assert.equal(photoView.others.run,null);
  calls.length=0;dispatch('stop-search',photoView,bridge,common);dispatch('stop',photoView,bridge,common);assert.deepEqual(calls,['search','run']);
  assert.equal(otherStops(photoView,{status:'stopped',can_stop:false},photo).search,null);
  // The badge says "running" only while something runs now.
  assert.equal(runningNow(idleSearch,photo,null),true);assert.equal(runningNow(running,{},null),true);assert.equal(runningNow({status:'deploying'},{},null),true);
  assert.equal(runningNow({},{connection:'ready',supported:true,busy:true,phase:'interpreting'},null),true);assert.equal(runningNow({},{},{active:true}),true);
  for(const state of ['succeeded','failed','cancelled','interrupted'])assert.equal(runningNow(idleSearch,{...photo,run:{run_id:'photo-run',state}},{active:false}),false,state);
});

test('the bar shows the running badge, the extra stops with tooltips, and hides them again when the work ends',()=>{
  const original={document:global.document,location:global.location,addEventListener:global.addEventListener};
  const listeners={},callbacks={},elements={};
  const element=()=>({hidden:false,disabled:false,textContent:'',title:'',listeners:{},setAttribute(){},addEventListener(name,callback){this.listeners[name]=callback;},prepend(){}});
  const bar=element();bar.querySelector=selector=>elements[selector]??=element();let created=0;
  global.document={createElement:()=>created++===0?bar:element(),querySelector:()=>({after(){}}),addEventListener(){}};
  global.location={hash:'#search'};global.addEventListener=(event,callback)=>listeners[event]=callback;
  const calls=[],platform={lifecycleApi:{stateChanged:{connect:cb=>callbacks.legacy=cb},refresh(){},requestStop:()=>calls.push('search'),requestExit:()=>calls.push('exit')},photoTasks:{stateChanged:{connect:cb=>callbacks.photo=cb},getState(){},cancelRun:()=>calls.push('run')}};
  try{
    install(platform);callbacks.legacy(JSON.stringify({status:'stopped'}));
    assert.equal(elements['.lifecycle-running'].hidden,true);assert.equal(elements['[data-lifecycle=stop-run]'].hidden,true);
    for(const kind of ['run','search']){const node=elements['[data-lifecycle=stop-'+kind+']'];assert.equal(node.hidden,true);assert.ok(node.textContent.trim().length>0,kind+' stop keeps a name while hidden');assert.equal(node.disabled,true);}
    callbacks.photo(JSON.stringify(photo));
    assert.equal(elements['.lifecycle-running'].hidden,false);assert.ok(elements['.lifecycle-running'].textContent.length>0);
    const runStop=elements['[data-lifecycle=stop-run]'];assert.equal(runStop.hidden,false);assert.equal(runStop.disabled,false);assert.ok(runStop.title.length>0);assert.ok(runStop.textContent.length>0);
    assert.ok(elements['[data-lifecycle=exit]'].title.length>0);
    bar.listeners.click({target:{closest:()=>({dataset:{lifecycle:'stop-run'}})}});assert.deepEqual(calls,['run']);
    callbacks.photo(JSON.stringify({...photo,run:{...photo.run,state:'succeeded'}}));
    assert.equal(elements['[data-lifecycle=stop-run]'].hidden,true);assert.equal(elements['.lifecycle-running'].hidden,true);
  }finally{for(const [key,value]of Object.entries(original)){if(value===undefined)delete global[key];else global[key]=value;}}
});
