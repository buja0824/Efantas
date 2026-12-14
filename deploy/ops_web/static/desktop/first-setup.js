/* A preparation overview shared by all roles; download consent stays local. */
(function(root){
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('setup.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,k)=>Object.hasOwn(values,k)?String(values[k]):all);
  const stateNames={ready:['state.ready',sourceCopy("setup.state.ready","Ready")],missing:['state.missing',sourceCopy("te.library.needs_setup","Setup needed")],incomplete:['state.incomplete',sourceCopy("setup.state.incomplete","Some files need preparation")]};
  const uses={allowed:['use.allowed',sourceCopy("setup.use.allowed","Marked as allowing commercial use")],unknown:['use.unknown',sourceCopy("te.use.unknown","Commercial use unconfirmed")],restricted:['use.restricted',sourceCopy("setup.use.restricted","Check usage restrictions")],not_allowed:['use.not_allowed',sourceCopy("setup.use.not_allowed","Marked as prohibiting commercial use")]};
  const features={count_and_find:['feature.count_and_find',sourceCopy("setup.feature.count_and_find","Find and count people or vehicles")],attributes:['feature.attributes',sourceCopy("setup.feature.attributes","Color and clothing conditions")],open_vocabulary:['feature.open_vocabulary',sourceCopy("setup.feature.open_vocabulary","Find new objects")],plate_text:['feature.plate_text',sourceCopy("setup.feature.plate_text","License plate text conditions")],person_relink:['feature.person_relink',sourceCopy("setup.feature.person_relink","Link a person's tracking fragments within one video")],natural_language:['feature.natural_language',sourceCopy("setup.feature.natural_language","Interpret natural language requests")]};
  const phases={queued:['phase.queued',sourceCopy("te.phase.queued","Queued")],planning:['phase.planning',sourceCopy("te.phase.planning","Checking required files")],downloading:['phase.downloading',sourceCopy("te.phase.downloading","Downloading")],checking:['phase.checking',sourceCopy("te.phase.checking","Checking downloaded files")],verifying:['phase.verifying',sourceCopy("te.phase.checking","Checking downloaded files")],registering:['phase.registering',sourceCopy("te.phase.registering","Registering")]};
  const name=(names,value)=>names[value]?tr(...names[value]):value;
  const button=(action,text,disabled=false,extra='')=>'<button class="button secondary-button" data-first-setup="'+action+'"'+(disabled?' disabled':'')+extra+'>'+esc(text)+'</button>';
  const mb=v=>Number.isFinite(v)?(v/1e6).toFixed(1)+' MB':tr('progress.checking',"Checking");
  function progressView(p){
    if(!p||typeof p!=='object')return '';
    const pct=Number.isFinite(p.percent)?Math.max(0,Math.min(100,p.percent)):null;
    const rate=Number.isFinite(p.rate_bytes_per_s)&&p.rate_bytes_per_s>0?(p.rate_bytes_per_s/1e6).toFixed(1)+' MB/s':'';
    const duration=Number.isFinite(p.eta_s)?(p.eta_s>=60?tr('progress.minutes',"{value} min",{value:Math.round(p.eta_s/60)}):tr('progress.seconds',"{value} sec",{value:Math.round(p.eta_s)})):'';
    const eta=duration?' : '+tr('progress.remaining',"About {duration} remaining",{duration}):'';
    return '<div class="first-setup-progress"><p><strong>'+esc(name(phases,p.phase))+'</strong>'+(p.cancel_requested?' : '+esc(tr('progress.cancel_requested',"Cancellation requested")):'')+'</p>'
      +(pct!==null?'<progress max="100" value="'+pct.toFixed(1)+'" aria-label="'+esc(tr('progress.amount',"Downloaded amount"))+'">'+pct.toFixed(1)+'%</progress>':'<progress aria-label="'+esc(tr('progress.preparing',"Preparing the model"))+'"></progress>')
      +'<p>'+(pct!==null?esc(pct.toFixed(1))+'% : ':'')+esc(mb(p.bytes_done))+' / '+esc(mb(p.bytes_total))+(Number.isFinite(p.files_total)?' : '+esc(tr('progress.files',"Files {done}/{total}",{done:p.files_done,total:p.files_total})):'' )+(rate?' : '+esc(rate):'')+esc(eta)+'</p></div>';
  }
  function render(state,mode='general',compact=false,consents={}){
    if(!state)return '';
    const message=state.message_key?(root.EfantasLocale?.t(state.message_key,state.message_values||{},state.message)||state.message):state.message;
    if(compact&&['waiting','unsupported'].includes(state.status))return '';
    if(compact&&state.status==='ready'&&!state.next&&!state.command)return '';
    if(compact)return '<section class="panel first-setup-summary" data-key="first-setup-summary"><p><strong>'+esc(tr('summary.title',"Analysis preparation:"))+'</strong> '+esc(state.status==='ready'?(state.next?tr('summary.required',"Prepare the required models before analysis."):tr('summary.complete',"Required setup is complete. Set up optional features as needed.")):message||tr('summary.loading',"Checking preparation status."))+'</p><a class="button secondary-button" href="#preparation">'+esc(tr('summary.open',"Review preparation"))+'</a></section>';
    const expert=['developer','researcher'].includes(mode),busy=state.busy===true;
    let html='<div class="page-heading" data-key="heading"><div><div class="eyebrow">'+esc(tr('heading.eyebrow',"Getting ready"))+'</div><h1>'+esc(tr('heading.title',"Analysis preparation"))+'</h1><p>'+esc(tr('heading.description',"Prepare the required models first, then add the features you need. These models run on the connected server."))+'</p></div></div><section class="panel first-setup-status" data-key="setup-status" aria-live="polite"><p role="'+(['error','offline'].includes(state.status)?'alert':'status')+'">'+esc(message||tr('status.waiting',"Connect to a server to check preparation status."))+'</p>'+button('refresh',tr('action.refresh',"Check preparation again"),state.status==='loading')+'</section>';
    const error=state.server_error||state.last_result?.error;
    if(error&&typeof error==='object')html+='<details class="first-setup-server-error" data-preserve-open><summary>'+esc(tr('error.original',"View server response"))+'</summary>'+(error.code?'<code>'+esc(error.code)+'</code>':'')+(error.message?'<p>'+esc(error.message)+'</p>':'')+((error.details??error.detail)!==undefined?'<pre>'+esc(JSON.stringify(error.details??error.detail,null,2))+'</pre>':'')+'</details>';
    if(state.status==='ready'){
      if(state.write_enabled===false)html+='<p class="form-error" role="alert">'+esc(tr('permission.disabled',"Model preparation is disabled for this connection. Enable it in the advanced device connection settings."))+'</p><a class="button secondary-button" href="#connections">'+esc(tr('action.connections',"Review connection settings"))+'</a>';
      html+='<section class="panel first-setup-features"><h2>'+esc(tr('features.title',"Available features"))+'</h2><ul>'+Object.entries(state.features||{}).map(([id,ready])=>'<li><strong>'+esc(name(features,id))+'</strong><span>'+esc(ready?tr('state.ready',"Ready"):tr('state.additional',"Additional preparation needed"))+'</span></li>').join('')+'</ul><p>'+esc(tr('features.note',"Ready means the required files are present. Each request is checked again in its execution plan."))+'</p></section>';
      html+='<div class="first-setup-items">'+(state.items||[]).map(row=>{
        const m=row.model||{},how=row.how||{},blocked=!state.can_prepare||busy,ready=row.state==='ready';
        const next=row.id===state.next;
        let actions='';
        if(!ready&&how.kind==='download')actions='<label class="first-setup-consent"><input type="checkbox" data-setup-consent="'+esc(row.id)+'"'+(consents[row.id]?' checked':'')+(blocked?' disabled':'')+'><span>'+esc(tr('consent.download',"I agree to download this model from the internet."))+'</span></label>'+button('download',tr('action.download',"Prepare model"),blocked||!consents[row.id],' data-item="'+esc(row.id)+'"');
        if(!ready&&how.kind==='deploy')actions=button('deploy',row.id==='detector'?tr('action.detector_engine',"Prepare detector engine"):tr('action.deploy',"Open model preparation"),blocked||state.can_deploy===false,' data-item="'+esc(row.id)+'"')
          +(state.can_deploy===false&&state.deploy_blocker?'<p class="first-setup-deploy-wait" role="status">'+esc(tr('deploy.waiting',"Preparation will be available after the runtime check. The button will turn on when it is ready."))+'</p><details data-preserve-open><summary>'+esc(tr('deploy.details',"Runtime check details"))+'</summary><p>'+esc(state.deploy_blocker)+'</p><a href="#settings">'+esc(tr('action.compatibility',"Check compatibility"))+'</a></details>':'')
          +'<p class="field-help">'+esc(row.id==='detector'?tr('deploy.detector_repair_note',"Prepare the currently selected detector engine. Review its model, license and revision on the next screen before submitting."):tr('deploy.note',"Review the model and current configuration before starting preparation. The default detector may take a few minutes, depending on the device."))+'</p>';
        if(!ready&&how.kind==='settings')actions='<a class="button secondary-button" href="#settings">'+esc(tr('action.llm',"Open LLM connection settings"))+'</a>';
        if(!ready&&how.kind==='command')actions='<p>'+esc(tr('install.required',"Prepare the server installation environment first."))+'</p><a class="button secondary-button" href="#connections">'+esc(tr('action.install',"Device connection and installation"))+'</a>'+(how.command?'<details data-preserve-open><summary>'+esc(tr('install.command',"View installation command"))+'</summary><pre>'+esc(how.command)+'</pre></details>':'');
        if(expert&&how.note)actions+='<details data-key="setup-how-note-'+esc(row.id)+'" data-preserve-open><summary>'+esc(tr('install.guidance',"Preparation guidance"))+'</summary><p>'+esc(how.note)+'</p></details>';
        const revisions=expert?'<details data-key="setup-revisions-'+esc(row.id)+'" data-preserve-open><summary>'+esc(tr('model.details',"Model revision and source"))+'</summary><dl><dt>'+esc(tr('model.checked_revision',"Reviewed model revision"))+'</dt><dd>'+esc(m.checked_revision||tr('model.no_info',"No information"))+'</dd><dt>'+esc(tr('model.actual_revision',"Downloaded revision"))+'</dt><dd>'+esc(m.revision||tr('model.not_downloaded',"Not downloaded yet"))+'</dd></dl></details>':'';
        return '<section class="panel first-setup-item'+(next?' first-setup-next':'')+'" data-key="setup-'+esc(row.id)+'"><h2>'+esc(row.title||row.id)+' <span class="badge">'+esc(row.required?tr('item.required',"Required"):tr('item.optional',"Optional"))+'</span></h2><p class="first-setup-state">'+esc(name(stateNames,row.state))+(next?' : '+esc(tr('item.next',"Next item to prepare")):'')+'</p><p>'+esc(row.needed_for||'')+'</p>'+(Object.keys(m).length?(m.card_id?'<p class="first-setup-model">'+esc(m.card_id)+'</p>':'')+'<dl><dt>'+esc(tr('model.license',"License"))+'</dt><dd>'+esc(m.license||tr('model.unverified',"Unverified"))+'</dd><dt>'+esc(tr('model.commercial',"Commercial use"))+'</dt><dd>'+esc(uses[m.commercial_use]?name(uses,m.commercial_use):tr('use.unknown',"Check commercial use"))+'</dd><dt>'+esc(tr('model.size',"Model size"))+'</dt><dd>'+esc(Number.isFinite(m.size_mb)?m.size_mb.toFixed(1)+' MB':tr('model.no_info',"No information"))+'</dd></dl>'+revisions+(m.source?'<details data-preserve-open><summary>'+esc(tr('model.source',"Model source"))+'</summary><p>'+esc(m.source)+'</p></details>':''):'')+(row.note?'<p class="field-help">'+esc(row.note)+'</p>':'')+(m.revision_matches_checked===false?'<p class="form-error" role="alert">'+esc(tr('model.revision_mismatch',"The downloaded revision differs from the reviewed revision. Check the license and behavior again."))+'</p>':'')+actions+(!row.required&&!ready?'<p class="field-help">'+esc(tr('item.optional_note',"You can skip preparation if you do not need this feature."))+'</p>':'')+'</section>';
      }).join('')+'</div>';
    }
    if(state.command)html+='<section class="panel first-setup-command" aria-live="polite"><h2>'+esc(tr('command.title',"Model preparation request"))+'</h2>'+progressView(state.progress)+'<p>'+esc(tr('command.note',"Progress and completion are checked against server records. You can cancel while downloading. Partial files are removed on cancellation."))+'</p>'+button('recover',tr('action.recover',"Check command record"),state.status!=='ready')+(state.can_cancel?button('cancel',tr('action.cancel',"Cancel download")):'')+(['not_received','interrupted'].includes(state.command_state)?button('acknowledge',tr('action.acknowledge',"I reviewed the preparation status and result")):'')+'</section>';
    if(state.last_result)html+='<p role="status">'+esc(tr('command.recent',"Recent preparation request:"))+' '+esc(state.last_result.item)+' : '+esc(state.last_result.state==='succeeded'?tr('result.complete',"Complete"):state.last_result.state==='cancelled'?tr('result.cancelled',"Cancelled"):tr('result.failed',"Failed"))+'</p>';
    return html+'<div class="first-setup-finish"><a class="button primary" href="#photo-tasks">'+esc(tr('action.analysis',"Go to photo and video analysis"))+'</a> <a class="button secondary-button" href="#roadmap">'+esc(tr('action.roadmap',"View the start roadmap"))+'</a><p>'+esc(tr('finish.note',"You can prepare optional models later."))+'</p></div>';
  }
  function consentBinding(row){
    const model=row.model||{},how=row.how||{};
    // Display text and suggested commands do not authorize work. Bind consent to
    // the actual model and operation; revisions, license, source, state, or body
    // changes still invalidate it. Use stable keys so translated response order is harmless.
    const actualModel={};for(const key of ['card_id','license','commercial_use','size_mb','revision','checked_revision','revision_matches_checked','source'])if(Object.hasOwn(model,key))actualModel[key]=model[key];
    const actualHow={};for(const key of ['kind','method','path','body'])if(Object.hasOwn(how,key))actualHow[key]=how[key];
    const stable=value=>Array.isArray(value)?value.map(stable):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(k=>[k,stable(value[k])])):value;
    return JSON.stringify(stable({model:actualModel,how:actualHow,state:row.state}));
  }
  function create(bridge,onChange,openDeployment){
    let state={status:'waiting'},consents={},scope='',bindings={},disposed=false;
    function accept(raw){
      if(disposed)return;
      try{const next=JSON.parse(raw),sid=next.server_instance_id||'';if(scope!==sid){consents={};bindings={};scope=sid;}
        const present=new Set();for(const row of next.items||[]){present.add(row.id);const binding=consentBinding(row);if(bindings[row.id]!==binding)consents[row.id]=false;bindings[row.id]=binding;}
        for(const item of Object.keys(bindings))if(!present.has(item)){delete bindings[item];delete consents[item];}
        state=next;onChange(state);}catch(_){}
    }
    function localeChanged(){if(!disposed)onChange(state);}
    function action(event){
      const target=event.target.closest('[data-first-setup]');if(!target||target.disabled)return;
      const name=target.dataset.firstSetup,item=target.dataset.item;
      if(name==='refresh')bridge?.refresh();
      if(name==='recover')bridge?.recover();
      if(name==='cancel')bridge?.cancel();
      if(name==='acknowledge')bridge?.acknowledge();
      if(name==='download'&&consents[item]){consents[item]=false;bridge?.prepare(item,true);}
      if(name==='deploy'&&state.status==='ready'&&state.can_prepare===true&&!state.busy&&state.can_deploy!==false){
        const row=state.items?.find(r=>r.id===item),body=row?.how?.body;
        if(row?.how?.kind==='deploy'&&['missing','incomplete'].includes(row.state)
          &&body&&typeof body==='object'&&!Array.isArray(body)&&Object.keys(body).length===2
          &&body.layer===({detector:'detector',attribute_matcher:'matcher'})[row.id]
          &&typeof body.card==='string'&&body.card&&body.card===row.model?.card_id){
          openDeployment({...body,setup_repair:row.id==='detector'&&row.state==='missing'||row.id==='attribute_matcher'&&['missing','incomplete'].includes(row.state)});
        }
      }
    }
    function change(event){const item=event.target.dataset.setupConsent;if(item){consents[item]=event.target.checked;onChange(state);}}
    const main=document.querySelector('#main');main.addEventListener('click',action);main.addEventListener('change',change);
    document.addEventListener?.('app-locale-changed',localeChanged);
    bridge?.stateChanged.connect(accept);setTimeout(()=>{if(!disposed)bridge?.getState(accept);},0);
    return {render:mode=>render(state,mode,false,consents),summary:()=>render(state,'general',true),snapshot:()=>JSON.parse(JSON.stringify(state)),refresh:()=>bridge?.refresh(),destroy(){disposed=true;bridge?.stateChanged.disconnect(accept);main.removeEventListener('click',action);main.removeEventListener('change',change);document.removeEventListener?.('app-locale-changed',localeChanged);}};
  }
  root.EfantasFirstSetup={create,render};
  if(typeof module!=='undefined'&&module.exports)module.exports=root.EfantasFirstSetup;
})(globalThis);
