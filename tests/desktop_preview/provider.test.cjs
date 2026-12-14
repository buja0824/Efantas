
const koFixtures = require('./fixtures/ko/provider.test.json');
const test = require('node:test');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const assert = require('node:assert/strict');
const { createProvider } = require('../../deploy/ops_web/static/desktop/preview-data.js');

function harness() {
  let elapsed = 0, next = 0;
  const timers = new Map(), preferences = new Map();
  const provider = createProvider({
    scheduler: { setTimeout(fn, delay) { timers.set(++next, { fn, at: elapsed + delay }); return next; }, clearTimeout(id) { timers.delete(id); } },
    now: () => Date.UTC(2026, 8, 9) + elapsed,
    preferences: { get: (key, fallback) => preferences.has(key) ? preferences.get(key) : fallback, set: (key, value) => preferences.set(key, value) },
  });
  return { provider, preferences, advance(ms) {
    const end = elapsed + ms;
    while (true) {
      const entry = [...timers].filter(([, value]) => value.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!entry) break;
      const [id, timer] = entry; elapsed = timer.at; timers.delete(id); timer.fn();
    }
    elapsed = end;
  } };
}
const request = { request: koFixtures.shared.request, cameraId: 'sample-cam-1' };

test('stopping during preparation prevents a late running state or result', () => {
  const h = harness(); h.provider.start(request); h.advance(600); h.provider.stop(); h.advance(10000);
  assert.equal(h.provider.snapshot().task.status, 'stopped'); assert.equal(h.provider.snapshot().events.length, 3);
});
test('replacing a search emits only the latest request result', () => {
  const h = harness(); h.provider.start(request); h.advance(900);
  const id = h.provider.start({ ...request, request: koFixtures.replacing_a_search_emits_only_the_latest.request, cameraId: 'sample-cam-2' }); h.advance(3000);
  const s = h.provider.snapshot(); assert.equal(s.events.length, 4); assert.equal(s.events[0].queryId, id);
  assert.equal(s.events[0].cameraId, 'sample-cam-2'); assert.equal(s.events[0].kind, 'vehicle'); assert.equal(s.task.matches, 1);
  assert.equal(s.task.payload.request, koFixtures.replacing_a_search_emits_only_the_latest.expected); assert.ok(s.task.payload.source.startsWith('sample://'));
});
test('empty and failure scenarios do not fabricate matching events', () => {
  for (const scenario of ['empty', 'error']) {
    const h = harness(); h.provider.setScenario(scenario); h.advance(10000);
    assert.equal(h.provider.snapshot().events.length, 3); assert.equal(h.provider.snapshot().task.matches, 0);
    assert.equal(h.provider.snapshot().task.status, scenario === 'error' ? 'error' : 'running');
  }
});
test('disconnect cancels callbacks, blocks starting, and keeps previous results', () => {
  const h = harness(); h.provider.start(request); h.provider.setScenario('disconnected'); h.advance(10000);
  assert.equal(h.provider.snapshot().events.length, 3); assert.equal(h.provider.snapshot().task, null);
  assert.throws(() => h.provider.start(request), new RegExp(koFixtures.disconnect_cancels_callbacks_blocks_starting_and_keeps.pattern)); h.provider.reconnect(); h.provider.start(request); h.advance(3000);
  assert.equal(h.provider.snapshot().task.status, 'running');
});
test('review is local, reversible, persisted via the host preference boundary', () => {
  const h = harness(); h.provider.markReviewed('sample-101'); assert.equal(h.provider.snapshot().events[0].reviewed, true);
  assert.deepEqual(h.preferences.get('reviewed'), ['sample-101']); h.provider.markReviewed('sample-101');
  assert.equal(h.provider.snapshot().events[0].reviewed, false); assert.deepEqual(h.preferences.get('reviewed'), []);
});
test('invalid input leaves a running task intact; returned snapshots cannot change provider state', () => {
  const h = harness(); const id = h.provider.start(request);
  for (const payload of [{ ...request, request: ' ' }, { ...request, cameraId: 'unknown' }, { ...request, max_persons: 11 }]) assert.throws(() => h.provider.start(payload));
  const snapshot = h.provider.snapshot(); snapshot.events.length = 0; snapshot.task.id = 'changed';
  assert.equal(h.provider.snapshot().task.id, id); assert.equal(h.provider.snapshot().events.length, 3);
});
test('disposing cancels pending results and subscriptions', () => {
  const h = harness(); let notifications = 0; h.provider.subscribe(() => notifications++);
  h.provider.start(request); const before = notifications; h.provider.destroy(); h.advance(10000);
  assert.equal(notifications, before); assert.equal(h.provider.snapshot().events.length, 3);
});
