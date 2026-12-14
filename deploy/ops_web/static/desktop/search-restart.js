/* One native search command journal, explicit review, and receipt-only recovery. */
(function(root) {
  'use strict';
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_search_restart.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const appText=(key,fallback)=>root.EfantasLocale?.t?.(key,{},fallback)??fallback;
  const previewKeys=new Set(['preview_failed','preview_llm_unreachable','preview_interpretation_failed','preview_sllm_not_ready','preview_bad_request','preview_request_empty','preview_domain_invalid','preview_domain_version_mismatch','preview_llm_profile_invalid'].map(name=>'prompt.native.'+name));
  const originalPreviewMessage=item=>item?.outcome==='rejected'&&item.preview_error&&!previewKeys.has(item.app_message_key);
  const appMessage=item=>item?.app_message_key&&!originalPreviewMessage(item) ? appText(item.app_message_key,item.message||'') : item.message;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function previewErrorDetails(packet,prefix){
    const error=packet?.outcome==='rejected'&&packet.preview_error;
    if(!error||typeof error!=='object'||Array.isArray(error))return '';
    const status=Number.isInteger(error.http_status)?String(error.http_status):'';
    const code=typeof error.code==='string'?error.code:'';
    const message=typeof error.message==='string'?error.message:'';
    return '<details id="'+prefix+'-server-error" data-key="'+prefix+'-server-error" data-preserve-open data-preserve-text><summary>'+esc(appText('prompt.preview.server_details',"View the original server error"))+'</summary>'
      +'<dl><dt>HTTP</dt><dd>'+esc(status)+'</dd><dt>'+esc(appText('analysis.error.code',"Error code"))+'</dt><dd>'+esc(code)+'</dd></dl>'
      +(message?'<pre>'+esc(message)+'</pre>':'')+'</details>';
  }
  function pin(config, state, fresh=false) {
    const value=config.value, task=state.task;
    if (!state.connected || config.status!=='ready' || config.deviceStatus!=='ready'
        || !value?.device.query.usable || !value.requested.revision
        || (task && !['running','stopped','error','ended'].includes(task.status)) || (!fresh && !task)) return null;
    return {action:fresh?'start_search':'restart_search',expected_revision:value.requested.revision};
  }
  function create(bridge, configuration, snapshot, redraw, options={}) {
    const fresh=!!options.domains, prefix=fresh?'new-search':'restart', action=fresh?'start_search':'restart_search';
    const prefKey='search-draft:'+options.origin;
    const saved=options.preferences?.get(prefKey,null);
    let draft={request:typeof saved?.request==='string'?saved.request:'',source:typeof saved?.source==='string'?saved.source:''};
    let state={outcome:'idle'}, wanted=false, confirmation=null, disposed=false, reviewGeneration=null;
    const dialog=document.createElement('dialog');dialog.id=fresh?'new-search-dialog':'search-restart-dialog';
    dialog.setAttribute('aria-labelledby',prefix+'-title');document.body.append(dialog);
    const input=()=>{
      const base=pin(configuration(),snapshot(),fresh);
      if(!base)return null;
      if(!fresh)return base;
      const choice=options.domains.choice(snapshot().connected);
      return choice.ready&&choice.params&&draft.request.trim()&&draft.source.trim()?{...base,...choice.params,request:draft.request.trim(),source:draft.source.trim()}:null;
    };
    const enabled=()=>!!(bridge&&(fresh?bridge.allowSearch:bridge.allowRestart));
    const usable=()=>!!(enabled()&&input()&&!state.busy&&!state.unresolved);
    const labels=()=> ({accepted:tr("preparing_search", "Preparing search"),started:tr("server_startup_command_completed", "Server startup command completed"),observed:tr("previous_request_execution_observed", "Previous request execution observed"),execution_error:tr("search_preparation_or_execution_failed", "Search preparation or execution failed"),unknown:tr("outcome_unconfirmed", "Outcome unconfirmed"),rejected:tr("request_rejected_review_again", "Request rejected; review again"),checking:tr("checking_conditions", "Checking conditions"),sending:tr("sending_search_request", "Sending search request"),review:tr("review_search_conditions", "Review search conditions")});
    const button=(name,label,disabled=false)=>'<button type="button" class="button secondary-button" data-action="'+prefix+'-'+name+'"'+(disabled?' disabled':'')+'>'+label+'</button>';
    function panel() {
      const own=state.action===action;
      return '<section class="panel '+(fresh?'new-search':'search-restart')+'" data-key="'+prefix+'"><div class="section-heading"><h2>'+(fresh?tr("start_a_new_search", "Start a new search"):tr("restart_the_previous_search", "Restart the previous search"))+'</h2></div><div class="operation-content">'
        +(fresh?("<p>" + esc(tr("select_a_domain_request_and_video_source_any_running", "Select a domain, request and video source. Any running search will be replaced.")) + "</p>")
          +options.domains.picker()+'<label class="field-label" for="new-search-request">'+esc(tr('target_and_conditions',"Target and conditions"))+'</label><textarea id="new-search-request" rows="3" maxlength="10000" placeholder="'+esc(tr('enter_the_target_and_conditions',"Enter the target and conditions"))+'">'+esc(draft.request)+'</textarea>'
          +("<label class=\"field-label\" for=\"new-search-source\">" + esc(tr("video_source", "Video source")) + "</label><input id=\"new-search-source\" maxlength=\"4096\" value=\"")+esc(draft.source)+'" placeholder="'+esc(tr('source_hint',"front=0 or front=rtsp://…"))+'">'
          +("<p class=\"field-help\">" + esc(tr("inputs_are_saved_as_an_app_draft_for_this", "Inputs are saved as an app draft for this server. Checking conditions asks the server LLM to interpret them once. External API use may incur charges.")) + "</p>")
          :("<p>" + esc(tr("prepare_the_previous_domain_video_source_and_execution_options", "Prepare the previous domain, video source and execution options using the current saved configuration. If no record exists, select conditions for a new search. Checking conditions asks the server LLM to interpret again and may incur external API charges.")) + "</p>"))
        +button('review',fresh?tr("check_new_search_conditions", "Check new search conditions"):tr("check_restart_conditions", "Check restart conditions"),!usable())
        +(!enabled()?("<p class=\"field-help\">" + esc(tr("enable", "Enable ")))+(fresh?tr("new_search", "New search"):tr("search_restart", "Search restart"))+(esc(tr("in_app_change_workspace_to_use_this_feature", " in App → Change workspace to use this feature.")) + "</p>"):'')
        +((own||state.busy||state.unresolved)?'<div class="sample-command-status" role="status"><strong>'+esc(own?(labels()[state.outcome]||tr("check_conditions", "Check conditions")):tr("checking_another_configuration_request", "Checking another configuration request"))+'</strong><p'+(own&&originalPreviewMessage(state)?' data-preserve-text':'')+'>'+esc(appMessage(state))+'</p>'+(own?previewErrorDetails(state,prefix):'')
          +(own&&state.command_id?("<small>" + esc(tr("command", "Command ")))+esc(state.command_id)+'</small>':'')
          +(own&&state.query_id?("<p>" + esc(tr("query_in_completion_record", "Query in completion record: ")))+esc(state.query_id)+tr("generation", " · generation ")+esc(state.generation)+'</p>':'')
          +(own&&state.outcome==='started'?("<p class=\"field-help\">" + esc(tr("this_is_the_completion_record_for_this_command_another", "This is the completion record for this command. Another search or stop may have occurred afterward. Check current device execution and video reception below.")) + "</p>"):'')+'</div>':'')
        +'<div class="deploy-links">'+button('refresh',tr("refresh_outcome", "Refresh outcome"))+("<a class=\"button secondary-button\" href=\"#configuration\">" + esc(tr("configuration_application_status", "Configuration application status")) + "</a><a class=\"button secondary-button\" href=\"#results\">" + esc(tr("findings", "Findings")) + "</a></div>")
        +("<p class=\"field-help\">" + esc(tr("server_searches_continue_after_closing_the_app_reconnecting_to", "Server searches continue after closing the app. Reconnecting to the same server only retrieves records of unconfirmed requests.")) + "</p></div></section>");
    }
    function hide(){wanted=false;confirmation=null;if(dialog.open)dialog.close();}
    function sync(){
      if(!confirmation||!dialog.open)return;
      const current=input(), baseline=confirmation.command.baseline;
      let valid=usable()&&confirmation.preview?.executable===true&&!(confirmation.preview.blockers?.length)&&current.expected_revision===baseline.revision&&snapshot().searchGeneration===reviewGeneration;
      if(fresh)valid=valid&&['request','source','domain','domain_version'].every(k=>current[k]===confirmation.command.body[k]);
      else valid=valid&&snapshot().task?.request.trim()===baseline.body.request&&(snapshot().task?.id||null)===(baseline.query_id||null)&&snapshot().task?.status===baseline.status;
      dialog.querySelector('#'+prefix+'-confirm').disabled=!valid||!dialog.querySelector('#'+prefix+'-accept').checked;
      dialog.querySelector('#'+prefix+'-error').hidden=!!valid;
    }
    function show(review){
      confirmation=review;wanted=false;reviewGeneration=snapshot().searchGeneration;
      const c=review.command,b=c.body;
      const rows=[[tr("target_device", "Target device"),review.device||tr("device_configured_on_the_server", "Device configured on the server")],[tr("request", "Request"),b.request],[tr("video_source", "Video source"),b.source],[tr("domain", "Domain"),b.domain+' · '+b.domain_version],[tr("configuration_to_use", "Configuration to use"),c.baseline.revision],
        [tr("judgments_per_frame", "Judgments per frame"),b.max_persons],[tr("detection_confidence", "Detection confidence"),b.conf_a??tr("runner_default", "Runner default")],[tr("minimum_target_height", "Minimum target height"),b.min_person_h??tr("runner_default", "Runner default")],[tr("maximum_fps", "Maximum FPS"),b.max_fps??tr("runner_default", "Runner default")],[tr("idle_fps", "Idle FPS"),b.idle_fps??tr("runner_default", "Runner default")],[tr("auxiliary_judgment_mode", "Auxiliary judgment mode"),c.baseline.aux_mode??tr("not_available", "Not available")]];
      dialog.innerHTML='<form method="dialog" class="dialog-content"><h2 id="'+prefix+'-title">'+(fresh?tr("start_a_search_with_these_conditions", "Start a search with these conditions?"):tr("restart_with_the_previous_conditions", "Restart with the previous conditions?"))+'</h2><dl class="operation-facts">'+rows.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>'
        +("<p>" + esc(tr("any_running_search_will_stop_while_query_interpretation_and", "Any running search will stop while query interpretation and embeddings are prepared again. If preparation fails, the search may remain stopped.")) + "</p>")
        +(review.preview?("<h3>" + esc(tr("llm_interpretation", "LLM interpretation")) + "</h3><p>")+esc(root.EfantasSearchInsights.humanSummary(review.preview.interpretation?.summary||review.preview.interpretation?.description))+'</p>'+root.EfantasSearchInsights.coverageWarnings(review.preview.interpretation?.coverage_warnings)+root.EfantasSearchInsights.previewRequirements(review.preview):("<p class=\"field-help\">" + esc(tr("this_request_was_prepared_by_an_earlier_app_version", "This request was prepared by an earlier app version. Go back and check conditions again to review its interpretation.")) + "</p>"))
        +'<label class="deploy-ack"><input id="'+prefix+("-accept\" type=\"checkbox\">" + esc(tr("i_have_checked_the_target_execution_conditions_and_interruption", "I have checked the target, execution conditions and interruption of the existing search.")) + "</label>")
        +'<p id="'+prefix+'-error" class="form-error" hidden>'+esc(tr('review_invalid',"Conditions or the connection changed, or configuration support requires review. Read the guidance, go back and prepare the conditions again."))+'</p>'
        +'<div class="dialog-actions">'+button('cancel',tr("go_back", "Go back"))+'<button class="button primary" id="'+prefix+'-confirm" type="submit" disabled>'+(fresh?tr("start_search", "Start search"):tr("prepare_query_and_restart", "Prepare query and restart"))+'</button></div></form>';
      dialog.showModal();dialog.querySelector('[data-action='+prefix+'-cancel]').focus({preventScroll:true});dialog.scrollTop=0;sync();
    }
    const main=document.querySelector('#main');
    const click=e=>{
      const name=e.target.closest('[data-action]')?.dataset.action;
      if(name===prefix+'-refresh'){bridge?.refresh();root.EfantasDesktop.provider.refresh();return;}
      if(name!==prefix+'-review'||!usable())return;
      wanted=true;const data=input();state={action,busy:true,outcome:'checking',message:"Retrieving search conditions and device configuration.",app_message_key:'device_search_restart.retrieving_search_conditions_and_device_configuration'};redraw();bridge.prepare(JSON.stringify(data));
    };
    const changedDraft=e=>{
      if(!fresh)return;
      const key=e.target.id==='new-search-request'?'request':e.target.id==='new-search-source'?'source':null;
      if(!key)return;
      draft[key]=e.target.value;options.preferences?.set(prefKey,draft);if(e.isComposing)return;redraw();sync();   // not while an IME composes (the field would be replaced) — compositionend redraws
    };
    main.addEventListener('click',click);main.addEventListener('input',changedDraft);main.addEventListener('compositionend',changedDraft);dialog.addEventListener('change',sync);
    dialog.addEventListener('cancel',()=>{confirmation=null;wanted=false;});
    dialog.addEventListener('click',e=>{if(e.target.closest('[data-action]')?.dataset.action===prefix+'-cancel')hide();});
    dialog.addEventListener('submit',e=>{e.preventDefault();sync();if(!confirmation||dialog.querySelector('#'+prefix+'-confirm').disabled)return;const token=confirmation.token;hide();bridge.submit(token);});
    const changed=raw=>{try{state=JSON.parse(raw);if(disposed)return;redraw();sync();if(state.action===action&&state.outcome==='review'&&wanted)show(state.review);}catch(_) {}};
    bridge?.stateChanged.connect(changed);
    return {panel,sync,hide,
      setRequest(value){
        if(!fresh||!enabled()||state.busy||state.unresolved||confirmation||wanted||typeof value!=='string'||!value.trim()||value.length>6000)return false;
        draft.request=value.trim();options.preferences?.set(prefKey,draft);redraw();return true;
      },snapshot:()=>JSON.parse(JSON.stringify(state)),connect:()=>bridge?.refresh(),
      destroy(){disposed=true;bridge?.stateChanged.disconnect(changed);main.removeEventListener('click',click);main.removeEventListener('input',changedDraft);dialog.remove();}};
  }
  const api={pin,create};root.EfantasSearchRestart=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
