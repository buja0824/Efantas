/* Zoom/help use native desktop.json; pane sizes use local renderer preferences. */
(function (root) {
  'use strict';
  const state = { ready: false, term_help: false, term_help_delay: 1500, motion: true, language: root.EfantasLocale?.language?.() || 'ko', zoom: 100, error: '', pending: false };
  let bridge;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const t=(key,values={})=>root.EfantasLocale.t(key,values);
  const text=(key,values={})=>esc(t(key,values));
  let query='', scope='all';
  // Search app-owned names/descriptions only, never values, keys or server data.
  const cards=[
    ['language','[data-key="app-language"]','app','settings.language_heading','p2.shell.settings.aliases.language'],
    ['llm','[data-key="llm-setup-card"]','app server','assistant.ui.connection','p2.shell.settings.aliases.llm'],
    ['face-blur','[data-key="face-blur-settings"]','server','features.section.face-blur-settings.title','p2.shell.settings.aliases.face-blur'],
    ['local','#local-llm','server','local_models.local_llm','p2.shell.settings.aliases.local'],
    ['sllm','.sllm-preparation','app server','sllm_preparation.heading','p2.shell.settings.aliases.sllm'],
    ['installation','[data-key="app-installation"]','environment','installation.heading','p2.shell.settings.aliases.installation'],
    ['compatibility','[data-key="compatibility"]','environment','compatibility.title','p2.shell.settings.aliases.compatibility'],
    ['default-models','[data-key="default-models"]','server','compatibility.models.title','p2.shell.settings.aliases.default-models'],
    ['capacity','[data-key="capacity"]','environment','compatibility.capacity.title','p2.shell.settings.aliases.capacity'],
    ['server-llm','[data-key="search-insights"]','server','device_legacy.server_models_by_purpose','p2.shell.settings.aliases.server-llm'],
    ['help','[data-key="app-term-help"]','app','settings.help_heading','p2.shell.settings.aliases.help'],
    ['screen','[data-key="app-screen"]','app','settings.screen_heading','p2.shell.settings.aliases.screen'],
    ['motion','[data-key="app-motion"]','app','settings.motion_heading','p2.shell.settings.aliases.motion'],
    ['close','[data-key="app-close"]','app','settings.close_heading','p2.shell.settings.aliases.close'],
    ['live-hud','[data-key="app-live-hud"]','app','settings.live_hud_heading','p2.shell.settings.aliases.live-hud'],
    ['panels','[data-key="app-panels"]','app','settings.panels','p2.shell.settings.aliases.panels']
  ];
  const normalize=value=>String(value??'').normalize('NFKC').toLocaleLowerCase().trim();
  function searchTerms(card){
    return normalize([...(root.EfantasLocale.searchTerms?.(card[4],'')||[]),...['ko','en'].map(language=>root.EfantasLocale.tFor?.(language,card[3],{},'')||'')].join(' '));
  }
  function toolbar(){
    return '<section class="settings-browser" aria-label="'+text('settings.search.heading')+'"><label for="settings-query">'+text('settings.search.heading')+'</label><input id="settings-query" type="search" value="'+esc(query)+'" placeholder="'+text('settings.search.placeholder')+'" autocomplete="off"><div class="settings-browser-tools"><label for="settings-scope">'+text('settings.search.scope')+'</label><select id="settings-scope">'+['all','app','server','environment'].map(id=>'<option value="'+id+'"'+(id===scope?' selected':'')+'>'+text('settings.scope.'+id)+'</option>').join('')+'</select><button type="button" class="button secondary-button" data-settings-clear>'+text('settings.search.clear')+'</button></div><p class="settings-note">'+text('settings.search.note')+'</p><p id="settings-search-count" class="settings-note" role="status"></p><a href="#analysis-blocks">'+text('settings.search.analysis')+'</a></section>';
  }
  function applyFilter(){
    const main=root.document.querySelector('#main');if(!main?.querySelector('#settings-query'))return;
    const terms=normalize(query).split(/\s+/).filter(Boolean);let count=0;
    for(const card of cards){
      const node=main.querySelector(card[1]);if(!node)continue;
      node.dataset.settingsItem=card[0];node.dataset.settingsScope=card[2];
      const content=searchTerms(card),compact=content.replace(/\s+/g,'');
      const visible=(scope==='all'||card[2].split(' ').includes(scope))&&terms.every(term=>content.includes(term)||compact.includes(term));
      node.hidden=!visible;if(visible)count++;
      // Do not inject children after patch(): unkeyed form nodes must stay put.
      node.dataset.settingsLabel=t(card[2]==='app server'?'settings.scope.llm':('settings.scope.'+card[2]));
    }
    main.querySelector('#settings-search-count').textContent=t(count?'settings.search.count':'settings.search.empty',{count});
  }
  function reveal(node){
    if(typeof node==='string')node=root.document.querySelector(node);
    if(!node||!root.document.querySelector('#main')?.contains(node))return false;
    const card=cards.find(row=>node.closest(row[1]));if(!card)return false;
    query='';scope='all';
    const input=root.document.querySelector('#settings-query'),select=root.document.querySelector('#settings-scope');
    if(input)input.value='';if(select)select.value='all';applyFilter();return true;
  }
  function installation(){
    const info=state.installation;
    return '<section class="panel app-settings-card" data-key="app-installation"><h2>'+text('installation.heading')+'</h2><p>Efantas '+esc(state.app_version||t('installation.development'))+'</p>'+(info?.items?.length?info.items.map(i=>'<article data-key="installation-'+esc(i.root)+'"><h3>'+esc(i.label)+' : '+esc(i.version)+'</h3><p>'+text('installation.desktop')+': '+text(i.app?'installation.installed':'installation.removed')+'</p>'+i.servers.map(s=>'<p>'+esc(s.label)+' : '+text(({installed:'installation.installed',installing:'installation.installing',failed:'installation.failed'})[s.status]||'installation.check')+' : '+text('installation.port')+' '+esc(s.port)+'</p>').join('')+'<details data-key="installation-help-'+esc(i.root)+'" data-preserve-open><summary>'+text('installation.manage')+'</summary><p>'+text('installation.add')+'</p><p>'+text('installation.tools')+'</p><code>'+esc(i.root)+'</code></details></article>').join(''):'<p>'+esc(info?.empty||t('installation.loading'))+'</p>')+'<p>'+esc(info?.note||t('installation.compatibility'))+'</p><p>'+text('installation.remote')+'</p></section>';
  }
  function publish() {
    root.EfantasLocale.setLanguage(state.language);
    root.EfantasTermHelp?.setDelay(state.term_help_delay);
    root.EfantasTermHelp?.setEnabled(state.ready && state.term_help);
    root.EfantasMotion?.setEnabled(state.motion);
    document.dispatchEvent(new Event('app-settings-changed'));
  }
  // Live input display items are a renderer preference (live-hud.js), so the card works without the native bridge.
  function liveHudCard() {
    const hud=root.EfantasLiveHud;if(!hud)return '';
    const p=hud.prefs();
    return `<section class="panel app-settings-card" data-key="app-live-hud"><h2>${text('settings.live_hud_heading')}</h2><label class="settings-switch" for="app-live-hud-show"><span>${text('settings.live_hud_show')}<small>${text('settings.live_hud_detail')}</small></span><input id="app-live-hud-show" type="checkbox" role="switch" ${p.show?'checked':''}></label><fieldset class="live-hud-fields" ${p.show?'':'disabled'}><legend>${text('settings.live_hud_fields')}</legend>${hud.FIELDS.map(field=>`<label><input type="checkbox" data-live-hud-field="${esc(field)}" ${p.fields[field]?'checked':''}>${text('live_hud.'+field+'_option')}</label>`).join('')}</fieldset><p class="settings-note">${text('settings.live_hud_note')}</p></section>`;
  }
  function receive(raw) {
    const value = JSON.parse(raw);
    Object.assign(state, { ready: true, pending: false, term_help: value.term_help === true,
      term_help_delay: Number.isInteger(value.term_help_delay) ? value.term_help_delay : 1500, motion: value.motion !== false, language: ['ko','en'].includes(value.language) ? value.language : state.language, zoom: value.zoom, close_action: ['minimize','quit'].includes(value.close_action) ? value.close_action : '', error: value.error || '', installation:value.installation, app_version:value.app_version, sllm_preferences:value.sllm_preferences });
    publish();
  }
  function update(value) {
    if (!state.ready || state.pending) return;
    state.pending = true; state.error = ''; publish();
    if (bridge) { bridge.update(JSON.stringify(value)); return; }
    try {
      const field = Object.keys(value)[0];
      root.EfantasPlatform.preferences.setStored(({term_help:'term-help',term_help_delay:'term-help-delay',motion:'motion',language:'language'})[field], value[field]);
      state[field] = value[field];
    } catch (_) { state.error = t('settings.save_error'); }
    state.pending = false; publish();
  }
  function render(localLLM = '') {
    const disabled = !state.ready || state.pending ? 'disabled' : '';
    const seconds=root.EfantasLocale.number(state.term_help_delay/1000,{maximumFractionDigits:1});
    const diagnosis=root.EfantasLocale.diagnostics();
    const connection=root.EfantasWorkbenchStatus?.connectionSummary();
    const connectionNote=connection?'<p class="settings-connection-summary" role="status"><strong>'+text('settings.analysis_connection')+':</strong> '+esc(connection.label)+' <a href="#connections">'+text('settings.open_connection')+'</a></p>':'';
    return `<div class="page-heading"><div><span class="eyebrow">${text('settings.eyebrow')}</span><h1>${text('settings.heading')}</h1><p>${text('settings.intro')}</p></div></div>${toolbar()}${connectionNote}
      <section class="panel app-settings-card" data-key="app-language" aria-labelledby="app-language-heading"><h2 id="app-language-heading">${text('settings.language_heading')}</h2><label class="settings-zoom" for="app-language"><span>${text('settings.language_label')}</span><select id="app-language" aria-describedby="app-language-note" ${disabled}>${root.EfantasLocale.supported().map(row=>`<option value="${row.code}" ${row.code===state.language?'selected':''}>${esc(row.label)}</option>`).join('')}</select></label><p id="app-language-note" class="settings-note">${text('settings.language_note')}</p><details data-key="app-language-details" data-preserve-open><summary>${esc(root.EfantasLocale.t('settings.language_details',{},"Translation coverage and server language"))}</summary><p class="settings-note">${text('settings.translation_scope')}</p><p class="settings-note">${text('settings.translation_credit')}</p><p class="settings-note">${diagnosis.response_language?text('settings.server_language',{language:diagnosis.response_language}):text('settings.server_language_unknown')}</p>${diagnosis.server_support===false?`<p class="notice">${text('settings.server_language_unsupported')}</p>`:''}</details></section>
      ${root.EfantasLLMSetup?.render() || ''}
      ${root.EfantasTaskExtensions?.renderFaceBlurSettings?.() || ''}
      ${localLLM}
      ${root.EfantasSllmPreparation?.render(state, !!bridge) || ''}
      ${installation()}
      ${root.EfantasCompatibility?.render() || ''}
      <section class="panel app-settings-card" data-key="app-term-help" aria-labelledby="term-help-heading">
        <div class="settings-section-heading"><div><h2 id="term-help-heading">${text('settings.help_heading')}</h2><p>${text('settings.help_intro')}</p></div><span class="settings-delay">${text('settings.seconds',{seconds})}</span></div>
        <label class="settings-switch" for="term-help-enabled"><span>${text('settings.help_enable')}<small>${text('settings.help_delay_note',{seconds})}</small></span><input id="term-help-enabled" type="checkbox" role="switch" ${state.term_help ? 'checked' : ''} ${disabled}></label>
        <label class="settings-zoom" for="term-help-delay">${text('settings.help_delay')}<input id="term-help-delay" type="number" required min="0.5" max="10" step="0.1" value="${state.term_help_delay/1000}" ${disabled}></label>
        <p class="settings-note">${text('settings.help_default')}</p>
        <div class="term-help-demo"><span class="eyebrow">${text('settings.help_demo')}</span><p><span data-help-label>${text('settings.confidence')}</span><span class="term-demo-value">0.50</span></p><small>${text('settings.help_demo_note')}</small></div>
        <p class="settings-note">${text('settings.help_keyboard',{seconds})}</p>
      </section>
      ${bridge ? `<section class="panel app-settings-card" data-key="app-screen"><h2>${text('settings.screen_heading')}</h2><label class="settings-zoom" for="app-zoom">${text('settings.zoom')}<select id="app-zoom" ${disabled}>${Array.from(new Set([70,80,90,100,110,120,130,140,150,state.zoom])).sort((a,b)=>a-b).map(v=>`<option value="${v}" ${v===state.zoom?'selected':''}>${v}%</option>`).join('')}</select></label></section>` : ''}
      <section class="panel app-settings-card" data-key="app-motion"><h2>${text('settings.motion_heading')}</h2><label class="settings-switch" for="app-motion-enabled"><span>${text('settings.motion_enable')}<small>${text('settings.motion_detail')}</small></span><input id="app-motion-enabled" type="checkbox" role="switch" ${state.motion?'checked':''} ${disabled}></label><p class="settings-note">${text('settings.motion_note')}</p></section>
      ${bridge ? `<section class="panel app-settings-card" data-key="app-close"><h2>${text('settings.close_heading')}</h2><label class="settings-zoom" for="app-close-action">${text('settings.close_action')}<select id="app-close-action" ${disabled}>${['ask','minimize','quit'].map(v=>`<option value="${v}" ${v===(state.close_action||'ask')?'selected':''}>${text('settings.close_'+v)}</option>`).join('')}</select></label><p class="settings-note">${text('settings.close_note')}</p></section>` : ''}
      ${liveHudCard()}
      <section class="panel app-settings-card" data-key="app-panels"><h2>${text('settings.panels')}</h2><p class="panel-layout-note">${text('settings.panels_note')}<br>${text('settings.panels_keyboard')}</p><button type="button" class="button secondary-button" data-reset-panel-layout>${text('settings.panels_reset')}</button></section>
      <p id="app-settings-status" class="settings-note" role="status">${esc(state.error || t(!state.ready?'settings.loading':state.pending?'settings.saving':'settings.saved'))}</p>`;
  }
  document.addEventListener('change', event => {
    if(event.target.id==='settings-scope'&&['all','app','server','environment'].includes(event.target.value)){scope=event.target.value;applyFilter();return;}
    if (event.target.matches('[data-sllm-policy]') && bridge && event.target.checkValidity()) {
      const field = event.target.dataset.sllmPolicy;
      const preferences = {...state.sllm_preferences, [field]:field === 'idle_minutes' ? Number(event.target.value) : event.target.value};
      update({sllm_preferences:preferences});
    }
    if (event.target.id === 'app-language' && ['ko','en'].includes(event.target.value)) update({language:event.target.value});
    if (event.target.id === 'term-help-enabled') update({term_help: event.target.checked});
    if (event.target.id === 'term-help-delay' && event.target.checkValidity()) update({term_help_delay: Math.round(Number(event.target.value)*1000)});
    if (event.target.id === 'app-zoom' && bridge) update({zoom: Number(event.target.value)});
    if (event.target.id === 'app-motion-enabled') update({motion: event.target.checked});
    if (event.target.id === 'app-live-hud-show' && root.EfantasLiveHud) { root.EfantasLiveHud.setPrefs({...root.EfantasLiveHud.prefs(), show: event.target.checked}); document.dispatchEvent(new Event('app-settings-changed')); }
    if (event.target.matches?.('[data-live-hud-field]') && root.EfantasLiveHud?.FIELDS.includes(event.target.dataset.liveHudField)) { const p = root.EfantasLiveHud.prefs(); root.EfantasLiveHud.setPrefs({...p, fields: {...p.fields, [event.target.dataset.liveHudField]: event.target.checked}}); }
    if (event.target.id === 'app-close-action' && bridge && ['ask','minimize','quit'].includes(event.target.value)) update({close_action: event.target.value === 'ask' ? '' : event.target.value});
  });
  document.addEventListener('input',event=>{if(event.target.id==='settings-query'){query=event.target.value.slice(0,200);applyFilter();}});
  document.addEventListener('click',event=>{if(event.target.closest('[data-settings-clear]')){query='';scope='all';const input=document.querySelector('#settings-query'),select=document.querySelector('#settings-scope');if(input){input.value='';select.value='all';applyFilter();input.focus({preventScroll:true});}}});
  document.addEventListener('server-language-changed',()=>document.dispatchEvent(new Event('app-settings-changed')));
  function afterRender(){
    // Settings can be the first visited page. Attach the read-only extension
    // state and card handlers without requiring a previous analysis-page visit.
    root.EfantasTaskExtensions?.install?.(root.EfantasPlatform);
    root.EfantasTaskExtensions?.afterRender?.();
    applyFilter();
  }
  root.EfantasAppSettings = { render, afterRender, reveal, snapshot: () => ({...state}), filterSnapshot:()=>({query,scope}) };
  root.EfantasPlatform.ready.then(() => {
    bridge = root.EfantasPlatform.settingsApi;
    if (bridge) { bridge.stateChanged.connect(receive); bridge.refresh(); }
    else { const delay = root.EfantasPlatform.preferences.get('term-help-delay', 1500); state.term_help_delay = Number.isInteger(delay) && delay >= 500 && delay <= 10000 ? delay : 1500; state.ready = true; const startLanguage=root.EfantasLocale.language(); state.language=['ko','en'].includes(root.EfantasPlatform.preferences.get('language',startLanguage))?root.EfantasPlatform.preferences.get('language',startLanguage):startLanguage; state.term_help = root.EfantasPlatform.preferences.get('term-help', true) !== false; state.motion=root.EfantasPlatform.preferences.get('motion',true)!==false; publish(); }
  });
})(globalThis);
