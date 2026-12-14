
const koFixtures = require('./fixtures/ko/action_notice.test.json');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {create} = require('../../deploy/ops_web/static/desktop/action-notice.js');

function fixture() {
  let time=0,id=0;
  const pending=new Map(), history=[];
  const api=create({now:()=>time,setTimeout(fn,delay){const entry={fn,at:time+delay};pending.set(++id,entry);history.push(fn);return id;},clearTimeout(id){pending.delete(id);}});
  return {api,history,tick(ms){time+=ms;for(const [id,entry] of [...pending])if(entry.at<=time){pending.delete(id);entry.fn();}},pending};
}

test('missing prerequisite remains visible for reading, then dismisses itself',()=>{
  const f=fixture();assert.equal(f.api.snapshot().visible,false);
  f.api.show(koFixtures.missing_prerequisite_remains_visible_for_reading_then.show_text);
  assert.equal(f.api.snapshot().visible,true);assert.match(f.api.snapshot().message,new RegExp(koFixtures.missing_prerequisite_remains_visible_for_reading_then.pattern));
  f.tick(6999);assert.equal(f.api.snapshot().visible,true);
  f.tick(1);assert.equal(f.api.snapshot().visible,false);
});
test('only one message remains, and repeated blocked actions renew its timer',()=>{
  const f=fixture();f.api.show({message:koFixtures.only_one_message_remains_and_repeated_blocked.message,key:'input'});f.tick(6000);
  const old=f.history[0];f.api.show({message:koFixtures.only_one_message_remains_and_repeated_blocked.message_2,key:'request'});
  assert.equal(f.pending.size,1);old();assert.equal(f.api.snapshot().visible,true);
  assert.equal(f.api.snapshot().key,'request');assert.equal(f.api.snapshot().message,koFixtures.only_one_message_remains_and_repeated_blocked.expected);
  f.tick(6999);assert.equal(f.api.snapshot().visible,true);f.tick(1);assert.equal(f.api.snapshot().visible,false);
});
test('showing, timing out, or closing a notice never runs a supplied action',()=>{
  const f=fixture();let commands=0;
  f.api.show({message:koFixtures.showing_timing_out_or_closing_a_notice.message,onAction:()=>commands++});
  f.tick(7000);assert.equal(commands,0);
  f.api.show({message:koFixtures.showing_timing_out_or_closing_a_notice.message_2,onAction:()=>commands++});f.api.hide();
  assert.equal(commands,0);assert.equal(f.pending.size,0);
});
test('empty status updates cannot erase a useful error and durations are bounded',()=>{
  const f=fixture();f.api.show({message:koFixtures.empty_status_updates_cannot_erase_a_useful.message,duration:1});
  assert.equal(f.api.snapshot().remaining,500);assert.equal(f.api.show(' '),false);
  assert.equal(f.api.snapshot().visible,true);f.tick(500);assert.equal(f.api.snapshot().visible,false);
  f.api.show({message:koFixtures.empty_status_updates_cannot_erase_a_useful.message_text.repeat(900)});assert.equal(f.api.snapshot().message.length,600);
  assert.equal(f.api.snapshot().remaining,12000);f.tick(12000);assert.equal(f.api.snapshot().visible,false);
});
test('destroy removes queued callbacks and prevents a late notice after app closure',()=>{
  const f=fixture();f.api.show(koFixtures.destroy_removes_queued_callbacks_and_prevents_a.show_text);const stale=f.history[0];
  f.api.destroy();stale();assert.equal(f.pending.size,0);assert.equal(f.api.snapshot().visible,false);
  assert.equal(f.api.show(koFixtures.destroy_removes_queued_callbacks_and_prevents_a.show_text_2),false);
});
test('help navigation rejects unknown or non-app destinations',()=>{
  const f=fixture();assert.equal(f.api.reveal(null,'https://example.com'),false);
  assert.equal(f.api.reveal(null,'#not-an-app-route'),false);
  assert.equal(f.api.reveal(null,'#connections?execute=true'),false);
  assert.equal(f.api.reveal('[broken',null),false);
});
test('missing fields in another screen fall back to the allowed input screen only on explicit reveal',()=>{
  const previous=global.location,location={hash:'#analysis-results'};
  const document={querySelector:()=>null,querySelectorAll:()=>[{getAttribute:()=> 'photo-tasks'}],addEventListener(){},removeEventListener(){}};
  global.location=location;
  const api=create({document});
  try{
    api.show({message:koFixtures.missing_fields_in_another_screen_fall_back.message,onAction:()=>api.reveal('#photo-input','#photo-tasks')});
    assert.equal(location.hash,'#analysis-results');
    assert.equal(api.reveal('#photo-input','#photo-tasks'),true);
    assert.equal(location.hash,'photo-tasks');
  }finally{api.destroy();global.location=previous;}
});
