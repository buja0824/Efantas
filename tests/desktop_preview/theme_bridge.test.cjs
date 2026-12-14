const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.resolve(__dirname,'../../deploy/ops_web/static/desktop/workbench-theme.js'),'utf8');

async function fixture({echo=false,saved='light'}={}){
  const writes=[],savedValues=[],events=[],queue=[];let receiver;
  const document={body:{dataset:{}},dispatchEvent(event){events.push(event.detail.theme);}};
  const context={document,CustomEvent:function(name,options){this.name=name;this.detail=options.detail;},
    EfantasPlatform:{ready:Promise.resolve(),preferences:{get:()=>saved,set(key,value){savedValues.push({key,value});}},
      windowChrome:{setTheme(value){writes.push(value);if(echo)queue.push(()=>receiver?.(value));},
        themeChanged:{connect(fn){receiver=fn;}}}}};
  vm.runInNewContext(source,context);
  const api=context.EfantasWorkbenchTheme;
  await api.ready;await Promise.resolve();
  function drain(limit=40){let processed=0;while(queue.length&&processed<limit){queue.shift()();processed++;}return {processed,pending:queue.length};}
  drain();writes.length=0;savedValues.length=0;events.length=0;
  return {api,document,writes,savedValues,events,queue,drain,native(value){queue.push(()=>receiver?.(value));}};
}

test('two rapid renderer theme choices cannot create a native notification echo loop',async()=>{
  // Deliberately simulate the older, noisy bridge that acknowledged every write.
  // Native signals are delivered later, in order, after both manual choices.
  const f=await fixture({echo:true});
  f.api.set('dark');f.api.set('light');
  const result=f.drain(40);
  assert.equal(result.pending,0);assert.equal(f.writes.length,2);
  assert.equal(f.api.get(),'light');assert.equal(f.document.body.dataset.workbenchTheme,'light');
});

test('native user selection updates and saves the renderer without writing back to native',async()=>{
  const f=await fixture();f.native('dark');f.drain();
  assert.equal(f.api.get(),'dark');assert.deepEqual(f.writes,[]);
  assert.deepEqual(f.savedValues,[{key:'workbench-theme-v1',value:'dark'}]);
  assert.deepEqual(f.events,['dark']);
});

test('duplicate and invalid native signals cannot echo or dispatch duplicate change events',async()=>{
  const f=await fixture();f.native('dark');f.native('dark');f.native('invalid');f.drain();
  assert.equal(f.api.get(),'dark');assert.ok(f.savedValues.every(row=>row.key==='workbench-theme-v1'&&row.value==='dark'));
  assert.equal(f.events.length,1);assert.deepEqual(f.writes,[]);
});

test('alternating native user selections remain ordered and bounded',async()=>{
  const f=await fixture();
  for(const theme of ['dark','light','dark','light'])f.native(theme);
  const result=f.drain();
  assert.equal(result.pending,0);assert.equal(f.api.get(),'light');
  assert.equal(f.events.length,4);assert.equal(f.savedValues.length,4);assert.deepEqual(f.writes,[]);
});

test('renderer choices still reach native and preserve the existing preference key',async()=>{
  const f=await fixture({saved:'dark'});f.api.toggle();
  assert.equal(f.api.get(),'light');assert.deepEqual(f.writes,['light']);
  assert.deepEqual(f.savedValues,[{key:'workbench-theme-v1',value:'light'}]);
});
