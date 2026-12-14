/* sLLM preparation controls: saved preferences, reviewed server policy, observed preparation. */
(function(root) {
  'use strict';
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('sllm_preparation.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const text=(key,fallback,values={})=>esc(tr(key,fallback,values));
  let runtime={phase:'waiting'},bridge=null;
  const stages={stopped:['state.stopped',"Not prepared"],checking:['state.checking',"Checking the runtime"],starting:['state.starting',"Starting the service"],loading:['state.loading',"Loading the model"],ready:['state.ready',"Ready"],failed:['state.failed',"Preparation failed"],unavailable:['state.unavailable',"Status needs checking"],cancelled:['state.cancelled',"Preparation cancelled"]};
  const modes={on_demand:['mode.on_demand',"Prepare when needed"],on_connect:['mode.on_connect',"Prepare on connection"],manual:['mode.manual',"Start manually"]};
  const label=(map,id)=>Object.hasOwn(map,id)?tr(...map[id]):tr('unknown',"Unconfirmed");
  const defaults={request_server:'on_demand',analysis_device:'on_demand',idle_minutes:10};
  const choices=[['on_demand','choice.on_demand',"Prepare the model when a task starts."],['on_connect','choice.on_connect',"Reduce the wait before your first task."],['manual','choice.manual',"Show a reminder when preparation is needed."]];
  function observed(ready) {
    return ready===true?tr('observed.ready',"Last check: responding"):ready===false?tr('observed.unavailable',"Last check: no response"):tr('observed.unknown',"Status has not been checked yet.");
  }
  function observations(server={},device) {
    const local=server.status==='ready' && server.observed===true && server.profile!=='sample' ? server.local_sllm : null;
    const edge=device?.fresh && device?.target?.runtime?.status==='online' && device?.target?.state!=='sample' ? device.edge_llm?.observed : null;
    return [
      {scope:'request_server',title:tr('request.title',"Request interpretation server"),detail:tr('request.detail',"Turns your request into search conditions. It may run on a different PC."),
       status:server.profile==='sample'?tr('request.sample',"The sample server does not use a real local LLM."):observed(local?.ready),at:local?server.observed_at:'',
       note:server.profile==='external'?tr('request.external',"An external API is selected for request interpretation."):server.message||tr('request.connect',"Connect a device, then check its status.")},
      {scope:'analysis_device',title:tr('device.title',"Analysis device local LLM"),detail:tr('device.detail',"Describes findings from the video in short reports."),
       status:observed(edge?.up),at:edge?.observed_at,note:tr('device.observation_note',"A response alone does not confirm which model is running or loaded in memory.")}
    ];
  }
  function statusRows() {
    const rows=observations(root.EfantasLLMSetup?.snapshot()?.server,root.EfantasCompatibility?.snapshot());
    if(!runtime.fresh)return rows;
    return rows.map(row=>{
      const rt=runtime.snapshot.targets[row.scope],job=rt.job,active=job&&['checking','starting','loading'].includes(job.state);
      return {...row,rt,status:label(stages,active?job.state:rt.state),at:'',note:rt.error?.action||job?.error?.action||
        (rt.state==='ready'?(rt.model_matches===true?tr('model.matches',"The responding model matches the configured model."):tr('model.unverified',"The service responds, but the model match still needs checking.")):tr('model.prepare',"Select “Prepare now” to start the model."))};
    });
  }
  function policyText(row){return esc(label(modes,row?.mode))+' : '+(row?.idle_minutes===0?text('policy.keep',"Keep running"):text('policy.timeout',"Stop after {minutes} min",{minutes:row?.idle_minutes}));}
  function policyNotice(){
    if(!runtime.supported)return '<strong>'+text('policy.unsupported',"Automatic preparation is unavailable on this server.")+'</strong>'+text('policy.saved_only',"Preferences are saved in this app. Connect a supported server to apply them.");
    if(!runtime.fresh)return '<strong>'+text('policy.checking',"Checking server settings.")+'</strong>'+text('policy.check_note',"The applied preparation policy will appear once connected.");
    if(runtime.applied)return '<strong>'+text('policy.applied',"These app preferences are applied to the current server.")+'</strong>'+text('policy.applied_note',"Check again if the server or preparation policy changes.");
    return '<strong>'+(runtime.policy_matches?text('policy.matches',"Server settings match these app preferences."):text('policy.differs',"App preferences differ from server settings."))+'</strong>'+text('policy.review_note',"Review the changes below. Saving a preference alone does not change the server.");
  }
  function render(state,native) {
    const prefs=state.sllm_preferences||defaults,disabled=(!native||!state.ready||state.pending)?'disabled':'';
    const rows=statusRows(),locked=runtime.busy||runtime.checking,write=runtime.fresh&&runtime.supported&&!locked;
    const review=runtime.review;
    return `<section class="panel app-settings-card sllm-preparation" aria-labelledby="sllm-preparation-heading">
      <h2 id="sllm-preparation-heading">${text('heading',"Local LLM preparation")}</h2><p>${text('intro',"Check preparation preferences and current status for each location.")}</p>
      <p class="sllm-pending-note" role="status">${policyNotice()}</p>
      ${runtime.fresh&&runtime.snapshot.same_runtime?'<p class="settings-note">'+text('policy.shared',"Both locations share one local LLM. A timeout of 0 keeps it running; otherwise, the longer timeout applies.")+'</p>':''}
      <div class="sllm-targets">${rows.map(row=>`<article data-sllm-scope="${row.scope}">
        <h3><span data-help-label>${esc(row.title)}</span></h3><p>${esc(row.detail)}</p>
        <p class="sllm-observation" role="status">${esc(row.status)}${row.at?`<small>${text('observed.at',"Server observation time:")} ${esc(row.at)}</small>`:''}</p><p class="settings-note">${esc(row.note)}</p>
        ${row.rt?`<p class="settings-note">${text('model.label',"Model:")} ${esc(row.rt.model||tr('model.unchecked',"Not checked"))}<br>${text('model.consumers',"Active tasks: {count}",{count:row.rt.consumers})}<br>${text('policy.server',"Server policy:")} ${policyText(runtime.snapshot.policy[row.scope])}</p>
          <button type="button" class="button secondary-button" data-sllm-prepare="${row.scope}" ${!write||!runtime.allow_prepare||runtime.pending?'disabled':''}>${row.rt.state==='ready'?text('action.recheck',"Check readiness again"):text('action.prepare',"Prepare now")}</button>`:''}
        <fieldset ${disabled}><legend>${text('policy.legend',"Preparation preference saved in this app")}</legend>${choices.map(([id,key,detail])=>`<label class="sllm-choice"><input type="radio" name="sllm-${row.scope}" data-sllm-policy="${row.scope}" value="${id}" ${prefs[row.scope]===id?'checked':''}><span><span data-help-label>${esc(label(modes,id))}</span><small>${text(key,detail)}</small></span></label>`).join('')}</fieldset>
      </article>`).join('')}</div>
      <label class="sllm-idle" for="sllm-idle-minutes"><span data-help-label>${text('policy.idle',"Stop after use")}</span><span><input id="sllm-idle-minutes" type="number" data-sllm-policy="idle_minutes" min="0" max="120" step="1" required value="${esc(prefs.idle_minutes)}" ${disabled}> ${text('policy.minutes',"min")}</span></label>
      <p class="settings-note">${text('policy.idle_note',"0 keeps it running. The timeout applies to server-managed models after all tasks finish. Services started by other programs are not stopped.")}</p>
      <div class="sllm-actions"><button type="button" class="button secondary-button" data-sllm-refresh ${locked?'disabled':''}>${text('action.refresh',"Refresh status")}</button>
      ${runtime.supported?`<button type="button" class="button primary" data-sllm-action="review" ${!write||!runtime.allow_policy||runtime.pending||state.pending?'disabled':''}>${text('action.review',"Review server changes")}</button>`:''}
      ${runtime.pending?.job_id?`<button type="button" class="button secondary-button" data-sllm-action="cancel" ${!write||!runtime.allow_prepare||runtime.pending.cancel_sent?'disabled':''}>${runtime.pending.cancel_sent?text('action.cancelling',"Checking cancellation"):text('action.cancel',"Cancel my preparation")}</button>`:''}</div>
      ${runtime.supported&&(!runtime.allow_policy||!runtime.allow_prepare)?'<p class="settings-note">'+text('permission.note',"In connection settings, enable configuration changes to apply the policy, or enable search or deployment to prepare models manually.")+'</p>':''}
      ${review?`<section class="sllm-review" role="region" aria-label="${text('review.aria',"Review before applying to the server")}"><h3>${text('review.heading',"Apply these changes to the server?")}</h3><p>${esc(review.origin)} : ${text('review.server',"Server")} ${esc(review.instance_id.slice(0,12))}</p>${rows.map(row=>`<p><strong>${esc(row.title)}</strong><br>${text('review.before',"Current:")} ${policyText(review.before[row.scope])}<br>${text('review.after',"Change to:")} ${policyText(review.after[row.scope])}</p>`).join('')}<p>${text('review.note',"Applying “Prepare on connection” may start the required model now. The timeout applies to both locations.")}</p><div class="sllm-actions"><button type="button" class="button primary" data-sllm-action="apply" ${locked?'disabled':''}>${text('action.apply',"Confirm and apply")}</button><button type="button" class="button secondary-button" data-sllm-action="dismiss" ${locked?'disabled':''}>${text('action.back',"Go back")}</button></div></section>`:''}
      <p class="settings-note" role="status">${esc(state.error||runtime.message||(state.pending?tr('policy.saving',"Saving preferences…"):''))}</p>
      ${!native?'<p class="settings-note">'+text('policy.native_only',"Save preparation preferences in the desktop app.")+'</p>':''}
    </section>`;
  }
  function progress(){
    if(!runtime.supported)return '';
    if(!runtime.fresh)return '<p class="settings-note">'+text('progress.checking',"Checking local LLM preparation status.")+'</p>';
    return '<section class="panel sllm-progress" data-key="sllm-progress"><h2>'+text('progress.heading',"Local LLM preparation status")+'</h2>'+statusRows().map(row=>'<p><strong>'+esc(row.title)+'</strong> : '+esc(row.status)+(row.rt?.model?' : '+esc(row.rt.model):'')+'</p>').join('')+'<a href="#settings">'+text('progress.settings',"Preparation settings and errors →")+'</a></section>';
  }
  document.addEventListener('click',e=>{
    if(e.target.closest('[data-sllm-refresh]')){
      bridge?.refresh();root.EfantasPlatform.assistantApi?.refreshServer();root.EfantasPlatform.compatibilityApi?.refresh();
    }
    const target=e.target.closest('[data-sllm-prepare]')?.dataset.sllmPrepare;
    if(target)bridge?.prepare(target);
    const action=e.target.closest('[data-sllm-action]')?.dataset.sllmAction;
    if(action==='review')bridge?.reviewPolicy();
    if(action==='apply')bridge?.applyPolicy();
    if(action==='dismiss')bridge?.dismissReview();
    if(action==='cancel')bridge?.cancel();
  });
  root.EfantasPlatform.ready.then(()=>{
    bridge=root.EfantasPlatform.sllmApi;
    if(!bridge)return;
    bridge.stateChanged.connect(raw=>{try{runtime=JSON.parse(raw);}catch(_){return;}document.dispatchEvent(new Event('sllm-changed'));});
    bridge.refresh();
  });
  root.EfantasSllmPreparation={render,observations,progress,snapshot:()=>runtime};
})(globalThis);
