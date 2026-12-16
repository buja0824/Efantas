const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const DESKTOP = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');
const stepButton = require('../../deploy/ops_web/static/desktop/step-button.js');
const {create} = require('../../deploy/ops_web/static/desktop/action-notice.js');
// The real guide's next(), loaded while there is no document, so it registers no listener anywhere.
require('../../deploy/ops_web/static/desktop/assistant-guide.js');
const guideNext = globalThis.EfantasAssistantGuide.next;
const STEP_BUTTON = require.resolve('../../deploy/ops_web/static/desktop/step-button.js');

const problem = (severity, code, detail = '', target = 'photo-tasks') => ({severity, code, detail, target});

// The top bar's step strip with what paint(), the menu and its listeners touch, and a fresh copy of step-button.js
// installed on it. Every write to a node is logged; rewriting the menu replaces its buttons, and focus on a removed
// button falls to the page, as in a browser.
function stripPage({step = 'connect', problems = [], photoTasks = null} = {}) {
  const listeners = {}, byId = {}, frames = [];
  const page = {step, problems, writes: [], menuWrites: 0, notices: [], byId};
  const doc = {activeElement: null, addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    getElementById: id => byId[id] || null, querySelector: () => null};
  page.dispatch = (type, init = {}) => { const event = {type, isComposing: false, ...init}; for (const fn of listeners[type] || []) fn(event); return event; };
  class Node {
    constructor(tag, attrs = {}) {
      const classes = new Set((attrs.class || '').split(/\s+/).filter(Boolean));
      Object.assign(this, {tagName: tag, attrs: {...attrs}, children: [], parentNode: null, style: {}, props: {}, text: '', html: '', classes});
      this.classList = {add: (...names) => names.forEach(n => classes.add(n)), remove: (...names) => names.forEach(n => classes.delete(n)), contains: n => classes.has(n)};
      this.dataset = new Proxy({}, {set(target, key, value) { page.writes.push('data-' + String(key)); target[key] = String(value); return true; }});
      if (attrs.id) byId[attrs.id] = this;
    }
    get id() { return this.attrs.id || ''; }
    get textContent() { return this.text; }
    set textContent(value) { page.writes.push('text'); this.text = String(value); }
    get title() { return this.props.title ?? ''; }
    set title(value) { page.writes.push('title'); this.props.title = String(value); }
    get hidden() { return !!this.props.hidden; }
    set hidden(value) { page.writes.push('hidden'); this.props.hidden = !!value; }
    get disabled() { return !!this.props.disabled; }
    set disabled(value) { page.writes.push('disabled'); this.props.disabled = !!value; }
    get offsetWidth() { return 10; }
    get isConnected() { for (let n = this; n; n = n.parentNode) if (n === doc.body) return true; return false; }
    get innerHTML() { return this.html; }
    set innerHTML(html) {
      page.menuWrites++;
      for (const old of this.children) old.parentNode = null;
      this.children = [];
      this.html = html;
      for (const [, source] of html.matchAll(/<button([^>]*)>/g)) {
        const attrs = {};
        for (const [, name, value] of source.matchAll(/\s([\w-]+)(?:="([^"]*)")?/g)) attrs[name] = value ?? '';
        this.append(new Node('BUTTON', attrs));
      }
      if (doc.activeElement && !doc.activeElement.isConnected) doc.activeElement = doc.body;
    }
    append(...nodes) { for (const n of nodes) { n.parentNode = this; this.children.push(n); } }
    setAttribute(name, value) { page.writes.push(name); this.attrs[name] = String(value); }
    getAttribute(name) { return Object.hasOwn(this.attrs, name) ? this.attrs[name] : null; }
    hasAttribute(name) { return Object.hasOwn(this.attrs, name); }
    contains(node) { for (let n = node; n; n = n.parentNode) if (n === this) return true; return false; }
    matches(selector) {
      const one = (node, part) => part.startsWith('#') ? node.id === part.slice(1) : part.startsWith('.') ? node.classes.has(part.slice(1))
        : part.startsWith('[') ? node.hasAttribute(part.slice(1, -1)) : node.tagName === part.toUpperCase();
      return selector.split(',').some(alternative => {
        const chain = alternative.trim().split(/\s+/);
        if (!one(this, chain.pop())) return false;
        let n = this.parentNode;
        for (const part of chain.reverse()) { while (n && !one(n, part)) n = n.parentNode; if (!n) return false; n = n.parentNode; }
        return true;
      });
    }
    closest(selector) { for (let n = this; n; n = n.parentNode) if (n.matches(selector)) return n; return null; }
    querySelectorAll(selector) { return this.children.flatMap(c => [...(c.matches(selector) ? [c] : []), ...c.querySelectorAll(selector)]); }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
    focus() { if (doc.activeElement === this) return; doc.activeElement = this; page.dispatch('focusin', {target: this}); }
    getBoundingClientRect() { return {bottom: 40, right: 900}; }
  }
  doc.body = new Node('BODY');
  const strip = new Node('DIV', {id: 'step-strip'});
  page.button = new Node('BUTTON', {id: 'step-button', class: 'button secondary-button step-button'});
  for (const part of ['icon', 'current', 'label', 'title']) page.button.append(new Node('SPAN', {class: 'step-button-' + part}));
  page.toggle = new Node('BUTTON', {id: 'step-menu-toggle'});
  page.menu = new Node('DIV', {id: 'step-menu'});
  page.menu.props.hidden = true;
  strip.append(page.button, page.toggle, page.menu, new Node('SPAN', {id: 'step-status'}));
  doc.body.append(strip, new Node('TEXTAREA', {id: 'typing'}));
  page.doc = doc;
  const globals = {document: doc, innerWidth: 1000, requestAnimationFrame: fn => frames.push(fn),
    EfantasDesktop: {photoTasks: photoTasks || {assistantSnapshot: () => ({state: {}, draft: {}}), snapshot: () => ({state: {}, draft: {}})}},
    EfantasAssistantGuide: {next: photoTasks ? guideNext : () => page.step, title: s => 'Title ' + s, reveal() {}, enabled: () => false},
    EfantasWorkbenchStatus: {collect: () => ({problems: page.problems})},
    EfantasActionNotice: {snapshot: () => ({visible: false}), show: entry => page.notices.push(entry)}};
  const saved = Object.fromEntries(Object.keys(globals).map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]));
  Object.assign(globalThis, globals);
  page.cleanup = () => { for (const [name, descriptor] of Object.entries(saved)) { if (descriptor) Object.defineProperty(globalThis, name, descriptor); else delete globalThis[name]; } };
  page.flush = () => { while (frames.length) frames.shift()(); };
  delete require.cache[STEP_BUTTON];
  page.api = require(STEP_BUTTON);
  page.api.install({});
  return page;
}
const effects = page => [...page.button.classes].filter(name => name === 'step-pulse' || name === 'step-moved').sort();

test('steps before the next one are done, the chat LLM stays a separate recommended step', () => {
  const view = stepButton.model({step: 'interpret', chat: false, problems: []}, new Set());
  const states = Object.fromEntries(view.steps.map(s => [s.id, s.state]));
  assert.deepEqual(states, {connect: 'done', llm: 'optional', input: 'done', request: 'done', interpret: 'now', 'review-task': 'todo',
    plan: 'todo', prepare: 'todo', 'review-plan': 'todo', run: 'todo', results: 'todo'});
  assert.equal(view.current, 'request');
  assert.equal(view.attention, null);
  assert.equal(stepButton.model({step: 'interpret', chat: true, problems: []}, new Set()).steps.find(s => s.id === 'llm').state, 'done');
  // While waiting for an outcome the order is unknown: nothing is marked done or current.
  const waiting = stepButton.model({step: 'waiting', chat: true, problems: []}, new Set());
  assert.equal(waiting.current, null);
  assert.ok(waiting.steps.filter(s => !s.optional).every(s => s.state === 'unknown'));
});

test('an error outranks a warning, and only alerts that are turned off stop showing', () => {
  const warning = problem('warning', 'preparation', 'detector missing', 'preparation');
  const error = problem('error', 'run_error', 'out of memory', 'analysis-results');
  const muted = new Set();
  let view = stepButton.model({step: 'run', problems: [warning, error, {severity: 'info', code: 'x'}]}, muted);
  assert.equal(view.attention, error);
  assert.equal(view.open, 2);
  muted.add(stepButton.problemKey(error));
  view = stepButton.model({step: 'run', problems: [warning, error]}, muted);
  assert.equal(view.attention, warning);
  assert.equal(view.mutedCount, 1);
  // A changed problem is a new alert: the same code with new detail is not covered by the earlier mute.
  view = stepButton.model({step: 'run', problems: [problem('error', 'run_error', 'disk full', 'analysis-results')]}, muted);
  assert.equal(view.attention.detail, 'disk full');
  muted.add(stepButton.problemKey(warning));
  view = stepButton.model({step: 'run', problems: [warning, error]}, muted);
  assert.equal(view.attention, null);
  assert.equal(view.attentionKey, '');
  assert.equal(view.mutedCount, 2);
});

test('a malformed observation never throws or invents a step', () => {
  for (const input of [undefined, null, {}, {step: 7, problems: 'x'}, {step: 'unknown-step', problems: [null, 3]}]) {
    const view = stepButton.model(input, new Set());
    assert.equal(view.attention, null);
    assert.equal(view.current, null);
    assert.ok(view.steps.filter(s => !s.optional).every(s => s.state === 'unknown'));
  }
});

test('notices carry their severity and default to a warning', () => {
  const api = create({now: () => 0, setTimeout: () => 1, clearTimeout() {}});
  api.show({message: 'plain'});
  assert.equal(api.snapshot().severity, 'warning');
  api.show({message: 'failed', severity: 'error'});
  assert.equal(api.snapshot().severity, 'error');
  api.show({message: 'note', severity: 'info'});
  assert.equal(api.snapshot().severity, 'info');
  api.show({message: 'odd', severity: 'critical'});
  assert.equal(api.snapshot().severity, 'warning');
});

test('a new alert after a step change pulses without the step-change flash, and each effect ends with its animation', t => {
  const page = stripPage({step: 'connect'});
  t.after(page.cleanup);
  page.step = 'input';
  page.api.paint();
  assert.deepEqual(effects(page), ['step-moved']);
  // Both rules have the same specificity and step-moved comes later, so a leftover step-moved would stop the pulse.
  page.problems = [problem('error', 'run_error', 'out of memory', 'analysis-results')];
  page.api.paint();
  assert.deepEqual(effects(page), ['step-pulse']);
  page.dispatch('animationend', {target: page.button, animationName: 'step-attention'});
  assert.deepEqual(effects(page), []);
  page.problems = [];
  page.step = 'request';
  page.api.paint();
  assert.deepEqual(effects(page), ['step-moved']);
  page.dispatch('animationend', {target: page.button, animationName: 'step-moved'});
  assert.deepEqual(effects(page), []);
});

test('a connection without analysis permission lists getting it right after the connection, only while it is next', t => {
  const view = stepButton.model({step: 'permission', chat: true, problems: []}, new Set());
  assert.deepEqual(view.steps.slice(0, 4).map(s => s.id + ' ' + s.state), ['connect done', 'permission now', 'llm done', 'input todo']);
  assert.ok(view.steps.slice(3).every(s => s.state === 'todo'));
  assert.equal(view.current, 'connect');
  assert.ok(!stepButton.model({step: 'input', chat: true, problems: []}, new Set()).steps.some(s => s.id === 'permission'));
  // The real guide reads the permission from the live state; the strip names the connection as done and the
  // permission as next, and getting the permission is a step forward.
  let state = {connection: 'unavailable'};
  const page = stripPage({photoTasks: {assistantSnapshot: () => ({state, draft: {}}), snapshot: () => ({state, draft: {}})}});
  t.after(page.cleanup);
  page.api.paint();
  assert.equal(page.api.snapshot().step, 'connect');
  state = {connection: 'ready', write_allowed: false, can_write: false};
  page.api.paint();
  assert.equal(page.api.snapshot().step, 'permission');
  assert.equal(page.byId['step-status'].textContent, 'Moved on to the next step: Title permission');
  assert.equal(page.button.querySelector('.step-button-current').textContent, 'Done: Title connect');
  assert.equal(page.button.getAttribute('aria-label'), 'Done: Title connect. Next step: Title permission');
  state = {connection: 'ready', write_allowed: true, can_write: true};
  page.api.paint();
  assert.equal(page.byId['step-status'].textContent, 'Moved on to the next step: Title input');
  state = {connection: 'ready', write_allowed: false, can_write: false};
  page.api.paint();
  assert.equal(page.byId['step-status'].textContent, 'Next step: Title permission');
});

test('only a step further along is announced as moving on; a step back is named plainly', t => {
  const page = stripPage({step: 'request'});
  t.after(page.cleanup);
  const status = page.byId['step-status'];
  page.step = 'interpret';
  page.api.paint();
  assert.equal(status.textContent, 'Moved on to the next step: Title interpret');
  // Clearing the request text takes the step back.
  page.step = 'request';
  page.api.paint();
  assert.equal(status.textContent, 'Next step: Title request');
});

test('the line before the next step names the last finished step as done, with the menu\'s word for a finished step', t => {
  const page = stripPage({step: 'input'});
  t.after(page.cleanup);
  page.api.paint();
  const line = page.button.querySelector('.step-button-current');
  assert.equal(line.textContent, 'Done: Title connect');
  assert.equal(line.hidden, false);
  assert.equal(page.button.getAttribute('aria-label'), 'Done: Title connect. Next step: Title input');
  assert.ok(page.button.title.startsWith('Done: Title connect · Next step: Title input.'));
  // An alert takes the step's place, and before any step is finished there is no line.
  page.problems = [problem('error', 'run_error', 'out of memory', 'analysis-results')];
  page.api.paint();
  assert.equal(line.textContent, '');
  assert.equal(line.hidden, true);
  page.problems = [];
  page.step = 'connect';
  page.api.paint();
  assert.equal(line.textContent, '');
  assert.equal(line.hidden, true);
  // Each language names it with the word its menu uses for a finished step.
  const context = vm.createContext({console, Intl});
  for (const file of ['locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js'])
    vm.runInContext(fs.readFileSync(path.join(DESKTOP, file), 'utf8'), context, {filename: file});
  for (const language of ['en', 'ko']) {
    assert.equal(context.EfantasLocale.setLanguage(language), true, language);
    const done = context.EfantasLocale.t('step_button.state_done');
    assert.equal(context.EfantasLocale.t('step_button.current', {step: 'X'}).toLowerCase(), done.toLowerCase() + ': x', language);
  }
});

test('a repaint keeps the open menu and its focus when nothing changed; a changed menu gives focus back to the same control', t => {
  const page = stripPage({step: 'input', problems: [problem('error', 'run_error', 'out of memory', 'analysis-results')]});
  t.after(page.cleanup);
  page.toggle.focus();
  page.dispatch('click', {target: page.toggle});
  assert.equal(page.menu.hidden, false);
  const mute = page.menu.querySelector('[data-step-mute]');
  mute.focus();
  const written = page.menuWrites;
  page.api.paint();
  page.api.paint();
  assert.equal(page.menuWrites, written);
  assert.equal(page.doc.activeElement, mute);
  assert.ok(mute.isConnected);
  // The step list changes, so the menu is rewritten and focus goes to the new "Turn off this alert".
  page.step = 'request';
  page.api.paint();
  assert.equal(page.menuWrites, written + 1);
  const again = page.menu.querySelector('[data-step-mute]');
  assert.notEqual(again, mute);
  assert.equal(page.doc.activeElement, again);
  // A step row keeps focus by its step.
  [...page.menu.querySelectorAll('[data-step-go]')].find(el => el.getAttribute('data-step-go') === 'plan').focus();
  page.step = 'interpret';
  page.api.paint();
  assert.equal(page.doc.activeElement.getAttribute('data-step-go'), 'plan');
  assert.ok(page.doc.activeElement.isConnected);
  assert.equal(page.menu.hidden, false);
});

test('the step menu is a disclosure: plain buttons, focus back on its toggle, closed once focus leaves, Escape only from inside', t => {
  const page = stripPage({step: 'input', problems: [problem('error', 'run_error', 'out of memory', 'analysis-results')]});
  t.after(page.cleanup);
  const html = fs.readFileSync(path.join(__dirname, '../../deploy/ops_web/static/desktop/index.html'), 'utf8');
  const toggleTag = html.match(/<button id="step-menu-toggle"[^>]*>/)[0];
  assert.ok(!toggleTag.includes('aria-haspopup') && toggleTag.includes('aria-expanded="false"') && toggleTag.includes('aria-controls="step-menu"'));
  const typing = page.byId.typing;
  const open = () => { page.dispatch('click', {target: page.toggle}); assert.equal(page.menu.hidden, false); };
  page.toggle.focus();
  open();
  assert.ok(!page.menu.innerHTML.includes('role='));
  // "Turn off this alert" from the keyboard closes the menu and leaves focus on the toggle.
  const mute = page.menu.querySelector('[data-step-mute]');
  mute.focus();
  page.dispatch('click', {target: mute});
  assert.equal(page.menu.hidden, true);
  assert.equal(page.doc.activeElement, page.toggle);
  // Focus inside the strip keeps the menu open; focus that moves outside closes it and stays where it went.
  open();
  page.menu.querySelector('[data-step-go]').focus();
  assert.equal(page.menu.hidden, false);
  typing.focus();
  assert.equal(page.menu.hidden, true);
  assert.equal(page.doc.activeElement, typing);
  // Escape pressed in a field elsewhere belongs to that field.
  open();
  page.dispatch('keydown', {key: 'Escape', target: typing});
  assert.equal(page.menu.hidden, false);
  assert.equal(page.doc.activeElement, typing);
  // Inside the strip it closes the menu, but not while an input method is composing.
  page.toggle.focus();
  page.dispatch('keydown', {key: 'Escape', target: page.toggle, isComposing: true});
  assert.equal(page.menu.hidden, false);
  page.dispatch('keydown', {key: 'Escape', target: page.toggle});
  assert.equal(page.menu.hidden, true);
  assert.equal(page.doc.activeElement, page.toggle);
});

test('each unknown command outcome is an alert of its own, with its own notice', t => {
  const first = {...problem('warning', 'uncertain', '', 'activity'), ref: 'command-1'};
  const second = {...problem('warning', 'uncertain', '', 'activity'), ref: 'command-2'};
  assert.notEqual(stepButton.problemKey(first), stepButton.problemKey(second));
  assert.equal(stepButton.model({step: 'waiting', problems: [second]}, new Set([stepButton.problemKey(first)])).attention, second);
  const page = stripPage({step: 'results', problems: [first]});
  t.after(page.cleanup);
  assert.equal(page.notices.length, 1);
  page.api.mute(page.api.snapshot().attentionKey);
  page.flush();
  assert.equal(page.button.dataset.tone, 'step');
  page.problems = [second];
  page.api.paint();
  assert.equal(page.button.dataset.tone, 'warning');
  assert.equal(page.notices.length, 2);
  assert.equal(page.notices[1].key, 'step-problem:' + stepButton.problemKey(second));
});

test('a repaint reads the live state, copies the full snapshot only for the request text, and rewrites nothing unchanged', t => {
  const state = {connection: 'ready', input: {input_id: 'input-1'}, task: {task_id: 'task-1'}, task_confirmed: true,
    plan: {plan_id: 'plan-1', plan_revision: 1, readiness: {state: 'ready'}}, plan_confirmed: true,
    run: {run_id: 'run-1', state: 'running'}, images: {evidence: 'data:image/jpeg;base64,AAAA'}};
  const draft = {requestText: 'red car', changed: false, warningReviewRequired: false};
  let copies = 0;
  const photoTasks = {assistantSnapshot: () => ({state, current_stage: 'execute', draft: {changed: draft.changed, warningReviewRequired: draft.warningReviewRequired}}),
    snapshot: () => { copies++; return JSON.parse(JSON.stringify({state, draft})); }};
  const page = stripPage({photoTasks});
  t.after(page.cleanup);
  // During a run and on its results nothing needs the request text.
  assert.equal(page.api.snapshot().step, 'waiting');
  state.run = {...state.run, state: 'succeeded'};
  page.api.paint();
  assert.equal(page.api.snapshot().step, 'results');
  assert.equal(copies, 0);
  // Before a task exists the request text decides between entering and interpreting the request.
  state.task = null;
  page.api.paint();
  assert.equal(page.api.snapshot().step, 'interpret');
  draft.requestText = '';
  page.api.paint();
  assert.equal(page.api.snapshot().step, 'request');
  assert.equal(copies, 2);
  // The same values again: no node is written.
  page.writes.length = 0;
  page.api.paint();
  assert.deepEqual(page.writes, []);
});
