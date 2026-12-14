
const koFixtures = require('./fixtures/ko/api-data.test.json');
require('./fixtures/locale_harness.cjs').install();
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { normalize, createProvider } = require('../../deploy/ops_web/static/desktop/api-data.js');

function packet(events = [], search = null) {
  return { home: { backend: 'sample', cams: { live: { frame_age: 0 }, silent: { frame_age: null } } },
    state: { backend: 'sample (no-edge)', search, events }, receivedAt: '2026-09-09T03:00:00Z' };
}
function fixture() {
  const signal = () => { const handlers = new Set(); return { connect: fn => handlers.add(fn), disconnect: fn => handlers.delete(fn), emit: (...args) => handlers.forEach(fn => fn(...args)) }; };
  const calls = [], saved = new Map();
  const bridge = { snapshotReady: signal(), connectionChanged: signal(), thumbnailReady: signal(), thumbnailStatusReady:signal(), thumbnailCacheInvalidated:signal(),
    start: () => calls.push('start'), stop: () => calls.push('stop'), refresh: () => calls.push('refresh'), readThumbnail: id => calls.push('thumb:' + id) };
  const preferences = { get: (key, fallback) => saved.get(key) ?? fallback, set: (key, value) => saved.set(key, value) };
  const provider = createProvider({ bridge, preferences, origin: 'http://127.0.0.1:8792' });
  return { bridge, provider, saved, calls, send: data => bridge.snapshotReady.emit(JSON.stringify(data)) };
}

test('normalize deduplicates restored reports and never substitutes zero for a missing score', () => {
  const p = packet([{ id: 5, camera: 'old', query_id: 'old', report_status: 'pending' },
    { id: 5, camera: 'old', query_id: 'old', report_status: 'done', report: koFixtures.normalize_deduplicates_restored_reports_and_never_substitutes.report },
    { id: 6, camera: 'live', query_id: 'current', score: 0, ts: 1788922800, attributes: { upper: { label: koFixtures.normalize_deduplicates_restored_reports_and_never_substitutes.label } } }],
    { query_id: 'current', request: koFixtures.normalize_deduplicates_restored_reports_and_never_substitutes.request, status: 'ended', channels: [{ id: 'live', source: '0' }] });
  const d = normalize(p.home, p.state);
  assert.equal(d.events.length, 2); assert.equal(d.events.find(e => e.id === '5').score, null);
  assert.equal(d.events.find(e => e.id === '6').score, 0);
  assert.equal(d.events.find(e => e.id === '5').note, koFixtures.normalize_deduplicates_restored_reports_and_never_substitutes.expected);
  assert.equal(d.events.find(e => e.id === '5').request, '');
  assert.equal(d.task.status, 'ended'); assert.equal(d.task.matches, 1);
  assert.equal(d.cameras.find(c => c.id === 'silent').frameAge, null);
});

test('a connected server without video/candidates stays empty and does not acquire sample cameras', () => {
  const d = normalize({ cams: {}, backend: 'local' }, { search: null, events: [] });
  assert.deepEqual(d.cameras, []); assert.deepEqual(d.events, []); assert.equal(d.task, null); assert.equal(d.sample, false);
});

test('only the matching event thumbnail route is eligible; unknown data is represented explicitly', () => {
  const p = packet([{ id: 1, thumb_url: 'http://device/secret', score: '0.8', timestamp: 'bad' },
    { id: 2, thumb_url: '/api/events/2/thumb.jpg' }, { id: '../3', score: 1 }], { status: 'new-status' });
  const d = normalize(p.home, p.state);
  assert.equal(d.events.length, 2); assert.equal(d.events.find(e => e.id === '1').hasThumbnail, false);
  assert.equal(d.events.find(e => e.id === '2').hasThumbnail, true);
  assert.equal(d.events.find(e => e.id === '1').score, null);
  assert.equal(d.events.find(e => e.id === '1').timestamp, null); assert.equal(d.task.status, 'unknown');
});

test('disconnect preserves the last snapshot; a successful empty response clears it', () => {
  const f = fixture(); f.send(packet([{ id: 1 }]));
  f.bridge.connectionChanged.emit(JSON.stringify({ status: 'offline', stream: 'retrying' }));
  assert.equal(f.provider.snapshot().events.length, 1); assert.equal(f.provider.snapshot().connected, false);
  assert.equal(f.provider.snapshot().lastUpdated, '2026-09-09T03:00:00Z');
  f.send(packet()); assert.equal(f.provider.snapshot().events.length, 0); assert.equal(f.provider.snapshot().connected, true);
});

test('malformed snapshots preserve history and cannot be marked ready by a later transport status', () => {
  const f = fixture(); f.send(packet([{ id: 1 }])); f.send({ home: {}, state: {} });
  f.bridge.connectionChanged.emit(JSON.stringify({ status: 'ready', stream: 'connected' }));
  assert.equal(f.provider.snapshot().connected, false); assert.equal(f.provider.snapshot().events.length, 1);
});

test('local review is isolated by server and preserved across refreshed snapshots', () => {
  const f = fixture(); f.send(packet([{ id: 1 }])); f.provider.markReviewed('1'); f.send(packet([{ id: 1 }, { id: 2 }]));
  assert.equal(f.provider.snapshot().events.find(e => e.id === '1').reviewed, true);
  assert.deepEqual([...f.saved.keys()], ['api-reviewed:http://127.0.0.1:8792']); assert.deepEqual(f.calls, []);
});

test('thumbnails load once, rejected responses are retryable, and writes have no transport', () => {
  const f = fixture(); f.send(packet([{ id: 1, thumb_url: '/api/events/1/thumb.jpg' }]));
  f.provider.loadThumbnail('1'); f.provider.loadThumbnail('1'); assert.deepEqual(f.calls, ['thumb:1']);
  f.bridge.thumbnailReady.emit('1', 'http://outside/image'); assert.equal(f.provider.snapshot().events[0].imageStatus, 'missing');
  f.provider.refresh(); f.provider.loadThumbnail('1'); assert.deepEqual(f.calls, ['thumb:1', 'refresh', 'thumb:1']);
  assert.throws(() => f.provider.start({ request: 'test' }), new RegExp(koFixtures.thumbnails_load_once_rejected_responses_are_retryable.pattern));
  assert.throws(() => f.provider.stop(), new RegExp(koFixtures.thumbnails_load_once_rejected_responses_are_retryable.pattern));
});

test('late callbacks cannot update a disposed provider', () => {
  const f = fixture(); f.send(packet([{ id: 1 }])); f.provider.destroy(); f.send(packet([{ id: 2 }]));
  assert.equal(f.provider.snapshot().events[0].id, '1'); assert.deepEqual(f.calls, ['stop']);
});

test('legacy blur refusals retain their reason without a loading loop or substitute image',()=>{
  const f=fixture();f.send(packet([{id:1,thumb_url:'/api/events/1/thumb.jpg'}]));f.provider.loadThumbnail('1');
  f.bridge.thumbnailReady.emit('1','');
  f.bridge.thumbnailStatusReady.emit('1',JSON.stringify({state:'blocked',code:'face_safe_unavailable',reason:'models_missing'}));
  const e=f.provider.snapshot().events[0];assert.equal(e.imageStatus,'blocked');assert.equal(e.image,null);assert.equal(e.imageError.reason,'models_missing');
  f.provider.loadThumbnail('1');assert.deepEqual(f.calls,['thumb:1']);
});

test('legacy image status is known only with a recognized pair and cache invalidation requires a fresh read',()=>{
  const f=fixture();f.send(packet([{id:1,thumb_url:'/api/events/1/thumb.jpg'}]));f.provider.loadThumbnail('1');
  f.bridge.thumbnailReady.emit('1','data:image/jpeg;base64,YQ==');
  f.bridge.thumbnailStatusReady.emit('1',JSON.stringify({state:'ready',face_blur:{blur:'partial',rule:'app_general'}}));
  assert.equal(f.provider.snapshot().events[0].imageBlur.blur,'partial');
  f.bridge.thumbnailStatusReady.emit('1',JSON.stringify({state:'ready',face_blur:{blur:'all',rule:'untrusted'}}));
  assert.equal(f.provider.snapshot().events[0].imageBlur.blur,'unknown');
  f.bridge.thumbnailCacheInvalidated.emit();assert.equal(f.provider.snapshot().events[0].image,null);
  f.provider.loadThumbnail('1');assert.deepEqual(f.calls,['thumb:1','thumb:1']);
});

test('exported server data retains non-sample provenance and excludes embedded display images', async () => {
  const vm = require('node:vm');
  const fs = require('node:fs');
  const path = require('node:path');
  let saved, filename;
  const context = {
    Blob, EfantasHost: { mode: 'api', origin: 'http://127.0.0.1:8792' }, qt: { webChannelTransport: {} },
    QWebChannel: function (_, callback) { callback({ objects: { readApi: {} } }); },
    URL: { createObjectURL: blob => { saved = blob; return 'blob:fixture'; }, revokeObjectURL() {} },
    document: { body: { append() {} }, createElement: () => ({ click() { filename = this.download; }, remove() {} }) }, setTimeout() {},
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../deploy/ops_web/static/desktop/platform.js'), 'utf8'), context);
  context.EfantasPlatform.saveResult({ id: '42', sample: false, reviewed: true, score: .57, scoreKind: 'detection', image: 'data:image/jpeg;base64,display' });
  const result = JSON.parse(await saved.text());
  assert.equal(result.sample, false); assert.equal(result.result.sample, false);
  assert.equal(result.source.origin, 'http://127.0.0.1:8792'); assert.equal(result.format, 'efantas-api-result-v1');
  assert.equal(result.result.scoreKind, 'detection'); assert.equal(result.result.score, .57);
  assert.equal(result.result.image, undefined); assert.equal(filename, 'efantas-result-42.json');
});

test('score kind is explicit, including zero, absent scores and unknown future kinds', () => {
  const {scoreInfo}=require('../../deploy/ops_web/static/desktop/api-data.js');
  const p=packet([{id:1,score:.57,score_kind:'detection'}, {id:2,score:0,score_kind:'attribute'},
    {id:3,score:0,target_type:'object',attributes:{}},{id:4,score_kind:'detection'}, {id:5,score:.8,score_kind:'future'}]);
  const events=normalize(p.home,p.state).events;
  const info=id=>scoreInfo(events.find(e=>e.id===String(id)));
  assert.equal(info(1).label,koFixtures.score_kind_is_explicit_including_zero_absent.expected);assert.equal(info(1).value,'0.57');
  assert.equal(info(2).label,koFixtures.score_kind_is_explicit_including_zero_absent.expected_2);assert.equal(info(2).value,'0.00');
  assert.equal(info(3).label,koFixtures.score_kind_is_explicit_including_zero_absent.expected_3);assert.equal(info(3).value,'0.00');
  assert.equal(info(4).value,koFixtures.score_kind_is_explicit_including_zero_absent.expected_4);assert.equal(info(5).label,koFixtures.score_kind_is_explicit_including_zero_absent.expected_3);
  assert.equal(events.find(e=>e.id==='5').scoreKind,'future');
});

test('domain target and relation endpoints survive normalization without person/vehicle substitution',()=>{
 const {targetInfo}=require('../../deploy/ops_web/static/desktop/api-data.js');
 const p=packet([{id:1,target_type:'compound',relation:{type:'inside',subject:'plate',object:'vehicle',description:koFixtures.domain_target_and_relation_endpoints_survive_normalization.description},attributes:{'vehicle.type':{label:koFixtures.domain_target_and_relation_endpoints_survive_normalization.label},'plate.<custom>':{label:koFixtures.domain_target_and_relation_endpoints_survive_normalization.label_2}}},
 {id:2,target_type:'pothole'},{id:3,relation:{type:'near'}},{id:4,target_type:'<img src=x>'}]);
 const events=normalize(p.home,p.state).events;
 const e=events.find(x=>x.id==='1');assert.equal(e.relation.subject,'plate');assert.equal(e.relation.object,'vehicle');assert.equal(e.targetType,'compound');assert.equal(e.attributes[1][0],'plate.<custom>');
 assert.equal(events.find(x=>x.id==='2').targetType,'pothole');assert.equal(events.find(x=>x.id==='3').relation.subject,null);
 assert.deepEqual(targetInfo(e).slice(2),[[koFixtures.domain_target_and_relation_endpoints_survive_normalization.text,'plate'],[koFixtures.domain_target_and_relation_endpoints_survive_normalization.text_2,'vehicle']]);
});

test('offline replay keeps timing and terminal report status, without adding candidates twice', () => {
  const p=packet([{id:50,report_status:'pending'}, {id:50,event_uid:'edge:event:50',report_status:'replayed_no_report',timestamp:1788922800,
    delivery:{replayed:true,queued_at:1788922801,received_at:'2026-09-09T04:01:00Z'}}]);
  const result=normalize(p.home,p.state);
  assert.equal(result.events.length,1);const e=result.events[0];
  assert.equal(e.eventUid,'edge:event:50');assert.equal(e.delivery.replayed,true);
  assert.equal(e.delivery.queuedAt,new Date(1788922801000).toISOString());
  assert.equal(e.delivery.receivedAt,'2026-09-09T04:01:00.000Z');assert.match(e.note,new RegExp(koFixtures.offline_replay_keeps_timing_and_terminal_report.pattern));
  const old=normalize(p.home,{events:[{id:51,delivery:{replayed:'true',received_at:'bad'}}]}).events[0];
  assert.equal(old.delivery.replayed,false);assert.equal(old.delivery.receivedAt,null);
});
test('recovery is a running search with a separate display state, not a confirmed stop', () => {
  for(const message of [koFixtures.recovery_is_a_running_search_with_a.text,koFixtures.recovery_is_a_running_search_with_a.text_2]){
    const p=packet([],{status:'running',message});const {task}=normalize(p.home,p.state);
    assert.equal(task.status,'running');assert.equal(task.recovering,true);assert.equal(task.statusLabel,koFixtures.recovery_is_a_running_search_with_a.expected);assert.ok(!task.stage.includes('—'));
  }
  for(const status of ['ended','error','stopped']){
    const p=packet([],{status,message:koFixtures.recovery_is_a_running_search_with_a.message});assert.equal(normalize(p.home,p.state).task.recovering,false);
  }
  const p=packet([],{status:'running',message:koFixtures.recovery_is_a_running_search_with_a.message_2});
  assert.equal(normalize(p.home,p.state).task.recovering,false);assert.match(normalize(p.home,p.state).task.stage,new RegExp(koFixtures.recovery_is_a_running_search_with_a.pattern));
});
