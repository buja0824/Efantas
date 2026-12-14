/* Model drafts, preparation, explicit registration and receipt recovery. */
(function (root) {
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.('model_controls.registration.'+key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,key)=>Object.hasOwn(values,key)?String(values[key]):token);
  const appMessage=packet=>packet?.app_message_key?.startsWith('model_controls.registration.')?(root.EfantasLocale?.t?.(packet.app_message_key,{},packet.message)??packet.message):packet?.message;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const sources = {hf:'Hugging Face', local_training:"Local training output", ngc:'NVIDIA NGC'};
  const limits = {source:32, name:256, source_ref:2048, family:128, task:128, adapter:128, license:256, parent_card:512, known_limits:4000, note:4000};
  const empty = () => Object.fromEntries(Object.keys(limits).map(key => [key, key === 'source' ? 'hf' : '']));
  const copy = value => JSON.parse(JSON.stringify(value));
  const valid = draft => draft && typeof draft === 'object' && !Array.isArray(draft)
    && Object.keys(draft).length === Object.keys(limits).length
    && Object.keys(limits).every(key => typeof draft[key] === 'string' && draft[key].length <= limits[key])
    && Object.hasOwn(sources, draft.source);
  function scope(origin) {
    try { const url = new URL(origin); return ['http:', 'https:'].includes(url.protocol) ? url.origin : null; }
    catch (_) { return null; }
  }
  function createStore(preferences, origin, bridge = null, control = null) {
    const server = scope(origin), key = 'model-registration.v1:' + server;
    let saved = null, draft = empty(), opened = false, message = '', messageKey = null, error = false;
    let sequence = 0, requestId = null, destroyed = false;
    let preparation = {status:'idle', message:'', result:null};
    let confirmation = null, command = {outcome:'idle', message:'', busy:false, unresolved:false};
    const blocked = () => command.busy || command.unresolved;
    const listeners = new Set();
    try {
      if (!server) throw new Error('origin');
      const record = preferences.getStored(key);
      if (record !== null) {
        if (record?.schema !== 1 || record.origin !== server || !valid(record.draft)
          || typeof record.saved_at !== 'string' || !Number.isFinite(Date.parse(record.saved_at))) throw new Error('record');
        saved = copy(record); draft = copy(record.draft);
      }
    } catch (_) { error = true; (messageKey="model_controls.registration.c002",message="The saved draft could not be read. Saving new input will replace the earlier draft for this server."); }
    const dirty = () => Object.keys(limits).some(key => draft[key] !== (saved?.draft || empty())[key]);
    const snapshot = () => ({open:opened, origin:server, draft:copy(draft), savedAt:saved?.saved_at || null, hasSaved:!!saved, dirty:dirty(), message, app_message_key:messageKey, error,
      canPrepare:!!bridge, preparation:copy(preparation), canRegister:!!control,
      confirmation:copy(confirmation), command:copy(command)});
    const emit = () => listeners.forEach(listener => listener(snapshot()));
    function invalidate(reason,appKey=null) {
      confirmation = null;
      const hadResult = requestId !== null || preparation.result !== null;
      requestId = null;
      if (hadResult) {
        bridge?.cancel();
        preparation = {status:'idle', message:reason, app_message_key:appKey, result:null};
      }
    }
    function receive(raw) {
      if (destroyed) return;
      let packet;
      try { packet = JSON.parse(raw); } catch (_) { return; }
      if (!requestId || packet?.request_id !== requestId) return;
      if (!['loading', 'ready', 'error'].includes(packet.status)) return;
      preparation = {...packet, app_message_key:null, result:packet.status === 'ready' ? packet.result : null};
      emit();
    }
    bridge?.stateChanged.connect(receive);
    function receiveCommand(raw) {
      if (destroyed) return;
      let packet;
      try { packet = JSON.parse(raw); } catch (_) { return; }
      if (!['idle','sending','in_progress','unknown','failed','rejected','saved'].includes(packet?.outcome)) return;
      command = {...packet,app_message_key:null};
      if (packet.outcome !== 'idle') invalidate("Retrieve model information again before preparing the next registration.","model_controls.registration.c003");
      emit();
    }
    control?.commandChanged.connect(receiveCommand);
    return {
      snapshot,
      importCandidate(name) {
        if (blocked() || dirty() || !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(name)) return false;
        invalidate("Check registration information for the selected Hugging Face model.","model_controls.registration.c004");
        draft = {...empty(), name}; opened = true; error = false;
        (messageKey="model_controls.registration.c005",message="This candidate was selected from model discovery. Retrieve its information before registering it.");
        emit(); return true;
      },
      subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },
      open() { opened = true; emit(); },
      close() { opened = false; emit(); },
      update(field, value, notify = true) {
        if (blocked()) return false;
        if (!Object.hasOwn(limits, field) || typeof value !== 'string' || value.length > limits[field]
          || (field === 'source' && !Object.hasOwn(sources, value))) return false;
        if (draft[field] !== value) invalidate("The input changed. Retrieve the proposed registration information again.","model_controls.registration.c006");
        draft[field] = value;
        if (!error) {message = '';messageKey = null;}
        if (notify) emit();
        return true;
      },
      save() {
        try {
          if (!server || !valid(draft)) throw new Error('draft');
          const record = {schema:1, origin:server, saved_at:new Date().toISOString(), draft:copy(draft)};
          preferences.setStored(key, record);
          saved = record; error = false; (messageKey="model_controls.registration.c007",message="The draft was saved in this app. The model has not been registered on the server.");
        } catch (_) { error = true; (messageKey="model_controls.registration.c008",message="The draft could not be saved. Your input remains in this view. Save it again before changing views or workspaces."); }
        emit(); return !error;
      },
      restore() { if (saved && !blocked()) { invalidate("The draft was restored. Retrieve the proposed registration information again.","model_controls.registration.c009"); draft = copy(saved.draft); error = false; (messageKey="model_controls.registration.c010",message="The most recently saved draft was restored."); emit(); } },
      prepare(connected) {
        if (destroyed || blocked() || preparation.status === 'loading') return false;
        let why = !bridge ? {message:"This workspace cannot retrieve model information from the server.",app_message_key:"model_controls.registration.c011"}
          : !connected ? {message:"Connect to the server and retrieve the information again.",app_message_key:"model_controls.registration.c012"}
          : draft.source !== 'hf' ? {message:"Server information lookup currently supports Hugging Face models. Other sources can be kept as drafts.",app_message_key:"model_controls.registration.c013"}
          : !/^[\w.-]+\/[\w.-]+$/.test(draft.name.trim()) ? {message:"Enter the Hugging Face repository ID as organization/model-name.",app_message_key:"model_controls.registration.c014"} : '';
        if (why) { invalidate(''); preparation = {status:'error', ...why, result:null}; emit(); return false; }
        confirmation = null;
        requestId = 'prepare-' + (++sequence);
        preparation = {status:'loading', message:"Retrieving model source and proposed registration information from the server.",app_message_key:"model_controls.registration.c015", result:null};
        emit();
        bridge.prepare(JSON.stringify({request_id:requestId, draft:copy(draft)}));
        return true;
      },
      review(connected) {
        if (!connected || !control || blocked() || preparation.status !== 'ready' || preparation.result.exists) return false;
        confirmation = {requestId, token:preparation.result.prepare_token, card:copy(preparation.result.candidate)};
        emit(); return true;
      },
      cancelReview() { confirmation = null; emit(); },
      submit(connected) {
        if (!connected || !control || blocked() || !confirmation || preparation.status !== 'ready'
          || confirmation.requestId !== requestId || confirmation.token !== preparation.result.prepare_token) return false;
        const body = {draft:copy(draft), prepare_token:confirmation.token};
        confirmation = null;
        command = {outcome:'sending', busy:true, unresolved:true, message:"Requesting model registration.",app_message_key:"model_controls.registration.c016"};
        emit(); control.submit(JSON.stringify(body)); return true;
      },
      refresh() { control?.refresh(); },
      connect() { control?.refresh(); },
      connection(connected) {
        if (!connected && (requestId || preparation.result)) { invalidate("The server disconnected. Reconnect and retrieve model information again.","model_controls.registration.c017"); emit(); }
        if (connected && command.unresolved) control?.refresh();
      },
      destroy() { destroyed = true; requestId = null; bridge?.cancel(); bridge?.stateChanged.disconnect(receive); control?.commandChanged.disconnect(receiveCommand); listeners.clear(); },
    };
  }
  function assess(draft, models, connected,localized=false) {
    const rt=(key,fallback)=>localized?tr(key,fallback):fallback;
    const missing = [['name',rt("c018","Model name")], ['family',rt("c019","Model family")], ['task',rt("c020","Task")]].filter(([key]) => !draft[key].trim()).map(([,label]) => label);
    const hfInvalid = draft.source === 'hf' && !!draft.name.trim() && !/^[\w.-]+\/[\w.-]+$/.test(draft.name.trim());
    const fresh = connected && models?.status === 'ready';
    const adaptersKnown = fresh && models.value?.adapters?.status === 'ready';
    const requested = draft.adapter.trim() || draft.family.trim();
    const adapter = adaptersKnown ? models.value.adapters.supported.find(item => item.id === requested) || null : null;
    const id = draft.name.trim() ? draft.source + ':' + draft.name.trim() : '';
    const duplicate = models?.value?.cards?.find(card => card.id === id) || null;
    return {missing, hfInvalid, fresh, adaptersKnown:!!adaptersKnown, requested, adapter, id, duplicate};
  }
  function render(state, models, connected) {
    const d = state.draft, a = assess(d, models, connected,true);
    const locked = state.command?.busy || state.command?.unresolved;
    const status = state.dirty ? tr("c021","Unsaved changes") : state.hasSaved ? tr("c022","Saved draft available") : tr("c023","One draft per server");
    const intro = ("<p>"+esc(tr("c024","Prepare the model's source and connection information. Retrieve proposed registration information from the server and keep a draft in this app."))+"</p>");
    if (!state.open) return renderCommand(state, connected) + ("<section class=\"panel model-registration\" data-key=\"model-registration\"><div class=\"registration-heading\"><div><h2>"+esc(tr("c025","Prepare a new model registration"))+"</h2>") + intro
      + '<p class="field-help">' + esc(status) + '</p>' + (state.error ? '<p role="status">' + esc(appMessage(state)) + '</p>' : '') + '</div><button class="button secondary-button" data-action="registration-open">'
      + (state.hasSaved || state.dirty ? tr("c026","Continue the registration draft") : tr("c025","Prepare a new model registration")) + '</button></div></section>';
    const suggestions = (name, values) => '<datalist id="registration-options-' + name + '">' + [...new Set(values.filter(Boolean))].map(value => '<option value="' + esc(value) + '"></option>').join('') + '</datalist>';
    const field = (name, label, hint = '', options = []) => '<div class="registration-field" data-key="registration-field-' + name + '"><label for="registration-' + name + '">' + label + '</label><input id="registration-' + name + '" data-registration-field="' + name + '" maxlength="' + limits[name] + '" value="' + esc(d[name]) + '"'
      + (hint ? ' aria-describedby="registration-help-' + name + '"' : '') + (options.length ? ' list="registration-options-' + name + '"' : '') + ' autocomplete="off" spellcheck="false">'
      + (hint ? '<p class="field-help" id="registration-help-' + name + '">' + hint + '</p>' : '') + (options.length ? suggestions(name, options) : '') + '</div>';
    const area = (name, label, hint) => '<div class="registration-field" data-key="registration-field-' + name + '"><label for="registration-' + name + '">' + label + '</label><textarea id="registration-' + name + '" data-registration-field="' + name + '" maxlength="' + limits[name] + '" rows="3" aria-describedby="registration-help-' + name + '">' + esc(d[name]) + '</textarea><p class="field-help" id="registration-help-' + name + '">' + hint + '</p></div>';
    const cards = models?.value?.cards || [];
    const adapters = a.adaptersKnown ? models.value.adapters.supported : [];
    let adapterText = !a.requested ? tr("c027","Enter a model family or adapter to compare it with the component information provided by the server.")
      : !a.adaptersKnown ? tr("c028","The current adapter list is unavailable. You can still save a draft.")
      : !a.adapter ? tr("c029","This adapter is not in the current list. Keep a new family as a draft while preparing its integration.")
      : tr("c030","Adapter in the server list: ") + a.adapter.id + tr("c031"," · role: ") + a.adapter.role + tr("c032",". Model compatibility, export support, and deployment availability require separate checks.");
    if (a.adapter?.role === 'aux') adapterText += tr("c033"," This is an auxiliary evaluation component, not an independent execution stage.");
    return renderCommand(state, connected) + ("<section class=\"panel model-registration\" data-key=\"model-registration\" aria-labelledby=\"registration-title\"><div class=\"registration-heading\"><div><h2 id=\"registration-title\">"+esc(tr("c025","Prepare a new model registration"))+"</h2>") + intro
      + ("</div><span class=\"badge\">"+esc(tr("c034","Draft in this app"))+"</span></div><p class=\"registration-scope\">"+esc(tr("c035","Storage: this app · "))) + esc(state.origin || tr("c036","Server address needs checking")) + '</p>'
      + '<fieldset class="registration-fields"' + (locked ? ' disabled' : '') + ("><legend>"+esc(tr("c037","Model registration input"))+"</legend><div class=\"registration-grid\"><div class=\"registration-field\" data-key=\"registration-field-source\"><label for=\"registration-source\">"+esc(tr("c038","Model source"))+"</label><select id=\"registration-source\" data-registration-field=\"source\">")
      + Object.entries(sources).map(([value,label]) => '<option value="' + value + '"' + (d.source === value ? ' selected' : '') + '>' + (value==='local_training'?tr("c001","Local training output"):label) + '</option>').join('') + '</select></div>'
      + field('name', d.source === 'hf' ? tr("c039","Model name or repository ID") : tr("c018","Model name"), d.source === 'hf' ? tr("c040","Example: organization/model-name") : tr("c041","Enter a name that identifies the model to register."))
      + (d.source !== 'hf' ? field('source_ref', d.source === 'ngc' ? tr("c042","NGC model location (optional)") : tr("c043","Training output location (optional)"), tr("c044","A location note only. No files are read or uploaded. The server location is checked when registration is connected.")) : '')
      + field('family', tr("c019","Model family"), tr("c045","You can enter a new family that is not in the list."), [...adapters.map(item => item.id), ...cards.map(card => card.family)])
      + field('task', tr("c020","Task"), tr("c046","Example: object-detection, image-classification. You can enter tasks for other domains."), cards.map(card => card.task))
      + field('adapter', tr("c047","Connection adapter (optional)"), tr("c048","Leave empty to compare using the model family name."), adapters.map(item => item.id))
      + field('license', tr("c049","Usage terms or license (optional)"), tr("c050","Record the name stated by the source. An empty value means unconfirmed. The app does not grant usage approval."))
      + field('parent_card', tr("c051","Parent model card (optional)"), tr("c052","Record the existing card ID used for training, if available."), cards.map(card => card.id))
      + area('known_limits', tr("c053","Known limitations (optional)"), tr("c054","Enter unsupported targets or input conditions, one per line."))
      + area('note', tr("c055","Notes (optional)"), tr("c056","Enter any additional information.")) + '</div></fieldset>'
      + ("<div class=\"registration-assessment\" data-key=\"registration-assessment\"><h3>"+esc(tr("c057","Information to prepare before registration"))+"</h3><p>") + esc(a.missing.length ? tr("c058","Missing fields: ") + a.missing.join(', ') + tr("c059",". Incomplete drafts can also be saved.") : tr("c060","The basic fields are complete. You can save the draft and use it during registration.")) + '</p>'
      + (a.hfInvalid ? ("<p>"+esc(tr("c061","Enter the Hugging Face repository ID as organization/model-name. Your current input can still be saved as a draft."))+"</p>") : '')
      + '<p data-key="registration-adapter">' + esc(adapterText) + '</p>'
      + (a.adapter ? ("<p>"+esc(tr("c062","Required adapter fields: "))) + esc(a.adapter.needs.join(', ') || tr("c063","Not recorded in the list")) + '</p>' + (a.adapter.note ? '<p>' + esc(a.adapter.note) + '</p>' : '') : '')
      + (a.duplicate ? '<p>' + (a.fresh ? tr("c064","A card with this ID is in the server list: ") : tr("c065","A card with this ID was in the last received list: ")) + esc(a.id) + (esc(tr("c066",". Saving a draft does not overwrite the existing card. "))+"<button class=\"quiet-link\" data-action=\"registration-existing\" data-id=\"") + esc(a.id) + ("\">"+esc(tr("c067","View existing card"))+"</button></p>") : '') + '</div>'
      + '<div class="registration-save-state" role="status" data-key="registration-save-state"><strong>' + esc(appMessage(state) || status) + '</strong>'
      + (state.savedAt ? ("<p>"+esc(tr("c068","Last saved: "))) + esc(new Date(state.savedAt).toLocaleString(root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR')) + '</p>' : '') + '</div>'
      + ("<div class=\"registration-actions\"><button class=\"button primary\" data-action=\"registration-save\">"+esc(tr("c069","Save draft"))+"</button>")
      + (state.hasSaved && state.dirty ? '<button class="button secondary-button" data-action="registration-restore"' + (locked ? ' disabled' : '') + (">"+esc(tr("c070","Restore saved version"))+"</button>") : '')
      + ("<button class=\"button secondary-button\" data-action=\"registration-close\">"+esc(tr("c071","Collapse"))+"</button></div><p class=\"field-help\">"+esc(tr("c072","This app keeps one draft per server address. Unsaved input remains only in this view."))+"</p>")
      + renderPreparation(state, connected) + '</section>';
  }
  function renderPreparation(state, connected) {
    const p = state.preparation || {status:'idle'}, d = state.draft;
    const why = state.command?.busy || state.command?.unresolved ? tr("c073","Check the earlier registration request's outcome first.")
      : !state.canPrepare ? tr("c074","This workspace does not support server information lookup.")
      : !connected ? tr("c075","Connect to the server to retrieve this information.")
      : d.source !== 'hf' ? tr("c076","Server lookup currently supports only Hugging Face models. Input from this source can be kept as a draft.")
      : !/^[\w.-]+\/[\w.-]+$/.test(d.name.trim()) ? tr("c077","Enter a repository ID as organization/model-name first.") : '';
    const fmt = value => value === null || value === undefined || value === '' ? tr("c078","No information") : typeof value === 'object' ? JSON.stringify(value) : String(value);
    let html = ("<section class=\"registration-server\" data-key=\"registration-server\" aria-labelledby=\"registration-server-title\"><h3 id=\"registration-server-title\">"+esc(tr("c079","Check proposed registration information on the server"))+"</h3>")
      + ("<p>"+esc(tr("c080","The server reads model information from Hugging Face. This lookup does not save or deploy a model card."))+"</p>")
      + '<button class="button secondary-button" data-action="registration-prepare"' + (why || p.status === 'loading' ? ' disabled' : '') + '>'
      + (p.status === 'loading' ? tr("c081","Retrieving model information…") : p.status === 'ready' ? tr("c082","Retrieve the latest information again") : tr("c083","Retrieve model information from the server")) + '</button>'
      + (why ? '<p class="field-help">' + esc(why) + '</p>' : '')
      + '<div class="registration-query-status" role="status"><p>' + esc(appMessage(p) || '') + '</p>'
      + (p.detail ? '<p>' + esc(p.detail) + '</p>' : '') + '</div>';
    if (p.status === 'ready' && p.result) {
      const r = p.result, c = r.candidate;
      const tier = {production:tr("c084","Production classification"), test_only:tr("c085","Test-only restriction"), blocked:tr("c086","Import and deployment restricted")}[c.license_tier] || tr("c087","Classification unconfirmed");
      const fields = [['family',tr("c019","Model family")], ['task',tr("c020","Task")], ['license',tr("c088","License")], ['adapter',tr("c089","Connection adapter")]];
      html += '<div class="registration-prepared" data-key="registration-prepared"><h4>' + esc(r.card_id) + '</h4>'
        + ("<p>"+esc(tr("c090","Retrieved: "))) + esc(new Date(p.received_at).toLocaleString(root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR')) + (esc(tr("c091"," · result for the inputs of this lookup."))+"</p>")
        + ("<div class=\"registration-comparison\"><table><caption>"+esc(tr("c092","Compare input, source, and proposed registration values"))+"</caption><thead><tr><th scope=\"col\">"+esc(tr("c093","Field"))+"</th><th scope=\"col\">"+esc(tr("c094","My input"))+"</th><th scope=\"col\">"+esc(tr("c095","Source information"))+"</th><th scope=\"col\">"+esc(tr("c096","Proposed registration value"))+"</th></tr></thead><tbody>")
        + fields.map(([field,label]) => '<tr><th scope="row">' + label + '</th><td>' + esc(fmt(r.declared[field])) + '</td><td>' + esc(fmt(r.resolved[field])) + '</td><td>' + esc(fmt(c[field])) + '</td></tr>').join('') + '</tbody></table></div>'
        + ("<p>"+esc(tr("c097","Source information takes priority when available. Empty fields use your input or card defaults."))+"</p>")
        + ("<dl><dt>"+esc(tr("c098","Proposed classification"))+"</dt><dd>") + esc(tier) + ("</dd><dt>"+esc(tr("c099","Parent model"))+"</dt><dd>") + esc(fmt(c.parent_card)) + '</dd>'
        + ("<dt>"+esc(tr("c100","Export support"))+"</dt><dd>") + (c.export_supported ? tr("c101","Classified as a supported family") : tr("c102","Currently unsupported")) + '</dd>'
        + ("<dt>"+esc(tr("c103","Compatibility reference check"))+"</dt><dd>") + (r.compat.ok ? tr("c104","Server reference check passed") : tr("c105","Some items need review")) + '</dd></dl>'
        + ("<p>"+esc(tr("c106","Classification and reference checks do not establish model performance or successful execution."))+"</p>")
        + (r.exists ? ("<p class=\"registration-existing\">"+esc(tr("c107","The same card is already registered: "))) + esc(r.existing.card_id) + (esc(tr("c108",". This lookup did not update the existing card."))+"</p>") : ("<p>"+esc(tr("c109","No card with the same ID was registered at the time of this lookup."))+"</p>"))
        + (r.conflicts.length ? ("<h4>"+esc(tr("c110","Differences between input and source"))+"</h4><ul>") + r.conflicts.map(x => '<li>' + esc(x.field) + tr("c111",": input ") + esc(fmt(x.declared)) + tr("c112"," → source ") + esc(fmt(x.resolved)) + '</li>').join('') + '</ul>' : '')
        + (r.missing.length ? ("<h4>"+esc(tr("c113","Information to complete"))+"</h4><ul>") + r.missing.map(x => '<li>' + esc(x.field) + ': ' + esc(x.why) + '</li>').join('') + '</ul>' : ("<p>"+esc(tr("c114","The server reported no missing fields."))+"</p>"))
        + (c.known_limits.length ? ("<h4>"+esc(tr("c115","Known limitations"))+"</h4><ul>") + c.known_limits.map(x => '<li>' + esc(x) + '</li>').join('') + '</ul>' : '')
        + (c.note ? ("<p>"+esc(tr("c116","Proposed note: "))) + esc(c.note) + '</p>' : '')
        + (r.exists ? '<button class="button secondary-button" data-action="registration-existing" data-id="' + esc(r.card_id) + ("\">"+esc(tr("c067","View existing card"))+"</button>")
          : state.canRegister ? '<button class="button primary" data-action="registration-review"' + (why ? ' disabled' : '') + (">"+esc(tr("c117","Review registration"))+"</button>")
          : ("<p class=\"field-help\">"+esc(tr("c118","To register, enable new model registration when changing the workspace from the app menu."))+"</p>")) + '</div>';
    }
    if (state.confirmation) {
      const c = state.confirmation.card;
      html += ("<section class=\"registration-confirm\" data-key=\"registration-confirm\" aria-labelledby=\"registration-confirm-title\"><h4 id=\"registration-confirm-title\">"+esc(tr("c119","Register this model on the server?"))+"</h4>")
        + '<p>' + esc(c.card_id) + ("</p><p>"+esc(tr("c120","Server: "))) + esc(state.origin) + '</p>'
        + ("<p>"+esc(tr("c121","Classification: "))) + esc({production:tr("c084","Production classification"), test_only:tr("c085","Test-only restriction"), blocked:tr("c086","Import and deployment restricted")}[c.license_tier]) + tr("c122"," · adapter: ") + esc(c.adapter || tr("c078","No information")) + '</p>'
        + ("<p>"+esc(tr("c123","Saves a new model card using the information reviewed above. Existing cards are not overwritten. Device deployment and search execution are separate steps."))+"</p>")
        + '<div class="registration-actions"><button class="button primary" data-action="registration-submit"' + (!connected ? ' disabled' : '') + (">"+esc(tr("c124","Register model on server"))+"</button>")
        + ("<button class=\"button secondary-button\" data-action=\"registration-cancel\">"+esc(tr("c125","Back"))+"</button></div></section>");
    }
    return html + '</section>';
  }
  function renderCommand(state, connected) {
    const c = state.command;
    if (!c || c.outcome === 'idle') return '';
    return ("<section class=\"panel registration-command\" data-key=\"registration-command\" role=\"status\"><h2>"+esc(tr("c126","Model registration outcome"))+"</h2><p>") + esc(appMessage(c)) + '</p>'
      + (c.card_id ? '<p>' + esc(c.card_id) + '</p>' : '')
      + (c.unresolved ? '<button class="button secondary-button" data-action="registration-refresh"' + (!connected || c.busy ? ' disabled' : '') + (">"+esc(tr("c127","Retrieve processing records again"))+"</button>") : '')
      + (c.outcome === 'saved' ? '<button class="button secondary-button" data-action="registration-existing" data-id="' + esc(c.card_id) + ("\">"+esc(tr("c128","View registered card"))+"</button>") : '')
      + (c.command_id ? ("<details><summary>"+esc(tr("c129","Request identifier"))+"</summary><code>") + esc(c.command_id) + '</code></details>' : '') + '</section>';
  }
  root.EfantasModelRegistration = {createStore, assess, render};
  if (typeof module === 'object' && module.exports) module.exports = root.EfantasModelRegistration;
})(globalThis);
