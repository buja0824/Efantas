
const koFixtures = require('./fixtures/ko/server_tools.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const tools=require('../../deploy/ops_web/static/desktop/server-tools.js');
const workspace=require('../../deploy/ops_web/static/desktop/workspace.js');

test('all server screens stay available to every role with recommendations first',()=>{
  for(const mode of ['beginner','general','developer','researcher']){
    const list=tools.groups(mode);
    assert.equal(list.length,7);
    assert.equal(new Set(list.map(t=>t.id)).size,7);
    const firstOther=list.findIndex(t=>!t.recommended);
    if(firstOther>=0)assert.ok(list.slice(firstOther).every(t=>!t.recommended));
  }
  assert.equal(tools.groups('researcher',koFixtures.all_server_screens_stay_available_to_every.groups_text)[0].id,'review');
  assert.ok(tools.groups('developer','sLLM').some(t=>t.id==='search'));
  assert.deepEqual(tools.groups('beginner','no such feature'),[]);
});
test('server tools stay discoverable from home and visible on their active route',()=>{
  const store=workspace.createStore({get:(_,fallback)=>fallback,set:()=>{}});
  store.select('beginner');
  const hub=require('../../deploy/ops_web/static/desktop/workbench.js');
  assert.ok(hub.catalog().some(t=>t.route==='tools'));
  assert.ok(workspace.menu(store.snapshot(),['home','tools','tasks'],'tools').find(t=>t.id==='tools').visible);
  store.menus(true);assert.ok(workspace.menu(store.snapshot(),['home','tools','tasks'],'home').find(t=>t.id==='tools').visible);
});
