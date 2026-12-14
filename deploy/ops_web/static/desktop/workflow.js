/* Navigation advice derives from current observations; it never submits commands. */
(function(root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)||fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const configuration=root.EfantasConfiguration || require('./configuration.js');
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const features=[
    ['search','searchControl',sourceCopy("p2.shell.workflow.1dc60e2517","New search or domain change"),'search'],
    ['registration','registrationControl',sourceCopy("workflow.feature.registration","Register a model"),'models'],
    ['deploy','deployControl',sourceCopy("workflow.feature.deploy","Add or replace a model"),'models'], ['edit','chainControl',sourceCopy("workflow.feature.edit","Save chain settings"),'chain'],
    ['restore','configRestore',sourceCopy("workflow.feature.restore","Restore previous settings"),'configuration'], ['stop','stopControl',sourceCopy("workflow.feature.stop","Stop search"),'search'], ['restart','restartControl',sourceCopy("workflow.feature.restart","Restart search"),'search'],
    ['promotion','promotionControl',sourceCopy("workflow.feature.promotion","Approve model promotion"),'models'], ['feedback','feedbackApi',sourceCopy("workflow.feature.feedback","Save report feedback"),'results'],
  ];
  const workspace=root.EfantasWorkspace||require('./workspace.js'),steps=workspace.steps;
  const stages={domains:[sourceCopy("route.domains.title","Domains"),sourceCopy("workflow.stage.domains.detail","Choose the target and rules.")],monitor:[sourceCopy("workflow.stage.monitor.title","Live monitoring"),sourceCopy("workflow.stage.monitor.detail","View received video with detection boxes.")],models:[sourceCopy("analysis.view.models","Model library"),sourceCopy("workflow.stage.models.detail","Review registered models and their scope before adding or replacing them.")],
    progress:[sourceCopy("workflow.stage.progress.title","Request and progress"),sourceCopy("workflow.stage.progress.detail","Choose a video source and enter a request to prepare the analysis.")],
    chain:[sourceCopy("route.chain.title","Execution chain"),sourceCopy("workflow.stage.chain.detail","Check model order, enabled blocks, and execution conditions.")],
    configuration:[sourceCopy("route.configuration.title","Configuration status"),sourceCopy("workflow.stage.configuration.detail","Compare the PC request, saved device settings, and startup records, and review a restore.")],
    search:[sourceCopy("workflow.stage.search.title","Search"),sourceCopy("workflow.stage.search.detail","Review search or restart conditions, then check the result and current status.")],
    results:[sourceCopy("workflow.stage.results.title","Findings"),sourceCopy("workflow.stage.results.detail","Review scenes, reports, and sources.")],
    tasks:[sourceCopy("workflow.stage.tasks.title","Task details"),sourceCopy("p2.shell.workflow.51f83d8805","Review the current step, waiting reason, and detailed records.")]};
  const routes={stop_search:'search',start_search:'search',register_model:'models',deploy:'models',set_layer:'chain',remove_layer:'chain',restore_layer:'configuration',restart_search:'search'};
  const featureLabel=key=>tr('workflow.feature.'+key,features.find(row=>row[0]===key)?.[2]||key);
  const stageText=(id,index)=>tr('workflow.stage.'+id+'.'+(index?'detail':'title'),stages[id]?.[index]||id);
  const kindText=kind=>{const labels={required:tr('workflow.kind.required',"Required"),optional:tr('workflow.kind.optional',"Optional"),working:tr('workflow.kind.working',"In progress"),check:tr('workflow.kind.check',"Needs attention"),review:tr('workflow.kind.review',"Review")};return Object.hasOwn(labels,kind)?labels[kind]:kind;};
  function capabilities(platform) {return Object.fromEntries(features.map(([key,bridge])=>[key,!!platform[bridge]]));}
  function connectionLabel(flags,sample) {
    if(sample)return sample==='restore'?tr("workflow.sample.restore","Sample restore practice"):tr("workflow.sample.search","Sample search practice");
    // Say what the user can do. The 'search' permission also starts photo and video analyses.
    if(flags.search)return tr("workflow.connection.can_run","Can run analysis");
    const enabled=features.filter(([key])=>flags[key]);
    return enabled.length>1?tr("workflow.connection.features","{count} request features enabled",{count:enabled.length}):enabled.length?tr("workflow.connection.feature","{feature} enabled",{feature:featureLabel(enabled[0][0])}):tr("workflow.connection.read_only","Read only");
  }
  function pending(context) {return (context.commands||[]).find(c=>c&&(c.busy||c.unresolved));}
  function next(context) {
    const {state={},config={},flags={},mode='general',sample}=context;
    const task=state.task, command=pending(context);
    const item=(id,title,detail,route,label,tone='neutral')=>({id,title,detail,route,label,tone});
    if(command)return item('pending',tr("workflow.pending.title","Check the pending request first"),
      (state.connected?'':tr("workflow.pending.disconnected","The server is disconnected, so the current result is unknown. "))+(command.message||tr("workflow.pending.wait","Wait for the result before making another change.")),
      (Object.hasOwn(routes,command.action)?routes[command.action]:null)||(command.kind==='promotion'?'models':'configuration'),tr("workflow.pending.open","View request status"),'pending');
    if(!state.connected)return item('connection',state.connection==='loading'?tr("workflow.connection.wait","Waiting for the server"):tr("workflow.connection.check","Check the server connection first"),
      tr("workflow.connection.note","Reconnect to check the current search and settings. Saved results remain available."),null,tr("workflow.connection.refresh","Check connection again"),'unknown');
    if(sample)return item('sample',tr("workflow.sample.title","Try the sample workflow"),sample==='restore'?tr("workflow.sample.restore_note","Review the sample restore and its saved result."):tr("workflow.sample.search_note","Review the sample request, start it, and inspect the result."),sample==='restore'?'configuration':'search',tr("workflow.sample.open","Open sample"));
    if(task?.status==='deploying')return item('preparing',tr("workflow.search.preparing","Preparing the search"),task.stage||tr("workflow.search.preparing_note","The server is preparing the search request."),'search',tr("workflow.search.preparation_open","View preparation"),'pending');
    if(task?.status==='error')return item('error',tr("workflow.search.error","Check the search error"),task.stage||tr("workflow.search.error_note","An error was reported while preparing or running the search."),'search',tr("workflow.search.error_open","View error"),'pending');
    if(!task&&flags.search)return item('no-search',tr("workflow.request.title","Start a new task"),tr("workflow.request.note","Choose a video source and enter a request. Current models and settings are reused where possible."),'progress',tr("workflow.request.open","Write request"));
    if(!task)return item('no-search',tr("workflow.search.none","No search is registered yet"),tr("workflow.search.none_note","Browse supported domains. A search prepared on the server appears here. Selecting a domain does not start a search."),'domains',tr("workflow.search.domains_open","View supported domains"));
    const value=config.value;
    if(config.status!=='ready'||config.deviceStatus!=='ready'||!value?.device.query.usable)
      return item('configuration',tr("workflow.config.title","Check the current settings first"),tr("workflow.config.note","Refresh the saved device settings and execution records before making changes."),'configuration',tr("workflow.config.open","View settings status"),'unknown');
    if(!task.id||value.requested.query!==task.id)
      return item('query',tr("workflow.query.title","Compare the search request records"),tr("workflow.query.note","The search and settings records may be from different times, or a request ID is missing. Compare the latest records."),'configuration',tr("workflow.query.open","Compare request records"),'unknown');
    const comparison=configuration.comparisons(value), runner=value.runner;
    if(comparison.stored!=='same'||comparison.query==='conflict')
      return item('storage',tr("workflow.storage.title","Check the saved device settings"),tr("workflow.storage.note","The PC request differs from the saved device settings, or comparison data is missing. Check the saved settings first."),'configuration',tr("workflow.storage.open","Compare saved settings"),'pending');
    if(runner.state==='unknown'||!['running','stopped'].includes(runner.state))
      return item('observation',tr("workflow.device.title","Checking whether the device is running"),tr("workflow.device.note","The settings are saved, but whether they are running is not yet confirmed. Check the device status."),'configuration',tr("workflow.device.open","View device status"),'unknown');
    if(runner.state==='stopped'||comparison.started==='different'||comparison.query==='different'||comparison.aux==='different'||runner.restart===true) {
      const canReview=flags.restart&&['running','stopped','error'].includes(task.status);
      return item('restart',canReview?tr("workflow.restart.title","Review the restart"):tr("workflow.restart.applied_title","Check the active settings"),
        tr("workflow.restart.prefix","The search is stopped, or the saved settings differ from those used at startup. ")+(canReview?tr("workflow.restart.review","Review the request and conditions before restarting."):tr("workflow.restart.enable","Enable restart in the connection settings before reviewing it.")),
        canReview?'search':'configuration',canReview?tr("workflow.restart.open","Review restart conditions"):tr("workflow.restart.settings_open","View active settings"),'pending');
    }
    if(comparison.started!=='same'||comparison.query!=='same'||comparison.aux!=='same'||task.status!=='running')
      return item('records',tr("workflow.records.title","Check the execution records"),tr("workflow.records.note","It is not yet confirmed that the settings, request, helper configuration, and search status match."),'configuration',tr("workflow.records.open","Compare execution records"),'unknown');
    if(mode==='developer')return item('models',tr("workflow.models.title","Review the next model setup"),tr("workflow.models.note","The saved settings match the startup records. Review the registered models’ supported scope and chain connections."),'models',tr("workflow.models.open","Open model library"));
    if(mode==='researcher')return item('evidence',tr("workflow.evidence.title","Review reports and model evidence"),tr("workflow.evidence.note","Check the result sources, known model limitations, and available evidence."),'results',tr("workflow.evidence.open","View result sources"));
    const count=(state.events||[]).filter(e=>!e.reviewed).length;
    return count?item('results',tr("workflow.results.count","Findings to review: {count}",{count}),tr("workflow.results.note","Review the scenes and reports, then confirm candidates or leave feedback."),'results',tr("workflow.results.open","View findings"))
      :item('watch',tr("workflow.watch.title","Check the search status"),tr("workflow.watch.note","All displayed candidates have been reviewed, or there are no new candidates yet. Check video reception and search status."),'search',tr("workflow.watch.open","View search status"));
  }
  function link(item) {
    return item.route?'<a class="button secondary-button" href="#'+item.route+'">'+esc(item.label)+'</a>'
      :'<button class="button secondary-button" data-action="refresh">'+esc(item.label)+'</button>';
  }
  function home(context) {
    const item=next(context), flags=context.flags||{};
    return '<div class="workflow-next" data-key="workflow-next" data-next="'+item.id+'" data-tone="'+item.tone+'"><div><span class="eyebrow">'+esc(tr("workflow.heading.next","Next action"))+'</span><h3>'+esc(item.title)+'</h3><p>'+esc(item.detail)+'</p></div>'+link(item)+'</div>'
      +(context.sample?'':'<details class="workflow-capabilities" data-key="workflow-capabilities"'+(context.featuresOpen?' open':'')+'><summary data-action="workflow-features">'+esc(connectionLabel(flags))+' · '+esc(tr("workflow.heading.features","Available features"))+'</summary><p>'+esc(tr("workflow.features.note","Select the server and enabled features in Device connection. Review each change in its own panel."))+'</p><ul>'
        +features.map(([key,,label,route])=>'<li><a href="#'+route+'">'+esc(featureLabel(key))+'</a><span>'+ (flags[key]?(context.state?.connected?tr("workflow.permission.available","Requests enabled"):tr("workflow.permission.after_connect","Available after connection")):tr("workflow.permission.read_only","View only"))+'</span></li>').join('')+'</ul></details>');
  }
  function path(context={}) {return !context.sample&&['beginner','general'].includes(context.mode)?['progress','monitor','results']:[...steps];}
  function photoProgress(photo={},route='photo-tasks') {
    const kind=photo.input?.kind||photo.task?.inputs?.[0]?.kind||photo.plan?.inputs?.[0]?.kind;
    const isVideo=['video','camera','screen'].includes(kind),media=isVideo?tr("workflow.media.video","video"):tr("workflow.media.image","image");
    const states={queued:tr("workflow.run.queued","Queued"),preparing:tr("workflow.run.preparing","Preparing"),running:tr("workflow.photo.running","Analyzing {media}",{media}),cancelling:tr("workflow.run.cancelling","Cancelling"),succeeded:tr("workflow.photo.succeeded","Analysis complete ({media})",{media}),failed:tr("workflow.run.failed","Analysis failed"),cancelled:tr("workflow.run.cancelled","Cancelled"),interrupted:tr("workflow.run.interrupted","Interrupted")};
    const stateLabel=value=>Object.hasOwn(states,value)?states[value]:String(value??'');
    const phases={connecting:[tr("workflow.photo.connect","Connect to an analysis server ({media})",{media}),tr("workflow.photo.connect_note","Choose an analysis server in Device connection.")],input:[tr("workflow.photo.input","Choose a photo or video"),tr("workflow.photo.input_note","Upload a file from this PC or select a file on the server.")],interpreting:[tr("workflow.photo.interpreting_title","Interpreting the request"),tr("workflow.photo.interpreting_note","Waiting for the LLM response. If you stop waiting, processing on the server may continue.")],request:[tr("workflow.photo.request","Describe what to check in this {media}",{media}),photo.input?.kind==='video'?tr("workflow.photo.request_video","Choose a target and whether to find it or count distinct tracks."):tr("workflow.photo.request_image","Enter a request, or set people-count or license plate conditions directly.")],clarification:[tr("workflow.photo.clarify","Add a little more detail"),tr("workflow.photo.clarify_note","Answer the question on screen. Your answer is interpreted together with the original request.")],confirm:[tr("workflow.photo.confirm","Review the interpreted request"),tr("workflow.photo.confirm_note","Check the target and conditions, then create a plan.")],planning:[tr("workflow.photo.planning","Creating the plan"),tr("workflow.photo.planning_note","The server is checking the required blocks and preparation.")],plan:[tr("workflow.photo.plan","Review the plan"),tr("workflow.photo.plan_note","Review readiness and the selected models, then start analysis.")],running:[tr("workflow.photo.analyzing","Analyzing the {media}",{media}),tr("workflow.photo.running_note","Check each block and the processing records from the server.")],result:[tr("workflow.photo.result","Review the results"),isVideo?tr("workflow.photo.result_video","Check completion, distinct tracks, and representative scenes."):tr("workflow.photo.result_image","Check completion, uncertain targets, and evidence images.")]};
    let [title,detail]=phases[photo.phase]||phases.connecting;
    if(photo.run){title=stateLabel(photo.run.state)||tr("workflow.photo.state","Analysis status ({media})",{media});}
    if(photo.connection!=='ready'){title=tr("workflow.photo.connection","Check the analysis connection ({media})",{media});detail=tr("workflow.photo.disconnected_note","Reconnect to verify the current execution. Earlier records do not confirm its present state.");}
    else if(photo.supported===false){title=tr("workflow.photo.unsupported","Connect to a server that supports {media} analysis",{media});detail=tr("workflow.photo.unsupported_note","This server does not provide the common task API. Update the server, then reconnect.");}
    else if(photo.pending_command){title=tr("workflow.photo.pending","Checking the submitted command");detail=tr("workflow.photo.pending_note","No new command is sent while its outcome is unknown. Check the command status shown on screen.");}
    else if(photo.error){title=tr("workflow.photo.error","Check the {media} analysis request",{media});detail=photo.error.message||tr("workflow.photo.error_note","Check the error shown on screen.");}
    else if(photo.readiness?.state==='needs_setup'){title=tr("workflow.photo.setup","Complete the required preparation");detail=tr("workflow.photo.setup_note","Check the plan’s preparation requirements. This panel does not install models or packages automatically.");}
    else if(photo.readiness?.state==='unsupported'){title=tr("workflow.photo.support","Check the supported scope");detail=tr("workflow.photo.support_note","The request cannot run yet. Review the plan’s reasons and alternatives.");}
    if(photo.connection==='ready'&&!photo.error&&!photo.pending_command&&!photo.run){
      if(['starting','active','stalled'].includes(photo.session?.state)){
        title=photo.session.state==='stalled'?tr("workflow.capture.check","Check the capture input"):photo.session.state==='starting'?tr("workflow.capture.preparing","Preparing capture"):tr("workflow.capture.active","Capturing screen or camera");
        detail=tr("workflow.capture.note","Select the current frame or a recent clip, or analyze the next interval. Capture and analysis can be stopped separately.");
      }
      if(photo.quick_answer?.state==='running'){title=tr("workflow.quick.running","The external AI is preparing an answer");detail=tr("workflow.quick.note","The approved input and question are being processed. This answer is separate from tracking. Closing the app does not cancel an external request.");}
    }
    const phaseSection={input:'input',request:'request',confirm:'interpretation',plan:'plan',execute:'run'}[photo.current_stage]||{input:'input',request:'request',interpreting:'request',clarification:'interpretation',confirm:'interpretation',planning:'plan',plan:'plan',running:'run',result:'run'}[photo.phase]||'input';
    let target='photo-tasks',action=tr("workflow.jump.current","Go to current step");
    if(photo.connection!=='ready'){target='connections';action=tr("workflow.jump.connection","Open connection settings");}
    else if(photo.run||photo.pending_command){target=photo.run&&['succeeded','failed','cancelled','interrupted'].includes(photo.run.state)?'analysis-results':'activity';action=target==='activity'?tr("workflow.jump.execution","View run status"):tr("workflow.jump.results","View results");}
    else if(photo.readiness?.state==='needs_setup'){target='preparation';action=tr("workflow.jump.preparation","View required preparation");}
    const notes={'task-models':[tr("workflow.models.ready_title","Prepare analysis models"),tr("workflow.models.ready_note","These models are for common analysis. Device search models are managed separately.")],identity:[tr("workflow.identity.optional","Person comparison is optional"),tr("workflow.identity.note","Register only approved references and check the comparison scope. A match does not establish identity.")],references:[tr("workflow.references.title","Review reference material"),tr("workflow.references.note","Review search candidates and select the references yourself.")],activity:[tr("workflow.activity.title","Check execution and capture"),detail],'analysis-results':[tr("workflow.results.title","Review results and evidence for each run"),detail]};
    if(notes[route]&&!photo.error&&!photo.pending_command&&photo.connection==='ready') [title,detail]=notes[route];
    const jump='<a class="button secondary-button" href="#'+target+'"'+(target==='photo-tasks'?' data-work-section="'+phaseSection+'"':'')+'>'+esc(action)+'</a>';
    const logs=(photo.events||[]).slice(-20).reverse();
    return '<section class="execution-summary" data-photo-summary><section class="work-guidance" aria-labelledby="work-guidance-title"><div class="work-pane-heading"><span class="eyebrow">'+esc(tr("workflow.heading.analysis","Analysis status and shortcuts"))+'</span></div><h2 id="work-guidance-title">'+esc(title)+'</h2><p>'+esc(detail)+'</p>'+jump+'</section>'
      +'<section class="work-terminal" aria-labelledby="work-terminal-title"><div class="work-pane-heading"><h2 id="work-terminal-title">'+esc(tr("workflow.photo.records","Processing log ({media})",{media}))+'</h2><span>'+esc(photo.connection==='ready'?tr("workflow.connection.ready","Connected"):tr("workflow.connection.unknown","Connection unverified"))+'</span></div><p class="terminal-caption">'+esc(logs.length?tr("workflow.records.count","Recent records: {count}",{count:logs.length}):tr("workflow.records.none","No recent records"))+'</p><ol class="terminal-lines" tabindex="0" aria-label="'+esc(tr("workflow.records.label","Analysis processing records"))+'">'
      +logs.map(e=>'<li><time>'+esc(e.at)+'</time><span class="terminal-source">['+esc(e.node_id||tr("workflow.event.run","Run"))+']</span><span>'+esc(stateLabel(e.state))+(e.info?': '+esc((typeof e.info==='object'?JSON.stringify(e.info):String(e.info)).slice(0,1600)):'')+'</span></li>').join('')
      +(!logs.length?'<li><span>'+esc(tr("workflow.records.empty","No execution records received yet."))+'</span></li>':'')+'</ol>'+(photo.run?'<p class="terminal-caption">'+esc(tr("workflow.records.run_id","Run ID: "))+''+esc(photo.run.run_id)+'</p>':'')+'</section></section>';
  }
  function contextProgress(context,route) {
    const state=context.state||{},photo=context.photo||{};
    const descriptions={
      preparation:[tr("workflow.context.preparation","Analysis preparation"),tr("workflow.context.preparation_note","Check the required models and install only what is needed."),'preparation',tr("workflow.context.preparation_open","View preparation items")],
      connections:[tr("workflow.context.connections","Device connection"),tr("workflow.context.connections_note","Choose an analysis server on this PC or another device. Use a video source supported by that device."),'connections',tr("workflow.context.connections_open","View connection settings")],
      settings:[tr("workflow.context.settings","App and LLM settings"),tr("workflow.context.settings_note","Check the app’s chat assistant, the server’s request interpretation LLM, and the display and help settings separately."),'settings',tr("workflow.context.settings_open","View settings")],
      monitor:[tr("workflow.context.monitor","Live device search"),tr("workflow.context.monitor_note","Check the search overlay and video reception. Choose camera or screen input for common analysis in New analysis."),'photo-tasks',tr("workflow.context.monitor_open","Analyze camera or screen")],
      'task-documents':[tr("workflow.context.documents","Common task documents"),tr("workflow.context.documents_note","Review the request, plan, and result documents shared by the app and MCP."),'task-documents',tr("workflow.context.documents_open","View task documents")],
      experiments:[tr("workflow.context.experiments","Experiment records"),tr("workflow.context.experiments_note","Record baseline conditions and run observations separately, then select experiments to compare. Common analysis and device search keep separate records."),'experiments',tr("workflow.context.experiments_open","View experiment notes")],
      features:[tr("route.features.title","Feature library"),tr("route.features.description","Find a feature and jump to its settings."),'connections',tr("workflow.context.connections_open","View connection settings")],
      tools:[tr("workflow.context.tools","Server tools"),tr("workflow.context.tools_note","Browse the server’s diagnostics and management tools. View and change permissions vary by feature."),'tools',tr("workflow.context.tools_open","View server tools")]
    };
    const [title,detail,target,action]=descriptions[route];
    const connection=root.EfantasWorkbenchStatus?.connectionSummary({photo,server:state,connection:root.EfantasConnections?.snapshot?.(),origin:root.EfantasHost?.origin});
    const connected=connection?connection.ready===true:photo.connection==='ready'||state.connected===true;
    let observation=connection?connection.label:connected?tr("workflow.context.connected","Server connected. Opening this panel does not start analysis or search."):tr("workflow.context.disconnected","The server connection is unverified. Displayed data is from the last refresh.");
    if(route==='preparation')observation=root.EfantasWorkbench?.preparationSummary(context.preparation).title||tr("workflow.context.setup_unknown","Refresh the preparation items.");
    if(route==='monitor')observation=state.connected?state.task?.status==='running'?tr("workflow.context.monitor_running","Device search is running. Check video reception in the main panel."):tr("workflow.context.monitor_idle","No running search was reported. Check video reception."):tr("workflow.context.monitor_disconnected","Check the search server connection.");
    return '<section class="execution-summary" data-context-summary="'+esc(route)+'"><section class="work-guidance" aria-labelledby="work-guidance-title"><div class="work-pane-heading"><span class="eyebrow">'+esc(tr("workflow.heading.context","About this panel"))+'</span></div><h2 id="work-guidance-title">'+esc(title)+'</h2><p>'+esc(detail)+'</p><a class="button secondary-button" href="#'+target+'">'+esc(action)+'</a></section><section class="work-terminal" aria-labelledby="work-terminal-title"><div class="work-pane-heading"><h2 id="work-terminal-title">'+esc(tr("workflow.heading.observation","Observed status"))+'</h2></div><p class="terminal-current" role="status">'+esc(observation)+'</p><p class="terminal-caption">'+esc(tr("workflow.context.records_note","View analysis block records in Activity and device search records in Search status."))+'</p></section></section>';
  }
  function progress(context,route) {
    // Routes outside the device workflow (the feature library too) report the real analysis connection, not the device search state.
    if(['preparation','connections','settings','monitor','task-documents','experiments','tools','features'].includes(route))return contextProgress(context,route);
    if(Object.hasOwn(workspace.photoViews,route)||['home','roadmap'].includes(route)&&context.photo&&!context.sample)return photoProgress(context.photo,route);
    const state=context.state||{}, task=state.task, desktop=root.EfantasDesktop;
    const flow=desktop?.flow?.snapshot?.()||{};
    const guide=desktop?.flow?.guidance?.(state);
    const sample=context.sample&&desktop?.mode!=='welcome';
    const current=next({...context,...(desktop?.workflow?.()||{}),state});
    const kind=guide?.kind||"review";
    const title=sample?tr("workflow.sample.flow","Explore the sample workflow"):guide?.title||current.title;
    const detail=sample?tr("workflow.sample.flow_note","Explore the screens with sample data. Connect an analysis server before starting real analysis."):guide?.detail||current.detail;
    const logs=[], add=(source,message,at)=>{if(message)logs.push({source,message:String(message).slice(0,1600),at});};
    if(sample)add(tr("workflow.log.guide","Guide"),tr("workflow.log.sample","Sample screen: this is not live analysis."));
    else if(!state.connected)add(tr("workflow.log.connection","Connection"),tr("workflow.log.disconnected","The connection is unverified. The records below were received earlier."));
    for(const h of (flow.history||[]).slice(-12))add(tr("workflow.log.app","App"),h.title,h.at);
    if(flow.phase&&flow.phase!=='idle')add(tr("workflow.log.app","App"),flow.title+(flow.message?' · '+flow.message:''),flow.updated_at);
    for(const log of (flow.logs||[]).slice(-16))add(tr("workflow.log.server","Server"),log.msg,log.at||log.ts);
    const tasks=desktop?.tasks?.snapshot?.();
    if(state.connected&&tasks?.status==='ready'){
      const execution=tasks.value?.execution;
      if(execution&&execution.state!=='idle')add(tr("workflow.log.server_task","Server task"),execution.title+' · '+(execution.phase||execution.state));
    }
    if(task&&!state.connected)add(tr("workflow.log.previous_search","Previous search"),tr("workflow.search.previous","Current run unverified. Last status: {state}",{state:task.status}));
    if(task&&state.connected)add(tr("workflow.log.search","Search"),({running:tr("workflow.search.running","Search running"),deploying:tr("workflow.search.deploying","Preparing search"),stopped:tr("workflow.search.stopped","Search stopped"),ended:tr("workflow.search.ended","Search ended"),error:tr("workflow.search.failed","Search error")}[task.status]||tr("workflow.state.check","Check status"))+(task.stage?' · '+task.stage:''));
    if(!logs.length)add(tr("workflow.log.wait","Waiting"),state.connected?tr("workflow.log.ready","Server connected: waiting for a request."):tr("workflow.log.empty","No processing records received yet."));
    const time=at=>{if(!at)return '';const d=new Date(typeof at==='number'?at*1000:at);return Number.isNaN(d.getTime())?'':[d.getHours(),d.getMinutes(),d.getSeconds()].map(n=>String(n).padStart(2,'0')).join(':');};
    const now=!state.connected?tr("workflow.state.connection","Check the connection"):flow.phase&&flow.phase!=='idle'?(flow.title||tr("workflow.state.checking","Checking status")):(task?.stage||tr("workflow.state.waiting","Waiting for a run request"));
    const request=flow.request||task?.request||task?.payload?.request;
    return '<section class="execution-summary"><section class="work-guidance" aria-labelledby="work-guidance-title"><div class="work-pane-heading"><span class="eyebrow">'+esc(tr("workflow.heading.current","Next action"))+'</span><span class="guide-kind" data-kind="'+esc(kind)+'">'+esc(sample?tr("workflow.sample.badge","Practice"):kindText(kind))+'</span></div><h2 id="work-guidance-title">'+esc(title)+'</h2><p>'+esc(detail)+'</p>'
      +(guide?.notice?'<p class="guide-notice" role="status">'+esc(guide.notice)+'</p>':'')
      +(!sample&&guide?root.EfantasWorkflowGuide.button(guide):'')
      +'<details class="work-options" data-key="work-options" data-preserve-open><summary>'+esc(tr("workflow.options.title","Required and optional actions"))+'</summary><p><strong>'+esc(tr('workflow.kind.required',"Required"))+'</strong> '+esc(tr("workflow.options.required","Check device and video → write request → review interpretation if provided → review setup → approve execution"))+'</p><p><strong>'+esc(tr('workflow.kind.optional',"Optional"))+'</strong> '+esc(tr("workflow.options.optional","Replacing models, switching LLMs, and adjusting parameters are optional. Prepared settings are used unless changed."))+'</p></details></section>'
      +'<section class="work-terminal" aria-labelledby="work-terminal-title"><div class="work-pane-heading"><h2 id="work-terminal-title">'+esc(tr("workflow.records.live","Live processing records"))+'</h2><span>'+esc(sample?tr("workflow.sample.short","Sample"):state.connected?tr("workflow.connection.ready","Connected"):tr("workflow.connection.unknown","Connection unverified"))+'</span></div><p class="terminal-current">'+esc(now)+'</p><p class="terminal-caption">'+esc(tr("workflow.records.caption","Recent processing records: this is not a command prompt"))+'</p><ol class="terminal-lines" tabindex="0" aria-label="'+esc(tr("workflow.records.recent","Recent processing records"))+'">'+logs.slice(-30).reverse().map(l=>'<li><time>'+esc(time(l.at))+'</time><span class="terminal-source">['+esc(l.source)+']</span><span>'+esc(l.message)+'</span></li>').join('')+'</ol>'
      +(request?'<p class="terminal-request">'+(flow.request?tr("workflow.request.local_label","Your request: "):tr("workflow.request.server_label","Server search request: "))+esc(request)+'</p>':'')
      +(flow.request&&task?.request&&flow.request!==task.request?'<p class="terminal-request">'+esc(tr("workflow.request.server_label","Server search request: "))+''+esc(task.request)+'</p>':'')
      +'<p class="terminal-caption">'+esc(tr("workflow.results.server_label","Server search findings: "))+''+(!state.connected&&!sample?tr("workflow.results.wait","Unverified"):Number.isFinite(task?.matches)?tr("workflow.results.matches","{count}",{count:task.matches}):tr("workflow.results.empty","None yet"))+'</p></section></section>';
  }
  function trail(context,route) {
    const order=path(context);
    if(!order.includes(route))return '';
    const active=order.indexOf(route), command=pending(context);
    const label=id=>context.mode==='researcher'?({results:tr("workflow.research.sources","Result sources"),models:tr("workflow.research.models","Model evidence"),configuration:tr("workflow.research.config","Compare settings")}[id]||stageText(id,0)):stageText(id,0);
    return '<section class="workflow-trail" data-key="workflow-trail">'
      +'<p>'+esc(context.sample?tr("workflow.sample.trail","Explore the sample screens to practice the workflow."):stageText(route,1))+'</p>'
      +(command?'<div class="workflow-pending">'+link(next(context))+'<span>'+esc(tr("workflow.trail.pending","Check the pending request result first."))+'</span></div>':'')
      +'<div class="workflow-neighbors">'+(active>0?'<a href="#'+order[active-1]+'">← '+label(order[active-1])+'</a>':'<a href="#home">← '+esc(tr("workflow.trail.home","Home"))+'</a>')
      +(active<order.length-1?'<a href="#'+order[active+1]+'">'+esc(tr("workflow.trail.next","Next: "))+''+label(order[active+1])+' →</a>':'<a href="#home">'+esc(tr("workflow.trail.home_return","Back to home"))+' →</a>')+'</div></section>';
  }
  if(typeof document!=='undefined')document.addEventListener('click',event=>{
    const link=event.target.closest('[data-work-section]');if(!link)return;
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
      root.EfantasDesktop?.photoTasks?.revealSection?.(link.dataset.workSection);
      const panel=document.querySelector('[data-photo-section="'+link.dataset.workSection+'"]');
      if(panel){document.querySelectorAll('[data-work-focus]').forEach(el=>el.removeAttribute('data-work-focus'));panel.dataset.workFocus='true';root.EfantasPaneNavigation?.reveal(panel,{block:'start'});}
    }));
  });
  const api={capabilities,connectionLabel,next,home,path,trail,progress};root.EfantasWorkflow=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
