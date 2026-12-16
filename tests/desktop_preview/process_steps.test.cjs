const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const DESKTOP = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');
const steps = require('../../deploy/ops_web/static/desktop/process-steps.js');

// The same file run with the real Korean and English catalogs, as the page loads it (no document: no listeners).
function localized(language) {
  const context = vm.createContext({console, Intl});
  for (const file of ['locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js', 'process-steps.js'])
    vm.runInContext(fs.readFileSync(path.join(DESKTOP, file), 'utf8'), context, {filename: file});
  assert.equal(context.EfantasLocale.setLanguage(language), true, language);
  return context.EfantasProcessSteps;
}

test('plan numbers the shown blocks and marks the first required or recommended block that is not done', () => {
  const planned = steps.plan([
    {level: 'required', done: true},
    null,
    {level: 'optional', done: false},
    {level: 'recommended', done: false},
    {level: 'required', done: false},
  ]);
  assert.deepEqual(planned.map(step => step && step.order), [1, null, 2, 3, 4]);
  assert.deepEqual(planned.map(step => step && step.current), [false, null, false, true, false]);
  // Every block done, or only optional ones left: nothing is marked as next.
  assert.ok(steps.plan([{level: 'required', done: true}, {level: 'optional', done: false}]).every(step => !step.current));
  // An unknown level counts as optional and is never the next block.
  const unknown = steps.plan([{level: 'urgent', done: false}])[0];
  assert.equal(unknown.level, 'optional');
  assert.equal(unknown.current, false);
  // The input is not changed.
  const input = [{level: 'required', done: false}];
  steps.plan(input);
  assert.deepEqual(input, [{level: 'required', done: false}]);
});

test('a head draws order and level at the left, the title, and the done mark at the right end', () => {
  const [step] = steps.plan([{level: 'required', done: false}]);
  const html = steps.head(step, '<h4>Camera</h4>');
  const order = html.indexOf('class="ps-order"'), level = html.indexOf('data-ps-icon="required"');
  const title = html.indexOf('<h4>Camera</h4>'), mark = html.indexOf('data-ps-icon="todo"');
  assert.ok(order >= 0 && order < level && level < title && title < mark, html);
  assert.match(html, /<span class="ps-sr">Step 1 · Required · Not done · do this next<\/span>/);
  // Icons are hidden from screen readers; their words are in the hidden line instead.
  assert.equal((html.match(/class="ps-icon"[^>]*aria-hidden="true"/g) || []).length, 2);
  // Each icon explains itself.
  assert.match(html, /data-ps-tip="Required: finish this block to move on\."/);
  assert.match(html, /data-ps-tip="Not done yet\."/);
  assert.match(html, /data-ps-tip="Suggested order: step 1\. Do this one next\."/);
});

test('done, not done and no mark are drawn differently, and notes are escaped', () => {
  const done = steps.head({level: 'optional', done: true, order: 2, note: 'Region <b>set</b>'});
  assert.match(done, /data-ps-icon="done"/);
  assert.match(done, /data-ps-tip="Done: this block is finished\. Region &lt;b&gt;set&lt;\/b&gt;"/);
  const optional = steps.head({level: 'optional', done: false, order: 3});
  assert.match(optional, /data-ps-tip="Not done: this block is optional, so you can leave it\."/);
  const none = steps.head({level: 'recommended', done: null});
  assert.doesNotMatch(none, /data-ps-icon="(done|todo)"/);
  assert.doesNotMatch(none, /class="ps-order"/);
  assert.match(none, /data-ps-icon="recommended"/);
});

test('a block carries its level, state and current mark for its frame', () => {
  const html = steps.block({level: 'required', done: false, order: 1, current: true}, '<h4>A</h4>', '<p>body</p>', {className: 'x-panel', extra: ' data-key="k"'});
  assert.match(html, /^<section class="ps-block x-panel" data-ps-level="required" data-ps-state="todo" data-ps-current="true" data-key="k">/);
  assert.match(html, /<div class="ps-body"><p>body<\/p><\/div><\/section>$/);
  assert.match(steps.block({level: 'optional', done: true}, '', '', {tag: 'div'}), /^<div class="ps-block" data-ps-level="optional" data-ps-state="done">/);
  // A tag name that is not plain letters falls back to a section.
  assert.match(steps.block({level: 'optional'}, '', '', {tag: 'div onclick=x'}), /^<section /);
});

test('Korean and English name the levels and states with their own catalog words', () => {
  const ko = localized('ko'), en = localized('en');
  const word = (api, key, values) => api === ko ? koT(key, values) : enT(key, values);
  const step = {level: 'recommended', done: false, order: 2, current: true};
  for (const api of [ko, en]) {
    assert.equal(api.spoken(step), [word(api, 'spoken.order', {order: 2}), word(api, 'level.recommended'), word(api, 'state.todo'), word(api, 'spoken.current')].join(' · '));
    assert.equal(api.orderTip({order: 3, current: true}), word(api, 'tip.order', {order: 3}) + ' ' + word(api, 'tip.current'));
    assert.equal(api.stateTip({level: 'required', done: true}), word(api, 'tip.done'));
    // Each level's explanation starts with that level's own name.
    for (const level of ['required', 'recommended', 'optional'])
      assert.ok(api.levelTip(level).startsWith(word(api, 'level.' + level) + ':'), level);
  }
  // The Korean words come from the Korean catalog (Hangul), not the English fallbacks.
  assert.match(ko.spoken(step), new RegExp('[\\uAC00-\\uD7A3]'));
  assert.notEqual(ko.spoken(step), en.spoken(step));
  assert.equal(en.spoken(step), 'Step 2 · Recommended · Not done · do this next');
});

// The catalogs' own words, read the same way the page reads them.
function catalogWord(language) {
  const context = vm.createContext({console, Intl});
  for (const file of ['locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js'])
    vm.runInContext(fs.readFileSync(path.join(DESKTOP, file), 'utf8'), context, {filename: file});
  context.EfantasLocale.setLanguage(language);
  return (key, values = {}) => {
    const value = context.EfantasLocale.t('process_step.' + key, values, '');
    assert.ok(value, language + ' has process_step.' + key);
    return value;
  };
}
const koT = catalogWord('ko'), enT = catalogWord('en');

test('the colour aliases that read theme tokens sit on body, where the theme sets those tokens', () => {
  // workbench-shell.css sets the --wb-* tokens on body (and on body[data-workbench-theme=dark]). An alias declared on
  // :root resolves there to its light fallback, and every block keeps that colour in the dark theme.
  const css = fs.readFileSync(path.join(DESKTOP, 'process-steps.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(match => ({selector: match[1].trim(), body: match[2]}));
  const aliases = rules.filter(rule => /--ps-[\w-]+\s*:[^;]*var\(--wb-/.test(rule.body));
  assert.ok(aliases.length > 0, 'aliases found');
  for (const rule of aliases) assert.match(rule.selector, /^body(\[[^\]]+\])?$/, rule.selector);
  const shell = fs.readFileSync(path.join(DESKTOP, 'workbench-shell.css'), 'utf8');
  for (const token of ['--wb-success', '--wb-muted', '--wb-brand'])
    assert.match(shell, new RegExp('body\\[data-workbench-theme=dark\\]\\{[^}]*' + token + ':'), token);
});
