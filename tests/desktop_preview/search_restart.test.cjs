const test=require('node:test'),assert=require('node:assert/strict');
const restart=require('../../deploy/ops_web/static/desktop/search-restart.js');
const config={status:'ready',deviceStatus:'ready',value:{requested:{revision:'r'},device:{query:{usable:true}}}};
test('only complete connected configuration and existing restartable task exposes prepare',()=>{
  const state={connected:true,task:{status:'stopped'}};
  assert.deepEqual(restart.pin(config,state),{action:'restart_search',expected_revision:'r'});
  for(const status of ['deploying','unknown'])assert.equal(restart.pin(config,{...state,task:{status}}),null);
  assert.equal(restart.pin(config,{...state,connected:false}),null);
  assert.equal(restart.pin({...config,deviceStatus:'error'},state),null);
});

test('new search can begin without an existing request but requires stored device configuration',()=>{
  assert.equal(restart.pin(config,{connected:true,task:null},true).action,'start_search');
  assert.equal(restart.pin(config,{connected:true,task:null}),null);
});
