'use strict';
// A snapshot refresh keeps the keyboard focus where the reader left it: the DOM patch moves a kept node back into place
// when an earlier sibling (a status notice) goes away, and the browser blurs a node it moves.
const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const desktop = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');

function fakeDocument() {
  // focusCalls · focusOptions: what patch() asked for. onfocuslost: a page's blur/focusout handler, which the browser runs
  // inside the move, before the node is taken out.
  const document = { activeElement: null, focusCalls: 0, focusOptions: null, onfocuslost: null };
  // What Chromium throws when a blur handler took out the node being moved or removed, or the node it was to go before.
  const notFound = message => Object.assign(new Error(message), { name: 'NotFoundError' });
  class Node {
    constructor(nodeType, nodeName) { this.nodeType = nodeType; this.nodeName = nodeName; this.parentNode = null; this.childNodes = []; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    get isConnected() { let node = this; while (node.parentNode) node = node.parentNode; return node === document.body; }
    contains(other) { for (let node = other; node; node = node.parentNode) if (node === this) return true; return false; }
    detach() {
      // As in the browser: taking the focused node (or its container) out of the document blurs it, and the blur
      // handlers run first. If one took this node out (or moved it), the removal stops with a NotFoundError.
      const parent = this.parentNode;
      if (!parent) return;
      if (this.contains(document.activeElement)) {
        const lost = document.activeElement;
        document.activeElement = document.body;
        document.onfocuslost?.(lost);
        if (this.parentNode !== parent) throw notFound('The node to be removed is no longer a child of this node.');
      }
      parent.childNodes.splice(parent.childNodes.indexOf(this), 1); this.parentNode = null;
    }
    remove() { this.detach(); }
    insertBefore(node, ref) {
      node.detach();
      if (ref && ref.parentNode !== this) throw notFound('The node before which the new node is to be inserted is not a child of this node.');
      const at = ref ? this.childNodes.indexOf(ref) : -1;
      this.childNodes.splice(at < 0 ? this.childNodes.length : at, 0, node); node.parentNode = this;
      return node;
    }
    appendChild(node) { return this.insertBefore(node, null); }
  }
  class Text extends Node {
    constructor(value) { super(3, '#text'); this.nodeValue = value; }
    cloneNode() { return new Text(this.nodeValue); }
  }
  class Element extends Node {
    constructor(tag, attributes = {}) { super(1, tag.toUpperCase()); this.tagName = this.nodeName; this.map = new Map(Object.entries(attributes)); }
    get id() { return this.map.get('id') || ''; }
    get attributes() { return [...this.map].map(([name, value]) => ({ name, value })); }
    get classList() { return { contains: name => (this.map.get('class') || '').split(/\s+/).includes(name) }; }
    hasAttribute(name) { return this.map.has(name); }
    getAttribute(name) { return this.map.has(name) ? this.map.get(name) : null; }
    setAttribute(name, value) { this.map.set(name, String(value)); }
    removeAttribute(name) { this.map.delete(name); }
    focus(options) {
      // As in the browser: a node outside the document does not take the focus.
      document.focusCalls += 1; document.focusOptions = options || null;
      if (this.isConnected) document.activeElement = this;
    }
    cloneNode(deep) {
      const copy = new Element(this.tagName, Object.fromEntries(this.map));
      if (deep) for (const child of this.childNodes) copy.appendChild(child.cloneNode(true));
      return copy;
    }
  }
  document.body = new Element('body');
  document.activeElement = document.body;
  document.element = (tag, attributes, ...children) => {
    const node = new Element(tag, attributes);
    for (const child of children) node.appendChild(typeof child === 'string' ? new Text(child) : child);
    return node;
  };
  document.querySelectorAll = () => [];
  document.querySelector = () => null;
  document.addEventListener = () => {};
  document.dispatchEvent = () => {};
  document.documentElement = { lang: 'en' };
  return document;
}

function harness() {
  const document = fakeDocument();
  const context = vm.createContext({ document, Event: class { constructor(type) { this.type = type; } },
    MutationObserver: class { observe() {} disconnect() {} } });
  vm.runInContext(fs.readFileSync(path.join(desktop, 'api-view.js'), 'utf8'), context, { filename: 'api-view.js' });
  return { document, patch: context.EfantasApiView.patch };
}

test('a focused panel moved back into place keeps the focus', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('div', { class: 'notice' }, 'Checking the connection'));
  const detail = main.appendChild(d.element('section', { 'data-key': 'model-detail', 'data-role-focus': 'true', tabindex: '-1' }, 'Model'));
  detail.focus(); d.focusCalls = 0;
  const fresh = d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model, refreshed'));
  patch(main, fresh);
  assert.equal(main.childNodes.length, 1);
  assert.equal(main.childNodes[0], detail, 'the same node is kept');
  assert.equal(detail.getAttribute('data-role-focus'), 'true');
  assert.equal(d.activeElement, detail, 'the focus is back on the panel');
  assert.equal(d.focusOptions?.preventScroll, true, 'giving the focus back does not scroll the pane');
});

test('a focused control inside a moved container keeps the focus', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('p', {}, 'Server not connected'));
  const button = d.element('button', { 'data-key': 'go' }, 'Go');
  main.appendChild(d.element('div', { id: 'steps' }, button));
  button.focus(); d.focusOptions = null;
  patch(main, d.element('template', {}, d.element('div', { id: 'steps' }, d.element('button', { 'data-key': 'go' }, 'Go'))));
  assert.equal(d.activeElement, button);
  assert.equal(d.focusOptions?.preventScroll, true, 'giving the focus back does not scroll the pane');
});

test('the focus goes back once the whole refresh is done, not in the middle of it', () => {
  // Focusing lays the page out; on a half-patched page the browser's scroll anchoring would move a scroll container.
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('div', { class: 'notice' }, 'Checking the connection'));
  const detail = main.appendChild(d.element('section', { 'data-key': 'model-detail' }, 'Model'));
  main.appendChild(d.element('div', {}, 'Old note'));
  main.appendChild(d.element('div', {}, 'Older note'));
  detail.focus();
  const seen = [], focus = detail.focus.bind(detail);
  detail.focus = options => { seen.push(main.childNodes.length); focus(options); };
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model'), d.element('p', {}, 'New note')));
  assert.equal(main.childNodes.length, 2);
  assert.deepEqual(seen, [2], 'one focus call, after the old nodes are gone');
  assert.equal(d.activeElement, detail);
});

test('a focused field moved back into place keeps what the reader typed', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('p', {}, 'Server not connected'));
  const field = d.element('input', { 'data-key': 'name' });
  field.value = 'typed by the reader';
  main.appendChild(d.element('div', { id: 'form' }, field));
  field.focus();
  const fresh = d.element('input', { 'data-key': 'name' });
  fresh.value = '';
  patch(main, d.element('template', {}, d.element('div', { id: 'form' }, fresh)));
  assert.equal(main.childNodes[0].childNodes[0], field, 'the same field is kept');
  assert.equal(field.value, 'typed by the reader', 'its value is the reader\'s, not the snapshot\'s, while the focus is away');
  assert.equal(d.activeElement, field);
});

test('a focused control the refresh takes out of a moved container is not given the focus', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('p', {}, 'Server not connected'));
  const button = d.element('button', {}, 'Go');
  main.appendChild(d.element('div', { id: 'steps' }, button));
  button.focus(); d.focusCalls = 0;
  patch(main, d.element('template', {}, d.element('div', { id: 'steps' }, d.element('span', {}, 'Done'))));
  assert.equal(button.isConnected, false, 'the snapshot no longer has it');
  assert.equal(d.activeElement, d.body);
  assert.equal(d.focusCalls, 0, 'no focus call for a node the same refresh took out');
});

test('a later refresh does not give the focus back again', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('div', { class: 'notice' }, 'Checking the connection'));
  const detail = main.appendChild(d.element('section', { 'data-key': 'model-detail' }, 'Model'));
  detail.focus();
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model')));
  assert.equal(d.activeElement, detail);
  d.activeElement = d.body; d.focusCalls = 0;           // the reader moves on (a click on the page)
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model, refreshed')));
  assert.equal(d.activeElement, d.body, 'the focus stays where the reader left it');
  assert.equal(d.focusCalls, 0);
});

test('a patch a blur handler runs inside the refresh gives its own focus back, and the handler\'s choice stands', () => {
  const { document: d, patch } = harness();
  const side = d.body.appendChild(d.element('aside'));
  side.appendChild(d.element('p', {}, 'Side note'));
  const other = side.appendChild(d.element('button', { 'data-key': 'other' }, 'Other'));
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('div', { class: 'notice' }, 'Checking the connection'));
  const detail = main.appendChild(d.element('section', { 'data-key': 'model-detail' }, 'Model'));
  detail.focus();
  d.onfocuslost = () => {                                  // the handler sends the focus to the side pane and refreshes that pane
    d.onfocuslost = null;
    other.focus();
    patch(side, d.element('template', {}, d.element('button', { 'data-key': 'other' }, 'Other')));
  };
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model')));
  assert.equal(main.childNodes[0], detail);
  assert.equal(side.childNodes[0], other, 'the side pane is refreshed');
  assert.equal(d.activeElement, other, 'the focus the handler chose');
});

test('a refresh that moves nothing does not touch the focus', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  const detail = main.appendChild(d.element('section', { 'data-key': 'model-detail' }, 'Model'));
  detail.focus(); d.focusCalls = 0;
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model, refreshed')));
  assert.equal(d.activeElement, detail);
  assert.equal(d.focusCalls, 0, 'no focus call when nothing moved');
});

test('a focused node the refresh removes is not given the focus back', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  const gone = main.appendChild(d.element('section', { 'data-key': 'old' }, 'Old'));
  gone.focus();
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'new' }, 'New')));
  assert.equal(gone.isConnected, false);
  assert.equal(d.activeElement, d.body, 'a removed node does not take the focus');
});

test('a blur handler that sends the focus elsewhere during the move keeps its choice', () => {
  const { document: d, patch } = harness();
  const elsewhere = d.body.appendChild(d.element('button', { id: 'elsewhere' }, 'Back'));
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('div', { class: 'notice' }, 'Checking the connection'));
  const detail = main.appendChild(d.element('section', { 'data-key': 'model-detail', 'data-role-focus': 'true', tabindex: '-1' }, 'Model'));
  detail.focus();
  d.onfocuslost = () => elsewhere.focus();
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'model-detail' }, 'Model, refreshed')));
  assert.equal(d.activeElement, elsewhere, 'the focus stays where the handler put it');
});

test('a focused control a blur handler removes during the move is not given the focus', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('p', {}, 'Server not connected'));
  const button = d.element('button', { 'data-key': 'go' }, 'Go');
  main.appendChild(d.element('div', { id: 'steps' }, button));
  button.focus(); d.focusCalls = 0;
  d.onfocuslost = lost => lost.remove();
  patch(main, d.element('template', {}, d.element('div', { id: 'steps' }, d.element('span', {}, 'Done'))));
  assert.equal(d.activeElement, d.body);
  assert.equal(d.focusCalls, 0, 'no focus call for a node that left the document');
});

test('a blur handler that takes the moved node out does not stop the refresh', () => {
  // The browser stops the move with a NotFoundError. The snapshot still has the node: it is put in place, without the focus.
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  main.appendChild(d.element('p', {}, 'Server not connected'));
  const steps = main.appendChild(d.element('div', { id: 'steps' }, d.element('button', { 'data-key': 'go' }, 'Go')));
  steps.childNodes[0].focus(); d.focusCalls = 0;
  d.onfocuslost = () => steps.remove();
  patch(main, d.element('template', {}, d.element('div', { id: 'steps' }, d.element('button', { 'data-key': 'go' }, 'Go'))));
  assert.equal(main.childNodes.length, 1, 'the notice is gone');
  assert.equal(main.childNodes[0], steps, 'the node is in place');
  assert.equal(d.activeElement, d.body);
  assert.equal(d.focusCalls, 0, 'a move a handler stopped does not give the focus back');
});

test('a blur handler that takes out the node the moved one goes before does not stop the refresh', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  const notice = main.appendChild(d.element('p', {}, 'Server not connected'));
  const steps = main.appendChild(d.element('div', { id: 'steps' }, d.element('button', { 'data-key': 'go' }, 'Go')));
  steps.childNodes[0].focus(); d.focusCalls = 0;
  d.onfocuslost = () => notice.remove();
  patch(main, d.element('template', {}, d.element('div', { id: 'steps' }, d.element('button', { 'data-key': 'go' }, 'Go'))));
  assert.equal(main.childNodes.length, 1);
  assert.equal(main.childNodes[0], steps, 'the node is in place');
  assert.equal(d.focusCalls, 0, 'a move a handler stopped does not give the focus back');
});

test('a blur handler that takes out a node the refresh removes does not stop the refresh', () => {
  const { document: d, patch } = harness();
  const main = d.body.appendChild(d.element('main'));
  const kept = main.appendChild(d.element('section', { 'data-key': 'kept' }, 'Kept'));
  const old = main.appendChild(d.element('div', { 'data-key': 'old' }, d.element('button', {}, 'Old')));
  old.childNodes[0].focus();
  d.onfocuslost = () => old.remove();
  patch(main, d.element('template', {}, d.element('section', { 'data-key': 'kept' }, 'Kept')));
  assert.equal(main.childNodes.length, 1);
  assert.equal(main.childNodes[0], kept);
  assert.equal(old.isConnected, false, 'the node is gone, as the snapshot asks');
});
