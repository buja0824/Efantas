'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const fixture=require('./fixtures/ko/native_legacy.json');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const stable=['idle','waiting','ready','running','starting','stopped','paused','failed','cancelled','cancelling','succeeded','unknown'];
const legacy=['none','running','stopped'].map(name=>fixture['assistant.task_status.'+name]);
function harness(language){
  const root=vm.createContext({Intl,Date,console});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','assistant.js']){
    root.module={exports:{}};
    vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),root,{filename:file});
  }
  if(language)root.EfantasLocale.setLanguage(language);else delete root.EfantasLocale;
  return {root,assistant:root.module.exports};
}
function app(status){
  const snapshot={connected:true,task:{status,request:'Private user request /private/secret'},
    events:[{id:'fixture-event',title:'Private title',ocr:'Private OCR',path:'/private/secret'}]};
  return {mode:'api',provider:{snapshot:()=>snapshot},domains:{snapshot:()=>({selected:{id:'fixture-domain',secret:'Private domain'}})}};
}

test('assistant context preserves all existing stable and three exact historical statuses across KO/EN/no locale',()=>{
  for(const language of ['ko','en',undefined]){
    const h=harness(language);
    for(const status of [...stable,...legacy]){
      const input=app(status),before=JSON.stringify(input.provider.snapshot());
      const value=h.assistant.context(input,'#search');
      assert.equal(value.task_status,status);
      assert.deepEqual(JSON.parse(JSON.stringify(value)),{page:'search',mode:'api',connected:true,
        task_status:status,domain:'fixture-domain',result_count:1});
      assert.equal(JSON.stringify(input.provider.snapshot()),before);
    }
  }
});

test('assistant context cannot share arbitrary user statuses or admit translated display labels',()=>{
  for(const language of ['ko','en',undefined]){
    const h=harness(language);
    for(const status of [undefined,null,false,0,[],{},'', ' ', 'Searching','Stopped','No task',
        legacy[1]+' extra',' '+legacy[2],'/private/secret','<script>user content</script>']){
      const input=app(status),before=JSON.stringify(input.provider.snapshot());
      const value=h.assistant.context(input,'#search');
      assert.equal(value.task_status,'unknown');
      assert.doesNotMatch(JSON.stringify(value),/Private|private|script|secret/);
      assert.equal(JSON.stringify(input.provider.snapshot()),before);
    }
  }
});

test('missing empty malformed legacy maps never widen the assistant context whitelist',()=>{
  const h=harness('en'),original=h.root.EfantasLegacyKorean;
  for(const map of [undefined,null,{},[],false]){
    h.root.EfantasLegacyKorean=map;
    for(const status of legacy)assert.equal(h.assistant.context(app(status),'#search').task_status,'unknown');
    for(const status of stable)assert.equal(h.assistant.context(app(status),'#search').task_status,status);
  }
  for(const label of [undefined,null,'',' ',false,0,[],{}]){
    h.root.EfantasLegacyKorean={...original,'assistant.task_status.running':label};
    assert.equal(h.assistant.context(app(legacy[1]),'#search').task_status,'unknown');
    assert.equal(h.assistant.context(app('running'),'#search').task_status,'running');
    assert.equal(h.assistant.context(app(' '),'#search').task_status,'unknown');
  }
});

test('assistant context only recognizes exact legacy values from the fixed source keys',()=>{
  const h=harness('en');
  h.root.EfantasLocale.t=()=>legacy[1];
  h.root.EfantasLegacyKorean={'unrelated.status':legacy[1]};
  assert.equal(h.assistant.context(app(legacy[1]),'#search').task_status,'unknown');
  assert.equal(h.assistant.context(app('running'),'#search').task_status,'running');
});

test('the analysis consent preview carries the events note the app sends, not a second wording of it',()=>{
  const source=fs.readFileSync(path.resolve(__dirname,'../../deploy/desktop_preview/assistant_protocol.py'),'utf8');
  const key=(source.match(/result\['analysis'\]\s*=\s*\{[^}]*'limitation':\s*_locale\.legacy_text\('([^']+)'\)/)||[])[1];
  assert.ok(key,'the native analysis summary names its note key');
  for(const language of ['ko','en',undefined]){
    const h=harness(language),sent=h.root.EfantasLegacyKorean[key];
    assert.equal(typeof sent,'string');assert.ok(sent.length>0);
    const value=h.assistant.context(app('running'),'#search','analysis');
    assert.equal(value.analysis.limitation,sent,String(language));
  }
});
