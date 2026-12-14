/* Start roadmap: the steps from a server connection to the start of an analysis, read from states the app already holds
   (the analysis panel's snapshot and the preparation list). Read-only: a link only opens the screen where a step is done;
   nothing here starts, approves, downloads or installs anything. */
(function(root){
  'use strict';
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fill=(text,values)=>String(text).replace(/\{([a-zA-Z0-9_]+)\}/g,(all,k)=>Object.hasOwn(values,k)?String(values[k]):all);
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('roadmap.'+key,values,fallback)??fill(fallback,values);
  const object=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{};
  const array=v=>Array.isArray(v)?v:[];
  const order=['connect','model','llm','input','request','interpretation','plan'];
  const stages=['input','request','confirm','plan','execute'];
  const liveRuns=new Set(['queued','preparing','running','cancelling']);
  const titles={connect:"Connect a server",model:"Prepare the analysis model",llm:"Prepare the LLM",input:"Choose an input",request:"Write the request",interpretation:"Check the interpretation",plan:"Check the plan"};
  const helps={connect:"An analysis server on this PC or another device",model:"The detector that finds objects in a scene",llm:"Turns a request into analysis conditions: a local LLM or an external API",
    input:"A photo, video, camera or screen",request:"What to find, check or count",interpretation:"The target and conditions read from the request",plan:"The models and blocks that will run"};
  const stateNames={done:"Done",todo:"Needed",checking:"Checking",unknown:"Not checked",skipped:"Not needed now"};
  const details={connect:"Choose a server on this PC or another device.",permission:"Analysis requests are turned off for this connection.",unsupported:"This server does not support analysis. Update the server.",
    after_connect:"Checked after a server is connected.",unreadable:"Could not read the status. Check again.",missing:"Still needed: {items}",
    llm:"Connect a local LLM or an external API. The request form works without one.",llm_skipped:"This request has already been interpreted.",
    input:"Choose what to analyze.",request:"Describe what to find, then ask for the interpretation.",clarification:"Answer the follow-up question.",changed:"The request changed. Interpret it again.",
    interpretation:"Check the target and conditions.",plan:"Check the models and blocks, then confirm the plan.",plan_setup:"Prepare the models this plan needs.",plan_unsupported:"This plan cannot run. Check the request."};
  // Feature library ids (feature-hub.js): each opens the screen and section where the step is done; the href is the plain fallback.
  const targets={connect:['page-connections','connections'],model:['preparation-status','preparation'],llm:['llm-setup','settings'],input:['photo-input','photo-tasks'],
    request:['photo-request','photo-tasks'],interpretation:['photo-confirm','photo-tasks'],plan:['photo-plan','photo-tasks'],start:['photo-execute','photo-tasks'],
    progress:['photo-run','activity'],results:['photo-results','analysis-results']};
  const check='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>';
  const flag='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 21V4m0 1h12l-2.5 4L17 13H5"/></svg>';

  // Accepts the analysis panel's assistantSnapshot() ({state,current_stage,draft}) or its bare state.
  const photoState=photo=>object(object(photo).state||photo);
  function stageOf(photo){
    const value=object(photo),p=photoState(photo),d=object(value.draft);
    if(stages.includes(value.current_stage))return value.current_stage;
    if(!p.input)return 'input';
    if(!p.task||p.clarification||d.changed)return 'request';
    if(!p.task_confirmed||d.warningReviewRequired)return 'confirm';
    if(!p.plan||p.plan_confirmed===false)return 'plan';
    return 'execute';
  }
  const step=(id,state,detail=null,values={},extra={})=>({id,state,required:true,detail,values,...extra});
  function connectStep(p){
    if(p.connection==='ready'&&p.supported===true)return p.write_allowed===false?step('connect','todo','permission'):step('connect','done');
    if(p.connection==='ready'&&p.supported===false)return step('connect','todo','unsupported');
    if(p.connection==='checking'||p.connection==='ready')return step('connect','checking');
    return step('connect','todo','connect');
  }
  function modelStep(p,prep){
    if(prep.status==='ready'){
      const items=array(prep.items).map(object),required=items.filter(row=>row.required===true);
      const optional=items.filter(row=>row.required===false&&row.id!=='llm'),extra={optionalModels:{ready:optional.filter(row=>row.state==='ready').length,total:optional.length}};
      if(!required.length)return step('model','unknown','unreadable',{},extra);
      const missing=required.filter(row=>row.state!=='ready');
      return missing.length?step('model','todo','missing',{items:missing.map(row=>String(row.title||row.id)).join(', ')},extra):step('model','done',null,{},extra);
    }
    if(prep.status==='loading')return step('model','checking');
    // A plan the server marked ready already had its required models.
    if(object(object(p.plan).readiness).state==='ready')return step('model','done');
    return p.connection==='ready'?step('model','unknown','unreadable'):step('model','unknown','after_connect');
  }
  // true / false / null (unknown). The preparation list's llm item first, then the server's declared interpretation paths.
  function llmReady(p,prep){
    if(prep.status==='ready'){const item=array(prep.items).map(object).find(row=>row.id==='llm');if(item)return item.state==='ready';}
    const caps=p.capabilities;
    if(p.connection!=='ready'||!caps||typeof caps!=='object'||Array.isArray(caps))return null;
    // Like the analysis panel: a server that declares no interpretation profiles uses its default interpretation.
    if(caps.interpretation==null)return true;
    return Object.values(object(object(caps.interpretation).available)).some(value=>value===true);
  }
  function llmStep(p,prep){
    const ready=llmReady(p,prep);
    if(ready===true)return step('llm','done');
    // A request that is already interpreted (for example through the request form) needs no LLM now.
    if(p.task)return step('llm','skipped','llm_skipped');
    if(ready===false)return step('llm','todo','llm');
    if(prep.status==='loading'||p.connection==='checking')return step('llm','checking');
    return step('llm','unknown',p.connection==='ready'?'unreadable':'after_connect');
  }
  function planDetail(p){
    const readiness=object(object(p.plan).readiness).state;
    if(readiness==='needs_setup')return 'plan_setup';
    if(['unsupported','needs_clarification'].includes(readiness))return 'plan_unsupported';
    return 'plan';
  }
  function model(context={}){
    const photo=object(context.photo),p=photoState(photo),prep=object(context.preparation),d=object(photo.draft);
    const reached=stages.indexOf(stageOf(photo)),readiness=object(object(p.plan).readiness).state;
    const steps=[connectStep(p),modelStep(p,prep),llmStep(p,prep),
      reached>0?step('input','done'):step('input','todo','input'),
      reached>1?step('request','done'):step('request','todo',p.clarification?'clarification':d.changed?'changed':'request'),
      reached>2?step('interpretation','done'):step('interpretation','todo','interpretation'),
      reached>3&&readiness==='ready'?step('plan','done'):step('plan','todo',planDetail(p))];
    const pending=steps.filter(row=>row.required&&!['done','skipped'].includes(row.state));
    if(pending.length)pending[0].current=true;
    const run=object(p.run),plan=object(p.plan);
    const bound=!!run.plan_id&&run.plan_id===plan.plan_id&&run.plan_revision===plan.plan_revision;
    const final=liveRuns.has(run.state)?'running':pending.length?'locked':run.state==='succeeded'&&bound?'finished':'ready';
    return {steps,left:pending.length,ready:!pending.length,next:pending[0]?.id||null,final:{state:final}};
  }

  const title=id=>tr('step.'+id,titles[id]);
  const overallText=m=>m.ready?tr('overall.ready',"Ready to use"):m.left===1?tr('overall.left_one',"Setup needed (1 step left)"):tr('overall.left',"Setup needed ({count} steps left)",{count:m.left});
  const chip=state=>'<span class="roadmap-chip" data-state="'+esc(state)+'">'+esc(tr('state.'+state,stateNames[state]))+'</span>';
  function open(id,label,className,aria=''){
    const [feature,route]=targets[id];
    return '<a href="#'+route+'" data-feature-open="'+feature+'" class="'+className+'"'+(aria?' aria-label="'+esc(aria)+'"':'')+'>'+esc(label)+'</a>';
  }
  function stepItem(row,index){
    const name=title(row.id),optional=row.optionalModels;
    return '<li class="roadmap-step" data-key="roadmap-step-'+row.id+'" data-roadmap-step="'+row.id+'" data-state="'+row.state+'"'+(row.current?' aria-current="step"':'')+'>'
      +'<span class="roadmap-marker" aria-hidden="true">'+(row.state==='done'?check:String(index+1))+'</span>'
      +'<div class="roadmap-copy"><h3><span>'+esc(name)+'</span>'+chip(row.state)+(row.current?'<span class="roadmap-current">'+esc(tr('current',"Next step"))+'</span>':'')+'</h3>'
      +'<p class="roadmap-help">'+esc(tr('help.'+row.id,helps[row.id]))+'</p>'
      +(row.detail?'<p class="roadmap-detail">'+esc(tr('detail.'+row.detail,details[row.detail],row.values))+'</p>':'')
      +(optional&&optional.total>0?'<p class="roadmap-extra"><span class="roadmap-chip" data-state="optional">'+esc(tr('optional',"Optional"))+'</span>'+esc(tr('detail.optional_models',"Optional models: {ready} of {total} ready",optional))+'</p>':'')
      +'</div>'+open(row.id,tr('open',"Open"),row.current?'button primary roadmap-open':'button secondary-button roadmap-quiet roadmap-open',tr('open_aria',"Open the screen for {step}",{step:name}))+'</li>';
  }
  function finalItem(m){
    const state=m.final.state,text={ready:tr('final.ready',"You can start the analysis now."),locked:tr('final.locked',"Finish the steps above to start the analysis."),
      running:tr('final.running',"The analysis is running."),finished:tr('final.finished',"This plan has been analyzed. View the results or start again.")}[state];
    let actions='';
    if(state==='ready')actions=open('start',tr('final.start',"Go to analysis start"),'button primary');
    else if(state==='running')actions=open('progress',tr('final.progress',"View progress"),'button secondary-button');
    else if(state==='finished')actions=open('results',tr('final.results',"View results"),'button primary')+open('start',tr('final.start',"Go to analysis start"),'button secondary-button');
    else if(m.next)actions=open(m.next,tr('final.next',"Open the next step"),'button secondary-button');
    return '<li class="roadmap-step roadmap-final" data-key="roadmap-final" data-roadmap-step="start" data-state="'+state+'"'+(state==='ready'?' aria-current="step"':'')+'>'
      +'<span class="roadmap-marker" aria-hidden="true">'+flag+'</span>'
      +'<div class="roadmap-copy"><span class="eyebrow">'+esc(tr('final.eyebrow',"Final step"))+'</span><h3><span>'+esc(tr('final.title',"Start analysis"))+'</span></h3><p class="roadmap-final-text">'+esc(text)+'</p></div>'
      +'<div class="roadmap-final-actions">'+actions+'</div></li>';
  }
  function render(context={}){
    const m=model(context),p=photoState(context.photo),prep=object(context.preparation);
    const status=m.ready?tr('overall.ready_help',"All required steps are done."):tr('overall.next',"Next: {step}",{step:title(m.next)});
    // The preparation list's own refresh (first-setup.js handles data-first-setup clicks in #main); no new request type.
    const refresh=p.connection==='ready'?'<button type="button" class="button secondary-button" data-first-setup="refresh"'+(prep.status==='loading'?' disabled':'')+'>'+esc(tr('refresh',"Check again"))+'</button>':'';
    return '<div class="page-heading" data-key="heading"><div><div class="eyebrow">'+esc(tr('eyebrow',"Getting started"))+'</div><h1>'+esc(tr('title',"Start roadmap"))+'</h1><p>'+esc(tr('intro',"The steps needed before an analysis can start. Open a step to go to the screen where it is done."))+'</p></div></div>'
      +'<section class="panel roadmap-overall" data-key="roadmap-overall" data-ready="'+m.ready+'"><span class="roadmap-overall-mark" aria-hidden="true">'+(m.ready?check:flag)+'</span><div role="status" aria-live="polite"><h2>'+esc(overallText(m))+'</h2><p>'+esc(status)+'</p></div>'+refresh+'</section>'
      +'<ol class="roadmap-steps" data-key="roadmap-steps" aria-label="'+esc(tr('steps_aria',"Steps to start an analysis"))+'">'+m.steps.map(stepItem).join('')+finalItem(m)+'</ol>'
      +'<p class="roadmap-note">'+esc(tr('note',"This screen only shows status. An analysis starts only when you start it on the analysis screen."))+'</p>';
  }
  // A compact line for the home screen.
  function summary(context={}){
    const m=model(context);
    const dots=m.steps.map(row=>'<li data-state="'+row.state+'"></li>').join('')+'<li class="roadmap-dot-final" data-state="'+m.final.state+'"></li>';
    return '<section class="panel roadmap-summary" data-key="roadmap-summary" data-ready="'+m.ready+'"><div class="roadmap-summary-copy"><span class="eyebrow">'+esc(tr('summary.label',"Start roadmap"))+'</span><strong>'+esc(overallText(m))+'</strong>'
      +(m.ready?'':'<span>'+esc(tr('overall.next',"Next: {step}",{step:title(m.next)}))+'</span>')+'</div><ol class="roadmap-dots" aria-hidden="true">'+dots+'</ol><a class="button secondary-button" href="#roadmap">'+esc(tr('summary.open',"View roadmap"))+'</a></section>';
  }
  const api={model,render,summary,steps:[...order],targets:Object.freeze(Object.fromEntries(Object.entries(targets).map(([k,v])=>[k,Object.freeze([...v])])))};
  root.EfantasStartRoadmap=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
