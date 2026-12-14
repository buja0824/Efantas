'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');

function harness(extra={}) {
  const root=vm.createContext({Intl,URL,console});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])
    vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  const calls=[],bridge={};
  for(const name of ['recoverSessionCommand','acknowledgeInterruptedSessionCommand','startSession','stopSession','startRun','cancelRun','resendCommand','resetDraft'])
    bridge[name]=(...args)=>calls.push([name,...args]);
  const state={connection:'ready',supported:true,can_write:false,busy:false,server_instance_id:'synthetic-server',
    capabilities:{sessions:{kinds:['camera']}},
    session:{session_id:'synthetic-session',state:'active',kind:'camera',input_id:'synthetic-camera'},
    pending_session_command:{command_id:'synthetic-command',kind:'session.stop'},
    session_command_status:{command_id:'synthetic-command',kind:'session.stop',state:'interrupted'},...extra};
  const controller=root.EfantasPhotoTasks.create(bridge);controller.accept(state);
  return {controller,calls,root,state};
}

test('KO/EN and every role can inspect a pending capture receipt with read-only access',()=>{
  for(const language of ['ko','en'])for(const role of ['beginner','general','developer','researcher']){
    const h=harness();h.root.EfantasLocale.setLanguage(language);
    const before=JSON.stringify(h.controller.snapshot());
    const html=h.controller.render(role,'activity');
    for(const action of ['session-recover','session-acknowledge']){
      const button=html.match(new RegExp('<button[^>]+data-photo-action="'+action+'"[^>]*>'))?.[0];
      assert.ok(button,language+' '+role+' '+action);
      assert.doesNotMatch(button,/\sdisabled(?:\s|>|=)|aria-disabled="true"/);
    }
    assert.deepEqual(h.calls,[]);
    h.controller.action('session-recover');
    h.controller.action('session-acknowledge');
    assert.deepEqual(h.calls,[['recoverSessionCommand'],['acknowledgeInterruptedSessionCommand']],language+' '+role);
    assert.equal(JSON.stringify(h.controller.snapshot()),before,'receipt inspection must not reset input, approval, consent, or pending records in the renderer');
    h.controller.destroy();
  }
});

test('receipt inspection remains available while a different command or analysis awaits resolution',()=>{
  const h=harness({pending_command:{kind:'start',command_id:'synthetic-other-command',uncertain:true},run:{run_id:'synthetic-run',state:'running'}});
  const before=JSON.stringify(h.controller.snapshot());
  h.controller.action('session-recover');
  h.controller.action('session-acknowledge');
  assert.deepEqual(h.calls,[['recoverSessionCommand'],['acknowledgeInterruptedSessionCommand']]);
  assert.equal(JSON.stringify(h.controller.snapshot()),before);
  h.controller.destroy();
});

test('disconnected, busy and unsupported connections do not dispatch receipt actions',()=>{
  for(const extra of [{connection:'unavailable'},{connection:'checking'},{busy:true},{supported:false},{supported:null}]){
    const h=harness(extra),before=JSON.stringify(h.controller.snapshot());
    h.controller.action('session-recover');h.controller.action('session-acknowledge');
    assert.deepEqual(h.calls,[],JSON.stringify(extra));
    assert.equal(JSON.stringify(h.controller.snapshot()),before);
    h.controller.destroy();
  }
});

test('receipt actions require an existing command and only interrupted records can be acknowledged',()=>{
  for(const extra of [{pending_session_command:null},{pending_session_command:null,session_command_status:null}]){
    const h=harness(extra);h.controller.action('session-recover');h.controller.action('session-acknowledge');
    assert.deepEqual(h.calls,[]);h.controller.destroy();
  }
  for(const state of ['started','succeeded','failed','not_received']){
    const h=harness({session_command_status:{state}});
    h.controller.action('session-recover');h.controller.action('session-acknowledge');
    assert.deepEqual(h.calls,[['recoverSessionCommand']],state);
    h.controller.destroy();
  }
});

test('receipt inspection does not grant capture, analysis or resend write permissions',()=>{
  const h=harness({run:{state:'running'},pending_command:{can_resend:true}});
  h.controller.action('session-recover');
  for(const action of ['session-start','session-stop','start-run','cancel-run','resend','reset'])h.controller.action(action);
  assert.deepEqual(h.calls,[['recoverSessionCommand']]);
  h.controller.destroy();
});
