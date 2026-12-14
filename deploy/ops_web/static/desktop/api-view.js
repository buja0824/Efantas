/* Server-connected screens share the desktop shell. Snapshot updates retain existing DOM nodes. */
(function (root) {
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)||fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  function faceBlurCaption(event){
    if(!event?.image)return '';
    const meta=event.imageBlur,blur=meta&&['all','partial','none'].includes(meta.blur)&&['app_identity','app_general','out_identity','out_general','strict','unknown_run'].includes(meta.rule)?meta.blur:'unknown';
    const status=blur==='all'?tr('analysis.face_blur.all',"The server applied face blurring."):blur==='partial'?tr('analysis.face_blur.partial',"The server applied blurring to some faces."):blur==='none'?tr('analysis.face_blur.none',"Server face blurring was not applied to this image."):tr('analysis.face_blur.unknown',"The server did not provide a verified face-blur status for this image.");
    return status+(['all','partial'].includes(blur)?' '+tr('analysis.face_blur.limitation',"Undetected faces may remain. This does not guarantee full anonymization."):'');
  }
  const $ = selector => document.querySelector(selector);
  const key = node => node.nodeType === 1 ? node.id || node.getAttribute('data-key') : null;
  const compatible = (a, b) => a && a.nodeType === b.nodeType && a.nodeName === b.nodeName && key(a) === key(b);
  let keep = null;                       // the control a move took the focus from, given it back once the whole patch is done
  function patch(parent, fresh) {
    const outer = keep;                  // a patch a blur handler runs inside another one keeps its own
    keep = null;
    try { patchNodes(parent, fresh); }
    finally {
      const node = keep;
      keep = outer;
      if (node?.isConnected && (!document.activeElement || document.activeElement === document.body)) node.focus({ preventScroll: true });
    }
  }
  function patchNodes(parent, fresh) {
    const keyed = new Map([...parent.childNodes].filter(key).map(node => [key(node), node]));
    [...fresh.childNodes].forEach((next, index) => {
      let current = key(next) ? keyed.get(key(next)) : parent.childNodes[index];
      if (!compatible(current, next)) current = next.cloneNode(true);
      if (parent.childNodes[index] !== current) {
        // Moving a node blurs the focus inside it. A refresh that drops an earlier sibling (a status notice) moves the
        // kept nodes back into place, so give the focus back, or a keyboard or screen-reader user is left nowhere. Only
        // when the move dropped it to the body: a blur handler that sent the focus elsewhere keeps its choice. It goes
        // back once the whole patch is done: focusing lays the page out, and on a half-patched page scroll anchoring
        // would move a scroll container. Until then the control counts as focused, so its value and children are kept.
        // A blur handler that took this node (or the one it goes before) out makes the browser stop the move with a
        // NotFoundError: the snapshot still has the node, so put it in place, without the focus (by then the moved node
        // is out of its place: taken out of the page, or put elsewhere by the handler; and a handler that changes the
        // page on the way out may have meant the focus to stay away).
        const focused = document.activeElement, held = focused && current.contains?.(focused) ? focused : null;
        let moved = true;
        try { parent.insertBefore(current, parent.childNodes[index] || null); }
        catch (error) {
          if (error?.name !== 'NotFoundError') throw error;
          moved = false;
          parent.insertBefore(current, parent.childNodes[index] || null);
        }
        const dropped = !document.activeElement || document.activeElement === document.body;
        if (moved && held && held.isConnected && dropped) keep = held;
      }
      if (current.nodeType !== 1) {
        if (current.nodeValue !== next.nodeValue) current.nodeValue = next.nodeValue;
        return;
      }
      // Opt-in disclosure state belongs to the reader, not the polling snapshot.
      const highlighted=current.classList.contains('pane-navigation-target');
      for (const attr of [...current.attributes]) if (!next.hasAttribute(attr.name) && !(highlighted&&['class','data-pane-highlight'].includes(attr.name)) && !(attr.name === 'open' && next.hasAttribute('data-preserve-open')) && !(['data-role-focus','tabindex'].includes(attr.name) && current.hasAttribute('data-role-focus'))) current.removeAttribute(attr.name);
      for (const attr of next.attributes) {
        if(attr.name==='open'&&current.hasAttribute('data-preserve-open')&&next.hasAttribute('data-preserve-open'))continue;
        const value=attr.name==='class'&&highlighted?[...new Set([...attr.value.split(/\s+/),'pane-navigation-target'])].join(' '):attr.value;
        if(current.getAttribute(attr.name)!==value)current.setAttribute(attr.name,value);
      }
      // checked attributes stop updating the live property after a user toggles
      // an input. Rebase/reset must also clear those interacted-with choices.
      if (current.tagName === 'INPUT' && ['checkbox', 'radio'].includes(current.type)) current.checked = next.checked;
      const active = current === document.activeElement || current === keep;
      if (!active && ['INPUT', 'SELECT', 'TEXTAREA'].includes(current.tagName)) current.value = next.value;
      if (!active || !['INPUT', 'TEXTAREA'].includes(current.tagName)) patchNodes(current, next);
    });
    while (parent.childNodes.length > fresh.childNodes.length) {
      // Taking out a node with the focus inside runs its blur handlers first; one that took the node out itself makes the
      // browser throw a NotFoundError, though the node is gone as the snapshot asks.
      try { parent.lastChild.remove(); } catch (error) { if (error?.name !== 'NotFoundError') throw error; }
    }
  }
  const navigationGlyphs={
    connections:'M8 4v5m8-5v5M5 9h14v3a7 7 0 0 1-14 0zM12 19v3',
    settings:'M9 3h6l1 4 4 1v8l-4 1-1 4H9l-1-4-4-1V8l4-1zM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
    preparation:'M6 3h12v18H6zM9 7l1 1 2-2m-3 7 1 1 2-2m1-5h3m-3 6h3M9 18h7',
    roadmap:'M5 21V4m0 1h12l-2.5 4L17 13H5',
    'analysis-results':'M3 4h18v16H3zM5 16l4-5 4 4 3-3 3 4M8 8h.01',
    'task-models':'m12 3 9 5-9 5-9-5zM3 8v9l9 5 9-5V8M12 13v9',
    'task-documents':'M5 3h9l5 5v13H5zM14 3v5h5M8 12h8m-8 4h6',
    operations:'M3 17a9 9 0 1 1 18 0M7 17h10m-5 0 4-7',
    models:'m12 3 9 5-9 5-9-5zM3 8v9l9 5 9-5V8M12 13v9',
    tools:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
    experiments:'M9 3h6M10 3v6L4.6 18.6A1.6 1.6 0 0 0 6 21h12a1.6 1.6 0 0 0 1.4-2.4L14 9V3M7 15h10',
    // Shown only once the preparation summary reads ready.
    'preparation-ready':'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12l3 3 5-6'
  };
  function navigationIcon(route){const path=navigationGlyphs[route];return path?'<svg class="icon api-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+path+'"/></svg>':null;}
  function paintNavigationIcons(){
    document.querySelectorAll('#navigation [data-route]').forEach(link=>{const value=navigationIcon(link.dataset.route==='preparation'&&link.dataset.preparationReady==='true'?'preparation-ready':link.dataset.route),slot=link.querySelector('span');if(value&&slot)slot.innerHTML=value;});
  }
  function paintConnectionLabel(node,summary){
    if(!node||!summary)return;
    let link=node.querySelector('[data-connection-summary]');
    if(!link){
      link=document.createElement('a');link.href='#connections';link.className='connection-status';link.dataset.connectionSummary='true';
      const dot=document.createElement('i');dot.className='status-dot';dot.setAttribute('aria-hidden','true');
      const label=document.createElement('span');label.className='connection-status-text';
      link.append(dot,label);node.replaceChildren(link);
    }
    link.children[0].className='status-dot'+(summary.state==='off'?' off':summary.state==='checking'?' pending':summary.state==='idle'?' idle':'');
    link.dataset.state=summary.tone;link.title=summary.label;link.setAttribute('aria-label',summary.label+' : '+tr('route.connections.title',"Device connection"));
    link.querySelector('.connection-status-text').textContent=summary.label;
    node.dataset.connectionState=summary.state;
  }
  function mount(bridge, platform, host) {
    const workflow = root.EfantasWorkflow, flags = workflow.capabilities(platform);
    const sampleMode = platform.restoreControl ? 'restore' : platform.sampleControl ? 'search' : null;
    const writeLabel = () => workflow.connectionLabel(flags, sampleMode);
    const workspaceOrigin = host.storageOrigin || host.origin;
    const photoViews=root.EfantasWorkspace.photoViews, photoRoute=route=>Object.hasOwn(photoViews,route);
    const flow = root.EfantasPromptFlow.create(platform.promptFlow, platform, workspaceOrigin, () => render());
    const provider = root.EfantasApi.createProvider({ bridge, preferences: platform.preferences, origin: workspaceOrigin });
    const workspaceStore = root.EfantasWorkspace.createStore(platform.preferences);
    const initialWorkspace = workspaceStore.snapshot();
    const ui = { state: provider.snapshot(), route: 'home', filter: 'all', verdict:'all', recent:'all', track:'all', query: '', workbenchQuery:'', camera: 'all', selected: null,
      guide: initialWorkspace.guide, featuresOpen: false, operationDetails: {aux: !!initialWorkspace.details.aux, policy: !!initialWorkspace.details.policy} };
    const monitor = root.EfantasMonitor.create(platform.monitorApi, () => {if(ui.route==='monitor')render();});
    const operations = root.EfantasOperations.createStore(bridge);
    ui.operations = operations.snapshot();
    const models = root.EfantasModels.createStore(bridge);
    ui.models = models.snapshot();
    const registration = root.EfantasModelRegistration.createStore(platform.preferences, workspaceOrigin, platform.registrationApi, platform.registrationControl);
    ui.registration = registration.snapshot();
    const chainControl = root.EfantasChainControls.create(platform.chainControl, platform.preferences, workspaceOrigin, () => ui.models, () => ui.state.connected, render);
    const modelDeploy = root.EfantasModelDeploy.create(platform.deployControl, platform.preferences, workspaceOrigin, () => ui.models, () => ui.state.connected, render);
    const promotion = root.EfantasPromotion.createStore(bridge);
    ui.promotion = promotion.snapshot();
    const promotionControl = root.EfantasPromotionControls.create(platform.promotionControl, platform.preferences, workspaceOrigin,
      () => ui.promotion, () => ui.state.connected, render);
    const configuration = root.EfantasConfiguration.createStore(bridge, initialWorkspace.details);
    ui.configuration = configuration.snapshot();
    const layerGraph = root.EfantasLayerGraph.create(bridge,platform.preferences,workspaceOrigin,
      ()=>({state:ui.state,models:ui.models,configuration:ui.configuration}),()=>{if(ui.route==='chain')render();});
    const configRestore = root.EfantasConfigRestore.create(platform.configRestore, () => ui.configuration, () => ui.state.connected, render);
    const stop = root.EfantasSearchStop.create(platform.stopControl || platform.commandTracker, () => ui.state, render);
    const restart = root.EfantasSearchRestart.create(platform.restartControl || platform.commandTracker, () => ui.configuration, () => ui.state, render);
    const tasks = root.EfantasTasks.createStore(bridge, initialWorkspace.details);
    ui.tasks = tasks.snapshot();
    const domains = root.EfantasDomains.createStore(bridge, platform.preferences, workspaceOrigin);
    ui.domains = domains.snapshot();
    const newSearch = root.EfantasSearchRestart.create(platform.searchControl || platform.commandTracker, () => ui.configuration, () => ui.state, render,
      {preferences:platform.preferences, origin:workspaceOrigin, domains:{choice:connected=>domains.choice(connected),picker:()=>root.EfantasDomains.picker(ui.domains,ui.state.connected)}});
    const controls = platform.sampleControl ? root.EfantasSampleControls.create(platform.sampleControl, platform.preferences, workspaceOrigin, () => ui.state, render,
      { choice: () => domains.choice(ui.state.connected), picker: () => root.EfantasDomains.picker(ui.domains, ui.state.connected) }) : null;
    const restore = platform.restoreControl ? root.EfantasRestoreControls.create(platform.restoreControl, () => ui.configuration, () => ui.state.connected, render) : null;
    const feedback = root.EfantasFeedback.create(platform.feedbackApi, platform.preferences, () => ui.state, render);
    const insights = root.EfantasSearchInsights.create(platform.searchInsights, render);
    const roleContext = () => ({photo:photoTasks.assistantSnapshot().state,photoReadAt:photoTasks.assistantSnapshot().state.last_read_at,state:ui.state,sample:!!sampleMode,models:ui.models,configuration:ui.configuration,domains:ui.domains,monitor:monitor.snapshot(),
      commands:[newSearch.snapshot(),restart.snapshot(),stop.snapshot(),chainControl.snapshot(),modelDeploy.snapshot(),configRestore.snapshot()]});
    const roleSteps = root.EfantasRoleSteps.create(platform.preferences,workspaceOrigin,roleContext,render);
    const photoTasks = root.EfantasPhotoTasks.create(platform.photoTasks, () => { if (photoRoute(ui.route)||['home','roadmap','connections','experiments','preparation','settings','models'].includes(ui.route)||globalThis.EfantasAssistantGuide?.enabled()) render(); });
    const localLlm = root.EfantasLocalLLM.create(platform.localLlm, () => { if (ui.route === 'settings') render(); });
    const taskDocuments = root.EfantasTaskDocuments.create(platform.taskDocuments, () => { if (ui.route === 'task-documents') render(); });
    const serverTools = root.EfantasServerTools.create(platform.serverTools,render);
    let setupDeployment=null;
    const firstSetup=root.EfantasFirstSetup.create(platform.firstSetup,state=>{
      // Preparation is an inline next action; background reads never change the user's page.
      if(['home','roadmap','connections','preparation'].includes(ui.route)||photoRoute(ui.route))render();
    },body=>{setupDeployment=body;location.hash='models';});
    // Preparation is read at startup and when the connection turns ready. A read that failed meanwhile
    // (or never ran) is retried when the roadmap or home needs it, at most every 15 seconds.
    let preparationRetryAt=0;
    const retryPreparation=()=>{
      if(!['roadmap','home'].includes(ui.route)||photoTasks.assistantSnapshot()?.state?.connection!=='ready')return;
      if(!['waiting','error'].includes(firstSetup.snapshot().status)||Date.now()-preparationRetryAt<15000)return;
      preparationRetryAt=Date.now();setTimeout(()=>firstSetup.refresh(),0);
    };
    $('#navigation').insertAdjacentHTML('beforeend',("<a href=\"#tools\" data-route=\"tools\"><span>"+navigationIcon('tools')+"</span><span>"+esc(tr("workflow.context.tools","Server tools"))+"</span></a>"));
    const experiments = root.EfantasExperiments.create(platform.preferences,workspaceOrigin,roleContext,flow,render,() => {
      if (typeof platform.photoTasks?.refresh !== 'function') return false;
      photoTasks.action('refresh'); return true;
    });
    const workspace = root.EfantasWorkspace.bind(workspaceStore, (state, kind) => {
      ui.guide = state.guide;
      if (kind === 'mode') {
        ui.operationDetails = {aux: !!state.details.aux, policy: !!state.details.policy};
        configuration.details(!!state.details.configuration);
        tasks.setDetailDefaults(state.details);
      }
      render();
    });
    const icons = {
      home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z"/>',
      search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
      layers: '<rect x="5" y="3" width="16" height="15" rx="2"/><path d="M17 21H4a1 1 0 0 1-1-1V7m6 2h8m-8 4h5"/>',
      compass: '<circle cx="12" cy="12" r="9"/><path d="m16 8-2 6-6 2 2-6Z"/>',
      sliders: '<path d="M5 3v18M19 3v18M12 3v18M2 8h6M9 16h6M16 7h6"/>',
      camera: '<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
      arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
      refresh: '<path d="M20 12a8 8 0 1 1-2.34-5.66L20 9"/><path d="M20 4v5h-5"/>',
    };
    const icon = name => '<svg class="icon api-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (icons[name] || icons.compass) + '</svg>';
    $('#navigation').insertAdjacentHTML('beforeend', '<a href="#operations" data-route="operations"><span>' + icon('sliders') + ("</span><span>"+esc(tr("route.operations.title","Operations"))+"</span></a>"));
    $('#navigation').insertAdjacentHTML('beforeend', '<a href="#experiments" data-route="experiments"><span>' + navigationIcon('experiments') + ("</span><span>"+esc(tr("route.experiments.title","Experiment notes"))+"</span></a>"));
    $('#navigation').insertAdjacentHTML('beforeend', ("<a href=\"#models\" data-route=\"models\" aria-label=\""+esc(tr("workflow.stage.models.title","Model library"))+"\"><span>") + icon('layers') + ("</span><span>"+esc(tr("workflow.stage.models.title","Model library"))+"</span></a><a href=\"#chain\" data-route=\"chain\" aria-label=\""+esc(tr("workflow.stage.chain.title","Execution chain"))+"\"><span>") + icon('compass') + ("</span><span>"+esc(tr("workflow.stage.chain.title","Execution chain"))+"</span></a>"));
    // Only here, where it becomes "Refresh server", does this button refresh; elsewhere it opens samples or settings.
    $('#preview-settings>span:first-child').dataset.icon = 'refresh';
    document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon); });
    $('#navigation').insertAdjacentHTML('beforeend', '<a href="#tasks" data-route="tasks"><span>' + icon('layers') + ("</span><span>"+esc(tr("route.tasks.title","Tasks"))+"</span></a>"));
    $('#navigation').insertAdjacentHTML('beforeend', '<a href="#domains" data-route="domains"><span>' + icon('compass') + ("</span><span>"+esc(tr("workflow.stage.domains.title","Domains"))+"</span></a>"));
    $('#navigation').insertAdjacentHTML('beforeend', '<a href="#configuration" data-route="configuration"><span>' + icon('sliders') + ("</span><span>"+esc(tr("workflow.stage.configuration.title","Active settings"))+"</span></a>"));
    $('.workspace-tag .sample-tag').textContent = sampleMode ? tr("compatibility.check.sample","Practice") : Object.values(flags).some(Boolean) ? tr("device_legacy.work","Work") : tr("device_graph.read_only","Read only");
    $('.workspace-status>div').textContent = writeLabel();
    $('.sidebar-foot>span').textContent = tr("shell.version_hint","Version details in settings");
    $('#preview-settings>span:last-child').textContent = tr("device_legacy.refresh_server","Refresh server");
    $('#footer-detail').textContent = sampleMode ? tr("shell.status.sample","Practice: no real device control") : tr("shell.status.receipts","{features}",{features:writeLabel()});
    document.body.classList.add('api-mode');
    const camera = id => {
      const item=ui.state.cameras.find(item=>item.id===id);
      return item?.appNameKey?{...item,name:tr(item.appNameKey,item.name)}:item||{id,name:tr('device_legacy.camera_information_unavailable',"Camera information unavailable"),frameAge:null};
    };
    const eventText=(event,field)=>root.EfantasApi.eventText?.(event,field)??event[field];
    const when = value => value ? new Date(value).toLocaleString(root.EfantasLocale?.language()==='en'?'en-US':'ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) : tr("shell.time.none","Time unavailable");
    const labels = () => ({ deploying: tr("device_operations.preparing","Preparing"), running: tr("device_operations.searching","Searching"), stopped: tr("device_operations.stopped","Stopped"), ended: tr("device_view.ended","Ended"), error: tr("device_legacy.execution_failed","Execution failed"), unknown: tr("sllm_preparation.state.unavailable","Status needs checking") });
    const score = event => root.EfantasApi.scoreInfo(event);
    const header = (title, description) => '<div class="page-heading" data-key="heading"><div><div class="eyebrow">'+esc(tr("shell.heading.server","Server connection"))+'</div><h1>' + title + '</h1><p>' + description + '</p></div><span class="badge">' + (restore ? tr("shell.sample.restore","Sample restore practice") : controls ? tr("shell.sample.search","Sample search practice") : writeLabel()) + '</span></div>';
    const guide = content => ui.guide ? '<div class="guide-panel" data-key="guide">' + icon('compass') + ("<div><strong>"+esc(tr("device_legacy.step_by_step_guidance","Step-by-step guidance"))+"</strong><p>") + content + '</p></div></div>' : '';
    function notice() {
      const state = ui.state;
      if (state.connected && state.stream === 'connected') return '';
      const waiting = state.connection === 'loading';
      const title = state.connected ? tr("shell.connection.events","Reconnecting to updates") : waiting ? tr("shell.connection.wait","Waiting for the server") : state.connection === 'invalid' ? tr("shell.connection.invalid","Could not read the server response") : tr("shell.connection.failed","Could not connect to the server");
      const detail = state.connected ? tr("shell.connection.poll","Status is refreshed every 10 seconds.") : state.lastUpdated ? tr("shell.connection.received","Last received: {at}. The displayed status may be out of date.",{at:when(state.lastUpdated)}) : tr("shell.connection.empty","No data received yet. Check that the server is running and the address is correct.");
      return '<div class="connection-notice" role="status" data-key="connection"><div><strong>' + title + '</strong><p>' + esc(detail) + ("</p></div><button class=\"button secondary-button\" data-action=\"refresh\">"+esc(tr("device_legacy.refresh","Refresh"))+"</button></div>");
    }
    function scene(event) {
      const caption = event ? camera(event.cameraId).name + ' · ' + when(event.timestamp) : tr("device_legacy.detection_scene","Detection scene");
      const blurError=event?.imageError?.code==='face_safe_unavailable',blurReason=event?.imageError?.reason;
      const blurFailure=blurReason==='models_missing'?tr('analysis.face_blur.models_missing',"The face detector is missing. Download it in face-blurring settings to display this image."):blurReason==='anonymized_copy_missing'?tr('analysis.face_blur.copy_missing',"A blurred copy is missing. Create new evidence in a new run."):blurReason==='processing_failed'?tr('analysis.face_blur.processing_failed',"Face blurring failed. The original image was not displayed instead."):tr('analysis.face_blur.unavailable',"The image was not displayed because face-blurring rules could not be met.");
      const content = event?.image
        ? '<img data-key="image-' + event.id + '" src="' + esc(event.image) + '" alt="' + esc(tr('device_view.scene_alt',"Detection scene saved on the server: {caption}",{caption})) + '">'
        : '<div class="api-no-image"'+(blurError?' role="alert"':'')+'>' + icon('camera') + '<strong>' + (blurError?esc(blurFailure):event?.hasThumbnail && event.imageStatus !== 'missing' ? ui.state.connected ? tr("device_legacy.loading_image","Loading image") : tr("device_legacy.waiting_for_image_connection","Waiting for image connection") : tr("device_legacy.no_saved_image","No saved image")) + ("</strong><p>"+esc(tr("device_legacy.detection_scenes_saved_on_the_server_appear_here","Detection scenes saved on the server appear here."))+"</p></div>");
      const blurCaption=faceBlurCaption(event),blurStatus=blurCaption?'<p class="api-face-blur-caption">'+esc(blurCaption)+'</p>':'';
      return '<div class="scene api-scene" data-key="scene-' + (event?.id || 'empty') + '"' + (event?.hasThumbnail ? ' data-thumb-id="' + event.id + '"' : '') + '>' + content
        + '<div class="scene-label">' + esc(event ? camera(event.cameraId).name : tr("device_legacy.waiting_for_a_detection_scene","Waiting for a detection scene")) + '<span class="scene-sample">' + (event?.sample ? tr("device_legacy.example_scene","Example scene") : tr("device_legacy.saved_scene","Saved scene")) + ("</span></div><div class=\"scene-bottom\"><span>"+esc(tr("device_legacy.latest_detection_scene","Latest detection scene"))+"</span><span>") + esc(event ? when(event.timestamp) : '') + '</span></div></div>'+blurStatus;
    }
    function delivery(event, detailed=false) {
      const info=root.EfantasApi.deliveryInfo(event);
      if(!info)return '';
      return '<span class="badge replayed-event">'+esc(info.label)+'</span>'+(detailed?'<p class="field-help">'+esc(info.explanation)+("</p><dl class=\"operation-facts\"><dt>"+esc(tr("device_legacy.saved_on_device","Saved on device"))+"</dt><dd>")+esc(when(event.delivery.queuedAt))+("</dd><dt>"+esc(tr("device_legacy.received_by_server","Received by server"))+"</dt><dd>")+esc(when(event.delivery.receivedAt))+'</dd></dl>':'');
    }
    function task() {
      const item = ui.state.task;
      if (!item) return '<div class="task-empty"><h3>' + (ui.state.lastUpdated ? tr("device_legacy.no_search_registered","No search registered") : tr("device_legacy.waiting_for_search_status","Waiting for search status")) + ("</h3><p>"+esc(tr("device_legacy.task_status_received_from_the_server_appears_here","Task status received from the server appears here."))+"</p></div>");
      return '<div class="task-body"><span class="badge ' + (ui.state.connected ? item.status : 'unknown') + '">' + (!ui.state.connected ? tr("device_legacy.last_received","Last received: ") : '') + (item.recovering?tr('lifecycle.recovering',"Recovering the search automatically"):labels()[item.status]) + '</span><h3>' + esc(item.appRequestMissing?tr('device_event.request_missing',"Request not provided"):item.request) + '</h3><p class="task-camera">' + esc(item.cameraIds.map(id => camera(id).name).join(', ') || tr("device_legacy.camera_information_unavailable","Camera information unavailable")) + '</p>'
        + '<div class="task-progress"><div><strong>' + esc(item.stage || tr("device_legacy.detailed_status_unavailable","Detailed status unavailable")) + ("</strong><p>"+esc(tr("device_legacy.deployed","Deployed: "))) + esc(when(item.startedAt)) + ("</p></div></div><div class=\"task-result\"><span>"+esc(tr("device_legacy.retained_candidates_for_this_query","Retained candidates for this query"))+"</span><strong>") + item.matches + ("<small>"+esc(tr("device_legacy.items"," items"))+"</small></strong></div><a class=\"button secondary-button full-width\" href=\"#results\">"+esc(tr("device_legacy.view_detection_results","View detection results "))) + icon('arrow') + '</a>'
        + '</div>';
    }
    function cameraList() {
      return ("<section class=\"panel api-cameras\" data-key=\"cameras\"><div class=\"section-heading\"><h2>"+esc(tr("device_legacy.video_reception","Video reception"))+"</h2></div>") + (ui.state.cameras.length ? ui.state.cameras.map(item => '<div class="api-camera-row" data-key="camera-' + esc(item.id) + '"><strong>' + esc(camera(item.id).name) + '</strong><span>' + (!ui.state.connected ? tr("device_legacy.current_reception_unconfirmed","Current reception unconfirmed") : item.frameAge === null ? tr("device_legacy.video_reception_information_unavailable","Video reception information unavailable") : item.frameAge <= 10 ? tr("device_legacy.recent_frame","Recent frame: ") + Math.round(item.frameAge) + tr("device_legacy.seconds_ago"," seconds ago") : tr("device_legacy.last_frame","Last frame: ") + Math.round(item.frameAge) + tr("device_legacy.seconds_ago"," seconds ago")) + '</span></div>').join('') : ("<p class=\"api-empty\">"+esc(tr("device_legacy.camera_information_is_unavailable","Camera information is unavailable."))+"</p>")) + '</section>';
    }
    function home() {
      const events = ui.state.events;
      const running = ['running', 'deploying'].includes(ui.state.task?.status);
      return header(tr("shell.mine","My workspace"), tr("device_legacy.review_server_tasks_and_the_latest_detection_scenes","Review server tasks and the latest detection scenes.")) + guide(tr("device_legacy.detection_scenes_are_saved_images_check_video_reception_and_the_server_connection_as_well","Detection scenes are saved images. Check video reception and the server connection as well.")) + notice()
        + '<div class="metrics" data-key="metrics">' + [[tr("device_legacy.listed_cameras","Listed cameras"), ui.state.cameras.length, tr("device_legacy.cameras"," cameras")], [ui.state.connected ? tr("device_legacy.active_searches","Active searches") : tr("device_legacy.last_observed_searches","Last observed searches"), running ? 1 : 0, tr("device_view.count_unit"," total")], [tr("device_legacy.candidates_to_review","Candidates to review"), events.filter(item => !item.reviewed).length, tr("device_legacy.items"," items")]].map(([name, count, unit]) => '<div><div><span>' + name + '</span><strong>' + (ui.state.lastUpdated ? count : '-') + '<small>' + unit + '</small></strong></div></div>').join('') + '</div>'
        + ("<div class=\"overview-grid\" data-key=\"overview\"><section class=\"panel\"><div class=\"section-heading\"><h2>"+esc(tr("device_legacy.latest_detection_scene","Latest detection scene"))+"</h2><span class=\"muted\">"+esc(tr("device_legacy.saved_scene","Saved scene"))+"</span></div>") + scene(events[0]) + '</section><section class="panel current-task"><div class="section-heading"><h2>' + (ui.state.connected ? tr("device_legacy.current_search","Current search") : tr("device_legacy.last_received_status","Last received status")) + '</h2></div>' + task() + '</section></div>'
        + cameraList() + ("<section class=\"recent-section\" data-key=\"recent\"><div class=\"section-heading\"><h2>"+esc(tr("device_legacy.recent_detection_candidates","Recent detection candidates"))+"</h2><a class=\"quiet-link\" href=\"#results\">"+esc(tr("device_legacy.all_results","All results →"))+"</a></div>") + (events.length ? '<div class="event-grid">' + events.slice(0, 3).map(event => '<button class="event-card" data-action="open-result" data-id="' + event.id + '" data-key="card-' + event.id + '"><div class="event-thumbnail">' + scene(event) + '</div><div class="event-card-body"><div class="event-meta">' + esc(camera(event.cameraId).name) + '</div><h3>' + esc(eventText(event,'title')) + '</h3>' + delivery(event) + '<div class="event-card-foot">' + (event.reviewed ? tr("device_legacy.reviewed","Reviewed") : tr("local_models.needs_attention","Needs attention")) + ("<span>"+esc(tr("device_legacy.view_evidence","View evidence →"))+"</span></div></div></button>")).join('') + '</div>' : '<div class="panel api-empty">' + (ui.state.lastUpdated ? tr("device_legacy.the_server_has_not_provided_any_detection_candidates","The server has not provided any detection candidates.") : tr("device_legacy.waiting_for_data","Waiting for data.")) + '</div>') + '</section>';
    }
    function search() {
      if (controls) return header(tr("device_legacy.start_a_search","Start a search"), tr("device_legacy.review_the_conditions_and_the_sample_server_s_search_status","Review the conditions and the sample server's search status.")) + guide(tr("device_legacy.review_your_request_before_starting_request_acceptance_and_the_actual_search_state_are_sho","Review your request before starting. Request acceptance and the actual search state are shown separately.")) + notice()
        + '<div class="search-layout" data-key="search">' + controls.panel() + ("<section class=\"panel current-task\"><div class=\"section-heading\"><h2>"+esc(tr("device_legacy.server_search_status","Server search status"))+"</h2></div>") + task() + controls.stopButton() + '</section></div>'
          + root.EfantasCapability.render(ui.state.task?.capability, ui.state);
      return header(tr("device_legacy.review_search_status","Review search status"), (platform.restartControl || platform.searchControl || platform.stopControl) ? tr("device_legacy.review_the_request_conditions_server_response_and_current_execution_state","Review the request conditions, server response, and current execution state.") : tr("device_legacy.this_view_shows_the_status_of_running_tasks","This view shows the status of running tasks.")) + guide(tr("device_legacy.review_the_current_conditions_and_task_status_detection_candidates_remain_in_the_results_v","Review the current conditions and task status. Detection candidates remain in the results view.")) + notice()
        + ((platform.searchControl || newSearch.snapshot().action==='start_search') ? newSearch.panel() : '') + ("<div class=\"search-layout\" data-key=\"search\"><section class=\"panel current-task\"><div class=\"section-heading\"><h2>"+esc(tr("device_legacy.server_search_status","Server search status"))+"</h2></div>") + task() + '</section>' + cameraList() + '</div>' + ((platform.restartControl || restart.snapshot().action==='restart_search') ? restart.panel() : '')
          + stop.panel() + root.EfantasCapability.render(ui.state.task?.capability, ui.state);
    }
    function detail(event) {
      if (!event) return ("<section class=\"panel detail-empty\" data-key=\"detail\"><h2>"+esc(tr("device_legacy.select_a_candidate_to_review","Select a candidate to review"))+"</h2><p>"+esc(tr("device_legacy.view_the_scene_alongside_the_server_s_assessment","View the scene alongside the server's assessment."))+"</p></section>");
      return ("<section class=\"panel result-detail\" data-key=\"detail\"><div class=\"section-heading\"><h2>"+esc(tr("device_legacy.candidate_details","Candidate details"))+"</h2><span class=\"badge\">") + (event.reviewed ? tr("device_legacy.reviewed","Reviewed") : tr("local_models.needs_attention","Needs attention")) + '</span></div>' + scene(event)
        + '<div class="detail-content">' + delivery(event,true) + '<div class="detail-meta">' + esc(camera(event.cameraId).name) + '<span>' + esc(when(event.timestamp)) + '</span></div><h2>' + esc(eventText(event,'title')) + '</h2><div class="attribute-list">' + eventText(event,'attributes').map(([name, value]) => '<span><small>' + esc(name) + '</small>' + esc(value) + '</span>').join('') + '</div>'
        + evidenceNotes(event) + '<dl class="operation-facts result-targets">' + root.EfantasApi.targetInfo(event).map(([k,v]) => '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>').join('') + '</dl>'
        + '<div class="score-line"><span>' + esc(score(event).label) + '</span><strong>' + esc(score(event).value) + '</strong></div><p class="field-help">' + esc(score(event).explanation) + ("</p><div class=\"observation\"><h3>"+esc(tr("device_legacy.server_report_and_scene_notes","Server report and scene notes"))+"</h3><p>") + esc(eventText(event,'note')) + ("</p></div><dl class=\"request-origin\"><dt>"+esc(tr("device_legacy.search_request","Search request"))+"</dt><dd>") + esc(event.request || tr("device_legacy.the_request_for_this_event_was_not_provided","The request for this event was not provided.")) + '</dd></dl>'
        + '<div class="detail-actions"><button class="button primary" data-action="review" data-id="' + event.id + '">' + (event.reviewed ? tr("device_legacy.remove_review_mark","Remove review mark") : tr("device_legacy.mark_as_reviewed","Mark as reviewed")) + '</button><button class="button secondary-button" data-action="export" data-id="' + event.id + ("\">"+esc(tr("device_legacy.save_result","Save result"))+"</button></div><p class=\"sample-note\">"+esc(tr("device_legacy.review_marks_are_saved_only_in_this_app_s_local_settings","Review marks are saved only in this app's local settings."))) + (event.sample ? tr("device_legacy.these_results_are_from_a_sample_server"," These results are from a sample server.") : '') + '</p>' + feedback.panel(event) + workspace.evidence(event) + '</div></section>';
    }
    const trackKey=(e,t)=>JSON.stringify([e.trackScope,e.cameraId,t]);
    function filteredEvents(){return ui.state.events.filter(e=>(ui.verdict==='all'||(ui.verdict==='none'?!e.feedback.verdict:e.feedback.verdict===ui.verdict))&&(ui.recent==='all'||Date.now()-Date.parse(e.receivedAt||e.timestamp)<Number(ui.recent)*60000)&&(ui.track==='all'||(e.trackScope&&e.tracks.some(t=>trackKey(e,t)===ui.track))));}
    function alarmFilters(){
      const select=(key,label,rows)=>'<label>'+label+'<select data-alarm-filter="'+key+'">'+rows.map(([k,t])=>'<option value="'+esc(k)+'"'+(ui[key]===k?' selected':'')+'>'+esc(t)+'</option>').join('')+'</select></label>';
      const tracks=new Map();ui.state.events.forEach(e=>{if(e.trackScope)e.tracks.forEach(t=>tracks.set(trackKey(e,t),e.cameraId+tr("device_legacy.target"," · Target ")+t+tr("device_legacy.run"," · Run ")+e.trackScope));});
      return '<div class="alarm-filters" data-key="alarm-filters">'+select('verdict',tr("device_legacy.alert_assessment","Alert assessment"),[['all',tr("device_legacy.all_assessments","All assessments")],['none',tr("device_legacy.not_assessed","Not assessed")],['true_positive',tr("device_view.correct","Correct")],['false_positive',tr("device_legacy.incorrect","Incorrect")],['unsure',tr("device_legacy.unsure","Unsure")]])+select('recent',tr("device_legacy.arrival_time","Arrival time"),[['all',tr("device_legacy.any_time","Any time")],['5',tr("device_legacy.last_5_minutes","Last 5 minutes")],['30',tr("device_legacy.last_30_minutes","Last 30 minutes")],['60',tr("device_legacy.last_hour","Last hour")]])+select('track',tr("device_legacy.tracked_target","Tracked target"),[['all',tr("device_legacy.all_targets","All targets")],...tracks])+'</div>';
    }
    function evidenceNotes(e){
      return (eventText(e,'conditions').length?("<p>"+esc(tr("device_legacy.negated_conditions","Negated conditions: ")))+eventText(e,'conditions').map(([k,v])=>esc(k+': '+v)).join(' · ')+'</p>':'')
        +(Object.keys(e.gates).length?("<p>"+esc(tr("device_legacy.checks_before_assessment","Checks before assessment: ")))+Object.entries(e.gates).map(([k,v])=>esc(({head_visible:tr("device_legacy.head_visible","Head visible"),head_in_frame:tr("device_legacy.head_within_frame","Head within frame")})[k]||k)+': '+esc(v===true?tr("device_view.gate_confirmed","Confirmed"):v===false?tr("device_legacy.not_satisfied","Not satisfied"):tr("device_graph.unknown","Unconfirmed"))).join(' · ')+'</p>':'')
        +(e.unjudged.length?("<p>"+esc(tr("device_legacy.unassessed_conditions","Unassessed conditions: ")))+e.unjudged.map(v=>esc(typeof v==='string'?v:JSON.stringify(v))).join(' · ')+'</p>':'');
    }
    function alarms(){
      const events=filteredEvents().slice(0,30);
      return ("<section class=\"panel monitor-alarms\" data-key=\"monitor-alarms\"><h2>"+esc(tr("device_legacy.recent_alerts","Recent alerts"))+"</h2>")+alarmFilters()+("<p class=\"field-help\">"+esc(tr("device_legacy.the_latest_30_matching_alerts_retained_by_the_server_open_the_details_to_view_each_scene","The latest 30 matching alerts retained by the server. Open the details to view each scene."))+"</p>")+events.map(e=>'<article class="alarm-row" data-key="alarm-'+e.id+'"><button class="quiet-link" data-action="open-result" data-id="'+e.id+'">'+esc(eventText(e,'title'))+'</button><small>'+esc(camera(e.cameraId).name)+' · '+esc(when(e.timestamp))+'</small><p>'+esc(eventText(e,'note'))+'</p>'+feedback.quick(e)+'</article>').join('')+(!events.length?("<p>"+esc(tr("device_legacy.no_alerts_match_these_conditions","No alerts match these conditions."))+"</p>"):'')+'</section>';
    }
    function results() {
      const events = filteredEvents().filter(event => (ui.filter === 'all' || (ui.filter === 'reviewed' ? event.reviewed : !event.reviewed)) && (ui.camera === 'all' || event.cameraId === ui.camera) && (event.title + event.request + (ui.state.cameras.find(item=>item.id===event.cameraId)?.name||uiText("device_legacy.camera_information_unavailable","Camera information unavailable"))).toLowerCase().includes(ui.query.toLowerCase()));
      const cameras = [...ui.state.cameras];
      if (ui.camera !== 'all' && !cameras.some(item => item.id === ui.camera)) cameras.push({ id: ui.camera, name: tr("device_legacy.previous_camera","Previous camera: ") + ui.camera });
      if (!events.some(item => item.id === ui.selected)) ui.selected = events[0]?.id || null;
      return header(tr("device_legacy.review_detection_results","Review detection results"), tr("device_legacy.recent_candidates_retained_by_the_server_review_their_scenes_before_assessing_them","Recent candidates retained by the server. Review their scenes before assessing them.")) + guide(tr("device_legacy.filter_candidates_review_the_details_and_mark_them_as_reviewed","Filter candidates, review the details, and mark them as reviewed.")) + notice()
        + ("<div class=\"results-toolbar\" data-key=\"toolbar\"><div class=\"filter-tabs\" aria-label=\""+esc(tr("device_legacy.review_status_filter","Review status filter"))+"\">") + [['all', tr("features.all","All")], ['unread', tr("local_models.needs_attention","Needs attention")], ['reviewed', tr("device_legacy.reviewed","Reviewed")]].map(([id, name]) => '<button class="' + (ui.filter === id ? 'selected' : '') + '" data-filter="' + id + '" aria-pressed="' + (ui.filter === id) + '">' + name + '</button>').join('') + ("</div><div class=\"results-tools\"><input id=\"result-query\" type=\"search\" placeholder=\""+esc(tr("device_legacy.search_candidates_or_requests","Search candidates or requests"))+"\" aria-label=\""+esc(tr("device_legacy.search_candidates_or_requests","Search candidates or requests"))+"\" value=\"") + esc(ui.query) + ("\"><select id=\"result-camera\" aria-label=\""+esc(tr("device_legacy.camera_filter","Camera filter"))+"\"><option value=\"all\">"+esc(tr("device_legacy.all_cameras","All cameras"))+"</option>") + cameras.map(item => '<option value="' + esc(item.id) + '"' + (ui.camera === item.id ? ' selected' : '') + '>' + esc(camera(item.id).name) + '</option>').join('') + '</select></div></div>'
        + alarmFilters() + '<div class="results-layout" data-key="results"><section class="result-list"><div class="list-caption" data-key="count">' + events.length + (esc(tr("device_legacy.results"," results"))+"<span>"+esc(tr("device_legacy.based_on_the_server_s_retained_list","Based on the server's retained list"))+"</span></div>") + (events.length ? events.map(event => '<div class="result-entry" data-key="entry-'+event.id+'"><button class="result-row ' + (ui.selected === event.id ? 'selected' : '') + '" data-key="row-' + event.id + '" data-action="select" data-id="' + event.id + '" aria-pressed="' + (ui.selected === event.id) + '"><div class="api-row-icon">' + icon('layers') + '</div><div class="row-content"><div class="row-meta">' + esc(camera(event.cameraId).name) + '<span>' + esc(when(event.timestamp)) + '</span></div><h3>' + esc(eventText(event,'title')) + '</h3>' + delivery(event) + '<div class="row-bottom"><span>' + (event.reviewed ? tr("device_legacy.reviewed","Reviewed") : tr("local_models.needs_attention","Needs attention")) + '</span><span>' + esc(score(event).label + ' ' + score(event).value) + '</span></div></div></button>'+feedback.quick(event)+'</div>').join('') : ("<div class=\"empty-results\" data-key=\"empty\"><h3>"+esc(tr("device_legacy.no_matching_candidates","No matching candidates"))+"</h3><p>") + (ui.state.events.length ? tr("device_legacy.try_a_different_search_or_filter","Try a different search or filter.") : ui.state.lastUpdated ? tr("device_legacy.the_server_has_not_provided_any_candidates","The server has not provided any candidates.") : tr("device_legacy.no_server_data_has_been_received_yet","No server data has been received yet.")) + ("</p><button class=\"button secondary-button\" data-action=\"clear\">"+esc(tr("device_tasks.reset_filters","Reset filters"))+"</button></div>")) + '</section>' + detail(events.find(event => event.id === ui.selected)) + '</div>';
    }
    function workflowContext() {
      const command = platform.stopControl ? stop.snapshot() : platform.searchControl ? newSearch.snapshot() : platform.restartControl ? restart.snapshot() : platform.configRestore ? configRestore.snapshot()
        : platform.deployControl ? modelDeploy.snapshot() : platform.chainControl ? chainControl.snapshot() : null;
      return {state: ui.state, config: ui.configuration, mode: workspaceStore.snapshot().mode, flags, sample: sampleMode,
        featuresOpen: ui.featuresOpen, commands: [command, {...promotionControl.snapshot(), kind:'promotion'}, {...registration.snapshot().command, action:'register_model'}]};
    }
    function render() {
      $('.workspace-status>div').textContent=writeLabel();
      const shellText=(selector,key,fallback)=>{const element=$(selector);element.setAttribute('data-i18n',key);element.textContent=tr(key,fallback);};
      shellText('.workspace-tag .sample-tag',sampleMode?'device_view.sample':Object.values(flags).some(Boolean)?'device_legacy.work':'device_view.read_only',sampleMode?uiText("device_view.sample","Practice"):Object.values(flags).some(Boolean)?uiText("device_legacy.work","Work"):uiText("device_view.read_only","Read only"));
      shellText('.sidebar-foot>span','device_view.version_settings',uiText("device_view.version_settings","View version in settings"));
      shellText('#preview-settings>span:last-child','device_legacy.refresh_server',uiText("device_legacy.refresh_server","Refresh server"));
      $('#footer-detail').textContent=sampleMode?tr('shell.status.sample',"Practice: no real device control"):tr('shell.status.receipts',"{features}",{features:writeLabel()});
      layerGraph.sync();
      const fragment = document.createElement('template');
      retryPreparation();
      fragment.innerHTML = ui.route === 'features' ? root.EfantasFeatureHub.render(workspaceStore.snapshot().mode) : ui.route === 'roadmap' ? root.EfantasStartRoadmap.render({photo:photoTasks.assistantSnapshot(),preparation:firstSetup.snapshot()}) : ui.route === 'preparation' ? firstSetup.render(workspaceStore.snapshot().mode) : photoRoute(ui.route) ? photoTasks.render(workspaceStore.snapshot().mode,photoViews[ui.route]) : ui.route === 'task-documents' ? taskDocuments.render(workspaceStore.snapshot().mode) : ui.route === 'tools' ? serverTools.render(workspaceStore.snapshot().mode) : ui.route === 'experiments' ? experiments.render() : ui.route === 'connections' ? root.EfantasConnections.render() : ui.route === 'progress' ? flow.render(ui.state, ui.tasks) + insights.render('progress') + layerGraph.panel(workspaceStore.snapshot().mode) : ui.route === 'settings' ? root.EfantasAppSettings.render(localLlm.render()) + insights.render('settings') : ui.route === 'configuration'
        ? header(tr("workflow.stage.configuration.title","Active settings"), tr("device_legacy.compare_the_requested_configuration_the_device_s_saved_configuration_and_the_run_start_rec","Compare the requested configuration, the device's saved configuration, and the run start record."))
          + guide(tr("device_legacy.review_the_pc_request_the_saved_device_configuration_and_the_last_run_start_record_saving_","Review the PC request, the saved device configuration, and the last run start record. Saving a setting and using it in a run are separate steps."))
          + root.EfantasConfiguration.render(ui.configuration, ui.state.connected) + (restore ? restore.panel() : configRestore.panel() + restart.panel() + stop.panel())
        : ui.route === 'domains'
        ? header(tr("device_legacy.select_a_domain","Select a domain"), tr("device_legacy.review_the_targets_and_rules_then_select_a_definition_for_your_next_request","Review the targets and rules, then select a definition for your next request."))
          + guide(tr("device_legacy.a_domain_defines_targets_and_assessment_rules_selecting_one_prepares_your_next_request_it_","A domain defines targets and assessment rules. Selecting one prepares your next request; it does not change the current search."))
          + root.EfantasDomains.render(ui.domains, ui.state.connected, ui.state.task, !!controls || !!platform.searchControl)
        : ui.route === 'tasks'
        ? header(tr("route.tasks.title","Tasks"), tr("device_legacy.review_task_stages_and_requests_that_need_your_confirmation_in_one_place","Review task stages and requests that need your confirmation in one place."))
          + guide(tr("device_legacy.an_execution_slot_handles_one_task_stage_slots_and_tasks_are_shown_separately_select_a_tas","An execution slot handles one task stage. Slots and tasks are shown separately. Select a task to view its detailed status."))
          + root.EfantasTasks.render(ui.tasks, ui.state.connected)
        : ['models', 'chain'].includes(ui.route)
        ? header(ui.route === 'models' ? tr("model_scope.device.title","Device search models") : tr("workflow.stage.chain.title","Execution chain"), ui.route === 'models' ? tr("device_legacy.review_registered_models_and_their_roles_in_the_current_configuration","Review registered models and their roles in the current configuration.") : tr("device_legacy.review_model_order_and_execution_conditions","Review model order and execution conditions."))
          + guide(tr("device_legacy.selecting_a_model_opens_its_details_enabled_configuration_and_observed_execution_are_shown","Selecting a model opens its details. Enabled configuration and observed execution are shown separately."))
          + promotionControl.statusPanel() + modelDeploy.statusPanel()
          + (ui.route === 'models' ? '<p class="settings-scope-badge">'+esc(tr('model_scope.device.note',"These models apply to device searches and are managed separately from photo and video analysis models."))+'</p><a href="#task-models">'+esc(tr('model_scope.analysis.link',"Open photo and video analysis models"))+'</a>'+ (root.EfantasModelDiscovery?.render() || '') : '')
          + (ui.route === 'models' ? root.EfantasModelRegistration.render(ui.registration, ui.models, ui.state.connected) : '')
          + (ui.route==='chain' ? layerGraph.panel(workspaceStore.snapshot().mode) : '')
          + (ui.route==='chain'&&layerGraph.snapshot().view==='blocks' ? chainControl.panel() : root.EfantasModels.render(ui.models, ui.route, ui.state.connected, modelDeploy.panel() + root.EfantasPromotion.render(ui.promotion, ui.state.connected) + promotionControl.panel(), ui.route === 'chain' ? chainControl.panel() : ''))
        : ui.route === 'operations'
        ? header(tr("device_legacy.review_operational_information","Review operational information"), tr("device_legacy.view_auxiliary_model_settings_and_report_priorities_from_the_server","View auxiliary model settings and report priorities from the server.")) + guide(tr("device_legacy.review_settings_and_execution_state_separately_this_screen_only_displays_them","Review settings and execution state separately. This screen only displays them.")) + root.EfantasOperations.render(ui.operations, ui.state.task, ui.state.connected, ui.operationDetails)
        : ui.route === 'monitor' ? header(tr("workflow.stage.monitor.title","Live monitoring"), tr("device_legacy.view_detections_from_the_selected_camera","View detections from the selected camera.")) + monitor.panel() + alarms() + insights.render('monitor')
        : ui.route === 'results' ? results() : ui.route === 'search' ? search() : root.EfantasWorkbench.renderHome({mode:workspaceStore.snapshot().mode,photo:photoTasks.assistantSnapshot(),preparation:firstSetup.snapshot(),legacy:ui.state,flow:flow.snapshot(),connected:ui.state.connected,query:ui.workbenchQuery});
      if(ui.route==='connections')fragment.content.querySelector('.page-heading')?.insertAdjacentHTML('afterend',firstSetup.summary());
      if(['preparation','settings','models'].includes(ui.route)){
        const continuation=photoTasks.renderPreparationReturn(ui.route);
        if(continuation){
          fragment.content.querySelector('.page-heading')?.insertAdjacentHTML('afterend',continuation);
          if(ui.route==='preparation'){
            fragment.content.querySelector('.first-setup-finish')?.remove();
            const context=photoTasks.preparationSnapshot();
            const required=root.EfantasPhotoTasks.preparationTargets(photoTasks.snapshot().state).some(target=>target.route==='preparation'&&target.item===context.item);
            if(required&&context.item){
              fragment.content.querySelector('[data-key="setup-'+context.item+'"]')?.classList.add('analysis-preparation-highlight');
              const badge=fragment.content.querySelector('[data-key="setup-'+context.item+'"] h2 .badge');
              if(badge){badge.textContent=root.EfantasLocale?.t('analysis.prepare.required',{},tr("analysis.prepare.required","Required for this request"))||tr("analysis.prepare.required","Required for this request");badge.dataset.requiredForRequest='true';badge.setAttribute('data-help-label','');}
            }
          }
        }
      }
      if (!photoRoute(ui.route)&&!['home', 'roadmap', 'features', 'connections', 'settings', 'progress', 'task-documents'].includes(ui.route)) {
        const trail = document.createElement('template'); trail.innerHTML = workflow.trail(workflowContext(), ui.route);
        fragment.content.querySelector('.page-heading')?.after(trail.content);
      }
      if (['home','progress','models','chain','configuration'].includes(ui.route)) fragment.content.querySelector('.page-heading')?.insertAdjacentHTML('afterend',root.EfantasCompatibility?.banner()||'');
      if (ui.route==='models') fragment.content.querySelector('.page-heading')?.insertAdjacentHTML('afterend',(root.EfantasCompatibility?.models()||'')+(root.EfantasCompatibility?.resources()||''));
      const scroll = $('#main').scrollTop;
      const related=root.EfantasFeatureHub.context(ui.route);
      // Optional related routes close the page instead of pushing its first content down.
      {const heading=fragment.content.querySelector('.page-heading');if(related&&heading){const holder=document.createElement('template');holder.innerHTML=related;heading.parentNode.append(holder.content);}}
      if(!photoRoute(ui.route))(ui.route==='chain'?fragment.content.querySelector('.layer-graph'):fragment.content.querySelector('.page-heading'))?.insertAdjacentHTML('afterend',roleSteps.render(workspaceStore.snapshot().mode,ui.route));
      if(root.EfantasAssistantGuide?.enabled())fragment.content.prepend(document.createRange().createContextualFragment(root.EfantasAssistantGuide.render(photoTasks.snapshot())));
      root.EfantasTermHelp.decorate(fragment.content);
      if (!flow.composer?.dragging()) { patch($('#main'), fragment.content); root.EfantasMotion?.pageEntered($('#main'),ui.route); flow.composer?.afterRender(); flow.afterRender(); }
      $('#main').scrollTop = scroll;
      paintNavigationIcons();
      $('#route-label').textContent = root.EfantasWorkspace.label(ui.route);
      document.title = 'Efantas | ' + $('#route-label').textContent + (restore ? ' : '+tr('shell.sample.restore',"Sample restore practice") : controls ? ' : '+tr('shell.sample.search',"Sample search practice") : ' : ' + writeLabel());
      document.querySelectorAll('[data-route]').forEach(el => { if (el.dataset.route === ui.route) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current'); });
      $('#nav-count').textContent = ui.state.events.filter(item => !item.reviewed).length;
      $('#guide-toggle').setAttribute('aria-pressed', String(ui.guide));
      $('.preview-label').textContent = writeLabel();
      const photoState=photoTasks.assistantSnapshot().state;
      const media=['video','camera','screen'].includes(photoState.input?.kind||photoState.task?.inputs?.[0]?.kind||photoState.plan?.inputs?.[0]?.kind)?tr("shell.media.video","video"):tr("shell.media.image","image");
      const summary=root.EfantasWorkbenchStatus.connectionSummary({photo:photoState,server:ui.state,connection:root.EfantasConnections?.snapshot?.(),origin:host.origin,mode:sampleMode?'sample':'api'});
      paintConnectionLabel($('#connection-label'),summary);
      $('#footer-status').textContent=summary.label;
      document.querySelectorAll('[data-thumb-id]').forEach(el => provider.loadThumbnail(el.dataset.thumbId));
      controls?.sync();
      restore?.sync();
      configRestore.sync();
      restart.sync(); newSearch.sync(); stop.sync();
      feedback.sync();
      promotionControl.sync();
      chainControl.sync();
      modelDeploy.sync();
      workspace.sync(ui.route, ui.state, roleSteps, {...photoTasks.assistantSnapshot().state,current_stage:photoTasks.currentStage()}, firstSetup.snapshot());
      if (ui.route === 'task-documents') taskDocuments.afterRender();
      if (photoRoute(ui.route)) photoTasks.afterRender();
      photoTasks.afterPreparationRender(ui.route);
      if (ui.route === 'settings') { localLlm.afterRender(); root.EfantasAppSettings.afterRender(); }
    root.EfantasFeatureHub.afterRender(ui.route,photoTasks);

      root.EfantasCompatibility?.gate($('#main'));
    }
    const routeScroll=new Map();
    function navigate() {
      if (location.hash === '#main') { $('#main').focus(); return; }
      const previous=ui.route;routeScroll.set(previous,$('#main').scrollTop);
      ui.route = root.EfantasWorkspace.routeIds.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'home';
      photoTasks.watch(photoRoute(ui.route)||['home','roadmap'].includes(ui.route));
    localLlm.watch(ui.route === 'settings');
      monitor.setVisible(ui.route === 'monitor');
      insights.watch(ui.route);
      layerGraph.setVisible(ui.route === 'chain' || ui.route === 'progress');
      operations.setVisible(ui.route === 'operations');
      models.setVisible(['models', 'chain', 'experiments'].includes(ui.route));
      promotion.setVisible(ui.route === 'models');
      if (ui.route !== 'models') { promotionControl.hide(); modelDeploy.hide(); }
      if (!['search', 'configuration'].includes(ui.route)) stop.hide();
      if (ui.route !== 'chain') chainControl.hide();
      tasks.setVisible(ui.route === 'tasks' || ui.route === 'progress');
      configuration.setVisible(ui.route === 'chain' || ui.route === 'experiments' || ui.route === 'configuration' || (!sampleMode && ui.route === 'home') || (ui.route === 'search' && (!!platform.restartControl || !!platform.searchControl)));
      if (ui.route !== 'search') newSearch.hide();
      if (!['configuration','search'].includes(ui.route)) restart.hide();
      if (ui.route !== 'configuration') { restore?.hide(); configRestore.hide(); }
      if (ui.route !== 'results') feedback.hide();
      domains.setVisible(ui.route === 'experiments' || ui.route === 'domains' || (ui.route === 'search' && (!!controls || !!platform.searchControl)));
      render(); $('#main').scrollTop = routeScroll.get(ui.route)||0; if(previous!==ui.route)$('#main').focus({ preventScroll: true });
    }
    document.addEventListener('click', event => {
      if (!event.target.closest('[data-local-llm-open]')) return;
      event.preventDefault();
      location.hash = 'settings';
      navigate();
      requestAnimationFrame(() => { const target=document.getElementById('local-llm'); root.EfantasAppSettings.reveal(target); root.EfantasPaneNavigation?.reveal(target,{block:'start'}); });
    });
    document.addEventListener('sllm-changed',()=>{if(['settings','progress'].includes(ui.route))render();});
  document.addEventListener('llm-setup-changed',()=>{if(['home','connections','progress','settings'].includes(ui.route)||globalThis.EfantasAssistantGuide?.enabled())render();});
    document.addEventListener('connections-changed', render);
    document.addEventListener('compatibility-changed', render);
  document.addEventListener('model-discovery-changed', () => { if (['home','progress','models'].includes(ui.route)) render(); });
    document.addEventListener('assistant-guide-changed',()=>render());
    document.addEventListener('app-settings-changed', () => { if (ui.route === 'settings') render(); });
    let toastTimer;
    function toast(message) { clearTimeout(toastTimer); $('#toast').textContent = message; $('#toast').hidden = false; toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 3200); }
    $('#main').addEventListener('change', event => {if(event.target.id==='monitor-camera')monitor.select(event.target.value);});
    $('#main').addEventListener('click', event => {
      const inputChoice=event.target.closest('[data-workbench-input]');
      if(inputChoice){event.preventDefault();const accepted=photoTasks.prepareInput?.(inputChoice.dataset.workbenchInput);location.hash='photo-tasks';navigate();if(!accepted)toast(root.EfantasLocale?.t('workbench.input_busy',{},uiText("workbench.input_busy","Check the current task first. Your selected input and request are kept."))||uiText("workbench.input_busy","Check the current task first. Your selected input and request are kept."));return;}
      const preparation=event.target.closest('[data-analysis-preparation]');
      if(preparation?.dataset.analysisPreparation==='return'){
        event.preventDefault();photoTasks.action('return-analysis',preparation.dataset.value);return;
      }
      const filter = event.target.closest('[data-filter]');
      if (filter) { ui.filter = filter.dataset.filter; render(); return; }
      const target = event.target.closest('[data-action]');
      if (!target) return;
      const id = target.dataset.id;
      switch (target.dataset.action) {
        case 'refresh': provider.refresh(); break;
        case 'workflow-features': event.preventDefault(); ui.featuresOpen = !ui.featuresOpen; render(); break;
        case 'config-details': event.preventDefault(); configuration.details(!ui.configuration.details); break;
        case 'config-candidate': configuration.select(id); break;
        case 'model-select': models.select(id); break;
        case 'model-open': models.select(id); location.hash = 'models'; break;
        case 'model-clear': models.filter('', ''); break;
        case 'registration-open': registration.open(); $('#registration-source')?.focus({preventScroll:true}); break;
        case 'registration-close': registration.close(); $('[data-action=registration-open]')?.focus({preventScroll:true}); break;
        case 'registration-save': registration.save(); break;
        case 'registration-review': registration.review(ui.state.connected); root.EfantasPaneNavigation?.reveal(document.querySelector('.registration-confirm'),{block:'nearest'}); break;
        case 'registration-submit': registration.submit(ui.state.connected); root.EfantasPaneNavigation?.reveal(document.querySelector('.registration-command'),{block:'nearest'}); break;
        case 'registration-cancel': registration.cancelReview(); document.querySelector('[data-action=registration-review]')?.focus({preventScroll:true}); break;
        case 'registration-refresh': registration.refresh(); break;
        case 'registration-prepare': registration.prepare(ui.state.connected); break;
        case 'registration-existing': models.select(id); registration.close(); root.EfantasPaneNavigation?.reveal($('.model-detail'),{block:'start'}); break;
        case 'registration-restore': target.focus({preventScroll:true}); registration.restore(); break;
        case 'promotion-open': promotion.open(); root.EfantasPaneNavigation?.reveal($('.promotion-review'),{block:'start'}); break;
        case 'promotion-close': promotion.close(); break;
        case 'task-select': tasks.select(id); break;
        case 'task-clear': tasks.filter('', ''); break;
        case 'domain-inspect': domains.inspect(id); break;
        case 'domain-choose': if (ui.state.connected) domains.choose(id, target.dataset.version); break;
        case 'domain-clear': domains.clear(); break;
        // Keep disclosure intent synchronous; queued native toggle events can follow a refresh.
        case 'task-toggle-details': event.preventDefault(); tasks.setDetails(!ui.tasks.details); break;
        case 'task-toggle-execution': event.preventDefault(); tasks.setExecutionDetails(!ui.tasks.executionDetails); break;
        case 'task-toggle-history': event.preventDefault(); tasks.setHistoryDetails(!ui.tasks.historyDetails); break;
        case 'select': ui.selected = id; render(); break;
        case 'open-result': ui.selected = id; ui.query = ''; ui.camera = 'all'; ui.filter = 'all'; ui.verdict='all';ui.recent='all';ui.track='all'; location.hash = 'results'; break;
        case 'clear': ui.query = ''; ui.camera = 'all'; ui.filter = 'all'; ui.verdict='all';ui.recent='all';ui.track='all'; render(); break;
        case 'review': provider.markReviewed(id); toast(tr("device_legacy.review_mark_saved_locally_in_this_app","Review mark saved locally in this app.")); break;
        case 'export': { const result = ui.state.events.find(item => item.id === id); if (result) platform.saveResult(result); break; }
      }
    });
    root.EfantasFeatureHub.bind(()=>render());
    function workbenchSearch(event){if(event.target.matches('[data-workbench-query]')){ui.workbenchQuery=event.target.value;if(!event.isComposing)render();}}
    $('#main').addEventListener('input',workbenchSearch);
    $('#main').addEventListener('compositionend',workbenchSearch);
    $('#main').addEventListener('input', event => { if (event.target.id === 'result-query') { ui.query = event.target.value; if (!event.isComposing) render(); } });
    $('#main').addEventListener('compositionend', event => { if (event.target.id === 'result-query') { ui.query = event.target.value; render(); } });
    $('#main').addEventListener('change', event => { if(event.target.dataset.alarmFilter){ui[event.target.dataset.alarmFilter]=event.target.value;render();} if (event.target.id === 'result-camera') { ui.camera = event.target.value; render(); } });
    function filterModels(event) {
      if (event.target.id === 'model-query' && !event.isComposing) models.filter(event.target.value, ui.models.task);
    }
    $('#main').addEventListener('input', filterModels);
    $('#main').addEventListener('compositionend', filterModels);
    $('#main').addEventListener('change', event => { if (event.target.id === 'model-task') models.filter(ui.models.query, event.target.value); });
    function editRegistration(event) {
      const field = event.target.dataset.registrationField;
      if (field) registration.update(field, event.target.value, !event.isComposing);
    }
    $('#main').addEventListener('input', editRegistration);
    $('#main').addEventListener('change', editRegistration);
    $('#main').addEventListener('compositionend', editRegistration);
    function filterTasks(event) {
      if (event.target.id === 'task-query' && !event.isComposing) tasks.filter(event.target.value, ui.tasks.filter);
    }
    $('#main').addEventListener('input', filterTasks);
    $('#main').addEventListener('compositionend', filterTasks);
    $('#main').addEventListener('change', event => { if (event.target.id === 'task-filter') tasks.filter(ui.tasks.query, event.target.value); });
    $('#main').addEventListener('change', event => { if (event.target.id === 'domain-choice' && ui.state.connected) domains.choose(event.target.value); });
    $('#main').addEventListener('toggle', event => {
      if (event.target.id === 'operation-aux-details') ui.operationDetails.aux = event.target.open;
      if (event.target.id === 'operation-policy-details') ui.operationDetails.policy = event.target.open;
    }, true);
    $('#preview-settings').addEventListener('click', () => { provider.refresh(); toast(tr("device_legacy.refreshing_server_status","Refreshing server status.")); });
    root.addEventListener('hashchange', navigate);
    document.addEventListener('app-locale-changed', () => { if (ui.state) render(); });
    root.addEventListener('pagehide', () => { clearTimeout(toastTimer); root.EfantasFeatureHub.destroy(); firstSetup.destroy(); localLlm.destroy(); photoTasks.destroy(); taskDocuments.destroy(); insights.destroy(); serverTools.destroy(); layerGraph.destroy(); roleSteps.destroy(); experiments.destroy(); flow.destroy(); monitor.destroy(); workspace.destroy(); feedback.destroy(); restore?.destroy(); configRestore.destroy(); restart.destroy(); newSearch.destroy(); stop.destroy(); configuration.destroy(); domains.destroy(); tasks.destroy(); modelDeploy.destroy(); chainControl.destroy(); promotionControl.destroy(); promotion.destroy(); registration.destroy(); models.destroy(); operations.destroy(); provider.destroy(); }, { once: true });
    configuration.subscribe(state => { ui.configuration = state; render(); });
    domains.subscribe(state => { ui.domains = state; render(); });
    tasks.subscribe(state => { ui.tasks = state; render(); });
    promotion.subscribe(state => { ui.promotion = state; render(); });
    registration.subscribe(state => { ui.registration = state; render(); });
    models.subscribe(state => { ui.models = state; promotion.select(state.selected); render();
      if(setupDeployment&&ui.route==='models'&&state.status==='ready'){
        const body=setupDeployment;setupDeployment=null;
        models.select(body.card);
        if(!modelDeploy.reviewDefault(body.card,body.layer,body.setup_repair===true))toast(tr('device_legacy.model_preparation_recheck',"Model preparation changed or its deployment stage is unavailable. Refresh analysis preparation and select it again."));
      }
    });
    operations.subscribe(state => { ui.operations = state; render(); });
    provider.subscribe(state => { ui.state = state; registration.connection(state.connected); render(); });
    navigate(); flow.connect(); provider.connect(); registration.connect(); controls?.connect(); restore?.connect(); configRestore.connect(); restart.connect(); newSearch.connect(); stop.connect(); feedback.connect(); promotionControl.connect(); chainControl.connect(); modelDeploy.connect();
    root.EfantasDesktop = { firstSetup, localLlm, photoTasks, taskDocuments, insights, layerGraph, serverTools, roleSteps, experiments, flow, provider, monitor, controls, restore, configRestore, restart, newSearch, stop, feedback, registration, modelDeploy, chainControl, promotionControl, workspace: workspaceStore, operations, models, promotion, tasks, domains, configuration, workflow: () => workflowContext(), ready: true, mode: 'api' };
    setTimeout(()=>{serverTools.refresh();firstSetup.refresh();},0);
  }
  root.EfantasApiView = { mount, patch, faceBlurCaption, paintConnectionLabel, navigationIcon, paintNavigationIcons };
  if(typeof module!=='undefined'&&module.exports)module.exports=root.EfantasApiView;
})(globalThis);
