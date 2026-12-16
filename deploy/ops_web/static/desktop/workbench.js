/* Read-only task navigation. Native bridges remain the only execution owners. */
(function (root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const copy=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));
  const object = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  const array = value => Array.isArray(value) ? value : [];
  const snapshot = value => object(object(value).state || value);
  const modes = {beginner:sourceCopy("role.beginner.label","Beginner"),general:sourceCopy("role.general.label","General user"),developer:sourceCopy("role.developer.label","Developer"),researcher:sourceCopy("role.researcher.label","Researcher")};
  const modeOf = mode => Object.hasOwn(modes, mode) ? mode : 'general';

  const searchAliases=(key,fallback)=>[...new Set((root.EfantasLocale?.searchTerms?.(key,fallback)||[fallback]).flatMap(value=>value.split('|')).filter(Boolean))];
  const groups = ["analysis","activity","setup","tools"];
  const all = ['beginner','general','developer','researcher'];
  const advanced = ['developer','researcher'];
  const runNames = {queued:sourceCopy("analysis.state.queued","Queued"),preparing:sourceCopy("workbench.state.run.preparing","Preparing analysis"),running:sourceCopy("analysis.state.running","Analyzing"),cancelling:sourceCopy("workbench.state.run.cancelling","Stopping"),succeeded:sourceCopy("analysis.state.succeeded","Completed"),failed:sourceCopy("analysis.state.failed","Failed"),cancelled:sourceCopy("workbench.state.run.cancelled","Stopped"),interrupted:sourceCopy("analysis.state.interrupted","Interrupted")};
  const liveRuns = new Set(['queued','preparing','running','cancelling']);
  const sessionNames = {starting:sourceCopy("workbench.state.session.starting","Starting capture"),active:sourceCopy("workbench.state.session.active","Receiving new scenes"),stalled:sourceCopy("workbench.state.session.stalled","Scene stream stalled"),stopped:sourceCopy("workbench.state.session.stopped","Capture stopped"),failed:sourceCopy("workbench.state.session.failed","Capture failed")};
  const liveSessions = new Set(['starting','active','stalled']);
  const legacyNames = {deploying:sourceCopy("workflow.search.deploying","Preparing search"),running:sourceCopy("workbench.state.device.running","Searching"),stopped:sourceCopy("workflow.feature.stop","Stop search"),ended:sourceCopy("workbench.state.device.ended","Search ended"),error:sourceCopy("workflow.search.failed","Search error")};
  const definitions = [
    ["photo-tasks","New analysis","Choose a photo, video, camera, or screen, then review the analysis plan.","analysis","analysis",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.photo-tasks","New analysis|OCR")],
    ["references","References","Manage internet candidates and references you choose.","analysis","analysis",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.references","References|example")],
    ["identity","Person comparison","Manage consented references and person-comparison settings.","analysis","analysis",["general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.identity","Person comparison|identity")],
    ["progress","Device search request","Review requests, model configuration, and deployment for device search.","analysis","device",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.progress","Device search request|")],
    ["activity","Activity","Follow active analyses, captures, and processing records.","activity","activity",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.activity","Activity|")],
    ["analysis-results","Analysis results","Review run records, results, and evidence for common analysis.","activity","analysis",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.analysis-results","Analysis results|run")],
    ["monitor","Device live video","View device-search detection boxes and video reception.","activity","device",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.monitor","Device live video|")],
    ["results","Device discoveries","Review scenes found by the device-search engine.","activity","device",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.results","Device discoveries|")],
    ["search","Device search status","Review, start, or stop a search on the device.","activity","device",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.search","Device search status|")],
    ["tasks","Tasks","Review active tasks and items needing attention.","activity","tasks",["general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.tasks","Tasks|")],
    ["connections","Device connection","Choose an analysis server on this PC or another device.","setup","connections",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.connections","Device connection|USB|SSH|Tailscale")],
    ["preparation","Preparation","Check required models and optional features.","setup","analysis",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.preparation","Preparation|")],
    ["task-models","Analysis models","Prepare optional models for common analysis.","setup","analysis",["general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.task-models","Analysis models|HF|Hugging Face")],
    ["models","Device models","Inspect model cards and replacement conditions for device deployment.","setup","device",["general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.models","Device models|CV|sLLM|default")],
    ["settings","LLM & app settings","Manage LLM connections, display settings, and help.","setup","settings",["beginner","general","developer","researcher"],searchAliases("p2.shell.workbench.aliases.settings","LLM & app settings|LLM|OpenAI|Claude|Gemini|API|MCP")],
    ["chain","Execution chain","Inspect model order, execution conditions, and adapters.","tools","device",["developer","researcher"],searchAliases("p2.shell.workbench.aliases.chain","Execution chain|")],
    ["configuration","Configuration status","Check whether requested settings are saved and applied on the device.","tools","device",["developer","researcher"],searchAliases("p2.shell.workbench.aliases.configuration","Configuration status|revision")],
    ["domains","Domains","Choose targets and rules for the next request.","tools","device",["developer","researcher"],searchAliases("p2.shell.workbench.aliases.domains","Domains|")],
    ["operations","Operations","Inspect attachment settings and reporting priority.","tools","operations",["developer","researcher"],searchAliases("p2.shell.workbench.aliases.operations","Operations|GPU")],
    ["task-documents","Task documents","Inspect requests, plans, runs, and evidence in the common format.","tools","analysis",["developer","researcher"],searchAliases("p2.shell.workbench.aliases.task-documents","Task documents|MCP|JSON|Task|Plan|Result")],
    ["experiments","Experiment notes","Save and compare baseline conditions, variants, and observations.","tools","records",["researcher","developer"],searchAliases("p2.shell.workbench.aliases.experiments","Experiment notes|")],
    ["tools","Server tools","Open recorded-video analysis, logs, review, and device controls.","tools","tools",["developer","researcher"],searchAliases("p2.shell.workbench.aliases.tools","Server tools|API")]
  ];
  const features = definitions.map(([route,title,description,group,engine,roles,keywords]) => Object.freeze({route,title,description,group,engine,roles:Object.freeze([...roles]),keywords:Object.freeze([...keywords])}));
  const routes = new Set(['features',...features.map(feature => feature.route)]);
  const normalize = value => typeof value === 'string' ? value.normalize('NFKC').toLocaleLowerCase('ko-KR').trim().replace(/\s+/g,' ') : '';
  function catalog() { return features.map(feature => ({...feature,roles:[...feature.roles],keywords:[...feature.keywords]})); }
  function searchFeatures(query = '', mode = 'general') {
    const terms = normalize(typeof query==='string'?query.slice(0,200):'').split(' ').filter(Boolean), role = modeOf(mode);
    return catalog().filter(feature => {
      const labels=(key,fallback)=>root.EfantasLocale?.searchTerms?.(key,fallback)||[copy(key,fallback)];
      const text = normalize([feature.title,feature.description,...labels('workbench.group.'+groups.indexOf(feature.group),feature.group),...labels('features.engine.'+feature.engine,engineIds[feature.engine]),...labels('route.'+feature.route+'.title',feature.title),...labels('route.'+feature.route+'.description',feature.description),...feature.keywords,...feature.roles.flatMap(key=>labels('role.'+key+'.label',modes[key]))].join(' '));
      return terms.every(term => text.includes(term));
    }).sort((left,right) => Number(right.roles.includes(role)) - Number(left.roles.includes(role)));
  }
  function link(route, text, className = '') {
    if (!routes.has(route)) return '';
    return '<a href="#'+route+'" data-route="'+route+'"'+(className?' class="'+className+'"':'')+'>'+text+'</a>';
  }
  function icon(name) {
    const paths = {
      photo:'<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8" cy="9" r="1.5"/><path d="m3 17 5-5 4 4 4-6 5 7"/>',
      video:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="m10 8 6 4-6 4Z"/>',
      camera:'<path d="M3 8h4l2-3h6l2 3h4v12H3Z"/><circle cx="12" cy="13" r="3"/>',
      screen:'<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8m-4-4v4"/>',
      arrow:'<path d="M5 12h14m-5-5 5 5-5 5"/>',
      activity:'<path d="M2 12h4l3-7 5 14 3-7h5"/>',
      connection:'<path d="m7 3 3 3-4 4-3-3m14 14-3-3 4-4 3 3M8 8l8 8m-6-5 3-3m-2 6-3 3"/>',
      results:'<path d="M5 3h14v18H5Z"/><path d="M8 8h8m-8 4h8m-8 4h5"/>'
    };
    return '<svg class="wb-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(paths[name]||paths.arrow)+'</svg>';
  }
  const pill = (text,tone='') => '<span class="wb-pill'+(tone?' wb-'+tone:'')+'">'+esc(text)+'</span>';
  const engineIds={"analysis":"Common analysis","device":"Device search","activity":"Run status","tasks":"Server tasks","connections":"Connection setup","settings":"App settings","operations":"Server operations","records":"Analysis and search records","tools":"Server tools"};
  const stateLabel=(type,labels,state,fallback)=>Object.hasOwn(labels,state)?copy('workbench.state.'+type+'.'+state,labels[state]):copy('workbench.'+fallback,fallback==='capture_unknown'?sourceCopy("workbench.capture_unknown","Capture status unavailable"):sourceCopy("workbench.unknown_status","Status unavailable"));
  function roleChips(feature, mode) {
    if(feature.roles.length===all.length) return '<span class="wb-role-chip">'+esc(copy("workbench.all_users","All users"))+'</span>';
    const role=modeOf(mode),labels=feature.roles.map(key=>'<span class="wb-role-chip'+(key===role?' wb-recommended':'')+'">'+esc(copy('role.'+key+'.label',modes[key]))+'</span>');
    return labels.join('');
  }
  function renderCatalog(query = '', mode = 'general') {
    const filtered=searchFeatures(query,mode), safeQuery=typeof query==='string'?query.slice(0,200):'';
    let html='<div class="wb-catalog" data-key="workbench-catalog"><label class="wb-search-label" for="workbench-feature-query">'+esc(copy("workbench.search_question","Search features"))+'</label><input id="workbench-feature-query" type="search" data-workbench-query value="'+esc(safeQuery)+'" maxlength="200" placeholder="'+esc(copy('workbench.search_placeholder',"Example: screen capture, license plate, models, MCP"))+'" autocomplete="off" aria-describedby="workbench-feature-count"><p id="workbench-feature-count" class="wb-catalog-count" role="status">'+esc(copy(safeQuery?'workbench.search_matches':'workbench.search_available',safeQuery?sourceCopy("features.matches","Matching features: {count}."):sourceCopy("features.available","Features available: {count}."),{count:filtered.length}))+'</p>';
    if(!filtered.length) return html+'<div class="wb-empty"><strong>'+esc(copy("workbench.empty_title","No matching features found."))+'</strong><p>'+esc(copy("workbench.empty_help","Try a shorter term, such as screen, model, or results."))+'</p></div></div>';
    html+='<div class="wb-catalog-groups">'+groups.map(group=>{
      const entries=filtered.filter(feature=>feature.group===group);if(!entries.length)return '';
      return '<section class="wb-feature-group" aria-label="'+esc(copy('workbench.group.'+groups.indexOf(group),['Start analysis','Execution and results','Models and connections','Development and research'][groups.indexOf(group)]))+'"><h3>'+esc(copy('workbench.group.'+groups.indexOf(group),group))+'</h3><div class="wb-feature-grid">'+entries.map(feature=>link(feature.route,'<div class="wb-feature-title"><strong>'+esc(copy('route.'+feature.route+'.title',feature.title))+'</strong>'+icon('arrow')+'</div><p>'+esc(copy('route.'+feature.route+'.description',feature.description))+'</p><div class="wb-feature-meta">'+pill(copy('features.engine.'+feature.engine,engineIds[feature.engine]))+(feature.roles.includes(modeOf(mode))&&feature.roles.length<all.length?pill(copy("workbench.recommended","Suggested for this view"),'recommendation'):'')+'</div><div class="wb-feature-roles" aria-label="'+esc(copy('workbench.role_aria',"Suggested user views"))+'">'+roleChips(feature,mode)+'</div>','wb-feature')).join('')+'</div></section>';
    }).join('')+'</div><p class="wb-catalog-note">'+esc(copy("workbench.catalog_note","These links open app screens. Available features depend on the server, models, and request."))+'</p></div>';
    return html;
  }
  function preparationSummary(value) {
    const preparation=snapshot(value);
    if(preparation.status==='loading') return {title:copy("workbench.prep_loading_title","Checking preparation"),text:copy("workbench.prep_loading_help","Checking required and optional items on the connected server."),tone:'waiting'};
    if(preparation.status==='unsupported') return {title:copy("workbench.prep_unsupported_title","Preparation information unavailable"),text:copy("workbench.prep_unsupported_help","This server does not provide a preparation list. Check its connection and version."),tone:'attention'};
    if(preparation.status!=='ready') return {title:copy("workbench.prep_disconnected_title","Connect to check preparation"),text:copy("workbench.prep_disconnected_help","Connect to a server to check its models and installed packages."),tone:''};
    const required=array(preparation.items).filter(item=>object(item).required===true);
    if(!required.length) return {title:copy("workbench.prep_missing_title","Required items unavailable"),text:copy("workbench.prep_missing_help","The server did not return required items. Refresh the Analysis preparation screen."),tone:'attention'};
    const ready=required.filter(item=>item.state==='ready').length;
    if(ready!==required.length) return {title:copy('workbench.prep_count',"Required items {ready}/{count}",{ready,count:required.length}),text:copy("workbench.prep_incomplete_help","Some models or packages are not ready. Check the required items first."),tone:'attention'};
    return {title:copy("workbench.prep_ready_title","Required items ready"),text:copy("workbench.prep_ready_help","Required files and packages are ready. The plan will check whether your request can run."),tone:'ready'};
  }
  function currentRuns(value) {
    const photo=snapshot(value), seen=new Set(), runs=[];
    for(const raw of [photo.run,...array(photo.runs)]) {
      const run=object(raw);
      if(typeof run.run_id!=='string'||!run.run_id||seen.has(run.run_id))continue;
      seen.add(run.run_id);runs.push(run);
    }
    return runs;
  }
  function currentSession(value) { const session=object(snapshot(value).session);return typeof session.session_id==='string'&&session.session_id?session:null; }
  function historySummary(photo) {
    const runs=currentRuns(photo), finished=runs.filter(run=>run.state==='succeeded').length, working=runs.filter(run=>liveRuns.has(run.state)).length;
    const interrupted=runs.filter(run=>['failed','interrupted','cancelled'].includes(run.state)).length;
    return {runs,finished,working,interrupted};
  }
  function connectionSummary(options={}) {
    const app=root.EfantasDesktop,helper=root.EfantasWorkbenchStatus||(typeof module!=='undefined'&&module.exports?require('./workbench-status.js'):null);
    if(!helper?.connectionSummary){
      // Standalone feature/help embeds can load this module without the app shell.
      const photo=snapshot(options.photo),legacy=snapshot(options.legacy),connected=options.connection?.closed!==true&&(photo.connection==='ready'||legacy.connected===true||options.connected===true);
      return {ready:connected,readonly:typeof photo.any_write_allowed==='boolean'?!photo.any_write_allowed:typeof photo.write_allowed==='boolean'?!photo.write_allowed:photo.connection==='ready'&&photo.supported!==false&&photo.can_write===false,
        analysisAllowed:typeof photo.write_allowed==='boolean'?photo.write_allowed:photo.can_write!==false,
        label:connected?copy('connection.summary.analysis_ready',"Analysis server connected"):copy('connection.summary.idle',"Not connected")};
    }
    return helper.connectionSummary({photo:snapshot(options.photo),server:snapshot(options.legacy),connection:options.connection||root.EfantasConnections?.snapshot?.(),origin:root.EfantasHost?.origin,mode:options.shellMode||app?.mode,
      ...(options.connected===true?{server:{...snapshot(options.legacy),connected:true}}:{})});
  }
  function nextAction(options) {
    const photo=snapshot(options.photo),preparation=snapshot(options.preparation),legacy=snapshot(options.legacy),connected=connectionSummary(options).ready===true;
    if(!connected)return {route:'connections',title:copy("workbench.next_connect_title","Connect an analysis device first."),text:copy("workbench.next_connect_help","Choose this PC or a server on another device."),action:copy("workbench.next_connect_action","Connect a device")};
    if(photo.pending_command||photo.pending_session_command)return {route:'activity',title:copy("workbench.next_pending_title","Check the request already sent."),text:copy("workbench.next_pending_help","Check current analysis and capture commands before sending another request."),action:copy("workbench.next_pending_action","View current activity")};
    if(photo.run&&liveRuns.has(photo.run.state)||liveSessions.has(photo.session?.state))return {route:'activity',title:copy("workbench.next_active_title","A task is in progress."),text:copy("workbench.next_active_help","View analysis and capture status, or stop a task if needed."),action:copy("workbench.next_active_action","View progress")};
    if(preparation.status==='ready'&&array(preparation.items).some(item=>object(item).required===true&&item.state!=='ready'))return {route:'preparation',title:copy("workbench.next_prep_title","Prepare the required items."),text:copy("workbench.next_prep_help","Prepare required models first. Add optional features when needed."),action:copy("workbench.prep_action","Check preparation")};
    // reveal: Device connection opens with its permission step in view, where the fix is (connections.js).
    if(connectionSummary(options).readonly===true)return {route:'connections',reveal:'permission',title:copy("workbench.next_readonly_title","This connection is read-only."),text:copy("workbench.next_readonly_help","Reconnect this device on the Device connection page to get permission to start analyses."),action:copy("workbench.next_readonly_action","Get permission")};
    if(connectionSummary(options).analysisAllowed===false)return {route:'connections',reveal:'permission',title:copy('workbench.next_permission_title',"This connection does not allow analysis requests."),text:copy('workbench.next_readonly_help',"Reconnect this device on the Device connection page to get permission to start analyses."),action:copy('workbench.next_readonly_action',"Get permission")};
    if(photo.supported===false)return {route:'connections',title:copy("workbench.next_unsupported_title","Check this server’s analysis support."),text:copy("workbench.next_unsupported_help","The server needs the common analysis API. Device search is available separately in Feature library."),action:copy("workbench.next_unsupported_action","Check server connection")};
    if(photo.plan&&photo.plan_confirmed===false)return {route:'photo-tasks',title:copy("workbench.next_plan_title","Review the execution plan."),text:copy("workbench.next_plan_help","Review and approve the models and conditions before starting analysis."),action:copy("workbench.next_plan_action","Review plan")};
    if(photo.task&&photo.task_confirmed===false)return {route:'photo-tasks',title:copy("workbench.next_task_title","Review the interpreted request."),text:copy("workbench.next_task_help","Check the target and conditions, then continue."),action:copy("workbench.next_task_action","Review request")};
    if(photo.input)return {route:'photo-tasks',title:copy("workbench.next_input_title","Continue with the selected input."),text:copy("workbench.next_input_help","Review your request and plan before starting analysis."),action:copy("workbench.next_input_action","Continue analysis")};
    return {route:'photo-tasks',title:copy("workbench.next_empty_title","Choose a photo or video to analyze."),text:copy("workbench.next_empty_help","Ask to find objects, check conditions, or count them."),action:copy("workbench.next_empty_action","Start analysis")};
  }
  function renderHome(options = {}) {
    options=object(options);const mode=modeOf(options.mode),photo=snapshot(options.photo),legacy=snapshot(options.legacy),summary=historySummary(photo),next=nextAction(options),prep=preparationSummary(options.preparation);
    const connection=connectionSummary(options),connected=connection.ready===true;
    const active=(photo.connection==='ready'&&(summary.working>0||liveSessions.has(photo.session?.state)))||(legacy.connected===true&&['running','deploying'].includes(legacy.task?.status));
    const introductions={beginner:copy("workbench.intro_beginner","Choose an input and describe what you want to know. Follow the steps from preparation to results."),general:copy("workbench.intro_general","Find or count objects and check matching scenes."),developer:copy("workbench.intro_developer","Review execution plans, model blocks, and result evidence."),researcher:copy("workbench.intro_researcher","Compare runs and evidence with the models and decision conditions.")};
    let html='<div class="page-heading wb-page-heading" data-key="heading"><div><div class="eyebrow">'+esc(copy("workbench.start_eyebrow","Home"))+'</div><h1>'+esc(copy("workbench.home_title","Choose what to find out"))+'</h1><p>'+esc(introductions[mode])+'</p></div>'+pill(copy('role.'+mode+'.label',modes[mode]))+'</div>';
    html+='<section class="panel wb-next" data-key="workbench-next" aria-label="'+esc(copy('workbench.next_aria',"Next action"))+'"><div class="wb-next-copy"><span class="wb-overline">'+esc(copy("workbench.now_label","What to do next"))+'</span><h2>'+esc(next.title)+'</h2><p>'+esc(next.text)+'</p></div>'+link(next.route,esc(next.action)+icon('arrow'),'button primary').replace('<a ',next.reveal==='permission'?'<a data-connection-reveal="permission" ':'<a ')+'</section>';
    // The start roadmap's one-line state (start-roadmap.js); absent when that module is not loaded.
    html+=root.EfantasStartRoadmap?.summary({photo:options.photo,preparation:options.preparation})||'';
    html+='<section class="wb-input-section" aria-labelledby="workbench-input-heading"><div class="wb-section-heading"><h2 id="workbench-input-heading">'+esc(copy("workbench.input_title","Choose input"))+'</h2><p>'+esc(copy("workbench.input_help","Choose an input to open the analysis screen."))+'</p></div><div class="wb-input-grid">'+[['photo',copy("workbench.photo","Photo"),copy("workbench.photo_help","Find and count objects in a photo")],['video',copy("workbench.video","Video"),copy("workbench.video_help","Analyze a saved video or segment")],['camera',copy("workbench.camera","Camera"),copy("workbench.camera_help","Analyze live camera scenes")],['screen',copy("workbench.screen","Screen"),copy("workbench.screen_help","Analyze scenes on your screen")]].map(([id,title,description])=>link('photo-tasks',icon(id)+'<strong>'+esc(title)+'</strong><span>'+esc(description)+'</span><small>'+esc(copy('workbench.input_pick',"Choose input"))+' '+icon('arrow')+'</small>','wb-input-card').replace('<a ', '<a data-workbench-input="'+id+'" ')).join('')+'</div><p class="wb-input-note">'+esc(copy("workbench.input_note","Use this PC’s camera or screen, or an input supported by the connected device. Confirm the input and consent before capture."))+'</p></section>';
    if(active)html+='<section class="panel wb-resume" data-key="workbench-resume">'+icon('activity')+'<div><h2>'+esc(copy("workbench.resume_title","View your ongoing task."))+'</h2><p>'+esc(copy("workbench.resume_help","View common analysis and device search separately."))+'</p></div>'+link('activity',copy("workbench.resume_action","View current activity")+icon('arrow'),'button secondary-button')+'</section>';
    html+='<div class="wb-status-grid"><section class="panel wb-status-card" data-key="workbench-connection"><div class="wb-status-title">'+icon('connection')+'<h2>'+esc(copy("workbench.connection_title","Connection and preparation"))+'</h2></div>'+pill(connection.label,connected?'ready':'attention')+'<h3>'+esc(prep.title)+'</h3><p>'+esc(prep.text)+'</p><div class="wb-card-actions">'+link('connections',copy("workbench.connect","Device connection"),'quiet-link')+link('preparation',esc(copy('workbench.prep_action',"Check preparation"))+' '+icon('arrow'),'quiet-link')+'</div></section><section class="panel wb-status-card" data-key="workbench-history"><div class="wb-status-title">'+icon('results')+'<h2>'+esc(copy("workbench.history_title","Recent analysis"))+'</h2></div>'+(summary.runs.length?'<dl class="wb-run-counts"><div><dt>'+esc(copy("workbench.history_count","Listed runs"))+'</dt><dd>'+summary.runs.length+'</dd></div><div><dt>'+esc(copy("workbench.complete","Completed"))+'</dt><dd>'+summary.finished+'</dd></div><div><dt>'+esc(copy("workbench.in_progress","In progress"))+'</dt><dd>'+summary.working+'</dd></div></dl><p>'+esc(copy("workbench.history_scope","This is the latest retrieved analysis list, not a lifetime total or object count."))+'</p>'+(photo.connection!=='ready'?'<p class="wb-attention">'+esc(copy("workbench.history_offline","The server is disconnected, so the latest status is unavailable."))+'</p>':''):'<p>'+esc(copy("workbench.history_empty","No runs have been retrieved yet. Start an analysis or load the run history."))+'</p>')+link('analysis-results',esc(copy('workbench.history_action',"View runs and results"))+' '+icon('arrow'),'quiet-link')+'</section></div>';
    html+='<section class="panel wb-next" data-key="workbench-features"><div class="wb-next-copy"><h2>'+esc(copy("workbench.features_title","Find a feature"))+'</h2><p>'+esc(copy("workbench.features_help","Find capture, models, LLM connections, and experiments in one place."))+'</p></div>'+link('features',esc(copy('workbench.features_action',"Open Feature library"))+' '+icon('arrow'),'button secondary-button')+'</section>';
    return html;
  }
  function renderActivity(options = {}) {
    options=object(options);const photo=snapshot(options.photo),legacy=snapshot(options.legacy),runs=currentRuns(photo).filter(run=>liveRuns.has(run.state)),session=currentSession(photo),task=object(legacy.task);
    let html='<div class="page-heading" data-key="heading"><div><div class="eyebrow">'+esc(copy("workbench.activity_eyebrow","Activity and results"))+'</div><h1>'+esc(copy("workbench.activity_title","Current activity"))+'</h1><p>'+esc(copy("workbench.activity_help","Analysis, capture, and device search are separate tasks. Their reported states appear separately."))+'</p></div></div>'+(photo.connection!=='ready'?'<p class="wb-attention" role="status">'+esc(copy("workbench.activity_offline","Check the analysis server connection. Cached analysis and capture information shows the last retrieved state, not the current state."))+'</p>':'')+'<div class="wb-activity-grid">';
    html+='<section class="panel wb-activity-card" data-key="workbench-active-analysis"><h2>'+esc(copy("workbench.analysis_title","Common analysis"))+'</h2>'+pill(copy("workbench.analysis_badge","Analysis from the app and MCP"))+(runs.length?'<ul class="wb-live-list">'+runs.map(run=>'<li><strong>'+esc(stateLabel('run',runNames,run.state,'unknown_status'))+'</strong><code>'+esc(run.run_id)+'</code></li>').join('')+'</ul>':'<p>'+esc(copy("workbench.analysis_empty","No active analysis appears in the retrieved list."))+'</p>')+(photo.pending_command?'<p class="wb-attention">'+esc(copy("workbench.analysis_pending","Check the outcome of the analysis request already sent."))+'</p>':'')+link('photo-tasks',esc(copy('workbench.analysis_status_action',"View analysis status and stop options"))+' '+icon('arrow'),'quiet-link')+link('analysis-results',copy("workbench.analysis_history_action","View runs and results"),'quiet-link')+'</section>';
    html+='<section class="panel wb-activity-card" data-key="workbench-active-capture"><h2>'+esc(copy("workbench.capture_title","Camera and screen capture"))+'</h2>'+(session?'<p>'+pill(stateLabel('session',sessionNames,session.state,'capture_unknown'),liveSessions.has(session.state)?'attention':'')+'</p><code>'+esc(session.session_id)+'</code>'+(session.state==='stalled'?'<p>'+esc(copy("workbench.capture_stalled","No new scenes are arriving. Previous scenes are not shown as live."))+'</p>':''):'<p>'+esc(copy("workbench.capture_empty","No capture session is selected. Check the analysis screen for other active sessions."))+'</p>')+(photo.pending_session_command?'<p class="wb-attention">'+esc(copy("workbench.capture_pending","Check the outcome of the capture command already sent."))+'</p>':'')+link('photo-tasks',esc(copy('workbench.capture_action',"View capture sessions and stop options"))+' '+icon('arrow'),'quiet-link')+'</section>';
    html+='<section class="panel wb-activity-card" data-key="workbench-active-search"><h2>'+esc(copy("workbench.device_title","Device search"))+'</h2>'+pill(copy("workbench.device_badge","Search running on the device"))+(legacy.connected===true&&task.status?'<h3>'+esc(stateLabel('device',legacyNames,task.status,'unknown_status'))+'</h3>'+(typeof task.runId==='string'&&task.runId?'<code>'+esc(task.runId)+'</code>':''):'<p>'+esc(copy("workbench.device_empty","Check the device connection and search status. These are retrieved separately from common analysis."))+'</p>')+'<div class="wb-card-actions">'+link('search',esc(copy('workbench.device_action',"Search status and stop"))+' '+icon('arrow'),'quiet-link')+link('monitor',copy("workbench.device_monitor","Live view"),'quiet-link')+'</div></section></div>';
    return html+'<p class="wb-catalog-note">'+esc(copy("workbench.activity_note","Opening this screen does not start or stop analysis. Review the task’s screen and choose an action yourself."))+'</p>';
  }
  const api={catalog,searchFeatures,renderCatalog,renderHome,renderActivity,nextAction,preparationSummary,currentRuns};
  root.EfantasWorkbench=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
