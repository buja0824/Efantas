/* Guidance is read-only: it locates prerequisites, never submits a command. */
(function(root){
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const copy=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const targets={llm:['progress',sourceCopy("workflow.guide.target.llm","Check LLM connection")],connection:['connections',sourceCopy("workflow.guide.target.connection","Choose device and input")],source:['connections',sourceCopy("workflow.guide.target.source","Choose video input")],request:['progress',sourceCopy("workflow.guide.target.request","Enter a request")],question:['progress',sourceCopy("workflow.guide.target.question","Choose a target")],interpretation:['progress',sourceCopy("workflow.guide.target.interpretation","Review interpretation")],blocks:['progress',sourceCopy("workflow.guide.target.blocks","Validate blocks")],start:['progress',sourceCopy("workflow.guide.target.start","Review and start")],working:['progress',sourceCopy("workflow.guide.target.working","View progress")],error:['progress',sourceCopy("workflow.guide.target.error","View error details")],monitor:['monitor',sourceCopy("workflow.guide.target.monitor","View video")],tasks:['tasks',sourceCopy("workflow.guide.target.tasks","View task history")]};
  function assess(v={}) {
    const s=v.state||{},phase=s.phase||'idle';
    const make=(id,kind,title,detail,step)=>({id,kind,title,detail,step,route:targets[id][0],label:copy('workflow.guide.target.'+id,targets[id][1])});
    if(!v.connected||!v.enabled)return make('connection',"required",copy("workflow.guide.connection_title","Connect an analysis device"),copy("workflow.guide.connection_help","Choose this PC or another device, then select the video input."),0);
    if(s.active||s.loading||['discovering','planning','interpreting','checking','working'].includes(phase))return make('working',"working",s.title||copy("workflow.guide.working_title","Processing your request"),s.message||copy("workflow.guide.working_help","The next action will appear when preparation finishes."),phase==='interpreting'?2:['discovering','planning'].includes(phase)?1:s.plan?.steps?.[s.step]?.action==='start_search'?5:4);
    if(s.command_pending)return make('tasks',"check",copy("workflow.guide.pending_title","Check the task already submitted"),copy("workflow.guide.pending_help","Check whether the task finished in Tasks. Do not resend a request whose outcome is unknown."),4);
    if(v.sourceBusy)return make('working',"working",copy("workflow.guide.sources_busy_title","Checking video inputs"),copy("workflow.guide.sources_busy_help","Continue when the input list is ready."),0);
    if(v.sourceInvalid)return make('source',"required",copy("workflow.guide.source_invalid_title","Choose another video input"),v.sourceReason||copy("workflow.guide.source_invalid_help","Choose an available camera or video file in Device connection."),0);
    if(phase==='question'&&s.question?.source_required)return make('source',"required",copy("workflow.guide.source_required_title","Choose a video input"),copy("workflow.guide.source_required_help","Choose an input, then recreate the execution plan."),0);
    if(phase==='question')return make('question',"required",s.question?.question||copy("workflow.guide.question_title","Choose the target to find"),s.question?.source_required?copy("workflow.guide.source_required_help","Choose an input, then recreate the execution plan."):copy("workflow.guide.question_help","Choose a target below. If it is missing, check the model candidates and supported targets."),1);
    if(s.llm_connection_error)return make('llm',"check",copy("workflow.guide.llm_title","Check the server’s request interpretation LLM"),s.message||copy("workflow.guide.llm_help","Check request interpretation settings in LLM connection."),2);
    if(['error','interrupted','disconnected'].includes(phase))return make('error',"check",s.title||copy("workflow.guide.error_title","Check the current progress"),s.message||copy("workflow.guide.error_help","Check the error and task status. Completed actions are not automatically undone."),4);
    if(phase==='review'&&s.plan){
      if(v.requestDirty)return make('request',"required",copy("workflow.guide.request_dirty_title","Recreate the plan for your edited request"),copy("workflow.guide.request_dirty_help","Review your request and select “Create execution plan”. The previous plan cannot be used."),1);
      if(s.plan.preview&&!v.accepted)return make('interpretation',"required",copy("workflow.guide.interpretation_title","Review the conditions interpreted by the LLM"),copy("workflow.guide.interpretation_help","Read the interpreted request and select “I reviewed the search conditions and supported scope”."),2);
      if(v.graphDirty||s.graph_error)return make('blocks',"required",copy("workflow.guide.blocks_title","Validate the edited model blocks"),s.graph_error||copy("workflow.guide.blocks_help","Select “Check block configuration”. Search can start after validation passes."),3);
      return make('start',"required",copy("workflow.guide.start_title","Review the setup, then start"),copy("workflow.guide.start_help","Review the input and models, then select “Start search with this setup”. Editing models is optional."),3);
    }
    if(v.task?.recovering)return make('monitor',"working",copy("workflow.guide.recovery_title","Recovering interrupted analysis"),v.task.stage,5);
    if(['running','observing'].includes(phase)||v.task?.status==='running')return make('monitor',"optional",copy("workflow.guide.running_title","View detection scenes and findings"),copy("workflow.guide.running_help","Search is running. View the live video and findings."),5);
    if(v.task?.status==='deploying')return make('working',"working",copy("workflow.guide.deploying_title","The server is preparing the search"),v.task.stage||copy("workflow.guide.deploying_help","Check the server’s preparation status."),4);
    return make('request',"required",copy("workflow.guide.request_title","Enter the target you want to find"),copy("workflow.guide.request_help","Example: Find red cars. Enter your request, then select “Create execution plan”."),1);
  }
  function button(g){return '<button type="button" class="button secondary-button" data-guide-go="'+esc(g.id)+'">'+esc(g.label)+' →</button>';}
  function blocked(v={},action='start'){
    const s=v.state||{};
    const make=(id,message,selector='')=>({id,message,selector,route:'#'+targets[id][0],label:copy('workflow.guide.target.'+id,targets[id][1])});
    if(!v.enabled||v.connected===false)return make('connection',copy("workflow.guide.blocked_connection","Complete Device connection first. Choose and connect to this PC or another device."));
    if(s.active||s.loading||['discovering','planning','interpreting','checking','working'].includes(s.phase))return make('working',copy("workflow.guide.blocked_working","The current task has not finished. Check its outcome before trying again."),'.prompt-now');
    if(s.command_pending)return make('tasks',copy("workflow.guide.blocked_pending","First check the outcome of the task you already sent. You can see whether it finished in Tasks."));
    if(v.sourceBusy)return make('working',copy("workflow.guide.blocked_sources_busy","Checking the input list. Choose an input when it is ready."),'.prompt-video');
    if(v.sourceInvalid)return make('source',(v.sourceReason?copy("workflow.guide.blocked_source_reason","The selected input is unavailable. ")+v.sourceReason:copy("workflow.guide.blocked_source","No input is selected, or the selected input is unavailable."))+copy("workflow.guide.blocked_source_help"," Choose another camera or video file in Device connection."));
    if(v.requestEmpty)return make('request',copy("workflow.guide.blocked_request_empty","No target or conditions were entered. Describe what you want to find."),'#prompt-request');
    if(action==='prepare')return null;
    if(!s.plan)return make('request',copy("workflow.guide.blocked_request_missing","Enter your request first, then select “Create execution plan”."),'#prompt-request');
    if(v.requestDirty)return make('request',copy("workflow.guide.blocked_request_dirty","Your request changed. Select “Create execution plan” again."),'#prompt-request');
    if(s.plan.preview&&!v.accepted)return make('interpretation',copy("workflow.guide.blocked_interpretation","Review the interpreted request first. Select “I reviewed the search conditions and supported scope”."),'#prompt-accept-interpretation');
    if(v.graphDirty||s.graph_error)return make('blocks',copy("workflow.guide.blocked_blocks","Finish the block check first. Select “Check block configuration”."),'[data-composer="validate"]');
    if(s.phase!=='review')return make('working',copy("workflow.guide.blocked_phase","Check the current request status. You can start the search after reviewing the execution plan."),'.prompt-now');
    return null;
  }
  function panel(g,notice=g.notice||''){
    return '<section class="process-guide" data-key="process-guide" aria-labelledby="process-guide-title"><div class="guide-copy"><span class="guide-kind" data-kind="'+esc(g.kind)+'">'+esc(copy('workflow.guide.kind.'+g.kind,{required:'Required',working:'In progress',check:'Needs attention',optional:'Optional'}[g.kind]||g.kind))+'</span><span class="process-label">'+esc(copy("workflow.guide.now_label","What to do next"))+'</span><h2 id="process-guide-title">'+esc(g.title)+'</h2><p>'+esc(g.detail)+'</p>'+(notice?'<p class="guide-notice" role="status">'+esc(notice)+'</p>':'')+'</div>'+button(g)+'</section>';
  }
  const api={assess,blocked,button,panel,esc};root.EfantasWorkflowGuide=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
