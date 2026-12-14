/* Theme storage is presentation data: restore cannot coerce or execute values. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const file=path.resolve(__dirname,'../../deploy/ops_web/static/desktop/workbench-theme.js');
const source=fs.readFileSync(file,'utf8');
const {normalize,key}=require(file);

function controller({saved,delayed=false,failStorage=false}={}){
  const writes=[],events=[];
  let resolve;
  const ready=delayed?new Promise(done=>{resolve=done;}):Promise.resolve();
  const document={body:{dataset:{}},dispatchEvent:event=>events.push(event)};
  const context=vm.createContext({
    document,
    CustomEvent:class{constructor(type,options){this.type=type;this.detail=options.detail;}},
    EfantasPlatform:{ready,preferences:{
      get(name,fallback){if(failStorage)throw Error('synthetic storage unavailable');assert.equal(name,key);return saved===undefined?fallback:saved;},
      set(name,value){if(failStorage)throw Error('synthetic storage unavailable');writes.push({name,value});}
    }}
  });
  vm.runInContext(source,context,{filename:file});
  return {api:context.EfantasWorkbenchTheme,document,writes,events,release:()=>resolve?.()};
}

test('only the two supported strings can be restored from theme storage',()=>{
  assert.equal(normalize('light'),'light');assert.equal(normalize('dark'),'dark');
  for(const value of [undefined,null,false,true,0,1,'Dark',' LIGHT ','sepia','__proto__','constructor',[],{},['dark']])
    assert.equal(normalize(value),'light');
  assert.equal(key,'workbench-theme-v1');
});

test('normalization does not invoke a stored object or coerce it to a string',()=>{
  const hostile={toString(){throw Error('must not execute stored code');},valueOf(){throw Error('must not coerce stored values');}};
  assert.equal(normalize(hostile),'light');
});

test('fresh profiles start light before and after native preferences become ready',async()=>{
  const c=controller({delayed:true});
  assert.equal(c.api.get(),'light');assert.equal(c.document.body.dataset.workbenchTheme,'light');
  c.release();assert.equal(await c.api.ready,'light');
  assert.deepEqual(c.writes,[]);assert.deepEqual(c.events,[]);
});

test('a saved dark choice is restored without rewriting unrelated preferences',async()=>{
  const c=controller({saved:'dark'});
  assert.equal(await c.api.ready,'dark');assert.equal(c.document.body.dataset.workbenchTheme,'dark');
  assert.deepEqual(c.writes,[]);assert.equal(c.events.length,1);
  assert.equal(c.events[0].type,'workbench-theme-changed');
  assert.equal(c.events[0].detail.theme,'dark');
});

test('malformed persisted values fall back to light without being executed',async()=>{
  for(const saved of [{request:'synthetic request',consent:true},'dark;run()','__proto__',42]){
    const c=controller({saved});
    assert.equal(await c.api.ready,'light');assert.deepEqual(c.writes,[]);assert.deepEqual(c.events,[]);
  }
});

test('invalid explicit API choices leave both the rendered and saved theme unchanged',async()=>{
  const c=controller();await c.api.ready;c.api.set('dark');
  const before={writes:c.writes.length,events:c.events.length};
  for(const value of ['sepia',null,{},['light'],'__proto__'])
    assert.throws(()=>c.api.set(value),error=>error.name==='TypeError');
  assert.equal(c.api.get(),'dark');assert.equal(c.document.body.dataset.workbenchTheme,'dark');
  assert.equal(c.writes.length,before.writes);assert.equal(c.events.length,before.events);
  assert.ok(c.writes.every(row=>row.name===key&&['light','dark'].includes(row.value)));
});

test('a deliberate early selection wins over a delayed native preference response',async()=>{
  const c=controller({saved:'dark',delayed:true});
  c.api.set('light');c.release();
  assert.equal(await c.api.ready,'light');assert.equal(c.api.get(),'light');
  assert.deepEqual(c.writes,[{name:key,value:'light'}]);
  assert.deepEqual(c.events,[]);
});

test('only a real theme change emits a presentation event',async()=>{
  const c=controller();await c.api.ready;
  c.api.set('light');assert.equal(c.events.length,0);
  assert.equal(c.api.toggle(),'dark');assert.equal(c.events.length,1);
  c.api.set('dark');assert.equal(c.events.length,1);
  assert.equal(c.api.toggle(),'light');assert.equal(c.events.length,2);
  assert.ok(c.events.every(event=>Object.keys(event.detail).join(',')==='theme'));
});

test('unavailable optional storage does not prevent reading or changing the current theme',async()=>{
  const c=controller({failStorage:true});
  assert.equal(await c.api.ready,'light');assert.equal(c.api.set('dark'),'dark');
  assert.equal(c.document.body.dataset.workbenchTheme,'dark');
});
