(async function () {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = selector => document.querySelector(selector);
  const platform = window.EfantasPlatform;
  const bridge = await platform.ready;
  if (bridge) {
    window.EfantasApiView.mount(bridge, platform, window.EfantasHost);
    return;
  }
  const welcome = window.EfantasHost?.mode === 'welcome';
  const photoViews=window.EfantasWorkspace.photoViews, photoRoute=route=>Object.hasOwn(photoViews,route);
  const flow = window.EfantasPromptFlow.create(null, platform, 'offline', () => render());
  const provider = welcome ? window.EfantasWelcome.createProvider() : window.EfantasPreview.createProvider({ preferences: platform.preferences });
  const workspaceStore = window.EfantasWorkspace.createStore(platform.preferences);
  const savedDraft = platform.preferences.get('draft', {});
  const ui = { route: 'home', selected: null, filter: 'all', query: '', workbenchQuery:'', cameraFilter: 'all',
    guide: workspaceStore.snapshot().guide, draft: { request: '', cameraId: 'sample-cam-1', max_persons: 5, ...savedDraft }, snapshot: null };
  const workspace = window.EfantasWorkspace.bind(workspaceStore, (state, kind) => {
    ui.guide = state.guide;
    render();
    if (kind === 'mode' && $('#main .advanced')) $('#main .advanced').open = !!state.details.execution;
  });
  const photoTasks = window.EfantasPhotoTasks.create(platform.photoTasks, () => { if(photoRoute(ui.route)||['home','roadmap','connections','experiments'].includes(ui.route))render(); });
    const localLlm = window.EfantasLocalLLM.create(platform.localLlm, () => { if (ui.route === 'settings') render(); });
  const taskDocuments = window.EfantasTaskDocuments.create(platform.taskDocuments, () => { if (ui.route === 'task-documents') render(); });
  const roleContext = () => ({photo:photoTasks.assistantSnapshot().state,photoReadAt:photoTasks.assistantSnapshot().state.last_read_at,state:ui.snapshot,sample:true});
  const roleSteps = window.EfantasRoleSteps.create(platform.preferences, welcome ? 'unconnected' : 'sample',roleContext,render);
  const serverTools = window.EfantasServerTools.create(platform.serverTools,render);
  $('#navigation').insertAdjacentHTML('beforeend',("<a href=\"#tools\" data-route=\"tools\"><span data-icon=\"tools\"></span><span>"+escape(sourceCopy("p2.shell.desktop.5d9603b5ba.text01","Server tools"))+"</span>"+"</a>"));
  const experiments = window.EfantasExperiments.create(platform.preferences,welcome ? 'unconnected' : 'sample',roleContext,null,render,() => {
    if (typeof platform.photoTasks?.refresh !== 'function') return false;
    photoTasks.action('refresh'); return true;
  });
  $('#navigation').insertAdjacentHTML('beforeend', ("<a href=\"#experiments\" data-route=\"experiments\"><span data-icon=\"flask\"></span><span>"+escape(sourceCopy("p2.shell.desktop.5782285328.text01","Experiment notes"))+"</span>"+"</a>"));
  const firstSetup=window.EfantasFirstSetup.create(platform.firstSetup,()=>{if(['home','roadmap','preparation','connections'].includes(ui.route))render();},()=>{location.hash='connections';});
  const paths = {
    home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    layers: '<rect x="5" y="3" width="16" height="15" rx="2"/><path d="M17 21H4a1 1 0 0 1-1-1V7m6 2h8m-8 4h5"/>',
    arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>', plus: '<path d="M12 5v14M5 12h14"/>',
    camera: '<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
    check: '<path d="m5 12 4 4L19 6"/>', close: '<path d="m6 6 12 12M6 18 18 6"/>',
    compass: '<circle cx="12" cy="12" r="9"/><path d="m16 8-2 6-6 2 2-6Z"/>',
    sliders: '<path d="M4 7h6m4 0h6M4 17h10m4 0h2"/><circle cx="12" cy="7" r="2"/><circle cx="16" cy="17" r="2"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    download: '<path d="M12 3v12m-4-4 4 4 4-4M4 15v5h16v-5"/>',
    retry: '<path d="M3 10a9 9 0 1 1 2 8M3 4v6h6"/>',
    tools: '<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/>',
    flask: '<path d="M9 3h6M10 3v6L4.6 18.6A1.6 1.6 0 0 0 6 21h12a1.6 1.6 0 0 0 1.4-2.4L14 9V3M7 15h10"/>',
    signal: '<path d="M3 8a14 14 0 0 1 18 0M6 12a9 9 0 0 1 12 0m-9 4a4 4 0 0 1 6 0"/><circle cx="12" cy="20" r=".7"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v1"/>',
    person: '<circle cx="12" cy="6" r="3"/><path d="M6 21v-4a6 6 0 0 1 12 0v4"/>',
    car: '<path d="m5 7 2-3h10l2 3 2 4v7H3v-7ZM3 11h18M5 18v3m14-3v3M6 14h2m8 0h2"/>',
  };
  const icon = name => '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (paths[name] || paths.info) + '</svg>';
  const dateLocale = () => globalThis.EfantasLocale?.language?.() === 'en' ? 'en-US' : 'ko-KR';
  const dateTime = iso => new Date(iso).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit', hour12: false });
  const dateLabel = iso => new Date(iso).toLocaleDateString(dateLocale(), { month: 'long', day: 'numeric' });
  const cameraFor = id => ui.snapshot.cameras.find(camera => camera.id === id) || ui.snapshot.cameras[0];
  const active = task => task && ['deploying', 'running'].includes(task.status);
  const labels = { deploying: sourceCopy("analysis.state.preparing","Preparing"), running: sourceCopy("workbench.state.device.running","Searching"), stopped: sourceCopy("device_operations.stopped","Stopped"), error: sourceCopy("device_legacy.execution_failed","Execution failed") };
  const badge = task => '<span class="badge ' + (task ? task.status : 'idle') + '"><i></i>' + (task ? labels[task.status] : sourceCopy("device_operations.idle","Idle")) + '</span>';
  const hydrateIcons = () => document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon); });
  const selectedEvents = () => ui.snapshot.events.filter(event => (ui.filter === 'all' || (ui.filter === 'unread' ? !event.reviewed : event.reviewed))
    && (ui.cameraFilter === 'all' || event.cameraId === ui.cameraFilter)
    && (!ui.query || (event.title + event.request + cameraFor(event.cameraId).name).toLowerCase().includes(ui.query.toLowerCase())));
  let toastTimer;
  function toast(message) {
    clearTimeout(toastTimer); $('#toast').textContent = message; $('#toast').hidden = false;
    toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 4200);
  }
  function scene(camera, event = null, large = false) {
    const variant = camera.id === 'sample-cam-2' ? 'parking' : 'crosswalk';
    const target = event && event.kind === 'vehicle' ? 'vehicle' : 'person';
    return '<div class="scene ' + variant + (large ? ' large-scene' : '') + '"><img src="' + camera.image + '" alt="' + escape(camera.name) + (escape(sourceCopy("p2.shell.desktop.3603c7cf8d.text01"," sample illustration"))+"\" draggable=\"false\">")
      + '<div class="scene-label"><span class="scene-dot"></span>' + escape(camera.name) + ("<span class=\"scene-sample\">"+escape(sourceCopy("p2.shell.desktop.989b7945b3.text01","Sample scene"))+"</span>"+"</div>")
      + (event ? '<div class="target-box ' + target + '"><span>' + (target === 'vehicle' ? sourceCopy("p2.shell.desktop.3783faeee5","Vehicle candidate") : sourceCopy("p2.shell.desktop.5e2dd4a8dc","Pedestrian candidate")) + '</span></div>' : '')
      + '<div class="scene-bottom"><span>' + icon('camera') + escape(camera.location) + '</span><span>' + (event ? dateTime(event.timestamp) : 'PREVIEW') + '</span></div></div>';
  }
  function heading(kicker, title, description, action = '') {
    return '<div class="page-heading"><div><div class="eyebrow">' + kicker + '</div><h1>' + title + '</h1><p>' + description + '</p></div>' + action + '</div>';
  }
  function guide(text) {
    return ui.guide ? '<div class="guide-panel">' + icon('compass') + ("<div><strong>"+escape(sourceCopy("p2.shell.desktop.7cea5fe827.text01","Get started step by step"))+"</strong>"+"<p>") + text + '</p></div></div>' : '';
  }
  function connectionNotice() {
    return ui.snapshot.connected ? '' : '<div class="connection-notice" role="status">' + icon('signal') + ("<div><strong>"+escape(sourceCopy("p2.shell.desktop.e8e3a7eac7.text01","Sample camera disconnected"))+"</strong>"+"<p>"+escape(sourceCopy("p2.shell.desktop.e8e3a7eac7.text02","You can still review previous findings."))+"</p>"+"</div>"+"<button class=\"button secondary-button\" data-action=\"reconnect\">") + icon('retry') + (escape(sourceCopy("p2.shell.desktop.94f4a1ea26.text01","Reconnect sample"))+"</button>"+"</div>");
  }
  function taskPanel() {
    const task = ui.snapshot.task;
    if (!task) return '<div class="task-empty"><span class="large-icon">' + icon('search') + ("</span><h3>"+escape(sourceCopy("p2.shell.desktop.65c3e89e42.text01","What would you like to find?"))+"</h3>"+"<p>"+escape(sourceCopy("p2.shell.desktop.65c3e89e42.text02","Enter your conditions."))+"<br>"+escape(sourceCopy("p2.shell.desktop.65c3e89e42.text03","Progress will appear here."))+"</p>"+"<a class=\"button primary\" href=\"#search\">"+escape(sourceCopy("p2.shell.desktop.65c3e89e42.text04","Create search"))) + icon('arrow') + '</a></div>';
    return '<div class="task-body">' + badge(task) + '<h3>' + escape(task.request) + '</h3><p class="task-camera">' + icon('camera') + escape(cameraFor(task.cameraId).name) + '<span>· ' + dateTime(task.startedAt) + (escape(sourceCopy("p2.shell.desktop.26005b00dd.text01"," started"))+"</span>"+"</p>")
      + '<div class="task-progress ' + task.status + '"><span>' + icon(task.status === 'error' ? 'info' : task.status === 'stopped' ? 'check' : 'signal') + '</span><div><strong>' + escape(task.stage) + '</strong><p>' + (task.status === 'running' ? sourceCopy("p2.shell.desktop.a2624a99f6","You can review new candidates while the search continues.") : task.status === 'error' ? sourceCopy("p2.shell.desktop.f85f16ddfe","Your conditions are saved. Try again.") : task.status === 'stopped' ? sourceCopy("p2.shell.desktop.23b1b423d9","Found candidates remain in the results view.") : sourceCopy("p2.shell.desktop.cacc55edb5","Preparing the sample workflow.")) + '</p></div></div>'
      + ("<div class=\"task-result\"><span>"+escape(sourceCopy("p2.shell.desktop.e0cea39597.text01","Candidates from this search"))+"</span>"+"<strong>") + task.matches + ("<small>"+escape(sourceCopy("p2.shell.desktop.2148746555.text01"," candidates"))+"</small>"+"</strong>"+"</div>"+"<div class=\"task-actions\">")
      + (active(task) ? '<button class="button secondary-button" data-action="stop">' + icon('stop') + (escape(sourceCopy("p2.shell.desktop.133cca74e3.text01","Stop search"))+"</button>") : '<button class="button secondary-button" data-action="retry">' + icon('retry') + (escape(sourceCopy("p2.shell.desktop.55fdcdb4ad.text01","Search again"))+"</button>"))
      + '<a class="button ' + (task.matches ? 'primary' : 'text-button') + ("\" href=\"#results\">"+escape(sourceCopy("p2.shell.desktop.d87cec3178.text01","View results"))) + icon('arrow') + '</a></div></div>';
  }
  function eventCard(event) {
    const camera = cameraFor(event.cameraId);
    return '<button class="event-card" data-action="open-result" data-id="' + event.id + '"><div class="event-thumbnail">' + scene(camera, event) + '<span class="review-badge ' + (event.reviewed ? 'reviewed' : '') + '">' + (event.reviewed ? sourceCopy("device_legacy.reviewed","Reviewed") : sourceCopy("installation.check","Check required")) + '</span></div><div class="event-card-body"><div class="event-meta">' + escape(camera.name) + '<span>' + dateTime(event.timestamp) + '</span></div><h3>' + escape(event.title) + '</h3><div class="event-card-foot"><span>' + (event.kind === 'vehicle' ? sourceCopy("analysis.value.vehicle","Vehicle") : event.kind === 'relation' ? sourceCopy("p2.shell.desktop.80c8921e32","Person–vehicle relation") : sourceCopy("analysis.value.person","Person")) + ("</span><span>"+escape(sourceCopy("p2.shell.desktop.418ed49438.text01","View evidence "))) + icon('arrow') + '</span></div></div></button>';
  }
  function renderHome() {
    const state = ui.snapshot;
    const unreviewed = state.events.filter(event => !event.reviewed).length;
    return heading(sourceCopy("route.tasks.title","Tasks"), sourceCopy("shell.mine","My workspace"), sourceCopy("p2.shell.desktop.dd1499aec0","Review the scene and start a search when needed."), '<a class="button primary" href="#search">' + icon('plus') + (escape(sourceCopy("p2.shell.desktop.ed0fcf452b.text01","New search"))+"</a>"))
      + guide(sourceCopy("p2.shell.desktop.928d571b33","Start by viewing a sample camera. Enter a target in New search, then review the evidence for each result.")) + connectionNotice()
      + '<div class="metrics"><div><span class="metric-icon">' + icon('camera') + ("</span><div><span>"+escape(sourceCopy("p2.shell.desktop.6009e8178d.text01","Sample cameras"))+"</span>"+"<strong>") + (state.connected ? state.cameras.length : '0') + ("<small>"+escape(sourceCopy("p2.shell.desktop.5f131fbdec.text01"," cameras"))+"</small>"+"</strong>"+"</div>"+"<span class=\"metric-hint\">") + (state.connected ? sourceCopy("p2.shell.desktop.fb441858ce","Preview available") : sourceCopy("p2.shell.desktop.df373edc5e","Disconnected")) + '</span></div><div><span class="metric-icon">' + icon('signal') + ("</span><div><span>"+escape(sourceCopy("p2.shell.desktop.7b17b0ea22.text01","Active searches"))+"</span>"+"<strong>") + (active(state.task) ? 1 : 0) + ("<small>"+escape(sourceCopy("p2.shell.desktop.c2e9d7e4e0.text01"," searches"))+"</small>"+"</strong>"+"</div>"+"<span class=\"metric-hint\">") + (active(state.task) ? labels[state.task.status] : sourceCopy("p2.shell.desktop.93a6a149ae","Start a new task")) + '</span></div><div><span class="metric-icon">' + icon('layers') + ("</span><div><span>"+escape(sourceCopy("p2.shell.desktop.7daf441a70.text01","Candidates to review"))+"</span>"+"<strong>") + unreviewed + ("<small>"+escape(sourceCopy("p2.shell.desktop.36463758c4.text01"," candidates"))+"</small>"+"</strong>"+"</div>"+"<a href=\"#results\" class=\"metric-link\" aria-label=\""+escape(sourceCopy("p2.shell.desktop.36463758c4.text02","View findings"))+"\">") + icon('arrow') + '</a></div></div>'
      + ("<div class=\"overview-grid\"><section class=\"panel camera-panel\"><div class=\"section-heading\"><h2>"+escape(sourceCopy("p2.shell.desktop.bb872734f5.text01","Scene preview"))+"</h2>"+"<span class=\"muted\">"+escape(sourceCopy("p2.shell.desktop.bb872734f5.text02","Sample camera 01"))+"</span>"+"</div>") + scene(state.cameras[0], state.connected ? state.events.find(event => event.cameraId === state.cameras[0].id) : null, true)
      + (!state.connected ? '<div class="camera-disconnected">' + icon('signal') + ("<strong>"+escape(sourceCopy("p2.shell.desktop.27c3ac8c08.text01","Waiting for connection"))+"</strong>"+"</div>") : '')
      + '<div class="camera-caption"><div><span class="status-dot ' + (!state.connected ? 'off' : '') + ("\"></span><strong>"+escape(sourceCopy("p2.shell.desktop.754cda62bb.text01","Road junction"))+"</strong>"+"<span>"+escape(sourceCopy("p2.shell.desktop.754cda62bb.text02","Sample area A"))+"</span>"+"</div>"+"<a href=\"#search\" data-action=\"choose-camera\" data-id=\"sample-cam-1\">"+escape(sourceCopy("p2.shell.desktop.754cda62bb.text03","Search with this camera"))) + icon('arrow') + ("</a></div></section><section class=\"panel current-task\"><div class=\"section-heading\"><h2>"+escape(sourceCopy("p2.shell.desktop.5e3ca9ac37.text01","Current search"))+"</h2>"+"<span>") + icon('clock') + '</span></div>' + taskPanel() + '</section></div>'
      + ("<section class=\"recent-section\"><div class=\"section-heading\"><div><h2>"+escape(sourceCopy("p2.shell.desktop.bd0ffd32f5.text01","Recent candidates "))+"<span class=\"count-sub\">") + state.events.length + ("</span></h2><p>"+escape(sourceCopy("p2.shell.desktop.64eb9878f1.text01","Review scenes you have not checked yet."))+"</p>"+"</div>"+"<a class=\"quiet-link\" href=\"#results\">"+escape(sourceCopy("p2.shell.desktop.64eb9878f1.text02","All results"))) + icon('arrow') + '</a></div><div class="event-grid">' + state.events.slice(0, 3).map(eventCard).join('') + '</div></section>';
  }
  function renderSearch() {
    const camera = cameraFor(ui.draft.cameraId);
    const task = ui.snapshot.task;
    return heading(sourceCopy("device_search_restart.new_search","New search"), sourceCopy("p2.shell.desktop.6e805eafb0","Describe the target you want to find"), sourceCopy("p2.shell.desktop.feda37f775","Choose a camera and conditions to prepare your search."))
      + guide(sourceCopy("p2.shell.desktop.d3480d0cb6","Describe visible features such as clothing color or vehicle type. You can review your input before starting.")) + connectionNotice()
      + ("<div class=\"search-layout\"><section class=\"panel search-form-panel\"><form id=\"search-form\"><div class=\"step-heading\"><span>01</span><h2>"+escape(sourceCopy("p2.shell.desktop.d11d658c40.text01","Where would you like to search?"))+"</h2>"+"</div>"+"<label class=\"field-label\" for=\"camera-select\">"+escape(sourceCopy("p2.shell.desktop.d11d658c40.text02","Camera"))+"</label>"+"<select id=\"camera-select\" name=\"camera\">") + ui.snapshot.cameras.map(item => '<option value="' + item.id + '"' + (camera.id === item.id ? ' selected' : '') + '>' + escape(item.name) + ' · ' + escape(item.location) + '</option>').join('') + '</select>'
      + ("<div class=\"step-heading second-step\"><span>02</span><h2>"+escape(sourceCopy("p2.shell.desktop.3b7341fbe0.text01","What would you like to find?"))+"</h2>"+"</div>"+"<label class=\"field-label\" for=\"search-request\">"+escape(sourceCopy("p2.shell.desktop.3b7341fbe0.text02","Search request"))+"</label>"+"<textarea id=\"search-request\" name=\"request\" maxlength=\"500\" rows=\"5\" placeholder=\""+escape(sourceCopy("p2.shell.desktop.3b7341fbe0.text03","Example: Find people wearing white tops"))+"\" required aria-describedby=\"request-help\">") + escape(ui.draft.request) + ("</textarea><div class=\"input-meta\"><span id=\"request-help\">"+escape(sourceCopy("p2.shell.desktop.0b71f2c2ec.text01","Describe the target and distinctive features."))+"</span>"+"<span id=\"character-count\">") + ui.draft.request.length + '/500</span></div>'
      + ("<div class=\"example-label\">"+escape(sourceCopy("p2.shell.desktop.9910f0f697.text01","Try one of these requests"))+"</div>"+"<div class=\"example-chips\">"+"<button type=\"button\" data-example=\""+escape(sourceCopy("p2.shell.desktop.9910f0f697.text02","Find people wearing white tops"))+"\">") + icon('person') + (escape(sourceCopy("p2.shell.desktop.b58837a715.text01","People in white tops"))+"</button>"+"<button type=\"button\" data-example=\""+escape(sourceCopy("p2.shell.desktop.b58837a715.text02","Find white SUVs"))+"\">") + icon('car') + (escape(sourceCopy("p2.shell.desktop.7527a6a557.text01","White SUVs"))+"</button>"+"<button type=\"button\" data-example=\""+escape(sourceCopy("p2.shell.desktop.7527a6a557.text02","Find pedestrians beside vehicles"))+"\">") + icon('layers') + (escape(sourceCopy("p2.shell.desktop.6bccf1bfeb.text01","Pedestrians beside vehicles"))+"</button>"+"</div>")
      + ("<details class=\"advanced\"><summary>"+escape(sourceCopy("p2.shell.desktop.01b3248218.text01","Advanced settings"))+"</summary>"+"<label class=\"field-label\" for=\"max-persons\">"+escape(sourceCopy("p2.shell.desktop.01b3248218.text02","People to evaluate per frame"))+"</label>"+"<input id=\"max-persons\" type=\"number\" min=\"1\" max=\"10\" step=\"1\" value=\"") + escape(ui.draft.max_persons) + ("\"><p class=\"field-help\">"+escape(sourceCopy("p2.shell.desktop.e08cbd489a.text01","The number of targets to evaluate at once when connected to a device. This does not affect sample processing speed."))+"</p>"+"</details>")
      + '<p class="form-error" id="form-error" role="alert" hidden></p><button id="review-request" class="button primary full-width" type="submit"' + (!ui.snapshot.connected ? ' disabled' : '') + (">"+escape(sourceCopy("p2.shell.desktop.e05ffee2e2.text01","Review request"))) + icon('arrow') + ("</button><p class=\"sample-note centered\">"+escape(sourceCopy("p2.shell.desktop.38a5fdfa40.text01","This sample search does not control a real device."))+"</p>"+"</form>"+"</section>")
      + ("<div class=\"search-preview\"><section class=\"panel\"><div class=\"section-heading\"><h2>"+escape(sourceCopy("p2.shell.desktop.84c887b4d8.text01","Selected camera"))+"</h2>"+"<span class=\"muted\">") + escape(camera.location) + '</span></div>' + scene(camera, null, true) + '<div class="camera-caption"><div><span class="status-dot ' + (!ui.snapshot.connected ? 'off' : '') + '"></span><strong>' + escape(camera.name) + ("</strong></div><span class=\"muted\">"+escape(sourceCopy("p2.shell.desktop.4b7c2fed93.text01","Sample scene"))+"</span>"+"</div>"+"</section>")
      + ("<section class=\"panel search-task\"><div class=\"section-heading\"><h2>"+escape(sourceCopy("p2.shell.desktop.32f96bfb15.text01","Search progress"))+"</h2>") + (task ? badge(task) : '') + '</div>' + (task ? taskPanel() : '<div class="search-idle">' + icon('compass') + ("<div><strong>"+escape(sourceCopy("p2.shell.desktop.0268059119.text01","Start when you are ready"))+"</strong>"+"<p>"+escape(sourceCopy("p2.shell.desktop.0268059119.text02","Review your request and start. Progress will appear here."))+"</p>"+"</div>"+"</div>")) + '</section></div></div>';
  }
  function resultDetail(event) {
    if (!event) return '<section class="panel detail-empty"><span class="large-icon">' + icon('layers') + ("</span><h2>"+escape(sourceCopy("p2.shell.desktop.50ff73114b.text01","Choose a candidate to review"))+"</h2>"+"<p>"+escape(sourceCopy("p2.shell.desktop.50ff73114b.text02","Review the scene and attributes together."))+"</p>"+"</section>");
    const camera = cameraFor(event.cameraId);
    return ("<section class=\"panel result-detail\" aria-label=\""+escape(sourceCopy("p2.shell.desktop.573617c3da.text01","Candidate details"))+"\">"+"<div class=\"section-heading\">"+"<h2>"+escape(sourceCopy("p2.shell.desktop.573617c3da.text02","Candidate details"))+"</h2>"+"<span class=\"badge ") + (event.reviewed ? 'reviewed' : 'pending') + '">' + (event.reviewed ? sourceCopy("device_legacy.reviewed","Reviewed") : sourceCopy("installation.check","Check required")) + '</span></div>' + scene(camera, event, true)
      + '<div class="detail-content"><div class="detail-meta">' + escape(camera.name) + '<span>' + dateLabel(event.timestamp) + ' · ' + dateTime(event.timestamp) + '</span></div><h2>' + escape(event.title) + '</h2>'
      + '<div class="attribute-list">' + event.attributes.map(([key, value]) => '<span><small>' + escape(key) + '</small>' + escape(value) + '</span>').join('') + '</div>'
      + ("<div class=\"score-line\"><span>"+escape(sourceCopy("p2.shell.desktop.dd5c4137fe.text01","Attribute match score"))+"</span>"+"<strong>") + event.score.toFixed(2) + ("<small> / 1.00</small></strong><span title=\""+escape(sourceCopy("p2.shell.desktop.8a8f19336b.text01","An attribute comparison score, not the probability of a correct result."))+"\">") + icon('info') + ("</span></div><p class=\"field-help\">"+escape(sourceCopy("p2.shell.desktop.9587166741.text01","This sample score helps prioritize review. It is not the probability of a correct result."))+"</p>")
      + ("<div class=\"observation\"><h3>"+escape(sourceCopy("p2.shell.desktop.ce75167737.text01","Scene notes"))+"</h3>"+"<p>") + escape(event.note) + ("</p></div><dl class=\"request-origin\"><dt>"+escape(sourceCopy("p2.shell.desktop.4db033ef54.text01","Search request"))+"</dt>"+"<dd>") + escape(event.request) + '</dd></dl>'
      + '<div class="detail-actions"><button class="button ' + (event.reviewed ? 'secondary-button' : 'primary') + '" data-action="review" data-id="' + event.id + '">' + icon('check') + (event.reviewed ? sourceCopy("device_legacy.remove_review_mark","Remove review mark") : sourceCopy("device_legacy.mark_as_reviewed","Mark as reviewed")) + '</button><button class="button secondary-button" data-action="export" data-id="' + event.id + '">' + icon('download') + (escape(sourceCopy("p2.shell.desktop.5ae8bfc67f.text01","Save sample result"))+"</button>"+"</div>"+"<p class=\"sample-note\">"+escape(sourceCopy("p2.shell.desktop.5ae8bfc67f.text02","The review mark is stored only in this preview. It is not used as a training label."))+"</p>"+"</div>"+"</section>");
  }
  function renderResults() {
    const events = selectedEvents();
    if (!events.some(event => event.id === ui.selected)) ui.selected = events[0]?.id || null;
    return heading(sourceCopy("p2.shell.desktop.2595b2d2ee","Search results"), sourceCopy("device_legacy.review_detection_results","Review detection results"), sourceCopy("p2.shell.desktop.9bf500ea85","These candidates resemble your conditions. Review each scene yourself."), ("<span class=\"total-results\">"+escape(sourceCopy("p2.shell.desktop.3508d3a8b3.text01","Total: "))+"<strong>") + ui.snapshot.events.length + ("</strong>"+escape(sourceCopy("p2.shell.desktop.dc1e44fde9.text01"," sample candidates"))+"</span>"))
      + guide(sourceCopy("p2.shell.desktop.5e81118ee6","Select a candidate on the left to see the evidence scene and attributes. Marking it reviewed is different from saving a correct training label.")) + connectionNotice()
      + ("<div class=\"results-toolbar\"><div class=\"filter-tabs\" aria-label=\""+escape(sourceCopy("p2.shell.desktop.08dfc8af22.text01","Review status filter"))+"\">") + [['all', sourceCopy("features.all","All")], ['unread', sourceCopy("installation.check","Check required")], ['reviewed', sourceCopy("device_legacy.reviewed","Reviewed")]].map(([id, name]) => '<button class="' + (ui.filter === id ? 'selected' : '') + '" data-filter="' + id + '" aria-pressed="' + (ui.filter === id) + '">' + name + '</button>').join('') + '</div><div class="results-tools"><label class="result-search">' + icon('search') + ("<input id=\"result-query\" type=\"search\" placeholder=\""+escape(sourceCopy("p2.shell.desktop.9347d4f61a.text01","Search candidates or requests"))+"\" aria-label=\""+escape(sourceCopy("p2.shell.desktop.9347d4f61a.text02","Search candidates or requests"))+"\" value=\"") + escape(ui.query) + ("\"></label><select id=\"result-camera\" aria-label=\""+escape(sourceCopy("p2.shell.desktop.e9717387fc.text01","Camera filter"))+"\">"+"<option value=\"all\">"+escape(sourceCopy("p2.shell.desktop.e9717387fc.text02","All cameras"))+"</option>") + ui.snapshot.cameras.map(camera => '<option value="' + camera.id + '"' + (ui.cameraFilter === camera.id ? ' selected' : '') + '>' + escape(camera.name) + '</option>').join('') + '</select></div></div>'
      + ("<div class=\"results-layout\"><section class=\"result-list\" aria-label=\""+escape(sourceCopy("p2.shell.desktop.377c887f35.text01","Candidate list"))+"\">"+"<div class=\"list-caption\">") + events.length + (escape(sourceCopy("p2.shell.desktop.7bb9d31780.text01"," results"))+"<span>"+escape(sourceCopy("p2.shell.desktop.7bb9d31780.text02","Newest first"))+"</span>"+"</div>") + (events.length ? events.map(event => '<button class="result-row ' + (event.id === ui.selected ? 'selected' : '') + '" data-action="select-result" data-id="' + event.id + '" aria-pressed="' + (event.id === ui.selected) + '"><div class="row-thumb"><img src="' + cameraFor(event.cameraId).image + ("\" alt=\""+escape(sourceCopy("p2.shell.desktop.7d27a4ab48.text01","Sample scene"))+"\">"+"<span>") + icon(event.kind === 'vehicle' ? 'car' : 'person') + '</span></div><div class="row-content"><div class="row-meta">' + escape(cameraFor(event.cameraId).name) + '<span>' + dateTime(event.timestamp) + '</span></div><h3>' + escape(event.title) + '</h3><div class="row-bottom"><span class="' + (event.reviewed ? 'reviewed-text' : 'unread-text') + '">' + (event.reviewed ? sourceCopy("device_legacy.reviewed","Reviewed") : sourceCopy("installation.check","Check required")) + ("</span><span>"+escape(sourceCopy("p2.shell.desktop.ef8ee75b6a.text01","Match score "))) + event.score.toFixed(2) + '</span></div></div>' + icon('arrow') + '</button>').join('') : '<div class="empty-results">' + icon('search') + ("<h3>"+escape(sourceCopy("p2.shell.desktop.c09f05d8a4.text01","No matching results"))+"</h3>"+"<p>"+escape(sourceCopy("p2.shell.desktop.c09f05d8a4.text02","Try changing your query or filters."))+"</p>"+"<button class=\"button secondary-button\" data-action=\"clear-filters\">"+escape(sourceCopy("p2.shell.desktop.c09f05d8a4.text03","Reset filters"))+"</button>"+"</div>")) + '</section>' + resultDetail(events.find(event => event.id === ui.selected)) + '</div>';
  }
  function render(restoreFocus = true) {
    const focused = restoreFocus && $('#main').contains(document.activeElement) ? document.activeElement : null;
    const focus = focused?.id ? { id: focused.id, start: focused.selectionStart, end: focused.selectionEnd } : null;
    const scroll = $('#main').scrollTop;
    const advancedOpen = $('#main .advanced')?.open ?? workspaceStore.snapshot().details.execution;
    const fragment = document.createElement('template');
    fragment.innerHTML = ui.route==='features' ? window.EfantasFeatureHub.render(workspaceStore.snapshot().mode) : ui.route==='roadmap' ? window.EfantasStartRoadmap.render({photo:photoTasks.assistantSnapshot(),preparation:firstSetup.snapshot()}) : photoRoute(ui.route) ? photoTasks.render(workspaceStore.snapshot().mode,photoViews[ui.route]) : ui.route==='preparation' ? firstSetup.render(workspaceStore.snapshot().mode) : ui.route==='home'&&welcome ? window.EfantasWorkbench.renderHome({mode:workspaceStore.snapshot().mode,photo:photoTasks.assistantSnapshot(),preparation:firstSetup.snapshot(),legacy:ui.snapshot,query:ui.workbenchQuery})+(window.EfantasLLMSetup?.render()||'')+("<section class=\"panel setup-panel welcome-start\"><h2>"+escape(sourceCopy("p2.shell.desktop.d79e9f12f6.text01","Where would you like to analyze?"))+"</h2>"+"<p>"+escape(sourceCopy("p2.shell.desktop.d79e9f12f6.text02","Choose the analysis server on this PC or another device."))+"</p>")+window.EfantasConnections.startCards()+'</section>' : ui.route === 'task-documents' ? taskDocuments.render(workspaceStore.snapshot().mode) : ui.route === 'tools' ? serverTools.render(workspaceStore.snapshot().mode) : ui.route === 'experiments' ? experiments.render() : ui.route === 'connections' ? window.EfantasConnections.render() : welcome && ui.route !== 'settings' ? window.EfantasWelcome.render(ui.route) : ui.route === 'progress' ? flow.render(ui.snapshot) : ui.route === 'settings' ? window.EfantasAppSettings.render(localLlm.render()) : ui.route === 'monitor' ? ("<div class=\"page-heading\"><div><h1>"+escape(sourceCopy("p2.shell.desktop.e88b5cb4bb.text01","Live monitoring"))+"</h1>"+"<p>"+escape(sourceCopy("p2.shell.desktop.e88b5cb4bb.text02","Connect to a server to view detection video."))+"</p>"+"</div>"+"</div>")+window.EfantasMonitor.render({supported:false,cams:{}}) : ui.route === 'search' ? renderSearch() : ui.route === 'results' ? renderResults() : renderHome();
    if (welcome && !['settings','home','roadmap','features','connections','task-documents','photo-tasks'].includes(ui.route)) fragment.content.querySelector('.page-heading')?.insertAdjacentHTML('afterend',window.EfantasCompatibility?.banner()||'');
    if (ui.route === 'home' && !welcome) fragment.content.querySelector('.page-heading').insertAdjacentHTML('afterend', flow.launcher()+workspace.home());
    const related=window.EfantasFeatureHub.context(ui.route);
    // Optional related routes close the page instead of pushing its first content down.
    {const heading=fragment.content.querySelector('.page-heading');if(related&&heading){const holder=document.createElement('template');holder.innerHTML=related;heading.parentNode.append(holder.content);}}
    fragment.content.querySelector('.page-heading')?.insertAdjacentHTML('afterend',roleSteps.render(workspaceStore.snapshot().mode,ui.route));
    if(window.EfantasAssistantGuide?.enabled())fragment.content.prepend(document.createRange().createContextualFragment(window.EfantasAssistantGuide.render(photoTasks.snapshot())));
    window.EfantasTermHelp.decorate(fragment.content);
    window.EfantasApiView.patch($('#main'), fragment.content);
    window.EfantasMotion?.pageEntered($('#main'),ui.route);
    flow.afterRender();
    if (photoRoute(ui.route)) photoTasks.afterRender();
    if (ui.route === 'settings') { localLlm.afterRender(); window.EfantasAppSettings.afterRender(); }
    window.EfantasFeatureHub.afterRender(ui.route,photoTasks);

    if (ui.route === 'task-documents') taskDocuments.afterRender();
    workspace.sync(ui.route, undefined, roleSteps, {...photoTasks.assistantSnapshot().state,current_stage:photoTasks.currentStage()}, firstSetup.snapshot());
    if (advancedOpen && $('#main .advanced')) $('#main .advanced').open = true;
    const routeName=window.EfantasWorkspace.label(ui.route);
    $('#route-label').textContent = routeName;
    document.title = 'Efantas | ' + routeName + (welcome ? window.EfantasLocale?.t?.('desktop.title_unconnected',{}," · Not connected") ?? sourceCopy("desktop.title_unconnected"," · Not connected") : window.EfantasLocale?.t?.('desktop.title_sample',{}," · Sample") ?? sourceCopy("desktop.title_sample"," · Sample"));
    document.querySelectorAll('[data-route]').forEach(el => { if (el.dataset.route === ui.route) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current'); });
    $('#nav-count').textContent = ui.snapshot.events.filter(event => !event.reviewed).length;
    $('#guide-toggle').setAttribute('aria-pressed', String(ui.guide));
    if (welcome) window.EfantasWelcome.decorate();
    const connection=window.EfantasWorkbenchStatus.connectionSummary({photo:photoTasks.assistantSnapshot().state,server:ui.snapshot,connection:window.EfantasConnections?.snapshot?.(),origin:window.EfantasHost?.origin,mode:welcome?'welcome':'sample'});
    window.EfantasApiView.paintConnectionLabel($('#connection-label'),connection);
    $('#footer-status').textContent=connection.label;
    hydrateIcons();
    window.EfantasApiView.paintNavigationIcons();
    $('#main').scrollTop = scroll;
    if (focus) {
      const next = document.getElementById(focus.id);
      if (next) { next.focus({ preventScroll: true }); if (typeof next.setSelectionRange === 'function' && focus.start !== null) try { next.setSelectionRange(focus.start, focus.end); } catch (_) { /* number input */ } }
    }
  }
  const routeScroll=new Map();
  function navigate() {
    const route = location.hash.slice(1);
    if (route === 'main') { $('#main').focus(); return; }
    const previous=ui.route;routeScroll.set(previous,$('#main').scrollTop);
    ui.route=window.EfantasWorkspace.routeIds.includes(route)?route:'home';
    photoTasks.watch(photoRoute(ui.route)||['home','roadmap'].includes(ui.route));
    localLlm.watch(ui.route === 'settings');
    render(false); $('#main').scrollTop=routeScroll.get(ui.route)||0;if(previous!==ui.route)$('#main').focus({preventScroll:true});
  }
  document.addEventListener('click', event => {
      if (!event.target.closest('[data-local-llm-open]')) return;
      event.preventDefault();
      location.hash = 'settings';
      navigate();
      requestAnimationFrame(() => { const target=document.getElementById('local-llm'); window.EfantasAppSettings.reveal(target); window.EfantasPaneNavigation?.reveal(target,{block:'start'}); });
    });
    document.addEventListener('sllm-changed',()=>{if(['settings','progress'].includes(ui.route))render();});
  document.addEventListener('llm-setup-changed',()=>{if(['home','connections','progress','settings'].includes(ui.route)||globalThis.EfantasAssistantGuide?.enabled())render();});
    document.addEventListener('connections-changed', () => render());
  document.addEventListener('compatibility-changed', () => render());
    document.addEventListener('model-discovery-changed', () => { if (['home','progress','models'].includes(ui.route)) render(); });
  document.addEventListener('assistant-guide-changed',()=>render());
    document.addEventListener('app-settings-changed', () => { if (ui.route === 'settings') render(); });
  window.EfantasFeatureHub.bind(()=>render());
  function workbenchSearch(event){if(event.target.matches('[data-workbench-query]')){ui.workbenchQuery=event.target.value;if(!event.isComposing)render();}}
  $('#main').addEventListener('input',workbenchSearch);$('#main').addEventListener('compositionend',workbenchSearch);
  function persistDraft() { platform.preferences.set('draft', ui.draft); }
  document.addEventListener('input', event => {
    if (event.target.id === 'search-request') { ui.draft.request = event.target.value; $('#character-count').textContent = ui.draft.request.length + '/500'; persistDraft(); }
    if (event.target.id === 'max-persons') { ui.draft.max_persons = event.target.value; persistDraft(); }
    if (event.target.id === 'result-query') { ui.query = event.target.value; render(); }
  });
  document.addEventListener('change', event => {
    if (event.target.id === 'camera-select') { ui.draft.cameraId = event.target.value; persistDraft(); render(); }
    if (event.target.id === 'result-camera') { ui.cameraFilter = event.target.value; render(); }
  });
  document.addEventListener('submit', event => {
    if (event.target.id !== 'search-form') return;
    event.preventDefault();
    if (!ui.draft.request.trim()) { $('#form-error').hidden = false; $('#form-error').textContent = sourceCopy("p2.shell.desktop.417bc870bc","Enter the target you want to find."); $('#search-request').focus(); return; }
    $('#confirm-request').textContent = ui.draft.request.trim();
    $('#confirm-camera').textContent = cameraFor(ui.draft.cameraId).name;
    $('#confirm-replace').hidden = !active(ui.snapshot.task);
    $('#confirm-dialog').returnValue = '';
    $('#confirm-dialog').showModal();
  });
  $('#confirm-dialog').addEventListener('close', () => {
    if ($('#confirm-dialog').returnValue !== 'start') return;
    try { provider.start(ui.draft); toast(sourceCopy("p2.shell.desktop.8a0d83fa3b","Sample search started.")); } catch (error) { toast(error.message); }
  });
  $('#settings-dialog').addEventListener('close', () => {
    if ($('#settings-dialog').returnValue !== 'apply') return;
    provider.setScenario($('#sample-scenario').value);
    toast(sourceCopy("p2.shell.desktop.bda79d857d","Sample scenario applied."));
  });
  document.addEventListener('click', event => {
    const inputChoice=event.target.closest('[data-workbench-input]');
    if(inputChoice){event.preventDefault();const accepted=photoTasks.prepareInput?.(inputChoice.dataset.workbenchInput);location.hash='photo-tasks';navigate();if(!accepted)toast(window.EfantasLocale?.t('workbench.input_busy',{},"Check the current task first. Your selected input and request are kept.")||sourceCopy("workbench.input_busy","Check the current task first. Your selected input and request are kept."));return;}
    const example = event.target.closest('[data-example]');
    if (example) { ui.draft.request = example.dataset.example; persistDraft(); render(false); $('#search-request').focus(); return; }
    const filter = event.target.closest('[data-filter]');
    if (filter) { ui.filter = filter.dataset.filter; render(false); return; }
    const action = event.target.closest('[data-action]');
    if (!action) return;
    const id = action.dataset.id;
    switch (action.dataset.action) {
      case 'choose-camera': ui.draft.cameraId = id; persistDraft(); break;
      case 'open-result': ui.selected = id; ui.filter = 'all'; ui.query = ''; ui.cameraFilter = 'all'; location.hash = 'results'; break;
      case 'select-result': ui.selected = id; render(false); break;
      case 'stop': provider.stop(); toast(sourceCopy("p2.shell.desktop.85ec6fff98","Sample search stopped.")); break;
      case 'retry': { const task = ui.snapshot.task; if (task) { ui.draft.request = task.request; ui.draft.cameraId = task.cameraId; } persistDraft(); location.hash = 'search'; if (ui.route === 'search') render(); break; }
      case 'review': provider.markReviewed(id); toast(sourceCopy("p2.shell.desktop.61d862afec","Updated the preview review mark.")); break;
      case 'export': { const result = ui.snapshot.events.find(item => item.id === id); if (result) { platform.saveResult(result); toast(sourceCopy("p2.shell.desktop.799677202b","Requested a sample result export.")); } break; }
      case 'reconnect': provider.reconnect(); toast(sourceCopy("p2.shell.desktop.d7cf84d53c","Sample connection restored.")); break;
      case 'clear-filters': ui.filter = 'all'; ui.query = ''; ui.cameraFilter = 'all'; render(); break;
    }
  });
  $('#preview-settings').addEventListener('click', () => { if (welcome) { platform.settingsApi?.openPreview(); return; } $('#sample-scenario').value = ui.snapshot.scenario; $('#settings-dialog').returnValue = ''; $('#settings-dialog').showModal(); });
  window.addEventListener('hashchange', navigate);
  document.addEventListener('app-locale-changed', () => { if (ui.snapshot) render(); });
  let lastAnnouncement = '';
  provider.subscribe(snapshot => {
    ui.snapshot = snapshot;
    render();
    const announcement = snapshot.task?.stage || '';
    if (announcement && announcement !== lastAnnouncement) { $('#announcer').textContent = announcement; lastAnnouncement = announcement; }
  });
  navigate();
  window.addEventListener('pagehide', () => { window.EfantasFeatureHub.destroy(); localLlm.destroy(); firstSetup.destroy(); photoTasks.destroy(); taskDocuments.destroy(); serverTools.destroy(); roleSteps.destroy(); experiments.destroy(); flow.destroy(); workspace.destroy(); provider.destroy(); }, { once: true });
  // Public preview boundary for desktop host smoke checks; never exposes an operations server.
  window.EfantasDesktop = { firstSetup, localLlm, photoTasks, taskDocuments, serverTools, roleSteps, experiments, flow, provider, workspace: workspaceStore, ready: true, mode:welcome?'welcome':'sample' };
  setTimeout(()=>serverTools.refresh(),0);
})();
