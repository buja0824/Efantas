/* Persistent controls live outside the frequently patched main screen. */
(function(root){
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.('lifecycle.'+key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  // Only native app-authored messages carry these explicit presentation keys.
  // Server messages without a key stay verbatim, including recovery signals.
  function nativeText(packet,field) {
    const raw=typeof packet[field]==='string'?packet[field]:'',key=packet['app_'+field+'_key'];
    return typeof key==='string'&&key.startsWith('lifecycle.native.')
      ?root.EfantasLocale?.t?.(key,packet['app_'+field+'_args']||{},raw)??raw:raw;
  }
  const interpretationWaiting = photo => photo.connection==='ready'&&photo.supported===true&&photo.phase==='interpreting'&&photo.busy===true;
  function legacyRecovery(message) {
    const pattern=root.EfantasLegacyKorean?.['search.recovery_pattern'];
    if(typeof pattern!=='string'||!pattern.length)return false;
    try{return new RegExp(pattern).test(message||'');}catch(_){return false;}
  }
  function viewState(legacy={},photo={},hash='') {
    const contextual={'#preparation':"Analysis preparation",'#connections':"Device connection",'#settings':"App and LLM settings",'#task-documents':"Task documents",'#experiments':"Experiments",'#task-models':"Analysis models",'#identity':"Person comparison",'#references':"References"};
    const activeCommon=photo.run&&['queued','preparing','running','cancelling'].includes(photo.run.state);
    if(Object.hasOwn(contextual,hash)&&!activeCommon&&!['running','deploying','error'].includes(legacy.status)&&!legacy.can_cancel&&!legacy.can_cancel_deploy) {
      return {isPhoto:false,status:tr('context.'+hash.slice(1),contextual[hash]),canStop:false,hideStop:true,canCancel:false,canCancelDeploy:false,stopLabel:tr('stop_search',"■ Stop search"),stopTitle:tr('no_search',"There is no search running.")};
    }
    if(hash==='#home'&&photo.supported===true||activeCommon&&Object.hasOwn(contextual,hash)||['#photo-tasks','#activity','#analysis-results','#task-models','#identity','#references'].includes(hash)) {
      const run=photo.run,active=run&&['queued','preparing','running'].includes(run.state);
      const canStop=!!(active&&run.run_id===photo.selected_run_id&&photo.can_write&&photo.supported===true&&photo.connection==='ready'&&!photo.busy&&!photo.pending_command);
      const media=['video','camera','screen'].includes(photo.input?.kind||photo.task?.inputs?.[0]?.kind||photo.plan?.inputs?.[0]?.kind)?tr('media.video',"video"):tr('media.photo',"photo");
      const values={media};
      const runLabels={queued:"Queued: {media} analysis",preparing:"Preparing {media} analysis",running:"Analyzing {media}",cancelling:"Cancelling {media} analysis",succeeded:"Completed: {media} analysis",failed:"Failed: {media} analysis",cancelled:"Cancelled: {media} analysis",interrupted:"Interrupted: {media} analysis"};
      const phaseLabels={interpreting:"Interpreting the {media} request",connecting:"Checking the {media} analysis server",input:"Choose a photo or video to analyze",request:"Describe what to do with the {media}",clarification:"Your request needs more detail",confirm:"Review the interpreted request",planning:"Creating the {media} analysis plan",plan:"Review the {media} analysis plan",running:"Checking {media} analysis status",result:"Review {media} analysis results"};
      const status=photo.connection==='checking'||photo.connection==='connecting'?tr('phase.connecting',phaseLabels.connecting,values):photo.connection==='unavailable'?tr('connect_required',"Connect to a {media} analysis server",values):photo.supported===false?tr('supported_required',"A server that supports {media} analysis is required",values):photo.connection==='error'?tr('connection_error',"Check the {media} analysis server connection",values):Object.hasOwn(runLabels,run?.state)?tr('run.'+run.state,runLabels[run.state],values):Object.hasOwn(phaseLabels,photo.phase)?tr('phase.'+photo.phase,phaseLabels[photo.phase],values):tr('phase.running',phaseLabels.running,values);
      return {isPhoto:true,canStopWaiting:interpretationWaiting(photo),status:status+(hash==='#home'&&legacy.status==='running'?tr('device_also_running'," / Device search is also running"):''),canStop,hideStop:!run,canCancel:false,canCancelDeploy:false,stopLabel:tr('stop_analysis',"■ Stop {media} analysis",values),stopTitle:canStop?tr('stop_selected',"Stop the selected {media} analysis.",values):run?.state==='cancelling'?tr('cancelling_wait',"Waiting for cancellation to finish."):tr('select_stoppable',"Select an active {media} analysis to stop.",values)};
    }
    // Outside the device-search pages, say nothing about device search unless one is actually running.
    const searchActive=['running','deploying','error'].includes(legacy.status)||!!legacy.can_cancel||!!legacy.can_cancel_deploy;
    if(!['#search','#progress','#monitor','#results'].includes(hash)&&!searchActive){
      const connected=photo.connection==='ready'||['stopped','ended'].includes(legacy.status);
      return {isPhoto:false,status:connected?tr('nothing_running',"Nothing running"):tr('not_connected',"Not connected"),canStop:false,hideStop:true,canCancel:false,canCancelDeploy:false,stopLabel:tr('stop_search',"■ Stop search"),stopTitle:tr('no_search',"There is no search running.")};
    }
    const recovering=legacy.status==='running'&&(Object.hasOwn(legacy,'status_message_code')
      ?['runner_crashed_recovering','runner_restart_pending'].includes(legacy.status_message_code)
      :legacyRecovery(legacy.status_message));
    const reason=nativeText(legacy,'reason'),message=nativeText(legacy,'message');
    const legacyLabels={running:"Search running",deploying:"Preparing the search",stopped:"Search stopped",ended:"Search ended",error:"Check search status",unknown:"Checking search status"};
    return {isPhoto:false,canStop:!!legacy.can_stop,canCancel:!!legacy.can_cancel,canCancelDeploy:!!legacy.can_cancel_deploy,stopLabel:tr('stop_search',"■ Stop search"),stopTitle:reason||tr('stop_search_title',"Review and stop the current search."),status:(recovering?tr('recovering',"Recovering the search automatically"):Object.hasOwn(legacyLabels,legacy.status)?tr('legacy.'+legacy.status,legacyLabels[legacy.status]):tr('idle',"Idle"))+(legacy.deploy_cancel_message?' · '+legacy.deploy_cancel_message:message?' · '+message:reason&&legacy.status!=='stopped'?' · '+reason:'')};
  }
  // Fully idle: nothing to stop, wait for or cancel, no failure the bar reports and no capture. A failed or
  // interrupted run holds the bar open only on the pages where the bar names it; elsewhere the bar would show
  // only that page's idle status and the exit button. The docked shell then hides the bar; Work > Exit app…
  // and the window's close button keep the same exit and its guard.
  function idleState(view,legacy={},photo={},capture=null) {
    if(view.canStop||view.canStopWaiting||view.canCancel||view.canCancelDeploy)return false;
    if(['running','deploying','error'].includes(legacy.status)||legacy.can_cancel||legacy.can_cancel_deploy)return false;
    if(['queued','preparing','running','cancelling'].includes(photo.run?.state)||photo.busy===true||!!photo.pending_command||photo.connection==='error')return false;
    if(view.isPhoto&&['failed','interrupted'].includes(photo.run?.state))return false;
    return !capture?.active;
  }
  // Work that starts, or a run that fails after it started, opens the lower panel once (not a stored choice).
  function attentionKey(legacy={},photo={}) {
    const run=photo.run;
    if(run&&['queued','preparing','running','cancelling'].includes(run.state))return 'run:'+run.run_id;
    if(run&&['failed','interrupted'].includes(run.state))return 'failed:'+run.run_id;
    if(['running','deploying'].includes(legacy.status))return 'search';
    return legacy.status==='error'?'search-error':'';
  }
  function needsAttention(previous,next) {
    if(!next||next===previous)return false;
    if(next.startsWith('run:')||next==='search')return true;
    if(next.startsWith('failed:'))return previous==='run:'+next.slice(7);
    return next==='search-error'&&previous==='search';
  }
  function dispatch(action,view,legacy,photo) {
    if(action==='wait'&&view.canStopWaiting)photo?.stopWaitingForInterpretation?.();
    if(action==='stop'&&view.canStop){if(view.isPhoto)photo?.cancelRun?.();else legacy.requestStop();}
    if(action==='cancel'&&view.canCancel)legacy.cancelPreparation();
    if(action==='deploy'&&view.canCancelDeploy)legacy.requestCancelDeployment();
    if(action==='exit')legacy.requestExit();
  }
  function install(platform) {
    const bridge=platform.lifecycleApi,photo=platform.photoTasks;
    if(!bridge)return;
    let legacyState={},photoState={},captureState=null,captureStatus=null,captureStop=null,attention='';
    const bar=document.createElement('div');bar.className='lifecycle-bar';
    bar.innerHTML='<span class="lifecycle-status" role="status"></span><span class="lifecycle-interpretation-elapsed" data-photo-interpretation-elapsed hidden></span><button type="button" class="button secondary-button" data-lifecycle="wait" hidden></button><button type="button" class="button secondary-button" data-lifecycle="stop"></button><button type="button" class="button secondary-button" data-lifecycle="cancel" hidden></button><button type="button" class="button secondary-button" data-lifecycle="deploy" hidden></button><button type="button" class="button secondary-button" data-lifecycle="exit"></button>';
    document.querySelector('.app-bar').after(bar);
    const currentView=()=>({...viewState(legacyState,photoState,root.location?.hash||''),canStopWaiting:interpretationWaiting(photoState)});
    function renderCapture() {
      if(!captureStatus||!captureStop)return;
      captureStop.textContent=tr('stop_capture',"Stop screen capture");
      if(!captureState)return;
      captureStop.hidden=!captureState.active;captureStatus.hidden=!captureState.active;
      captureStatus.textContent=captureState.ready?tr('capture_forwarding',"Streaming {label}: up to {fps} FPS",{label:captureState.label,fps:captureState.fps_limit}):captureState.message;
    }
    function render() {
      const view=currentView(),stop=bar.querySelector('[data-lifecycle=stop]');
      stop.disabled=!view.canStop;stop.hidden=!!view.hideStop;stop.title=view.stopTitle;stop.textContent=view.stopLabel;
      const waitButton=bar.querySelector('[data-lifecycle=wait]'),elapsed=bar.querySelector('.lifecycle-interpretation-elapsed');
      waitButton.hidden=!view.canStopWaiting;waitButton.textContent=tr('stop_waiting',"Stop waiting");
      elapsed.hidden=!view.canStopWaiting;
      if(view.canStopWaiting){const started=Date.parse(photoState.interpretation_started_at),seconds=Number.isFinite(started)?Math.max(0,Math.floor((Date.now()-started)/1000)):0;elapsed.textContent=tr('wait_elapsed',"{seconds} s elapsed",{seconds});}
      bar.setAttribute('aria-label',view.isPhoto?tr('aria_analysis',"Photo, video, and app controls"):tr('aria_search',"Search and app controls"));
      const cancel=bar.querySelector('[data-lifecycle=cancel]'),deploy=bar.querySelector('[data-lifecycle=deploy]');
      cancel.hidden=!view.canCancel;cancel.textContent=tr('cancel_next',"Cancel next step");
      deploy.hidden=!view.canCancelDeploy;deploy.textContent=tr('cancel_deploy',"Cancel deployment…");
      bar.querySelector('[data-lifecycle=exit]').textContent=tr('exit',"Exit app…");
      bar.querySelector('.lifecycle-status').textContent=view.status;
      renderCapture();
      bar.setAttribute('data-idle',String(idleState(view,legacyState,photoState,captureState)));
    }
    function attend() {
      const key=attentionKey(legacyState,photoState);
      if(needsAttention(attention,key))root.EfantasWorkbenchShell?.reveal?.('activity');
      attention=key;
    }
    const receive=which=>raw=>{try{const state=typeof raw==='string'?JSON.parse(raw):raw;if(!state||typeof state!=='object'||Array.isArray(state))return;if(which==='photo')photoState=state;else legacyState=state;render();attend();}catch(_){/* Keep the last known state when a bridge packet is incomplete. */}};
    bar.addEventListener('click',e=>dispatch(e.target.closest('[data-lifecycle]')?.dataset.lifecycle,currentView(),bridge,photo));
    bridge.stateChanged.connect(receive('legacy'));bridge.refresh();
    if(photo){photo.stateChanged?.connect(receive('photo'));photo.getState?.(receive('photo'));}
    root.addEventListener?.('hashchange',render);document.addEventListener?.('app-locale-changed',render);render();
    // Work already running when the docked shell finishes loading is shown as well.
    document.addEventListener?.('workbench-shell-ready',()=>{if(attention.startsWith('run:')||attention==='search')root.EfantasWorkbenchShell?.reveal?.('activity');});
    const capture=platform.screenCapture;
    if(capture){
      captureStatus=document.createElement('span');captureStatus.className='screen-capture-status';captureStatus.hidden=true;
      captureStop=document.createElement('button');captureStop.type='button';captureStop.className='button secondary-button';captureStop.hidden=true;captureStop.id='screen-capture-stop';
      bar.prepend(captureStatus,captureStop);captureStop.addEventListener('click',()=>capture.stopCapture());
      capture.stateChanged.connect(raw=>{captureState=JSON.parse(raw);render();});render();capture.refresh();
    }
    return bar;
  }
  const api={viewState,idleState,attentionKey,needsAttention,dispatch,install};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  root.EfantasPlatform?.ready.then(()=>install(root.EfantasPlatform));
})(globalThis);
