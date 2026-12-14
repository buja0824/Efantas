'use strict';
const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const koFixtures = require('./fixtures/ko/legacy_data_test.json');
const desktop = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');
const loader = fs.readFileSync(path.join(desktop, 'locales/catalog.js'), 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));
const document = language => ({version:1, language,
  metadata:{label:language,locale:language,coverage:'fixture',reviewed:false},
  messages:{display:language==='ko'?koFixtures.display_text:'Current {value}'}});
function setup(ko=document('ko'), en=document('en')) {
  const context=vm.createContext({});
  vm.runInContext('globalThis.EfantasLocale_ko=JSON.parse('+JSON.stringify(JSON.stringify(ko))+');globalThis.EfantasLocale_en=JSON.parse('+JSON.stringify(JSON.stringify(en))+');',context);
  return {context,run:()=>vm.runInContext(loader,context)};
}
test('fixed source is frozen, separate from messages, and independent of presentation language',()=>{
  const ko=document('ko');ko.legacy={'wire.marker':koFixtures.wire_text};
  const h=setup(ko);h.run();
  assert.equal(h.context.EfantasLegacyKorean['wire.marker'],koFixtures.wire_text);
  assert.ok(Object.isFrozen(h.context.EfantasLegacyKorean));
  assert.equal(Object.hasOwn(h.context.EfantasLocaleCatalog.messages,'wire.marker'),false);
  vm.runInContext(fs.readFileSync(path.join(desktop,'locale.js'),'utf8'),h.context);
  for(const language of ['ko','en']) {
    h.context.EfantasLocale.setLanguage(language);
    assert.equal(h.context.EfantasLegacyKorean['wire.marker'],koFixtures.wire_text);
  }
});
test('missing legacy field yields empty data without copying UI or English messages',()=>{
  const h=setup();h.run();
  assert.deepEqual(plain(h.context.EfantasLegacyKorean),{});
  assert.deepEqual(Object.keys(h.context.EfantasLocaleCatalog.messages),['display']);
});
test('malformed source data fails before publishing either catalog or legacy data',()=>{
  for(const legacy of [null,[],true,'text',{key:[]},{key:''},{key:'  '},{constructor:'text'}, {'bad key':'text'},JSON.parse('{"__proto__":"text"}')]) {
    const ko=document('ko');ko.legacy=legacy;const h=setup(ko);
    assert.throws(h.run,/Invalid app legacy source data/);
    assert.equal(h.context.EfantasLocaleCatalog,undefined);
    assert.equal(h.context.EfantasLegacyKorean,undefined);
  }
});
test('only the explicit Korean source field is accepted and other fields stay rejected',()=>{
  for(const [language,key] of [['en','legacy'],['ko','unknown'],['en','unknown']]) {
    const ko=document('ko'),en=document('en');
    (language==='ko'?ko:en)[key]={'wire.marker':'Historical text'};
    assert.throws(setup(ko,en).run,/Invalid or missing app locale data/);
  }
});
test('packaged historical data does not execute marker text',()=>{
  const ko=document('ko');ko.legacy={'wire.marker':'globalThis.executed=true; {value}'};
  const h=setup(ko);h.run();
  assert.equal(h.context.executed,undefined);
  assert.equal(h.context.EfantasLegacyKorean['wire.marker'],ko.legacy['wire.marker']);
});
