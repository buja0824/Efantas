
const koFixtures = require('./fixtures/ko/commands.test.json');
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
const locale=require('../../deploy/ops_web/static/desktop/locale.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
const hub=require('../../deploy/ops_web/static/desktop/feature-hub.js');
const {commandIndex,groupCommands}=require('../../deploy/ops_web/static/desktop/workbench-shell.js');
afterEach(()=>locale.setLanguage('ko'));

function subject(extra={}){
  return hub.create({EfantasLocale:locale,EfantasWorkbench:workbench,...extra});
}

test('page and detailed command identities come from the existing feature catalogue',()=>{
  const value=subject(),commands=value.commands();
  assert.equal(new Set(commands.map(row=>row.id)).size,commands.length);
  assert.deepEqual(commands.filter(row=>row.id.startsWith('route:')).map(row=>row.route),value.catalog().map(row=>row.route));
  for(const row of commands){
    const resolved=value.resolve(row.featureId);
    assert.ok(resolved,row.id);
    assert.equal(row.route,resolved.route);
    assert.equal(row.label,resolved.title);
    assert.ok(Array.isArray(row.terms));
  }
});

test('local LLM, sLLM and language have concrete shared destinations in either app language',()=>{
  const value=subject();
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    for(const [query,id]of [[koFixtures.local_llm_s_llm_and_language_have.text,'local-llm-install'],['local LLM','local-llm-install'],['sLLM','sllm-policy'],['GGUF','local-llm-install'],[koFixtures.local_llm_s_llm_and_language_have.text_2,'language'],['language','language']]){
      const row=value.searchCommands(query).find(row=>row.featureId===id);
      assert.equal(row?.id,'feature:'+id,language+': '+query);
      assert.equal(row.route,'settings');
    }
    assert.equal(locale.language(),language);
  }
  assert.equal(value.resolve('local-llm-install').target,'#local-llm');
  assert.equal(value.resolve('sllm-policy').target,'#sllm-preparation-heading');
  assert.equal(value.resolve('language').target,'#app-language');
});

test('feature library matches and command matches share nested feature metadata',()=>{
  const value=subject();
  for(const query of [koFixtures.feature_library_matches_and_command_matches_share.text,'MCP','sLLM',koFixtures.feature_library_matches_and_command_matches_share.text_2,'OCR',koFixtures.feature_library_matches_and_command_matches_share.text_3,koFixtures.feature_library_matches_and_command_matches_share.text_4,'Roboflow','memory']){
    const matched=value.search(query).flatMap(row=>row.matchingSections.map(section=>section.id));
    const commandIds=new Set(value.searchCommands(query).map(row=>row.featureId));
    assert.ok(matched.length,query);
    for(const id of matched)assert.ok(commandIds.has(id),query+': '+id);
  }
});

test('commands search accepts NFKC and all terms without reading values or requesting execution',()=>{
  let calls=0;const fail=()=>{calls++;throw Error('Command discovery cannot execute');};
  const value=subject({fetch:fail,assistantApi:{openSettings:fail},photoTasks:{action:fail}});
  assert.ok(value.searchCommands('ＧＧＵＦ').some(row=>row.featureId==='local-llm-install'));
  assert.equal(value.searchCommands('not_a_registered_smoke_command').length,0);
  assert.equal(value.searchCommands('<img src=x onerror=execute()>').length,0);
  assert.equal(value.open('https://example.invalid/?key=private'),false);
  assert.equal(value.open('feature:local-llm-install'),false);
  assert.equal(calls,0);
});

test('caller mutation cannot alter the code-owned command destinations or later metadata',()=>{
  const value=subject(),rows=value.commands(),row=rows.find(row=>row.featureId==='local-llm-install');
  row.route='arbitrary';row.terms.push('secretValueFromField');
  assert.equal(value.resolve('local-llm-install').route,'settings');
  assert.equal(value.searchCommands('secretValueFromField').length,0);
});

test('settings deep navigation reveals a filtered card before focus and uses safe pane navigation',()=>{
  const order=[],location={hash:'#features'};
  const target={hidden:true,tagName:'SECTION',parentElement:null,hasAttribute:()=>false,matches:()=>false,setAttribute(){},focus(options){order.push(['focus',options.preventScroll]);},scrollIntoView(){throw Error('Do not scroll hidden ancestors');}};
  const main={querySelector:selector=>selector==='#local-llm'?target:null};
  const value=subject({location,document:{querySelector:selector=>selector==='#main'?main:null},
    EfantasAppSettings:{reveal(node){assert.equal(node,target);target.hidden=false;order.push('settings');}},
    EfantasPaneNavigation:{reveal(node,options){assert.equal(node,target);order.push(['pane',options.block]);}},
    fetch(){throw Error('Deep navigation cannot install a model');}});
  assert.equal(value.open('local-llm-install'),true);
  assert.equal(location.hash,'#settings');
  assert.equal(value.afterRender('settings'),true);
  assert.deepEqual(order,['settings',['pane','start'],['focus',true]]);
  assert.equal(value.afterRender('settings'),false);
});

test('command navigation chooses first/last from the unselected state and wraps at boundaries',()=>{
  assert.equal(commandIndex(-1,'ArrowDown',4),0);
  assert.equal(commandIndex(-1,'ArrowUp',4),3);
  assert.equal(commandIndex(3,'ArrowDown',4),0);
  assert.equal(commandIndex(0,'ArrowUp',4),3);
  assert.equal(commandIndex(2,'Home',4),0);
  assert.equal(commandIndex(0,'End',4),3);
});

test('grouped results keep the best match first, so Enter without a selection opens the same row as before the grouping',()=>{
  // The command dialog orders its matches with this helper before it adds the category headers.
  assert.ok(fs.readFileSync(require.resolve('../../deploy/ops_web/static/desktop/workbench-shell.js'),'utf8').includes('const ordered=groupCommands(matched);'),'the command dialog does not order its matches with groupCommands');
  const value=subject();
  for(const [language,mode,query,first] of [
    ['ko','general',koFixtures.grouped_results_keep_the_best_match_first.search,'route:progress'],
    ['ko','general',koFixtures.grouped_results_keep_the_best_match_first.device,'route:progress'],
    ['ko','beginner',koFixtures.grouped_results_keep_the_best_match_first.face,'feature:face-blur-settings'],
    ['ko','general',koFixtures.grouped_results_keep_the_best_match_first.report,'route:results'],
    ['ko','general',koFixtures.grouped_results_keep_the_best_match_first.progress,'feature:device-history'],
    ['ko','general',koFixtures.grouped_results_keep_the_best_match_first.record,'feature:device-history'],
    ['en','general','device','route:progress'],['en','beginner','face','feature:face-blur-settings']]){
    locale.setLanguage(language);
    const rows=value.searchCommands(query,mode),grouped=groupCommands(rows),label=language+' '+mode+': '+query;
    const blocks=[...new Set(rows.map(row=>row.categoryId))];
    assert.ok(blocks.length>1,label);
    assert.equal(rows[0]?.id,first,label);
    assert.equal(grouped[0],rows[0],label);
    // One block per category, in the order of each category's first match; inside a block the recommended order stays.
    assert.deepEqual(grouped,blocks.flatMap(id=>rows.filter(row=>row.categoryId===id)),label);
  }
  assert.deepEqual(groupCommands(undefined),[]);
});

test('empty results and invalid selection values never produce an actionable row',()=>{
  for(const count of [0,-1,NaN,Infinity,1.5,'4'])assert.equal(commandIndex(0,'ArrowDown',count),-1);
  for(const value of [-8,NaN,Infinity,'0',999])assert.equal(commandIndex(value,'ArrowDown',4),0);
  assert.equal(commandIndex(1,'Escape',4),1);
  assert.equal(commandIndex(1,'a',4),1);
});

test('model command matches never join the end of one label to the start of another',()=>{
  const value=subject();
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    assert.ok(!value.searchCommands('sLLM').some(row=>row.featureId==='model-discovery'));
    assert.ok(!value.search('sLLM').flatMap(row=>row.matchingSections).some(row=>row.id==='model-discovery'));
    assert.ok(value.searchCommands('sLLM').some(row=>row.featureId==='model-registration'));
    assert.ok(value.searchCommands('model recommendations').some(row=>row.featureId==='model-discovery'));
  }
});
