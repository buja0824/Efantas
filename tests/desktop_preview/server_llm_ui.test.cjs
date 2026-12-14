
const koFixtures = require('./fixtures/ko/server_llm_ui.test.json');
/* Public server provider labels are visible and escaped; keys stay native. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const context = vm.createContext({module: {exports: {}}, document: {addEventListener() {},querySelector:()=>null}, EfantasPlatform:{ready:Promise.resolve()}, MutationObserver:class{observe(){}disconnect(){}}});
for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../../deploy/ops_web/static/desktop',file),'utf8'),context,{filename:file});
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../deploy/ops_web/static/desktop/assistant.js'), 'utf8'), context);
const {setupPanel} = context.module.exports;
let checks = 0;
function check(name, callback) {callback(); checks++; console.log('PASS: ' + name);}
check('external and stored provider labels are visible together', () => {
  const html = setupPanel({routing: {}, server: {title: koFixtures.shared.title, message: koFixtures.shared.message, provider_text: koFixtures.shared.provider_text}});
  assert.match(html, /server-provider-summary/);
  assert.match(html, new RegExp(koFixtures.shared.pattern));
});
check('public provider text cannot inject HTML', () => {
  const html = setupPanel({routing: {}, server: {provider_text: '<script>unexpected()</script>'}});
  assert.ok(!html.includes('<script>'));
  assert.match(html, /&lt;script&gt;/);
});
check('older server without provider does not invent one', () => {
  const html = setupPanel({routing: {}, server: {title: koFixtures.shared.title}});
  assert.ok(!html.includes('server-provider-summary'));
});
check('LLM connection offers visible API and local choices even before server connection', () => {
  const html = setupPanel({routing: {}, server: {}});
  assert.match(html, new RegExp(koFixtures.shared.pattern_2));
  assert.match(html, new RegExp(koFixtures.shared.pattern_3));
  assert.match(html, /data-llm-setup="local"/);
  assert.match(html, new RegExp(koFixtures.shared.pattern_4));
  assert.doesNotMatch(html, new RegExp(koFixtures.shared.pattern_5));
});
console.log(JSON.stringify({passed: true, checks}));
