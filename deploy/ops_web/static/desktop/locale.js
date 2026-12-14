/* Offline KO/EN presentation. Catalog keys only: drafts and server text are never rewritten. */
(function(root) {
  'use strict';
  const catalog = root.EfantasLocaleCatalog;
  if (!catalog || catalog.version !== 1) throw new Error('App locale catalog is missing');
  const supported = Object.keys(catalog.languages);
  // The native host passes the app language (saved, or the system language on first run) before the first
  // paint. Without a host (unit tests) the old Korean default stays.
  const hostLanguage = root.EfantasHost?.language;
  let current = supported.includes(hostLanguage) ? hostLanguage : 'ko', responseLanguage = null, serverLanguages = null;
  function tFor(language, key, values = {}, fallback = key) {
    const code = supported.includes(language) ? language : 'en';
    const rows = Object.hasOwn(catalog.messages,key) ? catalog.messages[key] : {};
    const value = rows[code] ?? rows.en ?? rows.ko ?? fallback;
    return value.replace(/\{([a-zA-Z0-9_]+)\}/g, (all,name) =>
      Object.hasOwn(values,name) ? String(values[name]) : all);
  }
  function t(key, values = {}, fallback = key) {
    return tFor(current,key,values,fallback);
  }
  function searchTerms(key, fallback = '') {
    const terms = [...supported,'en'].map(code=>tFor(code,key,{},fallback));
    terms.push(fallback);
    return [...new Set(terms.filter(value=>typeof value==='string'&&value.trim()).map(value=>value.trim()))];
  }
  function locale() { return catalog.languages[current].locale; }
  function number(value, options = {}) {
    return new Intl.NumberFormat(locale(),options).format(value);
  }
  function date(value, options = {}) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat(locale(),options).format(date);
  }
  function apply(scope = root.document) {
    if (!scope?.querySelectorAll) return;
    const elements = [...scope.querySelectorAll('[data-i18n],[data-i18n-title],[data-i18n-aria-label]')];
    if (scope.matches?.('[data-i18n],[data-i18n-title],[data-i18n-aria-label]')) elements.unshift(scope);
    for (const element of elements) {
      if (element.dataset.i18n) {
        const value = t(element.dataset.i18n);
        if (element.textContent !== value) element.textContent = value;
      }
      for (const attribute of ['title','aria-label']) {
        const key = element.getAttribute('data-i18n-'+attribute);
        if (key && element.getAttribute(attribute) !== t(key)) element.setAttribute(attribute,t(key));
      }
    }
    if (root.document?.documentElement) root.document.documentElement.lang = current;
  }
  function notify(name) {
    if (root.document && root.Event) root.document.dispatchEvent(new root.Event(name));
  }
  function setLanguage(value) {
    if (!supported.includes(value)) return false;
    if (current === value) { apply(); return true; }
    current = value;
    apply();
    notify('app-locale-changed');
    return true;
  }
  const languageTag = value => typeof value === 'string' && value.length <= 32
    && /^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}$/.test(value) && value === value.trim();
  function noteResponse(headers, notifyChange = true) {
    let value = null;
    if (headers?.get) value = headers.get('Content-Language');
    else for (const [key,entry] of Object.entries(headers || {})) {
      if (key.toLowerCase() === 'content-language') { value = entry; break; }
    }
    value = typeof value === 'string' && value.length <= 128 ? value.split(',')[0].trim() : null;
    if (!languageTag(value)) value = null;
    if (responseLanguage !== value) { responseLanguage = value; if (notifyChange) notify('server-language-changed'); }
  }
  function setServerLanguages(value, notifyChange = true) {
    let next = Array.isArray(value) && value.length > 0 && value.length <= 32
      ? value.map(entry=>typeof entry==='string'?entry:entry?.language ?? entry?.code) : null;
    if (next && (next.some(code=>!languageTag(code)) || new Set(next).size !== next.length)) next = null;
    if (JSON.stringify(next) !== JSON.stringify(serverLanguages)) {
      serverLanguages = next; if (notifyChange) notify('server-language-changed');
    }
  }
  function setServerDiagnostics(value) {
    if (!value || value.version !== 1 || !Number.isSafeInteger(value.revision) || value.revision < 0
        || value.response_language !== null && !languageTag(value.response_language)
        || value.server_languages !== null && (!Array.isArray(value.server_languages)
          || !value.server_languages.length || value.server_languages.length > 32
          || value.server_languages.some(code=>!languageTag(code))
          || new Set(value.server_languages).size !== value.server_languages.length)) return false;
    const before = JSON.stringify([responseLanguage,serverLanguages]);
    noteResponse({'Content-Language':value.response_language},false);
    setServerLanguages(value.server_languages,false);
    if (before !== JSON.stringify([responseLanguage,serverLanguages])) notify('server-language-changed');
    return true;
  }
  const api = { t, tFor, searchTerms, language:()=>current, setLanguage, apply, number, date,
    headers:()=>({'Accept-Language':current}), noteResponse, setServerLanguages, setServerDiagnostics,
    supported:()=>supported.map(code=>({code,...catalog.languages[code]})),
    diagnostics:()=>({language:current,response_language:responseLanguage,
      server_support:serverLanguages===null?null:serverLanguages.includes(current),
      coverage:catalog.languages[current].coverage,reviewed:catalog.languages[current].reviewed===true}) };
  root.EfantasLocale = api;
  root.EfantasPlatform?.replayLanguageDiagnostics?.();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root.document) {
    apply();
    // Only annotated nodes are translated. This does not replace forms or runtime state.
    const observer = new root.MutationObserver(records=> {
      for (const record of records) for (const node of record.addedNodes) if (node.nodeType===1) apply(node);
    });
    observer.observe(root.document,{childList:true,subtree:true});
    root.addEventListener?.('pagehide',()=>observer.disconnect(),{once:true});
  }
})(globalThis);
