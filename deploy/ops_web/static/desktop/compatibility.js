/* Native, read-only hardware facts. Controls remain guarded in Python as well. */
(function(root){
  'use strict';
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('compatibility.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(_,name)=>String(values[name]??'{'+name+'}'));
  const unknown=()=>tr('unknown',"Unknown");
  // The unit goes with the value: an unknown reading must not read "Unknown%".
  const percent=value=>typeof value==='number'&&Number.isFinite(value)?value+'%':unknown();
  const mb=v=>Number.isFinite(v)?(v/1024).toFixed(1)+' GiB':unknown();
  const own=(rows,key,fallback)=>Object.hasOwn(rows,key)?rows[key]:fallback;
  // Only native-owned copy carries these sidecars. Raw server facts and errors stay opaque.
  function copy(value,field){
    const key=value?.[field+'_message_key'];
    if(typeof key!=='string'||!key.startsWith('compatibility.'))return value?.[field]??'';
    const values={};
    for(const [name,item] of Object.entries(value[field+'_message_args']||{}))values[name]=item==null?unknown():item;
    return root.EfantasLocale?.t(key,values,value[field]??'')??value[field]??'';
  }
  let state=null,bridge=null;
  const labels={available:['available',"Analysis device verified"],sample:['sample',"Sample practice"],unknown:['pending',"Waiting for compatibility check"],unavailable:['unavailable',"Analysis device disconnected"],unsupported:['unsupported',"Inference unavailable on this device"]};
  function banner(){
    if(!bridge)return '';
    const label=own(labels,state?.target?.state,['title',"Execution environment"]);
    return '<aside class="compat-banner" data-key="compat-banner" role="status"><strong>'+esc(tr(...label))+'</strong><span>'+esc(copy(state?.target,'reason')||tr('banner.body',"Check the OS, GPU, drivers, and analysis device."))+'</span><a href="#settings">'+esc(tr('banner.link',"View compatibility and estimates →"))+'</a></aside>';
  }
  function models(){
    if(!state?.models?.length||!state.fresh)return '';
    const edge=state.edge_llm,observed=edge?.observed;
    const reportStatus=!state.fresh?tr('sllm.unknown',"The current sLLM status is unknown."):observed?.up!==true?tr('sllm.waiting',"Waiting for the sLLM service. Embedded devices prepare it when a search starts and may unload it when the search ends."):edge?.declared?.path&&edge.declared.path!==observed.model_path?tr('sllm.mismatch',"The configured sLLM differs from the observed model. The change may be in progress or may have failed."):tr('sllm.ready',"sLLM service responded");
    return '<section class="panel compatibility-panel" data-key="default-models"><h2>'+esc(tr('models.title',"Default models"))+'</h2><p>'+esc(tr('models.intro',"Choose (default) to use the model configured on the device, or its fallback if none is configured. Review changes in the next execution plan."))+'</p><div class="compat-models">'+state.models.map(row=>'<label>'+esc(copy(row,'label'))+'<select data-default-model="'+esc(row.slot)+'"><option value=""'+(!state.selections[row.slot]?' selected':'')+'>(default): '+esc(!state.selections[row.slot]?row.resolved:row.current||tr('models.deviceDefault',"Device default"))+'</option>'+(state.selections[row.slot]&&!row.options.includes(state.selections[row.slot])?'<option selected disabled value="'+esc(state.selections[row.slot])+'">'+esc(tr('models.missing',"The selected model is unavailable. Choose another model."))+'</option>':'')+row.options.map(id=>'<option value="'+esc(id)+'"'+(state.selections[row.slot]===id?' selected':'')+'>'+esc(id)+'</option>').join('')+'</select><small>'+esc(tr('models.next',"Next plan: {model}",{model:row.resolved}))+'<br>'+esc(tr('models.current',"Current: {model}",{model:row.current||tr('models.notDeployed',"Not deployed")}))+'</small></label>').join('')+'</div><p role="status">'+esc(copy(state,'error'))+'</p><p>'+esc(reportStatus)+'<small>'+esc(tr('models.observed',"Observed model: {model}",{model:observed?.model_path||unknown()}))+'</small></p><a href="#progress">'+esc(tr('models.plan',"Create a plan with these models →"))+'</a></section>';
  }
  function resources(){
    const c=state?.capacity;if(!c)return '';
    const warning=c.risk==='high'?tr('capacity.high',"The upper estimate exceeds available RAM. Choose smaller models, fewer layers, or a smaller input size."):c.risk==='unknown'?tr('capacity.unknown',"There is not enough information to assess available memory."):tr('capacity.allowance',"The estimate fits within currently available RAM. Deployment or builds may require more.");
    return '<section class="panel compatibility-panel" data-key="capacity"><h2>'+esc(tr('capacity.title',"Memory estimate and current usage"))+'</h2><p>'+esc(tr('capacity.intro',"Includes default models, enabled layers, and verification models that may run when needed."))+'</p><strong>'+esc(tr('capacity.range',"Estimated memory for models and video buffers: {low} to {high}",{low:mb(c.low_mb),high:mb(c.high_mb)}))+(c.unknown.length?' + '+esc(tr('capacity.unestimated',"Layers without an estimate: {count}",{count:c.unknown.length})):'' )+'</strong><p class="operation-warning">'+esc(warning)+'</p><p>'+esc(tr('capacity.current',"Current RAM: {used} / {total} | Available RAM: {free} | CPU: {cpu} | GPU: {gpu}",{used:mb(c.ram_used_mb),total:mb(c.ram_total_mb),free:mb(c.free_mb),cpu:percent(c.cpu_pct),gpu:percent(c.gpu_pct)}))+'</p><div class="compat-table"><table><thead><tr><th>'+esc(tr('capacity.layer',"Layer / model"))+'</th><th>'+esc(tr('capacity.estimate',"Estimated memory"))+'</th><th>'+esc(tr('capacity.measurement',"Measurements recorded on the model card"))+'</th></tr></thead><tbody>'+c.layers.map(r=>'<tr><td>'+esc(r.name)+'<small>'+esc(r.card)+'</small></td><td>'+(r.low_mb?mb(r.low_mb)+' ~ '+mb(r.high_mb):esc(tr('capacity.fileUnknown',"File size unknown")))+'</td><td>'+esc([r.latency_ms!=null?tr('capacity.engine',"Engine: {value} ms",{value:r.latency_ms}):null,r.runner_fps!=null?tr('capacity.runner',"Runner: {value} FPS",{value:r.runner_fps}):null,r.tokens_per_s!=null?tr('capacity.tokens','{value} tok/s',{value:r.tokens_per_s}):null,r.latency_s!=null?tr('capacity.sentence',"{value} s/sentence",{value:r.latency_s}):null].filter(Boolean).join(' | ')||tr('capacity.noMeasurement',"No measurements recorded"))+(r.build_resources?'<small>'+esc(tr('capacity.build',"RAM during deployment: baseline {baseline} | mean {steady} | observed peak {peak} | {samples} samples",{baseline:mb(r.build_resources.baseline?.ram_used_mb),steady:mb(r.build_resources.steady?.ram_used_mb),peak:mb(r.build_resources.peak?.ram_used_mb),samples:r.build_resources.samples}))+'</small>':'')+(r.sample?'<small>'+esc(r.sample)+'</small>':'')+'</td></tr>').join('')+'</tbody></table></div><details data-key="capacity-method" data-preserve-open><summary>'+esc(tr('capacity.details',"Method and limitations"))+'</summary><p>'+esc(copy(c,'basis'))+'</p><p>'+esc(copy(c,'note'))+'</p><p>'+esc(tr('capacity.limits',"Some embedded devices share RAM between the CPU and GPU. PC RAM and VRAM are separate. Model replacement or engine builds may require extra memory. Overall FPS differs from detector-only speed. Card measurements are references recorded for the same device ID and may come from another physical device. The current API cannot verify matching GPU and engine hashes."))+'</p></details></section>';
  }
  function render(){
    if(!bridge)return '';
    const h=state?.host,t=state?.target;
    return '<section class="panel compatibility-panel" data-key="compatibility"><h2>'+esc(tr('title',"Execution environment"))+'</h2><p>'+esc(tr('intro',"The app checks the environment at startup and after connecting a device. Unavailable analysis actions stay disabled. Viewing, settings, and stop controls remain available."))+'</p><button class="button secondary-button" data-compat-refresh>'+esc(tr('refresh',"Check again"))+'</button><h3>'+esc(tr('host.title',"PC running the app"))+'</h3>'+(h?'<p>'+esc(tr('host.info',"{os} {release} | {arch} | {cores} CPU cores",{os:h.os,release:h.release,arch:h.arch,cores:h.cores??unknown()}))+'</p><p>'+esc(tr('host.memory',"Available RAM: {available} / {total} | Free app data space: {disk}",{available:mb(h.available_mb),total:mb(h.ram_mb),disk:mb(h.disk_free_mb)}))+'</p><p>'+esc(h.gpus.length?h.gpus.map(g=>tr('host.gpu',"{name} | Driver: {driver} | Free VRAM: {free} / {total}",{name:g.name,driver:g.driver,free:mb(g.free_mb),total:mb(g.total_mb)})).join(' / '):h.gpu_status==='checking'?tr('host.gpuChecking',"Checking NVIDIA GPU…"):tr('host.gpuUnavailable',"No available NVIDIA GPU and driver were found. The app and remote device controls remain available."))+'</p><small>'+esc(tr('host.limits',"C library: {libc} | Local inference currently requires Linux, an NVIDIA GPU, and TensorRT. Windows and macOS installers are not yet available.",{libc:h.libc}))+'</small>':'<p>'+esc(tr('checking',"Checking…"))+'</p>')+'<h3>'+esc(tr('target.title',"Device performing analysis"))+'</h3><p>'+esc(copy(t,'reason'))+'</p><ul class="compat-checks">'+(t?.checks||[]).map(r=>'<li><span class="badge">'+esc(own({pass:tr('check.pass',"Verified"),unknown:tr('check.unknown',"Unknown"),fail:tr('check.fail',"Setup needed"),sample:tr('check.sample',"Practice")},r.state,r.state))+'</span><strong>'+esc(copy(r,'name'))+'</strong><span>'+esc(copy(r,'detail'))+'</span></li>').join('')+'</ul><p>'+esc(tr('target.note',"Prepare any required API keys, accounts, and model files separately. “Unknown” means there is not enough information, rather than confirmed lack of support."))+'</p></section>'+models()+resources();
  }
  function gate(container){
    if(!bridge)return;
    const p=state?.target?.permissions||{},why=copy(state?.target,'reason')||tr('gate.checking',"Checking compatibility.");
    container.querySelectorAll('.layer-graph').forEach(el=>{el.classList.toggle('execution-unavailable',!p.start_search);if(!p.start_search)el.setAttribute('aria-description',why);else el.removeAttribute('aria-description');});
    const groups=[['[data-prompt-action="run"], #prompt-form button[type="submit"], [data-action="new-search-review"], [data-action="restart-review"]',p.start_search],['[data-action="deploy-review"]',p.deploy]];
    for(const [selector,allowed] of groups)if(!allowed)for(const b of container.querySelectorAll(selector)){b.disabled=true;b.title=why;b.setAttribute('aria-description',why);}
  }
  root.EfantasCompatibility={banner,models,resources,render,gate,snapshot:()=>state};
  document.addEventListener('click',e=>{if(e.target.closest('[data-compat-refresh]'))bridge?.recheck();});
  document.addEventListener('change',e=>{if(e.target.matches('[data-default-model]'))bridge?.chooseModel(e.target.dataset.defaultModel,e.target.value);});
  root.EfantasPlatform.ready.then(()=>{
    bridge=root.EfantasPlatform.compatibilityApi;
    if(!bridge)return;
    bridge.stateChanged.connect(raw=>{try{state=JSON.parse(raw);}catch(_){return;}document.dispatchEvent(new Event('compatibility-changed'));});
    bridge.refresh();
  });
})(globalThis);
