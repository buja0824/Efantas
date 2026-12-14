const {test}=require('node:test');const assert=require('node:assert/strict');
const {pin}=require('../../deploy/ops_web/static/desktop/search-stop.js');
test('stop requires a connected current generation and a stoppable search',()=>{
 const s={connected:true,searchGeneration:3,task:{status:'running'}};
 assert.deepEqual(pin(s),{action:'stop_search',expected_generation:3});
 assert.ok(pin({...s,task:{status:'deploying'}}));assert.ok(pin({...s,task:{status:'error'}}));
 for(const change of [{connected:false},{searchGeneration:null},{searchGeneration:-1},{task:null},{task:{status:'stopped'}}])assert.equal(pin({...s,...change}),null);
});
