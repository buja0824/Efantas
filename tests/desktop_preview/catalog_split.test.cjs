/* Offline split-catalog loading, failure boundaries and presentation equivalence. */
'use strict';
const koFixtures = require('./fixtures/ko/catalog_split.test.json');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const read=name=>fs.readFileSync(path.join(desktop,name),'utf8');
const loader=read('locales/catalog.js');
const plain=value=>JSON.parse(JSON.stringify(value));
const data=(language,messages)=>({version:1,language,
  metadata:{label:language,locale:language==='en'?'en-US':'ko-KR',coverage:'core-workflows',reviewed:false},messages});

function host(values={en:data('en',{hello:'Hello {name} {remaining}',onlyEn:'English fallback'}),ko:data('ko',{hello:koFixtures.shared.hello})}) {
  const io=[],root=vm.createContext({Intl,
    fetch(){io.push('fetch');throw Error('Network access is forbidden');},
    XMLHttpRequest:function(){io.push('xhr');throw Error('XHR is forbidden');},
    eval(){io.push('eval');throw Error('Text evaluation is forbidden');}});
  // JSON.parse preserves reserved own keys in malformed test data; it is not an
  // application fallback or an alternative production loading mechanism.
  for(const [code,value] of Object.entries(values))vm.runInContext('globalThis.EfantasLocale_'+code+' = JSON.parse('+JSON.stringify(JSON.stringify(value))+');',root);
  return {root,io,load:()=>vm.runInContext(loader,root)};
}

test('HTML loads English and Korean data locally in order before the assembler and presentation code',()=>{
  const html=read('index.html');
  const names=['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'];
  const positions=names.map(file=>html.indexOf('<script defer src="'+file+'"></script>'));
  assert.ok(positions.every((at,i)=>at>=0&&(!i||at>positions[i-1])));
  assert.equal((html.match(/src="locales\/en.js"/g)||[]).length,1);
  assert.equal((html.match(/src="locales\/ko.js"/g)||[]).length,1);
});

test('real file bootstrap exposes unchanged KO/EN messages and metadata without IO',()=>{
  const h=host({});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js'])vm.runInContext(read(name),h.root,{filename:name});
  const catalog=h.root.EfantasLocaleCatalog;
  assert.equal(catalog.version,1);assert.equal(catalog.sourceLanguage,'en');
  assert.deepEqual(Object.keys(catalog.languages),['ko','en']);
  assert.deepEqual(plain(catalog.languages.ko),plain(h.root.EfantasLocale_ko.metadata));
  assert.deepEqual(plain(catalog.languages.en),plain(h.root.EfantasLocale_en.metadata));
  assert.deepEqual(Object.keys(catalog.messages),Object.keys(h.root.EfantasLocale_en.messages));
  assert.ok(Object.keys(catalog.messages).length>1000);
  for(const [key,row] of Object.entries(catalog.messages)) {
    assert.equal(row.en,h.root.EfantasLocale_en.messages[key],key);
    assert.equal(row.ko,h.root.EfantasLocale_ko.messages[key],key);
  }
  assert.deepEqual(h.io,[]);
});

test('missing Korean translation uses English while default language, parameters and unknown-key fallback stay intact',()=>{
  const h=host();h.load();vm.runInContext(read('locale.js'),h.root);
  const api=h.root.EfantasLocale;
  assert.equal(api.language(),'ko');assert.equal(api.t('onlyEn'),'English fallback');
  assert.equal(api.t('hello',{name:'<raw>'}),koFixtures.missing_korean_translation_uses_english_while_default.expected);
  assert.equal(api.setLanguage('en'),true);assert.equal(api.t('hello',{name:'<raw>'}),'Hello <raw> {remaining}');
  assert.equal(api.t('unknown',{},'opaque user text'),'opaque user text');
  assert.equal(api.setLanguage('ja'),false);assert.equal(api.language(),'en');
  assert.deepEqual(h.io,[]);
});

for(const missing of ['en','ko'])test('missing required '+missing+' file cannot publish a partial catalog',()=>{
  const values={en:data('en',{one:'One'}),ko:data('ko',{one:koFixtures.shared.one})};delete values[missing];
  const h=host(values);vm.runInContext('globalThis.EfantasLocaleCatalog={existing:true};',h.root);
  const before=h.root.EfantasLocaleCatalog;
  assert.throws(h.load,/Invalid or missing app locale data/);
  assert.equal(h.root.EfantasLocaleCatalog,before);assert.deepEqual(h.io,[]);
});

const malformed=[
  ['wrong language',v=>v.language='ja'],['boolean version',v=>v.version=true],
  ['future version',v=>v.version=2],['array messages',v=>v.messages=[]],
  ['invalid value',v=>v.messages.one=42],['empty value',v=>v.messages.one='  '],
  ['empty key',v=>v.messages[' ']='Not allowed'],['extra top-level data',v=>v.future=true],
  ['padded key',v=>v.messages[' padded ']='Not allowed'],
  ['metadata array',v=>v.metadata=[]],['missing metadata locale',v=>delete v.metadata.locale],
  ['invalid metadata reviewed',v=>v.metadata.reviewed='false'],
  ['extra metadata',v=>v.metadata.future=true],['invalid attribution',v=>v.metadata.attribution=5],
  ['reserved constructor',v=>v.messages.constructor='Not allowed'],
  ['reserved prototype',v=>v.messages.prototype='Not allowed'],
  ['reserved own __proto__',v=>Object.defineProperty(v.messages,'__proto__',{value:'Not allowed',enumerable:true})],
];
for(const [name,change] of malformed)test('malformed data fails before publication: '+name,()=>{
  const en=data('en',{one:'One'});change(en);const h=host({en,ko:data('ko',{})});
  assert.throws(h.load,/Invalid/);assert.equal(h.root.EfantasLocaleCatalog,undefined);
});

test('English source cannot be empty and a translation cannot introduce a new key',()=>{
  assert.throws(host({en:data('en',{}),ko:data('ko',{})}).load,/English app locale source is empty/);
  assert.throws(host({en:data('en',{one:'One'}),ko:data('ko',{extra:koFixtures.english_source_cannot_be_empty_and_a.extra})}).load,/absent from English source/);
});

test('existing space-containing identifiers remain valid and assembled rows do not mutate their source files',()=>{
  const h=host({en:data('en',{'value.fire truck':'fire truck'}),ko:data('ko',{'value.fire truck':koFixtures.existing_space_containing_identifiers_remain_valid_and.value_fire_truck})});h.load();
  h.root.EfantasLocaleCatalog.messages['value.fire truck'].en='Edited presentation';
  h.root.EfantasLocaleCatalog.languages.en.label='Edited label';
  assert.equal(h.root.EfantasLocale_en.messages['value.fire truck'],'fire truck');
  assert.equal(h.root.EfantasLocale_en.metadata.label,'en');
});

test('ECMAScript whitespace is rejected consistently in empty text and padded identifiers',()=>{
  const spaces='\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff';
  for(const space of spaces) {
    for(const messages of [{one:space},{[space+'one']:'One'},{['one'+space]:'One'}]) {
      const h=host({en:data('en',messages),ko:data('ko',{})});
      assert.throws(h.load,/Invalid app locale message/);
      assert.equal(h.root.EfantasLocaleCatalog,undefined);
    }
    for(const field of ['label','locale','coverage']) {
      const en=data('en',{one:'One'});en.metadata[field]=space;
      assert.throws(host({en,ko:data('ko',{})}).load,/Invalid app locale metadata/);
    }
  }
});

test('characters outside ECMAScript whitespace are preserved rather than stripped by native rules',()=>{
  for(const character of '\u001c\u001d\u001e\u001f\u0085') {
    const en=data('en',{[character]:character});en.metadata.label=character;
    const h=host({en,ko:data('ko',{})});h.load();
    assert.equal(h.root.EfantasLocaleCatalog.messages[character].en,character);
    assert.equal(h.root.EfantasLocaleCatalog.languages.en.label,character);
  }
});

test('CommonJS entrypoint loads only fixed local language files and exports the same interface',()=>{
  const catalog=require(path.join(desktop,'locales/catalog.js'));
  assert.equal(catalog,globalThis.EfantasLocaleCatalog);
  assert.deepEqual([catalog.sourceLanguage,Object.keys(catalog.languages),catalog.messages['shell.workspace']],
    ['en',['ko','en'],{ko:koFixtures.common_js_entrypoint_loads_only_fixed_local.ko,en:'Workspace'}]);
});
