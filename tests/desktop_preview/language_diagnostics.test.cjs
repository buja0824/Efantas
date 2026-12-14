
const koFixtures = require('./fixtures/ko/language_diagnostics.test.json');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const platformSource=fs.readFileSync('deploy/ops_web/static/desktop/platform.js','utf8');
const localeSource=fs.readFileSync('deploy/ops_web/static/desktop/locale.js','utf8');
const catalogSource=['en.js','ko.js','catalog.js'].map(file=>fs.readFileSync('deploy/ops_web/static/desktop/locales/'+file,'utf8')).join('\n');
const snapshot=(revision,response='en',languages=['ko','en'])=>({version:1,revision,
  response_language:response,server_languages:languages});

function host(initial=null,{delayed=false}={}) {
  const events=[],calls=[],writes=[];
  let signal,read;
  const photo={languageDiagnosticsChanged:{connect(fn){signal=fn;}},
    getLanguageDiagnostics(fn){calls.push('getLanguageDiagnostics');read=fn;if(initial&&!delayed) fn(JSON.stringify(initial));}};
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],dispatchEvent:event=>events.push(event.type)};
  const sandbox={Intl,Promise,Map,Set,JSON,Number,Event:class{constructor(type){this.type=type;}},
    document,MutationObserver:class{observe(){}disconnect(){}},
    localStorage:{getItem:()=>null,setItem:(...args)=>writes.push(args)},
    qt:{webChannelTransport:{}},QWebChannel:function(_transport,callback){callback({objects:{photoTasks:photo,readApi:{}}});},
    fetch:()=>{throw new Error('Diagnostics must not start HTTP requests');},
    taskState:{draft:koFixtures.shared.draft,approval:{quote_id:'fixture',accepted:true}}};
  vm.createContext(sandbox);
  vm.runInContext(platformSource,sandbox);
  vm.runInContext(catalogSource,sandbox);
  vm.runInContext(localeSource,sandbox);
  return {sandbox,locale:sandbox.EfantasLocale,events,calls,writes,
    emit:value=>signal(typeof value==='string'?value:JSON.stringify(value)),
    read:value=>read(JSON.stringify(value)),
    diagnostics:()=>JSON.parse(JSON.stringify(sandbox.EfantasLocale.diagnostics()))};
}

test('native state emitted before locale initialization is replayed without requests',()=>{
  const fixture=host(snapshot(3));
  assert.equal(fixture.diagnostics().response_language,'en');
  assert.equal(fixture.diagnostics().server_support,true);
  assert.deepEqual(fixture.calls,['getLanguageDiagnostics']);
  assert.deepEqual(fixture.events,['server-language-changed']);
  assert.deepEqual(fixture.writes,[]);
});

test('signal attached before initial snapshot prevents an older callback overwriting current data',()=>{
  const fixture=host(null,{delayed:true});
  assert.equal(fixture.diagnostics().response_language,null);
  fixture.emit(snapshot(5,'en',['en']));
  fixture.read(snapshot(2,'ko',['ko']));
  assert.equal(fixture.diagnostics().response_language,'en');
  assert.equal(fixture.diagnostics().server_support,false);
  fixture.emit(snapshot(5,'ko',['ko']));
  assert.equal(fixture.diagnostics().response_language,'en');
  assert.deepEqual(fixture.calls,['getLanguageDiagnostics']);
});

test('new offline or replaced-server snapshots clear both diagnoses and stale replies stay retired',()=>{
  const fixture=host(snapshot(1));
  fixture.emit(snapshot(2,null,null));
  assert.equal(fixture.diagnostics().response_language,null);
  assert.equal(fixture.diagnostics().server_support,null);
  fixture.emit(snapshot(1,'ko',['ko']));
  assert.equal(fixture.diagnostics().response_language,null);
  fixture.emit(snapshot(3,'ko',['ko']));
  fixture.locale.setLanguage('en');
  assert.equal(fixture.diagnostics().server_support,false);
  assert.deepEqual(fixture.calls,['getLanguageDiagnostics']);
});

test('diagnostics preserve drafts, selected app language, consent, and preferences',()=>{
  const fixture=host(snapshot(1,'ko',['ko']));
  const before=JSON.stringify(fixture.sandbox.taskState);
  fixture.locale.setLanguage('en');
  fixture.emit(snapshot(2,'ko',['ko','en']));
  assert.equal(fixture.locale.language(),'en');
  assert.equal(fixture.diagnostics().response_language,'ko');
  assert.equal(fixture.diagnostics().server_support,true);
  assert.equal(JSON.stringify(fixture.sandbox.taskState),before);
  assert.deepEqual(fixture.writes,[]);
  assert.deepEqual(fixture.calls,['getLanguageDiagnostics']);
});

test('only bounded language tags survive the native bridge',()=>{
  const fixture=host();
  const malformed=[null,{},[],{...snapshot(1),version:2},{...snapshot(1),revision:-1},
    {...snapshot(1),revision:0.5},{...snapshot(1),revision:Number.MAX_SAFE_INTEGER+1},
    snapshot(1,'http://private.invalid:1234'),snapshot(1,'<script>en</script>'),
    snapshot(1,'arbitrary-response-secret'),snapshot(1,'en\n'),snapshot(1,'en',['ko','ko']),
    snapshot(1,'en',[{language:'ko'}]),snapshot(1,'en',[]),snapshot(1,'en',Array(33).fill('ko'))];
  for (const value of malformed) fixture.emit(value);
  fixture.emit('not json');
  fixture.emit('x'.repeat(4097));
  assert.equal(fixture.diagnostics().response_language,null);
  assert.equal(fixture.diagnostics().server_support,null);
  fixture.emit({...snapshot(2,'zh-Hans',['ko','zh-Hans']),headers:{Authorization:'synthetic-private-value'},
    origin:'http://private.invalid:1234'});
  assert.equal(fixture.diagnostics().response_language,'zh-Hans');
  assert.equal(fixture.diagnostics().server_support,true);
  assert.doesNotMatch(JSON.stringify(fixture.diagnostics()),/private.invalid|Authorization|synthetic-private/);
});

test('locale accepts actual advertised language rows and rejects arbitrary headers',()=>{
  const fixture=host();
  fixture.locale.setLanguage('en');
  fixture.locale.setServerLanguages([{language:'ko'},{language:'en'}]);
  fixture.locale.noteResponse({'Content-Language':'en, ko'});
  assert.equal(fixture.diagnostics().server_support,true);
  assert.equal(fixture.diagnostics().response_language,'en');
  fixture.locale.noteResponse({'Content-Language':'http://private.invalid'});
  fixture.locale.setServerLanguages([{language:'ko'},{language:'http://private.invalid'}]);
  assert.equal(fixture.diagnostics().response_language,null);
  assert.equal(fixture.diagnostics().server_support,null);
  assert.equal(fixture.locale.language(),'en');
});

test('one accepted snapshot announces one settings refresh and identical state does not repeat it',()=>{
  const fixture=host();
  fixture.emit(snapshot(1));
  assert.deepEqual(fixture.events,['server-language-changed']);
  fixture.emit(snapshot(2));
  assert.deepEqual(fixture.events,['server-language-changed']);
  fixture.emit(snapshot(3,null,null));
  assert.deepEqual(fixture.events,['server-language-changed','server-language-changed']);
  assert.equal(fixture.locale.setServerDiagnostics(snapshot(4,'<script>')),false);
  assert.equal(fixture.diagnostics().response_language,null);
});
