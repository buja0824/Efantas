
const koFixtures = require('./fixtures/ko/restore_changes.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {changeSummary}=require('../../deploy/ops_web/static/desktop/restore-controls.js');
test('change result preserves false, null and chain order and escapes server strings',()=>{
  const html=changeSummary({layer:{enabled:{before:false,after:true},combine:{before:null,after:'<img onerror=x>'}},chain:{before:['b','a'],after:['a','b']}});
  assert.ok(html.includes('false</td><td>true'));assert.ok(html.includes('null</td>'));assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<img'));assert.ok(html.includes(koFixtures.change_result_preserves_false_null_and_chain.includes_text));
});
test('absent or malformed change information does not invent a change',()=>{
  assert.equal(changeSummary(null),'');assert.match(changeSummary([]),new RegExp(koFixtures.absent_or_malformed_change_information_does_not.pattern));
  assert.ok(!changeSummary({layer:{bad:{after:1}}}).includes('<dt>bad'));
});
