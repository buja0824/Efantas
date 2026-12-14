'use strict';
const koFixtures = require('./fixtures/ko/lifecycle_idle.test.json');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test=require('node:test');
const assert=require('node:assert/strict');
const {viewState,idleState,attentionKey,needsAttention}=require('../../deploy/ops_web/static/desktop/lifecycle.js');

// Before any connection the bar must not talk about "search" or offer a disabled stop.
test('home before connecting says not connected and hides stop',()=>{
  const view=viewState({status:'unknown',reason:koFixtures.home_before_connecting_says_not_connected_and.reason},{},'#home');
  assert.equal(view.status,koFixtures.home_before_connecting_says_not_connected_and.expected);assert.equal(view.hideStop,true);assert.equal(view.canStop,false);
  assert.doesNotMatch(view.status,new RegExp(koFixtures.home_before_connecting_says_not_connected_and.pattern));
});
test('connected and idle says nothing is running',()=>{
  for(const route of ['home','features']){
    const view=viewState({status:'stopped'},{connection:'ready',supported:false},'#'+route);
    assert.equal(view.status,koFixtures.connected_and_idle_says_nothing_is_running.expected);assert.equal(view.hideStop,true);
  }
});
test('a running device search is still shown everywhere with its stop control',()=>{
  const view=viewState({status:'running',can_stop:true},{},'#home');
  assert.match(view.status,new RegExp(koFixtures.a_running_device_search_is_still_shown.pattern));assert.equal(view.canStop,true);assert.notEqual(view.hideStop,true);
});
test('device-search pages keep their own status words',()=>{
  assert.equal(viewState({status:'unknown'},{},'#search').status,koFixtures.device_search_pages_keep_their_own_status.expected);
});

// The docked shell folds the bar away only when there is nothing to stop, wait for, cancel or look at.
test('the bar is idle only without running work, failures, pending steps or capture',()=>{
  const idle=(legacy,photo,hash='#home',capture=null)=>idleState(viewState(legacy,photo,hash),legacy,photo,capture);
  assert.equal(idle({status:'stopped'},{connection:'ready',supported:true}),true);
  assert.equal(idle({status:'unknown'},{},'#features'),true);
  for(const status of ['running','deploying','error'])assert.equal(idle({status},{connection:'ready'}),false,status);
  assert.equal(idle({status:'stopped',can_cancel:true},{}),false);
  assert.equal(idle({status:'stopped',can_cancel_deploy:true},{}),false);
  // A run that failed or was interrupted is a failure to look at, until another run replaces it.
  for(const state of ['queued','preparing','running','cancelling','failed','interrupted'])
    for(const hash of ['#photo-tasks','#home'])
      assert.equal(idle({status:'stopped'},{connection:'ready',supported:true,run:{run_id:'r1',state}},hash),false,state+' '+hash);
  // Pages whose bar does not name the failure would show only their idle status: the bar stays folded there.
  for(const state of ['failed','interrupted'])
    for(const hash of ['#models','#settings','#features'])
      assert.equal(idle({status:'stopped'},{connection:'ready',supported:true,run:{run_id:'r1',state}},hash),true,state+' '+hash);
  assert.equal(idle({status:'stopped'},{connection:'ready',supported:true,run:{run_id:'r1',state:'succeeded'}},'#photo-tasks'),true);
  assert.equal(idle({status:'stopped'},{connection:'ready',supported:true,busy:true},'#photo-tasks'),false);
  assert.equal(idle({status:'stopped'},{connection:'ready',supported:true,pending_command:'plan'},'#photo-tasks'),false);
  assert.equal(idle({status:'stopped'},{connection:'error'},'#photo-tasks'),false);
  assert.equal(idle({status:'stopped'},{connection:'ready'},'#home',{active:true}),false);
  assert.equal(idle({status:'stopped'},{connection:'ready'},'#home',{active:false}),true);
});
test('the lower panel opens once when work starts or a started run fails, not for old results',()=>{
  const key=(legacy,photo)=>attentionKey(legacy,photo);
  assert.equal(key({status:'stopped'},{run:{run_id:'r1',state:'running'}}),'run:r1');
  assert.equal(key({status:'stopped'},{run:{run_id:'r1',state:'failed'}}),'failed:r1');
  assert.equal(key({status:'deploying'},{}),'search');
  assert.equal(key({status:'error'},{}),'search-error');
  assert.equal(key({status:'stopped'},{run:{run_id:'r1',state:'succeeded'}}),'');
  assert.equal(needsAttention('','run:r1'),true);
  assert.equal(needsAttention('run:r1','run:r1'),false);
  assert.equal(needsAttention('run:r1','run:r2'),true);
  assert.equal(needsAttention('run:r1','failed:r1'),true);
  assert.equal(needsAttention('','failed:r1'),false);
  assert.equal(needsAttention('run:r2','failed:r1'),false);
  assert.equal(needsAttention('','search'),true);
  assert.equal(needsAttention('search','search-error'),true);
  assert.equal(needsAttention('','search-error'),false);
  assert.equal(needsAttention('run:r1',''),false);
});
