
const koFixtures = require('./fixtures/ko/domains.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const api = require('../../deploy/ops_web/static/desktop/domains.js');
const domain = (id = 'warehouse', version = '1') => ({ domain: id, version, display_name: { ko: koFixtures.shared.ko },
  targets: { machine: { display_name: { ko: koFixtures.shared.ko_2 }, detector_classes: ['forklift'], groups: ['load'] } },
  relations: {}, aux_groups: { loaded: { subject: 'machine' } } });
const catalog = () => ({ default_domain: 'warehouse', domains: [domain()], invalid: [],
  current: { query_id: 'q1', domain: 'urban', domain_version: '3' } });
function fixture(preferences = new Map(), origin = 'server1') {
  const handlers = new Set(), calls = [];
  const bridge = { domainsReady: { connect: fn => handlers.add(fn), disconnect: fn => handlers.delete(fn) }, watchDomains: value => calls.push(value) };
  const store = api.createStore(bridge, { get: (k, fallback) => preferences.has(k) ? preferences.get(k) : fallback, set: (k, v) => preferences.set(k, v) }, origin);
  const send = (data, status = 'ready') => handlers.forEach(fn => fn(JSON.stringify({ status, data, receivedAt: '2026-09-09T00:00:00Z' })));
  store.setVisible(true);
  return { store, send, preferences, handlers, calls };
}
test('catalog supports arbitrary target IDs without assuming person or vehicle', () => {
  const d = api.normalize(catalog()).domains[0];
  assert.equal(d.targets[0].id, 'machine'); assert.equal(d.targets[0].name, koFixtures.catalog_supports_arbitrary_target_ids_without_assuming.expected); assert.equal(d.aux[0].subject, 'machine');
  const f = fixture(); f.send(catalog());
  const html = api.render(f.store.snapshot(), true, { id: 'q1' }, false);
  assert.ok(html.includes('forklift')); assert.ok(html.includes(koFixtures.catalog_supports_arbitrary_target_ids_without_assuming.includes_text));
  assert.ok(html.includes('urban · v3')); assert.ok(!html.includes(koFixtures.catalog_supports_arbitrary_target_ids_without_assuming.includes_text_2));
});
test('choice persists per server, exact version, separately from current query and browsing', () => {
  const f = fixture(); const data = catalog(); data.domains.push(domain('other', '2')); f.send(data);
  f.store.inspect('other'); assert.deepEqual(f.store.choice(true).params, { domain: 'warehouse', domain_version: '1' });
  f.store.choose('other', '2'); assert.equal(f.store.snapshot().value.current.id, 'urban');
  const reopened = fixture(f.preferences); reopened.send(data);
  assert.deepEqual(reopened.store.snapshot().selected, { id: 'other', version: '2' });
  const otherServer = fixture(f.preferences, 'server2'); otherServer.send(data);
  assert.equal(otherServer.store.snapshot().selected.id, 'warehouse');
});
test('version replacement or removal blocks start until explicit choice without switching draft', () => {
  const f = fixture(); f.send(catalog()); const replacement = { ...catalog(), domains: [domain('warehouse', '2')] };
  f.send(replacement); assert.equal(f.store.choice(true).ready, false); assert.equal(f.store.snapshot().selected.version, '1');
  f.store.choose('warehouse', '1'); assert.equal(f.store.choice(true).ready, false);
  f.store.choose('warehouse', '2'); assert.equal(f.store.choice(true).ready, true);
  f.send({ ...catalog(), domains: [domain('other')] }); assert.equal(f.store.choice(true).ready, false);
  assert.equal(f.store.snapshot().selected.id, 'warehouse');
});
test('errors retain stale catalog but block new request; explicit empty clears data', () => {
  const f = fixture(); f.send(catalog());
  for (const status of ['offline', 'denied', 'invalid', 'unsupported']) {
    f.send(null, status); assert.equal(f.store.snapshot().value.domains.length, 1); assert.equal(f.store.choice(true).ready, false);
  }
  f.send({ ...catalog(), domains: [] }); assert.equal(f.store.snapshot().value.domains.length, 0);
  assert.equal(f.store.choice(true).ready, false); assert.equal(f.store.snapshot().selected.id, 'warehouse');
});
test('legacy server default allowed only after explicit draft is cleared', () => {
  const f = fixture(); f.send(null, 'unsupported'); assert.equal(f.store.choice(true).ready, true); assert.equal(f.store.choice(true).params, null);
  f.send(catalog()); f.send(null, 'unsupported'); assert.equal(f.store.choice(true).ready, false);
  f.store.clear(); assert.equal(f.store.choice(true).ready, true); assert.equal(f.store.choice(false).ready, false);
});
test('late callbacks after navigation or destruction cannot update catalog', () => {
  const f = fixture(); f.send(catalog()); f.store.setVisible(false);
  f.send({ ...catalog(), domains: [] }); assert.equal(f.store.snapshot().value.domains.length, 1);
  f.store.setVisible(true); assert.equal(f.store.choice(true).ready, false);
  f.store.destroy(); assert.equal(f.handlers.size, 0); assert.deepEqual(f.calls, [true, false, true, false]);
});
test('invalid entries, duplicate IDs and unknown targets cannot silently become a valid catalog', () => {
  for (const data of [{}, { ...catalog(), invalid: null }, { ...catalog(), domains: [domain(), domain()] },
    { ...catalog(), domains: [{ ...domain(), aux_groups: { loaded: { subject: 'missing' } } }] }]) assert.throws(() => api.normalize(data));
});
test('current domain absence stays unknown and loader paths are not rendered', () => {
  const f = fixture(); f.send({ ...catalog(), current: { query_id: 'q1' }, invalid: [{ file: '/private/broken.json', error: '/private/secret' }] });
  const html = api.render(f.store.snapshot(), true, { id: 'q1' }, true);
  assert.ok(html.includes(koFixtures.current_domain_absence_stays_unknown_and_loader.includes_text));
  assert.ok(html.includes('broken.json')); assert.ok(!html.includes('/private'));
});
test('display names and domain IDs are escaped as text', () => {
  const f = fixture(); const d = domain('<img src=x>'); d.display_name.ko = '<script>bad()</script>';
  f.send({ ...catalog(), default_domain: d.domain, domains: [d] });
  const html = api.render(f.store.snapshot(), true, null, false);
  assert.ok(html.includes('&lt;script&gt;')); assert.ok(!html.includes('<img')); assert.ok(!html.includes('<script>'));
});

test('domain prompts remain read-only definitions and escaped with explicit legacy absence',()=>{
 const f=fixture(),raw=catalog();raw.domains[0].targets.machine.prompts=['a forklift','<script>unsafe()</script>'];f.send(raw);
 assert.deepEqual(f.store.snapshot().value.domains[0].targets[0].prompts,['a forklift','<script>unsafe()</script>']);
 const html=api.render(f.store.snapshot(),true,null,false);assert.match(html,/a forklift/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);
 delete raw.domains[0].targets.machine.prompts;f.send(raw);assert.match(api.render(f.store.snapshot(),true,null,false),new RegExp(koFixtures.domain_prompts_remain_read_only_definitions_and.pattern));
});

// The server sends every language it has (display_name.ko and .en). Korean keeps its old order (ko, label_ko, id).
const bilingual = () => ({ default_domain: 'urban', invalid: [], domains: [{ domain: 'urban', version: '1',
  display_name: { ko: koFixtures.shared.ko, en: 'Urban street' }, relations: {}, aux_groups: {},
  targets: { person: { display_name: { ko: koFixtures.shared.ko_2, en: 'Person' } }, cone: { display_name: { en: 'Cone' } }, plain: {} } }] });
test('scenario names follow the app language and Korean keeps its old order', () => {
  try {
    globalThis.EfantasLocale.setLanguage('en');
    let d = api.normalize(bilingual()).domains[0];
    assert.equal(d.name, 'Urban street'); assert.deepEqual(d.targets.map(t => t.name), ['Person', 'Cone', 'plain']);
    globalThis.EfantasLocale.setLanguage('ko');
    d = api.normalize(bilingual()).domains[0];
    assert.equal(d.name, koFixtures.shared.ko); assert.deepEqual(d.targets.map(t => t.name), [koFixtures.shared.ko_2, 'cone', 'plain']);
  } finally { globalThis.EfantasLocale.setLanguage('ko'); }
});
class CountingTarget extends EventTarget {
  constructor() { super(); this.listening = new Map(); }
  addEventListener(type, fn, options) {
    const set = this.listening.get(type) || new Set(); set.add(fn); this.listening.set(type, set); super.addEventListener(type, fn, options);
  }
  removeEventListener(type, fn, options) { this.listening.get(type)?.delete(fn); super.removeEventListener(type, fn, options); }
}
test('the store names the last catalog again when the app language changes, until destroyed', () => {
  const saved = globalThis.document, target = new CountingTarget(); globalThis.document = target;
  try {
    const f = fixture(); f.send(bilingual());
    const seen = []; f.store.subscribe(value => seen.push(value.value?.domains[0]?.name));
    assert.equal(f.store.snapshot().value.domains[0].name, koFixtures.shared.ko);
    assert.equal(target.listening.get('app-locale-changed').size, 1);
    globalThis.EfantasLocale.setLanguage('en');
    assert.equal(f.store.snapshot().value.domains[0].name, 'Urban street');
    assert.equal(f.store.snapshot().value.domains[0].targets[0].name, 'Person');
    assert.equal(seen.at(-1), 'Urban street');                                   // subscribers (the page) hear about it
    f.store.destroy();
    assert.equal(target.listening.get('app-locale-changed').size, 0);            // the same listener is removed
    globalThis.EfantasLocale.setLanguage('ko');
    assert.equal(f.store.snapshot().value.domains[0].name, 'Urban street');
  } finally { globalThis.document = saved; globalThis.EfantasLocale.setLanguage('ko'); }
});
test('a catalog the store refused is not named again, and acceptance does not depend on the language', () => {
  const saved = globalThis.document; globalThis.document = new EventTarget();
  try {
    const f = fixture(); f.send(bilingual());
    const refused = bilingual(); refused.domains[0].display_name = { ko: koFixtures.shared.ko_2, en: 'Refused catalog' };
    f.handlers.forEach(fn => fn(JSON.stringify({ status: 'ready', data: refused, receivedAt: 'not a time' })));
    assert.equal(f.store.snapshot().status, 'invalid');
    globalThis.EfantasLocale.setLanguage('en');
    assert.equal(f.store.snapshot().value.domains[0].name, 'Urban street');      // the accepted catalog, named again, not the refused one
    const odd = bilingual(); odd.domains[0].targets.cone.label_ko = 5;           // read where Korean reads it (no ko name): invalid in every language
    assert.throws(() => api.normalize(odd));
    globalThis.EfantasLocale.setLanguage('ko');
    assert.throws(() => api.normalize(odd));
    const old = bilingual(); old.domains[0].targets.person.label_ko = 5;         // ko present: label_ko unread, accepted as before in every language
    assert.equal(api.normalize(old).domains[0].targets[0].name, koFixtures.shared.ko_2);
    globalThis.EfantasLocale.setLanguage('en');
    assert.equal(api.normalize(old).domains[0].targets[0].name, 'Person');
  } finally { globalThis.document = saved; globalThis.EfantasLocale.setLanguage('ko'); }
});

// For a built-in pack the server also sends the pack's own words (source: English) next to its overlay's (Korean).
const described = () => {
  const raw = bilingual(), d = raw.domains[0];
  d.description = koFixtures.shared.ko;
  d.relations = { near: { subject: 'person', object: 'cone', description: koFixtures.shared.ko_2 } };
  d.aux_groups = { riding: { subject: 'person', description: koFixtures.shared.ko_2 } };
  d.source = { language: 'en', description: 'Street scenes', relations: { near: 'Close to each other' }, aux_groups: { riding: 'Riding something' } };
  return raw;
};
const descriptions = d => [d.description, d.relations.map(r => r.description), d.aux.map(a => a.description)];
const korean = [koFixtures.shared.ko, [koFixtures.shared.ko_2], [koFixtures.shared.ko_2]];
test('pack descriptions follow the app language and Korean shows what it showed before', () => {
  try {
    globalThis.EfantasLocale.setLanguage('en');
    assert.deepEqual(descriptions(api.normalize(described()).domains[0]), ['Street scenes', ['Close to each other'], ['Riding something']]);
    globalThis.EfantasLocale.setLanguage('ko');
    assert.deepEqual(descriptions(api.normalize(described()).domains[0]), korean);
  } finally { globalThis.EfantasLocale.setLanguage('ko'); }
});
test('an English server lists English and sends the Korean as its source: each app shows its own language', () => {
  const english = () => {
    const raw = bilingual(), d = raw.domains[0];
    d.description = 'Street scenes';
    d.relations = { near: { subject: 'person', object: 'cone', description: 'Close to each other' } };
    d.aux_groups = { riding: { subject: 'person', description: 'Riding something' } };
    d.source = { language: 'ko', description: koFixtures.shared.ko, relations: { near: koFixtures.shared.ko_2 }, aux_groups: { riding: koFixtures.shared.ko_2 } };
    return raw;
  };
  const listed = ['Street scenes', ['Close to each other'], ['Riding something']];
  try {
    globalThis.EfantasLocale.setLanguage('ko');
    assert.deepEqual(descriptions(api.normalize(english()).domains[0]), korean);
    globalThis.EfantasLocale.setLanguage('en');
    assert.deepEqual(descriptions(api.normalize(english()).domains[0]), listed);
    const unnamed = english(); delete unnamed.domains[0].source.language;   // a source without a language is English (the servers before 2026-12-05)
    globalThis.EfantasLocale.setLanguage('ko');
    assert.deepEqual(descriptions(api.normalize(unnamed).domains[0]), listed);
    const other = english(); other.domains[0].source.language = 'ja';       // a language that is no app language is never shown
    for (const language of ['ko', 'en']) {
      globalThis.EfantasLocale.setLanguage(language);
      assert.deepEqual(descriptions(api.normalize(other).domains[0]), listed, language);
    }
  } finally { globalThis.EfantasLocale.setLanguage('ko'); }
});
test('without usable own words a pack keeps the sent descriptions, and they never decide acceptance', () => {
  try {
    for (const language of ['en', 'ko']) {
      globalThis.EfantasLocale.setLanguage(language);
      const none = described(); delete none.domains[0].source;
      assert.deepEqual(descriptions(api.normalize(none).domains[0]), korean, language);
      for (const odd of [5, 'text', null, [], [{ description: 'x' }], { description: 7, relations: [], aux_groups: { riding: 3 } },
        { description: '  ', relations: { near: '' }, aux_groups: { riding: ' ' } }, { relations: { other: 'x', constructor: 'y' } },
        Object.assign(Object.create({ description: 'inherited' }), { relations: Object.create({ near: 'inherited' }) })]) {
        const raw = described(); raw.domains[0].source = odd;
        assert.deepEqual(descriptions(api.normalize(raw).domains[0]), korean, language + ' ' + JSON.stringify(odd));
      }
      const part = described(); delete part.domains[0].source.relations;          // each text falls back on its own
      assert.deepEqual(descriptions(api.normalize(part).domains[0]),
        language === 'en' ? ['Street scenes', [koFixtures.shared.ko_2], ['Riding something']] : korean);
      for (const spoil of [d => { d.description = 5; }, d => { d.relations.near.description = 5; }, d => { d.aux_groups.riding.description = 5; }]) {
        const bad = described(); spoil(bad.domains[0]);                            // the sent words are still checked as before, wherever they are
        assert.throws(() => api.normalize(bad), /Invalid domain text/, language + ' ' + spoil);
      }
    }
  } finally { globalThis.EfantasLocale.setLanguage('ko'); }
});
test('the store shows the descriptions again in the language chosen later', () => {
  const saved = globalThis.document; globalThis.document = new EventTarget();
  try {
    const f = fixture(); f.send(described());
    assert.deepEqual(descriptions(f.store.snapshot().value.domains[0]), korean);
    globalThis.EfantasLocale.setLanguage('en');
    assert.deepEqual(descriptions(f.store.snapshot().value.domains[0]), ['Street scenes', ['Close to each other'], ['Riding something']]);
    globalThis.EfantasLocale.setLanguage('ko');
    assert.deepEqual(descriptions(f.store.snapshot().value.domains[0]), korean);
    f.store.destroy();
  } finally { globalThis.document = saved; globalThis.EfantasLocale.setLanguage('ko'); }
});
