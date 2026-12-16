'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const hud=require('../../deploy/ops_web/static/desktop/live-hud.js');

const sending={status:'sending',session_id:'s1',frames_sent:12,last_seq:340};
const at=Date.UTC(2026,11,15,4,5,12);
const ticks=n=>Array.from({length:n},(_,i)=>at-4500+i*500);

test('preferences fall back to every item shown and keep only known items',()=>{
  const all=hud.normalize(null);assert.equal(all.show,true);assert.deepEqual(Object.keys(all.fields),hud.FIELDS);assert.ok(hud.FIELDS.every(key=>all.fields[key]===true));
  for(const bad of [undefined,'x',[],{version:2,show:false},{show:false}])assert.deepEqual(hud.normalize(bad),all);
  const some=hud.normalize({version:1,show:false,fields:{fps:false,frame:'no',extra:true}});
  assert.equal(some.show,false);assert.equal(some.fields.fps,false);assert.equal(some.fields.frame,true);assert.equal(Object.hasOwn(some.fields,'extra'),false);
});

test('the display shows only while this PC is sending, and only the chosen items',()=>{
  for(const status of ['idle','preview','permission',undefined])assert.equal(hud.model({...sending,status},{},ticks(10),at,at-60000,null,'en'),null);
  assert.equal(hud.model(sending,{},ticks(10),at,at-60000,{version:1,show:false},'en'),null);
  const full=hud.model(sending,{},ticks(10),at,at-60000,null,'en');
  assert.deepEqual(full.rows.map(row=>row.key),['state','fps','frame','time','analysis']);
  const only=hud.model(sending,{},ticks(10),at,at-60000,{version:1,show:true,fields:{state:false,fps:true,frame:false,time:true,analysis:false}},'en');
  assert.deepEqual(only.rows.map(row=>row.key),['fps','time']);
  assert.equal(hud.model(sending,{},[],at,at,{version:1,show:true,fields:{state:false,fps:false,frame:false,time:false,analysis:false}},'en').rows.length,0);
  assert.equal(hud.html(hud.model(sending,{},[],at,at,{version:1,show:true,fields:{state:false,fps:false,frame:false,time:false,analysis:false}},'en')),'');
});

test('input rows: state with an icon, the measured rate, the server frame number and the local time of the last scene',()=>{
  const value=hud.model(sending,{},ticks(10),at,at-60000,null,'en'),row=key=>value.rows.find(item=>item.key===key);
  assert.equal(row('state').value,'Receiving');assert.equal(row('state').icon,'●');
  assert.equal(hud.model({...sending,status:'stalled'},{},[],at,at,null,'en').rows[0].value,'Checking');
  assert.equal(row('fps').value,'2.0 FPS','ten frames in the last five seconds');
  assert.equal(hud.model(sending,{},ticks(10).slice(-4),at,at-2000,null,'en').rows[1].value,'2.0 FPS','since sending started two seconds ago');
  assert.equal(hud.model(sending,{},ticks(10),at+20000,at-60000,null,'en').rows[1].value,'0.0 FPS','no frames for a while');
  assert.equal(row('frame').value,'#340');
  assert.equal(hud.model({...sending,last_seq:null},{},[],at,at,null,'en').rows[2].value,'#12');
  assert.equal(hud.model({...sending,last_seq:null,frames_sent:0},{},[],at,at,null,'en').rows[2].value,'—');
  assert.equal(row('time').value,new Intl.DateTimeFormat('en-US',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(at)));
  assert.equal(hud.model(sending,{},[],at,at,null,'en').rows[3].value,'—');
  assert.equal(hud.line(value),[row('fps').value,row('frame').value,row('time').value].join(' · '));
});

test('the analysis row never claims analysis between requests',()=>{
  const plan={plan_id:'p1',nodes:[{block:'source.session_frame',params:{session_id:'s1'}},{block:'detect'}]};
  const row=(photo,capture=sending)=>hud.model(capture,photo,[],at,at,null,'en').rows.find(item=>item.key==='analysis');
  assert.equal(row({}).kind,'waiting');assert.equal(row({}).value,'Waiting for a request');
  for(const state of ['queued','preparing','running','cancelling'])assert.equal(row({plan,run:{plan_id:'p1',state}}).kind,'running',state);
  const done={plan_id:'p1',state:'succeeded',finished_at:'2026-12-14T19:05:12Z'},last=row({plan,run:done});
  assert.equal(last.kind,'last');assert.ok(last.value.includes(new Intl.DateTimeFormat('en-US',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date('2026-12-14T19:05:12Z'))));
  assert.equal(row({plan,run:{plan_id:'other',state:'running'}}).kind,'waiting','a run of another plan');
  assert.equal(row({plan:{plan_id:'p2',nodes:[{block:'source.image'}]},run:{plan_id:'p2',state:'running'}}).kind,'waiting','a photo run');
  const watch={plan_id:'p3',nodes:[{block:'source.session',params:{session_id:'s1',duration_s:60}}]};
  assert.equal(row({plan:watch,run:{plan_id:'p3',state:'running'}}).kind,'running','a recent-clip run');
  // Stopping and starting the capture keeps the selected plan and run: they belong to the earlier session.
  const next={...sending,session_id:'s2'};
  assert.equal(row({plan,run:done},next).kind,'waiting','a run on an earlier capture session is not the last analysis of this one');
  assert.equal(row({plan:watch,run:{plan_id:'p3',state:'running'}},next).kind,'waiting');
  assert.equal(row({plan,run:{plan_id:'p1',state:'running'}},{...sending,status:'starting',session_id:null}).kind,'waiting','a capture still connecting');
  assert.equal(row({plan:{plan_id:'p4',nodes:[{block:'source.session_frame'}]},run:{plan_id:'p4',state:'running'}}).kind,'waiting','a plan that names no session');
  // A timed watch plan that has not started waits with the same text: it does not promise one scene.
  assert.equal(row({plan:watch}).value,'Waiting for a request');
});

test('a capture that is still connecting shows no frame number, not the last one of the capture before it',()=>{
  const frame=capture=>hud.model(capture,{},[],at,at,null,'en').rows.find(row=>row.key==='frame').value;
  const connecting={status:'starting',session_id:null,frames_sent:120,last_seq:340};
  assert.equal(frame(connecting),'—');
  assert.equal(frame({...sending,session_id:null}),'—','no session, no frame number');
  assert.equal(frame({...sending,status:'stalled'}),'#340','a stalled session keeps its number');
  // The packets the capture bridge sends when one capture stops and the next one connects (its counts are not reset yet).
  const callbacks={};
  hud.install({appCapture:{stateChanged:{connect:cb=>callbacks.capture=cb}},photoTasks:{stateChanged:{connect:cb=>callbacks.photo=cb}}});
  try{
    callbacks.capture(JSON.stringify({status:'sending',session_id:'one',frames_sent:120,last_seq:340}));
    callbacks.capture(JSON.stringify({status:'idle',session_id:'one',frames_sent:120,last_seq:340}));
    callbacks.capture(JSON.stringify(connecting));
    assert.equal(hud.current().rows.find(row=>row.key==='frame').value,'—');
    assert.doesNotMatch(hud.line(hud.current()),/#340/,'nor in the banner line');
  }finally{callbacks.capture(JSON.stringify({status:'idle',frames_sent:0}));}
});

test('with every item switched off the display box is hidden, not shown empty over the preview',()=>{
  const callbacks={},box={hidden:true,innerHTML:'',setAttribute(){}};
  hud.install({appCapture:{stateChanged:{connect:cb=>callbacks.capture=cb}},photoTasks:{stateChanged:{connect:cb=>callbacks.photo=cb}}});
  try{
    callbacks.capture(JSON.stringify(sending));
    hud.paint(box);assert.equal(box.hidden,false);assert.notEqual(box.innerHTML,'');
    hud.setPrefs({version:1,show:true,fields:{state:false,fps:false,frame:false,time:false,analysis:false}});
    hud.paint(box);assert.equal(box.hidden,true,'no empty box');assert.equal(box.innerHTML,'');
    assert.equal(hud.line(hud.current()),'','and no banner line');
    hud.setPrefs({version:1,show:true,fields:{state:false,fps:false,frame:false,time:false,analysis:true}});
    hud.paint(box);assert.equal(box.hidden,false,'one item shows the box again');
  }finally{hud.setPrefs(null);callbacks.capture(JSON.stringify({status:'idle',frames_sent:0}));}
});

test('markup is escaped and names the rows; packets from the bridge count frames per sending session',()=>{
  const value={status:'sending',rows:[{key:'state',label:'<b>',value:'"x"',icon:'●'}]};
  const html=hud.html(value);assert.doesNotMatch(html,/<b>/);assert.match(html,/&lt;b&gt;/);assert.match(html,/&quot;x&quot;/);assert.match(html,/<span class="lh-icon" aria-hidden="true">●<\/span>/);
  const callbacks={};
  hud.install({appCapture:{stateChanged:{connect:cb=>callbacks.capture=cb}},photoTasks:{stateChanged:{connect:cb=>callbacks.photo=cb}}});
  callbacks.capture(JSON.stringify({status:'preview',frames_sent:0}));assert.equal(hud.current(),null);
  callbacks.capture(JSON.stringify({status:'sending',session_id:'a',frames_sent:0}));
  callbacks.capture(JSON.stringify({status:'sending',session_id:'a',frames_sent:3,last_seq:3}));
  let rows=hud.current().rows;assert.equal(rows.find(row=>row.key==='frame').value,'#3');assert.notEqual(rows.find(row=>row.key==='time').value,'—');
  callbacks.capture(JSON.stringify({status:'sending',session_id:'b',frames_sent:1,last_seq:1}));
  rows=hud.current().rows;assert.equal(rows.find(row=>row.key==='frame').value,'#1');
  callbacks.photo('{not json');callbacks.capture('[1]');assert.ok(hud.current(),'a broken packet keeps the last state');
  callbacks.capture(JSON.stringify({status:'idle',frames_sent:0}));assert.equal(hud.current(),null);
});
