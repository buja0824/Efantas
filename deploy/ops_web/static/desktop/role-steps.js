/* Role-specific navigation and diagnostics. Selecting a step never submits a command. */
(function(root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('role_steps.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const copy=v=>JSON.parse(JSON.stringify(v));
  // label, purpose, destination (a local panel selector or an existing route).
  const catalog={
    input:[sourceCopy("analysis.step.input","Choose input"),sourceCopy("role_steps.step.input.hint","Choose a photo, video, or capture source supported by the server."),'[data-photo-section="input"]'],
    ask:[sourceCopy("analysis.step.request","Write request"),sourceCopy("role_steps.step.ask.hint","Enter the target and conditions, then request interpretation."),'[data-photo-section="request"]'],
    confirmTask:[sourceCopy("analysis.step.confirm","Review request"),sourceCopy("role_steps.step.confirmTask.hint","Review the targets, conditions, counting method, and supported scope."),'[data-photo-section="interpretation"]'],
    confirmPlan:[sourceCopy("analysis.step.plan","Review plan"),sourceCopy("role_steps.step.confirmPlan.hint","Review the blocks, models, and readiness. Approve the plan again after changes."),'[data-photo-section="plan"]'],
    runAnalysis:[sourceCopy("analysis.view.compose","Start analysis"),sourceCopy("p2.shell.role_steps.af649b556b","Start analysis with the reviewed plan. Selecting this step does not start analysis."),'[data-photo-section="run"]'],
    runState:[sourceCopy("role_steps.step.runState.label","Block execution status"),sourceCopy("role_steps.step.runState.hint","Review the current run ID, block states, and unresolved commands."),'[data-photo-section="run"]'],
    capture:[sourceCopy("role_steps.step.capture.label","Manage capture"),sourceCopy("role_steps.step.capture.hint","Review screen or camera capture status and start or stop controls. Stopping capture and cancelling analysis are separate actions."),'[data-photo-section="sessions"]'],
    runEvidence:[sourceCopy("role_steps.step.runEvidence.label","Results and evidence"),sourceCopy("role_steps.step.runEvidence.hint","Review evidence and distinguish complete results, partial results, and unresolved findings."),'[data-photo-section="results"]'],
    runHistory:[sourceCopy("role_steps.step.runHistory.label","Choose a past run"),sourceCopy("role_steps.step.runHistory.hint","Choose a run saved on the server to review its results again."),'[data-photo-section="history"]'],
    commonModels:[sourceCopy("role_steps.step.commonModels.label","Prepare analysis models"),sourceCopy("role_steps.step.commonModels.hint","Review model readiness for common analysis and the effect of removing a model."),'[id="task-extensions-panel"]'],
    compareRun:[sourceCopy("role_steps.step.compareRun.label","Record in experiment"),sourceCopy("role_steps.step.compareRun.hint","Record and compare the conditions and observations of the current common analysis run in the experiment notebook."),'#experiments'],
    choose:[sourceCopy("role_steps.step.choose.label","Choose domain"),sourceCopy("role_steps.step.choose.hint","Choose a domain for the target. It will be used for the next search request."),'[data-key="domain-draft"]'],
    contract:[sourceCopy("role_steps.step.contract.label","Targets and relations"),sourceCopy("role_steps.step.contract.hint","Review target IDs, detection classes, attribute groups, and the subject and object of each relation."),'[data-key="domain-detail"]'],
    interpretation:[sourceCopy("role_steps.step.interpretation.label","Interpretation and scope"),sourceCopy("role_steps.step.interpretation.hint","Review the supported conditions and limitations of the search. Editing domain definitions and viewing raw compiled output are not supported yet."),'#search'],
    browse:[sourceCopy("role_steps.step.browse.label","Find models"),sourceCopy("role_steps.step.browse.hint","Review model cards for the target and intended task."),'[data-key="model-tools"]'],
    register:[sourceCopy("role_steps.step.register.label","Register card"),sourceCopy("role_steps.step.register.hint","Review existing cards and required engine details, then draft a registration."),'.model-registration'],
    adapter:[sourceCopy("role_steps.step.adapter.label","Roles and adapters"),sourceCopy("role_steps.step.adapter.hint","Review adapters that connect model families to the runner and their supported roles."),'.model-extensions'],
    requirements:[sourceCopy("role_steps.step.requirements.label","Input, output, and engine requirements"),sourceCopy("role_steps.step.requirements.hint","Review adapter requirements and card limitations provided by the server. Tensor schemas and preprocessing specifications are not provided."),'.model-detail'],
    limits:[sourceCopy("role_steps.step.limits.label","Supported scope"),sourceCopy("role_steps.step.limits.hint","Review supported targets, the license, and known limitations before choosing a model."),'.model-detail'],
    chain:[sourceCopy("role_steps.step.chain.label","Review blocks and configuration"),sourceCopy("role_steps.step.chain.hint","Review the block configuration, execution start records, and details of the selected model."),'.layer-graph, [data-key="chain-summary"]'],
    parameters:[sourceCopy("role_steps.step.parameters.label","Detailed parameters"),sourceCopy("role_steps.step.parameters.hint","Select a block. Developers can review inputs, outputs, and engines; researchers can review settings and execution conditions for comparison."),'.lg-inspector'],
    edit:[sourceCopy("role_steps.step.edit.label","Add or replace stages"),sourceCopy("role_steps.step.edit.hint","Add or replace models in the model library. Adjust existing stages in the editor below."),'.chain-editor'],
    when:[sourceCopy("role_steps.step.when.label","Execution conditions"),sourceCopy("role_steps.step.when.hint","Review unconditional and conditional stages. An enabled setting does not mean a stage is running."),'.lg-flow, .chain-layer'],
    diff:[sourceCopy("role_steps.step.diff.label","Compare changes"),sourceCopy("role_steps.step.diff.hint","Save the current stored chain as a baseline, then compare it with a newly retrieved chain."),'.layer-graph, [data-key="chain-summary"]'],
    requested:[sourceCopy("role_steps.step.requested.label","Requested configuration"),sourceCopy("role_steps.step.requested.hint","Review the settings and revision requested by this PC."),'.config-stages'],
    stored:[sourceCopy("role_steps.step.stored.label","Configuration stored on device"),sourceCopy("role_steps.step.stored.hint","Check whether server records match the configuration read from the device."),'.config-stages'],
    runner:[sourceCopy("workflow.jump.execution","View run status"),sourceCopy("role_steps.step.runner.hint","Check whether execution used the saved settings. Saving settings does not apply them immediately to a running process."),'.config-comparison'],
    revert:[sourceCopy("role_steps.step.revert.label","Restore a previous configuration"),sourceCopy("role_steps.step.revert.hint","Review the restore candidate and changes, then apply them in the existing confirmation dialog."),'.config-history'],
    request:[sourceCopy("role_steps.step.request.label","Prepare request"),sourceCopy("role_steps.step.request.hint","Enter the target and conditions in one sentence."),'#progress'],
    plan:[sourceCopy("role_steps.step.plan.label","Execution plan"),sourceCopy("role_steps.step.plan.hint","Review the models, domain, and chain selected during automatic preparation."),'#progress'],
    command:[sourceCopy("role_steps.step.command.label","Request outcome"),sourceCopy("role_steps.step.command.hint","Check whether the request was accepted and completed. Command IDs and search generations distinguish executions."),'#progress'],
    watch:[sourceCopy("role_steps.step.watch.label","Live video"),sourceCopy("role_steps.step.watch.hint","Choose a camera and review detection boxes and reception status."),'.monitor-panel'],
    timing:[sourceCopy("role_steps.step.timing.label","Processing time and device status"),sourceCopy("role_steps.step.timing.hint","Review processing times by stage and the age of the last frame. End-to-end traces are not provided yet."),'.monitor-panel'],
    health:[sourceCopy("role_steps.step.health.label","Errors and execution status"),sourceCopy("role_steps.step.health.hint","Review device status and detailed records of failed tasks."),'#tasks'],
    evidence:[sourceCopy("role_steps.step.evidence.label","Reports and sources"),sourceCopy("role_steps.step.evidence.hint","Review report times, query IDs, cameras, and the meaning of model scores."),'.results-layout'],
    review:[sourceCopy("role_steps.step.review.label","Review and feedback"),sourceCopy("role_steps.step.review.hint","Review a scene and use the review marker or available feedback controls."),'.result-detail'],
    export:[sourceCopy("role_steps.step.export.label","Share reproduction data"),sourceCopy("role_steps.step.export.hint","Save report JSON or record the current configuration and observations in the experiment notebook."),'#experiments'],
    question:[sourceCopy("role_steps.step.question.label","Experiment question"),sourceCopy("role_steps.step.question.hint","Define the comparison goal and conditions to change, then record the current conditions as a baseline."),'#experiments'],
    baseline:[sourceCopy("role_steps.step.baseline.label","Baseline conditions"),sourceCopy("role_steps.step.baseline.hint","Save the current request, domain, models, and chain as the baseline before changes."),'#experiments'],
    variant:[sourceCopy("role_steps.step.variant.label","Variant conditions"),sourceCopy("role_steps.step.variant.hint","Duplicate the baseline, then plan the conditions and request to change."),'#experiments'],
    observe:[sourceCopy("role_steps.step.observe.label","Observe execution"),sourceCopy("role_steps.step.observe.hint","Record the current search generation and observed configuration under the selected conditions."),'#experiments'],
    compare:[sourceCopy("role_steps.step.compare.label","Compare baseline and variant"),sourceCopy("role_steps.step.compare.hint","Compare differences in matching observed fields and the observation notes."),'#experiments'],
    candidate:[sourceCopy("role_steps.step.candidate.label","Review candidate"),sourceCopy("role_steps.step.candidate.hint","Export the selected experiment, then review model cards and promotion candidates."),'#models'],
  };
  const definitions={
    beginner:{domains:['choose','contract'],models:['browse','limits'],chain:['chain','when'],configuration:['stored','runner'],search:['request','plan','command'],monitor:['watch','health'],results:['evidence','review','export']},
    general:{domains:['choose','contract'],models:['browse','limits','adapter'],chain:['chain','edit','diff'],configuration:['requested','stored','runner','revert'],search:['request','plan','command'],monitor:['watch','timing'],results:['evidence','review','export']},
    developer:{domains:['choose','contract','interpretation'],models:['register','adapter','requirements','limits'],chain:['chain','parameters','edit','when','diff'],configuration:['requested','stored','runner','revert'],search:['request','plan','command'],monitor:['watch','timing','health'],results:['evidence','observe','export']},
    researcher:{domains:['question','choose','contract'],models:['baseline','browse','variant','limits'],chain:['chain','parameters','baseline','edit','when','diff'],configuration:['requested','stored','runner','baseline'],search:['request','plan','command','observe'],monitor:['watch','timing','observe'],results:['evidence','compare','export','candidate']},
  };
  for(const [mode,definition] of Object.entries(definitions)) {
    definition['photo-tasks']=['input','ask','confirmTask','confirmPlan','runAnalysis'];
    definition.activity=['runState','capture'];
    definition['analysis-results']=['runHistory','runEvidence',...(['developer','researcher'].includes(mode)?['compareRun']:[])];
    definition['task-models']=['commonModels'];
  }
  function steps(mode,route){return (definitions[mode]?.[route]||[]).map(id=>({id,label:tr('step.'+id+'.label',catalog[id][0]),hint:tr('step.'+id+'.hint',catalog[id][1]),target:catalog[id][2]}));}
  function observedStep(photo={},route='photo-tasks') {
    if(route==='photo-tasks') {
      const stages={input:'input',request:'ask',confirm:'confirmTask',plan:'confirmPlan',execute:'runAnalysis'};
      const stage=photo.current_stage||({input:'input',request:'request',clarification:'confirm',confirm:'confirm',planning:'plan',plan:'plan',running:'execute',result:'execute'}[photo.phase]);
      return stages[stage]||'input';
    }
    if(route==='activity')return 'runState';
    if(route==='analysis-results')return photo.run?'runEvidence':'runHistory';
    if(route==='task-models')return 'commonModels';
    return null;
  }
  function createStore(preferences) {
    const key='role-substeps-v1';let saved=preferences.get(key,{});if(!saved||typeof saved!=='object'||Array.isArray(saved))saved={};
    return {selected(mode,route){const ids=steps(mode,route).map(s=>s.id);return ids.includes(saved[mode+':'+route])?saved[mode+':'+route]:ids[0];},
      select(mode,route,id){if(!steps(mode,route).some(s=>s.id===id))return false;saved={...saved,[mode+':'+route]:id};preferences.set(key,saved);return true;}};
  }
  const show=v=>v==null||v===''?tr("no_information","Unavailable"):typeof v==='object'?JSON.stringify(v):String(v);
  const facts=rows=>'<dl class="operation-facts">'+rows.map(([k,v])=>'<dt data-help-label>'+esc(k)+'</dt><dd>'+esc(show(v))+'</dd>').join('')+'</dl>';
  function diagnostics(id,context) {
    const {models:m,configuration:c,domains:d,state:s}=context;
    if(['adapter','requirements','limits'].includes(id)) {
      const card=m?.value?.cards.find(x=>x.id===m.selected);
      const adapter=m?.value?.adapters?.supported?.find(a=>a.id===(card?.extensions?.adapter||card?.family));
      return facts([[tr("fact.model","Selected model"),card?.id],[tr("fact.family","Model family"),card?.family],[tr("fact.task","Card task"),card?.task],[tr("fact.adapter","Adapter"),adapter?.id||card?.extensions?.adapter],[tr("fact.roles","Supported roles"),adapter?.roles],[tr("fact.needs","Required configuration"),adapter?.needs],[tr("fact.adapters_status","Adapter catalog status"),m?.value?.adapters?.status],[tr("fact.tensor","Input/output tensor specification"),tr("server_information_unavailable","Server information unavailable")]]);
    }
    if(id==='contract') {
      const domain=d?.value?.domains.find(x=>x.id===d.inspected)||d?.value?.domains.find(x=>x.id===d.selected?.id);
      return facts([[tr("fact.domain","Selected domain"),domain?domain.id+' · '+domain.version:null],[tr("fact.targets","Target IDs"),domain?.targets.map(x=>x.id)],[tr("fact.relations","Relations"),domain?.relations.map(x=>x.id+': '+x.subject+' → '+x.object)]]);
    }
    if(['requested','stored','runner'].includes(id))return facts([[tr("fact.requested_revision","Requested configuration revision"),c?.value?.requested.revision],[tr("fact.device_revision","Device configuration revision"),c?.value?.device.revision],[tr("fact.runner_revision","Runner configuration revision"),c?.value?.runner.revision],[tr("fact.observed_at","Execution status observed at"),c?.value?.runner.observedAt],[tr("fact.runner_state","Runner state"),c?.value?.runner.state]]);
    if(id==='command') {
      const commands=[...new Map((context.commands||[]).filter(x=>x?.command_id||x?.outcome&&x.outcome!=='idle').map(x=>[x.command_id||x.action,x])).values()];
      return facts([[tr("fact.query","Current query"),s?.task?.id],[tr("fact.generation","Search generation"),s?.searchGeneration],...commands.flatMap(x=>[[x.action||tr("fact.command","Command"),x.command_id||tr("command_id_pending","ID not assigned yet")],[tr("fact.outcome","Outcome"),x.outcome]])]);
    }
    if(id==='timing') {
      const monitor=context.monitor,p=monitor?.cams?.[monitor.camera]?.pipeline;
      const metric=(value,unit)=>typeof value==='number'&&Number.isFinite(value)&&value>=0?value.toFixed(1)+' '+unit:null;
      return facts([[tr("fact.camera","Camera"),monitor?.camera],[tr("fact.retrieval","Retrieval status"),monitor?.status],[tr("fact.detection_time","Detection time"),metric(p?.ms_a,'ms')],[tr("fact.matcher_time","Attribute matcher time"),metric(p?.ms_clip,'ms')],[tr("fact.verifier_time","Verification time"),metric(p?.ms_verify,'ms')],[tr("fact.throughput","Inference throughput"),metric(p?.fps,'FPS')],[tr("fact.frame_age","Frame age"),metric(monitor?.cams?.[monitor.camera]?.frame_age,tr("unit.seconds","s"))]])+'<p class="field-help">'+esc(tr("timing_note","These are the last values received for the selected camera. Stage times do not add up to end-to-end latency. Old frames do not represent current execution performance."))+'</p>';
    }
    return '';
  }
  function create(preferences,origin,getContext,redraw) {
    const store=createStore(preferences),key='role-chain-baseline:'+encodeURIComponent(origin||'unconnected');
    let baseline=preferences.get(key,null),message='';
    const statusMessages={select_model:sourceCopy("role_steps.status.select_model","Select a model in the model list or a block first."),missing_target:sourceCopy("role_steps.status.missing_target","This item is not available on the current screen. Check that server retrieval is complete and the required model and video are selected."),refresh_chain:sourceCopy("role_steps.status.refresh_chain","Retrieve the latest chain, then select again."),baseline_saved:sourceCopy("role_steps.status.baseline_saved","Saved the chain as the baseline before changes."),baseline_failed:sourceCopy("role_steps.status.baseline_failed","Could not save the baseline. The previous baseline is retained.")};
    const foldKey='role-navigation-folds-v1';
    let folds=preferences.get(foldKey,{});
    if(!folds||typeof folds!=='object'||Array.isArray(folds))folds={};
    const expanded=(area,mode,route,current)=>folds[area+':'+mode+':'+route]??route===current;
    function outline(area,mode,route,current,photo=getContext().photo) {
      const items=steps(mode,route);if(!items.length)return '';
      const open=expanded(area,mode,route,current),selected=observedStep(photo,route)||store.selected(mode,route),id='role-outline-'+area+'-'+route;
      return '<button type="button" class="role-fold" data-role-fold="'+area+'" data-mode="'+mode+'" data-step-route="'+route+'" aria-expanded="'+open+'" aria-controls="'+id+'" aria-label="'+esc(tr(open?'collapse':'expand',open?sourceCopy("role_steps.collapse","Collapse detailed steps for {route}"):sourceCopy("role_steps.expand","Expand detailed steps for {route}"),{route:root.EfantasWorkspace.label(route)}))+'">'+(open?'▾':'▸')+'<span>'+esc(tr('count',"Detailed steps: {count}",{count:items.length}))+'</span></button>'
        +'<ol id="'+id+'" class="role-outline"'+(open?'':' hidden')+'>'+items.map((item,i)=>'<li><button type="button" data-role-step="'+item.id+'" data-mode="'+mode+'" data-step-route="'+route+'" aria-pressed="'+(selected===item.id)+'"'+(route===current&&selected===item.id?' aria-current="step"':'')+'><span>'+(i+1)+'. '+esc(item.label)+'</span><small>'+esc(item.hint)+'</small></button></li>').join('')+'</ol>';
    }
    function syncSidebar(nav,mode,current,photo) {
      for(const link of nav.querySelectorAll('a[data-route]')) {
        const route=link.dataset.route;
        let group=link.closest('.role-nav-group');
        if(!group) {group=document.createElement('div');group.className='role-nav-group';link.replaceWith(group);group.append(link);}
        group.hidden=link.hidden;
        let holder=group.querySelector('.role-nav-children');
        if(!holder){holder=document.createElement('div');holder.className='role-nav-children';group.append(holder);}
        const html=outline('sidebar',mode,route,current,photo);
        if(holder._html!==html){holder._html=html;holder.innerHTML=html;}
      }
    }
    if(!baseline||!Array.isArray(baseline.layers)||typeof baseline.at!=='string')baseline=null;
    const main=document.querySelector('#main');
    const layers=()=>getContext().models?.value?.layers;
    const canPin=()=>getContext().state?.connected&&getContext().models?.status==='ready'&&Array.isArray(layers())&&Date.now()-Date.parse(getContext().models.updatedAt)>=0&&Date.now()-Date.parse(getContext().models.updatedAt)<60000;
    const normalized=()=>layers().map(l=>({name:l.name,card:l.cardId,model:l.model,role:l.role,enabled:l.enabled,when:l.when,base:l.base,targets:l.targets}));
    function render(mode,route) {
      const items=steps(mode,route);if(!items.length||Object.hasOwn(root.EfantasWorkspace?.photoViews||{},route))return '';
      const selected=store.selected(mode,route),item=items.find(x=>x.id===selected),context=getContext();
      let extra=['developer','researcher'].includes(mode)||selected==='timing'?diagnostics(selected,context):'';
      if(selected==='edit')extra+='<p><a href="#models">'+esc(tr('review_models',"Review adding or replacing models"))+' →</a></p>';
      if(selected==='diff') {
        const rows=baseline&&layers()?root.EfantasExperiments.differences(baseline.layers,normalized()):[];
        extra='<p>'+esc(tr('baseline_label',"Comparison baseline"))+': '+esc(baseline?.at||tr('baseline_unset',"Not saved yet"))+'</p><button class="button secondary-button" data-role-pin'+(canPin()?'':' disabled')+'>'+esc(tr('pin_chain',"Use the current stored chain as baseline"))+'</button>'
          +(baseline&&layers()?'<p>'+esc(canPin()?tr('compare_fresh',"Comparing with the latest retrieval"):tr('compare_stale',"Comparing with the last received values, which are not current."))+'</p>'+(rows.length?'<pre class="role-diff">'+esc(JSON.stringify(rows,null,2))+'</pre>':'<p>'+esc(tr('chain_same',"The received chain matches the baseline."))+'</p>'):'');
      }
      return '<section class="panel role-substeps" data-key="role-substeps" aria-label="'+esc(tr('section_aria',"Detailed steps by user type"))+'"><div class="section-heading"><h2>'+esc(tr('section_title',"Tasks for this stage"))+'</h2><span class="badge">'+esc(tr('section_badge',"Select a task to open it"))+'</span></div>'
        +'<nav class="role-step-list" aria-label="'+esc(tr('steps_aria',"Detailed steps"))+'">'+items.map((s,i)=>'<button id="role-step-'+s.id+'" class="button secondary-button" data-role-step="'+s.id+'" data-mode="'+mode+'" data-step-route="'+route+'" aria-pressed="'+(s.id===selected)+'"'+(s.id===selected?' aria-current="step"':'')+'>'+(i+1)+'. '+esc(s.label)+'</button>').join('')+'</nav>'
        +'<div class="role-step-detail" data-key="role-detail-'+selected+'"><h3 data-help-label>'+esc(item.label)+'</h3><p>'+esc(item.hint)+'</p>'+extra
        +'<button class="button secondary-button" data-role-target="'+esc(item.target)+'">'+esc(tr('go_to_work',"Go to this task"))+' →</button><p class="field-help">'+esc(tr('navigation_note',"Opening a screen does not mark a task as complete. Check actual work in Progress."))+'</p></div><p role="status">'+esc(message?tr('status.'+message,statusMessages[message]):'')+'</p></section>';
    }
    function visit(item,route){
      const flowSteps={request:'request',plan:'start',command:'working',interpretation:'interpretation'};
      if(!Object.hasOwn(root.EfantasWorkspace?.photoViews||{},route)&&flowSteps[item.id]&&root.EfantasDesktop?.flow){root.EfantasDesktop.flow.openSection(flowSteps[item.id]);return;}
      if(item.target.startsWith('#')){root.location.hash=item.target;return;}
      if(root.location.hash!=='#'+route)root.location.hash=route;
      root.requestAnimationFrame(()=>root.requestAnimationFrame(()=>{
        const section=item.target.match(/data-photo-section="([^"]+)"/);
        if(section)root.EfantasDesktop?.photoTasks?.revealSection?.(section[1]);
        const panel=main.querySelector(item.target);
        if(panel){
          for(let el=panel;el&&el!==main;el=el.parentElement)if(el.tagName==='DETAILS')el.open=true;
          main.querySelectorAll('[data-role-focus]').forEach(el=>{el.removeAttribute('data-role-focus');el.removeAttribute('tabindex');});
          panel.setAttribute('data-role-focus','true');panel.setAttribute('tabindex','-1');
          root.EfantasPaneNavigation?.reveal(panel,{block:'start'});panel.focus({preventScroll:true});
        }else{
          message=['adapter','requirements','limits','parameters'].includes(item.id)?'select_model':'missing_target';
          redraw();root.EfantasPaneNavigation?.reveal(main.querySelector('.role-substeps'),{block:'start'});
        }
      }));
    }
    function click(e) {
      const el=e.target.closest('[data-role-step],[data-role-target],[data-role-pin],[data-role-fold]');if(!el||el.disabled)return;
      message='';
      if(el.hasAttribute('data-role-fold')) {
        folds={...folds,[el.dataset.roleFold+':'+el.dataset.mode+':'+el.dataset.stepRoute]:el.getAttribute('aria-expanded')!=='true'};
        preferences.set(foldKey,folds);redraw();
        document.querySelector('[data-role-fold="'+el.dataset.roleFold+'"][data-step-route="'+el.dataset.stepRoute+'"]')?.focus({preventScroll:true});
      }
      if(el.hasAttribute('data-role-step')){
        store.select(el.dataset.mode,el.dataset.stepRoute,el.dataset.roleStep);
        const item=steps(el.dataset.mode,el.dataset.stepRoute).find(s=>s.id===el.dataset.roleStep);
        redraw();if(item)visit(item,el.dataset.stepRoute);
      }
      if(el.hasAttribute('data-role-pin')) {
        if(!canPin()){message='refresh_chain';redraw();return;}
        const next={at:new Date().toISOString(),layers:copy(normalized())};
        try{preferences.setStored(key,next);baseline=next;message='baseline_saved';}catch(_){message='baseline_failed';}redraw();
      }
      if(el.dataset.roleTarget){const selected=document.querySelector('#main [data-role-step][aria-pressed=true]');if(selected){const item=steps(selected.dataset.mode,selected.dataset.stepRoute).find(s=>s.id===selected.dataset.roleStep);if(item)visit(item,selected.dataset.stepRoute);}}
    }
    document.addEventListener('click',click);
    return {store,render,outline,syncSidebar,destroy(){document.removeEventListener('click',click);}};
  }
  const api={steps,observedStep,createStore,diagnostics,create};root.EfantasRoleSteps=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
