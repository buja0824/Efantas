const test = require('node:test');
const assert = require('node:assert/strict');
const {pin,sameRejected} = require('../../deploy/ops_web/static/desktop/config-restore.js');
const fixture=()=>({selected:'stage',value:{requested:{revision:'now'},history:{items:[{name:'stage',token:'old',engine:'old.engine',preview:{status:'ready',revision:'now',changes:{layer:{enabled:{before:false,after:true}},chain:null}}}]}}});
test('restore intent binds selected history, current revision and setting changes',()=>{
  const s=fixture(); const p=pin(s);
  assert.deepEqual(p,{action:'restore_layer',name:'stage',candidate_token:'old',expected_revision:'now',preview:{layer:{enabled:{before:false,after:true}},chain:null}});
  s.value.history.items[0].preview.changes.layer.enabled.after=false; assert.equal(p.preview.layer.enabled.after,true);
});
test('absent preview, changed revision or missing selection cannot authorize restore',()=>{
  for(const mutate of [s=>s.selected='absent',s=>s.value.requested.revision='new',s=>s.value.history.items[0].preview.status='absent',s=>s.value.history.items[0].engine='']){
    const s=fixture();mutate(s);assert.equal(pin(s),null);
  }
});
test('nonretryable conditions remain blocked until candidate or configuration changes',()=>{
  const input=pin(fixture());const state={action:'restore_layer',outcome:'rejected',retryable:false,confirmed:input};
  assert.equal(sameRejected(state,input),true);assert.equal(sameRejected({...state,retryable:true},input),false);
  assert.equal(sameRejected(state,{...input,candidate_token:'new'}),false);assert.equal(sameRejected(state,{...input,expected_revision:'new'}),false);
  assert.equal(sameRejected({...state,action:'deploy'},input),false);
});
