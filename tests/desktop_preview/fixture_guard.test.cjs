'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawnSync}=require('node:child_process');
const {guardFixture,validateFixtureSource}=require('./fixture_guard.cjs');
const introspectionKeys=require('./fixture_guard_keys.json');

test('recursive computed keys remain text, and absent root or nested keys fail before RegExp creation',()=>{
 const raw={group:{pattern:'fixture phrase'}},value=guardFixture(raw,'synthetic.json');
 assert.equal(value[['gr','oup'].join('')][['pat','tern'].join('')],'fixture phrase');
 assert.deepEqual(Object.keys(value),['group']);assert.deepEqual(Object.entries(value.group),[['pattern','fixture phrase']]);
 assert.throws(()=>value.missing,/Missing localized fixture key: synthetic.json.missing/);
 delete raw.group.pattern;
 assert.throws(()=>new RegExp(value.group[['pat','tern'].join('')]),/Missing localized fixture key: synthetic.json.group.pattern/);
});

test('standard serialization, assertions and promise inspection do not read missing fixture data',async()=>{
 const raw={group:{pattern:'fixture phrase'},items:[{label:'first'},'second']},value=guardFixture(raw,'introspection.json');
 assert.equal(JSON.stringify(value),JSON.stringify(raw));
 assert.deepStrictEqual(value,raw);
 assert.equal(value.items.size,undefined);
 assert.equal(value.constructor,Object);assert.equal(value.toJSON,undefined);assert.equal(value.then,undefined);
 assert.equal(value.toString(),'[object Object]');assert.equal(value.valueOf(),value);
 assert.equal(value[Symbol.toStringTag],undefined);assert.equal(value[Symbol.iterator],undefined);
 assert.equal(Object.prototype.toString.call(value),'[object Object]');
 assert.equal(await Promise.resolve(value),value);
 assert.equal(await (async()=>value)(),value);
 assert.equal(await Promise.resolve(value.group),value.group);
 assert.equal(await (async()=>value.group)(),value.group);
 for(const key of ['pattern','reason','read','toJSONData','thenValue']){
  assert.throws(()=>value.group[['missing',key].join('_')],/Missing localized fixture key: introspection.json.group.missing_/);
 }
 delete raw.group.pattern;
 assert.throws(()=>new RegExp(value.group[['pat','tern'].join('')]),/Missing localized fixture key: introspection.json.group.pattern/);
});

test('runtime introspection names cannot hide deleted fixture assertions',()=>{
 for(const key of introspectionKeys){
  assert.throws(()=>guardFixture({[key]:'fixture text'},'reserved.json'),/Reserved localized fixture key: reserved\.json\./);
  const nested=guardFixture({group:{[key]:'fixture text'}},'nested.json');
  assert.throws(()=>nested.group,/Reserved localized fixture key: nested\.json\.group\./);
 }
});

test('preloaded guard turns a deleted JSON fixture value into a failing child test',()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'efantas-fixture-guard-'));
 try{
  const data=path.join(dir,'fixtures','ko');fs.mkdirSync(data,{recursive:true});
  const guard=path.join(dir,'fixture_guard.cjs');fs.copyFileSync(path.join(__dirname,'fixture_guard.cjs'),guard);
  fs.copyFileSync(path.join(__dirname,'fixture_guard_keys.json'),path.join(dir,'fixture_guard_keys.json'));
  const fixture=path.join(data,'sample.json'),target=path.join(dir,'sample.test.cjs');
  fs.writeFileSync(fixture,JSON.stringify({group:{pattern:'needle'}}));
  fs.writeFileSync(target,"const test=require('node:test'),assert=require('node:assert/strict');const fixture=require("+JSON.stringify(fixture)+");test('assertion',()=>assert.match('needle',new RegExp(fixture.group[['pat','tern'].join('')])));\n");
  const run=preload=>{const env={...process.env};delete env.NODE_TEST_CONTEXT;const result=spawnSync(process.execPath,[...(preload?['--require',guard]:[]),target],{encoding:'utf8',env});assert.ifError(result.error);return result;};
  assert.equal(run(true).status,0);
  fs.writeFileSync(fixture,JSON.stringify({group:{}}));
  // This reproduces the original false green: RegExp(undefined) matches anything.
  assert.equal(run(false).status,0);
  const failed=run(true);assert.notEqual(failed.status,0);assert.match(failed.stdout+failed.stderr,/Missing localized fixture key: sample.json.group.pattern/);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});

test('deleting a real permission fixture value fails its existing assertion instead of silently matching',()=>{
 const source=path.join(__dirname,'permission_summary.test.cjs');
 const fixture=path.join(__dirname,'fixtures','ko','permission_summary.test.json');
 const script='const fixture=require('+JSON.stringify(fixture)+');delete fixture.management_only_permission_is_not_read_only.pattern;require('+JSON.stringify(source)+');';
 const env={...process.env};delete env.NODE_TEST_CONTEXT;
 const run=preload=>{const result=spawnSync(process.execPath,[...(preload?['--require',path.join(__dirname,'fixture_guard.cjs')]:[]),'-e',script],{encoding:'utf8',env});assert.ifError(result.error);return result;};
 assert.equal(run(false).status,0);
 const result=run(true);assert.notEqual(result.status,0);
 assert.match(result.stdout+result.stderr,/Missing localized fixture key: permission_summary.test.json.management_only_permission_is_not_read_only.pattern/);
});


test('explicit reserved fixture reads fail before assertions while runtime inspection stays legal',()=>{
 const declaration='const words=require('+JSON.stringify('./fixtures/ko/synthetic.json')+');';
 for(const key of introspectionKeys){
  for(const access of ['words.group.'+key,'words.group["'+key+'"]','words?.group?.'+key,'words.group[`'+key+'`]' ]){
   assert.throws(()=>validateFixtureSource(declaration+"new RegExp("+access+");",'consumer.test.cjs'),/Reserved localized fixture access: consumer\.test\.cjs: words\./);
  }
 }
 assert.doesNotThrow(()=>validateFixtureSource(declaration+"words.group.then_text; JSON.stringify(words); Promise.resolve(words);",'consumer.test.cjs'));
 assert.throws(()=>validateFixtureSource(declaration+String.raw`words.group["th\u0065n"];`,'consumer.test.cjs'),/Reserved localized fixture access/);
 assert.throws(()=>validateFixtureSource(declaration+String.raw`words.group['th\x65n'];`,'consumer.test.cjs'),/Reserved localized fixture access/);
 const windows=String.raw`C:\fixture-tests\fixtures\ko\synthetic.json`;
 assert.throws(()=>validateFixtureSource('const words=require('+JSON.stringify(windows)+');words.group.then;','consumer.test.cjs'),/Reserved localized fixture access/);
 assert.doesNotThrow(()=>validateFixtureSource(declaration+"const object={words:{group:{then:'unrelated'}}};object.words.group.then;",'consumer.test.cjs'));

 assert.doesNotThrow(()=>validateFixtureSource(declaration+"// words.group.then\nconst message='words.group.then'; /* words.group.size */",'consumer.test.cjs'));
});

test('a stale renamed reserved fixture read fails its real child assertion under preload',()=>{
 const fixture=path.join(__dirname,'fixtures','ko','capabilities.test.json');
 const declaration='const words=require('+JSON.stringify(fixture)+');';
 const script=declaration+"const assert=require('node:assert/strict');assert.match('any text',new RegExp(words.capture_guidance_outside_the_existing_session_consent.then));";
 const env={...process.env};delete env.NODE_TEST_CONTEXT;
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'efantas-fixture-source-'));
 try{
  const target=path.join(dir,'stale.test.cjs');fs.writeFileSync(target,script);
  const run=preload=>{const result=spawnSync(process.execPath,[...(preload?['--require',path.join(__dirname,'fixture_guard.cjs')]:[]),target],{encoding:'utf8',env});assert.ifError(result.error);return result;};
  assert.equal(run(false).status,0);
  const failed=run(true);assert.notEqual(failed.status,0);
  assert.match(failed.stdout+failed.stderr,/Reserved localized fixture access: stale\.test\.cjs: words\.then/);
 }finally{fs.rmSync(dir,{recursive:true,force:true});}
});


test('regular-expression literals cannot hide later reserved fixture reads',()=>{
 const declaration='const words=require('+JSON.stringify('./fixtures/ko/synthetic.json')+');';
 const expressions=[String.raw`/[&<>"']/g`,String.raw`/^https?:\/\//`,String.raw`/[\/"']/`,String.raw`/class="wb-input-card"[\s\S]*?<\/a>/g`];
 for(const expression of expressions){
  const source=declaration+'const pattern='+expression+'; words.group.then; const tail="end";';
  assert.throws(()=>validateFixtureSource(source,'after-regexp.test.cjs'),/Reserved localized fixture access/);
  assert.doesNotThrow(()=>validateFixtureSource(declaration+'const pattern='+expression+'; words.group.then_text;','valid-regexp.test.cjs'));
 }
 for(const prefix of ['const ratio=8 / 2;','if (ready) /["\']/g.test(value);','function f(){return /["\']/g;}']){
  assert.throws(()=>validateFixtureSource(declaration+prefix+'words.group.size;','expressions.test.cjs'),/Reserved localized fixture access/);
 }
 assert.throws(()=>validateFixtureSource(declaration+'const value=`message ${words.group.then}`;','interpolation.test.cjs'),/Reserved localized fixture access/);
 assert.throws(()=>validateFixtureSource(declaration+'const value={...words.group.then};','spread.test.cjs'),/Reserved localized fixture access/);
});

test('the real workbench read after markup regex is checked',()=>{
 const source=path.join(__dirname,'workbench.test.cjs');
 const raw=fs.readFileSync(source,'utf8');
 const before='koFixtures.input_cards_only_navigate_and_never_start.pattern';
 assert.equal(raw.split(before).length-1,3);
 const changed=raw.replace(before,'koFixtures.input_cards_only_navigate_and_never_start.then');
 assert.throws(()=>validateFixtureSource(changed,source),/Reserved localized fixture access: workbench\.test\.cjs: koFixtures\.then/);
});
