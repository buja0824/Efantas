
const koFixtures = require('./fixtures/ko/layouts.test.json');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const library=require('../../deploy/ops_web/static/desktop/workbench-layouts.js');
const ids=['page:home','page:photo-tasks','navigation','assistant','activity','properties'];
function fixture(){
  return {grid:{orientation:'HORIZONTAL',width:1440,height:850,root:{type:'branch',data:[
    {type:'leaf',size:200,data:{id:'left',views:['navigation'],activeView:'navigation'}},
    {type:'leaf',size:900,data:{id:'center',views:['page:home','page:photo-tasks'],activeView:'page:home'}},
    {type:'leaf',size:300,data:{id:'right',views:['assistant'],activeView:'assistant'}}]}},activeGroup:'center',
    panels:Object.fromEntries(['page:home','page:photo-tasks','navigation','assistant'].map(id=>[id,{id,contentComponent:id.startsWith('page:')?'page':id}]))};
}
test('valid presentation geometry is detached and retains exact allowed panel order',()=>{
  const raw=fixture(),before=structuredClone(raw),clean=library.sanitizeLayout(raw,ids);
  assert.ok(clean);assert.deepEqual(raw,before);
  assert.equal(clean.activeGroup,'layout-group-1');
  assert.deepEqual(clean.grid.root.data[1].data.views,['page:home','page:photo-tasks']);
  clean.grid.root.data[1].data.views.pop();assert.equal(raw.grid.root.data[1].data.views.length,2);
});
test('a layout exports no arbitrary title, task, credentials, URL, model path, consent or mode',()=>{
  const raw=fixture(),secret='SYNTHETIC_ONLY';
  Object.assign(raw,{origin:secret,request:secret,mode:secret,consent:secret,floatingGroups:[{url:secret}]});
  Object.assign(raw.grid,{credentials:secret});raw.grid.root.data[0].data.id=secret;
  Object.assign(raw.grid.root.data[1].data,{request:secret,headerPosition:secret,tabGroups:[{name:secret}]});
  Object.assign(raw.panels.assistant,{params:{key:secret,request:secret},title:secret,tabComponent:secret,renderer:secret});
  const clean=library.sanitizeLayout(raw,ids);assert.ok(clean);assert.ok(!JSON.stringify(clean).includes(secret));
  assert.deepEqual(clean.panels.assistant,{id:'assistant',contentComponent:'assistant'});
});
test('foreign panel IDs, components and prototype panel names are rejected',()=>{
  for(const id of ['runner','page:foreign','page:../../.env','__proto__']){
    const raw=fixture();Object.defineProperty(raw.panels,id,{value:{id,contentComponent:'page'},enumerable:true});
    assert.equal(library.sanitizeLayout(raw,ids),null,id);
  }
  const raw=fixture();raw.panels.assistant.contentComponent='execute';assert.equal(library.sanitizeLayout(raw,ids),null);
});
test('grid references must name each real panel once and cannot invent hidden panels',()=>{
  const missing=fixture();missing.grid.root.data[1].data.views.pop();assert.equal(library.sanitizeLayout(missing,ids),null);
  const duplicate=fixture();duplicate.grid.root.data[1].data.views.push('page:home');assert.equal(library.sanitizeLayout(duplicate,ids),null);
  const foreign=fixture();foreign.grid.root.data[0].data.views=['../../.env'];assert.equal(library.sanitizeLayout(foreign,ids),null);
  const group=fixture();group.grid.root.data[2].data.id='left';assert.equal(library.sanitizeLayout(group,ids),null);
});
test('corrupt grid structure, recursion and dimensions are bounded before Dockview',()=>{
  for(const value of [null,[],{},false,{grid:{},panels:{}}])assert.equal(library.sanitizeLayout(value,ids),null);
  const raw=fixture();raw.grid.orientation='url';assert.equal(library.sanitizeLayout(raw,ids),null);
  const deep=fixture();for(let i=0;i<15;i++)deep.grid.root={type:'branch',data:[deep.grid.root]};assert.equal(library.sanitizeLayout(deep,ids),null);
  const finite=fixture();finite.grid.width=Infinity;finite.grid.height=NaN;finite.grid.root.data[0].size='100';
  const clean=library.sanitizeLayout(finite,ids);assert.equal(clean.grid.width,1224);assert.equal(clean.grid.height,700);assert.equal(clean.grid.root.data[0].size,undefined);
});
test('named records accept only bounded names, canonical layouts and safe preferred sizes',()=>{
  const raw={version:1,items:[{id:'saved-abc-1',name:koFixtures.named_records_accept_only_bounded_names_canonical.name,layout:fixture(),sizes:{sidebar:200,assistant:Infinity,activity:180,key:'SMOKE_SECRET'},request:'SMOKE_SECRET'}]};
  const rows=library.read(raw,ids);assert.equal(rows.length,1);assert.equal(rows[0].name,koFixtures.named_records_accept_only_bounded_names_canonical.expected);
  assert.deepEqual(rows[0].sizes,{sidebar:200,activity:180});assert.ok(!JSON.stringify(rows).includes('SMOKE_SECRET'));
  assert.equal(library.name('x'.repeat(100)).length,48);assert.equal(library.name(null),'');
});
test('malformed, duplicate and old-version saved records cannot reach restore',()=>{
  assert.deepEqual(library.read({version:2,items:[]},ids),[]);
  const row={id:'saved-a',name:'Valid',layout:fixture()};
  const rows=library.read({version:1,items:[null,{...row,id:'javascript:run'},{...row,name:''},{...row,layout:{}},row,row]},ids);
  assert.equal(rows.length,1);assert.equal(rows[0].id,'saved-a');
});
test('saved layout library has a fixed limit and no executable fields',()=>{
  const items=Array.from({length:30},(_,i)=>({id:'saved-'+i,name:'Layout '+i,layout:fixture()}));
  assert.equal(library.read({version:1,items},ids).length,library.limit);
  for(const value of [null,[],false,'text'])assert.equal(library.sizes(value),null);
  assert.deepEqual(library.sizes({sidebar:80,assistant:900,activity:135.5,consent:true}),{sidebar:80,assistant:900,activity:135.5});
  // The grid size the sizes were taken at travels with them; it alone is not a size, and implausible values are dropped.
  assert.deepEqual(library.sizes({assistant:300,gridWidth:1376,gridHeight:805}),{assistant:300,gridWidth:1376,gridHeight:805});
  assert.equal(library.sizes({gridWidth:1376,gridHeight:805}),null);
  assert.deepEqual(library.sizes({assistant:300,gridWidth:50,gridHeight:Infinity}),{assistant:300});
});
