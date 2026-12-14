/* Optional read-only operations information. No setting mutation is exposed. */
(function (root) {
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_operations.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const dateLocale = () => root.EfantasLocale?.language?.() === 'en' ? 'en-US' : 'ko-KR';
  const copy = value => JSON.parse(JSON.stringify(value));
  const isObject = value => value && typeof value === 'object' && !Array.isArray(value);
  const text = value => typeof value === 'string' ? value : '';
  const number = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
  const strings = value => Array.isArray(value) && value.every(item => typeof item === 'string' && item.length > 0);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const has = (value, key) => Object.hasOwn(value, key);
  function optionalText(value, key) {
    if (value[key] != null && typeof value[key] !== 'string') throw Error('Invalid ' + key);
    return text(value[key]);
  }
  function context(value) {
    if (value.generation != null && (!Number.isSafeInteger(value.generation) || value.generation < 0)) throw Error('Invalid generation');
    return { queryKnown: has(value, 'query_id'), queryId: optionalText(value, 'query_id'),
      generation: value.generation ?? null, serverAt: optionalText(value, 'at'), searchStatus: optionalText(value, 'search_status') };
  }
  function modeSetting(value) {
    if (!isObject(value) || !text(value.runner_mode) || typeof value.enabled !== 'boolean') throw Error('Invalid requested setting');
    if ((value.runner_mode === 'off' && value.enabled) || (value.runner_mode === 'auto' && !value.enabled)) throw Error('Conflicting auxiliary mode');
    return { mode: value.runner_mode, enabled: value.enabled };
  }
  function candidateStatus(value) {
    if (!isObject(value) || typeof value.configured !== 'boolean' || typeof value.ok !== 'boolean'
        || (value.ok && (!value.configured || !text(value.candidate_id) || value.error != null))) throw Error('Invalid candidate status');
    // Backend exception strings can contain private file paths. Keep only a known reason.
    const error = optionalText(value, 'error');
    const coded = has(value, 'error_code');
    const legacyPrefix = root.EfantasLegacyKorean?.['candidate.unapproved_prefix'];
    const reasons = {
      candidate_file_not_found: ['candidate_file_not_found', uiText("device_operations.candidate_file_not_found","Candidate file not found.")],
      candidate_permission_denied: ['no_permission_to_read_the_candidate_file', uiText("device_operations.no_permission_to_read_the_candidate_file","No permission to read the candidate file.")],
      candidate_unapproved: ['the_candidate_has_no_approval_record', uiText("device_operations.the_candidate_has_no_approval_record","The candidate has no approval record.")],
      candidate_invalid: ['check_the_candidate_file_format_or_contents', uiText("device_operations.check_the_candidate_file_format_or_contents","Check the candidate file format or contents.")],
      candidate_check_failed: ['the_server_could_not_verify_the_candidate_file_and', uiText("device_operations.the_server_could_not_verify_the_candidate_file_and","The server could not verify the candidate file and approval record.")],
    };
    // An explicit field is authoritative, including unknown/malformed/null
    // failures: never reinterpret their translated exception text as approval.
    const errorCode = coded && (value.error_code === null || typeof value.error_code === 'string' && has(reasons, value.error_code)) ? value.error_code : undefined;
    if (coded && value.ok && errorCode !== null) throw Error('Conflicting candidate error code');
    const legacyCode = !coded ? error.startsWith('FileNotFoundError:') ? 'candidate_file_not_found'
      : error.startsWith('PermissionError:') ? 'candidate_permission_denied'
      : typeof legacyPrefix === 'string' && legacyPrefix.length > 0 && error.startsWith(legacyPrefix) ? 'candidate_unapproved'
      : /^(JSONDecodeError|UnicodeDecodeError|ValueError):/.test(error) ? 'candidate_invalid'
      : 'candidate_check_failed' : null;
    const [key, reason] = reasons[errorCode || legacyCode || 'candidate_check_failed'];
    const appReasonKey = 'device_operations.' + key;
    return { configured: value.configured, ok: value.ok, appReasonKey: value.ok || !value.configured ? null : appReasonKey, reason: value.ok || !value.configured ? '' : reason,
      ...(coded && errorCode !== undefined ? { errorCode } : {}),
      id: optionalText(value, 'candidate_id'), approvedBy: optionalText(value, 'approved_by'), kind: optionalText(value, 'kind') };
  }
  function normalizeAux(value) {
    if (!isObject(value) || !['configured', 'enabled', 'compound'].every(key => typeof value[key] === 'boolean')
        || !text(value.runner_mode) || !(value.attached === null || isObject(value.attached))) throw Error('Invalid auxiliary response');
    modeSetting(value);
    const requested = has(value, 'requested') ? modeSetting(value.requested) : null;
    if (requested && (requested.mode !== value.runner_mode || requested.enabled !== value.enabled)) throw Error('Conflicting requested setting');
    let applied = null;
    if (value.applied != null) {
      const a = value.applied;
      if (!isObject(a) || !has(a, 'runner_mode') || (a.channels != null && !strings(a.channels))) throw Error('Invalid applied record');
      applied = { mode: optionalText(a, 'runner_mode'), queryId: optionalText(a, 'query_id'),
        startedAt: optionalText(a, 'started_at'), channels: a.channels == null ? null : [...a.channels] };
    }
    if (value.in_sync != null && typeof value.in_sync !== 'boolean') throw Error('Invalid in_sync');
    const candidate = has(value, 'candidate') ? candidateStatus(value.candidate) : null;
    if (candidate && candidate.configured !== value.configured) throw Error('Conflicting candidate setting');
    const item = value.attached;
    let groups = null;
    if (has(value, 'groups')) {
      if (!isObject(value.groups)) throw Error('Invalid auxiliary groups');
      groups = Object.entries(value.groups).map(([id, group]) => {
        if (!id || !isObject(group) || group.group !== id || typeof group.enabled !== 'boolean'
            || (group.labels != null && !strings(group.labels))) throw Error('Invalid auxiliary group');
        return { id, subject: optionalText(group, 'subject'), labels: group.labels == null ? null : [...group.labels],
          enabled: group.enabled, candidateId: optionalText(group, 'candidate_id'), source: optionalText(group, 'source'),
          usedFor: optionalText(group, 'used_for'), variant: optionalText(group, 'variant'),
          tau: number(group.tau), delta: number(group.delta), validSeconds: number(group.valid_s),
          combinePolicy: optionalText(group, 'combine_policy') };
      });
    }
    return { configured: value.configured, enabled: value.enabled, compound: value.compound, mode: value.runner_mode,
      groups, controlScope: optionalText(value, 'control_scope'),
      ...context(value), requested, applied, applicationReported: has(value, 'applied'), inSync: value.in_sync ?? null, candidate,
      attached: item ? { id: text(item.candidate_id), approvedBy: text(item.approved_by), attachedAt: text(item.attached_at),
        variant: text(item.variant), tau: number(item.tau), delta: number(item.delta), validSeconds: number(item.valid_s),
        combinePolicy: text(item.combine_policy), promptSet: text(item.prompt_set) } : null };
  }
  function normalizePolicy(value) {
    const policy = item => {
      if (!isObject(item) || !strings(item.priority) || !strings(item.object_class_order)) throw Error('Invalid report policy');
      return { priority: [...item.priority], objectClassOrder: [...item.object_class_order] };
    };
    if (!isObject(value) || typeof value.active !== 'boolean' || !isObject(value.keys)
        || !Object.values(value.keys).every(item => typeof item === 'string')
        || !(value.query_id === null || typeof value.query_id === 'string')) throw Error('Invalid policy response');
    return { ...context(value), active: value.active, policy: value.policy === null ? null : policy(value.policy),
      cooldown: number(value.cooldown_s) !== null && value.cooldown_s >= 0 ? value.cooldown_s : null,
      keys: { ...value.keys }, defaults: value.default == null ? null : policy(value.default) };
  }
  function createStore(bridge) {
    let disposed = false, visible = false;
    const empty = () => ({ status: 'loading', value: null, updatedAt: null });
    let state = { aux: empty(), policy: empty() };
    const listeners = new Set();
    const emit = () => { if (!disposed) listeners.forEach(fn => fn(copy(state))); };
    function receive(raw) {
      if (disposed || !visible) return;
      let packet;
      try { packet = JSON.parse(raw); } catch (_) { return; }
      if (!packet || !['aux', 'policy'].includes(packet.name)) return;
      const record = state[packet.name];
      if (packet.status === 'ready') {
        try {
          const value = packet.name === 'aux' ? normalizeAux(packet.data) : normalizePolicy(packet.data);
          const at = new Date(packet.receivedAt);
          if (Number.isNaN(at.getTime())) throw Error('Invalid receipt time');
          state[packet.name] = { status: 'ready', value, updatedAt: at.toISOString() };
        } catch (_) { record.status = 'invalid'; }
      } else record.status = ['unsupported', 'offline', 'invalid', 'denied'].includes(packet.status) ? packet.status : 'invalid';
      emit();
    }
    bridge.operationsReady.connect(receive);
    return { snapshot: () => copy(state), subscribe(fn) { listeners.add(fn); fn(copy(state)); return () => listeners.delete(fn); },
      setVisible(value) {
        if (disposed || visible === value) return;
        visible = value;
        if (visible) { state.aux.status = state.policy.status = 'loading'; emit(); }
        bridge.watchOperations(visible);
      },
      destroy() { disposed = true; listeners.clear(); bridge.operationsReady.disconnect(receive); bridge.watchOperations(false); },
    };
  }
  const when = value => value ? new Date(value).toLocaleString(dateLocale(), { hour12: false }) : '';
  function availability(record, connected) {
    const labels = { loading: tr("loading_information", "Loading information."), unsupported: tr("this_server_does_not_provide_this_lookup", "This server does not provide this lookup."),
      denied: tr("this_information_is_not_accessible", "This information is not accessible."), offline: tr("could_not_retrieve_this_information_refresh_to_try_again", "Could not retrieve this information. Refresh to try again."), invalid: tr("the_server_response_format_could_not_be_verified", "The server response format could not be verified.") };
    return '<div class="operation-receipt" role="status" data-key="receipt">'
      + (!connected ? ("<p>" + esc(tr("the_server_is_disconnected_showing_the_last_received_information", "The server is disconnected. Showing the last received information.")) + "</p>") : '')
      + (record.status !== 'ready' ? '<p>' + labels[record.status] + '</p>' : '')
      + (record.updatedAt ? '<small>' + (record.status === 'ready' && connected ? tr("retrieved_at", "Retrieved at: ") : tr("last_successful_receipt", "Last successful receipt: ")) + esc(when(record.updatedAt)) + (record.status === 'ready' && connected ? '' : tr("the_information_below_may_be_out_of_date", " · The information below may be out of date.")) + '</small>' : '') + '</div>';
  }
  function rows(items) {
    return '<dl class="operation-facts">' + items.map(([label, value]) => '<dt>' + esc(label) + '</dt><dd>' + esc(value ?? tr("not_available", "Not available")) + '</dd>').join('') + '</dl>';
  }
  const modeLabel = (mode, scope) => mode === 'auto' ? tr("use_auxiliary_models_automatically", "Use auxiliary models automatically") : mode === 'off' ? (scope === 'all_groups' ? tr("disable_all_auxiliary_groups", "Disable all auxiliary groups") : tr("use_geometry_rules_only", "Use geometry rules only")) : mode ? tr("unrecognized_mode", "Unrecognized mode: ") + mode : tr("not_available", "Not available");
  function searchLabel(status) {
    const labels = { deploying: tr("preparing", "Preparing"), running: tr("searching", "Searching"), stopped: tr("stopped", "Stopped"), error: tr("error", "Error"), idle: tr("idle", "Idle") };
    return has(labels, status) ? labels[status] : status || tr("not_available", "Not available");
  }
  function queryWarning(record, task, connected) {
    const item = record.value;
    return connected && record.status === 'ready' && item?.queryKnown && item.queryId !== (task?.id || '')
      ? ("<p class=\"operation-warning\" role=\"status\">" + esc(tr("the_query_differs_from_the_search_screen_refresh_to", "The query differs from the search screen. Refresh to check again.")) + "</p>") : '';
  }
  function application(item) {
    if (!item.applicationReported) return ("<p class=\"field-help\">" + esc(tr("this_server_does_not_provide_the_last_application_record", "This server does not provide the last application record.")) + "</p>");
    const applied = item.applied;
    let summary = tr("no_application_record_requested_settings_alone_do_not_confirm", "No application record. Requested settings alone do not confirm actual application."), warning = false;
    if (applied?.mode) {
      if (applied.mode !== (item.requested?.mode || item.mode)) {
        summary = tr("requested_settings_differ_from_the_last_applied_settings", "Requested settings differ from the last applied settings."); warning = true;
      } else if (item.queryKnown && applied.queryId !== item.queryId) {
        summary = tr("the_last_application_record_belongs_to_a_different_query", "The last application record belongs to a different query."); warning = true;
      } else if (item.requested && item.queryKnown && item.queryId && item.inSync === true) {
        summary = tr("requested_settings_match_the_last_application_record", "Requested settings match the last application record.");
      } else {
        summary = tr("the_server_has_not_confirmed_a_settings_match_refresh", "The server has not confirmed a settings match. Refresh to check again."); warning = true;
      }
    }
    return '<p class="' + (warning ? 'operation-warning' : 'operation-description') + '" role="status" data-key="application-summary">' + summary + '</p>'
      + rows([[tr("last_applied_setting", "Last applied setting"), applied?.mode ? modeLabel(applied.mode, item.controlScope) : tr("no_application_record", "No application record")], [tr("last_applied_at_server_timestamp", "Last applied at (server timestamp)"), applied?.startedAt || tr("no_record", "No record")]]);
  }
  function auxiliaryGroups(item) {
    if (item.groups === null) return '';
    return ("<h3>" + esc(tr("auxiliary_groups_attached_to_the_query", "Auxiliary groups attached to the query")) + "</h3><p class=\"field-help\">" + esc(tr("these_are_query_settings_they_do_not_confirm_whether", "These are query settings. They do not confirm whether each group’s models are loaded or running.")) + "</p>")
      + (item.controlScope === 'all_groups' ? ("<p class=\"field-help\">" + esc(tr("auxiliary_model_settings_apply_to_all_groups_together", "Auxiliary model settings apply to all groups together.")) + "</p>") : ("<p class=\"field-help\">" + esc(tr("the_scope_of_global_settings_across_groups_was_not", "The scope of global settings across groups was not provided.")) + "</p>"))
      + (item.groups.length ? '<div class="aux-group-list">' + item.groups.map(group => '<article class="aux-group" data-key="aux-group-' + esc(group.id) + '"><h4>' + esc(group.id) + '</h4>'
        + rows([[tr("subject", "Subject"), group.subject || tr("not_available", "Not available")], [tr("group_setting", "Group setting"), group.enabled ? tr("enabled", "Enabled") : tr("disabled", "Disabled")],
          [tr("purpose", "Purpose"), group.usedFor || tr("not_available", "Not available")], [tr("labels", "Labels"), group.labels === null ? tr("not_available", "Not available") : group.labels.join(', ') || tr("not_specified", "Not specified")],
          [tr("candidate_id", "Candidate ID"), group.candidateId || tr("not_available", "Not available")], [tr("setting_source", "Setting source"), group.source || tr("not_available", "Not available")],
          [tr("combination_policy", "Combination policy"), group.combinePolicy || tr("not_available", "Not available")], [tr("context_crop", "Context crop"), group.variant || tr("not_available", "Not available")],
          [tr("threshold", "Threshold τ"), group.tau], [tr("threshold_2", "Threshold δ"), group.delta], [tr("validity_seconds", "Validity (seconds)"), group.validSeconds]]) + '</article>').join('') + '</div>'
        : ("<p class=\"operation-empty\">" + esc(tr("no_auxiliary_groups_are_attached", "No auxiliary groups are attached.")) + "</p>"));
  }
  function auxiliary(record, task, connected, open) {
    const item = record.value, candidate = item?.attached;
    let headline = tr("waiting_for_auxiliary_model_information", "Waiting for auxiliary model information."), explanation = '';
    if (item) {
      if (item.groups !== null) {
        headline = item.mode === 'off' ? modeLabel(item.mode, item.controlScope) : item.groups.length ? tr("attached_group_count", "Attached auxiliary groups: {count}", { count: item.groups.length }) : tr("no_attached_auxiliary_group_information", "No attached auxiliary group information");
        explanation = tr("review_attached_settings_separately_from_execution_application_records", "Review attached settings separately from execution application records.");
      }
      else if (!item.compound) { headline = tr("available_for_compound_queries", "Available for compound queries"); explanation = tr("the_server_did_not_provide_a_compound_query_that", "The server did not provide a compound query that searches for people and vehicles together."); }
      else if (item.mode === 'off') { headline = tr("configured_to_use_geometry_rules_only", "Configured to use geometry rules only"); explanation = tr("auxiliary_models_are_disabled_remaining_attachment_records_do_not", "Auxiliary models are disabled. Remaining attachment records do not mean they are currently used."); }
      else if (item.mode !== 'auto') { headline = tr("check_the_mode_information", "Check the mode information"); explanation = tr("this_app_does_not_recognize_this_server_setting_yet", "This app does not recognize this server setting yet."); }
      else if (candidate) { headline = tr("auxiliary_model_enabled", "Auxiliary model enabled"); explanation = tr("auxiliary_model_information_for_identifying_people_riding_vehicles_is", "Auxiliary model information for identifying people riding vehicles is attached to the query."); }
      else { headline = tr("no_attached_auxiliary_model_information", "No attached auxiliary model information"); explanation = tr("automatic_mode_alone_does_not_confirm_an_actual_model", "Automatic mode alone does not confirm an actual model attachment."); }
    }
    return '<section class="panel operation-panel" data-key="operation-aux"><div class="section-heading"><h2>' + (item?.groups !== null && item?.groups !== undefined ? tr("auxiliary_model_groups", "Auxiliary model groups") : tr("rider_classification_auxiliary_model", "Rider classification auxiliary model")) + ("</h2><span class=\"badge\">" + esc(tr("read_only", "Read only")) + "</span></div><div class=\"operation-content\">")
      + availability(record, connected) + (item ? queryWarning(record, task, connected) + '<h3>' + headline + '</h3><p class="operation-description">' + explanation + '</p>'
        + rows([[tr("requested_setting", "Requested setting"), modeLabel(item.requested?.mode || item.mode, item.controlScope)]]) + application(item)
        + ("<p class=\"field-help\">" + esc(tr("last_application_records_the_settings_used_at_startup_check", "Last application records the settings used at startup. Check device status separately to confirm current execution and video input.")) + "</p>")
        + auxiliaryGroups(item)
        + '<h3>' + (item.groups !== null ? tr("default_riding_candidate_file_and_attachment", "Default riding candidate file and attachment") : tr("candidate_file_and_attachment", "Candidate file and attachment")) + '</h3>'
        + rows([[tr("automatic_attachment_path", "Automatic attachment path"), item.configured ? tr("path_configured", "Path configured") : tr("no_path_configured", "No path configured")],
          [tr("candidate_file_verification", "Candidate file verification"), !item.candidate ? tr("this_server_does_not_provide_verification_results", "This server does not provide verification results.") : !item.candidate.configured ? tr("no_candidate_is_configured_for_verification", "No candidate is configured for verification.") : item.candidate.ok ? tr("server_check_passed_file_and_approval_record_verified", "Server check passed · file and approval record verified") : tr("verification_failed", "Verification failed: ") + (item.candidate.appReasonKey ? tr(item.candidate.appReasonKey.slice('device_operations.'.length), item.candidate.reason) : item.candidate.reason)],
          [tr("candidate_checked", "Candidate checked"), item.candidate?.id || tr("not_available", "Not available")], [tr("candidate_attached_to_query", "Candidate attached to query"), candidate ? candidate.id || tr("candidate_id_unavailable", "Candidate ID unavailable") : tr("none", "None")]])
        + (item.candidate?.id && candidate?.id && item.candidate.id !== candidate.id ? ("<p class=\"operation-warning\" role=\"status\">" + esc(tr("the_checked_candidate_differs_from_the_candidate_attached_to", "The checked candidate differs from the candidate attached to the query.")) + "</p>") : '')
        + ("<p class=\"field-help\">" + esc(tr("file_verification_and_query_attachments_are_separate_a_passed", "File verification and query attachments are separate. A passed file check does not confirm current execution use.")) + "</p>")
        + '<details id="operation-aux-details"' + (open ? ' open' : '') + ("><summary>" + esc(tr("developer_details", "Developer details")) + "</summary>")
        + rows([[tr("query_inspected", "Query inspected"), item.queryId || tr("query_unavailable", "Query unavailable")], [tr("search_status_recorded_by_server", "Search status recorded by server"), searchLabel(item.searchStatus)],
          [tr("application_generation_at_lookup", "Application generation at lookup"), item.generation], [tr("server_response_timestamp_original", "Server response timestamp (original)"), item.serverAt || null], [tr("last_applied_query", "Last applied query"), item.applied?.queryId || null],
          [tr("last_applied_channels", "Last applied channels"), item.applied?.channels?.join(', ') || null], [tr("checked_candidate_approval", "Checked candidate approval"), item.candidate?.approvedBy || null], [tr("attached_candidate_approval", "Attached candidate approval"), candidate?.approvedBy || null],
          [tr("runner_mode_setting", "Runner mode setting"), item.mode], [tr("combination_policy", "Combination policy"), candidate?.combinePolicy || null], [tr("context_crop", "Context crop"), candidate?.variant || null], [tr("prompt_set", "Prompt set"), candidate?.promptSet || null], [tr("threshold", "Threshold τ"), candidate?.tau], [tr("threshold_2", "Threshold δ"), candidate?.delta], [tr("validity_seconds", "Validity (seconds)"), candidate?.validSeconds], [tr("attached_at_server_timestamp", "Attached at (server timestamp)"), candidate?.attachedAt || null]]) + '</details>'
        : ("<p class=\"api-empty\">" + esc(tr("no_information_to_display_yet", "No information to display yet.")) + "</p>")) + '</div></section>';
  }
  function priority(items, keys) {
    return items.length ? '<ol class="operation-priority">' + items.map((key, index) => '<li data-key="priority-' + index + '-' + esc(key) + '"><strong>' + esc(key) + '</strong><p>' + esc(Object.hasOwn(keys, key) ? keys[key] : tr("the_server_provided_no_description_for_this_criterion", "The server provided no description for this criterion.")) + '</p></li>').join('') + '</ol>' : ("<p class=\"operation-description\">" + esc(tr("no_sort_criteria_specified", "No sort criteria specified.")) + "</p>");
  }
  function reporting(record, task, connected, open) {
    const item = record.value;
    const current = item?.active && item.policy;
    return ("<section class=\"panel operation-panel\" data-key=\"operation-policy\"><div class=\"section-heading\"><h2>" + esc(tr("reporting_priority", "Reporting priority")) + "</h2><span class=\"badge\">" + esc(tr("read_only", "Read only")) + "</span></div><div class=\"operation-content\">")
      + availability(record, connected) + (item ? queryWarning(record, task, connected)
        + ("<p class=\"operation-description\">" + esc(tr("when_several_candidate_pairs_are_available_criteria_apply_from", "When several candidate pairs are available, criteria apply from top to bottom. Reporting interval and priority are separate settings.")) + "</p>")
        + rows([[tr("query_inspected", "Query inspected"), item.queryId || tr("query_unavailable", "Query unavailable")], [tr("search_status_recorded_by_server", "Search status recorded by server"), searchLabel(item.searchStatus)], [tr("reporting_interval", "Reporting interval"), item.cooldown === null ? tr("not_available", "Not available") : item.cooldown + tr("seconds", " seconds")]])
        + (current ? priority(item.policy.priority, item.keys)
          + ("<h3 class=\"operation-subtitle\">" + esc(tr("other_object_class_order", "Other object class order")) + "</h3><p class=\"operation-description\">") + (item.policy.objectClassOrder.length ? esc(item.policy.objectClassOrder.join(' → ')) : tr("no_class_order_specified", "No class order specified.")) + '</p>'
          + (item.policy.objectClassOrder.length && !item.policy.priority.includes('object_class_order') ? ("<p class=\"field-help\">" + esc(tr("a_class_list_exists_but_object_class_order_is", "A class list exists, but object_class_order is absent from the current priority and is not used for sorting.")) + "</p>") : '')
          : '<div class="operation-empty">' + (item.active ? tr("no_reporting_priority_policy_was_provided_for_this_query", "No reporting priority policy was provided for this query.") : tr("no_reporting_policy_exists_for_the_registered_query", "No reporting policy exists for the registered query.")) + '</div>')
        + ("<p class=\"field-help\">" + esc(tr("this_policy_is_stored_in_the_query_and_may", "This policy is stored in the query and may remain after the search stops.")) + "</p>")
        + '<details id="operation-policy-details"' + (open ? ' open' : '') + ("><summary>" + esc(tr("server_defaults", "Server defaults")) + "</summary><p class=\"field-help\">" + esc(tr("server_defaults_are_separate_from_the_policy_applied_to", "Server defaults are separate from the policy applied to the current query.")) + "</p>")
        + rows([[tr("application_generation_at_lookup", "Application generation at lookup"), item.generation], [tr("server_response_timestamp_original", "Server response timestamp (original)"), item.serverAt || null]])
        + (item.defaults ? priority(item.defaults.priority, item.keys) + rows([[tr("default_object_class_order", "Default object class order"), item.defaults.objectClassOrder.join(' → ') || tr("not_specified", "Not specified")]]) : ("<p>" + esc(tr("default_information_unavailable", "Default information unavailable")) + "</p>")) + '</details>'
        : ("<p class=\"api-empty\">" + esc(tr("no_information_to_display_yet", "No information to display yet.")) + "</p>")) + '</div></section>';
  }
  function render(state, task, connected, details = {}) {
    const a = state.aux.value, p = state.policy.value;
    const comparable = connected && state.aux.status === 'ready' && state.policy.status === 'ready' && a && p;
    const mismatch = comparable && ((a.queryKnown && p.queryKnown && a.queryId !== p.queryId)
      || (a.generation !== null && p.generation !== null && a.generation !== p.generation)
      || (a.searchStatus && p.searchStatus && a.searchStatus !== p.searchStatus));
    return ("<div class=\"operation-toolbar\" data-key=\"operation-toolbar\"><p>" + esc(tr("check_each_item_s_retrieval_time_items_refresh_independently", "Check each item’s retrieval time. Items refresh independently.")) + "</p><button class=\"button secondary-button\" data-action=\"refresh\">" + esc(tr("refresh_operational_information", "Refresh operational information")) + "</button></div>")
      + (mismatch ? ("<p class=\"operation-warning\" role=\"status\" data-key=\"operation-snapshot-warning\">" + esc(tr("these_items_have_different_queries_application_generations_or_search", "These items have different queries, application generations or search states. Refresh before treating them as records of the same execution.")) + "</p>") : '')
      + '<div class="operation-grid" data-key="operations">' + auxiliary(state.aux, task, connected, details.aux) + reporting(state.policy, task, connected, details.policy) + '</div>';
  }
  const api = { normalizeAux, normalizePolicy, createStore, render };
  root.EfantasOperations = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
