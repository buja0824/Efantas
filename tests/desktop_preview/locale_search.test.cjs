
const koFixtures = require('./fixtures/ko/locale_search.test.json');
/* Search can read installed app labels without changing UI or execution state. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const source=name=>fs.readFileSync(path.join(desktop,name),'utf8');
const plain=value=>JSON.parse(JSON.stringify(value));

function localeHost(catalog){
  const events=[],writes=[],requests=[],listeners=new Map();
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],
    addEventListener(name,callback){if(!listeners.has(name))listeners.set(name,[]);listeners.get(name).push(callback);},
    dispatchEvent(event){events.push(event.type);for(const callback of listeners.get(event.type)||[])callback(event);}};
  const context=vm.createContext({Intl,document,Event:class{constructor(type){this.type=type;}},
    MutationObserver:class{observe(){}disconnect(){}},addEventListener(){},
    fetch(...args){requests.push(args);throw Error('Locale lookup must remain offline.');},
    localStorage:{setItem(...args){writes.push(args);}},
    userTask:{draft:koFixtures.shared.draft,consent:{accepted:true},run:{run_id:'synthetic-run',state:'running'}}});
  if(catalog)context.EfantasLocaleCatalog=catalog;
  else for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js'])vm.runInContext(source(file),context,{filename:file});
  vm.runInContext(source('locale.js'),context);
  return {context,api:context.EfantasLocale,events,writes,requests,listeners};
}

const fixture=()=>({version:1,languages:{ko:{locale:'ko-KR'},en:{locale:'en-US'},ja:{locale:'ja-JP'}},messages:{
  route:{ko:koFixtures.shared.ko,en:'Prepare models',ja:'モデルの準備',fr:'Inactive language'},
  onlyEn:{en:'English fallback'},onlyKo:{ko:koFixtures.shared.ko_2},same:{ko:'LLM',en:'LLM',ja:'LLM'},
  parameters:{ko:koFixtures.shared.ko_3,en:'Hello {name} {remaining}'},
}});

test('tFor reads another installed language without changing presentation, diagnostics or task state',()=>{
  const h=localeHost(fixture());h.api.setLanguage('en');
  const before=JSON.stringify({language:h.api.language(),headers:h.api.headers(),diagnostics:h.api.diagnostics(),
    documentLanguage:h.context.document.documentElement.lang,task:h.context.userTask});
  const count=h.events.length;
  assert.equal(h.api.tFor('ko','route'),koFixtures.t_for_reads_another_installed_language_without.expected);
  assert.equal(h.api.tFor('ja','route'),'モデルの準備');
  assert.equal(h.api.tFor('en','route'),'Prepare models');
  assert.equal(JSON.stringify({language:h.api.language(),headers:h.api.headers(),diagnostics:h.api.diagnostics(),
    documentLanguage:h.context.document.documentElement.lang,task:h.context.userTask}),before);
  assert.equal(h.events.length,count);
  assert.deepEqual(h.writes,[]);
  assert.deepEqual(h.requests,[]);
});

test('tFor uses the installed-language then English then Korean then caller fallback order',()=>{
  const h=localeHost(fixture());
  assert.equal(h.api.tFor('ja','onlyEn'),'English fallback');
  assert.equal(h.api.tFor('en','onlyKo'),koFixtures.t_for_uses_the_installed_language_then.expected);
  assert.equal(h.api.tFor('fr','route'),'Prepare models','An uninstalled catalog row is not a supported UI language.');
  assert.equal(h.api.tFor('__proto__','route'),'Prepare models');
  assert.equal(h.api.tFor('ko','missing',{},'Local fallback'),'Local fallback');
  assert.equal(h.api.tFor('ko','missing'),'missing');
});

test('parameter lookup is literal and keeps the caller values and unknown placeholders',()=>{
  const h=localeHost(fixture()),values=Object.freeze({name:'<script>syntheticOnly()</script>'});
  assert.equal(h.api.tFor('en','parameters',values),'Hello <script>syntheticOnly()</script> {remaining}');
  assert.deepEqual(values,{name:'<script>syntheticOnly()</script>'});
  assert.equal(h.api.language(),'ko');
});

test('searchTerms includes installed-language labels and English without changing the current language',()=>{
  const h=localeHost(fixture());h.api.setLanguage('ja');
  const before=h.events.length;
  assert.deepEqual(plain(h.api.searchTerms('route')),[koFixtures.search_terms_includes_installed_language_labels_and.text,'Prepare models','モデルの準備']);
  assert.equal(h.api.language(),'ja');
  assert.equal(h.events.length,before);
  assert.deepEqual(h.requests,[]);
});

test('English remains available to search even when only Korean is installed',()=>{
  const catalog=fixture();catalog.languages={ko:{locale:'ko-KR'}};
  const h=localeHost(catalog);
  assert.deepEqual(plain(h.api.searchTerms('route')),[koFixtures.english_remains_available_to_search_even_when.text,'Prepare models']);
  assert.equal(h.api.setLanguage('en'),false);
  assert.equal(h.api.language(),'ko');
});

test('searchTerms deduplicates trimmed labels and does not invent a key for an absent translation',()=>{
  const h=localeHost(fixture());
  assert.deepEqual(plain(h.api.searchTerms('same',' LLM ')),['LLM']);
  assert.deepEqual(plain(h.api.searchTerms('missing')),[]);
  assert.deepEqual(plain(h.api.searchTerms('missing',' Camera ')),['Camera']);
  assert.deepEqual(plain(h.api.searchTerms('missing','   ')),[]);
});

test('actual feature titles remain searchable in Korean and English in either app language',()=>{
  const h=localeHost();
  for(const language of ['ko','en']){
    h.api.setLanguage(language);
    const before=h.events.length;
    const terms=h.api.searchTerms('route.photo-tasks.title');
    assert.ok(terms.includes(koFixtures.actual_feature_titles_remain_searchable_in_korean.includes_text));
    assert.ok(terms.includes('New analysis'));
    assert.equal(h.api.language(),language);
    assert.equal(h.events.length,before);
  }
  assert.deepEqual(h.api.supported().map(row=>row.code).join(','),'ko,en');
});

async function settingsHost({native=false}={}){
  const h=localeHost(),stored=new Map(),updates=[],calls=[];
  let receive;
  const bridge=native?{stateChanged:{connect(callback){receive=callback;}},refresh(){calls.push('settings.refresh');},
    update(raw){updates.push(JSON.parse(raw));}}:null;
  h.context.EfantasPlatform={preferences:{get:(key,fallback)=>stored.has(key)?stored.get(key):fallback,
    setStored(key,value){stored.set(key,value);}},settingsApi:bridge,ready:Promise.resolve()};
  h.context.EfantasLLMSetup={render:()=>'<section data-key="synthetic-llm-setup">LLM setup</section>'};
  vm.runInContext(source('app-settings.js'),h.context);
  await Promise.resolve();
  if(native)receive(JSON.stringify({language:'ko',zoom:100,term_help:true,motion:true,term_help_delay:1500}));
  return {...h,settings:h.context.EfantasAppSettings,stored,updates,calls,
    change(language){h.context.document.dispatchEvent({type:'change',target:{id:'app-language',value:language,matches:()=>false}});},
    receive:value=>receive(JSON.stringify(value))};
}

test('language selection is the first settings card and retains its stable IDs and accessible hint',async()=>{
  const h=await settingsHost(),html=h.settings.render();
  assert.equal((html.match(/<select id="app-language"/g)||[]).length,1);
  assert.match(html,/data-key="app-language" aria-labelledby="app-language-heading"/);
  assert.match(html,new RegExp(koFixtures.language_selection_is_the_first_settings_card.pattern));
  assert.match(html,/for="app-language"/);
  assert.match(html,/aria-describedby="app-language-note"/);
  assert.ok(html.indexOf('data-key="app-language"')<html.indexOf('data-key="synthetic-llm-setup"'));
  assert.match(html,new RegExp(koFixtures.language_selection_is_the_first_settings_card.pattern_2));
  assert.match(html,/<option value="en" >English<\/option>/);
});

test('translation and server diagnostics stay available in a default-folded preserved details section',async()=>{
  const h=await settingsHost();h.api.setLanguage('en');h.api.setServerLanguages(['ko']);h.api.noteResponse({'Content-Language':'ko'});
  const html=h.settings.render(),match=html.match(/<details data-key="app-language-details"[^>]*>[\s\S]*?<\/details>/);
  assert.ok(match);
  assert.doesNotMatch(match[0].split('>')[0],/\sopen(?:\s|$|=)/);
  assert.match(match[0],/data-preserve-open/);
  assert.ok(match[0].includes('may still contain Korean'));
  assert.ok(match[0].includes('AI-assisted draft'));
  assert.ok(match[0].includes('Latest server response language: ko'));
  assert.ok(match[0].includes('The server has not declared support'));
});

test('the inline language change stores only language and preserves the original task and consent',async()=>{
  const h=await settingsHost(),before=JSON.stringify(h.context.userTask);
  h.change('en');
  assert.equal(h.api.language(),'en');
  assert.equal(h.settings.snapshot().language,'en');
  assert.deepEqual([...h.stored.entries()],[['language','en']]);
  assert.equal(JSON.stringify(h.context.userTask),before);
  h.change('ja');
  assert.equal(h.settings.snapshot().language,'en');
  assert.deepEqual([...h.stored.entries()],[['language','en']]);
  assert.deepEqual(h.requests,[]);
});

test('native settings use the existing language update contract without issuing work commands',async()=>{
  const h=await settingsHost({native:true}),before=JSON.stringify(h.context.userTask);
  h.change('en');
  assert.deepEqual(h.updates,[{language:'en'}]);
  assert.deepEqual(h.calls,['settings.refresh']);
  assert.equal(h.settings.snapshot().pending,true);
  h.receive({language:'en',zoom:100,term_help:true,motion:true,term_help_delay:1500});
  assert.equal(h.settings.snapshot().pending,false);
  assert.equal(h.api.language(),'en');
  assert.equal(JSON.stringify(h.context.userTask),before);
  assert.deepEqual(h.requests,[]);
});
