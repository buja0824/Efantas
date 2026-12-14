/* Native bridge owns discovery, credentials and setup. The renderer only presents choices. */
(function(root){
  'use strict';
  let bridge,setup,state={},flow={},source={},inputs={},kind='camera',advanced=false,remoteUser='',remoteHost='',lanUser='',deviceExpanded=false;
  let inputsRequested=false;
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const text=(key,fallback,values={})=>esc(tr(key,fallback,values));
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  // Only SetupFlow's app-owned sidecars are translated. Probe/installer/source
  // messages without a key remain literal, even if they resemble an app label.
  const flowText=(row,field='message')=>row?.[field+'_key']?tr(row[field+'_key'],row[field]||'',row[field+'_values']||{}):row?.[field]||'';
  const publish=()=>document.dispatchEvent(new Event('connections-changed'));
  const icons={local:'<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 21h8M12 16v5"/>',remote:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/>',camera:'<rect x="3" y="7" width="18" height="13" rx="2"/><circle cx="12" cy="13" r="3"/><path d="m7 7 2-3h6l2 3"/>',file:'<path d="M6 3h8l4 4v14H6zM14 3v5h4m-8 4 5 3-5 3z"/>',screen:'<rect x="2" y="4" width="20" height="15" rx="2"/><path d="M8 22h8M12 19v3"/>',refresh:'<path d="M19 12a7 7 0 1 1-2.05-4.95"/><path d="M17 3.5v3.8h-3.8"/>'};
  const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6">${icons[name]||icons.local}</svg>`;
  const busy=()=>flow.busy||source.busy;
  function startCards(){
    return `<div class="setup-choices" aria-label="${text('connection_view.target_aria',"Analysis device")}">
      ${[['local',tr('connection_view.local',"Analyze on this PC"),tr('connection_view.local_help',"Use this PC’s camera, video files, or screen.")],['remote',tr('connection_view.remote',"Analyze on another device"),tr('connection_view.remote_help',"Use an embedded device or another PC’s camera and videos. Embedded analysis currently supports NVIDIA Jetson.")]].map(([key,title,desc])=>`<button class="setup-choice ${flow.target===key?'selected':''}" data-setup-target="${key}" ${flow.busy?'disabled':''} aria-pressed="${flow.target===key}">${icon(key)}<strong>${esc(title)}</strong><span>${esc(desc)}</span></button>`).join('')}
    </div>`;
  }
  function lanSection(){
    if(flow.target!=='remote')return '';
    const lan=flow.lan||{}, waiting=['scanning','verifying'].includes(lan.phase), disabled=flow.busy||waiting;
    return `<section class="setup-lan" aria-label="${text('connection_view.lan_aria',"Devices on this network")}"><h3>${text('connection_view.lan_title',"Find devices on this network")}</h3><p>${text('connection_view.lan_help',"Devices appear here when discovery is enabled. No connection is made before you select one.")}</p><button class="button secondary-button" data-lan-scan ${disabled?'disabled':''}>${waiting?tr('connection_view.lan_loading',"Checking devices…"):tr('connection_view.lan_scan',"Find nearby devices")}</button><p role="status">${esc(flowText(lan))}</p>${(lan.rows||[]).length?`<label class="setup-lan-user">${text('connection_view.login',"Device username")}<input id="lan-user" autocomplete="off" placeholder="${text('connection_view.user_example',"Example: user")}" value="${esc(lanUser)}"></label><div class="setup-devices">${lan.rows.map(r=>`<article class="setup-lan-device"><div><strong>${esc(r.name)}</strong><span class="badge">${text('connection_view.not_connected',"Not connected")}</span></div><p>${esc(r.model)} · ${esc(r.host)} · SSH ${Number(r.port)}</p><small>${text('connection_view.advertised_id',"Advertised device ID:")} ${esc(r.device_id)}</small><p>${r.supported?tr('connection_view.lan_supported',"Your saved SSH key and device ID are checked before you confirm the connection."):tr('connection_view.lan_unsupported',"Easy setup does not support this SSH port or tool location. Check Advanced connection settings.")}</p><button class="button secondary-button" data-lan-use="${esc(r.id)}" ${disabled||!r.supported?'disabled':''}>${text('connection_view.lan_use',"Check this device")}</button></article>`).join('')}</div>`:''}<p class="settings-note">${text('connection_view.lan_note',"The device may not have an API server. Discovery uses installed tools or this PC’s server, which also handles analysis control. SSH keys are used; passwords are not saved.")}</p></section>`;
  }
  const shared=()=>root.EfantasWorkbenchStatus?.connectionSummary({photo:root.EfantasDesktop?.photoTasks?.assistantSnapshot?.()?.state,server:root.EfantasDesktop?.provider?.snapshot?.(),connection:state,origin:state.origin,mode:root.EfantasDesktop?.mode})||{ready:state.state==='ready'&&state.closed!==true,readonly:false,label:tr('connection.summary.idle',"Not connected")};
  function deviceSection(){
    if(shared()?.ready===true&&!deviceExpanded)return `<section class="panel setup-panel setup-connected"><div class="setup-section-title"><span class="setup-number">✓</span><div><h2>${state.profile?.work_target==='local'?tr('connection_view.local_connected',"Connected to this PC"):tr('connection_view.device_connected',"Connected to the analysis device")}</h2><p>${esc(state.profile?.name||tr('connection_view.saved_connection',"Saved connection"))} · ${text('connection_view.analysis_next',"Choose a photo, video, camera or screen in New analysis.")}</p></div></div><button class="button secondary-button" data-setup-change>${text('connection_view.change_device',"Change device")}</button></section>`;
    const rows=flow.rows||[];
    return `<section class="panel setup-panel"><div class="setup-section-title"><span class="setup-number">1</span><div><h2>${text('connection_view.where',"Choose analysis device")}</h2><p>${text('connection_view.remember',"Your choice is saved. You can change it later.")}</p></div></div>${startCards()}
      <div class="setup-status" role="status" aria-live="polite">${flow.busy?'<span class="setup-spinner" aria-hidden="true"></span>':''}<span>${esc(flowText(flow)||tr('connection_view.choose_device',"Choose a device."))}</span></div>
      ${flow.phase==='installing'?`<progress max="4" value="${Number(flow.step)||1}" aria-label="${text('connection_view.prepare_progress',"Analysis environment preparation")}"></progress>`:''}
      <div class="setup-devices">${rows.map(r=>`<button class="setup-device" data-setup-connect="${esc(r.id)}" ${flow.busy?'disabled':''}><span><strong>${esc(flowText(r,'title'))}</strong><small>${esc(r.previous?tr('connection_view.previous_device',"Previously used device"):r.name)}</small></span><span>${r.address===state.origin&&state.state==='ready'?tr('connection_view.reconnect',"Reconnect"):tr('connection_view.connect',"Connect")} →</span></button>`).join('')}</div>
      ${flow.target&&!flow.busy&&!rows.length?`<div class="setup-prepare">${flow.can_prepare?`${flow.target==='local'?'<p>'+text('connection_view.local_prepare_help',"Prepare this PC for analysis. An NVIDIA GPU and CUDA are required, and additional downloads may be needed.")+'</p>':'<p>'+text('connection_view.remote_prepare_help',"Enter the connection information once. Ports and the PC address are configured automatically.")+'</p><div class="setup-address"><label>'+text('connection_view.login',"Device username")+'<input id="setup-user" autocomplete="off" placeholder="'+text('connection_view.user_example',"Example: user")+'" value="'+esc(remoteUser)+'"></label><label>'+text('connection_view.device_address',"Device address")+'<input id="setup-host" autocomplete="off" placeholder="'+text('connection_view.address_example',"Example: device.example")+'" value="'+esc(remoteHost)+'"></label></div>'}<button class="button primary" data-setup-prepare>${text('connection_view.prepare_device',"Prepare this device")}</button>`:'<p>'+text('connection_view.installer_required',"Run the integrated installer once to prepare devices in the app. Connect to an existing server in Advanced settings.")+'</p>'}</div>`:''}
      ${lanSection()}${flow.target?`<button class="button secondary-button" data-setup-refresh ${flow.busy?'disabled':''}>${text('connection_view.find_device_again',"Find devices again")}</button>`:''}</section>`;
  }
  function sourceSection(){
    const ready=shared()?.ready===true;const rows=(inputs.rows||[]).filter(r=>kind==='camera'?r.type==='camera':r.type!=='camera');
    const sourceRows=`<div class="setup-devices">${rows.map(r=>`<button class="setup-device" data-source-select="${esc(r.id)}" aria-pressed="${r.selected===true}" ${!r.usable||source.busy?'disabled':''}><span><strong>${esc(r.label)}</strong>${r.reason?`<small>${esc(r.reason)}</small>`:''}</span><span>${r.selected?text('source.selected',"Selected"):text('source.use',"Select input")}</span></button>`).join('')}</div>`;
    const cameraTitle=rows.find(r=>r.selected)?.label||tr('source.choose_camera',"Choose a camera");
    // While the list loads or after it failed, say so instead of showing an empty camera list.
    const cameraEmpty=inputs.phase==='loading'?text('connection_view.loading_videos',"Loading video inputs…"):inputs.error?text('connection_view.video_failed',"The input list could not be loaded. Check the device connection and try again."):text('connection_view.camera_empty',"No cameras found yet.");
    const cameraRefresh=`<button type="button" class="button secondary-button source-icon-button" data-source-refresh ${source.busy?'disabled':''} aria-label="${text('source.refresh_cameras',"Refresh camera list")}">${icon('refresh')}</button>`;
    const cameraList=`<div class="source-camera-row"><details class="input-dropdown source-camera-dropdown" data-key="source-camera-dropdown" data-preserve-open><summary><span>${esc(cameraTitle)}</span><span class="input-dropdown-chevron" aria-hidden="true">▼</span></summary><div class="input-dropdown-body">${sourceRows}${!rows.length?'<p>'+cameraEmpty+'</p>':''}</div></details>${cameraRefresh}</div>`;
    return `<section class="panel setup-panel ${!ready?'setup-pending':''}"><div class="setup-section-title"><span class="setup-number">2</span><div><h2>${text('connection_view.which_video',"Choose video input")}</h2><p>${ready?tr('connection_view.video_ready',"Choose a camera or video on the connected device."):tr('connection_view.video_waiting',"Connect a device to find its video inputs.")}</p></div></div>
      ${ready?`<div class="setup-source-tabs" role="group" aria-label="${text('connection_view.video_kind',"Input type")}">${[['camera',tr('connection_view.camera',"Camera")],['file',tr('connection_view.video_file',"Video file")],['screen',tr('connection_view.screen',"PC screen")]].map(([k,title])=>`<button aria-pressed="${kind===k}" class="setup-source-tab ${kind===k?'selected':''}" data-setup-source="${k}">${icon(k)}${esc(title)}</button>`).join('')}</div>
      ${inputs.phase==='loading'?'<p role="status">'+text('connection_view.loading_videos',"Loading video inputs…")+'</p>':inputs.error?'<p role="alert">'+text('connection_view.video_failed',"The input list could not be loaded. Check the device connection and try again.")+'</p>':''}
      ${kind!=='screen'?`<p class="source-list-note">${kind==='camera'?text('source.count',"Cameras found: {count}. Choose the device to use.",{count:rows.length}):text('source.changes_later',"The choice applies to your next plan. Current analysis continues.")}</p>${kind==='camera'?cameraList:sourceRows}${kind!=='camera'&&!rows.length&&inputs.phase==='ready'?'<p>'+text(kind==='camera'?'connection_view.camera_empty':'connection_view.video_empty',kind==='camera'?"No cameras found yet.":"No video files found yet.")+'</p>':''}`:`<p>${inputs.screen_allowed?tr('connection_view.screen_allowed',"Use this PC’s entire screen or a selected region as video input."):tr('connection_view.screen_local_only',"Screen input is available when analyzing on this PC.")}</p><button class="button primary" data-source-screen ${!inputs.screen_allowed||source.busy?'disabled':''}>${text('connection_view.pick_screen',"Choose screen to capture")}</button>`}
      ${kind==='file'?`<button class="button secondary-button" data-source-file ${source.busy?'disabled':''}>${text('connection_view.find_file',"Browse videos on this PC")}</button>${inputs.file?`<p>${esc(inputs.file)}</p><button class="button primary" data-source-upload ${source.busy?'disabled':''}>${text('connection_view.send_file',"Send to the analysis device")}</button>`:''}`:''}
      ${source.upload?.busy?'<progress aria-label="'+text('connection_view.uploading',"Sending video")+'"></progress><button class="button secondary-button" data-source-cancel>'+text('connection_view.cancel_upload',"Cancel video transfer")+'</button>':''}
      <p class="settings-note" role="status">${esc(source.message||'')}</p>
      <button class="button secondary-button" data-source-refresh ${source.busy?'disabled':''}>${text('connection_view.find_video_again',"Find video inputs again")}</button>
      ${source.selection?`<div class="setup-selected"><strong>${text('connection_view.selected_video',"Selected input:")} ${esc(source.selection.label)}</strong>${source.selection.usable?'<a href="#progress" class="button primary">'+text('connection_view.next_request',"Next: enter a target")+' →</a>':'<p>'+text('connection_view.video_not_ready',"Continue when the video input is ready.")+'</p>'}</div>`:''}`:''}</section>`;
  }
  function healthDetails(){
    if(!state.health)return '';
    const rows=[['connection_view.health_mode',"Server mode",state.health.mode],['connection_view.health_device',"Connected device",state.health.device_host],['connection_view.health_last_ok',"Last successful device report",state.health.last_ok_at],['connection_view.health_error',"Last device error",state.health.last_error]];
    return '<section class="connection-health"><h3>'+text('connection_view.health_heading',"Last connection check")+'</h3><p>'+text('connection_view.health_note',"These are the last received device records. They do not indicate that an analysis is currently running.")+'</p><dl>'+rows.filter(([, ,value])=>value).map(([key,label,value])=>{const field={'connection_view.health_mode':'mode','connection_view.health_device':'device_host','connection_view.health_last_ok':'last_ok_at','connection_view.health_error':'last_error'}[key],valueKey=state.health_keys?.[field];return '<dt>'+text(key,label)+'</dt><dd>'+esc(valueKey?tr(valueKey,value):value)+'</dd>';}).join('')+'</dl></section>';
  }
  function render(){
    const summary=shared(),ready=summary?.ready===true;
    const photo=root.EfantasDesktop?.photoTasks?.assistantSnapshot?.()?.state||{},canAnalyze=ready&&summary.analysisAllowed!==false&&summary.readonly!==true&&photo.supported!==false&&photo.can_write!==false;
    return `<div class="page-heading"><div><span class="eyebrow">${text('connection_view.eyebrow',"Quick start")}</span><h1>${text('connection_view.device_heading',"Connect an analysis device")}</h1><p>${text('connection_view.device_intro',"Choose where to analyze. After connecting, select your input in New analysis.")}</p></div></div>
      ${root.EfantasLLMSetup?.render()||''}${deviceSection()}
      ${ready?`<section class="panel setup-panel setup-analysis-next" aria-label="${text('connection_view.next_analysis',"Start a new analysis")}"><h2>${canAnalyze?text('connection_view.ready_analysis',"You can start an analysis"):summary.readonly?text('connection_view.readonly_heading',"This connection is read-only"):summary.analysisAllowed===false?text('workbench.next_permission_title',"This connection does not allow analysis requests."):photo.supported===false?text('connection_view.unsupported_heading',"Check support for common analysis"):text('connection_view.blocked_heading',"Check analysis readiness")}</h2><p role="status">${esc(summary?.label||tr('connection_view.connected',"Connected"))}</p><div class="welcome-actions"><a class="button primary" href="#photo-tasks">${canAnalyze?text('connection_view.next_analysis',"Start a new analysis"):text('connection_view.inspect_analysis',"View analysis status")} →</a><a class="button secondary-button" href="#preparation">${text('connection_view.check_preparation',"Check preparation")}</a></div></section>`:''}
      <details class="panel setup-advanced setup-legacy" data-key="legacy-device-source" data-preserve-open><summary>${text('connection_view.legacy_source',"Video source for device search (legacy)")}</summary><p>${text('connection_view.legacy_help',"Use this only for continuous device search. Start photo and video analysis in New analysis.")}</p>${sourceSection()}</details>
      <details class="panel setup-advanced" ${advanced?'open':''}><summary>${text('connection_view.advanced',"Advanced connection settings")}</summary>${root.EfantasCompatibility?.banner()||''}<p>${text('connection_view.advanced_help',"Set an address, SSH connection, permissions, or camera transfer here.")}</p><div class="welcome-actions"><button class="button secondary-button" data-connection-action="advanced">${text('connection_view.advanced_open',"Open connection options")}</button><button class="button secondary-button" data-connection-action="source" ${!ready?'disabled':''}>${text('connection_view.source_open',"Open input options")}</button><button class="button secondary-button" data-connection-action="check" ${!state.origin||state.busy?'disabled':''}>${text('connection_view.check_connection',"Check connection")}</button></div><p>${text('connection_view.origin',"Connection address:")} <code>${esc(state.origin||tr('connection_view.origin_empty',"Not connected yet"))}</code></p><p>${esc(flowText(state))}</p>${healthDetails()}</details>`;
  }
  document.addEventListener('click',event=>{
    const e=event.target.closest('button,a');if(!e)return;
    // Rendering can synchronously reuse this button for a different action.
    // Finish the original click before reading any newly patched attributes.
    if(e.hasAttribute('data-lan-scan')){setup?.scanLan();return;}
    if(e.dataset.lanUse){setup?.useLan(e.dataset.lanUse,lanUser.trim());return;}
    if(e.hasAttribute('data-setup-change')){deviceExpanded=true;publish();return;}
    if(e.dataset.setupTarget){root.location.hash='connections';setup?.begin(e.dataset.setupTarget);return;}
    if(e.hasAttribute('data-setup-refresh')){setup?.discover(flow.target);return;}
    if(e.dataset.setupConnect){setup?.connectDevice(e.dataset.setupConnect);return;}
    if(e.hasAttribute('data-setup-prepare')){setup?.prepare(flow.target,flow.target==='remote'?`${remoteUser.trim()}@${remoteHost.trim()}`:'');return;}
    if(e.dataset.setupSource){kind=e.dataset.setupSource;publish();return;}
    const picker=root.EfantasPlatform.sourcePicker;
    if(e.dataset.sourceSelect!==undefined){const list=e.closest?.('.source-camera-dropdown');if(list){list.open=false;list.querySelector('summary')?.focus({preventScroll:true});}picker?.selectInline(e.dataset.sourceSelect);return;}
    if(e.hasAttribute('data-source-refresh')){picker?.loadInline();return;}
    if(e.hasAttribute('data-source-file')){picker?.pickInlineFile();return;}
    if(e.hasAttribute('data-source-upload')){picker?.sendInlineFile();return;}
    if(e.hasAttribute('data-source-screen')){picker?.captureInline();return;}
    if(e.hasAttribute('data-source-cancel')){picker?.cancelUpload();return;}
    const action=e.dataset.connectionAction;
    if(action==='open'){root.location.hash='connections';return;}
    if(action==='advanced'){root.EfantasPlatform.settingsApi?.openWorkspace();return;}
    if(action==='preview'){root.EfantasPlatform.settingsApi?.openPreview();return;}
    if(action==='source'){picker?.choose();return;}
    if(action==='check'){bridge?.check();return;}
  });
  document.addEventListener('input',e=>{if(e.target.id==='lan-user')lanUser=e.target.value;if(e.target.id==='setup-user')remoteUser=e.target.value;if(e.target.id==='setup-host')remoteHost=e.target.value;});
  // The legacy input section shares the look but keeps its own open state (data-preserve-open).
  document.addEventListener('toggle',e=>{if(e.target.matches?.('.setup-advanced:not(.setup-legacy)'))advanced=e.target.open;},true);
  root.EfantasConnections={render,startCards,snapshot:()=>({...state})};
  root.EfantasPlatform.ready.then(()=>{
    const picker=root.EfantasPlatform.sourcePicker;
    picker?.stateChanged.connect(raw=>{source=JSON.parse(raw);publish();});picker?.refresh();
    picker?.inlineChanged.connect(raw=>{inputs=JSON.parse(raw);publish();});
    setup=root.EfantasPlatform.setupFlow;
    setup?.stateChanged.connect(raw=>{flow=JSON.parse(raw);publish();});setup?.refresh();
    bridge=root.EfantasPlatform.connectionApi;if(!bridge){state.state='preview';return;}
    bridge.stateChanged.connect(raw=>{const next=JSON.parse(raw);if(JSON.stringify(next)!==JSON.stringify(state)){state=next;publish();}
      if(state.state==='ready'&&picker&&!inputsRequested){inputsRequested=true;picker.loadInline();}
    });bridge.refresh();
  });
})(globalThis);
