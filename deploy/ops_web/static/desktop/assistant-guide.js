/* A guided path across the same approved controls; never an execution shortcut. */
(function(root){
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const steps={connect:[sourceCopy("shell.heading.server","Server connection"),'connections',sourceCopy("assistant_path.step.connect.help","Choose this PC or a server on another device.")],
    permission:[sourceCopy("assistant_path.step.permission.title","Get analysis permission"),'connections',sourceCopy("assistant_path.step.permission.help","This connection can only show results. Reconnect this device on the Device connection page to get permission to request analyses.")],
    llm:[sourceCopy("native.llm_connection.title","LLM connection"),'settings',sourceCopy("assistant_path.step.llm.help","Choose an external API or the server’s local LLM in Connection settings.")],
    input:[sourceCopy("assistant_path.step.input.title","Choose analysis input"),'photo-tasks',sourceCopy("assistant_path.step.input.help","Choose a photo or video file, or prepare camera or screen capture.")],
    request:[sourceCopy("assistant_path.step.request.title","Enter a target"),'photo-tasks',sourceCopy("assistant_path.step.request.help","Describe your task in a sentence. The connected server’s LLM helps interpret it.")],
    interpret:[sourceCopy("assistant_path.step.interpret.title","Interpret request"),'photo-tasks',sourceCopy("assistant_path.step.interpret.help","Select “Interpret request” to turn your request into analysis conditions.")],
    'review-task':[sourceCopy("analysis.step.confirm","Review request"),'photo-tasks',sourceCopy("assistant_path.step.review-task.help","Check the target and conditions. Ask the assistant about anything unclear.")],
    plan:[sourceCopy("assistant_path.step.plan.title","Create execution plan"),'photo-tasks',sourceCopy("assistant_path.step.plan.help","Configure blocks and models for the reviewed request. Unsupported conditions are reported separately.")],
    prepare:[sourceCopy("assistant_path.step.prepare.title","Prepare required models"),'preparation',sourceCopy("assistant_path.step.prepare.help","Review missing models and their size. Confirm before downloading or changing settings.")],
    'review-plan':[sourceCopy("assistant_path.step.review-plan.title","Review model blocks"),'photo-tasks',sourceCopy("assistant_path.step.review-plan.help","Review the models and blocks. Changes require a new plan review.")],
    run:[sourceCopy("analysis.view.compose","Start analysis"),'photo-tasks',sourceCopy("assistant_path.step.run.help","Start with the reviewed plan. Select the start button yourself.")],
    results:[sourceCopy("assistant_path.step.results.title","Review results and evidence"),'analysis-results',sourceCopy("assistant_path.step.results.help","Review the answer and evidence, including unknown findings and interrupted ranges.")]};
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let on=false, mounted=false, skipLlm=false, note='',noteKey='';
  const active=new Set(['queued','preparing','running','cancelling']);
  function binding(snapshot){
    const s=snapshot?.state||{};
    return {server_instance_id:s.server_instance_id||'',input_id:s.input?.input_id||'',task_id:s.task?.task_id||'',plan_id:s.plan?.plan_id||'',plan_revision:s.plan?.plan_revision??null,run_id:s.run?.run_id||''};
  }
  function next(snapshot,chatConfigured){
    const s=snapshot?.state||{},d=snapshot?.draft||{};
    if(!chatConfigured&&!skipLlm)return 'llm';
    if(s.connection!=='ready')return 'connect';
    // A connection opened without analysis permission can only show results, so getting the permission comes first.
    // write_allowed is the permission itself; can_write is also false while features are checked or a check blocks.
    if(s.write_allowed===false)return 'permission';
    if(s.pending_command||s.pending_session_command||s.busy||active.has(s.run?.state))return 'waiting';
    if(!s.input)return 'input';
    if(!s.task||d.changed)return d.requestText?.trim()?'interpret':'request';
    if(!s.task_confirmed||d.warningReviewRequired||s.clarification)return 'review-task';
    if(!s.plan)return 'plan';
    if(s.plan.readiness?.state==='needs_setup')return 'prepare';
    if(s.plan.readiness?.state!=='ready')return 'review-plan';
    if(s.run&&['succeeded','failed','cancelled','interrupted'].includes(s.run.state))return 'results';
    if(s.plan_confirmed!==true)return 'review-plan';
    return 'run';
  }
  function notify(){root.document?.dispatchEvent(new Event('assistant-guide-changed'));}
  function enable(value){on=value===true;root.EfantasPlatform?.preferences?.set('assistant-guide-enabled',on);note='';noteKey='';notify();}
  function configured(){return root.EfantasLLMSetup?.snapshot?.().routing?.chat?.configured===true;}
  function render(snapshot){
    if(!on)return '';
    const stage=next(snapshot,configured()),row=steps[stage]||[tr('assistant_path.waiting_title',"Waiting for the outcome"),'',''];
    const waiting=stage==='waiting',title=steps[stage]?tr('assistant_path.step.'+stage+'.title',row[0]):row[0],help=steps[stage]?tr('assistant_path.step.'+stage+'.help',row[2]):row[2],notice=noteKey?tr(noteKey,note):note;
    return '<section id="assistant-guide" class="assistant-guide" data-key="assistant-guide" aria-label="'+esc(tr('assistant_path.aria',"Step guide for a new analysis"))+'"><div><span class="eyebrow">'+esc(tr('assistant_path.eyebrow',"Step guide"))+'</span><h2>'+esc(title)+'</h2><p>'+esc(waiting?tr('assistant_path.waiting_help',"Wait for processing to finish. Check progress in Activity."):help)+'</p></div><div class="assistant-guide-actions">'+(!waiting?'<button type="button" class="button primary" data-guide-step="'+esc(stage)+'">'+(stage==='llm'?tr('assistant_path.connect',"Connect an LLM"):tr('assistant_path.next',"Next step"))+'</button>':'<a class="button secondary-button" href="#activity">'+esc(tr('assistant_path.activity',"View current activity"))+'</a>')+'<button type="button" class="button secondary-button" data-guide-ask>'+esc(tr('assistant_path.ask',"Ask the LLM about this step"))+'</button>'+(stage==='llm'?'<button type="button" class="button secondary-button" data-guide-skip>'+esc(tr('assistant_path.later',"Connect later"))+'</button>':'')+'<button type="button" class="button secondary-button" data-guide-toggle>'+esc(tr('assistant_path.close',"Close guidance"))+'</button></div>'+(!configured()?'<p class="assistant-guide-note">'+esc(tr('assistant_path.basic_note',"This is the app’s basic guidance. Connect an external API to chat with an LLM. The server’s local LLM can interpret analysis requests."))+'</p>':'')+(notice?'<p class="assistant-guide-note" role="status">'+esc(notice)+'</p>':'')+'</section>';
  }
  function reveal(step){
    if(!Object.hasOwn(steps,step))return 'unavailable';
    const app=root.EfantasDesktop;
    if(!app?.photoTasks)return 'unavailable';
    if(root.document.querySelector('dialog[open]'))return 'blocked';
    if(step==='llm'){root.EfantasPlatform.assistantApi?.openSettings?.();return 'guided';}
    // Device connection opens with its permission step in view (reconnect this device, or choose permissions).
    if(step==='permission'&&typeof root.EfantasConnections?.focusPermission==='function'){root.EfantasConnections.focusPermission();return 'guided';}
    root.location.hash=steps[step][1];
    const section={input:'input',request:'request',interpret:'request','review-task':'interpretation',plan:'plan','review-plan':'plan',run:'run'}[step];
    if(section)app.photoTasks.revealSection?.(section);
    root.setTimeout(()=>{
      const selector={input:'[data-photo-action="choose-input"],[data-photo-action="choose-image"]',request:'#photo-request-text',interpret:'[data-photo-action="submit-text"]','review-task':'#photo-confirm-task',plan:'#photo-plan','review-plan':'#photo-plan',run:'[data-photo-action="start-run"]',results:'#photo-result'}[step];
      const target=selector&&root.document.querySelector(selector);
      root.EfantasPaneNavigation?.reveal(target,{block:'center'});
      target?.focus?.({preventScroll:true});
    },60);
    return 'guided';
  }
  function applyProposal(proposal){
    if(!Object.hasOwn(steps,proposal?.step))return 'unavailable';
    const s=root.EfantasDesktop?.photoTasks?.snapshot?.();
    if(!s)return 'unavailable';
    const current=binding(s),expected=proposal.binding;
    if(!expected||Object.keys(current).some(k=>(expected[k]??(k==='plan_revision'?null:''))!==current[k])){noteKey='assistant_path.binding_changed';note=sourceCopy("assistant_path.binding_changed","The task has changed. Review its current state before asking again.");notify();return 'blocked';}
    on=true;noteKey='';note=typeof proposal.reason==='string'?proposal.reason.slice(0,1000):'';
    notify();return reveal(proposal.step);
  }
  function ask(){
    const app=root.EfantasDesktop,snapshot=app?.photoTasks?.snapshot?.();
    const stage=next(snapshot,configured()),title=steps[stage]?tr('assistant_path.step.'+stage+'.title',steps[stage][0]):tr('assistant_path.processing',"In progress");
    if(!configured()){root.EfantasPlatform.assistantApi?.openSettings?.();return;}
    const panel=root.document.querySelector('#assistant-panel');
    if(panel?.hidden)root.document.querySelector('#assistant-toggle')?.click();
    const input=root.document.querySelector('#assistant-input');
    if(input&&!input.value.trim()){input.value=tr('assistant_path.question',"Guide me from connection to analysis results. The current step is \"{title}\". Check the task state and explain the next action and why it is needed.",{title});input.dispatchEvent?.(new root.Event('input',{bubbles:true}));}
    input?.focus();
    noteKey='assistant_path.ask_note';note=sourceCopy("assistant_path.ask_note","Review the question before sending it. A summary of the current analysis state is sent to the selected LLM with it.");notify();
  }
  root.document?.addEventListener('click',event=>{
    if(event.target.closest('[data-guide-toggle]')){enable(!on);return;}
    const step=event.target.closest('[data-guide-step]')?.dataset.guideStep;
    if(step){reveal(step);return;}
    if(event.target.closest('[data-guide-skip]')){skipLlm=true;notify();return;}
    if(event.target.closest('[data-guide-ask]'))ask();
  });
  const title=step=>Object.hasOwn(steps,step)?tr('assistant_path.step.'+step+'.title',steps[step][0]):'';
  root.EfantasAssistantGuide={render,next,binding,applyProposal,enabled:()=>on,enable,title,reveal};
  root.EfantasPlatform?.ready?.then(()=>{if(mounted)return;mounted=true;on=root.EfantasPlatform.preferences.get('assistant-guide-enabled',false)===true;notify();});
})(globalThis);
