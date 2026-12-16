
const koFixtures = require('./fixtures/ko/monitor.test.json');
require('./fixtures/locale_harness.cjs').install();
const {test}=require('node:test'),assert=require('node:assert/strict');
const monitor=require('../../deploy/ops_web/static/desktop/monitor.js');
const workspace=require('../../deploy/ops_web/static/desktop/workspace.js');
function state(){return {supported:true,status:'ready',camera:'cam',cams:{cam:{frame_age:0,pipeline:{fps:0,rx_fps:8}}},receivedAt:1000,search:{status:'running'}};}
test('freshness is based on elapsed observation time and actual execution state',()=>{
 const s=state();assert.equal(monitor.observation(s,2000).label,koFixtures.freshness_is_based_on_elapsed_observation_time.expected);assert.match(monitor.observation(s,7000).label,new RegExp(koFixtures.freshness_is_based_on_elapsed_observation_time.pattern));
 s.search.status='stopped';assert.equal(monitor.observation(s,2000).label,koFixtures.freshness_is_based_on_elapsed_observation_time.expected_2);
 s.status='unavailable';assert.match(monitor.observation(s,2000).label,new RegExp(koFixtures.freshness_is_based_on_elapsed_observation_time.pattern_2));
});
test('missing or malformed ages never claim a live image',()=>{
 for(const age of [null,undefined,NaN,Infinity,-1,'0',true]){const s=state();s.cams.cam.frame_age=age;assert.equal(monitor.observation(s,1000).label,koFixtures.missing_or_malformed_ages_never_claim_a.expected);}
});
test('camera IDs and non-numeric metrics remain harmless text',()=>{
 const s=state();s.camera='<script>';s.cams={'<script>':{frame_age:0,pipeline:{fps:'<img src=x>'}}};s.receivedAt=Date.now();
 const html=monitor.render(s);assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('<img src=x>'));assert.ok(html.includes(koFixtures.camera_ids_and_non_numeric_metrics_remain.includes_text));
});
test('expert roles expose internal steps while everyday roles keep them in the full menu',()=>{
 const store=workspace.createStore({get:(_,fallback)=>fallback,set:()=>{}}),available=['operations','results','models','home','chain','search','configuration','domains','monitor','tasks'];
 for(const mode of ['beginner','general','developer','researcher']){store.select(mode);const menu=workspace.menu(store.snapshot(),available,'home');assert.equal(menu[0].id,'home');assert.deepEqual(menu.filter(x=>workspace.steps.includes(x.id)).map(x=>x.id).sort(),[...workspace.steps].sort());assert.equal(menu.find(x=>x.id==='models').visible,['developer','researcher'].includes(mode));assert.equal(menu.find(x=>x.id==='monitor').visible,mode!=='beginner');}
});
function signal(){const callbacks=new Set();return{connect:fn=>callbacks.add(fn),disconnect:fn=>callbacks.delete(fn),emit:(...args)=>callbacks.forEach(fn=>fn(...args))};}
test('hidden, switched and destroyed views ignore late frames and stop native watch',()=>{
 const calls=[],bridge={snapshotReady:signal(),frameReady:signal(),watch:v=>calls.push(v),selectCamera:id=>calls.push(id)};
 const store=monitor.create(bridge,()=>{});store.setVisible(true);bridge.snapshotReady.emit(JSON.stringify({...state(),camera:'cam',cams:{cam:{frame_age:1},other:{frame_age:1}}}));
 const img='data:image/jpeg;base64,AAAA';bridge.frameReady.emit('cam',img);assert.equal(store.snapshot().image,img);
 store.select('other');assert.equal(store.snapshot().image,'');bridge.frameReady.emit('cam',img);assert.equal(store.snapshot().image,'');
 store.setVisible(false);bridge.frameReady.emit('other',img);assert.equal(store.snapshot().image,'');assert.equal(calls.at(-1),false);
 store.setVisible(true);store.destroy();assert.equal(calls.at(-1),false);bridge.snapshotReady.emit(JSON.stringify(state()));assert.equal(store.snapshot().status,'loading');
});
test('the enlarged view says when the kept frame is not live: its caption and note follow every snapshot',()=>{
 const t=(key,values)=>globalThis.EfantasLocale.t(key,values),img='data:image/jpeg;base64,AAAA';
 const viewer=html=>{const m=html.match(/<div class="monitor-viewport" data-viewer-key="monitor:live" data-viewer-caption="([^"]*)" data-viewer-note="([^"]*)">/);assert.ok(m,'the viewport carries the viewer attributes');return {caption:m[1],note:m[2]};};
 const live={caption:t('device_legacy.view_large_caption',{camera:'cam'}),note:t('device_legacy.view_large_note')};
 const bridge={snapshotReady:signal(),frameReady:signal(),watch(){},selectCamera(){}},store=monitor.create(bridge,()=>{});store.setVisible(true);
 const snap=(age,search)=>bridge.snapshotReady.emit(JSON.stringify({status:'ready',camera:'cam',cams:{cam:{frame_age:age,pipeline:{}}},search:{status:search}}));
 snap(0.2,'running');bridge.frameReady.emit('cam',img);
 assert.deepEqual(viewer(store.panel()),live);
 // The search stops: the page keeps the last frame (its badge says so, but the full-window view covers the badge).
 snap(45.25,'stopped');assert.equal(store.snapshot().image,img,'the last frame stays shown');
 assert.deepEqual(viewer(store.panel()),{caption:t('device_legacy.view_large_caption_stale',{camera:'cam',seconds:45}),note:t('device_legacy.view_large_note_stale')});
 assert.notEqual(t('device_legacy.view_large_caption_stale',{camera:'cam',seconds:45}),live.caption);
 // Delayed while the search still runs, then live again.
 snap(30.25,'running');assert.deepEqual(viewer(store.panel()),{caption:t('device_legacy.view_large_caption_stale',{camera:'cam',seconds:30}),note:t('device_legacy.view_large_note_stale')});
 snap(0.1,'running');assert.deepEqual(viewer(store.panel()),live);
 store.destroy();
});
