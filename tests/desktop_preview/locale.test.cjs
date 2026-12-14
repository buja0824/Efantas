
const koFixtures = require('./fixtures/ko/locale.test.json');
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
const locale=require('../../deploy/ops_web/static/desktop/locale.js');
const workspace=require('../../deploy/ops_web/static/desktop/workspace.js');
afterEach(()=>locale.setLanguage('ko'));

test('only KO/EN are offered and incomplete AI draft coverage stays explicit',()=>{
  assert.deepEqual(locale.supported().map(row=>row.code),['ko','en']);
  assert.equal(locale.setLanguage('fr'),false);
  assert.equal(locale.language(),'ko');
  assert.equal(locale.diagnostics().coverage,'core-workflows');
  assert.equal(locale.diagnostics().reviewed,false);
  locale.setLanguage('en');
  assert.match(locale.t('settings.translation_scope'),/may still contain Korean/);
  assert.match(locale.t('settings.translation_credit'),/AI-assisted draft/);
});
test('switching presentation keeps saved role, folds and execution objects unchanged',()=>{
  const values=new Map(),writes=[];
  const preferences={get:(key,fallback)=>values.has(key)?values.get(key):fallback,set:(key,value)=>{values.set(key,structuredClone(value));writes.push(key);}};
  const store=workspace.createStore(preferences);
  store.select('researcher');store.group('tools',true);
  const before=structuredClone(values.get('workspace-layout-v1')),count=writes.length;
  const execution={draft:koFixtures.switching_presentation_keeps_saved_role_folds_and.draft,run_id:'current-run',permission:false};
  locale.setLanguage('en');
  assert.equal(workspace.label('photo-tasks'),'New analysis');
  assert.equal(store.snapshot().label,'Researcher');
  assert.deepEqual(values.get('workspace-layout-v1'),before);
  assert.equal(writes.length,count);
  assert.deepEqual(execution,{draft:koFixtures.switching_presentation_keeps_saved_role_folds_and.draft,run_id:'current-run',permission:false});
  locale.setLanguage('ko');assert.equal(workspace.label('photo-tasks'),koFixtures.switching_presentation_keeps_saved_role_folds_and.expected);
});
test('the native host language starts the renderer before the first paint',()=>{
  // The host passes the saved language, or the system language on first run.
  const source=fs.readFileSync('deploy/ops_web/static/desktop/locale.js','utf8');
  const catalog={version:1,languages:{ko:{locale:'ko-KR'},en:{locale:'en-US'}},messages:{}};
  for (const [host,expected] of [[{language:'en'},'en'],[{language:'ko'},'ko'],[{language:'fr'},'ko'],[{language:42},'ko'],[{},'ko'],[undefined,'ko']]) {
    const sandbox={EfantasLocaleCatalog:catalog,Intl,module:{exports:{}},...(host?{EfantasHost:host}:{})};
    vm.runInNewContext(source,sandbox);
    assert.equal(sandbox.module.exports.language(),expected,JSON.stringify(host));
  }
});
test('JSON catalog missing translation falls back to English then Korean without evaluating text',()=>{
  const source=fs.readFileSync('deploy/ops_web/static/desktop/locale.js','utf8');
  const sandbox={EfantasLocaleCatalog:{version:1,languages:{ko:{locale:'ko-KR'},en:{locale:'en-US'}},messages:{onlyKo:{ko:koFixtures.json_catalog_missing_translation_falls_back_to.ko},onlyEn:{en:'English'},parameter:{en:'Hello {name} {remaining}'}}},Intl,module:{exports:{}}};
  vm.runInNewContext(source,sandbox);
  const api=sandbox.module.exports;
  api.setLanguage('en');assert.equal(api.t('onlyKo'),koFixtures.json_catalog_missing_translation_falls_back_to.expected);
  api.setLanguage('ko');assert.equal(api.t('onlyEn'),'English');
  assert.equal(api.t('parameter',{name:'<script>'}),'Hello <script> {remaining}');
  assert.equal(api.t('unknown',{},'fallback'),'fallback');
});
test('selected locale formats numbers/dates and header diagnostics do not imply complete translation',()=>{
  locale.setLanguage('en');
  assert.deepEqual(locale.headers(),{'Accept-Language':'en'});
  assert.equal(locale.number(1234.5),'1,234.5');
  assert.equal(locale.date('invalid'),'');
  assert.equal(locale.date('2026-10-12T00:00:00Z',{timeZone:'UTC',month:'long',day:'numeric'}),'October 12');
  locale.setServerLanguages(['ko']);
  assert.equal(locale.diagnostics().server_support,false);
  locale.noteResponse({'content-language':'ko'});
  assert.equal(locale.diagnostics().response_language,'ko');
  assert.equal(locale.language(),'en');
  locale.setServerLanguages(['ko','en']);assert.equal(locale.diagnostics().server_support,true);
});
