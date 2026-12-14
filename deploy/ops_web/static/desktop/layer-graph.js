/* Read-only execution graph. A configured/started model is not a loaded model. */
(function(root) {
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.('device_graph.'+key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  // Presentation keys are assigned only to app-owned fallbacks; server values stay verbatim.
  const presentation=(value,field)=>value[field+'Key']?tr(value[field+'Key'],value[field]):value[field];
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const obj=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{};
  const text=v=>typeof v==='string'?v:'';
  const show=v=>v==null||v===''?tr("no_information","No information"):typeof v==='object'?JSON.stringify(v):String(v);
  const copy=v=>JSON.parse(JSON.stringify(v));
  const age=(at,now)=>Number.isFinite(Date.parse(at))?Math.max(0,(now-Date.parse(at))/1000):Infinity;
  const conditions={always:"Always",matched:"When matched",not_matched:"When not matched"};
  const parameterDefs=[
    ['input_hw',"Input size","Distinguish model input height and width from the original video size."],
    ['image_size',"Input size","The image size supplied to the model. Changing it may require rebuilding the engine."],
    ['preprocess',"Preprocessing","Use the same input preprocessing as training to compare results."],
    ['normalize',"Input normalization","Check the pixel range and conversion method."],
    ['embed_dim',"Embedding dimensions","Query and image vectors must use compatible embedding spaces."],
    ['conf_thresh',"Detection threshold","Lowering it may return more candidates. Equal scores from different models do not imply equal quality."],
    ['open_vocab',"Open vocabulary","Allows detection using a query instead of fixed classes."],
    ['target_types',"Applicable targets","The targets evaluated by this stage."],
    ['combine',"Decision combination","The rule for combining scores or groups from multiple decisions."],
  ];
  const optionDefs=[['conf_a',"Detection confidence"],['min_person_h',"Minimum target height"],['max_persons',"Evaluations per frame"],['max_fps',"Maximum FPS"],['idle_fps',"Idle FPS"]];
  function normalizeRun(raw) {
    if(!text(raw?.run_id)||!Array.isArray(raw.chain)||!['running','ended'].includes(raw.status))throw Error('Invalid run');
    const chain=raw.chain.map(l=>{
      if(!text(l?.name)||(l.enabled!=null&&typeof l.enabled!=='boolean'))throw Error('Invalid run layer');
      return {name:l.name,model:text(l.hf_id),cardId:text(l.card_id),engine:text(l.engine),type:text(l.type),enabled:l.enabled??null,declared:obj(l.declared)};
    });
    if(new Set(chain.map(l=>l.name)).size!==chain.length)throw Error('Duplicate run layer');
    return {id:raw.run_id,status:raw.status,chain,revision:text(raw.config_rev),query:text(raw.query_id),generation:raw.generation,
      startedAt:text(raw.started_at),endedAt:text(raw.ended_at),domain:text(raw.domain),domainVersion:text(raw.domain_version),
      resources:obj(raw.resources),approved:obj(raw.approved),code:obj(raw.runner_code_hash),inputs:raw.input_version||[],inputRange:raw.input_range||[],
      options:Object.fromEntries(optionDefs.map(([k])=>[k,obj(raw.options)[k]??null])),llm:obj(raw.llm),
      unknown:Array.isArray(raw.unknown)?raw.unknown.filter(x=>typeof x==='string'):[]};
  }
  function build(context,evidence={},source='auto',now=Date.now()) {
    const state=context.state||{},models=context.models||{};
    const run=evidence.run?.value,runFresh=evidence.run?.status==='ready'&&age(evidence.run.updatedAt,now)<30;
    const storedFresh=models.status==='ready'&&age(models.updatedAt,now)<30;
    const sourceUsed=source==='auto'?(run?'run':'stored'):source;
    const sourceFresh=sourceUsed==='run'?runFresh:storedFresh;
    // The run contract omits per-layer parameters. Independent saved snapshots cannot supply them.
    const layerConfig=(l)=>{
      const saved=obj(models.value?.editSource?.layers?.[l.name]);
      return sourceUsed==='stored'?saved:obj(l.declared);
    };
    const observation=state.deviceObservation;
    const fresh=state.connected===true&&age(state.lastUpdated,now)<30&&sourceFresh;
    const deviceFresh=fresh&&typeof observation?.age==='number'&&observation.age+age(state.lastUpdated,now)<15;
    const runner=deviceFresh&&observation.runner!==null?(observation.runner?'running':'stopped'):'unknown';
    const runMatches=runFresh&&!!run&&!!state.task?.runId&&run.id===state.task.runId&&run.query===state.task.id;
    const runActive=sourceUsed==='run'&&runMatches&&run.status==='running'&&state.task?.status==='running'&&!state.task?.recovering&&runner==='running';
    const telemetry=evidence.runtime,rt=telemetry?.value,rtMatches=sourceUsed==='run'&&runMatches&&rt?.run_id===run.id&&(!rt.query_id||rt.query_id===run.query);
    const rtFresh=fresh&&runActive&&rtMatches&&telemetry.status==='ready'&&age(telemetry.updatedAt,now)<Math.min(15,rt.ttl_s||15);
    const raw=sourceUsed==='run'?(run?.chain||[]):(models.value?.layers||[]);
    const layers=raw.map((l,i)=>{
      const params=layerConfig(l),when=sourceUsed==='run'?text(params.when):l.when;
      const kind=l.type==='detect'?'detect':l.type==='attribute'?'attribute':l.type==='llm'?'llm':'custom';
      const adapter=models.value?.adapters?.layers?.find(a=>a.name===l.name);
      const problem=sourceUsed==='stored'&&adapter?.reported&&adapter.unsupported;
      const event=sourceUsed==='run'&&runMatches?(state.events||[]).find(e=>e.runId===run.id&&e.runIdSource==='runner'&&e.queryId===run.query&&e.stages?.some(s=>s.name===l.name)):null;
      const stage=event?.stages.find(s=>s.name===l.name);
      const observed=rtMatches?(rt.layers||[]).find(n=>n.name===l.name):null;
      const live=rtFresh&&observed;
      const status=live&&['failed','skipped','unloaded'].includes(observed.load_state)?observed.load_state:live&&observed.execution_state==='uninstrumented'?'uninstrumented':live&&rt.stats_fresh===true&&['running','idle'].includes(observed.execution_state)?observed.execution_state:!fresh?'last':l.enabled===false?'disabled':problem?'blocked':event?'observed':runActive?'started':'configured';
      return {...l,id:'layer:'+l.name,index:i,kind,params,when,problem,status,
        lastInference:event?{event:event.id,at:event.timestamp,matched:stage.matched,score:stage.score}:null,
        title:l.name,subtitle:l.model||l.cardId||"No model identifier",loaded:live?({loaded:"Model load confirmed",unloaded:"Model unload confirmed",skipped:"Model loading skipped",failed:"Model loading failed",unknown:"Model load not confirmed"})[observed.load_state]||"Model load not confirmed":"Model load not confirmed",
        observation:observed,live:!!live,
        condition:conditions[when]||when||(sourceUsed==='run'?"No condition in the start record":"No condition information"),
        subtitleKey:l.model||l.cardId?null:'model_missing',
        loadedKey:'load.'+(live&&['loaded','unloaded','skipped','failed'].includes(observed.load_state)?observed.load_state:'unknown'),
        conditionKey:Object.hasOwn(conditions,when)?'condition.'+when:when?null:sourceUsed==='run'?'condition.missing_run':'condition.missing_stored'};
    });
    return {layers,run,source:sourceUsed,fresh,runner,runActive,runMatches,deviceFresh,
      sllmIdle:deviceFresh&&runner==='stopped'&&observation.sllm===false,
      sllm:deviceFresh?observation.sllm:null,sample:!!state.sample,
      at:sourceUsed==='run'?evidence.run?.updatedAt:models.updatedAt,
      message:sourceUsed==='run'?(run?(runActive?"Settings used to start the current search (running confirmed)":run.status==='ended'?"Start configuration of a completed run":"Start record: current run connection unconfirmed"):"No run record has been received yet."):"Saved configuration: settings for a future run",
      messageKey:sourceUsed==='run'?(run?(runActive?'receipt.active_run':run.status==='ended'?'receipt.ended_run':'receipt.unconfirmed_run'):'receipt.missing_run'):'receipt.stored',
      runtime:rtMatches?rt:null,runtimeFresh:!!rtFresh,io:evidence.io,llm:evidence.llm,storedFresh};
  }
  const statuses={uninstrumented:"No call measurements",running:"Called within the last 15 seconds",idle:"Loaded: waiting for calls",failed:"Failure confirmed",skipped:"Skipped",unloaded:"Unloaded",last:"Last received state",disabled:"Disabled in configuration",blocked:"Requirements need review",observed:"Evaluation recorded",started:"Included in run configuration",configured:"Included in configuration"};
  const statusLabel=status=>Object.hasOwn(statuses,status)?tr('status.'+status,statuses[status]):status;
  const facts=rows=>'<dl class="lg-facts">'+rows.map(([k,v,n])=>'<dt data-help-label>'+esc(k)+'</dt><dd><span data-no-term-help>'+esc(show(v))+'</span>'+(n?'<small>'+esc(n)+'</small>':'')+'</dd>').join('')+'</dl>';
  function inspector(graph,id,mode) {
    const layer=graph.layers.find(l=>l.id===id),research=mode==='researcher',advanced=['developer','researcher'].includes(mode);
    let body='';
    if(layer) {
      const params=layer.params;
      body='<h3 data-no-term-help>'+esc(layer.title)+'</h3><p data-no-term-help>'+esc(presentation(layer,'subtitle'))+'</p>'
        +facts([[tr("fact.condition","Execution condition"),presentation(layer,'condition')],[tr("fact.enabled","Enabled setting"),layer.enabled===true?tr("enabled","On"):layer.enabled===false?tr("disabled","Off"):null],[tr("fact.loaded","Memory loading"),presentation(layer,'loaded')],[tr("fact.execution","Model inference state"),layer.live?statusLabel(layer.status)||tr("call_unknown","Call not confirmed"):tr("state_unknown","Current state unconfirmed")]]);
      if(layer.observation){const o=layer.observation;body+=facts([[tr("fact.basis","State evidence"),layer.live?tr("report.current","Recent report from the current run"):tr("report.historical","Earlier report from the same run: current state unconfirmed")],[tr("fact.reason","Skip or failure reason"),o.reason],[tr("fact.calls_window","Calls in the recent window"),o.stats?.calls_window],[tr("fact.ms_last","Latest call latency (ms)"),o.stats?.ms_last],[tr("fact.ms_avg_window","Average window latency (ms)"),o.stats?.ms_avg_window]]);if(advanced)body+=("<h4>"+esc(tr("applied_heading","Values applied by the runner"))+"</h4>")+facts(Object.entries(obj(o.applied)));}
      if(layer.lastInference)body+=facts([[tr("fact.inference_at","Evaluation timestamp"),layer.lastInference.at],[tr("fact.event_id","Event identifier"),layer.lastInference.event],[tr("fact.stage_score","Stage score"),layer.lastInference.score],[tr("fact.matched","Condition matched"),layer.lastInference.matched]])+("<p class=\"field-help\">"+esc(tr("inference_note","These stage evaluations belong to this run ID. They do not establish whether inference is still running."))+"</p>");
      if(layer.problem)body+='<p class="operation-warning">'+esc(layer.problem)+'</p>';
      if(advanced) {
        body+='<h4>'+ (research?tr("parameters.researcher","Parameters for comparison"):tr("parameters.developer","Model connection parameters"))+'</h4><p class="field-help">'+(graph.source==='run'?tr("parameters.run_note","Model settings recorded at run start. Compare them with the applied values above. Unrecorded values are not shown."):tr("parameters.stored_note","Saved model settings. They may differ from the values currently in use."))+'</p>'
          +facts(parameterDefs.map(([k,label,n])=>[tr('parameter.'+k+'.label',label),params[k],research?tr('parameter.'+k+'.help',n):null]));
        if(!research)body+=facts([[tr("fact.engine","Engine"),layer.engine||params.engine],[tr("fact.card_id","Card identifier"),layer.cardId],[tr("fact.family","Model family"),params.family||params.adapter],[tr("fact.revision","Configuration identifier"),graph.source==='run'?graph.run?.revision:null]]);
        const io=graph.io,ioReady=io?.status==='ready'&&io.cardId===layer.cardId;
        body+=("<h4 data-help-label>"+esc(tr("io.heading","Input/output specification"))+"</h4>");
        if(ioReady) {
          const value=io.value,meta=obj(value.export_meta),contract=obj(value.io_contract);
          body+=facts([[tr("io.basis","Specification evidence"),({verified:tr("io.verified","Device verification recorded"),exported:tr("io.exported","Export artifact available"),declared:tr("io.declared","Card declarations only"),unsupported:tr("io.unsupported_adapter","Adapter unsupported"),unknown:tr("io.unknown_basis","Evidence unconfirmed")})[value.status]||tr("unknown","Unconfirmed")],
            [tr("io.input","Input tensors"),meta.input??contract.input??contract.inputs],[tr("io.output","Output tensors"),meta.output??contract.output??contract.outputs],[tr("io.preprocess","Declared preprocessing"),contract.preprocess],[tr("io.image_size","Declared input size"),contract.image_size],
            ['ONNX opset',meta.opset],[tr("io.hash","Model hash"),meta.onnx_sha256],[tr("io.needs","Required configuration"),value.adapter?.needs]]);
          body+=("<p class=\"field-help\">"+esc(tr("io.note","Specifications registered on the selected model card or recorded during export. Verify separately whether the current run loaded the same file."))+"</p>");
        } else body+='<p>'+esc(io?.status==='unsupported'?tr("io.unsupported","This server cannot provide the selected model's input/output specification."):io?.status==='loading'?tr("io.loading","Loading the selected model's input/output specification."):tr("io.missing","The selected model's input/output specification could not be confirmed."))+'</p>';
        if(research)body+=("<h4>"+esc(tr("run.heading","Recorded execution conditions"))+"</h4>")+facts([[tr("fact.run_id","Run ID"),graph.run?.id],[tr("fact.domain_version","Domain version"),graph.run?.domainVersion],...optionDefs.map(([k,label])=>[tr('option.'+k,label),graph.source==='run'?graph.run?.options[k]:null]),[tr("fact.unknown_fields","Unrecorded fields"),graph.run?.unknown]])+("<a class=\"button secondary-button\" href=\"#experiments\">"+esc(tr("compare_link","Record a comparison in experiment notes"))+"</a>");
        body+=("<a class=\"quiet-link\" href=\"#configuration\">"+esc(tr("configuration_link","Check applied configuration →"))+"</a>");
      } else body+=("<p>"+esc(tr("guided_note","Check the model's role and execution conditions. Detailed parameters are available in the developer and researcher layouts."))+"</p>");
    } else if(id==='sllm'||id==='report'||id==='compile') {
      const purpose=id==='report'?'report':id==='compile'?'query_compile':'edge_alert';
      const llm=graph.llm?.status==='ready'?graph.llm.value:null;
      const binding=graph.source==='run'?graph.run?.llm:llm?.defaults;
      const ref=binding?.[purpose],profile=typeof ref==='string'?llm?.profiles?.[ref]:obj(ref);
      const opts=id==='sllm'?llm?.edge_llm?.generation:graph.source==='run'?graph.run?.llm?.generation?.[purpose]:null;
      const edgeRuntime=graph.runtime?.layers?.find(l=>l.name==='edge_llm');
      body='<h3>'+({sllm:tr("sllm.title","Device sLLM alerts"),report:tr("report.title","Upstream LLM reports"),compile:tr("compile.title","Request interpretation LLM")})[id]+'</h3>'
        +'<p>'+({sllm:tr("sllm.description","Generates alert messages on the device from CV analysis results."),report:tr("report.description","Creates reports from CV events. Device sLLM messages are not included in upstream report inputs."),compile:tr("compile.description","Converts a natural-language request into a search query. This preparation stage runs before a search, not for every frame.")})[id]+'</p>'
        +facts([[tr("fact.confirmed_state","Confirmed state"),id==='sllm'?(graph.sllm===true?tr("service.ready","Service response confirmed"):graph.sllmIdle?tr("service.idle","Waiting for a search: the service may stop to free memory."):graph.sllm===false?tr("service.unavailable","No service response"):tr("service.current_unknown","Current service state unconfirmed")):tr("calls_unavailable","No individual call information")],[tr("fact.loaded","Memory loading"),tr("individual_load_unavailable","No individual model loading information")]]);
      if(advanced)body+=facts([[tr("fact.connection_basis","Connection evidence"),graph.source==='run'?tr("connection.run","Profile ID at run acceptance: details from the current server"):tr("connection.stored","Current server default profile")],[tr("fact.profile","Profile"),typeof ref==='string'?ref:profile?.label],[tr("fact.profile_model","Current profile model"),profile?.model],[tr("fact.protocol","Protocol"),profile?.protocol],[tr("fact.temperature","Temperature"),opts?.temperature],[tr("fact.max_tokens","Maximum output tokens"),opts?.max_tokens],[tr("fact.generation_basis","Generation setting evidence"),opts?tr("generation.server","Values specified in server code"):tr("no_information","No information")]]);
      if(id==='sllm'&&advanced){body+=facts([[tr("fact.declared","Current model declaration"),llm?.edge_llm?.declared],[tr("fact.runner_service","Service state observed by the runner"),edgeRuntime?.applied],[tr("fact.service_at","Service observation"),graph.runtimeFresh?tr("service.separate","Observed as a separate service in the current run"):tr("state_unknown","Current state unconfirmed")]]);}
      body+=("<p class=\"field-help\">"+esc(tr("llm.note","The app chat assistant and server execution LLM use separate connections. An available profile does not mean it is currently being called."))+"</p>");
    } else body=("<h3>"+esc(tr("event.title","CV events"))+"</h3><p>"+esc(tr("event.description","Detection and subsequent evaluation results feed reports and alerts. Lines show the configured flow, not live calls."))+"</p>");
    return ("<aside class=\"lg-inspector\" data-key=\"layer-inspector\" aria-label=\""+esc(tr("inspector.aria","Selected block details"))+"\"><div class=\"lg-inspector-heading\"><span>")+(({developer:tr("inspector.developer","Developer details"),researcher:tr("inspector.researcher","Researcher details")})[mode]||tr("inspector.general","Block description"))+'</span></div>'+body+'</aside>';
  }
  function render(graph,selected,mode='general',view='blocks',source='auto') {
    const block=(id,title,subtitle,kind,status,extra='',label=statusLabel(status))=>'<button type="button" class="lg-block lg-'+kind+' '+status+'" data-layer-node="'+esc(id)+'" data-key="lg-'+esc(id)+'" aria-pressed="'+(selected===id)+'">'
      +'<span class="lg-port" aria-hidden="true"></span><span class="lg-type">'+esc(({detect:tr("kind.detect","CV: detection"),attribute:tr("kind.attribute","CV: evaluation"),custom:tr("kind.custom","CV: extension"),llm:'LLM',event:tr("kind.event","Event")})[kind]||kind)+'</span>'
      +'<strong data-no-term-help>'+esc(title)+'</strong><span class="lg-model" data-no-term-help>'+esc(subtitle)+'</span>'
      +'<span class="lg-state">'+esc(label)+'</span>'+extra+'</button>';
    const arrow='<span class="lg-arrow" aria-hidden="true">→</span>';
    let html=("<section class=\"panel layer-graph\" data-key=\"layer-graph\" aria-label=\""+esc(tr("aria","Layer block view"))+"\"><div class=\"section-heading\"><h2 data-help-label>"+esc(tr("heading","Layer blocks"))+"</h2><span class=\"badge\">")+(graph.sample?tr("sample","Sample state"):tr("read_only","Read only"))+'</span></div>'
      +("<div class=\"lg-toolbar\"><div role=\"group\" aria-label=\""+esc(tr("view.aria","Chain display"))+"\">")+['blocks','list'].map(v=>'<button class="button secondary-button" data-layer-view="'+v+'" aria-pressed="'+(view===v)+'">'+(v==='blocks'?tr("view.blocks","Blocks"):tr("view.list","List"))+'</button>').join('')+'</div>'
      +("<div role=\"group\" aria-label=\""+esc(tr("source.aria","Configuration source"))+"\">")+[['auto',tr("source.auto","Automatic")],['run',tr("source.run","Run start configuration")],['stored',tr("source.stored","Saved configuration")]].map(([id,label])=>'<button class="button secondary-button" data-layer-source="'+id+'" aria-pressed="'+(source===id)+'">'+label+'</button>').join('')+'</div></div>'
      +'<p class="lg-receipt" role="status">'+esc(presentation(graph,'message'))+(graph.fresh?'':(" · "+esc(tr("receipt.stale","Current state needs verification"))))+(graph.at?(" · "+esc(tr("receipt.received","Received"))+" ")+esc(new Date(graph.at).toLocaleTimeString(root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR')):'')+'</p>';
    if(graph.source==='run'&&graph.run&&['developer','researcher'].includes(mode))html+=("<details><summary data-help-label>"+esc(tr("resources.heading","Run record and resource usage"))+"</summary>")+facts([[tr("resources.approved","Approved configuration"),graph.run.approved],[tr("resources.code","Runner code identity"),graph.run.code],[tr("resources.inputs","Input identity"),graph.run.inputs],[tr("resources.range","Run input range"),graph.run.inputRange],[tr("resources.samples","Device resource samples"),graph.run.resources]])+("<p>"+esc(tr("resources.note","Periodic device-wide usage samples. Per-model GPU memory and peaks between samples are not known. Input files are identified by a prefix hash and metadata."))+"</p></details>");
    if(view==='list')return html+'</section>';
    html+=("<div class=\"lg-layout\"><div class=\"lg-canvas\"><div class=\"lg-lane-label\">"+esc(tr("lane.preparation","Request preparation"))+"</div><div class=\"lg-flow lg-preparation\">")
      +block('compile',tr("compile.label","Interpret request"),tr("compile.subtitle","Natural language → execution query"),'llm',"No call information",'',tr("status.uncalled","No call information"))+arrow+("<span class=\"lg-terminal\">"+esc(tr("query_terminal","Search query"))+"</span></div>")
      +("<div class=\"lg-lane-label\">"+esc(tr("lane.video","Video processing: registered chain order"))+"</div><div class=\"lg-flow\" tabindex=\"0\" aria-label=\""+esc(tr("chain.aria","CV model block order"))+"\">")
      +(graph.layers.length?graph.layers.filter(l=>l.kind!=='llm').map(l=>block(l.id,l.title,presentation(l,'subtitle'),l.kind,l.status,'<span class="lg-condition" data-no-term-help>'+esc(presentation(l,'condition'))+'</span><span class="lg-load">'+esc(presentation(l,'loaded'))+'</span>')).join(arrow):("<p class=\"lg-empty\">"+esc(tr("chain.empty","No model stages are available for this source. Select the saved configuration or check the server connection."))+"</p>"))+'</div>'
      +("<div class=\"lg-lane-label\">"+esc(tr("lane.results","Result delivery: separate processing paths"))+"</div><div class=\"lg-branches\">")+block('event',tr("event.title","CV events"),tr("event.subtitle","Detection and evaluation results"),'event',"Forwarding results",'',tr("status.forwarded","Forwarding results"))+'<span class="lg-fork" aria-hidden="true"></span><div class="lg-outputs">'
      +block('sllm',tr("sllm.title","Device sLLM alerts"),tr("sllm.subtitle","Device alert messages"),'llm',graph.sllm===true?"Service response confirmed":graph.sllmIdle?"Waiting for a search: the service may stop to free memory.":graph.sllm===false?"No service response":"Service state unconfirmed",'',graph.sllm===true?tr("service.ready","Service response confirmed"):graph.sllmIdle?tr("service.idle","Waiting for a search: the service may stop to free memory."):graph.sllm===false?tr("service.unavailable","No service response"):tr("service.unknown","Service state unconfirmed"))
      +block('report',tr("report.title","Upstream LLM reports"),tr("report.subtitle","Reports from CV events"),'llm',"No call information",'',tr("status.uncalled","No call information"))+'</div></div>'
      +("<p class=\"field-help\">"+esc(tr("flow_note","Select a block to view model details. Arrows show the registered order; the runner may prioritize detection or skip stages based on conditions. Loading states come from the runner, and call counts cover the last 15 seconds. The graph does not show live progress for each frame."))+"</p></div>")
      +(graph.runtime?("<details class=\"lg-runtime-edges\"><summary>"+esc(tr("runtime.heading","Connections and extra stages reported by the runner"))+"</summary><p>")+ (graph.runtimeFresh?tr("runtime.current","Current run report"):tr("runtime.historical","Historical observation: current state unconfirmed"))+'</p><ul>'+(graph.runtime.graph?.edges||[]).map(e=>'<li>'+esc(e.from)+' → '+esc(e.to)+' · '+esc(e.when||'always')+(e.via?(" · "+esc(tr("runtime.via","Via"))+" ")+esc(e.via):'')+'</li>').join('')+'</ul>'+facts((graph.runtime.layers||[]).filter(n=>!graph.layers.some(l=>l.name===n.name)).map(n=>[n.name,(n.parent?(tr("runtime.parent","Parent")+" ")+n.parent+' · ':'')+(graph.runtimeFresh?(n.execution_state||n.load_state):tr("state_unknown","Current state unconfirmed"))]))+'</details>':'')
      +inspector(graph,selected,mode)+'</div></section>';
    return html;
  }
  function create(bridge,preferences,origin,getContext,redraw) {
    const key='layer-graph-v1:'+encodeURIComponent(origin),saved=obj(preferences.get(key,{}));
    let view=saved.view==='list'?'list':'blocks',source=['auto','run','stored'].includes(saved.source)?saved.source:'auto',selected=text(saved.selected);
    let visible=false,disposed=false,card='',evidence={run:{status:'loading'},llm:{status:'loading'},io:{status:'empty'}};
    const persist=()=>preferences.set(key,{view,source,selected});
    const graph=()=>build(getContext(),evidence,source);
    function sync() {
      if(!visible||disposed)return;
      const g=graph();
      const complete=g.source==='stored'?getContext().models?.status==='ready':['ready','empty'].includes(evidence.run.status);
      if(complete&&!g.layers.some(l=>l.id===selected)&&!['event','sllm','report','compile'].includes(selected))selected=g.layers[0]?.id||'event';
      const next=g.layers.find(l=>l.id===selected)?.cardId||'';
      if(next!==card){card=next;evidence.io={status:next?'loading':'empty',cardId:next};bridge.inspectLayer?.(next);}
    }
    function receive(raw) {
      if(!visible||disposed)return;
      let name;
      try {
        const p=JSON.parse(raw);if(!['run','llm','io','runtime'].includes(p.name))return;
        name=p.name;
        if(p.name==='io'&&p.cardId!==card)return;
        if(!Number.isFinite(Date.parse(p.receivedAt)))throw Error('Invalid receipt');
        const old=evidence[p.name];
        if(p.status==='ready') {
          let value;
          if(p.name==='run')value=normalizeRun(p.data);
          else if(p.name==='runtime'){const r=p.data?.runtime;if(r!=null&&(!text(r.run_id)||!Array.isArray(r.layers)||r.layers.some(n=>!text(n?.name))))throw Error('Invalid runtime');value=r?copy(r):null;}
          else if(p.name==='llm') {if(!p.data?.profiles||!p.data?.defaults)throw Error('Invalid LLM');value=copy(p.data);}
          else {if(p.data?.card_id!==card)throw Error('Invalid IO');value=copy(p.data);}
          evidence[p.name]={status:'ready',value,updatedAt:p.receivedAt,cardId:p.cardId};
        } else evidence[p.name]=p.status==='empty'?{status:'empty'}:{...old,status:['unsupported','denied','offline','invalid'].includes(p.status)?p.status:'invalid'};
      } catch (_) { if(name)evidence[name]={...evidence[name],status:'invalid'}; }
      sync();redraw();
    }
    const click=e=>{
      const b=e.target.closest('[data-layer-node],[data-layer-source],[data-layer-view]');if(!b)return;
      if(b.dataset.layerNode)selected=b.dataset.layerNode;
      if(b.dataset.layerSource)source=b.dataset.layerSource;
      if(b.dataset.layerView)view=b.dataset.layerView;
      sync();persist();redraw();
    };
    const timer=root.setInterval(()=>{if(visible&&!disposed)redraw();},5000);
    bridge.layerEvidenceReady?.connect(receive);document.addEventListener('click',click);
    return {snapshot:()=>({view,source,selected,evidence:copy(evidence),graph:graph()}),sync,
      panel(mode){return render(graph(),selected,mode,view,source);},
      setVisible(value){if(visible===value)return;visible=value;if(value){evidence.run.status=evidence.llm.status='loading';sync();}bridge.watchLayers?.(value);},
      destroy(){disposed=true;root.clearInterval(timer);document.removeEventListener('click',click);bridge.layerEvidenceReady?.disconnect(receive);bridge.watchLayers?.(false);bridge.inspectLayer?.('');}};
  }
  const api={build,render,normalizeRun,create};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  root.EfantasLayerGraph=api;
})(globalThis);
