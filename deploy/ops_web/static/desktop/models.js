/* Model library and configured chain. One device GET; selecting a card never deploys it. */
(function (root) {
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('device_models.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const copy = value => JSON.parse(JSON.stringify(value));
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function text(value) {
    if (value == null) return '';
    if (typeof value !== 'string') throw Error('Expected text');
    return value;
  }
  function bool(value) {
    if (value == null) return null;
    if (typeof value !== 'boolean') throw Error('Expected boolean');
    return value;
  }
  function unique(items, field) {
    if (items.some(item => !item[field]) || new Set(items.map(item => item[field])).size !== items.length) throw Error('Missing or duplicate identifier');
    return items;
  }
  function strings(value) {
    if (!Array.isArray(value) || !value.every(item => typeof item === 'string')) throw Error('Invalid string list');
    return [...value];
  }
  function extensions(card) {
    try {
      const targets = !Object.hasOwn(card, 'targets') ? undefined : card.targets === null ? null
        : object(card.targets) ? Object.entries(card.targets).map(([id, classes]) => ({ id, classes: strings(classes) }))
          : (() => { throw Error('Invalid card targets'); })();
      return { status: 'ready', adapterKnown: Object.hasOwn(card, 'adapter'), adapter: text(card.adapter),
        targetsKnown: targets !== undefined, targets: targets ?? null,
        limitsKnown: Object.hasOwn(card, 'known_limits'), limits: Object.hasOwn(card, 'known_limits') ? strings(card.known_limits) : null };
    } catch (_) { return { status: 'invalid' }; }
  }
  function adapters(value) {
    if (value === undefined) return { status: 'absent', supported: [], layers: [] };
    try {
      if (!object(value) || !object(value.supported) || !object(value.layers)) throw Error('Invalid adapters');
      const supported = Object.entries(value.supported).map(([id, item]) => {
        if (!id || !object(item) || !text(item.role)) throw Error('Invalid supported adapter');
        const roles = Object.hasOwn(item, 'roles') ? strings(item.roles) : [item.role];
        if (!roles.length || roles.some(role => !role.trim())) throw Error('Invalid adapter roles');
        return { id, role: item.role, roles, needs: strings(item.needs), note: text(item.note) };
      });
      const layers = Object.entries(value.layers).map(([name, item]) => {
        if (!name || !object(item)) throw Error('Invalid layer adapter');
        // Missing unsupported is not the explicit null that means no missing requirement.
        return { name, family: text(item.family), reported: Object.hasOwn(item, 'unsupported'),
          unsupported: item.unsupported === null ? null : text(item.unsupported),
          unsupportedMissing: item.unsupported !== null && !text(item.unsupported) };
      });
      return { status: 'ready', supported, layers };
    } catch (_) { return { status: 'invalid', supported: [], layers: [] }; }
  }
  function normalize(value) {
    if (!object(value) || !Array.isArray(value.cards) || !object(value.chain) || !Array.isArray(value.chain.chain) || value.chain.error) throw Error('Invalid device snapshot');
    const cards = unique(value.cards.map(card => {
      if (!object(card)) throw Error('Invalid model card');
      return { id: text(card.card_id), source: text(card.source), family: text(card.family), task: text(card.task),
        license: text(card.license), tier: text(card.tier), compatible: bool(card.compat_ok), deploySource: copy(card), extensions: extensions(card) };
    }), 'id');
    const layers = unique(value.chain.chain.map(layer => {
      if (!object(layer)) throw Error('Invalid chain layer');
      const targets = layer.target_types;
      if (targets != null && (!Array.isArray(targets) || !targets.every(item => typeof item === 'string'))) throw Error('Invalid targets');
      const model = text(layer.model);
      // Older manifests identify HF models without a card_id. Never guess by family alone.
      const cardId = text(layer.card_id) || (cards.find(card => card.id === model || (card.source === 'hf' && card.id === 'hf:' + model))?.id || '');
      return { name: text(layer.name), type: text(layer.type), when: text(layer.when), model, cardId, engine: text(layer.engine),
        role: text(layer.role), enabled: bool(layer.enabled), base: bool(layer.base), targets: targets == null ? null : [...targets] };
    }), 'name');
    if (value.chain.chain_names != null && (!Array.isArray(value.chain.chain_names)
        || JSON.stringify(value.chain.chain_names) !== JSON.stringify(layers.map(layer => layer.name)))) throw Error('Conflicting chain order');
    const synced = bool(value.manifest_synced);
    const remoteKnown = object(value.remote) && object(value.remote.manifest) && object(value.remote.manifest.layers);
    const sync = value.remote_error ? 'unavailable' : !remoteKnown || synced === null ? 'unknown' : synced ? 'same' : 'different';
    const job = value.job;
    if (job != null && !object(job)) throw Error('Invalid job');
    const editSource = object(value.chain.layers) && Array.isArray(value.chain.chain_names)
      ? copy({layers:value.chain.layers,chain:value.chain.chain_names}) : null;
    return { cards, layers, reportLayers: Object.entries(value.chain.layers||{}).filter(([n,l])=>l.type==='llm').map(([name,l])=>({name,cardId:l.card_id||('hf:'+l.hf_id),role:'',roleKey:'edge_report',enabled:l.enabled!==false,when:'matched'})), editSource, deploySlots: object(value.layers_available) ? copy(value.layers_available) : {}, adapters: adapters(value.adapters), device: text(value.chain.device), updatedAt: text(value.chain.updated_at), sync,
      job: job == null ? null : { running: bool(job.running), title: text(job.title), kind: text(job.kind) } };
  }
  function visibleCards(state) {
    const query = state.query.trim().toLocaleLowerCase();
    return (state.value?.cards || []).filter(card => (!state.task || card.task === state.task)
      && [card.id, card.source, card.family, card.task].some(value => value.toLocaleLowerCase().includes(query)));
  }
  function createStore(bridge) {
    let disposed = false, visible = false;
    let state = { status: 'loading', value: null, updatedAt: null, selected: null, query: '', task: '' };
    const listeners = new Set();
    const emit = () => { if (!disposed) listeners.forEach(fn => fn(copy(state))); };
    function selection() {
      const cards = visibleCards(state);
      if (!cards.some(card => card.id === state.selected)) state.selected = cards[0]?.id || null;
    }
    function receive(raw) {
      if (disposed || !visible) return;
      let packet;
      try { packet = JSON.parse(raw); } catch (_) { state.status = 'invalid'; emit(); return; }
      if (!object(packet)) { state.status = 'invalid'; emit(); return; }
      if (packet.status === 'ready') {
        try {
          const value = normalize(packet.data), at = new Date(packet.receivedAt);
          if (Number.isNaN(at.getTime())) throw Error('Invalid receipt time');
          state = { ...state, status: 'ready', value, updatedAt: at.toISOString() };
          selection();
        } catch (_) { state.status = 'invalid'; }
      } else state.status = ['unsupported', 'denied', 'offline', 'invalid'].includes(packet.status) ? packet.status : 'invalid';
      emit();
    }
    bridge.modelsReady.connect(receive);
    return {
      snapshot: () => copy(state),
      subscribe(fn) { listeners.add(fn); fn(copy(state)); return () => listeners.delete(fn); },
      setVisible(value) {
        if (disposed || visible === value) return;
        visible = value;
        if (visible) { state.status = 'loading'; emit(); }
        bridge.watchModels(visible);
      },
      select(id) {
        if (!state.value?.cards.some(card => card.id === id)) return;
        state.selected = id;
        // Opening a layer's card also works when a previous library filter hid it.
        if (!visibleCards(state).some(card => card.id === id)) { state.query = ''; state.task = ''; }
        emit();
      },
      filter(query, task) { state.query = query; state.task = task; selection(); emit(); },
      destroy() { disposed = true; listeners.clear(); bridge.modelsReady.disconnect(receive); bridge.watchModels(false); },
    };
  }
  const label = (map, value, fallback = tr("no_information","No information")) => Object.hasOwn(map, value) ? map[value] : value || fallback;
  const tasks = () => ({ 'text-generation': tr("edge_report","Edge reporting sLLM"), 'object-detection': tr("task_detection","Object detection"), 'zero-shot-image-classification': tr("task_matching","Text-image matching"), 'image-classification': tr("task_classification","Image classification") });
  const purposes = () => ({ production: tr("policy_production","Production deployment allowed"), test_only: tr("policy_test","Testing only"), blocked: tr("policy_blocked","Import restricted") });
  const conditions = () => ({ always: tr("when_always","Always"), matched: tr("when_matched","When the previous stage matches"), not_matched: tr("when_not_matched","When the previous stage does not match") });
  const enabled = value => value === true ? tr("enabled","Enabled in configuration") : value === false ? tr("disabled","Disabled in configuration") : tr("activation_unknown","Activation not reported");
  const compat = value => value === true ? tr("compat_passed","Recorded compatibility check passed") : value === false ? tr("compat_failed","Recorded compatibility check failed") : tr("compat_unknown","No compatibility check recorded");
  function facts(items) {
    return '<dl class="operation-facts">' + items.map(([name, value]) => '<dt>' + esc(name) + '</dt><dd>' + esc(value || tr("no_information","No information")) + '</dd>').join('') + '</dl>';
  }
  function receipt(state, connected) {
    const messages = { loading: tr("receipt_loading","Retrieving model configuration."), unsupported: tr("receipt_unsupported","This server does not provide model configuration."),
      denied: tr("receipt_denied","Model configuration access is denied."), offline: tr("receipt_offline","Could not retrieve model configuration."), invalid: tr("receipt_invalid","The model configuration response format is unrecognized.") };
    return '<div class="model-receipt operation-receipt" data-key="model-receipt" role="status">'
      + (!connected ? ("<p>" + esc(tr("connection_check","Check the server connection.")) + "</p>") : '')
      + (state.status !== 'ready' ? '<p>' + messages[state.status] + '</p>' : '')
      + (state.updatedAt ? '<small>' + (connected && state.status === 'ready' ? tr("receipt_at","Retrieved: ") : tr("receipt_last","Last valid receipt: "))
        + esc(new Date(state.updatedAt).toLocaleString(root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR', { hour12: false }))
        + (connected && state.status === 'ready' ? '' : tr("receipt_stale"," · The configuration below may be out of date.")) + '</small>' : '') + '</div>';
  }
  function cardExtensions(card) {
    const e = card.extensions;
    if(card.family==='gguf') return ("<div class=\"model-extensions\"><h3>" + esc(tr("edge_report","Edge reporting sLLM")) + "</h3><p>" + esc(tr("gguf_note","llama-server loads the GGUF model. This reporting layer is separate from the CV execution sequence. Replacing the model requires a download and restart. Deployment may stop the search.")) + "</p></div>");
    if (e.status === 'invalid') return ("<div class=\"operation-warning\">" + esc(tr("extensions_invalid","The card extension format is unrecognized. Only basic card information is shown.")) + "</div>");
    return ("<div class=\"model-extensions\" data-key=\"model-extensions\"><h3>" + esc(tr("execution_information","Execution connection information")) + "</h3>")
      + facts([[tr("card_adapter","Card adapter"), !e.adapterKnown ? tr("card_adapter_absent","This server does not provide card adapter information.") : e.adapter || tr("card_adapter_unknown","The execution adapter is unknown.")]])
      + ("<h3>" + esc(tr("card_targets","Targets defined in this card")) + "</h3>") + (!e.targetsKnown ? ("<p>" + esc(tr("card_targets_absent","This server does not provide card target mappings.")) + "</p>")
        : e.targets === null ? ("<p>" + esc(tr("card_targets_unknown","Target mappings are unknown.")) + "</p>")
          : e.targets.length ? '<ul class="domain-definitions">' + e.targets.map(t => '<li><strong>' + esc(t.id) + ("</strong><small>" + esc(tr("classes_prefix","Classes: "))) + esc(t.classes.join(', ') || tr("not_specified","Not specified")) + '</small></li>').join('') + '</ul>' : ("<p>" + esc(tr("card_targets_empty","No target mappings are defined.")) + "</p>"))
      + ("<h3>" + esc(tr("known_limits","Limits recorded by the registrant")) + "</h3>") + (!e.limitsKnown ? ("<p>" + esc(tr("known_limits_absent","This server does not provide the card's known limits.")) + "</p>")
        : e.limits.length ? '<ul class="model-limits">' + e.limits.map(limit => '<li>' + esc(limit) + '</li>').join('') + '</ul>' : ("<p>" + esc(tr("known_limits_empty","No limits are recorded. This does not imply support in all conditions.")) + "</p>"))
      + ("<p class=\"field-help\">" + esc(tr("registration_note","This is registration metadata. Adapter names and target lists do not confirm model readiness, application, or accuracy.")) + "</p></div>");
  }
  function layerAdapter(value, name) {
    const a = value.adapters;
    if (a.status !== 'ready') return '<p class="field-help">' + (a.status === 'absent' ? tr("adapter_requirements_absent","This server does not provide adapter requirements.") : tr("adapter_invalid","The adapter response format is unrecognized.")) + '</p>';
    const item = a.layers.find(l => l.name === name);
    if (!item || !item.reported) return ("<p class=\"field-help\">" + esc(tr("layer_adapter_absent","No adapter assessment was provided for this stage.")) + "</p>");
    return ("<div class=\"layer-adapter\" data-key=\"layer-adapter\"><h3>" + esc(tr("adapter_requirements","Adapter requirements")) + "</h3>")
      + facts([[tr("reported_family","Family reported by the server"), item.family || tr("unknown","Unknown")]])
      + (item.unsupported === null ? ("<p>" + esc(tr("adapter_requirements_clear","The server check did not report any missing required items.")) + "</p>")
        : '<p class="operation-warning">' + esc(item.unsupportedMissing ? tr("reason_missing","No reason provided") : item.unsupported) + '</p>')
      + ("<p class=\"field-help\">" + esc(tr("adapter_metadata_note","This checks configuration metadata. It does not confirm model loading or execution.")) + "</p></div>");
  }
  function adapterCatalog(value) {
    const a = value.adapters;
    return ("<section class=\"panel adapter-catalog\" data-key=\"adapter-catalog\"><div class=\"section-heading\"><h2>" + esc(tr("adapter_catalog","Adapters registered on the server")) + "</h2><span class=\"badge\">" + esc(tr("adapter_catalog_badge","Execution connections by family")) + "</span></div><div class=\"operation-content\">")
      + ("<p class=\"field-help\">" + esc(tr("adapter_catalog_note","Adapters connect model families to execution components. A listing does not mean a particular model is running.")) + "</p>")
      + (a.status !== 'ready' ? '<p>' + (a.status === 'absent' ? tr("adapter_catalog_absent","This server does not provide a supported adapter list.") : tr("adapter_catalog_invalid","The adapter list response format is unrecognized.")) + '</p>'
        : a.supported.length ? '<ul class="adapter-list">' + a.supported.map(item => '<li data-key="adapter-' + esc(item.id) + '"><h3>' + esc(item.id) + '</h3>'
          + facts([[tr("role","Role"), item.roles.map(role => label({ detect: tr("role_detect","Detection"), attribute: tr("role_attribute","Attribute assessment and verification"), aux: tr("role_aux","Auxiliary assessment component · not a standalone stage") }, role)).join(' / ')], [tr("requirements","Required configuration items"), item.needs.join(', ') || tr("not_specified","Not specified")]])
          + '<p>' + esc(item.note || tr("no_description","No description")) + '</p></li>').join('') + '</ul>' : ("<p>" + esc(tr("adapter_catalog_empty","No supported adapters are registered.")) + "</p>")) + '</div></section>';
  }
  function library(state, review) {
    const value = state.value;
    if (!value) return ("<div class=\"panel api-empty\" data-key=\"model-wait\">" + esc(tr("library_wait","Model purposes and chain configuration will appear when the model list arrives.")) + "</div>");
    const cards = visibleCards(state), selected = cards.find(card => card.id === state.selected);
    const types = [...new Set(value.cards.map(card => card.task).filter(Boolean))].sort();
    if (state.task && !types.includes(state.task)) types.push(state.task);
    const used = card => [...value.layers,...(value.reportLayers||[])].filter(layer => layer.cardId === card.id);
    return ("<div class=\"model-tools\" data-key=\"model-tools\"><label>" + esc(tr("search_label","Find models")) + "<input id=\"model-query\" type=\"search\" placeholder=\"" + esc(tr("search_placeholder","Model name, family, or purpose")) + "\" value=\"") + esc(state.query) + '"></label>'
      + ("<label>" + esc(tr("task","Purpose")) + "<select id=\"model-task\"><option value=\"\">" + esc(tr("all_tasks","All purposes")) + "</option>") + types.map(type => '<option value="' + esc(type) + '"' + (type === state.task ? ' selected' : '') + '>' + esc(label(tasks(), type)) + '</option>').join('') + '</select></label>'
      + '<span>' + esc(tr("model_count","Models: {shown} / {total}",{shown:cards.length,total:value.cards.length})) + '</span></div>'
      + ("<div class=\"model-layout\" data-key=\"model-layout\"><section class=\"model-list\" aria-label=\"" + esc(tr("registered_models","Registered models")) + "\">")
      + (cards.length ? cards.map(card => '<button class="model-card ' + (card.id === state.selected ? 'selected' : '') + '" data-key="model-' + esc(card.id) + '" data-action="model-select" data-id="' + esc(card.id) + '" aria-pressed="' + (card.id === state.selected) + '">'
        + '<span class="model-purpose">' + esc(label(tasks(), card.task)) + '</span><strong>' + esc(card.id) + '</strong><span>' + esc(card.family || tr("family_unknown","Family not reported")) + '</span>'
        + '<small>' + (used(card).length ? tr("used_count","Stages in chain: {count}",{count:used(card).length}) : tr("unused","Not included in the chain")) + '</small></button>').join('')
        : '<div class="panel api-empty"><h2>' + (value.cards.length ? tr("no_matches","No models match the search") : tr("no_cards","No models are registered")) + ("</h2><p>" + esc(tr("registration_running_note","Registration and device execution are separate states.")) + "</p>")
          + (value.cards.length ? ("<button class=\"button secondary-button\" data-action=\"model-clear\">" + esc(tr("clear_filters","Clear filters")) + "</button>") : '') + '</div>')
      + ("</section><section class=\"panel model-detail\" data-key=\"model-detail\" aria-label=\"" + esc(tr("selected_details","Selected model details")) + "\">")
      + (selected ? ("<div class=\"section-heading\"><h2>" + esc(tr("model_details","Model details")) + "</h2><span class=\"badge\">" + esc(tr("read_only","View")) + "</span></div><div class=\"operation-content\"><h3>") + esc(selected.id) + '</h3>'
        + facts([[tr("task","Purpose"), label(tasks(), selected.task)], [tr("family","Model family"), selected.family], [tr("source","Source type"), selected.source], [tr("license","License"), selected.license], [tr("import_policy","Import policy"), label(purposes(), selected.tier)], [tr("compatibility","Compatibility"), compat(selected.compatible)]])
        + review + cardExtensions(selected)
        + ("<h3>" + esc(tr("current_role","Role in the current configuration")) + "</h3>") + (used(selected).length ? '<ul class="model-uses">' + used(selected).map(layer => '<li><strong>' + esc(layer.name) + '</strong> · ' + esc(layer.roleKey ? tr(layer.roleKey,"Edge reporting sLLM") : layer.role || layer.type || tr("role_unknown","Role not reported")) + '<small>' + enabled(layer.enabled) + ' · ' + esc(label(conditions(), layer.when, tr("condition_unknown","Condition not reported"))) + '</small></li>').join('') + ("</ul><a class=\"button secondary-button\" href=\"#chain\">" + esc(tr("open_chain","View in execution chain →")) + "</a>") : ("<p class=\"operation-description\">" + esc(tr("model_unused","This model is not included in the current chain.")) + "</p>"))
        + ("<p class=\"field-help\">" + esc(tr("policy_note","Import policy and compatibility records do not indicate that the model is running.")) + "</p></div>")
        : ("<div class=\"api-empty\">" + esc(tr("select_card","Select a model in the list to view its details.")) + "</div>")) + '</section></div>';
  }
  function chain(state) {
    const value = state.value;
    if (!value) return ("<div class=\"panel api-empty\" data-key=\"chain-wait\">" + esc(tr("chain_wait","Execution chain information has not arrived.")) + "</div>");
    const sync = { same: tr("sync_same","The PC and device saved configurations match."), different: tr("sync_different","The PC and device saved configurations differ."),
      unknown: tr("sync_unknown","The device saved configuration could not be compared."), unavailable: tr("sync_unavailable","Could not retrieve remote device information.") };
    return ("<section class=\"panel\" data-key=\"chain-summary\"><div class=\"section-heading\"><h2>" + esc(tr("saved_configuration","Saved execution configuration")) + "</h2><span class=\"badge\">") + esc(tr("stage_count","Stages: {count}",{count:value.layers.length})) + '</span></div><div class="operation-content">'
      + '<p class="' + (value.sync === 'same' ? 'operation-description' : 'operation-warning') + '" data-key="chain-sync">' + sync[value.sync] + '</p>'
      + ("<p class=\"field-help\">" + esc(tr("sync_note","Matching saved configurations do not confirm the same models are running. Compare the device configuration with the runner startup record in Configuration status.")) + "</p>")
      + facts([[tr("device","Target device"), value.device], [tr("saved_at","Configuration saved at (server)"), value.updatedAt], [tr("model_job","Model preparation or deployment"), value.job?.running === true ? tr("job_running","In progress · ") + (value.job.title || value.job.kind || tr("job_title_unknown","Unnamed job")) : value.job?.running === false ? tr("job_idle","No job in progress") : tr("job_unknown","Job status not reported")]]) + '</div></section>'
      + ("<ol class=\"model-chain\" data-key=\"model-chain\" aria-label=\"" + esc(tr("chain_order","Configured execution order")) + "\">")
      + value.layers.map((layer, index) => {
        const card = value.cards.find(item => item.id === layer.cardId);
        return '<li class="panel chain-layer ' + (state.selected && layer.cardId === state.selected ? 'selected' : '') + '" data-key="layer-' + esc(layer.name) + '"><span class="chain-number">' + (index + 1) + '</span><div class="chain-body"><div class="chain-heading"><h2>' + esc(layer.name) + '</h2><span class="badge">' + enabled(layer.enabled) + '</span>' + (layer.base ? '<span class="badge">Base</span>' : '') + '</div>'
          + '<p>' + esc(layer.roleKey ? tr(layer.roleKey,"Edge reporting sLLM") : layer.role || layer.type || tr("role_unknown","Role not reported")) + '</p><strong>' + esc(layer.model || layer.cardId || tr("model_id_unknown","Model identifier not reported")) + '</strong>'
          + facts([[tr("execution_condition","Execution condition"), label(conditions(), layer.when, tr("condition_unknown","Condition not reported"))], [tr("targets","Targets"), layer.targets === null ? tr("targets_unknown","Target restrictions not reported") : layer.targets.length ? layer.targets.join(', ') : tr("targets_unrestricted","No target type restrictions")]])
          + layerAdapter(value, layer.name)
          + (card ? '<button class="button secondary-button" data-action="model-open" data-id="' + esc(card.id) + ("\">" + esc(tr("open_details","View model details")) + "</button>") : ("<p class=\"field-help\">" + esc(tr("missing_card","No model card in the list is linked to this stage.")) + "</p>")) + '</div></li>';
      }).join('') + '</ol>' + (!value.layers.length ? ("<div class=\"panel api-empty\">" + esc(tr("chain_empty","No execution chain is configured.")) + "</div>") : '') + adapterCatalog(value);
  }
  function render(state, route, connected, review = '', editor = '') {
    return ("<div class=\"operation-toolbar\" data-key=\"model-toolbar\"><p>" + esc(tr("toolbar_note","View the model list and saved chain.")) + "</p><a class=\"quiet-link\" href=\"#configuration\">" + esc(tr("open_configuration","View configuration status →")) + "</a><button class=\"button secondary-button\" data-action=\"refresh\">" + esc(tr("refresh","Refresh")) + "</button></div>")
      + receipt(state, connected) + (route === 'chain' ? editor + chain(state) : library(state, review));
  }
  const api = { normalize, visibleCards, createStore, render };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.EfantasModels = api;
})(globalThis);
