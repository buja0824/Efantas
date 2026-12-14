'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const previous=require('./fixtures/ko/legacy_sources.test.json');
const root=path.resolve(__dirname,'../../deploy/ops_web/static');
function catalog(){
 const context=vm.createContext({});
 for(const name of ['en','ko'])vm.runInContext(fs.readFileSync(path.join(root,'desktop/locales/'+name+'.js'),'utf8'),context);
 return context;
}
test('every retained Korean operations literal equals its original source value',()=>{
 const data=catalog();assert.equal(Object.keys(previous).length,275);
 for(const [key,text] of Object.entries(previous)){
  assert.equal(data.EfantasLocale_ko.messages[key],text,key);
  assert.equal(typeof data.EfantasLocale_en.messages[key],'string',key);
  assert.ok(data.EfantasLocale_en.messages[key].trim(),key);
 }
});
test('each retained operations page loads locale data before its behavior and keeps all localization keys available',()=>{
 const data=catalog();
 for(const [page,script] of [['home','home'],['index','app'],['device','device'],['logs','logs'],['monitor','monitor'],['offline','offline'],['review','review']]){
  const html=fs.readFileSync(path.join(root,page+'.html'),'utf8');
  const order=['desktop/locales/en.js','desktop/locales/ko.js','desktop/locales/catalog.js','desktop/locale.js','legacy-locale.js',script+'.js'];
  let last=-1;for(const name of order){const at=html.indexOf('/static/'+name);assert.ok(at>last,page+': '+name);last=at;}
  for(const key of html.matchAll(/(?:ops-i18n:|data-ops-i18n(?:-[a-z-]+)?=")([a-z0-9_.]+)/g)){
   assert.ok(Object.hasOwn(data.EfantasLocale_en.messages,key[1]),page+': '+key[1]);
   assert.ok(Object.hasOwn(data.EfantasLocale_ko.messages,key[1]),page+': '+key[1]);
  }
  assert.ok(html.includes('id="ops-language"'),page);
 }
});
