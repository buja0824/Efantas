/* Intent feedback only. Blocked controls remain blocked; help only reveals a field. */
(function(root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  function create(options = {}) {
    const doc = options.document ?? root.document;
    const later = options.setTimeout || root.setTimeout.bind(root);
    const cancel = options.clearTimeout || root.clearTimeout.bind(root);
    const now = options.now || (() => Date.now());
    let node, messageNode, actionNode, closeNode, timer, highlightTimer, highlight;
    let visible = false, message = '', key = '', callback = null, origin = null, source = 'plain', observer = null, queued = false;
    // error, warning (the default, as before) or info: its own colour, icon and title, never colour alone.
    let severity = 'warning';
    const TITLES = {warning:['notice.title', "Check this before continuing"], error:['notice.title_error', "Error · needs attention"], info:['notice.title_info', "Note"]};
    let remaining = 0, deadline = 0, generation = 0, hover = false, focused = false, destroyed = false;
    const text = (name, fallback) => root.EfantasLocale?.t(name, {}, fallback) || fallback;
    function snapshot() {
      return {visible, message, key, severity, paused:hover || focused,
        remaining:visible ? Math.max(0, hover || focused ? remaining : deadline-now()) : 0};
    }
    function labels() {
      if (!node) return;
      node.querySelector('[data-notice-title]').textContent = text(...TITLES[severity]);
      closeNode.setAttribute('aria-label', text('notice.dismiss', "Dismiss notification"));
      if (actionNode.dataset.defaultLabel === 'true') actionNode.textContent = text('notice.action', "Show what to fix");
    }
    function arm() {
      cancel(timer);
      if (!visible || hover || focused) return;
      deadline = now()+remaining;
      const receipt = generation;
      timer = later(() => { if (generation === receipt) hide(); }, remaining);
    }
    function pause(name, value) {
      const wasPaused = hover || focused;
      if (name === 'hover') hover = value; else focused = value;
      if (!visible) return;
      if (!wasPaused && (hover || focused)) { remaining = Math.max(0, deadline-now()); cancel(timer); }
      else if (wasPaused && !hover && !focused) arm();
      if (node) node.dataset.paused = hover || focused ? 'true' : 'false';
    }
    function mount() {
      if (node || !doc?.body) return;
      node = doc.getElementById('action-notice');
      if (!node) return;
      messageNode = node.querySelector('#action-notice-message');
      actionNode = node.querySelector('#action-notice-action');
      closeNode = node.querySelector('#action-notice-dismiss');
      closeNode.addEventListener('click', () => hide());
      actionNode.addEventListener('click', () => {
        const action = callback;
        hide();
        if (action) action();
      });
      node.addEventListener('pointerenter', () => pause('hover', true));
      node.addEventListener('pointerleave', () => pause('hover', false));
      node.addEventListener('focusin', () => pause('focus', true));
      node.addEventListener('focusout', event => {
        if (!node.contains(event.relatedTarget)) pause('focus', false);
      });
      node.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !event.isComposing) { event.preventDefault(); event.stopPropagation(); hide(); }
      });
      labels();
    }
    function show(value) {
      if (destroyed) return false;
      mount();
      const entry = typeof value === 'string' ? {message:value} : value || {};
      if (typeof entry.message !== 'string' || !entry.message.trim()) return false;
      cancel(timer);
      generation++;
      visible = true;
      message = entry.message.trim().slice(0,600);
      key = String(entry.key || message).slice(0,600);
      callback = typeof entry.onAction === 'function' ? entry.onAction : null;
      origin = entry.origin || doc?.activeElement || null;
      source = entry.source === 'blocked' || entry.source === 'invalid' ? entry.source : 'plain';
      severity = Object.hasOwn(TITLES, entry.severity) ? entry.severity : 'warning';
      watch();
      remaining = Number.isFinite(entry.duration) ? Math.min(60000, Math.max(500,entry.duration))
        : Math.min(12000,Math.max(7000,message.length*65));
      if (node) {
        messageNode.textContent = message;
        node.dataset.severity = severity;
        actionNode.hidden = !callback;
        actionNode.dataset.defaultLabel = entry.actionLabel ? 'false' : 'true';
        actionNode.textContent = entry.actionLabel || text('notice.action', "Show what to fix");
        node.hidden = false;
        node.style.setProperty('--notice-duration', remaining+'ms');
        // Restart one simple countdown. No repeated animation or layout polling.
        node.querySelector('[data-notice-countdown]').style.animation = 'none';
        void node.offsetWidth;
        node.querySelector('[data-notice-countdown]').style.animation = '';
        hover = node.matches(':hover'); focused = node.contains(doc.activeElement);
        node.dataset.paused = hover || focused ? 'true' : 'false';
        labels();
      }
      arm();
      return true;
    }
    // A notice raised by a blocked control or an invalid field closes by itself once its cause is gone.
    function current() {
      if (origin?.isConnected) return origin;
      if (!key || !doc?.querySelectorAll) return null;
      return [...doc.querySelectorAll('[data-blocked-key],[id]')].find(el => (el.getAttribute('data-blocked-key') || el.id) === key) || null;
    }
    function refresh() {
      queued = false;
      if (!visible || source === 'plain') return;
      const control = current();
      if (source === 'blocked' && (!control || control.getAttribute('aria-disabled') !== 'true')) hide();
      else if (source === 'invalid' && (!control || control.validity?.valid)) hide();
    }
    function queue() {
      if (queued) return;
      queued = true;
      Promise.resolve().then(refresh);
    }
    function watch() {
      observer?.disconnect(); observer = null;
      if (source === 'plain' || typeof root.MutationObserver !== 'function' || !doc?.body) return;
      observer = new root.MutationObserver(queue);
      observer.observe(doc.body, {subtree:true, childList:true, attributes:true, attributeFilter:['aria-disabled']});
    }
    function hide() {
      observer?.disconnect(); observer = null; source = 'plain';
      cancel(timer); generation++; visible = false; remaining = 0; callback = null;
      if (node) {
        const restore = node.contains(doc.activeElement);
        node.hidden = true;
        if (restore && origin?.isConnected) origin.focus?.({preventScroll:true});
      }
      hover = false; focused = false;
    }
    function focusTarget(target) {
      if (!target?.isConnected) return false;
      for (let current = target; current; current = current.parentElement) {
        if (current.tagName === 'DETAILS') current.open = true;
      }
      root.EfantasPaneNavigation?.reveal(target,{block:'center'});
      if (!target.hasAttribute('tabindex') && !target.matches('input,select,textarea,button,a[href]')) target.tabIndex = -1;
      target.focus?.({preventScroll:true});
      if(root.EfantasPaneNavigation?.highlight)return true;
      cancel(highlightTimer); highlight?.classList.remove('action-notice-target');
      highlight = target; target.classList.add('action-notice-target');
      highlightTimer = later(() => { target.classList.remove('action-notice-target'); if(highlight===target)highlight=null; },1800);
      return true;
    }
    function reveal(selector, route) {
      if (selector) {
        let target;
        try { target = doc?.querySelector(selector); } catch (_) { return false; }
        if (target) return focusTarget(target);
      }
      if (!/^#[a-z][a-z0-9-]*$/.test(route || '')) return false;
      const allowed = [...(doc?.querySelectorAll('[data-route]') || [])].some(el => el.getAttribute('data-route') === route.slice(1));
      if (!allowed) return false;
      root.location.hash = route.slice(1);
      return true;
    }
    function blockedClick(event) {
      const control = event.target?.closest?.('[data-blocked-message]');
      if (!control || control.getAttribute('aria-disabled') !== 'true') {
        if (visible && source !== 'plain' && !node?.contains(event.target) && event.target?.closest?.('button,a[href],[role="button"],[role="tab"],summary')) hide();
        return;
      }
      event.preventDefault(); event.stopImmediatePropagation();
      const selector = control.getAttribute('data-blocked-selector');
      const route = control.getAttribute('data-blocked-target');
      const label = control.getAttribute('data-blocked-action-label');
      show({message:control.getAttribute('data-blocked-message'),key:control.getAttribute('data-blocked-key') || control.id,
        origin:control,source:'blocked',actionLabel:label,onAction:selector || route ? () => reveal(selector,route) : undefined});
    }
    let invalidField = null;
    function invalid(event) {
      const field = event.target;
      if (!field?.validity) return;
      event.preventDefault();
      if (invalidField) return;
      invalidField = field;
      // A form can invalidate several fields. Explain the first missing item once.
      Promise.resolve().then(() => {
        const first = invalidField; invalidField = null;
        if (!first || destroyed) return;
        const label = (first.getAttribute('aria-label') || first.labels?.[0]?.textContent || first.getAttribute('name') || text('notice.field',"Required field")).trim().slice(0,80);
        const choose = first.matches('select,input[type="checkbox"],input[type="radio"]');
        const name = first.validity.valueMissing ? choose ? 'notice.missing_choice' : 'notice.missing_input' : 'notice.invalid_input';
        const fallback = first.validity.valueMissing ? choose ? sourceCopy("notice.missing_choice","Select an option for {field}.") : sourceCopy("notice.missing_input","Fill in {field}.") : sourceCopy("notice.invalid_input","Check the value in {field}.");
        const value = root.EfantasLocale?.t(name,{field:label},fallback) || fallback.replace('{field}',label);
        show({message:value,origin:first,source:'invalid',onAction:() => focusTarget(first)});
      });
    }
    function fieldChanged() { if (visible && source === 'invalid') queue(); }
    function routeChanged() { if (visible) hide(); }
    function destroy() {
      destroyed = true; invalidField = null;
      doc?.removeEventListener('input',fieldChanged,true);
      doc?.removeEventListener('change',fieldChanged,true);
      root.removeEventListener?.('hashchange',routeChanged);
      hide(); cancel(highlightTimer); highlight?.classList.remove('action-notice-target');
      doc?.removeEventListener('click',blockedClick,true);
      doc?.removeEventListener('invalid',invalid,true);
      doc?.removeEventListener('app-locale-changed',labels);
    }
    doc?.addEventListener('click',blockedClick,true);
    doc?.addEventListener('invalid',invalid,true);
    doc?.addEventListener('app-locale-changed',labels);
    doc?.addEventListener('input',fieldChanged,true);
    doc?.addEventListener('change',fieldChanged,true);
    root.addEventListener?.('hashchange',routeChanged);
    mount();
    return {show,hide,snapshot,reveal,destroy,refresh};
  }
  root.EfantasActionNotice = create();
  root.addEventListener?.('pagehide', () => root.EfantasActionNotice.destroy(), {once:true});
  if (typeof module !== 'undefined' && module.exports) module.exports = {create};
})(globalThis);
