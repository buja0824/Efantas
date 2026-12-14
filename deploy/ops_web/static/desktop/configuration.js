/* Configuration receipts are distinct from device liveness and mutation results. */
(function (root) {
  'use strict';
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_configuration.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const dateLocale = () => root.EfantasLocale?.language?.() === 'en' ? 'en-US' : 'ko-KR';
  const changes = root.EfantasConfigChanges || require('./config-changes.js');
  const copy = value => JSON.parse(JSON.stringify(value));
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function text(value) { if (value == null) return ''; if (typeof value !== 'string') throw Error('Invalid text'); return value; }
  function flag(value) { if (value == null) return null; if (typeof value !== 'boolean') throw Error('Invalid flag'); return value; }
  function names(value) {
    if (!Array.isArray(value) || value.some(v => typeof v !== 'string' || !v) || new Set(value).size !== value.length) throw Error('Invalid names');
    return [...value];
  }
  function model(value) {
    if (!object(value)) throw Error('Invalid model');
    return { card: text(value.card_id), model: text(value.hf_id), engine: text(value.engine) };
  }
  function candidates(raw, revision, layers) {
    if (raw === undefined) return { status: 'absent', items: [] };
    try {
      if (!Array.isArray(raw)) throw Error('Invalid history');
      const items = raw.map(r => {
        if (!object(r) || !text(r.layer)) throw Error('Invalid candidate');
        let preview=changes.preview(r,revision);
        const cur=r.current, requested=layers[r.layer];
        if (preview.status==='ready' && (!Object.hasOwn(r,'current') || (cur==null)!==(requested==null)
            || ['card_id','hf_id','engine'].some(k=>(cur?.[k]??null)!==(requested?.[k]??null)))) preview={status:'invalid'};
        return { name: r.layer, token: text(r.candidate_token), ...model(r), at: text(r.at), was: text(r.was),
          currentKnown: Object.hasOwn(r, 'current'), current: r.current == null ? null : model(r.current), preview };
      });
      names(items.map(r => r.name));
      return { status: 'ready', items };
    } catch (_) { return { status: 'invalid', items: [] }; }
  }
  function deviceQuery(raw) {
    if (raw === undefined) return { status: 'absent' };
    try {
      if (!object(raw)) throw Error('Invalid device query');
      const error = text(raw.error), attemptedAt = text(raw.attempted_at), succeededAt = text(raw.succeeded_at), stale = flag(raw.stale);
      return { status: 'ready', error, attemptedAt, succeededAt, stale, usable: stale === false && !error && !!succeededAt };
    } catch (_) { return { status: 'invalid' }; }
  }
  function normalize(raw) {
    if (!object(raw) || !object(raw.requested) || !object(raw.applied)) throw Error('Invalid configuration');
    const q = raw.requested, a = raw.applied;
    if (!object(q.layers)) throw Error('Invalid layers');
    const layers = Object.entries(q.layers).map(([name, r]) => ({ name, ...model(r), enabled: flag(r.enabled) }));
    const chain = names(q.chain);
    if (chain.some(name => !layers.some(l => l.name === name))) throw Error('Missing chain layer');
    const r = a.runner == null ? {} : a.runner;
    if (!object(r)) throw Error('Invalid runner');
    if (r.generation != null && (!Number.isSafeInteger(r.generation) || r.generation < 0)) throw Error('Invalid generation');
    return { requested: { chain, layers, revision: text(q.revision), query: text(q.query_id), aux: text(q.aux_mode) },
      device: { chain: a.manifest_on_device == null ? null : names(a.manifest_on_device), revision: text(a.revision),
        readAt: text(a.revision_at), query: deviceQuery(a.device_query), synced: flag(a.manifest_synced) },
      runner: { state: text(a.runner_state) || 'unknown', observedAt: text(a.runner_state_observed_at), revision: text(r.config_rev),
        query: text(r.query_id), aux: text(r.aux_mode), startedAt: text(r.started_at), generation: r.generation ?? null,
        channels: r.channels == null ? null : names(r.channels), restart: flag(a.restart_needed), stale: flag(a.runner_stale) },
      history: candidates(raw.revertible, text(q.revision), q.layers) };
  }
  const compare = (a, b) => !a || !b ? 'unknown' : a === b ? 'same' : 'different';
  function comparisons(value) {
    const { requested: q, device: d, runner: r } = value;
    let stored = compare(q.revision, d.revision);
    if ((stored === 'same' && d.synced === false) || (stored === 'different' && d.synced === true)
        || (stored === 'same' && d.chain !== null && JSON.stringify(q.chain) !== JSON.stringify(d.chain))) stored = 'conflict';
    let query = compare(q.query, r.query);
    if (query === 'same' && r.stale === true) query = 'conflict';
    return { stored, started: compare(d.revision, r.revision), query, aux: compare(q.aux, r.aux) };
  }
  function assessment(value, current) {
    if (!current) return { kind: 'unknown', title: tr("check_the_current_applied_state_again", "Check the current applied state again"), detail: tr("these_are_the_last_received_records_they_do_not", "These are the last received records. They do not confirm the current running state.") };
    const c = comparisons(value), r = value.runner;
    if (c.stored === 'conflict' || c.query === 'conflict') return { kind: 'unknown', title: tr("the_configuration_response_contains_conflicting_fields", "The configuration response contains conflicting fields"), detail: tr("refresh_then_check_the_requested_stored_and_startup_records", "Refresh, then check the requested, stored and startup records.") };
    if (c.stored === 'different') return { kind: 'pending', title: tr("the_requested_and_device_stored_configurations_differ", "The requested and device-stored configurations differ"), detail: tr("check_the_device_stored_configuration_first_a_restart_alone", "Check the device-stored configuration first. A restart alone does not send the requested configuration.") };
    if (r.state === 'stopped') return { kind: 'pending', title: tr("execution_is_stopped", "Execution is stopped"), detail: tr("settings_are_stored_but_execution_is_not_running_previous", "Settings are stored, but execution is not running. Previous startup records appear below.") };
    if (r.state !== 'running') return { kind: 'unknown', title: tr("the_current_running_state_is_unknown", "The current running state is unknown"), detail: tr("a_device_status_response_is_required_stored_settings_or", "A device status response is required. Stored settings or a restart flag do not establish that execution is running.") };
    if (c.started === 'different' || c.query === 'different' || c.aux === 'different' || r.restart === true)
      return { kind: 'pending', title: tr("check_the_differences_in_startup_records", "Check the differences in startup records"), detail: tr("review_configuration_query_and_auxiliary_differences_before_deciding_whether", "Review configuration, query and auxiliary differences before deciding whether to restart the runner.") };
    if (c.stored === 'same' && c.started === 'same') return { kind: 'same', title: tr("execution_started_with_the_requested_configuration", "Execution started with the requested configuration"), detail: tr("requested_device_stored_and_startup_configurations_match_and_running", "Requested, device-stored and startup configurations match, and running status was confirmed. Compare the query and auxiliary settings below.") };
    return { kind: 'unknown', title: tr("not_enough_records_to_compare_configurations", "Not enough records to compare configurations"), detail: tr("records_without_configuration_identifiers_are_not_treated_as_matching", "Records without configuration identifiers are not treated as matching.") };
  }
  function createStore(bridge, defaults = {}) {
    let visible = false, disposed = false;
    let state = { status: 'loading', value: null, updatedAt: null, selected: null, details: defaults.configuration === true, deviceStatus: 'unavailable' };
    const listeners = new Set();
    const emit = () => { if (!disposed) listeners.forEach(fn => fn(copy(state))); };
    function receive(raw) {
      if (!visible || disposed) return;
      try {
        const packet = JSON.parse(raw);
        if (!object(packet)) throw Error('Invalid packet');
        if (packet.status === 'ready') {
          const value = normalize(packet.data);
          if (typeof packet.receivedAt !== 'string' || Number.isNaN(Date.parse(packet.receivedAt))) throw Error('Invalid receipt');
          const selected = value.history.items.some(r => r.name === state.selected) ? state.selected : value.history.items[0]?.name || null;
          state = { ...state, status: 'ready', value, selected, updatedAt: packet.receivedAt, deviceStatus: packet.deviceStatus === 'ready' && (value.device.query.status === 'absent' || value.device.query.usable) ? 'ready' : 'unavailable' };
        } else state.status = ['unsupported', 'denied', 'offline', 'invalid'].includes(packet.status) ? packet.status : 'invalid';
      } catch (_) { state.status = 'invalid'; }
      emit();
    }
    bridge.configReady.connect(receive);
    return {
      snapshot: () => copy(state),
      subscribe(fn) { listeners.add(fn); fn(copy(state)); return () => listeners.delete(fn); },
      setVisible(value) { if (disposed || visible === value) return; visible = value; if (visible) { state.status = 'loading'; emit(); } bridge.watchConfig(visible); },
      select(name) { if (state.value?.history.items.some(r => r.name === name)) { state.selected = name; emit(); } },
      details(value) { if (state.details !== value) { state.details = value; emit(); } },
      destroy() { disposed = true; listeners.clear(); bridge.configReady.disconnect(receive); bridge.watchConfig(false); },
    };
  }
  const word = () => ({ same: tr("records_match", "Records match"), different: tr("records_differ", "Records differ"), unknown: tr("no_comparison_data", "No comparison data"), conflict: tr("response_fields_conflict", "Response fields conflict") });
  function facts(rows) { return '<dl class="operation-facts">' + rows.map(([k,v]) => '<dt>' + esc(k) + '</dt><dd>' + esc(v ?? tr("not_available", "Not available")) + '</dd>').join('') + '</dl>'; }
  const known = value => value || tr("not_available", "Not available");
  const chainText = value => value === null ? tr("chain_order_unavailable", "Chain order unavailable") : value.length ? value.join(' → ') : tr("no_configured_stages", "No configured stages");
  const modelName = item => item?.card || item?.model || tr("no_model_identifier", "No model identifier");
  function history(state) {
    const h = state.value.history;
    const selected = h.items.find(r => r.name === state.selected);
    let content = h.status !== 'ready' ? '<p>' + (h.status === 'absent' ? tr("this_server_does_not_provide_revert_candidates", "This server does not provide revert candidates.") : tr("the_revert_candidate_response_format_could_not_be_verified", "The revert candidate response format could not be verified.")) + '</p>'
      : !h.items.length ? ("<p>" + esc(tr("no_revert_candidates_were_provided_this_does_not_mean", "No revert candidates were provided. This does not mean that no history exists.")) + "</p>")
        : '<div class="config-history-layout"><div class="config-candidates">' + h.items.map(r => '<button class="button secondary-button" data-action="config-candidate" data-id="' + esc(r.name) + '" aria-pressed="' + (r.name === state.selected) + '">' + esc(r.name) + '</button>').join('') + '</div>'
          + (selected ? '<div class="config-candidate" data-key="config-candidate"><h3>' + esc(tr("stage_revert_candidate", "Revert candidate for {stage}", { stage: selected.name })) + "</h3>"
            + ("<div class=\"config-diff\"><div><h4>" + esc(tr("current_pc_configuration", "Current PC configuration")) + "</h4>") + (selected.currentKnown ? selected.current ? facts([[tr("model", "Model"), modelName(selected.current)], [tr("engine", "Engine"), known(selected.current.engine)]]) : ("<p>" + esc(tr("stage_absent_from_current_configuration", "Stage absent from current configuration")) + "</p>") : ("<p>" + esc(tr("current_settings_unavailable", "Current settings unavailable")) + "</p>")) + '</div>'
            + ("<div><h4>" + esc(tr("previous_configuration_candidate", "Previous configuration candidate")) + "</h4>") + facts([[tr("model", "Model"), modelName(selected)], [tr("engine", "Engine"), known(selected.engine)], [tr("history_timestamp", "History timestamp"), known(selected.at)], [tr("history_type", "History type"), selected.was === 'removed' ? tr("removed", "Removed") : selected.was === 'replaced' ? tr("replaced", "Replaced") : known(selected.was)]]) + '</div></div>'
            + ("<p class=\"field-help\">" + esc(tr("reverting_restores_this_stage_s_settings_model_and_engine", "Reverting restores this stage’s settings, model and engine from history. Missing stages are added again.")) + "</p>")
            + (selected.preview.status==='ready' ? changes.render(selected.preview.changes) : '<p class="operation-warning">'+esc(selected.preview.status==='absent'?tr("this_server_does_not_provide_a_change_summary_before", "This server does not provide a change summary before saving."):selected.preview.status==='unavailable'?tr("could_not_calculate_expected_changes", "Could not calculate expected changes. ")+(selected.preview.error||''):tr("the_change_summary_format_or_configuration_identifier_could_not", "The change summary format or configuration identifier could not be verified."))+(esc(tr("check_again_before_reverting", " Check again before reverting.")) + "</p>"))+'</div>' : '') + '</div>';
    return ("<section class=\"panel config-history\" data-key=\"config-history\"><div class=\"section-heading\"><h2>" + esc(tr("review_a_previous_configuration", "Review a previous configuration")) + "</h2><span class=\"badge\">" + esc(tr("candidate_lookup", "Candidate lookup")) + "</span></div><div class=\"operation-content\"><p>" + esc(tr("these_candidates_have_engine_names_recorded_in_history_device", "These candidates have engine names recorded in history. Device file availability and execution compatibility remain unverified.")) + "</p>") + content
      + ("<p class=\"field-help\">" + esc(tr("selecting_a_candidate_only_opens_its_details_reverting_requires", "Selecting a candidate only opens its details. Reverting requires a device engine check, saving the configuration and restarting the runner.")) + "</p></div></section>");
  }
  function render(state, connected) {
    const current = connected && state.status === 'ready' && state.deviceStatus === 'ready';
    const messages = { loading: tr("loading_configuration_application_status", "Loading configuration application status."), unsupported: tr("this_server_does_not_provide_configuration_application_status", "This server does not provide configuration application status."), denied: tr("configuration_application_information_is_not_accessible", "Configuration application information is not accessible."), offline: tr("could_not_retrieve_configuration_application_information", "Could not retrieve configuration application information."), invalid: tr("the_configuration_application_response_format_could_not_be_verified", "The configuration application response format could not be verified.") };
    let html = ("<div class=\"operation-toolbar\" data-key=\"config-toolbar\"><p>" + esc(tr("check_whether_settings_were_saved_and_applied_to_execution", "Check whether settings were saved and applied to execution.")) + "</p><a class=\"quiet-link\" href=\"#chain\">" + esc(tr("execution_chain", "Execution chain →")) + "</a><a class=\"quiet-link\" href=\"#tasks\">" + esc(tr("change_tasks", "Change tasks →")) + "</a><button class=\"button secondary-button\" data-action=\"refresh\">" + esc(tr("refresh", "Refresh")) + "</button></div>")
      + '<div class="operation-receipt" data-key="config-receipt" role="status">' + (!connected ? ("<p>" + esc(tr("check_the_server_connection", "Check the server connection.")) + "</p>") : '')
      + (state.status !== 'ready' ? '<p>' + messages[state.status] + '</p>' : '')
      + (state.status === 'ready' && state.deviceStatus !== 'ready' ? ("<p>" + esc(tr("device_configuration_lookup_was_not_confirmed_stored_server_records", "Device configuration lookup was not confirmed. Stored server records are shown.")) + "</p>") : '')
      + (state.updatedAt ? '<small>' + (current ? tr("received_by_app", "Received by app: ") : tr("last_successful_receipt", "Last successful receipt: ")) + esc(new Date(state.updatedAt).toLocaleString(dateLocale())) + (current ? '' : tr("the_records_below_may_be_out_of_date", " · The records below may be out of date.")) + '</small>' : '') + '</div>';
    if (!state.value) return html + ("<div class=\"panel api-empty\">" + esc(tr("requested_stored_and_startup_records_and_revert_candidates_appear", "Requested, stored and startup records and revert candidates appear after receiving a configuration response.")) + "</div>");
    const { requested: q, device: d, runner: r } = state.value, c = comparisons(state.value), result = assessment(state.value, current);
    const observation = current ? ({ running: tr("confirmed_running", "Confirmed running"), stopped: tr("confirmed_stopped", "Confirmed stopped"), unknown: tr("current_execution_unconfirmed", "Current run unconfirmed") }[r.state] || tr("device_reported_state", "Device-reported state: ") + r.state) : tr("execution_unconfirmed_previously_received_records", "Execution unconfirmed · previously received records");
    html += '<section class="panel config-summary ' + result.kind + '" data-key="config-summary" role="status"><h2>' + esc(result.title) + '</h2><p>' + esc(result.detail) + '</p></section>'
      + ("<div class=\"config-stages\" data-key=\"config-stages\"><section class=\"panel\"><h2><span>1</span>" + esc(tr("requested_pc_configuration", " Requested PC configuration")) + "</h2><p>") + esc(chainText(q.chain)) + '</p>'
      + facts([[tr("query", "Query"), known(q.query)], [tr("auxiliary_settings", "Auxiliary settings"), known(q.aux)]]) + ("<p class=\"field-help\">" + esc(tr("configuration_stored_on_the_pc_for_the_next_execution", "Configuration stored on the PC for the next execution.")) + "</p></section>")
      + ("<section class=\"panel\"><h2><span>2</span>" + esc(tr("device_stored_configuration", " Device-stored configuration")) + "</h2><p>") + esc(chainText(d.chain)) + '</p>'
      + facts([[tr("compared_with_pc_configuration", "Compared with PC configuration"), word()[c.stored]], ...(d.query.status === 'ready' ? [[tr("device_lookup_attempted", "Device lookup attempted"), known(d.query.attemptedAt)], [tr("device_lookup_succeeded", "Device lookup succeeded"), known(d.query.succeededAt)]] : [[tr("device_configuration_lookup_time", "Device configuration lookup time"), known(d.readAt)]])]) + ("<p class=\"field-help\">" + esc(tr("lookup_time_is_not_configuration_application_time", "Lookup time is not configuration application time.")) + "</p></section>")
      + ("<section class=\"panel\"><h2><span>3</span>" + esc(tr("runner_startup_record", " Runner startup record")) + "</h2><strong class=\"config-observation\">") + esc(observation) + '</strong>'
      + facts([[tr("device_configuration_vs_startup_record", "Device configuration vs startup record"), word()[c.started]], [tr("started_at", "Started at"), known(r.startedAt)], [tr("observed_at", "Observed at"), known(r.observedAt)]]) + ("<p class=\"field-help\">" + esc(tr("settings_recorded_when_execution_last_started_check_each_model", "Settings recorded when execution last started. Check each model’s operation separately.")) + "</p></section></div>")
      + ("<section class=\"panel config-comparison\" data-key=\"config-comparison\"><div class=\"section-heading\"><h2>" + esc(tr("compare_query_and_auxiliary_settings", "Compare query and auxiliary settings")) + "</h2></div><div class=\"operation-content\">")
      + facts([[tr("query_comparison", "Query comparison"), word()[c.query]], [tr("query_at_startup", "Query at startup"), known(r.query)], [tr("auxiliary_comparison", "Auxiliary comparison"), word()[c.aux]], [tr("auxiliary_settings_at_startup", "Auxiliary settings at startup"), known(r.aux)]]) + '</div></section>'
      + '<details id="config-identifiers" class="panel config-identifiers"' + (state.details ? ' open' : '') + ("><summary data-action=\"config-details\">" + esc(tr("configuration_identifiers_and_stage_details", "Configuration identifiers and stage details")) + "</summary><div class=\"operation-content\">")
      + facts([[tr("pc_configuration_identifier", "PC configuration identifier"), known(q.revision)], [tr("device_configuration_identifier", "Device configuration identifier"), known(d.revision)], [tr("startup_configuration_identifier", "Startup configuration identifier"), known(r.revision)], [tr("startup_generation", "Startup generation"), r.generation ?? tr("not_available", "Not available")], [tr("startup_channels", "Startup channels"), r.channels === null ? tr("not_available", "Not available") : r.channels.join(', ') || tr("none", "None")]])
      + ("<p class=\"field-help\">" + esc(tr("identifiers_are_hashes_of_configuration_content_matching_times_or", "Identifiers are hashes of configuration content. Matching times or family names do not establish a match. Server timestamps are shown as received.")) + "</p>")
      + '<ul class="config-layer-list">' + q.layers.map(l => '<li><strong>' + esc(l.name) + '</strong>' + facts([[tr("model", "Model"), modelName(l)], [tr("engine", "Engine"), known(l.engine)], [tr("enabled_setting", "Enabled setting"), l.enabled === true ? tr("on", "On") : l.enabled === false ? tr("off", "Off") : tr("not_available", "Not available")]]) + '</li>').join('') + '</ul></div></details>' + history(state);
    return html;
  }
  const api = { normalize, comparisons, assessment, createStore, render };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.EfantasConfiguration = api;
})(globalThis);
