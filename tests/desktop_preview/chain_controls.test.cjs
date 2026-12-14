const test=require('node:test'), assert=require('node:assert/strict');
const controls=require('../../deploy/ops_web/static/desktop/chain-controls.js');
const value=()=>({editSource:{chain:['aux'],layers:{aux:{enabled:true,engine:'owned.engine',when:'matched'}}},layers:[{name:'aux',enabled:true,targets:['parcel']}]});
test('drafts preserve the selected source and never contain editable artifact paths',()=>{
  const v=value(),d=controls.initial(v,'aux');d.targets='parcel, pallet';
  const body=controls.request(v,d,'set_layer');
  assert.deepEqual(body.target_types,['parcel','pallet']);assert.equal(body.source.layers.aux.engine,'owned.engine');
  assert.equal(body.engine,undefined);assert.equal(body.expected_revision,undefined);
});
test('a changed engine or chain invalidates a stored edit instead of rebasing silently',()=>{
  const v=value(),d=controls.initial(v,'aux');v.editSource.layers.aux.engine='another.engine';
  assert.throws(()=>controls.request(v,d,'remove_layer'));
  assert.equal(d.source.layers.aux.engine,'owned.engine');
});
test('removal still pins the reviewed source and an empty target input removes the filter',()=>{
  const v=value(),d=controls.initial(v,'aux');d.targets='';
  assert.deepEqual(controls.request(v,d,'set_layer').target_types,[]);
  assert.equal(controls.request(v,d,'remove_layer').action,'remove_layer');
});
test('missing raw source and removed selected steps cannot produce a request',()=>{
  const v=value(),d=controls.initial(v,'aux');
  assert.throws(()=>controls.request({...v,editSource:null},d,'set_layer'));
  assert.throws(()=>controls.request({...v,layers:[]},d,'set_layer'));
});
