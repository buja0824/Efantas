
const koFixtures = require('./fixtures/ko/workspace.test.json');
const {test}=require('node:test');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const assert=require('node:assert/strict');
const workspace=require('../../deploy/ops_web/static/desktop/workspace.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
function prefs(initial={}) {const values=new Map(Object.entries(initial));return {get:(key,fallback)=>values.has(key)?values.get(key):fallback,set:(key,value)=>values.set(key,structuredClone(value))};}

test('new users start with general layout and legacy guide preference survives',()=>{
  assert.equal(workspace.createStore(prefs()).snapshot().mode,'general');
  assert.equal(workspace.createStore(prefs({guide:true})).snapshot().guide,true);
});
test('mode, guide and menu choices persist independently for each presentation preset',()=>{
  const p=prefs(),s=workspace.createStore(p);
  s.select('beginner');assert.equal(s.snapshot().guide,true);s.guide(false);s.menus(true);
  s.select('researcher');assert.equal(s.snapshot().guide,false);assert.equal(s.snapshot().allMenus,false);
  s.guide(true);s.select('beginner');assert.equal(s.snapshot().guide,false);assert.equal(s.snapshot().allMenus,true);
  assert.deepEqual(workspace.createStore(p).snapshot(),s.snapshot());
});
test('malformed saved profiles fall back and unknown selections do not change state',()=>{
  for(const value of [null,[],{version:2,mode:'developer'},{version:1,mode:'owner'}]) {
    const s=workspace.createStore(prefs({'workspace-layout-v1':value}));const before=s.snapshot();s.select('owner');assert.deepEqual(s.snapshot(),before);assert.equal(before.mode,'general');
  }
});
test('focused route stays in basic navigation and every route remains reachable through full menu',()=>{
  const s=workspace.createStore(prefs());s.select('beginner');const routes=['home','search','results','models','chain','configuration'];
  let menu=workspace.menu(s.snapshot(),routes,'chain');assert.equal(menu.find(r=>r.id==='chain').visible,true);assert.equal(menu.find(r=>r.id==='models').visible,false);
  s.menus(true);menu=workspace.menu(s.snapshot(),routes,'home');assert.ok(menu.every(r=>r.visible));assert.equal(menu.length,routes.length);
});
test('presets only publish display defaults, no permissions, connection or execution state',()=>{
  const s=workspace.createStore(prefs());s.select('developer');let state=s.snapshot();assert.equal(state.details.configuration,true);assert.equal(state.details.execution,true);
  s.select('researcher');state=s.snapshot();assert.equal(state.details.evidence,true);assert.equal(state.details.execution,undefined);
  for(const key of ['allow_feedback','commands','api_url','running'])assert.equal(state[key],undefined);
});
test('local task documents are reachable in every role without adding an execution step',()=>{
  const store=workspace.createStore(prefs());
  const routes=['home','progress','task-documents'];
  for(const role of ['beginner','general','developer','researcher']) {
    store.select(role);
    let item=workspace.menu(store.snapshot(),routes,'home').find(x=>x.id==='task-documents');
    assert.equal(item.visible,['developer','researcher'].includes(role));
    store.menus(true);
    item=workspace.menu(store.snapshot(),routes,'home').find(x=>x.id==='task-documents');
    assert.equal(item.visible,true);
    assert.equal(workspace.menu(store.snapshot(),routes,'task-documents').filter(x=>x.id==='task-documents').length,1);
  }
  assert.ok(!workspace.steps.includes('task-documents'));
});
test('photo analysis is directly reachable for all four user roles',()=>{
  const store=workspace.createStore(prefs());
  for(const role of ['beginner','general','developer','researcher']) {
    store.select(role);
    const menu=workspace.menu(store.snapshot(),['home','photo-tasks','progress'],'home');
    assert.equal(menu.find(x=>x.id==='photo-tasks').visible,true);
    assert.ok(menu.findIndex(x=>x.id==='photo-tasks')<menu.findIndex(x=>x.id==='progress'));
  }
});
test('offline shortcuts only target implemented sample screens',()=>{
  const s=workspace.createStore(prefs());s.select('developer');const html=workspace.home(s.snapshot(),['home','search','results'],false);
  assert.ok(html.includes('#search'));assert.ok(html.includes('#results'));assert.ok(!html.includes('href="#chain"'));assert.ok(html.includes(koFixtures.offline_shortcuts_only_target_implemented_sample_screens.includes_text));
});
test('source evidence preserves zero, labels missing fields and escapes server text',()=>{
  const html=workspace.evidence({id:'0',queryId:'',cameraId:'<img src=x>',timestamp:null,sample:true});
  assert.ok(html.includes('<dd>0</dd>'));assert.ok(html.includes(koFixtures.source_evidence_preserves_zero_labels_missing_fields.includes_text));assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<img'));assert.ok(html.includes(koFixtures.source_evidence_preserves_zero_labels_missing_fields.includes_text_2));
});
test('notification and returned objects cannot mutate stored defaults',()=>{
  const s=workspace.createStore(prefs()),events=[];const stop=s.subscribe((state,kind)=>events.push(kind));s.select('developer');s.snapshot().details.configuration=false;
  assert.equal(s.snapshot().details.configuration,true);s.select('developer');assert.deepEqual(events,['mode']);stop();s.select('general');assert.deepEqual(events,['mode']);
});
test('common analysis stays primary while the seven existing expert stages remain reachable',()=>{
  const s=workspace.createStore(prefs()),available=workspace.routeIds;
  assert.deepEqual(workspace.steps,['domains','models','chain','configuration','search','monitor','results']);
  for(const mode of ['beginner','general','developer','researcher']) {
    s.select(mode);const menu=workspace.menu(s.snapshot(),available,'home');
    for(const route of ['photo-tasks','activity','analysis-results','connections','preparation','task-models'])
      assert.equal(menu.find(item=>item.id===route).visible,true,mode+': '+route);
    if(['developer','researcher'].includes(mode))for(const route of workspace.steps)
      assert.equal(menu.find(item=>item.id===route).visible,true,mode+': legacy '+route);
    assert.equal(menu.length,new Set(menu.map(item=>item.id)).size);
  }
});
test('all 22 feature destinations map to a supported route without mixing common and device results',()=>{
  const features=workbench.catalog();assert.equal(features.length,22);
  for(const feature of features)assert.ok(workspace.routeIds.includes(feature.route),feature.route);
  assert.equal(workspace.photoViews['analysis-results'],'results');
  assert.equal(workspace.photoViews.results,undefined);
  assert.equal(workspace.photoViews['task-models'],'models');assert.equal(workspace.photoViews.models,undefined);
  assert.ok(workspace.label('analysis-results').includes(koFixtures.all_22_feature_destinations_map_to_a.includes_text));assert.ok(workspace.label('results').includes(koFixtures.all_22_feature_destinations_map_to_a.includes_text_2));
});
test('major topic fold state persists by role without becoming execution state',()=>{
  const p=prefs(),s=workspace.createStore(p),events=[];s.subscribe((state,kind)=>events.push(kind));
  s.group('models',false);s.group('tools',true);
  assert.deepEqual(s.snapshot().groups,{models:false,tools:true});
  s.select('developer');assert.deepEqual(s.snapshot().groups,{});s.group('models',true);
  s.select('general');assert.deepEqual(s.snapshot().groups,{models:false,tools:true});
  s.snapshot().groups.models=true;assert.equal(s.snapshot().groups.models,false);
  assert.deepEqual(workspace.createStore(p).snapshot().groups,s.snapshot().groups);
  const before=events.length;s.group('unknown',true);s.group('models',1);s.group('models',false);
  assert.equal(events.length,before);
  for(const key of ['running','permission','completed','command'])assert.equal(s.snapshot().groups[key],undefined);
});

// The feature library is separate from the role-specific sidebar expansion.
test('feature library and settings stay visible in every role with a single canonical destination',()=>{
  const store=workspace.createStore(prefs());
  for(const mode of ['beginner','general','developer','researcher']) {
    store.select(mode);const rows=workspace.menu(store.snapshot(),workspace.routeIds,'home');
    assert.ok(rows.find(row=>row.id==='features').visible);
    assert.ok(rows.find(row=>row.id==='settings').visible);
    assert.ok(rows.findIndex(row=>row.id==='features')<rows.findIndex(row=>row.id==='connections'));
    assert.equal(new Set(rows.map(row=>row.id)).size,rows.length);
  }
});
