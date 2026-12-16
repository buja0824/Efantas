'use strict';
// A small DOM for renderer tests: HTML parsing, selectors, events with bubbling, focus, dialogs, templates and pointer
// capture, with geometry a test sets itself (node.rect = () => ({left, top, width, height}), client sizes, scroll offsets).
// It is not a browser: no layout, no styles, no network. Timers run only when the test calls flush().
const vm = require('node:vm');

const VOID = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr']);
const decode = value => String(value).replace(/&(amp|lt|gt|quot|#39);/g, (all, name) => ({ amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" }[name]));
const escapeText = value => String(value).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
const escapeAttribute = value => String(value).replace(/[&"]/g, c => ({ '&': '&amp;', '"': '&quot;' }[c]));
const camel = name => name.replace(/-([a-z])/g, (all, c) => c.toUpperCase());

function createDocument() {
  let document = null;
  class Event {
    constructor(type, init = {}) {
      Object.assign(this, init);
      this.type = type; this.bubbles = init.bubbles !== false; this.defaultPrevented = false; this.propagationStopped = false;
      this.target = null; this.currentTarget = null;
    }
    preventDefault() { this.defaultPrevented = true; }
    stopPropagation() { this.propagationStopped = true; }
  }
  class CustomEvent extends Event { constructor(type, init = {}) { super(type, init); this.detail = init.detail ?? null; } }

  class Node {
    constructor(nodeType, nodeName) { this.nodeType = nodeType; this.nodeName = nodeName; this.parentNode = null; this.childNodes = []; this.listeners = new Map(); }
    get parentElement() { return this.parentNode?.nodeType === 1 ? this.parentNode : null; }
    get isConnected() { for (let node = this; node; node = node.parentNode) if (node === document) return true; return false; }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    get nextSibling() { const rows = this.parentNode?.childNodes; return rows ? rows[rows.indexOf(this) + 1] || null : null; }
    get children() { return this.childNodes.filter(node => node.nodeType === 1); }
    get firstElementChild() { return this.children[0] || null; }
    contains(other) { for (let node = other; node; node = node.parentNode) if (node === this) return true; return false; }
    remove() {
      const parent = this.parentNode; if (!parent) return;
      if (this.contains(document.activeElement)) document.activeElement = document.body;
      parent.childNodes.splice(parent.childNodes.indexOf(this), 1); this.parentNode = null;
    }
    insertBefore(node, ref) {
      if (node instanceof Fragment) { for (const child of [...node.childNodes]) this.insertBefore(child, ref); return node; }
      node.remove();
      const at = ref ? this.childNodes.indexOf(ref) : -1;
      this.childNodes.splice(at < 0 ? this.childNodes.length : at, 0, node); node.parentNode = this;
      return node;
    }
    appendChild(node) { return this.insertBefore(node, null); }
    append(...nodes) { for (const node of nodes) this.appendChild(typeof node === 'string' ? new Text(node) : node); }
    replaceChildren(...nodes) { for (const node of [...this.childNodes]) node.remove(); this.append(...nodes); }
    replaceWith(...nodes) { const parent = this.parentNode, next = this.nextSibling; this.remove(); for (const node of nodes) parent.insertBefore(typeof node === 'string' ? new Text(node) : node, next); }
    get textContent() { return this.childNodes.map(node => node.textContent).join(''); }
    set textContent(value) { for (const node of [...this.childNodes]) node.remove(); if (String(value ?? '')) this.appendChild(new Text(value)); }
    addEventListener(type, fn) { const rows = this.listeners.get(type) || []; rows.push(fn); this.listeners.set(type, rows); }
    removeEventListener(type, fn) { const rows = this.listeners.get(type) || []; const at = rows.indexOf(fn); if (at >= 0) rows.splice(at, 1); }
    dispatchEvent(event) {
      event.target = event.target || this;
      const path = []; for (let node = this; node; node = node.parentNode) path.push(node);
      for (const node of event.bubbles ? path : [this]) {
        event.currentTarget = node;
        for (const fn of [...(node.listeners.get(event.type) || [])]) fn.call(node, event);
        if (event.propagationStopped) break;
      }
      return !event.defaultPrevented;
    }
    querySelectorAll(selector) {
      const found = [], visit = node => { for (const child of node.children) { if (child.matches(selector)) found.push(child); visit(child); } };
      visit(this); return found;
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  }
  class Text extends Node {
    constructor(value) { super(3, '#text'); this.data = String(value); }
    get nodeValue() { return this.data; }
    set nodeValue(value) { this.data = String(value); }
    get textContent() { return this.data; }
    set textContent(value) { this.data = String(value); }
    serialize() { return escapeText(this.data); }
  }
  class Fragment extends Node { constructor() { super(11, '#document-fragment'); } }

  // One compound selector: tag, #id, .class, [name], [name=value] or [name="value"].
  const PART = /([.#]?[a-zA-Z_][\w-]*)|\[([\w-]+)(?:=(?:"([^"]*)"|([^\]]*)))?\]|(\*)/g;
  function compound(node, text) {
    const parts = [...text.matchAll(PART)];
    if (parts.map(part => part[0]).join('') !== text) throw new Error('mini_dom: unsupported selector "' + text + '"');
    return parts.every(([, name, key, quoted, bare, star]) => {
      if (star) return true;
      if (name) return name[0] === '#' ? node.id === name.slice(1) : name[0] === '.' ? node.classList.contains(name.slice(1)) : node.localName === name.toLowerCase();
      const value = quoted ?? bare;
      return node.hasAttribute(key) && (value === undefined || node.getAttribute(key) === value);
    });
  }
  function matchesComplex(node, selector) {
    const tokens = selector.trim().replace(/\s*>\s*/g, ' > ').split(/\s+/);
    let index = tokens.length - 1;
    if (!compound(node, tokens[index])) return false;
    let current = node;
    while (--index >= 0) {
      const combinator = tokens[index] === '>' ? tokens[index--] : ' ', part = tokens[index];
      if (combinator === '>') { current = current.parentElement; if (!current || !compound(current, part)) return false; continue; }
      do current = current.parentElement; while (current && !compound(current, part));
      if (!current) return false;
    }
    return true;
  }

  class Element extends Node {
    constructor(tag) {
      super(1, tag.toUpperCase());
      this.localName = tag.toLowerCase(); this.tagName = this.nodeName; this.map = new Map(); this.style = {}; this.captured = new Set();
      this.scrollLeft = 0; this.scrollTop = 0; this.clientLeft = 0; this.clientTop = 0; this.clientWidth = 0; this.clientHeight = 0; this.scrollWidth = 0; this.scrollHeight = 0;
    }
    get id() { return this.getAttribute('id') || ''; }
    set id(value) { this.setAttribute('id', value); }
    get className() { return this.getAttribute('class') || ''; }
    set className(value) { this.setAttribute('class', value); }
    get classList() {
      const names = () => this.className.split(/\s+/).filter(Boolean), write = list => this.setAttribute('class', list.join(' '));
      return {
        contains: name => names().includes(name),
        add: (...list) => write([...new Set([...names(), ...list])]),
        remove: (...list) => write(names().filter(name => !list.includes(name))),
        toggle: (name, force) => { const on = force === undefined ? !names().includes(name) : !!force; if (on) write([...new Set([...names(), name])]); else write(names().filter(n => n !== name)); return on; },
      };
    }
    get dataset() {
      const node = this, data = {};
      for (const [name, value] of this.map) if (name.startsWith('data-')) data[camel(name.slice(5))] = value;
      return new Proxy(data, { set(target, key, value) { node.setAttribute('data-' + String(key).replace(/[A-Z]/g, c => '-' + c.toLowerCase()), value); return true; } });
    }
    get attributes() { return [...this.map].map(([name, value]) => ({ name, value })); }
    getAttribute(name) { return this.map.has(name) ? this.map.get(name) : null; }
    setAttribute(name, value) { this.map.set(name, String(value)); }
    removeAttribute(name) { this.map.delete(name); }
    hasAttribute(name) { return this.map.has(name); }
    toggleAttribute(name, force) { const on = force === undefined ? !this.hasAttribute(name) : !!force; if (on) this.setAttribute(name, ''); else this.removeAttribute(name); return on; }
    get hidden() { return this.hasAttribute('hidden'); }
    set hidden(value) { this.toggleAttribute('hidden', !!value); }
    get disabled() { return this.hasAttribute('disabled'); }
    set disabled(value) { this.toggleAttribute('disabled', !!value); }
    get open() { return this.hasAttribute('open'); }
    set open(value) { this.toggleAttribute('open', !!value); }
    get checked() { return this.liveChecked ?? this.hasAttribute('checked'); }
    set checked(value) { this.liveChecked = !!value; }
    get value() { return this.liveValue ?? this.getAttribute('value') ?? ''; }
    set value(value) { this.liveValue = String(value); }
    get src() { return this.getAttribute('src') || ''; }
    set src(value) { this.setAttribute('src', value); }
    get type() { return this.getAttribute('type') || ''; }
    get lang() { return this.getAttribute('lang') || ''; }
    set lang(value) { this.setAttribute('lang', value); }
    matches(selector) { return selector.split(',').some(part => matchesComplex(this, part)); }
    closest(selector) { for (let node = this; node && node.nodeType === 1; node = node.parentNode) if (node.matches(selector)) return node; return null; }
    get innerHTML() { return this.childNodes.map(node => node.serialize()).join(''); }
    set innerHTML(html) { for (const node of [...this.childNodes]) node.remove(); for (const node of parse(html)) this.appendChild(node); }
    get outerHTML() { return this.serialize(); }
    set outerHTML(html) { this.replaceWith(...parse(html)); }
    insertAdjacentHTML(where, html) {
      const nodes = parse(html);
      if (where === 'afterend') for (const node of nodes.reverse()) this.parentNode.insertBefore(node, this.nextSibling);
      else if (where === 'beforeend') for (const node of nodes) this.appendChild(node);
      else throw new Error('mini_dom: unsupported position ' + where);
    }
    serialize() {
      const attributes = [...this.map].map(([name, value]) => ' ' + name + (value === '' ? '' : '="' + escapeAttribute(value) + '"')).join('');
      return '<' + this.localName + attributes + '>' + (VOID.has(this.localName) ? '' : this.innerHTML + '</' + this.localName + '>');
    }
    focus() { if (this.isConnected) document.activeElement = this; }
    blur() { if (document.activeElement === this) document.activeElement = document.body; }
    click() { if (!this.disabled) this.dispatchEvent(new Event('click')); }
    getBoundingClientRect() {
      const box = typeof this.rect === 'function' ? this.rect() : { left: 0, top: 0, width: 0, height: 0 };
      return { ...box, x: box.left, y: box.top, right: box.left + box.width, bottom: box.top + box.height };
    }
    setPointerCapture(id) { this.captured.add(id); }
    hasPointerCapture(id) { return this.captured.has(id); }
    releasePointerCapture(id) { if (this.captured.delete(id)) this.dispatchEvent(new Event('lostpointercapture', { pointerId: id, bubbles: true })); }
    showModal() { this.setAttribute('open', ''); }
    close() { if (this.hasAttribute('open')) { this.removeAttribute('open'); this.dispatchEvent(new Event('close', { bubbles: false })); } }
  }
  class Template extends Element {
    constructor() { super('template'); this.content = new Fragment(); }
    get innerHTML() { return this.content.childNodes.map(node => node.serialize()).join(''); }
    set innerHTML(html) { this.content = new Fragment(); for (const node of parse(html)) this.content.appendChild(node); }
  }
  const create = tag => tag.toLowerCase() === 'template' ? new Template() : new Element(tag);
  function parse(html) {
    const top = [], stack = [];
    for (const m of String(html).matchAll(/<!--[\s\S]*?-->|<(\/?)([a-zA-Z][\w-]*)((?:\s+[^\s=>\/]+(?:="[^"]*")?)*)\s*(\/?)>|([^<]+)/g)) {
      if (m[0].startsWith('<!--')) continue;
      const parent = stack[stack.length - 1];
      if (m[5] !== undefined) { const text = new Text(decode(m[5])); if (parent) parent.appendChild(text); else top.push(text); continue; }
      if (m[1]) { stack.pop(); continue; }
      const node = create(m[2]);
      for (const attribute of m[3].matchAll(/([^\s=>\/]+)(?:="([^"]*)")?/g)) node.setAttribute(attribute[1].toLowerCase(), decode(attribute[2] ?? ''));
      if (parent) parent.appendChild(node); else top.push(node);
      if (!VOID.has(node.localName) && !m[4]) stack.push(node);
    }
    return top;
  }

  document = new Node(9, '#document');
  const html = create('html'), body = create('body');
  document.appendChild(html); html.appendChild(body);
  Object.assign(document, {
    body, documentElement: html, activeElement: body, Event, CustomEvent,
    createElement: create,
    getElementById: id => document.querySelector('#' + id),
    // A plain node for markup the test builds itself.
    fragment: markup => parse(markup),
  });
  html.setAttribute('lang', 'en');
  return document;
}

// A vm context with the document, timers the test flushes, and the page scripts loaded in order.
function createPage(files, read, extra = {}) {
  const document = createDocument(), timers = [];
  let nextTimer = 1;
  const context = vm.createContext({
    document, console, Intl, URL, Event: document.Event, CustomEvent: document.CustomEvent,
    setTimeout: (fn, delay = 0) => { const id = nextTimer++; timers.push({ id, fn, repeat: false, delay }); return id; },
    clearTimeout: id => { const at = timers.findIndex(row => row.id === id); if (at >= 0) timers.splice(at, 1); },
    setInterval: (fn, delay = 0) => { const id = nextTimer++; timers.push({ id, fn, repeat: true, delay }); return id; },
    clearInterval: id => { const at = timers.findIndex(row => row.id === id); if (at >= 0) timers.splice(at, 1); },
    // Observers never report: a test calls the code it wants to run (sync, a timer) itself.
    MutationObserver: class { observe() {} disconnect() {} },
    addEventListener() {}, removeEventListener() {}, innerWidth: 1440, innerHeight: 960,
    ...extra,
  });
  for (const file of files) vm.runInContext(read(file), context, { filename: file });
  // flush() runs the one-shot timers waiting now, as a turn of the event loop would; tick() runs each repeating one once.
  const flush = () => { const due = timers.filter(row => !row.repeat); for (const row of due) { const at = timers.indexOf(row); if (at >= 0) { timers.splice(at, 1); row.fn(); } } };
  const tick = () => { for (const row of timers.filter(row => row.repeat)) if (timers.includes(row)) row.fn(); };
  const event = (type, init) => new document.Event(type, init);
  return { context, document, flush, tick, event, timers };
}

module.exports = { createDocument, createPage };
