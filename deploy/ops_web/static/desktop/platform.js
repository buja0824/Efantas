/* Host boundary: UI never imports Python, runs commands, or knows OS paths. */
(function (root) {
  'use strict';
  const namespace = 'efantas.desktop.preview.v1.';
  const memory = new Map();
  let languageDiagnostics = null;
  const languageTag = value => typeof value === 'string' && value.length <= 32
    && /^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}$/.test(value) && value === value.trim();
  function receiveLanguageDiagnostics(raw) {
    if (typeof raw !== 'string' || raw.length > 4096) return;
    let value;
    try { value = JSON.parse(raw); } catch (_) { return; }
    if (!value || value.version !== 1 || !Number.isSafeInteger(value.revision) || value.revision < 0
        || value.response_language !== null && !languageTag(value.response_language)
        || value.server_languages !== null && (!Array.isArray(value.server_languages)
          || !value.server_languages.length || value.server_languages.length > 32
          || value.server_languages.some(code => !languageTag(code))
          || new Set(value.server_languages).size !== value.server_languages.length)
        || languageDiagnostics && value.revision <= languageDiagnostics.revision) return;
    // Retain only bounded tags and a local ordering counter, never response
    // headers, server addresses, task data or user input from a native object.
    languageDiagnostics = {version:1,revision:value.revision,response_language:value.response_language,
      server_languages:value.server_languages === null ? null : [...value.server_languages]};
    root.EfantasPlatform.replayLanguageDiagnostics();
  }
  root.EfantasPlatform = {
    replayLanguageDiagnostics() {
      if (languageDiagnostics) root.EfantasLocale?.setServerDiagnostics?.(languageDiagnostics);
    },
    preferences: {
      // Drafts need durable storage errors instead of the optional memory fallback.
      getStored(key) {
        const value = root.localStorage.getItem(namespace + key);
        return value === null ? null : JSON.parse(value);
      },
      setStored(key, value) {
        root.localStorage.setItem(namespace + key, JSON.stringify(value));
        memory.set(key, value);
      },
      get(key, fallback) {
        try { const value = root.localStorage.getItem(namespace + key); return value === null ? fallback : JSON.parse(value); }
        catch (_) { return memory.has(key) ? memory.get(key) : fallback; }
      },
      set(key, value) {
        memory.set(key, value);
        try { root.localStorage.setItem(namespace + key, JSON.stringify(value)); } catch (_) { /* private/off-record host */ }
      },
    },
    saveResult(result) {
      const { image, ...savedResult } = result;
      const api = root.EfantasHost?.mode === 'api';
      const document = { format: api ? 'efantas-api-result-v1' : 'efantas-preview-result-v1', sample: result.sample === true,
        exported_at: new Date().toISOString(), ...(api ? { source: { kind: 'ops-api', origin: root.EfantasHost.storageOrigin || root.EfantasHost.origin } } : {}), result: savedResult };
      const blob = new Blob([JSON.stringify(document, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const anchor = root.document.createElement('a');
      anchor.href = url;
      anchor.download = (result.sample ? 'efantas-sample-' : 'efantas-result-') + String(result.id).replace(/[^a-zA-Z0-9_-]/g, '') + '.json';
      root.document.body.append(anchor);
      anchor.click();
      anchor.remove();
      // A desktop host handles downloadRequested with the native save dialog.
      root.setTimeout(() => URL.revokeObjectURL(url), 30000);
    },
  };
  root.EfantasPlatform.ready = root.qt?.webChannelTransport && root.QWebChannel
    ? new Promise(resolve => new root.QWebChannel(root.qt.webChannelTransport, channel => {
      root.EfantasPlatform.compatibilityApi = channel.objects.compatibilityApi || null;
      root.EfantasPlatform.lifecycleApi = channel.objects.lifecycleApi || null;
      root.EfantasPlatform.serverTools = channel.objects.serverTools || null;
      root.EfantasPlatform.taskDocuments = channel.objects.taskDocuments || null;
      root.EfantasPlatform.photoTasks = channel.objects.photoTasks || null;
      const photo = root.EfantasPlatform.photoTasks;
      if (photo?.languageDiagnosticsChanged?.connect && typeof photo.getLanguageDiagnostics === 'function') {
        photo.languageDiagnosticsChanged.connect(receiveLanguageDiagnostics);
        // Attach first, then replay: a response arriving while QWebChannel is
        // initialized must not leave the settings page permanently unknown.
        photo.getLanguageDiagnostics(receiveLanguageDiagnostics);
      }
      root.EfantasPlatform.appCapture = channel.objects.appCapture || null;
      root.EfantasPlatform.taskExtensions = channel.objects.taskExtensions || null;
      root.EfantasPlatform.firstSetup = channel.objects.firstSetup || null;
      root.EfantasPlatform.localLlm = channel.objects.localLlm || null;
      root.EfantasPlatform.assistantApi = channel.objects.assistantApi || null;
      root.EfantasPlatform.setupFlow = channel.objects.setupFlow || null;
      root.EfantasPlatform.connectionApi = channel.objects.connectionApi || null;
      root.EfantasPlatform.searchInsights = channel.objects.searchInsights || null;
      root.EfantasPlatform.sllmApi = channel.objects.sllmApi || null;
      root.EfantasPlatform.settingsApi = channel.objects.settingsApi || null;
      root.EfantasPlatform.windowChrome = channel.objects.windowChrome || null;
      root.EfantasPlatform.modelDiscovery = channel.objects.modelDiscovery || null;
      root.EfantasPlatform.promptFlow = channel.objects.promptFlow || null;
      root.EfantasPlatform.screenCapture = channel.objects.screenCapture || null;
      root.EfantasPlatform.sourcePicker = channel.objects.sourcePicker || null;
      root.EfantasPlatform.monitorApi = channel.objects.monitorApi || null;
      root.EfantasPlatform.feedbackApi = channel.objects.feedbackApi || null;
      root.EfantasPlatform.registrationApi = channel.objects.registrationApi || null;
      root.EfantasPlatform.registrationControl = root.EfantasPlatform.registrationApi?.canRegister ? root.EfantasPlatform.registrationApi : null;
      root.EfantasPlatform.promotionControl = channel.objects.promotionControl || null;
      root.EfantasPlatform.chainControl = channel.objects.chainControl?.allowConfiguration ? channel.objects.chainControl : null;
      root.EfantasPlatform.deployControl = channel.objects.chainControl?.allowModelDeploy ? channel.objects.chainControl : null;
      root.EfantasPlatform.commandTracker = channel.objects.chainControl || null;
      root.EfantasPlatform.searchControl = channel.objects.chainControl?.allowSearch ? channel.objects.chainControl : null;
      root.EfantasPlatform.stopControl = channel.objects.chainControl?.allowStop ? channel.objects.chainControl : null;
      root.EfantasPlatform.restartControl = channel.objects.chainControl?.allowRestart ? channel.objects.chainControl : null;
      root.EfantasPlatform.configRestore = channel.objects.chainControl?.allowRestore ? channel.objects.chainControl : null;
      root.EfantasPlatform.restoreControl = channel.objects.restoreControl || null;
      root.EfantasPlatform.sampleControl = channel.objects.sampleControl || null;
      resolve(channel.objects.readApi);
    }))
    : Promise.resolve(null);
})(globalThis);
