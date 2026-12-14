/* Connected-server LLM catalog and installation observation. All I/O is native. */
(function(root){
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const locale=()=>root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR';
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const arr=value=>Array.isArray(value)?value:[];
  const text=value=>value===null||value===undefined?tr('local_models.not_available',"Not available"):typeof value==='object'?JSON.stringify(value):String(value);
  // Server labels, file names, errors and logs are original data, not app copy.
  const copy=value=>text(value);
  const label=(map,key)=>Object.hasOwn(map,key)?(Array.isArray(map[key])?tr(map[key][0],map[key][1]):map[key]):copy(key);
  const finite=value=>typeof value==='number'&&Number.isFinite(value);
  const mb=value=>finite(value)&&value>=0?(value>=1024?(value/1024).toLocaleString(locale(),{maximumFractionDigits:1})+' GB':value.toLocaleString(locale(),{maximumFractionDigits:1})+' MB'):tr('local_models.not_available',"Not available");
  const seconds=value=>finite(value)&&value>=0?(value<60?tr('local_models.seconds',"{value} s",{value:value.toLocaleString(locale(),{maximumFractionDigits:1})}):tr('local_models.minutes',"{value} min",{value:Math.ceil(value/60)})):tr('local_models.not_available',"Not available");
  const badge=(value,tone='')=>'<span class="llm-local-badge '+esc(tone)+'">'+esc(copy(value))+'</span>';
  const facts=rows=>'<dl class="llm-local-facts">'+rows.filter(([,value])=>value!==undefined).map(([key,value])=>'<dt>'+esc(key)+'</dt><dd>'+esc(copy(value))+'</dd>').join('')+'</dl>';
  const details=(key,title,body)=>'<details data-local-llm-disclosure="'+esc(key)+'" data-preserve-open><summary>'+esc(title)+'</summary>'+body+'</details>';
  const button=(action,title,disabled=false,model,className='')=>'<button type="button"'+(className?' class="'+esc(className)+'"':'')+' data-local-llm="'+esc(action)+'"'+(model===undefined?'':' data-model-id="'+esc(model)+'"')+(disabled?' disabled':'')+'>'+esc(title)+'</button>';
  const progressMessages = {
  "previous_request": "Checking the previous local LLM request. Installation or removal will not be sent again.",
  "checking_selection": "Checking the selected model and current server state.",
  "not_sent": "The request was not sent.",
  "requesting_remove": "Requesting model removal on the server.",
  "requesting_vision": "Requesting image-analysis files while keeping the current interpretation model.",
  "requesting_install": "Requesting model installation and activation on the server.",
  "install_accepted": "Installation is in progress. Checking the request record for completion.",
  "install_unconfirmed": "Installation acceptance is unconfirmed. Checking the request record without sending it again.",
  "removing": "The server is removing the model.",
  "installing": "The server is installing the model.",
  "removed": "Model removed. Actual space freed: {freed_mb} MB.",
  "vision_done": "Image-analysis files are ready. The current interpretation model is unchanged.",
  "install_done": "Installation and activation are complete. Check the interpretation results and measured speed.",
  "vision_partial": "Text-model files are ready, but image-input files could not be downloaded. Image analysis is not available yet.",
  "cancelled": "Installation was cancelled. Some downloaded files may remain.",
  "rejected": "The model change request was rejected.",
  "install_failed": "Installation failed. Check the failed stage and current model state.",
  "remove_lookup": "Checking the removal record. The removal request will not be sent again.",
  "cancel_requested": "Cancellation was requested. Wait for the request record to confirm completion.",
  "unknown_acknowledged": "The unresolved record was cleared. This does not confirm that the previous request succeeded. Review the current state before starting a new task."
};
  function progressMessage(state){
    const raw=typeof state.message==='string'?state.message:String(state.message??'');
    const view=state.message_presentation,prefix='local_models.progress.';
    if(state.error||!view||typeof view!=='object'||Array.isArray(view)||view.source!==raw||typeof view.key!=='string'||!view.key.startsWith(prefix))return raw;
    const code=view.key.slice(prefix.length),values=view.values;
    if(!Object.hasOwn(progressMessages,code)||!values||typeof values!=='object'||Array.isArray(values))return raw;
    const sourceLanguage=Object.hasOwn(view,'source_language')?view.source_language:'ko';
    if(!['ko','en'].includes(sourceLanguage))return raw;
    const template=sourceLanguage==='en'?progressMessages[code]:root.EfantasLocaleCatalog?.messages['native.local_llm.progress_source.'+code]?.ko;
    if(typeof template!=='string')return raw;
    if(code==='removed'){
      if(Object.keys(values).length!==1||!Object.hasOwn(values,'freed_mb')||!finite(values.freed_mb)||values.freed_mb<0)return raw;
      const parts=template.split('{freed_mb}');
      if(parts.length!==2)return raw;
      if(!raw.startsWith(parts[0])||!raw.endsWith(parts[1]))return raw;
      const numeric=raw.slice(parts[0].length,parts[1]?raw.length-parts[1].length:undefined);
      if(!/^\d+(?:\.\d+)?(?:e[+-]?\d+)?$/.test(numeric)||Number(numeric)!==values.freed_mb)return raw;
    }else if(Object.keys(values).length||template!==raw)return raw;
    return tr(view.key,raw,values);
  }
  const stages={runtime:['local_models.preparing_runtime',"Preparing runtime"],download:['local_models.downloading_model',"Downloading model"],verify:['local_models.checking_file_integrity',"Checking file integrity"],restart:['local_models.applying_model_and_restarting',"Applying model and restarting"],record:['local_models.checking_applied_model',"Checking applied model"],commit:['local_models.saving_final_configuration',"Saving final configuration"]};
  const verdicts={gpu:['local_models.available_on_gpu',"Available on GPU"],gpu_shared:['local_models.shared_gpu_memory',"Shared GPU memory"],cpu:['local_models.available_on_cpu',"Available on CPU"],too_big:['local_models.not_enough_free_memory',"Not enough free memory"]};
  const purposes={query_compile:['local_models.search_request_interpretation',"Search request interpretation"],report:['local_models.analysis_reports',"Analysis reports"],server_chat:['local_models.log_based_chat',"Log-based chat"],summary:['local_models.periodic_summary',"Periodic summary"],model_pick:['local_models.model_selection',"Model selection"],edge_alert:['local_models.on_device_alerts',"On-device alerts"]};
  const validScore=score=>Number.isInteger(score?.passed)&&Number.isInteger(score?.total)&&score.total>0&&score.passed>=0&&score.passed<=score.total;
  function compatibility(measured,context){
    const compat=measured?.compat;
    if(!validScore(compat))return '<p class="llm-local-note">'+esc(tr('local_models.compatibility_absent',"No app compatibility measurements are available for {context}.",{context}))+'</p>';
    const failed=Object.entries(compat.purposes||{}).filter(([,score])=>validScore(score)&&score.passed<score.total);
    return '<div class="llm-local-compat"><p class="llm-local-score"><strong>'+compat.passed+' / '+compat.total+'</strong>'+esc(tr('local_models.compatible_checks'," app compatibility checks passed "))+'<span>('+esc(context)+')</span></p>'
      +(compat.date?'<p class="llm-local-note">'+esc(tr('local_models.compatibility_test_date',"Compatibility test date:"))+' '+esc(copy(compat.date))+'</p>':'')
      +(failed.length?'<p>'+esc(tr('local_models.some_checks_failed_for_the',"Some checks failed for the following uses."))+'</p><ul>'+failed.map(([name,score])=>'<li><strong>'+esc(label(purposes,name))+'</strong>: '+score.passed+' / '+score.total+tr('local_models.checks_passed'," checks passed")+(arr(score.failures).length?'<ul>'+score.failures.map(failure=>'<li>'+esc(copy(failure))+'</li>').join('')+'</ul>':'')+'</li>').join('')+'</ul>':'<p class="llm-local-note">'+esc(tr('local_models.all_measured_checks_passed_this',"All measured checks passed. This does not guarantee success for every request."))+'</p>')+'</div>';
  }
  function knownModel(state,id){return arr(state.overview?.models).find(m=>m.id===id);}
  function writable(state){return state.connection==='ready'&&state.can_write===true&&!state.busy&&!state.unresolved&&state.overview?.install_supported===true&&state.overview?.mode!=='sample'&&!state.job?.running;}
  function canInstall(state,model){return !!model&&writable(state)&&['gpu','gpu_shared','cpu'].includes(model.fit?.verdict)&&model.fit?.disk_ok!==false;}
  function canRemove(state,model){return !!model&&writable(state)&&model.installed===true&&model.active!==true;}
  function measurement(measured,title){
    if(!measured||typeof measured!=='object')return '<p class="llm-local-note">'+esc(tr('local_models.measurement_absent',"No {title} measurements are available.",{title}))+'</p>';
    const score=measured.interpret,hasScore=Number.isInteger(score?.passed)&&Number.isInteger(score?.total)&&score.total>0;
    return '<section class="llm-local-measurement"><h5>'+esc(title)+'</h5>'+(hasScore?'<p class="llm-local-score"><strong>'+score.passed+' / '+score.total+'</strong>'+esc(tr('local_models.interpretation_checks'," interpretation checks passed"))+'</p>':'<p>'+esc(tr('local_models.no_request_interpretation_score_was',"No request interpretation score was provided."))+'</p>')
      +compatibility(measured,title)+facts([[tr('local_models.test_device',"Test device"),measured.device],[tr('local_models.test_date',"Test date"),measured.date],[tr('local_models.runtime_build',"Runtime build"),measured.build],[tr('local_models.model_loading_time',"Model loading time"),measured.load_s===undefined?undefined:seconds(measured.load_s)],[tr('local_models.average_time_per_request',"Average time per request"),score?.avg_s===undefined?undefined:seconds(score.avg_s)],[tr('local_models.generation_speed',"Generation speed"),measured.tokens_per_s===undefined?undefined:text(measured.tokens_per_s)+tr('local_models.tokens_per_second'," tokens/s")]])
      +(arr(score?.failures).length?'<p>'+esc(tr('local_models.requests_not_handled_in_this',"Requests not handled in this test"))+'</p><ul>'+score.failures.map(value=>'<li>'+esc(copy(value))+'</li>').join('')+'</ul>':'')+'</section>';
  }
  function visionDetails(model){
    const v=model.vision;
    if(!v||v.supported!==true)return '';
    const m=v.measured||{},validRate=n=>Number.isFinite(n)&&n>=0&&n<=1;
    return '<section class="llm-local-vision"><h5>'+esc(tr('local_models.image_input',"Image input"))+'</h5>'
      +'<p>'+esc(v.installed?tr('local_models.image_input_files_ready',"Image input files ready"):tr('local_models.additional_image_input_files_needed',"Additional image input files needed"))+'</p>'
      +facts([[tr('local_models.additional_file_size',"Additional file size"),mb(v.size_mb)],[tr('local_models.image_input_file',"Image input file"),v.file]])
      +(validRate(m.yes_precision)?'<p>'+esc(tr('local_models.precision_of_positive_answers_in',"Precision of positive answers in the test data:"))+' '+esc((m.yes_precision*100).toFixed(1))+'%'+(Number.isInteger(m.n)&&m.n>0?tr('local_models.sample_count'," / {count} samples",{count:m.n}):'')+'</p>':'<p>'+esc(tr('local_models.no_image_verification_measurements_are',"No image verification measurements are available."))+'</p>')
      +'<p class="llm-local-note">'+esc(tr('local_models.these_measurements_do_not_describe',"These measurements do not describe this request or image. Preparing image analysis keeps the current interpretation model."))+'</p></section>';
  }
  function canPrepareVision(state,model){const v=model?.vision;return canInstall(state,model)&&v?.supported===true&&typeof v.installed==='boolean'&&finite(v.size_mb)&&v.size_mb>0;}
  function renderModel(model,state,prefix='catalog'){
    const fit=model.fit||{},cpuFit=fit.verdict==='cpu',primary=cpuFit?model.measured?.cpu:model.measured,score=primary?.interpret;
    const hasScore=Number.isInteger(score?.passed)&&Number.isInteger(score?.total)&&score.total>0;
    const recommended=state.overview?.recommended?.id===model.id;
    // The server marks the model its request interpretation runs on now as active.
    const current=model.active===true;
    const disabledReason=fit.verdict==='too_big'?tr('local_models.the_server_does_not_have',"The server does not have enough free memory to install this model."):fit.disk_ok===false?tr('local_models.the_server_does_not_have_38',"The server does not have enough free disk space to install this model."):!['gpu','gpu_shared','cpu'].includes(fit.verdict)?tr('local_models.the_server_could_not_confirm',"The server could not confirm whether this model can be used."):'';
    return '<article class="llm-local-model'+(current?' llm-local-current':'')+'" data-local-model="'+esc(model.id)+'"><header><h4>'+esc(copy(model.title||model.id))+'</h4><div>'+(current?badge(tr('local_models.current_interpretation_llm',"Current interpretation LLM"),'current-llm'):'')+(recommended?badge(tr('local_models.server_recommendation',"Server recommendation"),'recommended'):'')+(!current&&model.installed?badge(tr('local_models.installed',"Installed")):'')+badge(label(verdicts,fit.verdict),['too_big','gpu_shared'].includes(fit.verdict)?'attention':'')+'</div></header>'
      +'<p>'+esc(copy(fit.label||tr('local_models.check_whether_this_model_can',"Check whether this model can be used.")))+'</p>'+(fit.verdict==='gpu_shared'?'<p class="llm-local-warning">'+esc(tr('local_models.running_video_analysis_at_the',"Running video analysis at the same time may exhaust GPU memory."))+'</p>':'')+(cpuFit?'<p class="llm-local-note">'+esc(tr('local_models.request_interpretation_can_take_tens',"Request interpretation can take tens of seconds on CPU. Compare the test device with the server specifications below."))+'</p>':'')
      +facts([[tr('local_models.model_file_size',"Model file size"),mb(model.size_mb)],[tr('local_models.license',"License"),model.license],[tr('local_models.quantization',"Quantization"),model.quant],[tr('local_models.required_free_disk_space',"Required free disk space"),mb(fit.disk_need_mb)]])
      +(hasScore?'<p class="llm-local-score"><strong>'+score.passed+' / '+score.total+'</strong>'+esc(tr('local_models.interpretation_checks'," interpretation checks passed"))+' <span>('+ (cpuFit?tr('local_models.cpu_measurements',"CPU measurements"):tr('local_models.measurements',"Measurements"))+')</span></p>':'<p class="llm-local-note">'+(cpuFit?tr('local_models.no_cpu_interpretation_measurements_are',"No CPU interpretation measurements are available. GPU scores are not shown as CPU results."):tr('local_models.no_request_interpretation_measurements_are',"No request interpretation measurements are available."))+'</p>')
      +compatibility(primary,cpuFit?tr('local_models.cpu_measurements',"CPU measurements"):tr('local_models.default_measurements_such_as_gpu',"Default measurements, such as GPU"))
      +(primary?facts([[tr('local_models.test_date',"Test date"),primary.date],[tr('local_models.test_device',"Test device"),primary.device],[tr('local_models.average_per_request',"Average per request"),score?.avg_s===undefined?undefined:seconds(score.avg_s)],[tr('local_models.generation_speed',"Generation speed"),primary.tokens_per_s===undefined?undefined:text(primary.tokens_per_s)+tr('local_models.tokens_per_second'," tokens/s")]]):'')
      +(model.recommend===false?'<p class="llm-local-warning">'+esc(tr('local_models.this_model_has_a_lower',"This model has a lower recommendation priority in the server catalog. Review its failed interpretation examples."))+'</p>':'')
      +(model.note?'<p class="llm-local-note">'+esc(copy(model.note))+'</p>':'')
      +details(prefix+'-'+model.id,tr('local_models.test_conditions_and_model_details',"Test conditions and model details"),facts([[tr('local_models.model_source',"Model source"),model.hf_id],[tr('local_models.file',"File"),model.file],[tr('local_models.quantization_provider',"Quantization provider"),model.quantized_by],[tr('local_models.required_runtime_build',"Required runtime build"),model.min_build],[tr('local_models.required_gpu_memory',"Required GPU memory"),mb(fit.need_vram_mb)],[tr('local_models.required_ram',"Required RAM"),mb(fit.need_ram_mb)],[tr('local_models.memory_reserved_for_video_analysis',"Memory reserved for video analysis"),mb(fit.cv_reserve_mb)]])+measurement(model.measured,tr('local_models.default_measurements_such_as_gpu',"Default measurements, such as GPU"))+(model.measured?.cpu?measurement(model.measured.cpu,tr('local_models.cpu_measurements',"CPU measurements")):''))
      +visionDetails(model)
      +(disabledReason?'<p class="llm-local-warning">'+disabledReason+'</p>':'')
      // The primary action opens the same native confirmation as before; installing first when needed.
      +'<div class="llm-local-actions">'+(current?button('install',tr('local_models.review_reapplying_this_model',"Review reapplying this model"),!canInstall(state,model),model.id):button('install',model.installed?tr('local_models.use_for_interpretation',"Use this model for interpretation"):tr('local_models.install_and_use_for_interpretation',"Install and use for interpretation"),!canInstall(state,model),model.id,'llm-local-primary primary-button'))+(model.vision?.supported===true?button('vision',tr('local_models.prepare_image_analysis',"Prepare image analysis"),!canPrepareVision(state,model),model.id):'')+(model.installed?button('remove',tr('local_models.remove_model',"Remove model"),!canRemove(state,model),model.id):'')+'</div>'
      +(model.active?'<p class="llm-local-note">'+esc(tr('local_models.a_model_currently_in_use',"A model currently in use cannot be removed."))+'</p>':'')+'</article>';
  }
  function renderHardware(overview){
    const hw=overview.hardware||{},runtime=overview.runtime||{};
    return '<section class="llm-local-section"><h3>'+esc(tr('local_models.connected_server_specifications',"Connected server specifications"))+'</h3><p>'+esc(tr('local_models.these_specifications_and_installation_locations',"These specifications and installation locations refer to the connected server, not the PC running the app."))+'</p>'
      +facts([[tr('local_models.server_id',"Server ID"),overview.server?.instance_id],[tr('local_models.operating_system',"Operating system"),hw.os],[tr('local_models.cpu_architecture',"CPU architecture"),hw.arch],[tr('local_models.cpu_threads',"CPU threads"),hw.cpu_threads],[tr('local_models.total_ram',"Total RAM"),mb(hw.ram_mb)],[tr('local_models.available_ram',"Available RAM"),mb(hw.ram_available_mb)],[tr('local_models.free_disk_space',"Free disk space"),mb(hw.disk_free_mb)],[tr('local_models.cuda_support_in_the_driver',"CUDA support in the driver"),hw.driver_cuda]])
      +(arr(hw.gpus).length?'<div class="llm-local-gpus">'+hw.gpus.map(gpu=>'<article><strong>'+esc(copy(gpu.name))+'</strong>'+facts([[tr('local_models.gpu_memory',"GPU memory"),mb(gpu.vram_mb)],[tr('local_models.gpu_memory_in_use',"GPU memory in use"),mb(gpu.used_mb)],[tr('local_models.driver',"Driver"),gpu.driver]])+'</article>').join('')+'</div>':'<p>'+esc(tr('local_models.the_server_did_not_report',"The server did not report a GPU. Check below for models that can run on CPU."))+'</p>')
      +'<p>'+badge(overview.external_llm_configured?tr('local_models.external_llm_configured',"External LLM configured"):tr('local_models.external_llm_not_configured',"External LLM not configured"))+'</p><p>'+esc(tr('local_models.a_local_model_on_the',"A local model on the server can interpret requests without an external LLM API. Internet access is needed to download installation files."))+'</p>'
      +details('runtime',tr('local_models.runtime_preparation',"Runtime preparation"),facts([[tr('local_models.installed_runtime',"Installed runtime"),runtime.installed?tr('local_models.available',"Available"):tr('local_models.not_confirmed_by_the_server',"Not confirmed by the server")],[tr('local_models.installed_build',"Installed build"),runtime.installed?.build],[tr('local_models.available_version',"Available version"),runtime.tag],[tr('local_models.build_for_this_server',"Build for this server"),runtime.variant],[tr('local_models.selection_reason',"Selection reason"),runtime.variant_why],[tr('local_models.runtime_download_size',"Runtime download size"),mb(runtime.download_mb)],[tr('local_models.runtime_license',"Runtime license"),runtime.license]])+'<p>'+esc(tr('local_models.an_existing_compatible_runtime_is',"An existing compatible runtime is reused. Download files are reviewed before installation."))+'</p>')+'</section>';
  }
  function renderProgress(state){
    let job=state.job;
    if(job?.command_id===state.receipt?.command_id&&['done','failed','rejected','cancelled'].includes(state.receipt?.state))job={...job,running:false,cancel_requested:false};
    if(!job||job.kind!=='local_llm')return job?.running?'<aside class="llm-local-warning">'+esc(tr('local_models.other_task',"The server is processing another task: {task}. Installation is available after it finishes.",{task:copy(job.title||job.kind)}))+'</aside>':'';
    if(!job.running&&!state.command&&!state.receipt)return '';
    const fileStage=!job.stage||['runtime','download'].includes(job.stage);
    const progress=fileStage?(job.progress||{}):{},pct=finite(progress.pct)?Math.max(0,Math.min(100,progress.pct)):null;
    const stage=(!job.stage||job.stage==='download')&&progress.stage==='verify'?'verify':job.stage||progress.stage;
    return '<section class="llm-local-section" aria-label="'+esc(tr('local_models.local_llm_installation_progress',"Local LLM installation progress"))+'"><h3>'+esc(tr('local_models.installation_progress',"Installation progress"))+'</h3><p class="llm-local-stage" role="status">'+esc(job.running?(state.cancel_requested||job.cancel_requested?tr('local_models.processing_cancellation',"Processing cancellation"):label(stages,stage||tr('local_models.preparing_installation',"Preparing installation"))):tr('local_models.task_finished_check_the_outcome',"Task finished: check the outcome"))+'</p>'
      +(progress.label?'<p>'+esc(copy(progress.label))+'</p>':'')+(job.running?'<progress max="100"'+(pct===null?'':' value="'+pct+'"')+' aria-label="'+esc(tr('local_models.current_file_progress',"Current file progress"))+'"></progress>'+(pct===null?'<p class="llm-local-note">'+esc(tr('local_models.checking_progress',"Checking progress."))+'</p>':'<p>'+pct+'% <span class="llm-local-note">'+esc(tr('local_models.for_the_current_file',"For the current file"))+'</span></p>'):'')
      +facts([[tr('local_models.processed_size',"Processed size"),progress.done_mb===undefined?undefined:mb(progress.done_mb)],[tr('local_models.total_file_size',"Total file size"),progress.total_mb===undefined?undefined:mb(progress.total_mb)],[tr('local_models.transfer_speed',"Transfer speed"),finite(progress.rate_mb_s)?progress.rate_mb_s.toLocaleString(locale(),{maximumFractionDigits:1})+tr('local_models.mb_per_second'," MB/s"):undefined],[tr('local_models.estimated_time_remaining',"Estimated time remaining"),progress.eta_s===undefined?undefined:seconds(progress.eta_s)],[tr('local_models.command_id',"Command ID"),state.command?.command_id||job.command_id]])
      +(job.running?button('cancel',state.cancel_requested||job.cancel_requested?tr('local_models.checking_cancellation_outcome',"Checking cancellation outcome"):tr('local_models.cancel_installation',"Cancel installation"),!state.can_cancel||state.cancel_requested||job.cancel_requested):'')
      +(job.running?'<p class="llm-local-note">'+esc(tr('local_models.downloads_handle_cancellation_promptly_model',"Downloads handle cancellation promptly. Model application stops at the next stage boundary. Cancellation is unavailable once final configuration saving begins."))+'</p>':'')
      +(arr(state.lines).length?details('install-log',tr('local_models.server_task_log',"Server task log"),'<ol class="llm-local-log">'+state.lines.map(line=>'<li>'+(line&&typeof line==='object'?'<time>'+esc(line.t||'')+'</time> '+esc(copy(line.msg??line)):esc(copy(line)))+'</li>').join('')+'</ol>'):'')+'</section>';
  }
  function rollbackState(state){
    const restored=failureDetail(state.receipt).restored_previous;
    if(restored===true)return 'confirmed';
    if(restored===false)return 'failed';
    if(['not_needed','no_previous'].includes(restored))return restored;
    return 'unconfirmed';
  }
  function failureDetail(receipt){
    const result={};
    for(const key of ['failed_stage','restored_previous','active_model','error_code','target'])result[key]=Object.hasOwn(receipt||{},key)?receipt[key]:receipt?.partial?.[key];
    return result;
  }
  function renderResult(state){
    const receipt=state.receipt,result=state.result;
    if(!receipt&&!result&&!state.removal)return '';
    if(state.removal){const removal=state.removal;return '<section class="llm-local-section"><h3>'+esc(tr('local_models.model_removal_outcome',"Model removal outcome"))+'</h3>'+facts([[tr('local_models.model',"Model"),removal.id],[tr('local_models.disk_space_actually_reclaimed',"Disk space actually reclaimed"),mb(removal.freed_mb)]])+(removal.freed_mb===0?'<p>'+esc(tr('local_models.removal_reclaimed_0_mb_hard',"Removal reclaimed 0 MB. Hard links elsewhere may still refer to the same file."))+'</p>':'')+(arr(removal.links_removed).length?'<p>'+esc(tr('local_models.removed_file_links',"Removed file links"))+'</p><ul>'+removal.links_removed.map(link=>'<li>'+esc(copy(link))+'</li>').join('')+'</ul>':'')+'</section>';}
    const outcome=receipt?.state||state.command?.outcome,failed=['failed','rejected','cancelled','unknown'].includes(outcome);
    const visionOnly=state.command?.install_options?.vision===true&&state.command?.install_options?.apply===false;
    const quick=result?.quick_check,partial=receipt?.partial,rollback=rollbackState(state),detail=failureDetail(receipt),removing=state.command?.kind==='remove';
    return '<section class="llm-local-section" aria-label="'+esc(tr('local_models.result_label',"Local LLM {action} outcome",{action:removing?tr('local_models.removal',"Removal"):tr('local_models.installation',"Installation")}))+'"><h3>'+esc(tr('local_models.result_title',"{action} outcome",{action:removing?tr('local_models.removal',"Removal"):tr('local_models.installation',"Installation")}))+'</h3>'+badge(label(removing?{done:tr('local_models.removal_complete',"Removal complete"),failed:tr('local_models.removal_failed',"Removal failed"),rejected:tr('local_models.removal_request_rejected',"Removal request rejected"),unknown:tr('local_models.outcome_needs_confirmation',"Outcome needs confirmation"),in_progress:tr('local_models.removal_in_progress',"Removal in progress")}:{done:tr('local_models.installation_complete',"Installation complete"),failed:tr('local_models.installation_failed',"Installation failed"),rejected:tr('local_models.installation_request_rejected',"Installation request rejected"),cancelled:tr('local_models.installation_cancelled',"Installation cancelled"),unknown:tr('local_models.outcome_needs_confirmation',"Outcome needs confirmation"),in_progress:tr('local_models.installation_in_progress',"Installation in progress")},outcome||tr('local_models.checking_outcome',"Checking outcome")),failed?'attention':'')
      +(receipt?.error?'<p class="llm-local-warning">'+esc(copy(receipt.error))+'</p>':'')
      +(receipt?.reason?facts([[tr('local_models.rejection_reason',"Rejection reason"),label({unknown_model:tr('local_models.unknown_model',"The selected model is not available on this server. Refresh the model list and select it again."),server_instance_mismatch:tr('local_models.the_current_server_differs_from',"The current server differs from the reviewed server."),target_mismatch:tr('local_models.the_current_target_differs_from',"The current target differs from the reviewed target."),job_running:tr('local_models.another_task_is_running_on',"Another task is running on the server."),in_use:tr('local_models.this_model_is_currently_in',"This model is currently in use.")},receipt.reason)+' ('+copy(receipt.reason)+')']]):'')
      +(failed?facts([[tr('local_models.failed_stage',"Failed stage"),detail.failed_stage??receipt?.cancelled_at_stage],[tr('local_models.recovery_outcome',"Recovery outcome"),detail.restored_previous],[tr('local_models.error_code',"Error code"),detail.error_code],[tr('local_models.application_target',"Application target"),detail.target],[tr('local_models.configured_model',"Configured model"),detail.active_model?.configured],[tr('local_models.running_model',"Running model"),detail.active_model?.running],[tr('local_models.runtime_state',"Runtime state"),detail.active_model?.runtime_state]]):'')
      +(result?facts([[tr('local_models.model',"Model"),result.title||result.model],[tr('local_models.license',"License"),result.license],[tr('local_models.installed_file_size',"Installed file size"),result.installed?.size_mb===undefined?undefined:mb(result.installed.size_mb)],[tr('local_models.runtime_build',"Runtime build"),result.runtime?.build],[tr('local_models.application_location',"Application location"),result.applied?.target===undefined?undefined:label({pc_local:tr('local_models.connected_server_pc_interpretation_reports',"Connected server PC: interpretation, reports, and on-device text"),request_server:tr('local_models.request_interpretation_server_separate_from',"Request interpretation server, separate from the embedded device")},result.applied.target)],[tr('local_models.verified_generation_speed',"Verified generation speed"),result.applied?.verified?.tokens_per_s===undefined?undefined:result.applied.verified.tokens_per_s+tr('local_models.tokens_per_second'," tokens/s")]]):'')
      +(visionOnly?'<p class="llm-local-note">'+esc(tr('local_models.only_image_analysis_files_were',"Only image analysis files were prepared. The request interpretation model is unchanged."))+'</p>':'')
      +(result?.installed?.mmproj_error?'<p class="llm-local-warning">'+esc(tr('local_models.image_input_files_were_not',"Image input files were not downloaded. Image verification is not available yet."))+' '+esc(copy(result.installed.mmproj_error.code))+'</p>':'')
      +(quick?'<h4>'+esc(tr('local_models.post_installation_interpretation_checks',"Post-installation interpretation checks"))+'</h4><p class="llm-local-score"><strong>'+esc(quick.passed)+' / '+esc(quick.total)+'</strong>'+esc(tr('local_models.checks_passed'," checks passed"))+'</p>'+(finite(quick.passed)&&finite(quick.total)&&quick.passed<quick.total?'<p class="llm-local-warning">'+esc(tr('local_models.installation_finished_but_some_interpretation',"Installation finished, but some interpretation checks failed. Review the items below."))+'</p>':'')+'<ol>'+arr(quick.rows).map(row=>'<li>'+badge(row.pass===true?tr('local_models.passed',"Passed"):row.pass===false?tr('local_models.failed',"Failed"):tr('local_models.needs_attention',"Needs attention"),row.pass===true?'success':'attention')+' '+esc(copy(row.text))+' '+esc(seconds(row.seconds))+(row.why?' <span>'+esc(copy(row.why))+'</span>':'')+'</li>').join('')+'</ol>':removing||visionOnly?'':'<p class="llm-local-note">'+esc(tr('local_models.post_installation_interpretation_check_results',"Post-installation interpretation check results are not available yet."))+'</p>')
      +(failed&&!removing?rollback==='confirmed'?'<p class="llm-local-notice">'+esc(tr('local_models.the_server_confirmed_restoration_of',"The server confirmed restoration of the previous model."))+'</p>':rollback==='failed'?'<p class="llm-local-warning">'+esc(tr('local_models.the_previous_model_could_not',"The previous model could not be restored. Check the current configuration and running model."))+'</p>':rollback==='not_needed'?'<p class="llm-local-notice">'+esc(tr('local_models.the_task_ended_before_changing',"The task ended before changing model settings, so restoration was unnecessary."))+'</p>':rollback==='no_previous'?'<p class="llm-local-note">'+esc(tr('local_models.there_is_no_previous_model',"There is no previous model to restore. Check the current settings and runtime state."))+'</p>':'<p class="llm-local-note">'+esc(tr('local_models.restoration_of_the_previous_model',"Restoration of the previous model is unconfirmed. Check the current model and server log."))+'</p>':'')
      +(partial?details('partial-result',tr('local_models.partial_task_details',"Partial task details"),'<pre>'+esc(JSON.stringify(partial,null,2))+'</pre>'):'')+'</section>';
  }
  const initial=()=>({connection:'unavailable',can_write:false,busy:false,unresolved:false,message:'',error:null,overview:null,job:null,lines:[],command:null,receipt:null,result:null,removal:null,can_cancel:false,cancel_requested:false});
  function create(bridge,onChange=()=>{}){
    let state=initial(),disposed=false,started=false,watching=false,focus=null,appErrorKey='';
    const bound=new WeakSet(),opened=new Set();
    const emit=()=>{if(!disposed)onChange();};
    function accept(packet){
      if(disposed)return;
      try{const next=typeof packet==='string'?JSON.parse(packet):packet;if(!next||typeof next!=='object'||Array.isArray(next))throw Error();state={...initial(),...next};appErrorKey='';emit();}
      catch(_){appErrorKey='local_models.the_local_llm_state_could';state.error={code:'response_invalid',message:"The local LLM state could not be read. Check the connection again."};emit();}
    }
    function invoke(method,...args){if(disposed)return;if(typeof bridge?.[method]!=='function'){appErrorKey='local_models.local_llm_management_is_unavailable';state.error={code:'bridge_unavailable',message:"Local LLM management is unavailable. Check the server connection and app version."};emit();return;}try{bridge[method](...args);}catch(_){appErrorKey='local_models.the_request_could_not_be';state.error={code:'bridge_failed',message:"The request could not be sent. Check the server state again."};emit();}}
    function start(){if(started||disposed)return;started=true;bridge?.stateChanged?.connect?.(accept);if(typeof bridge?.getState==='function')bridge.getState(accept);}
    function watch(value){if(disposed)return;const next=!!value;start();if(next===watching)return;watching=next;invoke('watch',watching);}
    function action(name,id){
      if(disposed)return;
      if(name==='refresh'){if(!state.busy)invoke('refresh');return;}
      if(name==='install'){const model=knownModel(state,id);if(canInstall(state,model))invoke('install',model.id);return;}
      if(name==='vision'){const model=knownModel(state,id);if(canPrepareVision(state,model))invoke('installVision',model.id);return;}
      if(name==='remove'){const model=knownModel(state,id);if(canRemove(state,model))invoke('remove',model.id);return;}
      if(name==='cancel'&&state.can_cancel&&!state.cancel_requested&&state.job?.kind==='local_llm'&&state.job.running&&!state.job.cancel_requested)invoke('cancelInstall');
      if(name==='acknowledge'&&state.unresolved&&!state.busy&&!state.job?.running)invoke('acknowledgeUnknown');
    }
    function saveView(){const container=root.document?.getElementById('local-llm');if(!container)return;container.querySelectorAll('details[data-local-llm-disclosure]').forEach(node=>{if(node.open)opened.add(node.dataset.localLlmDisclosure);else opened.delete(node.dataset.localLlmDisclosure);});const active=root.document.activeElement;if(active&&container.contains(active)){const action=active.dataset?.localLlm;if(action)focus={action,id:active.dataset.modelId};}}
    function render(){
      saveView();const overview=state.overview;
      let html='<section id="local-llm" class="local-llm panel app-settings-card" aria-labelledby="local-llm-heading"><header><h2 id="local-llm-heading" data-help-label>'+esc(tr('local_models.local_llm',"Local LLM"))+'</h2><p>'+esc(tr('local_models.prepare_a_model_on_the',"Prepare a model on the connected server to interpret requests without an external LLM."))+'</p></header>';
      html+='<div class="llm-local-toolbar">'+button('refresh',tr('local_models.refresh_server_state',"Refresh server state"),state.busy||state.connection==='unavailable')+'<span role="status">'+esc(progressMessage(state)||({unavailable:tr('local_models.connect_to_an_execution_server',"Connect to an analysis server first."),checking:tr('local_models.checking_server_specifications_and_model',"Checking server specifications and model catalog."),unsupported:tr('local_models.this_server_does_not_support',"This server does not support local LLM assistance."),error:tr('local_models.check_the_server_connection',"Check the server connection."),ready:tr('local_models.showing_information_reported_by_the',"Showing information reported by the connected server.")}[state.connection]||tr('local_models.checking_server_state',"Checking server state")))+' </span></div>';
      if(state.connection==='unavailable')html+='<p><a href="#connections">'+esc(tr('local_models.connect_a_device',"Connect a device"))+'</a></p>';
      if(state.error)html+='<aside class="llm-local-warning" role="alert"><p>'+esc(appErrorKey?tr(appErrorKey,state.error.message):state.error.message)+'</p>'+details('error',tr('common.technical_details',"Technical details"),facts([[tr('local_models.error_code',"Error code"),state.error.code],[tr('local_models.rejection_reason',"Rejection reason"),state.error.details?.reason]])+(state.error.details?'<pre>'+esc(JSON.stringify(state.error.details,null,2))+'</pre>':''))+'</aside>';
      if(overview){
        html+=renderHardware(overview);
        html+='<aside class="llm-local-notice">'+(overview.mode==='remote_device'?'<strong>'+esc(tr('local_models.application_location_request_interpretation_server',"Application location: request interpretation server"))+'</strong><p>'+esc(tr('local_models.this_changes_the_connected_interpretation',"This changes the connected interpretation server’s local LLM. It does not install or change models on the remote embedded device."))+'</p>':overview.mode==='pc_local'?'<strong>'+esc(tr('local_models.application_location_connected_server_pc',"Application location: connected server PC"))+'</strong><p>'+esc(tr('local_models.interpretation_reports_and_on_device',"Interpretation, reports, and on-device text share this local LLM. Changing the model applies to all these tasks."))+'</p>':'<strong>'+esc(tr('local_models.sample_or_read_only_mode',"Sample or read-only mode"))+'</strong><p>'+esc(tr('local_models.you_can_browse_the_catalog',"You can browse the catalog, but cannot install or remove models in this view."))+'</p>')+'</aside>';
        if(overview.mode==='sample'||overview.install_supported!==true)html+='<p class="llm-local-warning">'+(overview.mode==='sample'?tr('local_models.real_models_cannot_be_installed',"Real models cannot be installed or removed on a sample server."):tr('local_models.the_server_does_not_support',"The server does not support model installation."))+'</p>';
        else if(!state.can_write)html+='<p class="llm-local-note">'+esc(tr('local_models.this_connection_is_read_only',"This connection is read-only. Check deployment permissions in Connection settings to install or change models."))+'</p>';
        const recommended=knownModel(state,overview.recommended?.id);
        const cpuRecommendation=recommended?.fit?.verdict==='cpu';
        html+='<section class="llm-local-section"><h3>'+esc(tr('local_models.recommended_model_for_this_server',"Recommended model for this server"))+'</h3><p>'+esc(cpuRecommendation?tr('local_models.the_server_recommended_a_model',"The server recommended a model that can run on CPU. Review the CPU measurements below."):copy(overview.recommended?.why||tr('local_models.no_recommended_model_was_confirmed',"No recommended model was confirmed.")))+'</p>'+(cpuRecommendation&&overview.recommended?.why?details('recommendation-reason',tr('local_models.server_recommendation_basis_default_measurements',"Server recommendation basis (default measurements, such as GPU)"),'<p>'+esc(tr('local_models.these_scores_are_not_measured',"These scores are not measured CPU results."))+'</p><p>'+esc(copy(overview.recommended.why))+'</p>'):'')+(recommended?renderModel(recommended,state,'recommended'):'<p>'+esc(tr('local_models.check_the_catalog_for_an',"Check the catalog for an available model or use an external LLM."))+'</p>')+'</section>';
        html+='<p class="llm-local-note">'+esc(tr('local_models.interpretation_scores_come_from_this',"Interpretation scores come from this project’s test requests on the listed device. They are not general rankings and do not guarantee the same speed or scores on this server. Review CPU and GPU results separately."))+'</p>';
        html+=details('model-catalog',tr('local_models.catalog_count',"All models ({count})",{count:arr(overview.models).length}),'<div class="llm-local-models">'+arr(overview.models).map(model=>renderModel(model,state)).join('')+'</div>');
      }
      if(state.unresolved)html+='<aside class="llm-local-warning"><h3>'+esc(tr('local_models.check_the_previous_request_s',"Check the previous request’s outcome"))+'</h3><p>'+esc(tr('local_models.the_installation_or_removal_outcome',"The installation or removal outcome is uncertain, so the same request is not resent. Check the server state and current model before starting another task."))+'</p>'+button('acknowledge',tr('local_models.confirm_current_state_and_allow',"Confirm current state and allow a new task"),state.busy||state.job?.running)+'</aside>';
      return html+renderProgress(state)+renderResult(state)+'</section>';
    }
    function afterRender(){const container=root.document?.getElementById('local-llm');if(!container||disposed)return;start();if(!bound.has(container)){bound.add(container);container.addEventListener('click',event=>{const target=event.target.closest?.('[data-local-llm]');if(target&&container.contains(target)&&!target.disabled)action(target.dataset.localLlm,target.dataset.modelId);});}container.querySelectorAll('details[data-local-llm-disclosure]').forEach(node=>{if(opened.has(node.dataset.localLlmDisclosure))node.open=true;});if(focus){const node=Array.from(container.querySelectorAll('[data-local-llm]')).find(node=>node.dataset.localLlm===focus.action&&node.dataset.modelId===focus.id);node?.focus?.({preventScroll:true});focus=null;}}
    return {render,afterRender,watch,action,accept,snapshot:()=>JSON.parse(JSON.stringify(state)),destroy(){if(disposed)return;disposed=true;try{if(watching)bridge?.watch?.(false);bridge?.stateChanged?.disconnect?.(accept);}catch(_){}state=initial();}};
  }
  const api={create,progressMessage,renderModel,renderHardware,renderProgress,renderResult,measurement,compatibility,rollbackState,canInstall,canRemove,canPrepareVision,visionDetails,mb,seconds};
  root.EfantasLocalLLM=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof window!=='undefined'?window:globalThis);
