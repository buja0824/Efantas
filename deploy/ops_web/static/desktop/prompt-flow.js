/* A single prompt and one reviewed plan. Native code owns sequencing and receipts. */
(function(root){
  'use strict';
  const dateLocale=()=>root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(match,name)=>Object.hasOwn(values,name)?String(values[name]):match);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const tr=(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback;
  const previewKeys=new Set(['preview_failed','preview_llm_unreachable','preview_interpretation_failed','preview_sllm_not_ready','preview_bad_request','preview_request_empty','preview_domain_invalid','preview_domain_version_mismatch','preview_llm_profile_invalid'].map(name=>'prompt.native.'+name));
  const hasPreviewMessage=packet=>packet?.phase==='error'&&previewKeys.has(packet.preview_message_key);
  const appMessage=packet=>hasPreviewMessage(packet)
    ?tr(packet.preview_message_key,packet.message||''):packet?.app_message_key?.startsWith('p2.controls.')?uiText(packet.app_message_key,packet.message):packet?.message;
  function previewErrorDetails(packet){
    const error=packet?.phase==='error'&&packet.preview_error;
    if(!error||typeof error!=='object'||Array.isArray(error))return '';
    const status=Number.isInteger(error.http_status)?String(error.http_status):'';
    const code=typeof error.code==='string'?error.code:'';
    const message=typeof error.message==='string'?error.message:'';
    return '<details id="prompt-server-error" data-key="prompt-server-error" data-preserve-open data-preserve-text><summary>'+esc(tr('prompt.preview.server_details',"View the original server error"))+'</summary>'
      +'<dl><dt>HTTP</dt><dd>'+esc(status)+'</dd><dt>'+esc(tr('analysis.error.code',"Error code"))+'</dt><dd>'+esc(code)+'</dd></dl>'
      +(message?'<pre>'+esc(message)+'</pre>':'')+'</details>';
  }
  function create(bridge,platform,origin,redraw){
    const key='prompt-draft:'+origin;
    const stored=platform.preferences.get(key,{});
    const draft={search_options:{...root.EfantasSearchOptions.defaults,...stored.search_options},request:typeof stored.request==='string'?stored.request:'',source:typeof stored.source==='string'?stored.source:'',llm:stored.llm&&typeof stored.llm==='object'?stored.llm:{}};
    let state={phase:'idle',title:"Target to find",app_title_key:"p2.controls.prompt_flow.c201",history:[]},preparedDraft='',disposed=false;
    let sourceState={selection:null,busy:false,message:''},sourceInputs={phase:'idle',rows:[]},inputsRequested=false;
    const sourcePicker=platform.sourcePicker;
    const blockedSource=()=>sourceState.busy||sourceState.selection?.usable===false;
    const save=()=>platform.preferences.set(key,draft);
    let acceptedInterpretation=false,viewStep=null,discover=true,guideNotice='',lastObserved={},focusIntent=null,focusSerial=0;
    const guideNoticeText=()=>typeof guideNotice==='function'?guideNotice():guideNotice;
    const guideUI=root.EfantasWorkflowGuide;
    const composer=root.EfantasGraphComposer?.create(platform,origin,redraw,raw=>bridge?.compose(raw));
    const mode=()=>root.EfantasDesktop?.workspace.snapshot().mode||'general';
    function timeline(observed){
      const stages=[uiText("p2.controls.prompt_flow.c202","Device and video"),uiText("assistant.ui.step_request","Enter a request"),uiText("p2.controls.prompt_flow.c204","LLM interpretation"),uiText("p2.controls.prompt_flow.c205","Configure and review blocks"),uiText("p2.controls.prompt_flow.c206","Prepare and deploy models"),uiText("p2.controls.prompt_flow.c207","Check search state")];
      const current=guidance(observed).step;
      return ("<ol class=\"gc-timeline\" aria-label=\""+esc(uiText("p2.controls.prompt_flow.c208","Request execution flow"))+"\">")+stages.map((t,i)=>'<li class="'+(i===current?'current':i<current?'done':'')+'"'+(i===current?' aria-current="step"':'')+'><button type="button" data-prompt-step="'+i+'" aria-label="'+esc(uiText('p2.controls.prompt_flow.go_to_step','Go to step {step}: {title}',{step:i+1,title:t}))+'\"><span>'+(i+1)+'</span><strong data-current-label="'+esc(' · '+tr('analysis.step.current','Current step'))+'">'+esc(t)+'</strong></button></li>').join('')+'</ol>';

    }
    const locked=()=>!!(state.active||state.loading||state.phase==='planning');
    function blockReason(action){
      return guideUI.blocked({state,enabled:!!bridge,connected:lastObserved.connected,
        sourceBusy:sourceState.busy,sourceInvalid:sourceState.selection?.usable===false,sourceReason:sourceState.selection?.reason,
        requestEmpty:!draft.request.trim(),requestDirty:preparedDraft!==JSON.stringify(draft),
        accepted:acceptedInterpretation,graphDirty:!!composer?.dirty()},action);
    }
    function blockAttrs(reason){
      if(!reason)return '';
      return ' aria-disabled="true" data-blocked-message="'+esc(reason.message)+'" data-blocked-target="'+esc(reason.route)+'"'+(reason.selector?' data-blocked-selector="'+esc(reason.selector)+'"':'')+' data-blocked-action-label="'+esc(reason.label)+'"';
    }
    function showBlocked(reason){
      if(!reason)return;
      guideNotice=()=>appMessage(reason);redraw();
      root.EfantasActionNotice?.show({message:appMessage(reason),key:'prompt:'+reason.id,
        actionLabel:reason.label,onAction:()=>focusGuide(reason.id)});
    }
    function inputChoices(){
      if(!sourcePicker?.loadInline)return '';
      const rows=Array.isArray(sourceInputs.rows)?sourceInputs.rows:[];
      const status=sourceInputs.phase==='loading'?tr('source.loading',"Loading available inputs."):sourceInputs.phase==='error'?tr('source.error',"Could not load inputs. Check the connection and refresh."):sourceInputs.phase==='ready'&&!rows.length?tr('source.empty',"No inputs found. Choose a file or screen capture on the connection page.") : '';
      return '<details class="prompt-inputs input-dropdown" data-key="prompt-inputs" data-preserve-open><summary><span>'+esc(sourceState.selection?.label||tr('source.choices',"Choose an input"))+'</span><span class="input-dropdown-chevron" aria-hidden="true">▼</span></summary><div class="input-dropdown-body"><p>'+esc(tr('source.scope',"Inputs on the connected analysis device. Choosing another camera does not change a running analysis until you run a plan."))+'</p>'
        +'<div class="prompt-input-choices" role="group" aria-label="'+esc(tr('source.choices',"Choose an input"))+'">'+rows.map(r=>'<button type="button" data-prompt-input="'+esc(r.id)+'" aria-pressed="'+(r.selected===true)+'"'+(!r.usable||locked()||sourceState.busy||state.command_pending?' disabled':'')+'><span><strong>'+esc(r.label)+'</strong>'+(r.reason?'<small>'+esc(r.reason)+'</small>':'')+'</span><b>'+esc(r.selected?tr('source.selected',"Selected"):tr('source.use',"Select input"))+'</b></button>').join('')+'</div>'
        +(status?'<p role="status">'+esc(status)+'</p>':'')+'<button class="button secondary-button" type="button" data-prompt-input-refresh'+(sourceState.busy?' disabled':'')+'>'+esc(tr('source.refresh',"Refresh inputs"))+'</button></div></details>';
    }
    function launcher(){
      return ("<section class=\"panel prompt-launcher\" data-key=\"prompt-launcher\"><span class=\"eyebrow\">"+esc(uiText("p2.controls.prompt_flow.c211","Start with one sentence"))+"</span><h2>"+esc(uiText("welcome.title_home","Choose what to find out"))+"</h2>")
        +("<p>"+esc(uiText("p2.controls.prompt_flow.c213","Enter the target you want to find. Review the execution plan prepared by the app, then start the search."))+"</p>")
        +(!root.EfantasLLMSetup?.snapshot().routing?.chat?.configured?("<div class=\"prompt-llm-nudge\"><span>"+esc(uiText("p2.controls.prompt_flow.c214","Connect an LLM to get model recommendations for your request."))+"</span><button type=\"button\" class=\"button secondary-button\" data-llm-setup=\"open\">"+esc(uiText("assistant_path.connect","Connect an LLM"))+"</button></div>"):'')+("<form id=\"prompt-form\"><label class=\"sr-only\" for=\"prompt-request\">"+esc(uiText("device_search_restart.target_and_conditions","Target and conditions"))+"</label><textarea id=\"prompt-request\" rows=\"2\" maxlength=\"6000\" placeholder=\""+esc(uiText("p2.controls.model_discovery.c024","Example: Find a red car"))+"\"")+(locked()?' disabled':'')+'>'+esc(draft.request)+'</textarea>'
        +(sourcePicker?("<div class=\"prompt-video\"><span data-help-label>"+esc(uiText("p2.controls.prompt_flow.c217","Video to use"))+"</span><strong>")+esc(sourceState.selection?.label|| (draft.source?uiText("p2.controls.prompt_flow.c218","Previously specified video"):uiText("p2.controls.prompt_flow.c219","Video configured on the server")))+'</strong><button class="button secondary-button" type="button" data-prompt-action="source"'+(locked()||sourceState.busy||state.command_pending?' disabled':'')+(">"+esc(uiText("p2.controls.prompt_flow.c220","Choose camera, video, or screen"))+"</button><small role=\"status\">")+esc(sourceState.message||(blockedSource()?(sourceState.selection?.reason||uiText("p2.controls.prompt_flow.c221","Checking the video list.")):uiText("p2.controls.prompt_flow.c222","The selected video is saved for next time.")))+'</small>'+(sourceState.upload?.busy?("<button type=\"button\" class=\"button secondary-button\" data-prompt-action=\"cancel-upload\">"+esc(uiText("connection_view.cancel_upload","Cancel video transfer"))+"</button>"):'')+(sourceState.upload?.busy&&sourceState.upload.state==='unknown'?("<button type=\"button\" class=\"button secondary-button\" data-prompt-action=\"stop-upload-tracking\">"+esc(uiText("p2.controls.prompt_flow.c224","Stop tracking transfer status"))+"</button>"):'')+inputChoices()+'</div>':("<details class=\"prompt-source\" data-key=\"prompt-source-options\" data-preserve-open><summary>"+esc(uiText("source_picker.manual_option","Enter a video address"))+"</summary><label for=\"prompt-source\">"+esc(uiText("device_search_restart.video_source","Video source"))+"</label><input id=\"prompt-source\" value=\"")+esc(draft.source)+("\" maxlength=\"4096\" placeholder=\""+esc(uiText("p2.controls.prompt_flow.c227","Leave empty to use the current server video"))+"\"")+(locked()?' disabled':'')+'></details>')
        +(state.plan?.llm_profiles&&Object.keys(state.plan.llm||{}).length?("<details data-key=\"prompt-llm-options\" data-preserve-open><summary>"+esc(uiText("p2.controls.prompt_flow.c228","Optional: change the request interpretation or report LLM"))+"</summary><p>"+esc(uiText("p2.controls.prompt_flow.c229","These LLM settings are registered on the server. Changing them reinterprets the request."))+"</p>")+[['query_compile',uiText("assistant_path.step.interpret.title","Interpret request")],['report',uiText("p2.controls.prompt_flow.c231","Result report")]].map(([k,label])=>'<label>'+label+' <select data-prompt-llm="'+k+'"'+(locked()?' disabled':'')+("><option value=\"\">"+esc(uiText("p2.controls.sample_controls.c106","Server default"))+"</option>")+Object.entries(state.plan.llm_profiles).map(([id,p])=>'<option value="'+esc(id)+'"'+(draft.llm[k]===id?' selected':'')+(p.available===false?' disabled':'')+'>'+esc(id+' · '+(p.model||''))+'</option>').join('')+'</select></label>').join('')+'</details>':'')
        +(platform.modelDiscovery?'<label class="prompt-discover-toggle"><input type="checkbox" id="prompt-discover"'+(discover?' checked':'')+(locked()?' disabled':'')+("><span>"+esc(uiText("p2.controls.prompt_flow.c232","Find model candidates with LLM and Hugging Face"))+"</span></label><small>"+esc(uiText("p2.controls.prompt_flow.c233","Your request and model candidate names are sent to the connected chat LLM and may incur API charges. Turn this off to use only server-registered models."))+"</small>"):'')
        +'<div class="prompt-actions"><button class="button primary" type="submit"'+blockAttrs(blockReason('prepare'))+(">"+esc(uiText("p2.controls.prompt_flow.c234","Create execution plan →"))+"</button><a href=\"#progress\" class=\"quiet-link\">"+esc(uiText("p2.controls.prompt_flow.c235","View progress"))+"</a></div></form>")+(platform.modelDiscovery?("<button class=\"button secondary-button\" type=\"button\" data-discovery=\"browse\">"+esc(uiText("p2.controls.prompt_flow.c236","Find models on this PC"))+"</button>"):'')
        +(!bridge?("<p class=\"field-help\">"+esc(uiText("p2.controls.prompt_flow.c237","Connect a device and select “Start analysis” to continue."))+"</p><button class=\"button secondary-button\" type=\"button\" data-prompt-action=\"connect\">"+esc(uiText("analysis.guard.connect_action","Connect a device"))+"</button>"):("<small>"+esc(uiText("p2.controls.prompt_flow.c239","Existing models and settings are used first. The app shows what will run when preparation is complete."))+"</small>"))+'</section>';
    }
    function render(observed, tasks){
      lastObserved=observed||{};
      let view=state;
      const execution=tasks?.status==='ready'&&observed.connected?tasks.value?.execution:null;
      const jobs=tasks?.status==='ready'&&observed.connected?(tasks.value?.jobs||[]).filter(t=>t.state==='running'||t.humanWait):[];
      if(state.phase==='idle'){
        const task=observed.task;
        view=!observed.connected?{...state,app_title_key:null,app_message_key:null,title:"Waiting for server connection",app_title_key:"p2.controls.prompt_flow.c240",message:"The current execution state appears after connection.",app_message_key:"p2.controls.prompt_flow.c241"}:task?{...state,app_title_key:null,app_message_key:null,title:task.recovering?uiText("p2.controls.prompt_flow.c242","Recovering automatically"):({running:uiText("p2.controls.prompt_flow.c243","Searching"),deploying:uiText("workflow.search.deploying","Preparing search"),stopped:uiText("workflow.search.stopped","Search stopped"),ended:uiText("workbench.state.device.ended","Search ended"),error:uiText("workflow.search.failed","Search error")})[task.status]||uiText("p2.controls.prompt_flow.c248","Checking current state"),message:task.stage,request:task.request}:state;
        if(execution?.state==='running')view={...state,app_title_key:null,app_message_key:null,title:execution.runs==='deploy'?uiText("p2.controls.prompt_flow.c249","Preparing and deploying models"):uiText("native.local_llm.server_busy_title","Server is busy"),message:execution.phase||execution.title};
      }
      const plan=state.plan,question=state.question;
      const active=locked()||['running','observing'].includes(state.phase)||(state.phase==='idle'&&observed.task?.status==='running');
      const startBlock=blockReason('start');
      return ("<div class=\"page-heading\"><div><span class=\"eyebrow\">"+esc(uiText("p2.controls.prompt_flow.c251","Progress"))+"</span><h1>"+esc(uiText("p2.controls.prompt_flow.c252","Progress"))+"</h1><p>"+esc(uiText("p2.controls.prompt_flow.c253","See what the app is doing now."))+"</p></div></div>")
        +guideUI.panel(guidance(observed),guideNoticeText())+'<div class="prompt-view" data-key="prompt-view" data-view-step="'+(viewStep??'all')+'"><section class="prompt-now panel '+(active?'is-working':'')+'" aria-labelledby="prompt-now-title" tabindex="-1" data-key="prompt-now"><div class="prompt-activity" aria-hidden="true">'+(active?'↻':'•')+("</div><div><span class=\"eyebrow\">"+esc(uiText("p2.controls.prompt_flow.c254","Current activity"))+"</span><h2 id=\"prompt-now-title\" role=\"status\">")+esc(view.app_title_key?uiText(view.app_title_key,view.title):view.title)+'</h2><p'+(view.phase==='error'&&view.preview_error&&!hasPreviewMessage(view)?' data-preserve-text':'')+'>'+esc(appMessage(view))+'</p>'+previewErrorDetails(view)+(view.request?'<blockquote>'+esc(view.request)+'</blockquote>':'')+'</div></section>'
        +(state.sllm_error?("<section class=\"panel sllm-progress\" data-key=\"sllm-error\"><h2>"+esc(uiText("p2.controls.prompt_flow.c255","Prepare the sLLM for request interpretation"))+"</h2><p>")+esc(state.sllm_error.action)+("</p><div class=\"sllm-actions\"><a class=\"button secondary-button\" href=\"#settings\">"+esc(uiText("p2.controls.prompt_flow.c256","sLLM preparation settings"))+"</a>")+(state.sllm_retry?'<button type="button" class="button primary" data-prompt-action="sllm-retry" '+(locked()?'disabled':'')+(">"+esc(uiText("p2.controls.prompt_flow.c257","Prepare this request again"))+"</button>"):'')+'</div></section>':'')
        +(root.EfantasSllmPreparation?.progress()||'')
        +(state.phase==='question'&&question?'<section class="panel prompt-choices" tabindex="-1" data-key="prompt-choices"><h2>'+esc(question.question)+'</h2>'+(question.source_required?("<p>"+esc(uiText("p2.controls.prompt_flow.c258","Choose a video below, then create the plan again."))+"</p>"):'<div class="prompt-choice-grid">'+question.options.map((o,i)=>'<button type="button" data-prompt-choice="'+i+'"><strong>'+esc(o.label)+'</strong><small>'+esc(o.context)+'</small></button>').join('')+'</div>')+("<p class=\"settings-note\">"+esc(uiText("p2.controls.prompt_flow.c259","If your target is not listed, try model discovery below. Running a new target also requires a target definition."))+"</p><a href=\"#domains\" class=\"quiet-link\">"+esc(uiText("p2.controls.prompt_flow.c260","Browse registered target definitions →"))+"</a></section>"):'')
        +(state.phase==='review'?("<div class=\"prompt-actions\"><button class=\"button secondary-button\" data-prompt-action=\"canvas\">"+esc(uiText("p2.controls.prompt_flow.c261","Edit model blocks ↓"))+"</button><button class=\"button secondary-button\" data-prompt-action=\"interpretation\">"+esc(uiText("p2.controls.prompt_flow.c262","Review request interpretation ↓"))+"</button></div>"):'')+timeline(observed)
        +(!locked()&&!state.command_pending?("<nav class=\"prompt-backnav\" aria-label=\""+esc(uiText("p2.controls.prompt_flow.c263","Navigate steps"))+"\"><button type=\"button\" class=\"button secondary-button\" data-prompt-step=\"")+(viewStep===1?0:viewStep===2?1:state.plan?.preview?2:1)+("\">"+esc(uiText("p2.controls.prompt_flow.c264","← Previous step"))+"</button>")+(viewStep===1&&state.plan?'<button type="button" class="button secondary-button" data-prompt-action="resume-review">'+(preparedDraft===JSON.stringify(draft)?uiText("p2.controls.prompt_flow.c265","Review the entered details →"):uiText("p2.controls.prompt_flow.c266","Rebuild plan with the changes →"))+'</button>':viewStep===2?("<button type=\"button\" class=\"button primary\" data-prompt-step=\"3\">"+esc(uiText("p2.controls.prompt_flow.c267","Review block configuration →"))+"</button>"):'')+("<small>"+esc(uiText("p2.controls.prompt_flow.c268","Going back preserves your input and block drafts. It does not undo completed operations."))+"</small></nav>"):'')
        +(plan?.preview?("<section class=\"panel prompt-interpretation\" data-key=\"prompt-interpretation\" tabindex=\"-1\"><span class=\"process-label\">"+esc(uiText("p2.controls.prompt_flow.c269","Required · Review request interpretation"))+"</span><h2>"+esc(uiText("analysis.interpretation.llm_badge","LLM interpretation"))+"</h2><p>")+esc(root.EfantasSearchInsights.humanSummary(plan.preview.interpretation.summary||plan.preview.interpretation.description))+("</p><p>"+esc(uiText("p2.controls.prompt_flow.c271","Request interpretation settings: ")))+esc(plan.llm.query_compile||uiText("p2.controls.prompt_flow.c272","Simulated sample interpretation"))+uiText("p2.controls.prompt_flow.c273"," / Report settings: ")+esc(plan.llm.report||uiText("p2.controls.prompt_flow.c274","Sample report"))+("</p><p>"+esc(uiText("p2.controls.prompt_flow.c275","Model used for interpretation: ")))+esc(JSON.stringify(plan.preview.llm_used||uiText("setup.model.no_info","No information")))+'</p>'+[...(plan.preview.blockers||[]).map(q=>q.why),...(plan.preview.questions||[]).map(q=>q.ask)].map(t=>'<p class="field-help">'+esc(t)+'</p>').join('')+''+root.EfantasSearchInsights.conditionGroups(plan.preview.interpretation.groups)+("<small>"+esc(uiText("p2.controls.prompt_flow.c276","The server interpretation uses the current configuration. The server also checks actual support for the changed configuration during execution."))+"</small>")+root.EfantasSearchInsights.coverageWarnings(plan.preview.interpretation.coverage_warnings)+(state.phase==='review'?'<label class="gc-accept"><input type="checkbox" id="prompt-accept-interpretation"'+(acceptedInterpretation?' checked':'')+("><span>"+esc(uiText("p2.controls.prompt_flow.c277","I have reviewed the search conditions and supported scope"))+"</span></label>"):'')+root.EfantasSearchOptions.render(draft.search_options,locked())+'</section>':'')
        +(state.graph_validation?("<section class=\"panel prompt-validation\"><h2>"+esc(uiText("p2.controls.prompt_flow.c278","Check model combination"))+"</h2><p role=\"status\">")+esc(state.graph_validation.message||(state.graph_validation.ok?uiText("p2.controls.prompt_flow.c279","The model configuration has been checked. Deployment support and search conditions are checked again during execution."):uiText("p2.controls.prompt_flow.c280","Review the configuration check result.")))+'</p>'+[...(state.graph_validation.result?.problems||[]),...(state.graph_validation.result?.warnings||[])].map(p=>'<p>'+esc((p.slot||uiText("p2.controls.prompt_flow.c281","Configuration"))+': '+p.why)+'</p>').join('')+'</section>':'')
        +(composer?.render(state,mode())||'')
        +(plan?("<section class=\"panel prompt-plan\" data-key=\"prompt-plan\" tabindex=\"-1\"><span class=\"process-label\">"+esc(uiText("p2.controls.prompt_flow.c282","Required · Final review before execution"))+"</span><div class=\"section-heading\"><h2>"+esc(uiText("p2.controls.prompt_flow.c283","Execution plan for this request"))+"</h2><span class=\"badge\">")+esc(plan.selection.context)+' · '+esc(plan.selection.label)+("</span></div><dl class=\"operation-facts\"><dt>"+esc(uiText("device_search_restart.video_source","Video source"))+"</dt><dd>")+esc(plan.source)+("</dd><dt>"+esc(uiText("p2.controls.prompt_flow.c284","Existing search"))+"</dt><dd>")+(plan.replace_running?uiText("p2.controls.prompt_flow.c285","Replace with new request"):uiText("p2.controls.prompt_flow.c286","Start new search"))+'</dd></dl><div class="prompt-models">'+plan.models.map(m=>'<div><strong>'+esc(m.role)+'</strong><span class="badge">'+({keep:uiText("p2.controls.prompt_flow.c287","Reuse current model"),deploy:uiText("p2.controls.prompt_flow.c206","Prepare and deploy models"),configure:uiText("p2.controls.prompt_flow.c288","Change applied settings")})[m.mode]+'</span><p>'+esc(m.card)+'</p>'+(root.EfantasModelDiscovery?.mark(m.card)||'')+'<small>'+esc(m.reason)+'</small>'+(m.limits?.length?'<p>'+esc(m.limits.join(' · '))+'</p>':'')+'</div>').join('')+'</div>'
          +'<ol class="prompt-steps">'+plan.steps.map((s,i)=>'<li class="'+(['running','observing'].includes(state.phase)||Number.isInteger(state.step)&&i<state.step?'done':state.active&&i===state.step?'current':'')+'"><span>'+(i+1)+'</span>'+esc(s.title)+'</li>').join('')+'</ol>'
          +(state.phase==='review'?'<p class="prompt-impact">'+(plan.steps.some(s=>s.action==='deploy')?uiText("p2.controls.prompt_flow.c289","Required models are downloaded, converted, and sent to the device. "):'')+(esc(uiText("p2.controls.prompt_flow.c290","Any running search stops and restarts with the new conditions. If preparation fails, the previous search may remain stopped."))+"</p><button class=\"button primary\" type=\"button\" id=\"prompt-run\" data-prompt-action=\"run\"")+blockAttrs(startBlock)+(">"+esc(uiText("p2.controls.prompt_flow.c291","Start search with this plan"))+"</button>")+(startBlock?'<p class="field-help">'+esc(startBlock.message)+'</p>':''):'')+'</section>':'')
        +(state.active||state.loading||state.phase==='review'||state.phase==='planning'?("<div class=\"prompt-actions\"><button class=\"button secondary-button\" type=\"button\" data-prompt-action=\"cancel\">"+esc(uiText("lifecycle.cancel_next","Cancel next step"))+"</button><small>"+esc(uiText("p2.controls.prompt_flow.c293","Tasks already sent to the server may continue."))+"</small></div>"):'')
        +("<div class=\"prompt-actions\"><button class=\"button secondary-button\" type=\"button\" data-prompt-action=\"refresh\">"+esc(uiText("analysis.legacy.refresh","Refresh status"))+"</button><a class=\"button secondary-button\" href=\"#monitor\">"+esc(uiText("workflow.stage.monitor.title","Live monitoring"))+"</a><a class=\"button secondary-button\" href=\"#results\">"+esc(uiText("workflow.stage.results.title","Findings"))+"</a><a class=\"quiet-link\" href=\"#search\">"+esc(uiText("p2.controls.prompt_flow.c297","Search status and stop"))+"</a></div>")
        +(jobs.length?("<section class=\"panel prompt-plan\"><h2>"+esc(uiText("p2.controls.prompt_flow.c298","Tasks running on the server"))+"</h2>")+jobs.map(job=>'<p>'+esc(job.title)+' · '+esc(job.humanWait?uiText("device_tasks.waiting_for_confirmation","Waiting for confirmation"):job.phase||uiText("workbench.in_progress","In progress"))+'</p>').join('')+("<a href=\"#tasks\" class=\"quiet-link\">"+esc(uiText("p2.controls.prompt_flow.c301","View details in task status →"))+"</a></section>"):'')
        +(view.updated_at?("<p class=\"settings-note\">"+esc(uiText("p2.controls.prompt_flow.c302","Last status check ")))+new Date(view.updated_at*1000).toLocaleTimeString(dateLocale())+(esc(uiText("p2.controls.prompt_flow.c303"," · Status received from the server."))+"</p>"):'')
        +((state.logs||[]).length?("<details class=\"prompt-history\" data-key=\"prompt-logs\" data-preserve-open><summary>"+esc(uiText("p2.controls.prompt_flow.c304","Server logs for this stage"))+"</summary><ul>")+state.logs.slice(-8).map(v=>'<li>'+esc(v.msg)+'</li>').join('')+'</ul></details>':'')
        +((state.history||[]).length?("<details class=\"prompt-history\" data-key=\"prompt-history\" data-preserve-open><summary>"+esc(uiText("p2.controls.prompt_flow.c305","Previous steps"))+"</summary><ol>")+state.history.map(v=>'<li><time>'+new Date(v.at*1000).toLocaleTimeString(dateLocale())+'</time> '+esc(v.title)+'</li>').join('')+'</ol></details>':'')
        +(root.EfantasModelDiscovery?.render(draft.request)||'')
        +(root.EfantasCompatibility?.models()||'')
        +(!plan?.preview?root.EfantasSearchOptions.render(draft.search_options,locked()):'')+(!locked()?launcher():("<p class=\"settings-note\">"+esc(uiText("p2.controls.prompt_flow.c306","Minimizing the app lets work continue. Closing it stops subsequent steps, but tasks already sent to the server may continue."))+"</p>"))+'</div>';
    }
    function prepare(selection){
      const blocked=blockReason('prepare');if(blocked){showBlocked(blocked);return false;}
      preparedDraft=JSON.stringify(draft);acceptedInterpretation=false;guideNotice='';
      bridge.prepare(JSON.stringify({...draft,discover,...(selection?{selection}:{})}));
      root.location.hash='progress';
      return true;
    }
    const main=document.querySelector('#main');
    const submit=e=>{if(e.target.id!=='prompt-form')return;e.preventDefault();prepare(state.question?.source_required?state.question.selection:undefined);};
    const input=e=>{
      const field=e.target.id==='prompt-request'?'request':e.target.id==='prompt-source'?'source':null;
      if(!field)return;guideNotice='';draft[field]=e.target.value;save();
      acceptedInterpretation=false;
      if(state.phase==='review'&&!e.isComposing)redraw();   // not while an IME composes — compositionend redraws
    };
    function guidance(observed=lastObserved){
      lastObserved=observed||{};
      return {...guideUI.assess({state:{...state,message:appMessage(state)},connected:!!lastObserved.connected,enabled:!!bridge,task:lastObserved.task,
        sourceBusy:sourceState.busy,sourceInvalid:sourceState.selection?.usable===false,
        sourceReason:sourceState.selection?.reason,accepted:acceptedInterpretation,
        requestDirty:preparedDraft!==JSON.stringify(draft),graphDirty:!!composer?.dirty()}),notice:guideNoticeText()};
    }
    const focusTargets={request:'#prompt-request',question:'.prompt-choices',interpretation:'.prompt-interpretation',blocks:'.graph-composer',start:'.prompt-plan',working:'.prompt-now',error:'.prompt-now'};
    function afterRender(){
      if(sourcePicker?.loadInline&&lastObserved.connected&&!inputsRequested&&main.querySelector('.prompt-inputs')){inputsRequested=true;root.queueMicrotask(()=>{if(!disposed)sourcePicker.loadInline();});}
      const g=guidance();
      main.querySelectorAll('[data-current-action]').forEach(el=>el.removeAttribute('data-current-action'));
      const el=(focusTargets[g.id]?main.querySelector(focusTargets[g.id]):null);
      if(el)el.setAttribute('data-current-action','true');
      const current=main.querySelector('.gc-timeline li:nth-child('+(g.step+1)+')');
      main.querySelectorAll('.gc-timeline [data-needs-action]').forEach(el=>el.removeAttribute('data-needs-action'));
      if(current&&['required','check'].includes(g.kind))current.setAttribute('data-needs-action','true');
    }
    function focusGuide(id){
      const g=guidance(),targetId=id||g.id;
      if(targetId==='llm'){platform.assistantApi?.openSettings();return;}
      if(['connection','source'].includes(targetId)){root.location.hash='connections';return;}
      if(['tasks','monitor'].includes(targetId)){root.location.hash=targetId;return;}
      if(!focusTargets[targetId])return;
      viewStep=targetId==='request'?1:targetId==='interpretation'?2:['blocks','start'].includes(targetId)?3:null;
      root.location.hash='progress';redraw();
      const intent={serial:++focusSerial,target:targetId,attempts:0,stable:0};focusIntent=intent;
      const focus=()=>{
        if(disposed||focusIntent!==intent||root.location.hash!=='#progress')return;
        const el=main.querySelector(focusTargets[targetId]);
        const visible=el&&!el.disabled&&(!el.getClientRects||el.getClientRects().length>0);
        if(visible){
          root.EfantasPaneNavigation?.reveal(el,{block:'center'});
          if(!el.matches('input,textarea,button'))el.setAttribute('tabindex','-1');
          const remainedFocused=document.activeElement===el;
          el.focus({preventScroll:true});intent.stable=document.activeElement===el?(remainedFocused?intent.stable+1:1):0;
        }else intent.stable=0;
        if(intent.stable>=2||++intent.attempts>=6){if(focusIntent===intent)focusIntent=null;return;}
        root.requestAnimationFrame(focus);
      };
      // The hash route and Dockview both move #main. Focus only after their
      // layout turns, then verify it survives a subsequent frame.
      root.requestAnimationFrame(()=>root.requestAnimationFrame(focus));
    }
    function goStep(step){
      if(!Number.isInteger(step)||step<0||step>5)return;
      if(step===5&&(['running','observing'].includes(state.phase)||lastObserved.task?.status==='running')){root.location.hash='monitor';return;}
      if(locked()||state.command_pending){showBlocked(blockReason('start'));return;}
      if(step===0){root.location.hash='connections';return;}
      if(step>1&&!state.plan){showBlocked({id:'request',message:"Finish the previous request input and execution planning steps. Once the plan is ready, you can review the interpretation and model blocks.",app_message_key:"p2.controls.prompt_flow.c307",label:uiText("workflow.guide.target.request","Enter a request")});return;}
      if(step>=4){showBlocked(blockReason('start')||{id:'start',message:"Finish the previous pre-run review step. Review the operations and select “Start search with this plan” to prepare models and run the search in order.",app_message_key:"p2.controls.prompt_flow.c309",label:uiText("workflow.guide.target.start","Review and start")});return;}
      if(step===2&&!state.plan?.preview){guideNotice=()=>uiText("p2.controls.prompt_flow.c311","This plan has no separate LLM interpretation review. Review the model blocks and execution details.");redraw();focusGuide('blocks');return;}
      guideNotice=step===3&&state.plan?.preview&&!acceptedInterpretation?()=>uiText("p2.controls.prompt_flow.c312","You can preview the blocks. To start the search, first review the conditions interpreted by the LLM."):'';viewStep=step;redraw();focusGuide(step===1?'request':step===2?'interpretation':'blocks');
    }
    const click=e=>{
      const inputChoice=e.target.closest('[data-prompt-input]');
      if(inputChoice){if(!locked()&&!sourceState.busy&&!state.command_pending&&sourceInputs.rows.some(r=>String(r.id)===inputChoice.dataset.promptInput&&r.usable)){const list=inputChoice.closest('.prompt-inputs');if(list){list.open=false;list.querySelector('summary')?.focus({preventScroll:true});}sourcePicker?.selectInline(inputChoice.dataset.promptInput);}return;}
      if(e.target.closest('[data-prompt-input-refresh]')){sourcePicker?.loadInline();return;}
      const step=e.target.closest('[data-prompt-step]'); if(step){goStep(Number(step.dataset.promptStep));return;}

      const choice=e.target.closest('[data-prompt-choice]');
      if(choice&&state.phase==='question')prepare(state.question.options[Number(choice.dataset.promptChoice)]);
      const action=e.target.closest('[data-prompt-action]')?.dataset.promptAction;
      if(action==='sllm-retry')prepare();
      if(action==='resume-review'){if(preparedDraft===JSON.stringify(draft))goStep(state.plan?.preview?2:3);else prepare();}
      if(action==='run'){const blocked=blockReason('start');if(blocked)showBlocked(blocked);else bridge.start();}
      if(action==='canvas')goStep(3);
      if(action==='interpretation')goStep(2);
      if(action==='cancel')bridge?.cancel();
      if(action==='refresh'){bridge?.refresh();root.EfantasDesktop?.provider.refresh();}
      if(action==='connect')platform.settingsApi?.openWorkspace();
      if(action==='source'&&!locked())root.location.hash='connections';
    };
    const receive=raw=>{if(disposed)return;const next=JSON.parse(raw),previous=state.plan?.preview,preview=next.plan?.preview;
      if(previous?.preview_token&&previous.preview_token===preview?.preview_token){
        const before=previous.interpretation?.coverage_warnings,after=preview.interpretation?.coverage_warnings;
        const warnings=[...(Array.isArray(before)?before:[]),...(Array.isArray(after)?after:[])];
        preview.interpretation={...preview.interpretation,coverage_warnings:[...new Map(warnings.map(w=>[JSON.stringify(w),w])).values()]};
      }
      if(previous?.preview_token!==preview?.preview_token||JSON.stringify(previous?.interpretation?.coverage_warnings||[])!==JSON.stringify(preview?.interpretation?.coverage_warnings||[]))acceptedInterpretation=false;
      if(next.phase!==state.phase){viewStep=null;guideNotice='';}state=next;composer?.receive(state);redraw();};
    const change=e=>{if(e.target.dataset.searchOption){const k=e.target.dataset.searchOption;draft.search_options[k]=k==='calibrate'?e.target.value:e.target.value===''?null:Number(e.target.value);acceptedInterpretation=false;save();redraw();}if(e.target.id==='prompt-discover')discover=e.target.checked;if(e.target.matches('[data-prompt-llm]')){draft.llm[e.target.dataset.promptLlm]=e.target.value;save();redraw();}if(e.target.id==='prompt-accept-interpretation'){acceptedInterpretation=e.target.checked;guideNotice='';redraw();}};main.addEventListener('change',change);
    main.addEventListener('submit',submit);main.addEventListener('input',input);main.addEventListener('compositionend',input);main.addEventListener('click',click);
    bridge?.stateChanged.connect(receive);
    function cancelUpload(e){if(e.target.closest('[data-prompt-action=cancel-upload]'))sourcePicker?.cancelUpload();if(e.target.closest('[data-prompt-action=stop-upload-tracking]'))sourcePicker?.stopUploadTracking();}
    main.addEventListener('click',cancelUpload);
    const receiveSource=raw=>{if(disposed)return;const previous=JSON.stringify(sourceState.selection);sourceState=JSON.parse(raw);if(sourceState.selection&&previous!==JSON.stringify(sourceState.selection)){draft.source=sourceState.selection.usable?sourceState.selection.source:'';save();preparedDraft='';}redraw();};
    sourcePicker?.stateChanged.connect(receiveSource);
    const receiveInputs=raw=>{if(disposed)return;sourceInputs=JSON.parse(raw);redraw();};
    sourcePicker?.inlineChanged?.connect(receiveInputs);
    const guideClick=e=>{const button=e.target.closest('[data-guide-go]');if(button){e.preventDefault();focusGuide();}};
    document.addEventListener('click',guideClick);
    const cancelGuideFocus=()=>{focusIntent=null;focusSerial++;};
    document.addEventListener('pointerdown',cancelGuideFocus,true);document.addEventListener('keydown',cancelGuideFocus,true);
    return {launcher,render,composer,guidance,afterRender,openSection(name){if(name==='request')goStep(1);else if(name==='interpretation')goStep(2);else if(name==='start'){if(!state.plan)goStep(3);else focusGuide('start');}else if(name==='working')focusGuide('working');},snapshot:()=>JSON.parse(JSON.stringify(state)),connect:()=>{bridge?.refresh();sourcePicker?.refresh();},
      prepareRequest(request){if(!this.setRequest(request))return false;return prepare();},
      setRequest(request){if(locked()||state.command_pending||typeof request!=='string'||!request.trim()||request.length>6000)return false;draft.request=request;save();redraw();return true;},
      destroy(){disposed=true;focusIntent=null;document.removeEventListener('pointerdown',cancelGuideFocus,true);document.removeEventListener('keydown',cancelGuideFocus,true);document.removeEventListener('click',guideClick);main.removeEventListener('click',cancelUpload);composer?.destroy();main.removeEventListener('change',change);bridge?.stateChanged.disconnect(receive);sourcePicker?.stateChanged.disconnect(receiveSource);sourcePicker?.inlineChanged?.disconnect(receiveInputs);main.removeEventListener('submit',submit);main.removeEventListener('input',input);main.removeEventListener('click',click);}};
  }
  root.EfantasPromptFlow={create};
})(globalThis);
