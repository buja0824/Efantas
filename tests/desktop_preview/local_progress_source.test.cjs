'use strict';
// Korean sentences older clients sent; the catalog must keep recognising them byte for byte.
const legacySources=require('./fixtures/ko/native_assistant_copy_test.json').legacy_progress_sources;
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const context=vm.createContext({Intl,console,document:{documentElement:{lang:'ko'},querySelectorAll:()=>[],getElementById:()=>null,dispatchEvent(){}},Event:class{},MutationObserver:class{observe(){}disconnect(){}},fetch(){throw Error('No external requests');}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','local-llm.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  return {api:context.EfantasLocalLLM,locale:context.EfantasLocale,rows:context.EfantasLocaleCatalog.messages};
}
function packet(code,raw,values={},language='en'){
 const view={key:'local_models.progress.'+code,source:raw,values};
 if(language!=='legacy')view.source_language=language;
 return {message:raw,message_presentation:view};
}
test('all English and legacy Korean progress sources follow the selected language',()=>{
 const h=harness(),prefix='native.local_llm.progress_source.';
 const keys=Object.keys(h.rows).filter(k=>k.startsWith(prefix));assert.equal(keys.length,20);
 assert.deepEqual(Object.fromEntries(keys.map(k=>[k.slice(prefix.length),h.rows[k].ko])),legacySources);
 for(const key of keys){const code=key.slice(prefix.length),values=code==='removed'?{freed_mb:1.25}:{};
  for(const source of ['en','ko','legacy']){
   const raw=(source==='en'?h.rows[key].en:legacySources[code]).replace('{freed_mb}','1.25'),p=packet(code,raw,values,source),before=JSON.stringify(p);
   for(const language of ['ko','en']){h.locale.setLanguage(language);assert.equal(h.api.progressMessage(p),h.locale.t('local_models.progress.'+code,values));}
   assert.equal(JSON.stringify(p),before);
  }
 }
});
test('English source requires its language tag and exact values and source',()=>{
 const h=harness();h.locale.setLanguage('ko');const raw=h.rows['native.local_llm.progress_source.installing'].en,p=packet('installing',raw);
 assert.notEqual(h.api.progressMessage(p),raw);
 for(const language of [null,'','ja','EN',1,[],{},'legacy']){const bad=packet('installing',raw,{},language);assert.equal(h.api.progressMessage(bad),raw);}
 for(const change of [{source:'different'},{key:'local_models.progress.future'},{values:{unexpected:1}}]){const bad={...p,message_presentation:{...p.message_presentation,...change}};assert.equal(h.api.progressMessage(bad),raw);}
});
test('numeric removal source supports Python float forms without permitting extra content',()=>{
 const h=harness();h.locale.setLanguage('ko');const template=h.rows['native.local_llm.progress_source.removed'].en;
 for(const [number,spelling] of [[0,'0'],[0,'0.0'],[1.25,'1.25'],[1e-7,'1e-07']]){
  const raw=template.replace('{freed_mb}',spelling),p=packet('removed',raw,{freed_mb:number});assert.notEqual(h.api.progressMessage(p),raw);
  const wrong=packet('removed',raw,{freed_mb:number+1});assert.equal(h.api.progressMessage(wrong),raw);
  for(const changed of [raw+' extra','prefix '+raw,raw.replace(spelling,'<'+spelling+'>')])assert.equal(h.api.progressMessage(packet('removed',changed,{freed_mb:number})),changed);
 }
});
