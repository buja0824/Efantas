
const koFixtures = require('./fixtures/ko/assistant_draft.test.json');
/* Draft retention has no network, credentials, conversation or consent API. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {create,PREFIX,MAX_TEXT,descriptor,record}=require('../../deploy/ops_web/static/desktop/assistant-draft.js');
class Storage{
  constructor(){this.rows=new Map();}
  get length(){return this.rows.size;}
  key(index){return [...this.rows.keys()][index]??null;}
  getItem(key){return this.rows.get(key)??null;}
  setItem(key,value){this.rows.set(key,value);}
  removeItem(key){this.rows.delete(key);}
}
const scope=(updates={})=>({scope:'a'.repeat(32),generation:0,send_id:0,send_state:'idle',...updates});
const fixture=()=>{const storage=new Storage(),changes=[];return {storage,changes,draft:create({storage,onChange:value=>changes.push(value)})};};

test('same native session restores exact unsent text on renderer refresh',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update(koFixtures.same_native_session_restores_exact_unsent_text.update_text);
  const reload=create({storage:f.storage});reload.bind(scope());
  assert.equal(reload.snapshot().text,koFixtures.same_native_session_restores_exact_unsent_text.expected);
  assert.equal(reload.snapshot().notice,'restored');
  assert.deepEqual(Object.keys(JSON.parse([...f.storage.rows.values()][0])).sort(),['edit','pending','text','version']);
});
test('different window/server/permission token cannot inherit another draft',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('private draft');
  const replacement=create({storage:f.storage});replacement.bind(scope({scope:'b'.repeat(32)}));
  assert.equal(replacement.snapshot().text,'');assert.equal(f.storage.length,0);
});
test('explicit new conversation generation clears retired scope',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('old conversation');
  f.draft.bind(scope({generation:1}));assert.equal(f.draft.snapshot().text,'');assert.equal(f.storage.length,0);
});
test('disconnected initial assistant can save without configured provider state',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('Connect later');
  assert.equal(f.storage.length,1);assert.equal(f.draft.snapshot().notice,'session');
});
test('success clears only the sent input after native completion acknowledgement',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('question');assert.equal(f.draft.begin('question'),true);
  assert.equal(f.draft.snapshot().text,'question');
  f.draft.bind(scope({send_id:1,send_state:'pending'}));assert.equal(f.draft.snapshot().text,'question');
  f.draft.bind(scope({send_id:1,send_state:'succeeded'}));assert.equal(f.draft.snapshot().text,'');assert.equal(f.storage.length,0);
});
test('failed and cancelled sends retain input and can be retried',()=>{
  for(const outcome of ['failed','cancelled']){
    const f=fixture();f.draft.bind(scope());f.draft.update('retry this');f.draft.begin('retry this');
    f.draft.bind(scope({send_id:1,send_state:outcome}));
    assert.equal(f.draft.snapshot().text,'retry this');assert.equal(f.draft.snapshot().notice,outcome);
    assert.equal(f.draft.begin('retry this'),true);
  }
});
test('completion does not delete a new edit made while the old request is in flight',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('first');f.draft.begin('first');
  f.draft.bind(scope({send_id:1,send_state:'pending'}));f.draft.update('next question');
  f.draft.bind(scope({send_id:1,send_state:'succeeded'}));assert.equal(f.draft.snapshot().text,'next question');
  assert.equal(f.draft.snapshot().pending,false);assert.equal(f.storage.length,1);
});
test('editing then returning to identical text is still a new draft',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('same');f.draft.begin('same');
  f.draft.bind(scope({send_id:1,send_state:'pending'}));f.draft.update('different');f.draft.update('same');
  f.draft.bind(scope({send_id:1,send_state:'succeeded'}));assert.equal(f.draft.snapshot().text,'same');
});
test('refresh during pending send binds its completion to the preserved edit revision',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('pending');f.draft.begin('pending');
  const reload=create({storage:f.storage});reload.bind(scope({send_id:1,send_state:'pending'}));
  assert.equal(reload.snapshot().text,'pending');reload.bind(scope({send_id:1,send_state:'succeeded'}));
  assert.equal(reload.snapshot().text,'');
});
test('blank text deletes the stored draft and never starts a send',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('old');f.draft.update(' \n\t');
  assert.equal(f.storage.length,0);assert.equal(f.draft.begin(' \n\t'),false);
});
test('explicit clear remains cleared after refresh without clearing chat',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('clear me');f.draft.clear();
  const reload=create({storage:f.storage});reload.bind(scope());assert.equal(reload.snapshot().text,'');
});
test('unavailable storage retains editable text and reports inability to protect refresh',()=>{
  const draft=create({storage:{get length(){throw Error('blocked');},setItem(){throw Error('blocked');},removeItem(){throw Error('blocked');}}});
  draft.bind(scope());draft.update('still here');assert.equal(draft.snapshot().text,'still here');
  assert.equal(draft.snapshot().notice,'unavailable');assert.equal(draft.snapshot().available,false);
});
test('malformed/oversized records and invalid native scopes are rejected',()=>{
  assert.equal(descriptor(scope({scope:'../../private'})),null);
  assert.equal(descriptor(scope({generation:-1})),null);
  assert.equal(record({version:1,text:'x'.repeat(MAX_TEXT+1),edit:0,pending:null}),null);
  const f=fixture();f.storage.setItem(PREFIX+'a'.repeat(32)+':0','not JSON');f.draft.bind(scope());
  assert.equal(f.draft.snapshot().text,'');
});
test('typed input before initial native state is not overwritten by storage',()=>{
  const f=fixture();f.storage.setItem(PREFIX+'a'.repeat(32)+':0',JSON.stringify({version:1,text:'older',edit:0,pending:null}));
  f.draft.update('typed now');f.draft.bind(scope());assert.equal(f.draft.snapshot().text,'typed now');
});
test('synchronous bridge rejection keeps text, and stale completion cannot clear it',()=>{
  const f=fixture();f.draft.bind(scope());f.draft.update('unsent');f.draft.begin('unsent');f.draft.rejected();
  f.draft.bind(scope({send_id:0,send_state:'succeeded'}));assert.equal(f.draft.snapshot().text,'unsent');
  assert.equal(f.draft.snapshot().notice,'failed');
});
