/* Shared presentation for the retained operations pages. Server and draft text stay untouched. */
(function(root) {
  'use strict';
  const locale = root.EfantasLocale;
  if (!locale) return;                                // no language engine (an older app's tab may not load it): the pages keep their English source text
  const storageKey = 'efantas_ops_language';
  let saved = null;
  try { saved = root.localStorage?.getItem(storageKey); } catch (_) {}
  if (saved === 'ko' || saved === 'en') locale.setLanguage(saved);
  function text(key, fallback) { return locale.t(key, {}, fallback); }
  function apply(scope = root.document) {
    if (!scope) return;
    const doc = scope.ownerDocument || scope;
    if (doc.createTreeWalker && root.NodeFilter) {
      const walker = doc.createTreeWalker(scope, root.NodeFilter.SHOW_COMMENT);
      let comment;
      while ((comment = walker.nextNode())) {
        if (!comment.data.startsWith('ops-i18n:')) continue;
        const node = comment.nextSibling;
        if (node?.nodeType === 3) node.nodeValue = text(comment.data.slice(9), node.nodeValue);
      }
    }
    for (const element of scope.querySelectorAll?.('[data-ops-i18n],[data-ops-i18n-placeholder],[data-ops-i18n-title],[data-ops-i18n-alt],[data-ops-i18n-value]') || []) {
      const key = element.getAttribute('data-ops-i18n');
      if (key) element.textContent = text(key, element.textContent);
      for (const attribute of ['placeholder','title','alt','value']) {
        const name = element.getAttribute('data-ops-i18n-'+attribute);
        if (name) element.setAttribute(attribute, text(name, element.getAttribute(attribute)));
      }
    }
    const select = doc.getElementById?.('ops-language');
    if (select) {
      select.value = locale.language();
      select.setAttribute('aria-label', text('p5.ops.language', 'Language'));
      for (const option of select.options) {
        const language = locale.supported().find(item => item.code === option.value);
        if (language) option.textContent = language.label;
      }
    }
  }
  function choose(value) {
    if (!['en','ko'].includes(value)) return false;
    try { root.localStorage?.setItem(storageKey, value); } catch (_) {}
    locale.setLanguage(value);
    apply();
    return true;
  }
  function ready() {
    apply();
    root.document.getElementById('ops-language')?.addEventListener('change', event => choose(event.target.value));
  }
  root.EfantasOpsLocale = {text, apply, choose, language:locale.language};
  root.document?.addEventListener('app-locale-changed', () => apply());
  if (root.document?.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', ready, {once:true});
  else if (root.document) ready();
  if (typeof module !== 'undefined' && module.exports) module.exports = root.EfantasOpsLocale;
})(globalThis);
