/* Sample execution UI. Only the native host can provide this fixture capability. */
(function (root) {
  'use strict';
  const uiText=(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback;
  const ownMessage=packet=>packet?.app_message_key?.startsWith('p2.controls.')?uiText(packet.app_message_key,packet.message):packet.message;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  function create(bridge, preferences, origin, snapshot, redraw, domainDraft = null) {
    const draftKey = 'sample-control-draft:' + origin;
    let draft = String(preferences.get(draftKey, '')).slice(0, 1000);
    let state = { available: false, busy: false, unresolved: false, session: null, outcome: 'idle', message: "Checking the sample server.",app_message_key:"p2.controls.sample_controls.c105" };
    let confirmation = null;
    let error = '';
    const dialog = document.createElement('dialog');
    dialog.id = 'sample-command-dialog';
    dialog.setAttribute('aria-labelledby', 'sample-command-title');
    document.body.append(dialog);
    const usable = () => snapshot().connected && state.available && !state.busy && !state.unresolved && !state.session?.job_busy;
    const domainChoice = () => domainDraft?.choice() || { ready: true, params: null, label: uiText("p2.controls.sample_controls.c106","Server default") };
    const canStart = () => usable() && domainChoice().ready && ['idle', 'stopped', 'ended', 'error'].includes(state.session?.status);
    const canStop = () => usable() && state.session?.status === 'running';
    function statusMessage() {
      if (state.busy || state.unresolved || !state.available) return ownMessage(state);
      if (!snapshot().connected) return uiText("p2.controls.sample_controls.c107","Requests are unavailable until the current server state is confirmed.");
      if (state.session.job_busy) return uiText("p2.controls.sample_controls.c108","Another task is running. Wait for it to finish before starting.");
      if (state.session.status === 'deploying') return uiText("p2.controls.sample_controls.c109","Search is being prepared. You can stop it after preparation finishes.");
      if (state.session.status === 'running') return uiText("p2.controls.sample_controls.c110","A sample search is running. Stop it before starting with new conditions.");
      if (!domainChoice().ready) return uiText("p2.controls.sample_controls.c111","Check the domain list and select a valid version.");
      return ownMessage(state);
    }
    function panel() {
      return ("<section class=\"panel search-form-panel sample-controls\" data-key=\"sample-controls\"><div class=\"section-heading\"><h2>"+esc(uiText("p2.controls.sample_controls.c112","New sample search"))+"</h2><span class=\"badge\">"+esc(uiText("p2.controls.sample_controls.c113","Practice"))+"</span></div>")
        + ("<p class=\"field-help\">"+esc(uiText("p2.controls.sample_controls.c114","Practice request submission and state changes. This does not analyze real video or generate new detections."))+"</p>")
        + '<form id="sample-request-form">' + (domainDraft?.picker() || '') + ("<label class=\"field-label\" for=\"sample-control-camera\">"+esc(uiText("capture.camera","Camera"))+"</label><select id=\"sample-control-camera\" disabled><option value=\"fixture\">"+esc(uiText("p2.controls.sample_controls.c116","Sample camera"))+"</option></select>")
        + ("<label class=\"field-label\" for=\"sample-control-request\">"+esc(uiText("p2.controls.sample_controls.c117","Target to find"))+"</label><textarea id=\"sample-control-request\" maxlength=\"1000\" placeholder=\""+esc(uiText("p2.controls.sample_controls.c118","Example: A walking person wearing a white top"))+"\" aria-describedby=\"sample-request-help\"") + (state.busy ? ' readonly' : '') + '>' + esc(draft) + '</textarea>'
        + ("<p class=\"field-help\" id=\"sample-request-help\">"+esc(uiText("p2.controls.sample_controls.c119","Up to 1,000 characters. Your input is saved as a draft in this app."))+"</p>")
        + '<p class="form-error" role="alert"' + (error ? '' : ' hidden') + '>' + esc(error) + '</p><button id="sample-review-request" type="submit" class="button primary full-width"' + (canStart() ? '' : ' disabled') + (">"+esc(uiText("p2.controls.sample_controls.c120","Review request"))+"</button></form>")
        + '<div class="sample-command-status" role="status" aria-live="polite"><p>' + esc(statusMessage()) + ("</p><button type=\"button\" class=\"quiet-link\" data-action=\"sample-refresh\">"+esc(uiText("p2.controls.restore_controls.c097","Check processing status again"))+"</button></div></section>");
    }
    function stopButton() {
      return '<div class="sample-stop"><button type="button" class="button secondary-button full-width" data-action="sample-stop"' + (canStop() ? '' : ' disabled') + (">"+esc(uiText("p2.controls.sample_controls.c121","Stop sample search"))+"</button><p class=\"field-help\">"+esc(uiText("p2.controls.sample_controls.c122","The server search continues when the app closes. Existing candidates remain after stopping."))+"</p></div>");
    }
    function show(action) {
      if (action === 'start') {
        draft = draft.trim();
        if (!canStart()) return;
        if (!draft || [...draft].length > 1000) { error = uiText("p2.controls.sample_controls.c123","Describe the target in 1 to 1,000 characters."); redraw(); document.querySelector('#sample-control-request')?.focus(); return; }
      } else if (!canStop()) return;
      error = '';
      const choice = domainChoice();
      confirmation = { action, revision: state.session.revision, ...(action === 'start' ? { request: draft, camera: 'fixture', ...choice.params } : {}) };
      dialog.innerHTML = ("<div class=\"dialog-content\"><div class=\"eyebrow\">"+esc(uiText("p2.controls.sample_controls.c124","Sample search"))+"</div><h2 id=\"sample-command-title\">") + (action === 'start' ? uiText("p2.controls.sample_controls.c125","Start with these details?") : uiText("p2.controls.sample_controls.c126","Stop the current search?")) + '</h2>'
        + ("<dl class=\"confirmation\"><dt>"+esc(uiText("capture.camera","Camera"))+"</dt><dd>"+esc(uiText("p2.controls.sample_controls.c116","Sample camera"))+"</dd>") + (action === 'start' ? ("<dt>"+esc(uiText("route.domains.title","Domains"))+"</dt><dd>") + esc(choice.label) + '</dd>' : '') + ("<dt>"+esc(uiText("p2.controls.sample_controls.c117","Target to find"))+"</dt><dd>") + esc(action === 'start' ? draft : state.session.request) + '</dd></dl>'
        + '<p class="field-help">' + (action === 'start' ? uiText("p2.controls.sample_controls.c128","This request is sent to a separate sample server. After submission, check its preparation and execution states.") : uiText("p2.controls.sample_controls.c129","Only the current sample search stops. Previously stored candidates remain.")) + '</p>'
        + ("<p id=\"sample-confirm-error\" class=\"form-error\" role=\"alert\" hidden></p><div class=\"dialog-actions\"><button id=\"sample-command-cancel\" type=\"button\" class=\"button secondary-button\">"+esc(uiText("sllm_preparation.action.back","Go back"))+"</button><button id=\"sample-command-confirm\" type=\"button\" class=\"button primary\">") + (action === 'start' ? uiText("p2.controls.sample_controls.c130","Start sample search") : uiText("p2.controls.sample_controls.c121","Stop sample search")) + '</button></div></div>';
      dialog.showModal();
      document.querySelector('#sample-command-cancel').focus();
    }
    function updateConfirmation() {
      if (!dialog.open || !confirmation) return;
      const pinned = confirmation.domain ? { domain: confirmation.domain, domain_version: confirmation.domain_version } : null;
      const valid = confirmation.revision === state.session?.revision && (confirmation.action === 'start' ? canStart() && JSON.stringify(pinned) === JSON.stringify(domainChoice().params) : canStop());
      document.querySelector('#sample-command-confirm').disabled = !valid;
      const warning = document.querySelector('#sample-confirm-error');
      warning.hidden = valid;
      warning.textContent = valid ? '' : uiText("p2.controls.sample_controls.c131","The task state, connection, or domain version changed. Go back and check the current state.");
    }
    const main = document.querySelector('#main');
    main.addEventListener('submit', event => {
      if (event.target.id === 'sample-request-form') { event.preventDefault(); show('start'); }
    });
    main.addEventListener('input', event => {
      if (event.target.id === 'sample-control-request') {
        draft = event.target.value; preferences.set(draftKey, draft); error = '';
      }
    });
    main.addEventListener('click', event => {
      const action = event.target.closest('[data-action]')?.dataset.action;
      if (action === 'sample-stop') show('stop');
      if (action === 'sample-refresh') { bridge.refresh(); root.EfantasDesktop.provider.refresh(); }
    });
    dialog.addEventListener('click', event => {
      if (event.target.id === 'sample-command-cancel') { confirmation = null; dialog.close(); }
      if (event.target.id === 'sample-command-confirm' && confirmation && !event.target.disabled) {
        // Consume the immutable confirmation before entering the async native bridge.
        const command = confirmation; confirmation = null;
        state.busy = true; (state.app_message_key="p2.controls.sample_controls.c132",state.message="Sending request.");
        dialog.close(); redraw(); bridge.submit(JSON.stringify(command));
      }
    });
    dialog.addEventListener('cancel', () => { confirmation = null; });
    const changed = raw => { state = JSON.parse(raw); redraw(); updateConfirmation(); };
    bridge.stateChanged.connect(changed);
    return { panel, stopButton, sync: updateConfirmation, connect: () => bridge.refresh(), snapshot: () => structuredClone(state) };
  }
  root.EfantasSampleControls = { create };
})(globalThis);
