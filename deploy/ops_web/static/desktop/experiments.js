/* Local research notebook. Snapshots are observations, never server run manifests. */
(function(root) {
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('experiments.'+key,values,fallback)??fallback;
  const copy = value => JSON.parse(JSON.stringify(value));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const text = (value, limit=1000) => typeof value === 'string' ? value.slice(0,limit) : typeof value === 'number' || typeof value === 'boolean' ? String(value) : null;
  const list = value => Array.isArray(value) ? value : [];
  const record = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  const identifier = value => typeof value==='string'&&/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value)?value:null;
  const modelIdentifier = value => typeof value==='string'&&value.length<=256&&/^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$/.test(value)&&!value.includes('://')&&!/^sk-/i.test(value)?value:null;
  const hash = value => typeof value==='string'&&/^[a-f0-9]{64}$/i.test(value)?value.toLowerCase():null;
  const taskStates = new Set(['queued','preparing','running','cancelling','succeeded','failed','cancelled','interrupted']);
  const taskKind = value => value?.kind==='task-analysis-observation';
  const photoOf = context => record(context?.photo?.state||context?.photo);
  const readTime = value => typeof value==='number'&&Number.isFinite(value)?value:typeof value==='string'?Date.parse(value):NaN;
  const safeNumber = value => typeof value==='number'&&Number.isFinite(value)&&Math.abs(value)<=1e12?value:null;
  const parameterNumbers = new Set(['score_min','iou_threshold','fps','max_samples','start_s','end_s','duration_s','max_gap_s','min_observations','min_score','min_confidence','present_min','absent_max','threshold','sample_fps','max_frames','stability_min']);
  const parameterBooleans = new Set(['deduplicate','class_agnostic','same_identity']);
  const parameterIds = new Set(['role_id','input_id','domain','domain_version']);
  const parameterEnums = {scope:new Set(['frame','unique_tracks','appearances']),target_type:new Set(['person','vehicle','object']),detector:new Set(['coco','open']),operator:new Set(['contains','equals','not_contains','matches','gt','gte','lt','lte','eq']),reference_rule:new Set(['max','centroid'])};
  const classes = new Set(['person','car','truck','bus','motorcycle','bicycle','dog','cat','bird','horse','sheep','cow','elephant','bear','zebra','giraffe','backpack','umbrella','handbag','tie','suitcase','bottle','cup','bowl','chair','couch','bed','dining table','toilet','tv','laptop','mouse','remote','keyboard','cell phone','book','clock','vase','scissors','teddy bear','toothbrush']);
  const metricNames = new Set(['precision','recall','accuracy','f1','support','tp','fp','fn','tn','total','passed','failed','unknown','samples','sample_count','true_count','false_count','unknown_count','precision_lower_bound','threshold','score_min','iou_threshold']);
  function modelRef(value) {
    value=record(value);const cardId=modelIdentifier(value.card_id),revision=modelIdentifier(value.revision),runtime=identifier(value.runtime);
    if(!cardId||!revision||!runtime)return null;
    return {cardId,revision,runtime,artifactSha256:hash(value.artifact_sha256)};
  }
  function parameters(value) {
    const clean={};for(const [key,item] of Object.entries(record(value))) {
      if(parameterNumbers.has(key)&&safeNumber(item)!==null)clean[key]=item;
      else if(parameterBooleans.has(key)&&typeof item==='boolean')clean[key]=item;
      else if(parameterIds.has(key)&&identifier(item))clean[key]=item;
      else if(Object.hasOwn(parameterEnums,key)&&parameterEnums[key].has(item))clean[key]=item;
      else if(key==='classes'&&Array.isArray(item)&&item.length<=80&&item.every(entry=>classes.has(entry)))clean[key]=[...item];
      else if(key==='verifier'&&modelRef(item))clean[key]=modelRef(item);
    }
    return clean;
  }
  function qualitySummary(value) {
    value=record(value);const metrics={};for(const [key,item] of Object.entries(record(value.metrics))) {
      if(!metricNames.has(key))continue;
      if(safeNumber(item)!==null||typeof item==='boolean'||item===null||typeof item==='string'&&/^\d{1,8}\s*\/\s*\d{1,8}$/.test(item))metrics[key]=item;
    }
    return {confirmed:value.confirmed===true,basis:['measured','probe','none'].includes(value.basis)?value.basis:'none',metrics,evidenceIds:list(value.evidence_ids).filter(identifier).slice(0,256),scopeRecorded:false};
  }
  function taskAvailability(context, at=Date.now()) {
    const photo=photoOf(context),run=record(photo.run),plan=record(photo.plan),task=record(photo.task),input=record(photo.input);
    if(context?.sample)return uiText("p2.analysis.experiments.8084166b3424","Sample screens cannot be recorded as baselines for actual runs.");
    if(photo.connection!=='ready'||photo.supported!==true)return uiText("p2.analysis.experiments.a35ece795a4d","Connect to an analysis server and check its analysis support.");
    const readAt=readTime(context?.photoReadAt);
    if(!Number.isFinite(readAt)||at-readAt<0||at-readAt>=60000)return uiText("p2.analysis.experiments.172417d4523c","Refresh the analysis status before recording.");
    if(photo.busy||photo.error||photo.pending_command||photo.pending_session_command)return uiText("p2.analysis.experiments.20f8847820c1","Wait for queries and commands to finish, then check the analysis status again.");
    const sid=identifier(photo.server_instance_id);
    if(!sid||run.server_instance_id!==sid)return uiText("p2.analysis.experiments.d845c3c9a797","The current server must match the server recorded in the analysis run.");
    if([plan,input,task].some(document=>Object.hasOwn(document,'server_instance_id')&&document.server_instance_id!==sid))return uiText("p2.analysis.experiments.87e51febf810","The input, task or plan belongs to a different server.");
    if(!identifier(run.run_id)||!identifier(run.plan_id)||!identifier(run.task_id)||!identifier(plan.plan_id)||!identifier(task.task_id)||!identifier(input.input_id)||!taskStates.has(run.state))return uiText("p2.analysis.experiments.00022e0f2977","Check the run, input, task and plan IDs before recording.");
    if(!Number.isFinite(Date.parse(run.updated_at)))return uiText("p2.analysis.experiments.3a5e630a806d","Check the run-status update time recorded by the server.");
    if(!Number.isSafeInteger(run.plan_revision)||run.plan_revision<1||plan.plan_revision!==run.plan_revision||plan.plan_id!==run.plan_id||plan.task_id!==run.task_id||task.task_id!==run.task_id)return uiText("p2.analysis.experiments.b2f73da6438a","The selected run's plan revision or task differs from the current documents. Reload the run record.");
    if(run.spec_version!=='efantas.run/v0'||plan.spec_version!=='efantas.plan/v0'||task.spec_version!=='efantas.task/v0'||!hash(run.plan_sha256)||!hash(plan.task_sha256))return uiText("p2.analysis.experiments.d8041f4d98f8","Check the common-task specification versions and plan/task hashes.");
    const refs=list(plan.inputs),taskRefs=list(task.inputs),runIds=list(run.input_ids);
    if(!refs.length||refs.length>16||refs.length!==runIds.length||taskRefs.length!==runIds.length||refs.some((ref,index)=>!identifier(ref?.input_id)||ref.input_id!==runIds[index]||taskRefs[index]?.input_id!==ref.input_id||taskRefs[index]?.kind!==ref.kind)||!runIds.includes(input.input_id))return uiText("p2.analysis.experiments.18db2090783c","The selected run, plan and task use different inputs.");
    const ref=refs.find(item=>item.input_id===input.input_id);
    if(!['image','video','camera','screen'].includes(input.kind)||ref.kind!==input.kind||refs.some(item=>!['image','video','camera','screen'].includes(item.kind)||(['image','video'].includes(item.kind)?!hash(item.sha256):!identifier(item.session_id))))return uiText("p2.analysis.experiments.522d113329e0","Check the input kind and its file or session information.");
    if(['image','video'].includes(input.kind)&&hash(input.sha256)!==hash(ref.sha256)||['camera','screen'].includes(input.kind)&&input.session_id!==ref.session_id)return uiText("p2.analysis.experiments.70d0556fa993","The current file hash or capture session differs from the run plan.");
    if(!list(plan.nodes).length||list(plan.nodes).length>100||list(plan.nodes).some(node=>!identifier(node?.node_id)||!identifier(node?.block)||!modelIdentifier(node?.block_version)||node.model&&!modelRef(node.model)))return uiText("p2.analysis.experiments.d78713a85a13","Check block and model versions before recording.");
    if(run.result&&run.result.data?.run_id!==run.run_id)return uiText("p2.analysis.experiments.e388b702a133","The result document's run ID differs from the selected run.");
    return '';
  }
  function taskCapture(context, at=Date.now()) {
    const reason=taskAvailability(context,at);if(reason)throw Error(reason);
    const photo=photoOf(context),run=photo.run,plan=photo.plan,task=photo.task,items=list(run.result?.data?.items);
    const models=[];for(const node of plan.nodes){const model=modelRef(node.model);if(model&&!models.some(item=>JSON.stringify(item)===JSON.stringify(model)))models.push(model);const verifier=modelRef(node.params?.verifier);if(verifier&&!models.some(item=>JSON.stringify(item)===JSON.stringify(verifier)))models.push(verifier);}
    const truthCounts={true:0,false:0,unknown:0};for(const item of items){const value=item?.kind==='attribute'?item.truth:item?.kind==='predicate'?item.value:null;if(Object.hasOwn(truthCounts,String(value)))truthCounts[String(value)]++;}
    return {kind:'task-analysis-observation',recordedAt:new Date(at).toISOString(),readAt:new Date(readTime(context.photoReadAt)).toISOString(),
      binding:{serverInstanceId:run.server_instance_id,runId:run.run_id,runUpdatedAt:new Date(Date.parse(run.updated_at)).toISOString(),taskId:run.task_id,planId:run.plan_id,planRevision:run.plan_revision,planSha256:hash(run.plan_sha256),taskSha256:hash(plan.task_sha256),deviceId:identifier(run.device_id),inputRefs:plan.inputs.map(input=>({inputId:input.input_id,kind:input.kind,...(['image','video'].includes(input.kind)?{sha256:hash(input.sha256)}:{sessionId:input.session_id})}))},
      specVersions:{task:task.spec_version,plan:plan.spec_version,run:run.spec_version,data:run.result?.data?.spec_version==='efantas.data/v0'?'efantas.data/v0':null},
      nodes:plan.nodes.map(node=>({id:node.node_id,block:node.block,blockVersion:node.block_version,model:modelRef(node.model),params:parameters(node.params)})),
      models,edges:list(plan.edges).slice(0,300).filter(edge=>identifier(edge?.from?.node_id)&&identifier(edge?.to?.node_id)&&identifier(edge?.from?.port)&&identifier(edge?.to?.port)).map(edge=>({from:edge.from.node_id,fromPort:edge.from.port,to:edge.to.node_id,toPort:edge.to.port})),
      state:run.state,quality:qualitySummary(run.quality),
      result:{available:!!run.result,complete:typeof run.result?.complete==='boolean'?run.result.complete:null,itemCount:items.length,counts:items.filter(item=>item?.kind==='count'&&['frame','unique_tracks','appearances'].includes(item.scope)&&safeNumber(item.value)!==null&&item.value>=0).slice(0,100).map(item=>({scope:item.scope,value:item.value,complete:item.complete===true})),truthCounts},
      licenses:list(plan.licenses).slice(0,100).map(item=>({cardId:modelIdentifier(item?.card_id),license:modelIdentifier(item?.license),commercialUse:['allowed','restricted','not_allowed','unknown'].includes(item?.commercial_use)?item.commercial_use:'unknown'})),
      limitations:[uiText("p2.analysis.experiments.83b496ffd035","This is a manually saved local experiment note. It does not create a server experiment or rerun analysis."),uiText("p2.analysis.experiments.1b5248123aae","Server IDs are checked against the current connection and run document. Plan and input IDs, file hashes and sessions are compared using documents from that connection."),uiText("p2.analysis.experiments.bbaedb48fbe4","This analysis record does not store request text, image or video addresses, reference people or individual tracking results."),uiText("p2.analysis.experiments.7a013acaa501","Only allowed model/block settings and aggregates are recorded. Omitted conditions mean identical notes may still describe different analyses."),uiText("p2.analysis.experiments.fdc7367b71ed","Completion status and aggregate counts are not accuracy measurements. Unknown decisions remain separate from matches and non-matches."),uiText("p2.analysis.experiments.cef80a708371","The app's Apache License 2.0 is separate from model licenses. Also check native-library notices and each model's terms before distribution.")]};
  }
  const now = () => new Date().toISOString();
  const fresh = (state, at) => state?.status === 'ready' && state.value && Number.isFinite(Date.parse(state.updatedAt)) && at-Date.parse(state.updatedAt)>=0 && at-Date.parse(state.updatedAt)<60000;
  function availability(context, at=Date.now()) {
    if (!context.state?.connected || context.sample) return uiText("p2.analysis.experiments.ccbd36a825e1","Connect to a real server to record current conditions.");
    if (!context.state.lastUpdated || at-Date.parse(context.state.lastUpdated)<0 || !(at-Date.parse(context.state.lastUpdated)<60000)) return uiText("p2.analysis.experiments.6f87644fe609","Refresh the current status.");
    if (!fresh(context.models,at) || !fresh(context.configuration,at) || !fresh(context.domains,at)) return uiText("p2.analysis.experiments.4b96502f099d","Refreshing models, configuration and domains. Check for connection or query errors.");
    return '';
  }
  function capture(context, at=Date.now()) {
    const reason=availability(context,at); if(reason) throw Error(reason);
    const s=context.state, m=context.models.value, c=context.configuration.value, d=context.domains.value;
    const task=s.task, domain=list(d.domains).find(item=>item.id===d.current?.id&&item.version===d.current?.version);
    const monitor=context.monitor, metrics=monitor?.cams?.[monitor?.camera]?.pipeline;
    const number=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0?v:null;
    const layers=list(m.layers).slice(0,50).map(l=>({name:text(l.name),cardId:text(l.cardId),model:text(l.model),role:text(l.role),enabled:typeof l.enabled==='boolean'?l.enabled:null,when:text(l.when)}));
    // Explicit field selection excludes auth, images, raw URLs and arbitrary card metadata.
    return {recordedAt:new Date(at).toISOString(),kind:'desktop-observation',
      readAt:{state:s.lastUpdated,models:context.models.updatedAt,configuration:context.configuration.updatedAt,domains:context.domains.updatedAt},
      query:{id:text(task?.id),generation:text(s.searchGeneration),request:text(task?.request,6000),status:text(task?.status),startedAt:text(task?.startedAt)},
      domain:{id:text(d.current?.id),version:text(d.current?.version),name:text(domain?.name)},
      chain:layers,
      models:list(m.cards).filter(card=>layers.some(l=>l.cardId===card.id)).slice(0,50).map(card=>({id:text(card.id),family:text(card.family),task:text(card.task),license:text(card.license)})),
      configuration:{requestedRevision:text(c.requested?.revision),deviceRevision:text(c.device?.revision),runnerRevision:text(c.runner?.revision),runnerState:text(c.runner?.state),runnerGeneration:text(c.runner?.generation),runnerObservedAt:text(c.runner?.observedAt),runnerStale:c.runner?.stale!==false,deviceStale:c.device?.query?.stale!==false},
      cameras:list(s.cameras).slice(0,20).map(cam=>({id:text(cam.id),name:text(cam.name)})),
      monitor:metrics?{camera:text(monitor.camera),receivedAt:number(monitor.receivedAt),status:text(monitor.status),detectMs:number(metrics.ms_a),matcherMs:number(metrics.ms_clip),verifyMs:number(metrics.ms_verify),fps:number(metrics.fps)}:null,
      reports:task?list(s.events).filter(e=>e.queryId===task.id).slice(0,100).map(e=>({id:text(e.id),queryId:text(e.queryId),cameraId:text(e.cameraId),timestamp:text(e.timestamp),title:text(e.title),score:typeof e.score==='number'&&Number.isFinite(e.score)?e.score:null,scoreKind:text(e.scoreKind),sample:e.sample===true})):[],
      limitations:[uiText("p2.analysis.experiments.f7f3214c56a1","The information was queried at different times and may not represent one instant."),uiText("p2.analysis.experiments.02ab187f8ec7","Reports without a search generation may include older reports that reused the same query ID."),uiText("p2.analysis.experiments.2928fc20fc46","This device-search note is not a run manifest pinning every run ID, video version, interval, engine and code hash."),uiText("p2.analysis.experiments.55e04f32a709","Report counts and model scores are not accuracy measurements."),uiText("p2.analysis.experiments.38327c341045","Monitoring values come from the last camera opened. It is unverified whether they were measured during the current search.")]};
  }
  function differences(a,b,path='') {
    if(JSON.stringify(a)===JSON.stringify(b))return [];
    if(a&&b&&typeof a==='object'&&typeof b==='object'&&!Array.isArray(a)&&!Array.isArray(b))
      return [...new Set([...Object.keys(a),...Object.keys(b)])].flatMap(k=>differences(a[k],b[k],path?path+'.'+k:k));
    return [{field:path,before:a??null,after:b??null}];
  }
  function conditions(observation) {
    observation=record(observation);
    if(taskKind(observation))return {specVersions:observation.specVersions,plan:{id:observation.binding?.planId,revision:observation.binding?.planRevision,sha256:observation.binding?.planSha256,taskSha256:observation.binding?.taskSha256},inputRefs:observation.binding?.inputRefs,nodes:observation.nodes,edges:observation.edges,models:observation.models,licenses:observation.licenses};
    return {request:observation.query?.request,domain:observation.domain,chain:observation.chain,models:observation.models,configuration:observation.configuration,cameras:observation.cameras};
  }
  const exactKeys=(value,keys)=>value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===keys.length&&keys.every(key=>Object.hasOwn(value,key));
  function validStoredModel(value) {return exactKeys(value,['cardId','revision','runtime','artifactSha256'])&&modelIdentifier(value.cardId)&&modelIdentifier(value.revision)&&identifier(value.runtime)&&(value.artifactSha256===null||hash(value.artifactSha256)===value.artifactSha256);}
  function validStoredParameters(value) {
    if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length>40)return false;
    return Object.entries(value).every(([key,item])=>parameterNumbers.has(key)?safeNumber(item)!==null:parameterBooleans.has(key)?typeof item==='boolean':parameterIds.has(key)?!!identifier(item):Object.hasOwn(parameterEnums,key)?parameterEnums[key].has(item):key==='classes'?Array.isArray(item)&&item.length<=80&&item.every(entry=>classes.has(entry)):key==='verifier'?validStoredModel(item):false);
  }
  function validTaskObservation(value) {
    if(!exactKeys(value,['kind','recordedAt','readAt','binding','specVersions','nodes','models','edges','state','quality','result','licenses','limitations'])||!taskKind(value)||!Number.isFinite(Date.parse(value.recordedAt))||!Number.isFinite(Date.parse(value.readAt))||!taskStates.has(value.state))return false;
    const b=value.binding;
    if(!exactKeys(b,['serverInstanceId','runId','runUpdatedAt','taskId','planId','planRevision','planSha256','taskSha256','deviceId','inputRefs'])||!['serverInstanceId','runId','taskId','planId'].every(key=>identifier(b[key]))||!Number.isFinite(Date.parse(b.runUpdatedAt))||!Number.isSafeInteger(b.planRevision)||b.planRevision<1||!hash(b.planSha256)||!hash(b.taskSha256)||(b.deviceId!==null&&!identifier(b.deviceId))||!Array.isArray(b.inputRefs)||!b.inputRefs.length||b.inputRefs.length>16)return false;
    if(!b.inputRefs.every(input=>exactKeys(input,['inputId','kind',...(['image','video'].includes(input.kind)?['sha256']:['sessionId'])])&&identifier(input.inputId)&&['image','video','camera','screen'].includes(input.kind)&&(['image','video'].includes(input.kind)?hash(input.sha256):identifier(input.sessionId))))return false;
    if(!exactKeys(value.specVersions,['task','plan','run','data'])||value.specVersions.task!=='efantas.task/v0'||value.specVersions.plan!=='efantas.plan/v0'||value.specVersions.run!=='efantas.run/v0'||![null,'efantas.data/v0'].includes(value.specVersions.data))return false;
    if(!Array.isArray(value.nodes)||!value.nodes.length||value.nodes.length>100||!value.nodes.every(node=>exactKeys(node,['id','block','blockVersion','model','params'])&&identifier(node.id)&&identifier(node.block)&&modelIdentifier(node.blockVersion)&&(node.model===null||validStoredModel(node.model))&&validStoredParameters(node.params)))return false;
    if(!Array.isArray(value.models)||value.models.length>200||!value.models.every(validStoredModel)||!Array.isArray(value.edges)||value.edges.length>300||!value.edges.every(edge=>exactKeys(edge,['from','fromPort','to','toPort'])&&Object.values(edge).every(identifier)))return false;
    const q=value.quality,r=value.result;
    if(!exactKeys(q,['confirmed','basis','metrics','evidenceIds','scopeRecorded'])||typeof q.confirmed!=='boolean'||!['measured','probe','none'].includes(q.basis)||q.scopeRecorded!==false||!Array.isArray(q.evidenceIds)||q.evidenceIds.length>256||!q.evidenceIds.every(identifier)||!q.metrics||typeof q.metrics!=='object'||Array.isArray(q.metrics)||!Object.entries(q.metrics).every(([key,item])=>metricNames.has(key)&&(safeNumber(item)!==null||typeof item==='boolean'||item===null||typeof item==='string'&&/^\d{1,8}\s*\/\s*\d{1,8}$/.test(item))))return false;
    if(!exactKeys(r,['available','complete','itemCount','counts','truthCounts'])||typeof r.available!=='boolean'||![null,true,false].includes(r.complete)||!Number.isSafeInteger(r.itemCount)||r.itemCount<0||!Array.isArray(r.counts)||r.counts.length>100||!r.counts.every(item=>exactKeys(item,['scope','value','complete'])&&['frame','unique_tracks','appearances'].includes(item.scope)&&safeNumber(item.value)!==null&&item.value>=0&&typeof item.complete==='boolean')||!exactKeys(r.truthCounts,['true','false','unknown'])||!Object.values(r.truthCounts).every(count=>Number.isSafeInteger(count)&&count>=0))return false;
    if(!Array.isArray(value.licenses)||value.licenses.length>100||!value.licenses.every(item=>exactKeys(item,['cardId','license','commercialUse'])&&(item.cardId===null||modelIdentifier(item.cardId))&&(item.license===null||modelIdentifier(item.license))&&['allowed','restricted','not_allowed','unknown'].includes(item.commercialUse)))return false;
    return Array.isArray(value.limitations)&&value.limitations.length<=10&&value.limitations.every(item=>typeof item==='string'&&item.length<=1000);
  }
  function validObservation(value) {
    if(taskKind(value))return validTaskObservation(value);
    const record=v=>v&&typeof v==='object'&&!Array.isArray(v);
    return record(value)&&typeof value.recordedAt==='string'&&Number.isFinite(Date.parse(value.recordedAt))
      &&record(value.query)&&record(value.domain)&&record(value.configuration)
      &&['chain','models','cameras','reports','limitations'].every(k=>Array.isArray(value[k]))
      &&value.chain.length<=50&&value.models.length<=50&&value.cameras.length<=20&&value.reports.length<=100
      &&value.limitations.length<=10&&value.limitations.every(x=>typeof x==='string')
      &&value.chain.every(record)&&value.reports.every(record);
  }
  function createStore(preferences, origin, clock=now, makeId=()=>root.crypto.randomUUID()) {
    const key='experiments-v1:'+encodeURIComponent(origin||'unconnected');
    let data={version:1,selected:null,items:[]}, error='', blocked=false;
    try {
      const saved=preferences.getStored(key);
      if(saved!=null) {
        if(saved.version!==1||!Array.isArray(saved.items)||saved.items.length>20||saved.items.some(x=>!x||typeof x.id!=='string'||typeof x.title!=='string'||typeof x.question!=='string'||!Array.isArray(x.variants)||!Array.isArray(x.observations)||x.variants.length>10||x.observations.length>30||!validObservation(x.baseline)||x.variants.some(v=>!v||typeof v.id!=='string'||!v.planned||taskKind(x.baseline)&&JSON.stringify(v.planned)!==JSON.stringify(conditions(x.baseline)))||x.observations.some(o=>!o||!validObservation(o.value)||taskKind(x.baseline)!==taskKind(o.value))))throw Error();
        data=copy(saved); if(!data.items.some(x=>x.id===data.selected))data.selected=data.items[0]?.id||null;
      }
    } catch(_) {error=uiText("p2.analysis.experiments.f9d7f24fdafb","Could not read saved experiment notes. Original stored values were not overwritten.");blocked=true;}
    function commit(fn) {
      if(blocked)throw Error(error);
      const next=copy(data); fn(next);
      if(JSON.stringify(next).length>1500000)throw Error(uiText("p2.analysis.experiments.648d428588c3","Experiment storage is full. Export and delete older notes."));
      try {preferences.setStored(key,next);} catch(_) {throw Error(uiText("p2.analysis.experiments.d523933680c6","Could not save the experiment note. Previous records remain intact."));}
      data=next;error='';
    }
    const selected=()=>data.items.find(x=>x.id===data.selected);
    return {snapshot:()=>({...copy(data),error,blocked}),
      select(id){if(!data.items.some(x=>x.id===id))return;commit(d=>{d.selected=id;});},
      create(title,question,observation) {
        if(!title?.trim()||!question?.trim())throw Error(uiText("p2.analysis.experiments.43f62605c9b0","Enter an experiment name and research question."));
        if(!validObservation(observation))throw Error(uiText("p2.analysis.experiments.a8ec6d894c7c","Check the baseline snapshot format."));
        const id=makeId();commit(d=>{if(d.items.length>=20)throw Error(uiText("p2.analysis.experiments.c83e11472807","Up to 20 experiments can be saved. Export and delete older notes."));d.items.unshift({id,title:title.trim().slice(0,160),question:question.trim().slice(0,4000),createdAt:clock(),baseline:copy(observation),variants:[],observations:[]});d.selected=id;});return id;
      },
      addVariant(name,request,change) {
        if(!name?.trim()||!change?.trim())throw Error(uiText("p2.analysis.experiments.077620b9f733","Enter a variant name and the conditions to change."));
        commit(d=>{const item=d.items.find(x=>x.id===d.selected);if(!item)throw Error(uiText("p2.analysis.experiments.b102f0e9cf4f","Save a baseline first."));if(item.variants.length>=10)throw Error(uiText("p2.analysis.experiments.70c29ce226e7","Each experiment supports up to 10 variants."));item.variants.push({id:makeId(),name:name.trim().slice(0,160),createdAt:clock(),planned:taskKind(item.baseline)?conditions(item.baseline):{...conditions(item.baseline),request:request.trim().slice(0,6000)||item.baseline.query.request},change:change.trim().slice(0,4000)});});
      },
      observe(variantId,note,value) {
        if(!validObservation(value))throw Error(uiText("p2.analysis.experiments.6ad7c979a2fe","Check the run-observation snapshot format."));
        if(!taskKind(value)&&!value.query.id)throw Error(uiText("p2.analysis.experiments.480eb4b742cf","The current search has no query ID to link to an observation."));
        commit(d=>{const item=d.items.find(x=>x.id===d.selected);if(!item)throw Error(uiText("p2.analysis.experiments.b102f0e9cf4f","Save a baseline first."));if(taskKind(item.baseline)!==taskKind(value))throw Error(uiText("p2.analysis.experiments.8af40bd372c0","Analysis and device-search observations cannot share one experiment. Select the same task type."));if(variantId!=='baseline'&&!item.variants.some(v=>v.id===variantId))throw Error(uiText("p2.analysis.experiments.0acc5111d477","Select the variant again."));if(item.observations.length>=30)throw Error(uiText("p2.analysis.experiments.f917df716edb","Each experiment supports up to 30 observations."));item.observations.push({id:makeId(),variantId,note:note.trim().slice(0,4000),value:copy(value)});});
      },
      remove(id){commit(d=>{d.items=d.items.filter(x=>x.id!==id);if(d.selected===id)d.selected=d.items[0]?.id||null;});},
      export(){const item=selected();if(!item)throw Error(uiText("p2.analysis.experiments.08da5adbf21b","Select an experiment to export."));return {schema:'efantas.desktop.experiment.v1',exportedAt:clock(),localNotebook:true,experiment:copy(item)};},
    };
  }
  const display = v => v==null?uiText("setup.model.no_info","No information"):typeof v==='string'?v:JSON.stringify(v);
  const diffTable = rows => rows.length?("<"+"div class="+"\""+"experiment-table"+"\""+">"+"<"+"table"+">"+"<"+"thead"+">"+"<"+"tr"+">"+"<"+"th"+">"+esc(uiText("p2.analysis.experiments.a064741e370f","Comparison item"))+"<"+"/th"+">"+"<"+"th"+">"+esc(uiText("role_steps.step.baseline.label","Baseline conditions"))+"<"+"/th"+">"+"<"+"th"+">"+esc(uiText("p2.analysis.experiments.debebebe9ac4","Comparison condition"))+"<"+"/th"+">"+"<"+"/tr"+">"+"<"+"/thead"+">"+"<"+"tbody"+">")+rows.map(r=>'<tr><th>'+esc(r.field)+'</th><td>'+esc(display(r.before))+'</td><td>'+esc(display(r.after))+'</td></tr>').join('')+'</tbody></table></div>':("<"+"p"+">"+esc(uiText("p2.analysis.experiments.5a60fc5e659f","No differences in the received configuration fields."))+"<"+"/p"+">");
  const taskStateNames={get queued(){return uiText("analysis.state.queued","Queued");},get preparing(){return uiText("analysis.state.preparing","Preparing");},get running(){return uiText("analysis.state.running","Analyzing");},get cancelling(){return uiText("workbench.state.run.cancelling","Stopping");},get succeeded(){return uiText("analysis.state.succeeded","Completed");},get failed(){return uiText("analysis.state.failed","Failed");},get cancelled(){return uiText("workbench.state.run.cancelled","Stopped");},get interrupted(){return uiText("analysis.state.interrupted","Interrupted");}};
  const facts=rows=>'<dl class="operation-facts">'+rows.map(([title,value])=>'<dt>'+esc(title)+'</dt><dd>'+esc(display(value))+'</dd>').join('')+'</dl>';
  function renderTaskObservation(value) {
    const b=value.binding,r=value.result,q=value.quality;
    return facts([[uiText("analysis.run.id","Run ID"),b.runId],[uiText("analysis.status.server_id","Server ID"),b.serverInstanceId],[uiText("p2.analysis.experiments.a95faf02d000","Plan ID / revision"),b.planId+' / '+b.planRevision],[uiText("analysis.session.state","Status"),taskStateNames[value.state]||uiText("setup.model.no_info","No information")],[uiText("p2.analysis.experiments.efdb138b3c79","Server run-status update time"),b.runUpdatedAt],[uiText("p2.analysis.experiments.4333a01c9d08","Last successful query time"),value.readAt],[uiText("p2.analysis.experiments.90dcdf19cb70","Recorded at"),value.recordedAt]])
      +("<"+"h4"+">"+esc(uiText("p2.analysis.experiments.4588a7a311cd","Recorded model versions"))+"<"+"/h4"+">")+(value.models.length?("<"+"div class="+"\""+"experiment-table"+"\""+">"+"<"+"table"+">"+"<"+"thead"+">"+"<"+"tr"+">"+"<"+"th"+">"+esc(uiText("analysis.plan.model","Model"))+"<"+"/th"+">"+"<"+"th"+">"+esc(uiText("analysis.plan.version","Version"))+"<"+"/th"+">"+"<"+"th"+">"+esc(uiText("p2.analysis.experiments.c637b469bda5","Runtime / file hash"))+"<"+"/th"+">"+"<"+"/tr"+">"+"<"+"/thead"+">"+"<"+"tbody"+">")+value.models.map(model=>'<tr><th>'+esc(model.cardId)+'</th><td>'+esc(model.revision)+'</td><td>'+esc(model.runtime)+(model.artifactSha256?' / '+esc(model.artifactSha256):'')+'</td></tr>').join('')+'</tbody></table></div>':("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.55932a109eb2","No model references to record."))+"<"+"/p"+">"))
      +("<"+"h4"+">"+esc(uiText("p2.analysis.experiments.2c7be5548696","Aggregates and quality evidence"))+"<"+"/h4"+">")+facts([[uiText("p2.analysis.experiments.93255f84339e","Result document"),r.available?uiText("p2.analysis.experiments.f0b89f15999b","Retrieved"):uiText("workflow.results.empty","None yet")],[uiText("p2.analysis.experiments.f3af7b2928be","Completion indicator"),r.complete===null?uiText("setup.model.no_info","No information"):r.complete?uiText("setup.result.complete","Complete"):uiText("analysis.confirmation.incomplete","Incomplete")],[uiText("p2.analysis.experiments.df4a96a7f8ef","True / false / unknown decision items"),r.truthCounts.true+' / '+r.truthCounts.false+' / '+r.truthCounts.unknown],[uiText("p2.analysis.experiments.c6bf4efc575b","Quality verification indicator"),q.confirmed?uiText("p2.analysis.experiments.08d19e026ab4","Marked verified by the server"):uiText("setup.model.unverified","Unverified")],[uiText("p2.analysis.experiments.b32cc9d4aa57","Quality evidence type"),q.basis],[uiText("p2.analysis.experiments.d8e7ed7afa73","Recorded quality metrics"),q.metrics]])
      +(r.counts.length?'<ul class="field-help">'+r.counts.map(count=>'<li>'+esc(({frame:uiText("p2.analysis.experiments.cc0be15673d9","Per-frame counts"),unique_tracks:uiText("analysis.count.tracks","Distinct tracks"),appearances:uiText("analysis.count.appearances","Appearances")})[count.scope])+': '+esc(count.value)+' ('+(count.complete?uiText("te.command.succeeded","Completed"):uiText("analysis.count.partial","Partial count"))+')</li>').join('')+'</ul>':("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.abad65ef6909","This record contains no counts."))+"<"+"/p"+">"))
      +("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.415d7b0ab4d5","Result summaries and condition-specific personal information are not saved. Check run records and results for full evidence. Identical settings do not guarantee analysis accuracy."))+"<"+"/p"+">");
  }
  function create(preferences,origin,getContext,flow,redraw,refreshCallback) {
    const store=createStore(preferences,origin); let message='',draft={title:'',question:'',name:'',request:'',change:'',note:''},variant='baseline';
    let refreshState={status:'idle'},refreshTimer=null,refreshSequence=0,disposed=false;
    let source=Object.keys(photoOf(getContext())).length&&photoOf(getContext()).supported!==false?'common':'legacy';
    let showNew=!store.snapshot().items.length;
    const draftKey='experiment-question-v1:'+encodeURIComponent(origin||'unconnected');
    try {const saved=preferences.getStored(draftKey);if(saved&&typeof saved.title==='string'&&typeof saved.question==='string'){draft.title=saved.title.slice(0,160);draft.question=saved.question.slice(0,4000);}}catch(_){message=uiText("p2.analysis.experiments.20d92bdb18ff","Could not read the experiment-question draft.");}
    const main=document.querySelector('#main');
    const button=(id,label,disabled=false)=>'<button type="button" class="button secondary-button" data-experiment="'+id+'"'+(disabled?' disabled':'')+'>'+label+'</button>';
    const field=(id,label,multiline=false,max=4000)=>'<label for="experiment-'+id+'" data-help-label>'+label+'</label>'+(multiline?'<textarea rows="3"':'<input')+' id="experiment-'+id+'" maxlength="'+max+'"'+(multiline?'>'+esc(draft[id])+'</textarea>':' value="'+esc(draft[id])+'">');
    const refreshFailure=uiText("p2.analysis.experiments.104651b78758","Could not query analysis status. Check the connection and retry.");
    function finishRefresh(status,notice) {
      if(refreshTimer!==null){clearTimeout(refreshTimer);refreshTimer=null;}
      refreshState={...refreshState,status,notice};
    }
    function updateRefresh(context) {
      if(refreshState.status!=='checking')return;
      const photo=photoOf(context),readAt=readTime(context.photoReadAt);
      if(refreshState.serverId&&photo.server_instance_id!==refreshState.serverId){finishRefresh('failed',uiText("p2.analysis.experiments.646a48e29b1e","The server changed during the query. Check the connection and run record, then refresh."));return;}
      if(photo.supported===false&&refreshState.supported!==false||photo.connection==='unavailable'&&refreshState.connection!=='unavailable'||photo.connection==='error'&&refreshState.connection!==photo.connection||photo.error&&photo.error.code!==refreshState.errorCode){finishRefresh('failed',refreshFailure);return;}
      // Callback acknowledgement is not a successful read. Only the native
      // successful GET timestamp, on the same server, can finish this request.
      if(Number.isFinite(readAt)&&readAt>=refreshState.startedAt&&(!Number.isFinite(refreshState.readAt)||readAt>refreshState.readAt)&&!photo.busy&&photo.connection==='ready'){
        finishRefresh(photo.error?'failed':'succeeded',photo.error?refreshFailure:uiText("p2.analysis.experiments.2853ea4354d2","Analysis status refreshed. Review the selected run and plan."));
      }
    }
    function commonReason(context) {
      updateRefresh(context);
      if(refreshState.status==='checking')return uiText("p2.analysis.experiments.034e5b22bfe9","Querying analysis status. Review run details after the query finishes.");
      if(refreshState.status==='failed')return refreshState.notice;
      return taskAvailability(context);
    }
    function refreshCommon() {
      const context=getContext(),photo=photoOf(context);
      if(disposed||context.sample||typeof refreshCallback!=='function'||refreshState.status==='checking'||photo.busy||photo.pending_command||photo.pending_session_command)return;
      refreshState={status:'checking',sequence:++refreshSequence,startedAt:Date.now(),readAt:readTime(context.photoReadAt),serverId:identifier(photo.server_instance_id),connection:photo.connection,supported:photo.supported,errorCode:photo.error?.code,notice:uiText("p2.analysis.experiments.4e92802dbdc5","Querying analysis status.")};
      const sequence=refreshState.sequence;
      refreshTimer=setTimeout(()=>{if(!disposed&&refreshState.status==='checking'){finishRefresh('failed',refreshFailure);redraw();}},20000);
      refreshTimer?.unref?.();
      try {
        const attempt=refreshCallback();
        if(attempt===false)finishRefresh('failed',refreshFailure);
        else if(attempt&&typeof attempt.then==='function')Promise.resolve(attempt).then(value=>{if(!disposed&&value===false&&refreshState.sequence===sequence&&refreshState.status==='checking'){finishRefresh('failed',refreshFailure);redraw();}},()=>{if(!disposed&&refreshState.sequence===sequence&&refreshState.status==='checking'){finishRefresh('failed',refreshFailure);redraw();}});
      } catch(_){finishRefresh('failed',refreshFailure);}
    }
    function refreshPanel(context) {
      const photo=photoOf(context),checking=refreshState.status==='checking';
      return ("<"+"aside class="+"\""+"panel experiment-panel"+"\""+" data-key="+"\""+"experiment-refresh"+"\""+">"+"<"+"h2"+">"+esc(uiText("p2.analysis.experiments.b15b56584cbc","Check analysis status"))+"<"+"/h2"+">"+"<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.1e5d8d436cd0","Refresh the selected run without starting analysis or saving an experiment note. A successful server query is required before recording baselines or observations."))+"<"+"/p"+">")+button('refresh-common',checking?uiText("p2.analysis.experiments.285ad9c90cec","Loading…"):uiText("p2.analysis.experiments.340e623631bf","Refresh analysis status"),checking||context.sample||typeof refreshCallback!=='function'||photo.busy||!!photo.pending_command||!!photo.pending_session_command)+'<p id="experiment-refresh-status" role="status" aria-live="polite">'+esc(refreshState.notice||uiText("p2.analysis.experiments.8706511dfc65","Check the latest status before recording."))+'</p>'+(!refreshCallback?("<"+"p class="+"\""+"field-help"+"\""+">"+"<"+"a href="+"\""+"#analysis-results"+"\""+">"+esc(uiText("p2.analysis.experiments.1e5896569ca2","Run records and results"))+"<"+"/a"+">"+esc(uiText("p2.analysis.experiments.9d9c79b631c7"," to refresh the status."))+"<"+"/p"+">"):'')+'</aside>';
    }
    function render() {
      const s=store.snapshot(),item=s.items.find(x=>x.id===s.selected), context=getContext(),reason=source==='common'?commonReason(context):availability(context),v=item?.variants.find(x=>x.id===variant),common=taskKind(item?.baseline),observationReason=common?commonReason(context):availability(context);
      if(variant!=='baseline'&&!v)variant='baseline';
      const planned=v?.planned||(item?conditions(item.baseline):null);
      return ("<"+"div class="+"\""+"page-heading"+"\""+" data-key="+"\""+"heading"+"\""+">"+"<"+"div"+">"+"<"+"div class="+"\""+"eyebrow"+"\""+">"+esc(uiText("p2.analysis.experiments.417a7f98347f","Research notes"))+"<"+"/div"+">"+"<"+"h1"+">"+esc(uiText("route.experiments.title","Experiment notes"))+"<"+"/h1"+">"+"<"+"p"+">"+esc(uiText("p2.analysis.experiments.000440fe6cc3","Question → baseline → variant → observation → comparison → sharing"))+"<"+"/p"+">"+"<"+"/div"+">"+"<"+"span class="+"\""+"badge"+"\""+">"+esc(uiText("p2.analysis.experiments.a12ee176bced","Saved in this app"))+"<"+"/span"+">"+"<"+"/div"+">")
        +("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.fd0d6c833eaa","These are manually saved local notes. Recording or exporting does not start a new server analysis. Analysis and device searches are stored as separate experiments."))+"<"+"/p"+">")
        +'<nav class="experiment-section-nav" aria-label="'+esc(tr('sections',"Experiment sections"))+'">'+[['baseline',uiText("experiments.section.baseline","Baseline")],['variant',uiText("experiments.section.variant","Variant notes")],['observe',uiText("experiments.section.observe","Observations")],['compare',uiText("experiments.section.compare","Compare")],['share',uiText("experiments.section.share","Share")]].filter(([id])=>item||id==='baseline').map(([id,label])=>'<button type="button" class="button secondary-button" data-experiment-section="'+id+'">'+esc(tr('section.'+id,label))+'</button>').join('')+'</nav>'
        +'<p id="experiment-message" role="status">'+esc(s.error||message)+'</p><p class="field-help" id="experiment-availability">'+esc(reason)+'</p>'
        +(source==='common'||common?refreshPanel(context):'')
        +(item?button('new',showNew?uiText("p2.analysis.experiments.95e46c35faa5","Collapse new experiment"):uiText("p2.analysis.experiments.624c2fdc123a","Create experiment")):'')
        +'<section class="panel experiment-panel" data-key="experiment-new"'+(item&&!showNew?' hidden':'')+(">"+"<"+"h2 class="+"\""+"experiment-section-title"+"\""+" id="+"\""+"experiment-baseline"+"\""+">"+esc(uiText("p2.analysis.experiments.b03100954b39","1. Question and baseline"))+"<"+"/h2"+">"+"<"+"div class="+"\""+"experiment-choices"+"\""+" role="+"\""+"group"+"\""+" aria-label="+"\""+esc(uiText("p2.analysis.experiments.70b87e1d659b","Task type to record"))+"\""+">"+"<"+"button type="+"\""+"button"+"\""+" class="+"\""+"button secondary-button"+"\""+" data-experiment="+"\""+"source"+"\""+" data-source="+"\""+"common"+"\""+" aria-pressed="+"\"")+(source==='common')+("\""+">"+esc(uiText("p2.analysis.experiments.b93198a7caea","Analysis record"))+"<"+"/button"+">"+"<"+"button type="+"\""+"button"+"\""+" class="+"\""+"button secondary-button"+"\""+" data-experiment="+"\""+"source"+"\""+" data-source="+"\""+"legacy"+"\""+" aria-pressed="+"\"")+(source==='legacy')+("\""+">"+esc(uiText("p2.analysis.experiments.6ce4e50f5e3b","Device-search record"))+"<"+"/button"+">"+"<"+"/div"+">"+"<"+"p class="+"\""+"field-help"+"\""+">")+(source==='common'?uiText("p2.analysis.experiments.cc2ba2c1f792","Record the selected run ID, plan revision and model/block settings from photo/video analysis. Select a run record and refresh its status."):uiText("p2.analysis.experiments.ce874fe92a47","Record the device search's query, models, domain and configuration snapshot. Common-analysis results are not included."))+'</p>'+field('title',uiText("p2.analysis.experiments.b5577ba4c5c3","Experiment name"),false,160)+field('question',uiText("role_steps.step.question.label","Experiment question"),true)
        +button('question-save',uiText("p2.analysis.experiments.81fc6d18a3f1","Save question draft"))+button('create',uiText("p2.analysis.experiments.a3acbeb6f7f1","Save current conditions as baseline"),!!reason||s.blocked)+("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.fc11249acdb5","Question drafts can be saved before connecting. Save a baseline after querying the selected task's run, models and settings. Unsaved input drafts are excluded."))+"<"+"/p"+">"+"<"+"/section"+">")
        +("<"+"nav class="+"\""+"role-step-list"+"\""+" aria-label="+"\""+esc(uiText("p2.analysis.experiments.e1ea5538e757","Saved experiments"))+"\""+">")+s.items.map(x=>'<button class="button secondary-button" data-experiment="select" data-id="'+esc(x.id)+'" aria-pressed="'+(x.id===s.selected)+'">'+esc(x.title)+'</button>').join('')+'</nav>'
        +(item?'<section class="panel experiment-panel" data-key="experiment-'+esc(item.id)+'"><h2>'+esc(item.title)+' <span class="badge">'+(common?uiText("features.engine.analysis","Common analysis"):uiText("group.device","Device search"))+'</span></h2><p>'+esc(item.question)+'</p>'+'<details data-experiment-baseline data-key="experiment-baseline-'+esc(item.id)+'" data-preserve-open><summary>'+esc(tr('baseline.details',"Baseline run, models and conditions"))+'</summary>'+(common?renderTaskObservation(item.baseline):("<"+"dl class="+"\""+"operation-facts"+"\""+">"+"<"+"dt"+">"+esc(uiText("p2.analysis.experiments.da246c4f4f43","Baseline saved at"))+"<"+"/dt"+">"+"<"+"dd"+">")+esc(item.baseline.recordedAt)+("<"+"/dd"+">"+"<"+"dt"+">"+esc(uiText("p2.analysis.experiments.cc045b2c5474","Query / search generation"))+"<"+"/dt"+">"+"<"+"dd"+">")+esc(display(item.baseline.query.id))+' / '+esc(display(item.baseline.query.generation))+'</dd></dl>')+'</details>'
        +'<h3 class="experiment-section-title" id="experiment-variant">'+esc(tr('variant.heading',"2. Variant notes"))+'</h3><p class="experiment-local-notice" role="note">'+esc(tr('variant.scope',"A variant is a change note. Saving it does not apply model settings or run an analysis."))+'</p>'+field('name',uiText("p2.analysis.experiments.7bb331880353","Variant name"),false,160)+(common?'':field('request',uiText("p2.analysis.experiments.00bee8073739","Request to compare: leave empty to use the baseline request"),true,6000))+field('change',uiText("p2.analysis.experiments.8357792c9a1f","Condition to change: for example, the detection threshold"),true)+button('variant',esc(tr('variant.save',"Save variant note")))
        +("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.56e62079795f","A variant is a plan. Apply model/chain changes in their screens, then compare actual settings in observations."))+"<"+"/p"+">")
        +("<"+"fieldset class="+"\""+"experiment-choices"+"\""+">"+"<"+"legend"+">"+esc(uiText("p2.analysis.experiments.517da770e21d","Conditions to compare"))+"<"+"/legend"+">")+[{id:'baseline',name:uiText("role_steps.step.baseline.label","Baseline conditions")},...item.variants].map(x=>'<label><input type="radio" name="experiment-variant" value="'+esc(x.id)+'"'+(variant===x.id?' checked':'')+'>'+esc(x.name)+'</label>').join('')+'</fieldset>'
        +(v?("<"+"p"+">"+esc(uiText("p2.analysis.experiments.aeb3dc0883f4","Planned changes: ")))+esc(v.change)+'</p>'+diffTable(differences(conditions(item.baseline),v.planned)):'')
        +("<"+"h3 class="+"\""+"experiment-section-title"+"\""+" id="+"\""+"experiment-observe"+"\""+">"+esc(uiText("p2.analysis.experiments.b937f3e56208","3. Run and observe"))+"<"+"/h3"+">")+(common?("<"+"a class="+"\""+"button secondary-button"+"\""+" href="+"\""+"#photo-tasks"+"\""+">"+esc(uiText("p2.analysis.experiments.232954f34530","Edit the plan and run photo/video analysis"))+"<"+"/a"+">"+" "+"<"+"a href="+"\""+"#task-models"+"\""+">"+esc(uiText("p2.analysis.experiments.95111cea1c11","Additional analysis models"))+"<"+"/a"+">"+" "+"<"+"a href="+"\""+"#analysis-results"+"\""+">"+esc(uiText("p2.analysis.experiments.1e5896569ca2","Run records and results"))+"<"+"/a"+">"+"<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.57586902d293","Change conditions in the analysis screen, approve and run the new plan, then select that run record. This note does not run analysis automatically."))+"<"+"/p"+">"):button('draft',uiText("p2.analysis.experiments.95c2f7f0bdaf","Copy selected request to the workflow draft"),!planned?.request||!flow)+(" "+"<"+"a href="+"\""+"#models"+"\""+">"+esc(uiText("native.local_llm.model_heading","Choose a model"))+"<"+"/a"+">"+" · "+"<"+"a href="+"\""+"#chain"+"\""+">"+esc(uiText("p2.analysis.experiments.178529d2601b","Change chain"))+"<"+"/a"+">"+" · "+"<"+"a href="+"\""+"#progress"+"\""+">"+esc(uiText("p2.analysis.experiments.30102aee738a","Execution workflow"))+"<"+"/a"+">"+"<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.1be620fc0f68","Only the request is copied into the draft. Review the domain, models, chain and execution plan in the workflow."))+"<"+"/p"+">"))+'<p class="field-help">'+esc(observationReason)+'</p>'+field('note',uiText("p2.analysis.experiments.ba016090955f","Observation note"),true)+button('observe',uiText("p2.analysis.experiments.1d3d7f0451b6","Add current run observation"),!!observationReason||(!common&&!context.state?.task?.id))
        +("<"+"h3 class="+"\""+"experiment-section-title"+"\""+" id="+"\""+"experiment-compare"+"\""+">"+esc(uiText("p2.analysis.experiments.082751690690","4. Compare baseline and run"))+"<"+"/h3"+">")+item.observations.filter(o=>o.variantId===variant).map(o=>common?'<details data-key="observation-'+esc(o.id)+'" data-preserve-open><summary>'+esc(o.value.recordedAt)+': '+esc(taskStateNames[o.value.state]||uiText("workbench.unknown_status","Status unavailable"))+' / '+esc(o.value.binding.runId)+'</summary><p>'+esc(o.note)+'</p>'+renderTaskObservation(o.value)+diffTable(differences(conditions(item.baseline),conditions(o.value)))+(item.baseline.binding.serverInstanceId!==o.value.binding.serverInstanceId?("<"+"p class="+"\""+"notice"+"\""+">"+esc(uiText("p2.analysis.experiments.8f6f19af0dc0","The server ID differs from the baseline. Check for a server restart or connection change."))+"<"+"/p"+">"):'')+'</details>':'<details data-key="observation-'+esc(o.id)+'" data-preserve-open><summary>'+esc(o.value.recordedAt)+': '+esc(o.value.query.status)+uiText("p2.analysis.experiments.4b62b3b42ae3"," / reports ")+o.value.reports.length+(esc(uiText("device_legacy.items"," items"))+"<"+"/summary"+">"+"<"+"p"+">")+esc(o.note)+("<"+"/p"+">"+"<"+"p"+">"+esc(uiText("p2.analysis.experiments.e51c5185913c","Query ")))+esc(o.value.query.id)+uiText("p2.analysis.experiments.fc5171cd3913"," / search generation ")+esc(display(o.value.query.generation))+'</p>'+diffTable(differences(conditions(item.baseline),conditions(o.value)))+("<"+"h4"+">"+esc(uiText("p2.analysis.experiments.ae257784f52e","Last camera measurements (check their time and camera)"))+"<"+"/h4"+">")+diffTable([{field:'monitor',before:item.baseline.monitor,after:o.value.monitor}])+(planned?.request!==o.value.query.request?("<"+"p class="+"\""+"notice"+"\""+">"+esc(uiText("p2.analysis.experiments.c5745109927c","The planned request differs from the observed request."))+"<"+"/p"+">"):'')+'</details>').join('')
        +("<"+"h3 class="+"\""+"experiment-section-title"+"\""+" id="+"\""+"experiment-share"+"\""+">"+esc(uiText("p2.analysis.experiments.548c2057f32a","5. Share and review candidates"))+"<"+"/h3"+">")+button('export',uiText("p2.analysis.experiments.e493ed2783e8","Export experiment JSON"))+' <a href="#'+(common?'task-models':'models')+("\""+">"+esc(uiText("p2.analysis.experiments.5d699ca7b211","Model cards and candidate review →"))+"<"+"/a"+">"+"<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.experiments.47fb8453178e","The export also includes your research question and notes. Review them before sharing."))+"<"+"/p"+">"+"<"+"ul class="+"\""+"field-help"+"\""+">")+item.baseline.limitations.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>'
        +("<"+"details"+">"+"<"+"summary"+">"+esc(uiText("p2.analysis.experiments.7afd1296ebb5","Delete this experiment note"))+"<"+"/summary"+">"+"<"+"p"+">"+esc(uiText("p2.analysis.experiments.8e0ffa9f76ad","Export records you need to JSON first."))+"<"+"/p"+">")+button('delete',uiText("p2.analysis.experiments.4fcea9954ad5","Delete the selected experiment from this app"))+'</details></section>':'');
    }
    function click(e) {
      const jump=e.target.closest('[data-experiment-section]');if(jump&&['baseline','variant','observe','compare','share'].includes(jump.dataset.experimentSection)){const target=jump.dataset.experimentSection==='baseline'&&main.querySelector('[data-experiment-baseline]')||main.querySelector('#experiment-'+jump.dataset.experimentSection);if(target){if(target.matches('details'))target.open=true;target.tabIndex=-1;root.EfantasPaneNavigation?.focus(target,{reveal:true,block:'start'});}return;}
      const el=e.target.closest('[data-experiment]'); if(!el||el.disabled)return;
      try {
        if(el.dataset.experiment==='refresh-common')refreshCommon();
        if(el.dataset.experiment==='question-save'){try{preferences.setStored(draftKey,{title:draft.title,question:draft.question});message=uiText("p2.analysis.experiments.cf152f8f50c5","Experiment-question draft saved in this app.");}catch(_){throw Error(uiText("p2.analysis.experiments.21db1416af56","Could not save the question draft. Your input remains on screen."));}}
        if(el.dataset.experiment==='new'){showNew=!showNew;}
        if(el.dataset.experiment==='source'&&['common','legacy'].includes(el.dataset.source)){source=el.dataset.source;message='';}
        if(el.dataset.experiment==='create'){const context=getContext();if(source==='common'&&commonReason(context))throw Error(commonReason(context));store.create(draft.title,draft.question,source==='common'?taskCapture(context):capture(context));draft.title='';draft.question='';variant='baseline';showNew=false;message=uiText("p2.analysis.experiments.2b94dea3824f","Baseline saved.");}
        if(el.dataset.experiment==='select'){store.select(el.dataset.id);variant='baseline';message='';}
        if(el.dataset.experiment==='variant'){store.addVariant(draft.name,draft.request,draft.change);draft.name='';draft.request='';draft.change='';variant=store.snapshot().items.find(x=>x.id===store.snapshot().selected).variants.at(-1).id;message=uiText("p2.analysis.experiments.a123fe974c70","Variant plan saved. The actual configuration has not changed.");}
        if(el.dataset.experiment==='observe'){const current=store.snapshot(),item=current.items.find(value=>value.id===current.selected),context=getContext();if(taskKind(item?.baseline)&&commonReason(context))throw Error(commonReason(context));store.observe(variant,draft.note,taskKind(item?.baseline)?taskCapture(context):capture(context));draft.note='';message=uiText("p2.analysis.experiments.25967aec0a31","Run observation added.");}
        if(el.dataset.experiment==='delete'){store.remove(store.snapshot().selected);variant='baseline';message=uiText("p2.analysis.experiments.09a86e6fa3cb","Selected experiment deleted.");}
        if(el.dataset.experiment==='draft') {
          const s=store.snapshot(),item=s.items.find(x=>x.id===s.selected);
          if(taskKind(item?.baseline))throw Error(uiText("p2.analysis.experiments.7eccafa8ccea","Review analysis requests directly in the photo/video analysis screen."));
          if(!item)throw Error(uiText("p2.analysis.experiments.b102f0e9cf4f","Save a baseline first."));
          const request=item.variants.find(x=>x.id===variant)?.planned.request||item.baseline.query.request;
          if(!flow?.setRequest(request))throw Error(uiText("p2.analysis.experiments.106b5d6cac50","An active task prevents replacing the request draft. Check the workflow status."));
          location.hash='progress';message=uiText("p2.analysis.experiments.bac0e136f1f8","Request copied to the draft.");
        }
        if(el.dataset.experiment==='export') {
          const data=store.export(),url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
          const a=document.createElement('a');a.href=url;a.download='efantas-experiment-'+data.experiment.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);message=uiText("p2.analysis.experiments.1dfd493c76d4","Choose a location in the save dialog.");
        }
      } catch(error) {message=error.message;}
      redraw();
    }
    function input(e){const id=e.target.id?.replace(/^experiment-/,'');if(Object.hasOwn(draft,id))draft[id]=e.target.value;}
    function change(e){if(e.target.name==='experiment-variant'){variant=e.target.value;redraw();}}
    main.addEventListener('click',click);main.addEventListener('input',input);main.addEventListener('change',change);
    return {render,store,destroy(){disposed=true;if(refreshTimer!==null)clearTimeout(refreshTimer);main.removeEventListener('click',click);main.removeEventListener('input',input);main.removeEventListener('change',change);}};
  }
  const api={capture,availability,taskCapture,taskAvailability,validObservation,conditions,differences,createStore,create,renderTaskObservation};root.EfantasExperiments=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
