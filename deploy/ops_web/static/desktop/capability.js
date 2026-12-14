/* The capability check describes a query's recorded conditions; it is not an execution lock or live model check. */
(function (root) {
  'use strict';
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_capability.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const dateLocale = () => root.EfantasLocale?.language?.() === 'en' ? 'en-US' : 'ko-KR';
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function text(value) {
    if (value == null) return '';
    if (typeof value !== 'string') throw Error('Invalid capability text');
    return value;
  }
  function evidence(value) {
    if (value == null) return null;
    if (!object(value)) throw Error('Invalid evidence');
    const accuracy = value.accuracy ?? null, n = value.n ?? null;
    if (accuracy !== null && (typeof accuracy !== 'number' || !Number.isFinite(accuracy) || accuracy < 0 || accuracy > 1)) throw Error('Invalid accuracy');
    if (n !== null && (!Number.isSafeInteger(n) || n < 0)) throw Error('Invalid sample count');
    // Pass named evidence fields only. Never turn server paths into renderer links.
    return { accuracy, n, dataset: text(value.dataset), date: text(value.date), source: text(value.source).split(/[\\/]/).pop(),
      detector: text(value.detector), cardId: text(value.card_id), modelId: text(value.hf_id) };
  }
  function normalize(value) {
    if (!object(value) || !Array.isArray(value.tags) || !text(value.verdict)) throw Error('Invalid capability');
    if (value.chain != null && !object(value.chain)) throw Error('Invalid capability chain');
    const detectors = value.chain?.detectors;
    if (detectors != null && (!Array.isArray(detectors) || detectors.some(v => v !== null && typeof v !== 'string'))) throw Error('Invalid detector list');
    const tags = value.tags.map(t => {
      if (!object(t) || !text(t.tag) || !text(t.severity)) throw Error('Invalid capability tag');
      return { tag: t.tag, severity: t.severity, detail: text(t.detail), effect: text(t.effect), target: text(t.target_type),
        group: text(t.group), relation: text(t.relation), layer: text(t.layer), evidence: evidence(t.evidence) };
    });
    return { queryId: text(value.query_id), device: text(value.device), verdict: value.verdict, summary: text(value.summary), tags,
      detector: text(value.chain?.detector), detectorMessageKeys: detectors == null ? [] : detectors.map(v => text(v) ? null : 'device_capability.model_information_not_provided'), detectors: detectors == null ? [text(value.chain?.detector)].filter(Boolean) : detectors.map(v => text(v) || "Model information not provided"), matcher: text(value.chain?.attribute_matcher) };
  }
  function fromSearch(search) {
    if (!search) return { status: 'no_query', value: null };
    if (!Object.hasOwn(search, 'capability')) return { status: 'absent', value: null };
    if (search.capability === null) return { status: 'unavailable', value: null };
    try {
      const value = normalize(search.capability);
      if (!value.queryId || !search.query_id) return { status: 'unbound', value: null };
      if (value.queryId !== search.query_id) return { status: 'mismatch', value: null };
      return { status: 'ready', value };
    } catch (_) { return { status: 'invalid', value: null }; }
  }
  const tags = () => ({ missing_class: tr("undetectable_target", "Undetectable target"), weak_group: tr("low_accuracy_condition", "Low-accuracy condition"), no_evidence: tr("condition_without_measurements", "Condition without measurements"),
    model_limit: tr("recorded_model_limitation", "Recorded model limitation"), relation_limit: tr("relation_judgment_limitation", "Relation judgment limitation"), aux_group: tr("auxiliary_judgment_information", "Auxiliary judgment information") });
  const severity = () => ({ high: tr("high", "High"), medium: tr("medium", "Medium"), low: tr("low", "Low") });
  const label = (map, key) => Object.hasOwn(map, key) ? map[key] : key;
  function measurement(e) {
    if (!e) return ("<p class=\"field-help\">" + esc(tr("no_measurement_record", "No measurement record")) + "</p>");
    const observed = e.accuracy !== null || e.n !== null || e.dataset;
    return (observed ? ("<dl class=\"capability-evidence\"><dt>" + esc(tr("measured_accuracy", "Measured accuracy")) + "</dt><dd>") + (e.accuracy === null ? tr("not_available", "Not available") : esc(Number((e.accuracy * 100).toFixed(2))) + '%')
      + ("</dd><dt>" + esc(tr("dataset", "Dataset")) + "</dt><dd>") + esc(e.dataset || tr("dataset_name_not_provided", "Dataset name not provided")) + ("</dd><dt>" + esc(tr("sample_count", "Sample count")) + "</dt><dd>") + (e.n === null ? tr("not_available", "Not available") : e.n) + '</dd>'
      + (e.date ? ("<dt>" + esc(tr("measurement_date", "Measurement date")) + "</dt><dd>") + esc(e.date) + '</dd>' : '') + (e.source ? ("<dt>" + esc(tr("record_file", "Record file")) + "</dt><dd>") + esc(e.source) + '</dd>' : '') + '</dl>'
      + ("<p class=\"field-help\">" + esc(tr("measured_on_this_dataset_this_is_not_the_probability", "Measured on this dataset. This is not the probability that the current request is correct.")) + "</p>") : ("<p class=\"field-help\">" + esc(tr("no_measurement_record", "No measurement record")) + "</p>"))
      + (e.detector || e.cardId || e.modelId ? ("<p class=\"field-help\">" + esc(tr("related_models", "Related models: "))) + esc([e.detector, e.cardId, e.modelId].filter(Boolean).join(' · ')) + '</p>' : '');
  }
  function detectorInfo(value) {
    return value?.detectors?.length ? ("<p class=\"capability-detectors\">" + esc(tr("detectors_used_for_query_assessment", "Detectors used for query assessment ("))) + value.detectors.length + '): ' + value.detectors.map((name,index)=>esc(value.detectorMessageKeys?.[index] ? tr('model_information_not_provided',name) : name)).join(' · ') + '</p>' : '';
  }
  function render(record, state) {
    if (!record || record.status === 'no_query') return '';
    const value = record.value;
    // Keep the quiet single-detector success; show multiple recorded detectors explicitly.
    if (record.status === 'ready' && value.verdict === 'ok' && !value.tags.length && !(value.detectors.length > 1)) return '';
    const unavailable = { absent: tr("capability_assessment_information_was_not_provided_for_this_server", "Capability assessment information was not provided for this server’s query."),
      unavailable: tr("could_not_retrieve_the_capability_assessment_feasibility_remains_unknown", "Could not retrieve the capability assessment. Feasibility remains unknown."),
      invalid: tr("the_capability_response_format_could_not_be_verified_check", "The capability response format could not be verified. Check it separately from search status."),
      mismatch: tr("the_assessment_belongs_to_a_different_query_its_previous", "The assessment belongs to a different query. Its previous judgment is not applied to this request."),
      unbound: tr("the_assessment_has_no_query_identifier_so_it_cannot", "The assessment has no query identifier, so it cannot be associated with the current request.") };
    let html = ("<section class=\"panel capability-panel\" data-key=\"capability\" aria-label=\"" + esc(tr("request_capabilities_and_limits", "Request capabilities and limits")) + "\"><h3>" + esc(tr("request_capabilities_and_limits", "Request capabilities and limits")) + "</h3>");
    if (!state.connected) html += ("<p class=\"operation-warning\">" + esc(tr("disconnected_showing_the_last_received_assessment_current_status_is", "Disconnected. Showing the last received assessment; current status is unconfirmed.")) + "</p>");
    if (record.status !== 'ready') return html + '<p role="status">' + unavailable[record.status] + '</p></section>';
    const title = value.verdict === 'cannot' ? tr("some_conditions_cannot_be_performed_by_the_recorded_configuration", "Some conditions cannot be performed by the recorded configuration")
      : value.verdict === 'degraded' ? tr("the_request_has_limitations", "The request has limitations") : value.verdict === 'ok' ? tr("the_recorded_configuration_supports_the_requested_conditions", "The recorded configuration supports the requested conditions") : tr("check_the_server_verdict_type", "Check the server verdict type: ") + value.verdict;
    html += '<p class="capability-verdict ' + (value.verdict === 'cannot' ? 'cannot' : '') + '" role="status">' + esc(title) + '</p>'
      + ("<p class=\"field-help\">" + esc(tr("this_assessment_is_stored_in_the_query_it_does", "This assessment is stored in the query. It does not confirm current model execution or application and does not control execution.")) + "</p>")
      + (['stopped', 'ended', 'error'].includes(state.task?.status) ? ("<p class=\"field-help\">" + esc(tr("this_search_is_not_currently_running_showing_the_assessment", "This search is not currently running. Showing the assessment stored in the query.")) + "</p>") : '')
      + ("<p class=\"field-help\">" + esc(tr("query_inspected", "Query inspected: "))) + esc(value.queryId) + (state.lastUpdated ? tr("received", " · received: ") + esc(new Date(state.lastUpdated).toLocaleString(dateLocale())) : '') + '</p>'
      + detectorInfo(value)
      + (value.summary ? '<p class="operation-description">' + esc(value.summary) + '</p>' : '')
      + '<ul class="capability-tags">' + value.tags.map((t, i) => '<li data-key="capability-tag-' + i + '"><div class="capability-tag-heading"><strong>' + esc(label(tags(), t.tag))
        + ("</strong><span class=\"badge\">" + esc(tr("impact", "Impact: "))) + esc(label(severity(), t.severity)) + '</span></div>'
        + ([t.target, t.group, t.relation, t.layer].some(Boolean) ? '<p class="field-help">' + esc([t.target, t.group, t.relation, t.layer].filter(Boolean).join(' · ')) + '</p>' : '')
        + '<p>' + esc(t.detail || tr("no_details_provided", "No details provided")) + ("</p><p class=\"capability-effect\"><strong>" + esc(tr("impact_on_the_request", "Impact on the request")) + "</strong> ") + esc(t.effect || tr("no_impact_description_provided", "No impact description provided")) + '</p>' + measurement(t.evidence) + '</li>').join('') + '</ul>'
      + ("<a class=\"quiet-link\" href=\"#chain\">" + esc(tr("check_execution_chain", "Check execution chain →")) + "</a></section>");
    return html;
  }
  const api = { normalize, fromSearch, render, detectorInfo };
  root.EfantasCapability = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
