/* A domain choice is an app draft, distinct from the server query's domain. */
(function (root) {
  'use strict';
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_domains.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const dateLocale = () => root.EfantasLocale?.language?.() === 'en' ? 'en-US' : 'ko-KR';
  const copy = value => JSON.parse(JSON.stringify(value));
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function text(value, required = false) {
    if (value == null && !required) return '';
    if (typeof value !== 'string' || (required && !value.trim())) throw Error('Invalid domain text');
    return value;
  }
  function names(value) {
    if (value == null) return {};
    if (!object(value) || !Object.values(value).every(item => typeof item === 'string')) throw Error('Invalid display names');
    return { ...value };
  }
  function strings(value) {
    if (value == null) return [];
    if (!Array.isArray(value) || !value.every(item => typeof item === 'string')) throw Error('Invalid string list');
    return [...value];
  }
  function entries(value, mapper) {
    if (!object(value)) throw Error('Invalid domain definitions');
    return Object.entries(value).map(([id, item]) => {
      if (!id.trim() || !object(item)) throw Error('Invalid domain entry');
      return mapper(id, item);
    });
  }
  // The name in the app language. The server sends every language it has (display_name.ko · .en); the Korean app keeps
  // its old order (ko, label_ko, id), the English app takes en, then ko.
  const display = (value, id) => {
    // The Korean name is worked out the old way in every language (label_ko is read only when ko is missing), so the
    // Korean app accepts and names exactly what it did before and acceptance never depends on the language.
    const all = names(value.display_name), korean = all.ko || text(value.label_ko) || id;
    const language = root.EfantasLocale?.language?.() || 'ko';
    return language === 'ko' ? korean : all[language] || all.en || korean;
  };
  // A description in the app language. For a built-in pack the server sends the words of its own language (listed) and the
  // same descriptions in one other language with that language's code (source): on a Korean server the pack's own English words,
  // on an English server the Korean ones. The app shows the source words when their language is the app's, the listed ones
  // otherwise — so the Korean app on a Korean server shows what it showed before. A source the store cannot read is ignored:
  // acceptance never depends on it. A source without a language is English (the servers before 2026-12-05 sent only English).
  function source(value) {
    const mine = (from, key) => Object.hasOwn(from, key) ? from[key] : undefined;      // own words only, never inherited ones
    const raw = mine(value, 'source');
    if (!object(raw)) return null;
    const words = part => object(part) ? Object.fromEntries(Object.entries(part).filter(([, item]) => typeof item === 'string')) : {};
    const description = mine(raw, 'description'), language = mine(raw, 'language');
    return { language: typeof language === 'string' && language ? language : 'en', description: typeof description === 'string' ? description : '',
      relations: words(mine(raw, 'relations')), aux: words(mine(raw, 'aux_groups')) };
  }
  const own = (words, id) => words && Object.hasOwn(words, id) ? words[id] : null;
  const describe = (shown, mine, language) => {
    const app = root.EfantasLocale?.language?.() || 'ko';
    return app === language && typeof mine === 'string' && mine.trim() ? mine : shown;
  };
  function normalize(raw) {
    if (!object(raw) || !Array.isArray(raw.domains) || !Array.isArray(raw.invalid)) throw Error('Invalid domain catalog');
    const ids = new Set();
    const domains = raw.domains.map(item => {
      if (!object(item)) throw Error('Invalid domain');
      const id = text(item.domain, true), version = text(item.version, true);
      if (ids.has(id)) throw Error('Duplicate domain');
      ids.add(id);
      const targets = entries(item.targets, (id, t) => ({ id, name: display(t, id), classes: strings(t.detector_classes), groups: strings(t.groups),
        prompts: t.prompts == null ? null : strings(t.prompts) }));
      const targetIds = new Set(targets.map(t => t.id));
      const words = source(item);
      const relations = entries(item.relations || {}, (id, r) => ({ id, subject: text(r.subject, true), object: text(r.object, true),
        description: describe(text(r.description), own(words?.relations, id), words?.language) }));
      const aux = entries(item.aux_groups || {}, (id, a) => ({ id, subject: text(a.subject, true), description: describe(text(a.description), own(words?.aux, id), words?.language) }));
      if (relations.some(r => !targetIds.has(r.subject) || !targetIds.has(r.object)) || aux.some(a => !targetIds.has(a.subject))) throw Error('Unknown target reference');
      return { id, version, name: display(item, id), description: describe(text(item.description), words?.description, words?.language), targets, relations, aux };
    });
    const invalid = raw.invalid.map(item => {
      if (!object(item)) throw Error('Invalid excluded domain');
      // Filenames identify excluded definitions; loader exceptions may expose server paths.
      return text(item.file, true).split(/[\\/]/).pop();
    });
    if (raw.current != null && !object(raw.current)) throw Error('Invalid current query');
    const current = raw.current == null ? null : { queryId: text(raw.current.query_id), id: text(raw.current.domain), version: text(raw.current.domain_version) };
    return { domains, invalid, defaultId: text(raw.default_domain), current };
  }
  function chosen(state) {
    return state.value?.domains.find(d => d.id === state.selected?.id && d.version === state.selected?.version) || null;
  }
  function choice(state, connected) {
    // Old servers remain usable only if the user has no explicit domain draft.
    if (state.status === 'unsupported' && !state.selected) return { ready: connected, params: null, label: tr("server_default_domain_catalog_unsupported", "Server default · domain catalog unsupported") };
    const item = chosen(state);
    return { ready: connected && state.status === 'ready' && !!item,
      params: item ? { domain: item.id, domain_version: item.version } : null,
      label: item ? item.name + ' · v' + item.version : tr("select_a_valid_domain", "Select a valid domain.") };
  }
  function createStore(bridge, preferences, origin) {
    let lastData = null;
    const prefKey = 'domain-draft:' + origin;
    let saved = preferences.get(prefKey, null);
    if (!object(saved) || typeof saved.id !== 'string' || !saved.id || typeof saved.version !== 'string' || !saved.version) saved = null;
    let state = { status: 'loading', value: null, updatedAt: null, selected: saved, inspected: null };
    let visible = false, disposed = false, initialized = !!saved;
    const listeners = new Set();
    const emit = () => { if (!disposed) listeners.forEach(fn => fn(copy(state))); };
    function receive(raw) {
      if (!visible || disposed) return;
      try {
        const packet = JSON.parse(raw);
        if (!object(packet)) throw Error('Invalid packet');
        if (packet.status === 'ready') {
          const value = normalize(packet.data);
          if (typeof packet.receivedAt !== 'string' || Number.isNaN(Date.parse(packet.receivedAt))) throw Error('Invalid time');
          lastData = packet.data;                 // only a catalog the store accepted is named again on a language change
          state = { ...state, status: 'ready', value, updatedAt: packet.receivedAt };
          if (!initialized) {
            const initial = value.domains.find(d => d.id === value.defaultId);
            if (initial) { state.selected = { id: initial.id, version: initial.version }; preferences.set(prefKey, state.selected); }
            initialized = true;
          }
          if (!value.domains.some(d => d.id === state.inspected)) state.inspected = chosen(state)?.id || value.domains[0]?.id || null;
        } else state.status = ['unsupported', 'denied', 'offline', 'invalid'].includes(packet.status) ? packet.status : 'invalid';
      } catch (_) { state.status = 'invalid'; }
      emit();
    }
    bridge.domainsReady.connect(receive);
    // Names follow a language change at once: normalize the last catalog again.
    const relabel = () => {
      if (disposed || !lastData) return;
      try { state = { ...state, value: normalize(lastData) }; } catch (_) { state = { ...state, status: 'invalid' }; }
      emit();
    };
    root.document?.addEventListener?.('app-locale-changed', relabel);
    return {
      snapshot: () => copy(state), choice: connected => choice(state, connected),
      subscribe(fn) { listeners.add(fn); fn(copy(state)); return () => listeners.delete(fn); },
      setVisible(value) {
        if (disposed || visible === value) return;
        visible = value;
        if (visible) { state.status = 'loading'; emit(); }
        bridge.watchDomains(visible);
      },
      inspect(id) { if (state.value?.domains.some(d => d.id === id)) { state.inspected = id; emit(); } },
      choose(id, version) {
        const item = state.value?.domains.find(d => d.id === id && (!version || d.version === version));
        if (state.status !== 'ready' || !item) return;
        state.selected = { id: item.id, version: item.version }; state.inspected = id; initialized = true;
        preferences.set(prefKey, state.selected); emit();
      },
      clear() { state.selected = null; initialized = true; preferences.set(prefKey, null); emit(); },
      destroy() { disposed = true; listeners.clear(); root.document?.removeEventListener?.('app-locale-changed', relabel); bridge.domainsReady.disconnect(receive); bridge.watchDomains(false); },
    };
  }
  function picker(state, connected) {
    const item = chosen(state), available = connected && state.status === 'ready';
    const options = (state.value?.domains || []).map(d => '<option value="' + esc(d.id) + '"' + (item?.id === d.id ? ' selected' : '') + '>' + esc(d.name + ' · v' + d.version) + '</option>').join('');
    return ("<div class=\"domain-picker\" data-key=\"domain-picker\"><label class=\"field-label\" for=\"domain-choice\">" + esc(tr("domain_for_the_next_request", "Domain for the next request")) + "</label><select id=\"domain-choice\"") + (available ? '' : ' disabled') + '>'
      + (!item ? '<option value="" selected disabled>' + (state.selected ? esc(state.selected.id + ' v' + state.selected.version + tr("select_again", " · select again")) : tr("select_a_domain", "Select a domain")) + '</option>' : '') + options + '</select>'
      + ("<p class=\"field-help\">" + esc(tr("this_selection_is_saved_as_an_app_draft_it", "This selection is saved as an app draft. It does not change the running query.")) + "</p>")
      + (state.selected && !item ? ("<p class=\"operation-warning\">" + esc(tr("the_selected_domain_version_is_absent_from_the_catalog", "The selected domain version is absent from the catalog. The app will not switch versions automatically.")) + "</p>") : '')
      + (state.status === 'unsupported' ? ("<p class=\"field-help\">" + esc(tr("this_server_does_not_provide_a_domain_catalog", "This server does not provide a domain catalog."))) + (state.selected ? tr("reset_the_selection_to_use_the_server_default", " Reset the selection to use the server default.") : tr("existing_requests_use_the_server_default", " Existing requests use the server default.")) + '</p>' : '')
      + (state.selected ? ("<button type=\"button\" class=\"quiet-link\" data-action=\"domain-clear\">" + esc(tr("reset_selection", "Reset selection")) + "</button>") : '') + '</div>';
  }
  function render(state, connected, task, sampleControls) {
    const messages = { loading: tr("loading_the_domain_catalog", "Loading the domain catalog."), unsupported: tr("this_server_does_not_provide_domain_catalog_lookup", "This server does not provide domain catalog lookup."), denied: tr("the_domain_catalog_is_not_accessible", "The domain catalog is not accessible."), offline: tr("could_not_retrieve_the_domain_catalog", "Could not retrieve the domain catalog."), invalid: tr("the_domain_catalog_response_format_could_not_be_verified", "The domain catalog response format could not be verified.") };
    const fresh = connected && state.status === 'ready';
    let html = ("<div class=\"task-toolbar\"><button class=\"button secondary-button\" data-action=\"refresh\">" + esc(tr("refresh", "Refresh")) + "</button></div><div class=\"operation-receipt model-receipt\" role=\"status\" data-key=\"domain-receipt\">")
      + (!connected ? ("<p>" + esc(tr("check_the_server_connection", "Check the server connection.")) + "</p>") : '') + (state.status !== 'ready' ? '<p>' + messages[state.status] + '</p>' : '')
      + (state.updatedAt ? '<small>' + (fresh ? tr("retrieved_at", "Retrieved at: ") : tr("last_successful_receipt", "Last successful receipt: ")) + esc(new Date(state.updatedAt).toLocaleString(dateLocale())) + (fresh ? '' : tr("the_information_below_may_be_out_of_date", " · The information below may be out of date.")) + '</small>' : '') + '</div>';
    html += '<section class="panel domain-draft" data-key="domain-draft">' + picker(state, connected)
      + '<p class="field-help">' + (sampleControls ? tr("review_and_start_a_request_with_this_domain_in", "Review and start a request with this domain in Search.") : tr("this_connection_is_read_only_the_draft_is_not", "This connection is read only. The draft is not sent to the server.")) + ("</p><a class=\"quiet-link\" href=\"#search\">" + esc(tr("open_search", "Open Search →")) + "</a></section>");
    if (!state.value) return html;
    const value = state.value, current = value.current, inspected = value.domains.find(d => d.id === state.inspected);
    const currentDefinition = value.domains.find(d => d.id === current?.id && d.version === current?.version);
    html += '<section class="panel domain-current" data-key="domain-current"><h2>' + (fresh ? tr("domain_of_the_server_query", "Domain of the server query") : tr("domain_of_the_last_received_query", "Domain of the last received query")) + '</h2>'
      + '<p>' + esc(current?.id ? (currentDefinition?.name || current.id) + ' · v' + (current.version || tr("not_available", "Not available")) : current?.queryId ? tr("this_query_does_not_provide_domain_information", "This query does not provide domain information.") : tr("no_query_domain_information", "No query domain information.")) + '</p>'
      + ("<small>" + esc(tr("query_inspected", "Query inspected: "))) + esc(current?.queryId || tr("not_available", "Not available")) + '</small>'
      + (fresh && current?.queryId && task?.id !== current.queryId ? ("<p class=\"operation-warning\">" + esc(tr("this_information_belongs_to_a_different_query_than_the", "This information belongs to a different query than the search status. Refresh to check again.")) + "</p>") : '')
      + ("<p class=\"field-help\">" + esc(tr("this_records_the_definition_used_by_the_query_it", "This records the definition used by the query. It does not establish actual runner application.")) + "</p></section>");
    if (value.invalid.length) html += ("<div class=\"operation-warning\" data-key=\"domain-invalid\">" + esc(tr("excluded_file_count", "Files excluded due to invalid definitions ({count}): {files}", { count: value.invalid.length, files: value.invalid.join(', ') }))) + '</div>';
    html += ("<div class=\"model-layout\" data-key=\"domain-layout\"><section class=\"model-list\" aria-label=\"" + esc(tr("registered_domains", "Registered domains")) + "\">")
      + (value.domains.length ? value.domains.map(d => '<button class="model-card domain-card ' + (state.inspected === d.id ? 'selected' : '') + '" data-action="domain-inspect" data-id="' + esc(d.id) + '" data-key="domain-' + esc(d.id) + '" aria-pressed="' + (state.inspected === d.id) + '"><strong>' + esc(d.name) + '</strong><span>v' + esc(d.version) + ' · ' + esc(tr("target_type_count", "Target types: {count}", { count: d.targets.length })) + "</span><small>" + esc(d.description) + '</small></button>').join('') : ("<div class=\"panel api-empty\">" + esc(tr("no_valid_domains_registered", "No valid domains registered.")) + "</div>"))
      + ("</section><section class=\"panel domain-detail\" data-key=\"domain-detail\"><div class=\"section-heading\"><h2>" + esc(tr("domain_details", "Domain details")) + "</h2></div><div class=\"operation-content\">");
    if (inspected) {
      const targetName = id => inspected.targets.find(t => t.id === id)?.name || id;
      html += '<h3>' + esc(inspected.name) + ' · v' + esc(inspected.version) + '</h3><p>' + esc(inspected.description) + ("</p><h3>" + esc(tr("defined_targets", "Defined targets")) + "</h3><ul class=\"domain-definitions\">")
        + inspected.targets.map(t => '<li><strong>' + esc(t.name) + ("</strong><small>" + esc(tr("classes", "Classes: "))) + esc(t.classes.join(', ') || tr("not_available", "Not available")) + ("</small><small>" + esc(tr("attributes", "Attributes: "))) + esc(t.groups.join(', ') || tr("none", "None")) + '</small>'
          + ("<small>" + esc(tr("open_vocabulary_prompts", "Open-vocabulary prompts: "))) + esc(t.prompts === null ? tr("not_provided_by_server", "Not provided by server") : t.prompts.join(' / ') || tr("none", "None")) + '</small></li>').join('') + '</ul>'
        + ("<p class=\"field-help\">" + esc(tr("prompts_are_the_current_definition_for_this_domain_check", "Prompts are the current definition for this domain. Check search and configuration status to see whether they apply to the running query.")) + "</p>")
        + ("<h3>" + esc(tr("relation_rules", "Relation rules")) + "</h3><ul class=\"domain-definitions\">") + (inspected.relations.map(r => '<li>' + esc(targetName(r.subject) + ' → ' + targetName(r.object) + ' · ' + r.id) + '</li>').join('') || ("<li>" + esc(tr("no_relations_defined", "No relations defined.")) + "</li>")) + '</ul>'
        + ("<h3>" + esc(tr("auxiliary_rules", "Auxiliary rules")) + "</h3><p>") + esc(inspected.aux.map(a => targetName(a.subject) + ' · ' + a.id).join(', ') || tr("no_auxiliary_rules_defined", "No auxiliary rules defined.")) + '</p>'
        + ("<p class=\"field-help\">" + esc(tr("these_targets_and_rules_come_from_the_definition_they", "These targets and rules come from the definition. They do not establish that the current models support every capability.")) + "</p>")
        + '<button class="button secondary-button" data-action="domain-choose" data-id="' + esc(inspected.id) + '" data-version="' + esc(inspected.version) + '"' + (fresh ? '' : ' disabled') + (">" + esc(tr("select_this_version_for_the_next_request", "Select this version for the next request")) + "</button>");
    }
    return html + '</div></section></div>';
  }
  const api = { normalize, chosen, choice, createStore, picker, render };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.EfantasDomains = api;
})(globalThis);
