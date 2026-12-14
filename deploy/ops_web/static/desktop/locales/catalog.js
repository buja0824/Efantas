/* Assemble the offline language files without fetching or evaluating any text. */
(function(root) {
  'use strict';
  // CommonJS callers use the same fixed local data files as the browser scripts.
  if (typeof module !== 'undefined' && module.exports && typeof require === 'function') {
    require('./en.js');
    require('./ko.js');
  }

  const supported = ['ko', 'en'];
  const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value)
    && (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null);
  function read(code) {
    const value = root['EfantasLocale_' + code];
    if (!isRecord(value) || value.version !== 1 || value.language !== code
        || Object.keys(value).some(key=>!['version','language','metadata','messages',...(code==='ko'?['legacy']:[])].includes(key))
        || !isRecord(value.metadata) || !isRecord(value.messages)) {
      throw new Error('Invalid or missing app locale data: ' + code);
    }
    const metadata = value.metadata;
    if (typeof metadata.label !== 'string' || !metadata.label.trim()
        || Object.keys(metadata).some(key=>!['label','locale','coverage','reviewed','attribution'].includes(key))
        || typeof metadata.locale !== 'string' || !metadata.locale.trim()
        || typeof metadata.coverage !== 'string' || !metadata.coverage.trim()
        || typeof metadata.reviewed !== 'boolean'
        || Object.hasOwn(metadata, 'attribution') && typeof metadata.attribution !== 'string') {
      throw new Error('Invalid app locale metadata: ' + code);
    }
    for (const [key, text] of Object.entries(value.messages)) {
      if (!key.trim() || key !== key.trim() || ['__proto__','constructor','prototype'].includes(key)
          || typeof text !== 'string' || !text.trim()) {
        throw new Error('Invalid app locale message: ' + code + ':' + key);
      }
    }
    // Historical wire text is fixed Korean source data, never UI translation.
    // No functions, markup evaluation, fallback language, or interpolation.
    if (Object.hasOwn(value, 'legacy')) {
      if (!isRecord(value.legacy) || Object.entries(value.legacy).some(([key, text])=>
        !/^[a-z][a-z0-9_.]*$/.test(key) || ['__proto__','constructor','prototype'].includes(key)
        || typeof text !== 'string' || !text.trim())) {
        throw new Error('Invalid app legacy source data: ' + code);
      }
    }
    return value;
  }
  const sources = {en:read('en'), ko:read('ko')};
  if (!Object.keys(sources.en.messages).length) throw new Error('English app locale source is empty');
  for (const key of Object.keys(sources.ko.messages)) {
    if (!Object.hasOwn(sources.en.messages, key)) throw new Error('App locale key is absent from English source: ' + key);
  }
  const languages = Object.fromEntries(supported.map(code=>[code,{...sources[code].metadata}]));
  const messages = Object.fromEntries(Object.entries(sources.en.messages).map(([key, text])=>[
    key, {...(Object.hasOwn(sources.ko.messages, key) ? {ko:sources.ko.messages[key]} : {}), en:text}
  ]));
  const catalog = {version:1, sourceLanguage:'en', languages, messages};
  // Publish only after all files validate; consumers keep the established interface.
  root.EfantasLocaleCatalog = catalog;
  root.EfantasLegacyKorean = Object.freeze({...sources.ko.legacy});
  if (typeof module !== 'undefined' && module.exports) module.exports = catalog;
})(globalThis);
