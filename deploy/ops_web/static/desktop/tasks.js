/* Common task status. Execution is a reusable slot, never a second counted job. */
(function (root) {
  'use strict';
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_tasks.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const dateLocale = () => root.EfantasLocale?.language?.() === 'en' ? 'en-US' : 'ko-KR';
  const copy = value => JSON.parse(JSON.stringify(value));
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function text(value, required = false) {
    if (value == null && !required) return '';
    if (typeof value !== 'string' || (required && !value.trim())) throw Error('Invalid task text');
    return value;
  }
  function flag(value) {
    if (typeof value !== 'boolean') throw Error('Invalid task flag');
    return value;
  }
  function holdInfo(detail) {
    if (!detail || !Object.hasOwn(detail,'hold')) return {status:'absent'};
    if (detail.hold === null) return {status:'none'};
    try {
      const h=detail.hold;
      if (!object(h)) throw Error('Invalid hold');
      const list=key=>{
        if (h[key] == null) return [];
        if (!Array.isArray(h[key]) || h[key].some(v=>typeof v!=='string')) throw Error('Invalid hold list');
        return [...h[key]];
      };
      const resumable=h.resumable_by_labeling == null ? null : flag(h.resumable_by_labeling);
      return {status:'ready', codes:list('reason_codes'), reasons:list('reasons'), actions:list('next_actions'),
        otherData:list('needs_other_data'), labelFixable:list('label_fixable'), resumable,
        at:text(h.at), gateState:text(h.gate_state)};
    } catch (_) { return {status:'invalid'}; }
  }
  function normalize(raw) {
    if (!object(raw) || !Array.isArray(raw.tasks)) throw Error('Invalid task list');
    const seen = new Set();
    const items = raw.tasks.map(item => {
      if (!object(item)) throw Error('Invalid task');
      const kind = text(item.kind, true), id = text(item.id, true), key = JSON.stringify([kind, id]);
      if (seen.has(key) || (kind === 'execution' && id !== 'execution')) throw Error('Invalid task identity');
      seen.add(key);
      const state = text(item.state, true), humanWait = flag(item.human_wait);
      if ((state === 'waiting_human' && !humanWait) || (['idle', 'running', 'done', 'failed', 'cancelled'].includes(state) && humanWait)) throw Error('Conflicting task state');
      if (item.detail != null && !object(item.detail)) throw Error('Invalid task detail');
      return { key, kind, id, title: text(item.title), state, humanWait, cancellable: flag(item.cancellable),
        phase: text(item.phase), startedAt: text(item.started_at), finishedAt: text(item.finished_at), error: text(item.error),
        hasResult: item.result != null, runs: kind === 'execution' ? text(item.detail?.runs) : '',
        hold:holdInfo(item.detail), holdHistory:holdHistory(item.detail), resultState:object(item.result) ? text(item.result.state) : '' };
    });
    return { jobs: items.filter(item => item.kind !== 'execution'), execution: items.find(item => item.kind === 'execution') || null };
  }
  function holdHistory(detail) {
    if (!detail || !Object.hasOwn(detail, 'hold_history')) return {status:'absent', entries:[]};
    if (!Array.isArray(detail.hold_history)) return {status:'invalid', entries:[]};
    return {status:'ready', entries:detail.hold_history.map(entry => {
      try {
        if (!object(entry) || !object(entry.was)) throw Error('Invalid history');
        const changed=entry.changed ?? [];
        if (!Array.isArray(changed) || changed.some(v=>typeof v!=='string')) throw Error('Invalid changes');
        const hold=holdInfo({hold:entry.was});
        if (hold.status!=='ready') throw Error('Invalid previous hold');
        return {status:'ready', at:text(entry.at), method:text(entry.released_by), reason:text(entry.reason), changed:[...changed], hold};
      } catch (_) { return {status:'invalid'}; }
    })};
  }
  const states = () => ({ idle: tr("idle", "Idle"), running: tr("in_progress", "In progress"), waiting_human: tr("waiting_for_confirmation", "Waiting for confirmation"), done: tr("completed", "Completed"), failed: tr("failed", "Failed"), cancelled: tr("cancelled", "Cancelled") });
  const phases = () => ({ requested: tr("request_received", "Request received"), collecting: tr("collecting_data", "Collecting data"), pulled: tr("data_retrieved", "Data retrieved"), review_pending: tr("awaiting_review", "Awaiting review"),
    training: tr("training", "Training"), evaluating: tr("evaluating", "Evaluating"), candidate_ready: tr("candidate_review_pending", "Candidate review pending"), approved: tr("approved", "Approved"), attached: tr("attached_to_query", "Attached to query"), monitoring: tr("monitoring_after_application", "Monitoring after application") });
  const label = item => Object.hasOwn(states(), item.state) ? states()[item.state] : tr("new_state", "New state: ") + item.state;
  const phase = item => item.kind === 'train' && Object.hasOwn(phases(), item.phase) ? phases()[item.phase] : item.phase || tr("stage_not_provided", "Stage not provided");
  const kindLabel = kind => kind === 'train' ? tr("training_task", "Training task") : kind;
  const active = item => item.state === 'running' || item.humanWait;
  function visibleJobs(state) {
    const query = state.query.trim().toLocaleLowerCase();
    return (state.value?.jobs || []).filter(item => (!state.filter || (state.filter === 'active' ? active(item) : state.filter === 'waiting_human' ? item.humanWait : item.state === state.filter))
      && [item.title, item.id, item.kind, item.phase].some(value => value.toLocaleLowerCase().includes(query)));
  }
  function counts(value) {
    const jobs = value?.jobs || [];
    return { total: jobs.length, running: jobs.filter(item => item.state === 'running').length,
      waiting: jobs.filter(item => item.humanWait).length, failed: jobs.filter(item => item.state === 'failed').length };
  }
  function createStore(bridge, defaults = {}) {
    let visible = false, disposed = false;
    let state = { status: 'loading', value: null, updatedAt: null, query: '', filter: '', selected: null, historyDetails:false, details: defaults.task === true, executionDetails: defaults.execution === true };
    const listeners = new Set();
    const emit = () => { if (!disposed) listeners.forEach(fn => fn(copy(state))); };
    function selection() {
      const jobs = visibleJobs(state);
      if (!jobs.some(item => item.key === state.selected)) { state.selected = jobs[0]?.key || null; state.details = defaults.task === true; state.historyDetails=false; }
    }
    function receive(raw) {
      if (!visible || disposed) return;
      try {
        const packet = JSON.parse(raw);
        if (!object(packet)) throw Error('Invalid packet');
        if (packet.status === 'ready') {
          const value = normalize(packet.data);
          if (typeof packet.receivedAt !== 'string' || Number.isNaN(Date.parse(packet.receivedAt))) throw Error('Invalid receipt time');
          state = { ...state, value, status: 'ready', updatedAt: packet.receivedAt };
          selection();
        } else state.status = ['unsupported', 'denied', 'offline', 'invalid'].includes(packet.status) ? packet.status : 'invalid';
      } catch (_) { state.status = 'invalid'; }
      emit();
    }
    bridge.tasksReady.connect(receive);
    return {
      snapshot: () => copy(state),
      subscribe(fn) { listeners.add(fn); fn(copy(state)); return () => listeners.delete(fn); },
      setVisible(value) {
        if (disposed || visible === value) return;
        visible = value;
        if (visible) { state.status = 'loading'; emit(); }
        bridge.watchTasks(visible);
      },
      filter(query, filter) { state.query = query; state.filter = filter; selection(); emit(); },
      select(key) {
        if (!visibleJobs(state).some(item => item.key === key)) return;
        if (state.selected !== key) { state.details = defaults.task === true; state.historyDetails=false; }
        state.selected = key; emit();
      },
      setDetailDefaults(value) { defaults = value; state.details = defaults.task === true; state.executionDetails = defaults.execution === true; emit(); },
      setDetails(value) { if (state.details !== value) { state.details = value; emit(); } },
      setHistoryDetails(value) { if (state.historyDetails !== value) { state.historyDetails = value; emit(); } },
      setExecutionDetails(value) { if (state.executionDetails !== value) { state.executionDetails = value; emit(); } },
      destroy() { disposed = true; listeners.clear(); bridge.tasksReady.disconnect(receive); bridge.watchTasks(false); },
    };
  }
  function badge(item, fresh) {
    const tone = ['failed', 'waiting_human', 'running', 'done'].includes(item.state) ? item.state : 'neutral';
    return '<span class="badge task-state ' + (fresh ? tone : 'neutral') + '">' + (fresh ? '' : tr("last_received", "Last received: ")) + esc(label(item)) + '</span>';
  }
  function facts(rows) {
    return '<dl class="operation-facts">' + rows.map(([name, value]) => '<dt>' + esc(name) + '</dt><dd>' + esc(value || tr("not_available", "Not available")) + '</dd>').join('') + '</dl>';
  }
  function renderHold(item, fresh) {
    const h=item.hold;
    if (h.status==='absent' || h.status==='none') return '';
    if (h.status==='invalid') return ("<section class=\"task-hold\"><h3>" + esc(tr("check_hold_information", "Check hold information")) + "</h3><p>" + esc(tr("the_hold_information_format_could_not_be_verified_task", "The hold information format could not be verified. Task status appears above.")) + "</p></section>");
    const active=item.humanWait && item.phase==='review_pending';
    const verdict=h.gateState || item.resultState;
    const title=!active?tr("previous_hold_record", "Previous hold record"):verdict==='fail'?tr("on_hold_after_failed_evaluation", "On hold after failed evaluation"):verdict==='insufficient'?tr("on_hold_due_to_insufficient_evaluation_data", "On hold due to insufficient evaluation data"):tr("hold_reasons_and_next_actions", "Hold reasons and next actions");
    const list=values=>'<ul>'+values.map(v=>'<li>'+esc(v)+'</li>').join('')+'</ul>';
    const guidance=h.otherData.length?tr("check_additional_evaluation_data_or_the_evaluation_plan_label", "Check additional evaluation data or the evaluation plan. Label corrections alone are not assumed sufficient."):h.resumable===true?tr("ground_truth_corrections_are_required_after_correcting_them_check", "Ground truth corrections are required. After correcting them, check resume conditions in the responsible tool."):h.resumable===false?tr("the_record_does_not_confirm_that_label_corrections_alone", "The record does not confirm that label corrections alone allow resuming. Check evaluation data, plans and hold reasons."):tr("no_resume_method_was_provided_check_the_responsible_tool", "No resume method was provided. Check the responsible tool.");
    return '<section class="task-hold"><h3>'+(fresh?'':tr("last_received", "Last received: "))+title+'</h3>'
      +(!active?("<p>" + esc(tr("this_historical_record_does_not_establish_resume_conditions_for", "This historical record does not establish resume conditions for the current stage.")) + "</p>"):'')
      +(h.reasons.length?list(h.reasons):("<p>" + esc(tr("no_specific_hold_reasons_were_provided", "No specific hold reasons were provided.")) + "</p>"))
      +("<h4>" + esc(tr("next_actions", "Next actions")) + "</h4><p>")+guidance+'</p>'+(h.actions.length?list(h.actions):'')
      +("<p class=\"field-help\">" + esc(tr("these_instructions_come_from_server_records_changing_inputs_alone", "These instructions come from server records. Changing inputs alone does not establish that conditions are met or evaluation passed. This screen does not resume tasks or change review targets.")) + "</p>")
      +(h.at?("<small>" + esc(tr("hold_recorded_at", "Hold recorded at: ")))+esc(h.at)+'</small>':'')+'</section>';
  }
  function render(state, connected) {
    const fresh = connected && state.status === 'ready';
    const messages = { loading: tr("loading_task_status", "Loading task status."), unsupported: tr("this_server_does_not_provide_task_status", "This server does not provide task status."),
      denied: tr("task_status_is_not_accessible", "Task status is not accessible."), offline: tr("could_not_retrieve_task_status", "Could not retrieve task status."), invalid: tr("the_task_status_response_format_could_not_be_verified", "The task status response format could not be verified.") };
    let html = ("<div class=\"task-toolbar\" data-key=\"tasks-toolbar\"><button class=\"button secondary-button\" data-action=\"refresh\">" + esc(tr("refresh", "Refresh")) + "</button></div>")
      + '<div class="operation-receipt model-receipt" data-key="tasks-receipt" role="status">'
      + (!connected ? ("<p>" + esc(tr("check_the_server_connection", "Check the server connection.")) + "</p>") : '')
      + (state.status !== 'ready' ? '<p>' + messages[state.status] + '</p>' : '')
      + (state.updatedAt ? '<small>' + (fresh ? tr("retrieved_at", "Retrieved at: ") : tr("last_successful_receipt", "Last successful receipt: ")) + esc(new Date(state.updatedAt).toLocaleString(dateLocale(), { hour12: false }))
        + (fresh ? '' : tr("the_task_information_below_may_be_out_of_date", " · The task information below may be out of date.")) + '</small>' : '') + '</div>';
    if (!state.value) return html + ("<div class=\"panel api-empty\">" + esc(tr("task_stages_and_confirmation_status_appear_after_receiving_the", "Task stages and confirmation status appear after receiving the task list.")) + "</div>");
    const { execution, jobs } = state.value, summary = counts(state.value), shown = visibleJobs(state);
    const selected = shown.find(item => item.key === state.selected);
    html += '<details class="panel execution-slot" id="task-execution-details"' + (state.executionDetails ? ' open' : '') + ("><summary data-action=\"task-toggle-execution\"><strong>" + esc(tr("server_execution_slot", "Server execution slot")) + "</strong>") + (execution ? badge(execution, fresh) : ("<span class=\"badge\">" + esc(tr("not_provided", "Not provided")) + "</span>")) + ("<span class=\"field-help\">" + esc(tr("details", "Details")) + "</span></summary><div class=\"operation-content\">")
      + ("<p class=\"field-help\">" + esc(tr("this_slot_runs_one_stage_at_a_time_tasks", "This slot runs one stage at a time. Tasks below can run here; the slot itself is not counted as a task.")) + "</p>")
      + (execution ? '<h3>' + esc(execution.title || (execution.state === 'idle' ? tr("waiting_for_an_execution_request", "Waiting for an execution request") : tr("execution_title_not_provided", "Execution title not provided"))) + '</h3><p class="task-phase">' + esc(phase(execution)) + '</p>'
        + (execution.runs ? ("<p class=\"field-help\">" + esc(tr("execution_kind", "Execution kind: "))) + esc(execution.runs) + '</p>' : '')
        + (execution.error ? '<p class="operation-warning">' + esc(execution.error) + '</p>' : '')
        + (execution.state === 'done' ? ("<p class=\"field-help\">" + esc(tr("this_records_completion_of_a_slot_stage_check_search", "This records completion of a slot stage. Check search status to confirm whether camera analysis is currently running.")) + "</p>") : '')
        : ("<p>" + esc(tr("the_server_did_not_provide_execution_slot_information", "The server did not provide execution slot information.")) + "</p>")) + '</div></details>';
    html += ("<div class=\"task-counts\" data-key=\"task-counts\" aria-label=\"" + esc(tr("task_counts_excluding_execution_slot", "Task counts excluding execution slot")) + "\">")
      + [[tr("all_tasks", "All tasks"), summary.total], [tr("in_progress", "In progress"), summary.running], [tr("waiting_for_confirmation", "Waiting for confirmation"), summary.waiting], [tr("failed", "Failed"), summary.failed]].map(([name, count]) => '<div><span>' + (fresh ? '' : tr("last_received", "Last received: ")) + name + '</span><strong>' + count + '</strong></div>').join('') + '</div>';
    const filters = [['', tr("all_states", "All states")], ['active', tr("running_or_awaiting_confirmation", "Running or awaiting confirmation")], ['waiting_human', tr("waiting_for_confirmation", "Waiting for confirmation")], ['failed', tr("failed", "Failed")], ['done', tr("completed", "Completed")], ['cancelled', tr("cancelled", "Cancelled")], ['idle', tr("idle", "Idle")]];
    html += ("<div class=\"model-tools\" data-key=\"task-tools\"><label>" + esc(tr("search_tasks", "Search tasks")) + "<input id=\"task-query\" type=\"search\" placeholder=\"" + esc(tr("task_name_kind_or_stage", "Task name, kind or stage")) + "\" value=\"") + esc(state.query) + ("\"></label><label>" + esc(tr("state", "State")) + "<select id=\"task-filter\">")
      + filters.map(([id, title]) => '<option value="' + id + '"' + (state.filter === id ? ' selected' : '') + '>' + title + '</option>').join('') + '</select></label><span>' + esc(tr("filtered_task_count", "{shown} / {total} tasks", { shown: shown.length, total: jobs.length })) + "</span></div>"
      + ("<div class=\"model-layout task-layout\" data-key=\"task-layout\"><section class=\"model-list\" aria-label=\"" + esc(tr("individual_tasks", "Individual tasks")) + "\">")
      + (shown.length ? shown.map(item => '<button class="model-card task-card ' + (item.key === state.selected ? 'selected' : '') + '" data-key="task-' + esc(item.key) + '" data-action="task-select" data-id="' + esc(item.key) + '" aria-pressed="' + (item.key === state.selected) + '">'
        + badge(item, fresh) + '<strong>' + esc(item.title || item.id) + '</strong><span>' + esc(phase(item)) + '</span><small>' + esc(kindLabel(item.kind)) + '</small></button>').join('')
        : '<div class="panel api-empty"><h2>' + (jobs.length ? tr("no_matching_tasks", "No matching tasks") : tr("no_individual_tasks_registered", "No individual tasks registered")) + '</h2>'
          + (jobs.length ? ("<button class=\"button secondary-button\" data-action=\"task-clear\">" + esc(tr("reset_filters", "Reset filters")) + "</button>") : ("<p>" + esc(tr("check_execution_slot_status_separately_above", "Check execution slot status separately above.")) + "</p>")) + '</div>')
      + ("</section><section class=\"panel task-detail\" data-key=\"task-detail\" aria-label=\"" + esc(tr("selected_task_details", "Selected task details")) + "\"><div class=\"section-heading\"><h2>" + esc(tr("task_details", "Task details")) + "</h2></div><div class=\"operation-content\">");
    if (selected) {
      html += badge(selected, fresh) + '<h3>' + esc(selected.title || selected.id) + '</h3>'
        + (selected.humanWait ? ("<div class=\"operation-warning\">" + esc(tr("your_confirmation_is_required_review_the_responsible_tool_before", "Your confirmation is required. Review the responsible tool before continuing.")) + "</div>") : '')
        + facts([[tr("task_kind", "Task kind"), kindLabel(selected.kind)], [tr("current_stage", "Current stage"), phase(selected)], [tr("started_server", "Started (server)"), selected.startedAt], [tr("finished_server", "Finished (server)"), selected.finishedAt]])
        + (selected.error ? ("<h3>" + esc(tr("server_reported_error", "Server-reported error")) + "</h3><p class=\"task-error\">") + esc(selected.error) + '</p>' : '')
        + renderHold(selected, fresh)
        + renderHistory(selected.holdHistory, fresh, state.historyDetails)
        + (selected.hasResult ? ("<p class=\"field-help\">" + esc(tr("a_result_record_exists_this_status_alone_does_not", "A result record exists. This status alone does not establish that it passed or was applied.")) + "</p>") : '')
        + '<details id="task-details"' + (state.details ? ' open' : '') + ("><summary data-action=\"task-toggle-details\">" + esc(tr("developer_details", "Developer details")) + "</summary>")
        + facts([[tr("task_id", "Task ID"), selected.id], [tr("state_code", "State code"), selected.state], [tr("phase_code", "Phase code"), selected.phase], [tr("server_cancellation_support", "Server cancellation support"), selected.cancellable ? tr("supported_app_control_not_connected", "Supported · app control not connected") : tr("not_supported", "Not supported")],
          ...(selected.hold.status==='ready' ? [[tr("hold_reason_codes", "Hold reason codes"), selected.hold.codes.join(', ') || tr("not_available", "Not available")]] : [])]) + '</details>';
    } else html += ("<p class=\"operation-description\">" + esc(tr("select_a_task_to_view_its_details", "Select a task to view its details.")) + "</p>");
    return html + '</div></section></div>';
  }
  function renderHistory(history, fresh, open) {
    if (history.status==='absent') return ("<p class=\"field-help\">" + esc(tr("hold_release_history_was_not_provided", "Hold release history was not provided.")) + "</p>");
    if (history.status==='invalid') return ("<p class=\"operation-warning\">" + esc(tr("the_hold_release_history_format_could_not_be_verified", "The hold release history format could not be verified. Check it separately from current hold guidance.")) + "</p>");
    if (!history.entries.length) return ("<p class=\"field-help\">" + esc(tr("no_hold_release_history_recorded", "No hold release history recorded.")) + "</p>");
    const methods={'advance --yes':tr("forced_resume", "Forced resume"), inputs_changed:tr("released_after_input_changes", "Released after input changes")};
    const changes={truth_hash:tr("ground_truth_data", "Ground truth data"),split_plan_sha:tr("evaluation_plan", "Evaluation plan")};
    return '<details class="task-hold-history" id="task-hold-history"'+(open?' open':'')+'><summary data-action="task-toggle-history">'
      +(fresh?'':tr("last_received", "Last received: "))+esc(tr("hold_release_history_count", "Hold release history: {count} records", { count: history.entries.length }))+"</summary>"
      +("<p class=\"field-help\">" + esc(tr("these_records_describe_past_hold_releases_release_does_not", "These records describe past hold releases. Release does not mean evaluation passed. The release method is not an approver’s name.")) + "</p><ol>")
      +history.entries.map(entry=>entry.status!=='ready'?("<li><p>" + esc(tr("this_record_s_format_could_not_be_verified", "This record’s format could not be verified.")) + "</p></li>"):'<li>'
        +facts([[tr("release_method", "Release method"), Object.hasOwn(methods,entry.method)?methods[entry.method]:entry.method?tr("new_release_method", "New release method: ")+entry.method:tr("not_available", "Not available")],
          [tr("released_at_server", "Released at (server)"),entry.at],[tr("release_reason", "Release reason"),entry.reason || tr("reason_not_provided", "Reason not provided")],
          ...(entry.changed.length?[[tr("changed_inputs", "Changed inputs"),entry.changed.map(c=>changes[c] || c).join(', ')]]:[]),[tr("previous_hold_recorded_at", "Previous hold recorded at"),entry.hold.at]])
        +("<h4>" + esc(tr("previous_hold_reasons", "Previous hold reasons")) + "</h4>")+(entry.hold.reasons.length?'<ul>'+entry.hold.reasons.map(r=>'<li>'+esc(r)+'</li>').join('')+'</ul>':("<p>" + esc(tr("no_reasons_were_provided", "No reasons were provided.")) + "</p>"))+'</li>').join('')+'</ol></details>';
  }
  const api = { normalize, visibleJobs, counts, createStore, render };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.EfantasTasks = api;
})(globalThis);
