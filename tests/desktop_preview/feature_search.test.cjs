
const koFixtures = require('./fixtures/ko/feature_search.test.json');
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
const locale=require('../../deploy/ops_web/static/desktop/locale.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
const hub=require('../../deploy/ops_web/static/desktop/feature-hub.js');
afterEach(()=>locale.setLanguage('ko'));

test('installed route names and descriptions are searchable in either display language',()=>{
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    for(const [query,route] of [[koFixtures.installed_route_names_and_descriptions_are_searchable.text,'connections'],['connection','connections'],[koFixtures.installed_route_names_and_descriptions_are_searchable.text_2,'task-models'],['analysis models','task-models'],[koFixtures.installed_route_names_and_descriptions_are_searchable.text_3,'experiments'],['experiment','experiments']]){
      assert.ok(workbench.searchFeatures(query).some(item=>item.route===route),language+': '+query);
    }
    assert.equal(locale.language(),language);
  }
});

test('the feature library resolves translated nested actions without changing language or executing',()=>{
  let calls=0;
  const value=hub.create({EfantasLocale:locale,EfantasWorkbench:workbench,fetch(){calls++;throw Error('Navigation cannot request execution');}});
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    for(const [query,id] of [[koFixtures.the_feature_library_resolves_translated_nested_actions.text,'language'],['language','language'],[koFixtures.the_feature_library_resolves_translated_nested_actions.text_2,'local-llm-install'],['local LLM','local-llm-install'],[koFixtures.the_feature_library_resolves_translated_nested_actions.text_3,'model-capacity'],['memory','model-capacity']]){
      assert.ok(value.search(query).some(item=>item.matchingSections.some(section=>section.id===id)),language+': '+query);
    }
    assert.equal(locale.language(),language);
  }
  assert.equal(calls,0);
});

test('empty, unmatched and NFKC queries keep bounded catalogue results and original labels',()=>{
  const value=hub.create({EfantasLocale:locale,EfantasWorkbench:workbench});
  assert.equal(value.search('').length,22);
  assert.equal(value.search('SMOKE_nonexistent_name').length,0);
  assert.ok(value.search('ＧＧＵＦ').some(item=>item.route==='settings'));
  assert.equal(locale.t('menu.work'),koFixtures.empty_unmatched_and_nfkc_queries_keep_bounded.expected);
  locale.setLanguage('en');assert.equal(locale.t('menu.work'),'Workspace');
});

test('translated descriptions never truncate the original feature aliases',()=>{
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    for(const [query,route] of [['OCR','photo-tasks'],[koFixtures.translated_descriptions_never_truncate_the_original_feature.text,'photo-tasks'],['MCP','task-documents'],[koFixtures.translated_descriptions_never_truncate_the_original_feature.text_2,'task-models']]){
      assert.ok(workbench.searchFeatures(query).some(item=>item.route===route),language+': '+query);
    }
  }
});
