/* Registered-card deployment. The native bridge owns commands and receipts. */
(function(root){
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.('model_controls.deploy.'+key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,key)=>Object.hasOwn(values,key)?String(values[key]):token);
  const appMessage=packet=>packet?.app_message_key?.startsWith('model_controls.deploy.')?(root.EfantasLocale?.t?.(packet.app_message_key,{},packet.message)??packet.message):packet?.message;
  const copy=v=>JSON.parse(JSON.stringify(v)),equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function slotLabel(slot){
    return typeof slot.label_key==='string'
      ?root.EfantasLocale?.t?.(slot.label_key,{},slot.label)??slot.label:slot.label;
  }
  function choices(card,value,slots){
    return Object.entries(slots).filter(([key,s])=>{
      const required=s.requires_role?.[card.family];
      const adapter=value.adapters?.status==='ready'?value.adapters.supported.find(a=>a.id===card.family):null;
      return Object.hasOwn(value.deploySlots||{},key)&&s.families.includes(card.family)&&(!required||adapter?.roles.includes(required));
    }).map(([key,s])=>({key,...s}));
  }
  function usage(family,layer){
    if(family!=='owlvit')return layer==='detector2'?tr("c001","Deploys an additional detector while keeping the default detector. If the additional stage exists, only its model is replaced."):'';
    return layer==='detector2'?tr("c002","Adds a detector for other targets while keeping the existing detector. Only detectors needed by the query run. Prepare the search again after deployment."):layer==='detector'?tr("c003","The default detector searches the full frame using phrases defined by the domain. Restart the search after deployment to prepare a query for this model.")
      :layer==='owl_verifier'?tr("c004","Auxiliary verification checks target regions found by the previous stage. Restart the search after deployment to prepare the query."):'';
  }
  // App-owned precheck codes are independent of localized copy and server text.
  function reasonCode(card,value,slot){
    if(!card||!value?.editSource)return 'configuration_missing';
    if(!slot)return 'slot_unsupported';
    if(card.tier!=='production')return 'policy_not_production';
    if(card.compatible===false)return 'model_incompatible';
    if(card.family!=='gguf'&&!card.extensions?.adapter)return 'adapter_missing';
    if(card.family==='owlvit'&&['detector','detector2'].includes(slot.key||slot.name)&&Object.entries(value.editSource.layers).some(([name,l])=>name!==slot.name&&(l.type==='detect'||['detector','detector2','person_detector'].includes(name))&&(l.adapter==='owlvit'||l.family==='owlvit'||l.open_vocab===true)))return 'open_detector_already_present';
    const current=value.editSource.layers[slot.name];
    if(current&&(current.card_id===card.id||(card.source==='hf'&&'hf:'+current.hf_id===card.id)))return 'same_model';
    return '';
  }
  function reason(card,value,slot,localized=false){
    const code=reasonCode(card,value,slot),messages={
      configuration_missing:["c005","Model and current configuration information are required."],
      slot_unsupported:["c006","No deployment stage is available for this card."],
      policy_not_production:["c007","The card's import policy does not allow device deployment."],
      model_incompatible:["c008","This model has a recorded compatibility failure. Review its card."],
      adapter_missing:["c009","The execution adapter for this card could not be confirmed."],
      open_detector_already_present:["c010","The current query supports only one OWLv2 detector. Replace the existing open-vocabulary detection stage."],
      same_model:["c011","The same model is already configured in this stage."]
    };
    if(!code)return '';
    const [key,fallback]=messages[code];
    return localized?tr(key,fallback):fallback;
  }
  const canArchiveLegacy=state=>state?.legacy_deployment===true&&state.unresolved===true&&!state.busy;
  function create(bridge,preferences,origin,snapshot,connected,redraw){
    let state={outcome:'idle'},confirmation=null,wanted=null,disposed=false,archiveWanted=false;
    let slots={};try{slots=JSON.parse(bridge?.deploySlots||'{}');}catch(_){}
    const key=id=>'model-deploy-slot:'+origin+':'+id;
    const card=()=>snapshot().value?.cards.find(c=>c.id===snapshot().selected);
    function selection(){
      const v=snapshot().value,c=card();if(!v||!c)return {options:[],slot:null};
      const options=choices(c,v,slots),saved=preferences.get(key(c.id),'');
      return {options,slot:options.find(s=>s.key===saved)||(['owlvit','rtdetr'].includes(c.family)&&options.length>1?null:options[0])||null};
    }
    const locked=()=>!!(state.busy||state.unresolved);
    const dialog=document.createElement('dialog');dialog.id='deploy-dialog';dialog.setAttribute('aria-labelledby','deploy-title');document.body.append(dialog);
    function panel(){
      const s=snapshot(),v=s.value,c=card();if(!v||!c)return '';
      const {options,slot}=selection(),why=!slot&&options.length?tr("c012","Select an execution stage for deployment."):reason(c,v,slot,true);
      const ready=bridge&&connected()&&s.status==='ready'&&!locked()&&v.job?.running===false&&!why;
      return '<section class="model-deploy-panel" data-key="model-deploy-'+esc(c.id)+("\"><h3>"+esc(tr("c013","Add or replace a model"))+"</h3><p>"+esc(tr("c014","Deploys the selected registered model to an execution stage. An existing stage's model will be replaced."))+"</p>")
        +(!bridge?("<p class=\"field-help\">"+esc(tr("c015","Enable model deployment in the server connection settings to select a deployment stage."))+"</p>"):("<label>"+esc(tr("c016","Deployment stage"))+"<select id=\"model-deploy-slot\"")+(locked()?' disabled':'')+'>'+(!slot?("<option value=\"\" selected disabled>"+esc(tr("c017","Select an execution stage"))+"</option>"):'')+options.map(o=>'<option value="'+esc(o.key)+'"'+(slot?.key===o.key?' selected':'')+'>'+esc(slotLabel(o))+' · '+(v.editSource?.layers[o.name]?tr("c018","Replace"):tr("c019","Add"))+'</option>').join('')+'</select></label>'
          +(why?'<p class="field-help">'+esc(why)+'</p>':''))
        +(usage(c.family,slot?.key)?'<p class="field-help">'+esc(usage(c.family,slot.key))+'</p>':'')
        +(bridge&&c.family==='owlvit'&&!options.some(o=>o.key==='detector')?("<p class=\"field-help\">"+esc(tr("c020","The server does not provide the OWLv2 default detection role, or its support information is unavailable."))+"</p>"):'')
        +(bridge&&v.job?.running!==false?("<p class=\"field-help\">"+esc(tr("c021","Deployment is available after device work finishes and its state is received."))+"</p>"):'')
        +'<button class="button primary" data-action="deploy-review"'+(ready?'':' disabled')+(">"+esc(tr("c022","Review deployment"))+"</button></section>");
    }
    function statusPanel(){
      if(state.outcome==='idle'||(!state.unresolved&&state.action!=='deploy'))return '';
      return '<section class="panel model-deploy-status" data-key="model-deploy-status" role="status"><div class="operation-content"><h2>'+esc(state.action==='deploy'?tr("c023","Model deployment request"):tr("c024","Configuration change request"))+'</h2>'
        +(state.card?'<p>'+esc(state.card)+'</p>':'')+'<p>'+esc(appMessage(state))+'</p>'+(state.saved_revision?("<p>"+esc(tr("c025","Saved configuration: "))+"<code>")+esc(state.saved_revision)+'</code></p>':'')
        +("<div class=\"deploy-links\"><a class=\"button secondary-button\" href=\"#tasks\">"+esc(tr("c026","View tasks"))+"</a><a class=\"button secondary-button\" href=\"#configuration\">"+esc(tr("c027","Check applied configuration and restart"))+"</a>")
        +(state.unresolved?("<button class=\"button secondary-button\" data-action=\"deploy-result\">"+esc(tr("c028","View processing records"))+"</button>"):'')
        +(canArchiveLegacy(state)&&bridge?.archiveLegacyDeployment?("<button class=\"button secondary-button\" data-action=\"deploy-archive-review\">"+esc(tr("c029","Archive the earlier unconfirmed record"))+"</button>"):'')+'</div>'
        +(archiveWanted&&canArchiveLegacy(state)?("<section class=\"operation-warning\"><h3>"+esc(tr("c030","The outcome of this earlier record cannot be confirmed"))+"</h3><p>"+esc(tr("c031","The earlier version did not record the destination server. Archiving the record does not mark deployment as completed or cancelled. A new request is available only when no server work is running."))+"</p><label class=\"deploy-ack\"><input type=\"checkbox\" id=\"deploy-archive-accept\">"+esc(tr("c032","I understand that the earlier request's outcome will remain unconfirmed."))+"</label><div class=\"dialog-actions\"><button class=\"button secondary-button\" data-action=\"deploy-archive-cancel\">"+esc(tr("c033","Back"))+"</button><button class=\"button secondary-button\" data-action=\"deploy-archive-confirm\" disabled>"+esc(tr("c034","Check server and archive record"))+"</button></div></section>"):'')
        +(state.outcome==='in_progress'?("<p class=\"field-help\">"+esc(tr("c035","The server does not provide a completion percentage. Server work may continue after the app closes. Reconnecting retrieves the outcome."))+"</p>"):'')
        +(Array.isArray(state.progress)&&state.progress.length?("<div class=\"deploy-progress\"><h3>"+esc(tr("c036","Recent server records for this request"))+"</h3><ul>")+state.progress.slice(-3).map(v=>'<li><time>'+esc(v.t)+'</time> '+esc(v.msg)+'</li>').join('')+'</ul></div>':'')+'</div></section>';
    }
    function hide(){wanted=null;confirmation=null;if(dialog.open)dialog.close();}
    function sync(){
      if(!confirmation||!dialog.open)return;
      const s=snapshot(),c=card(),slot=selection().slot;
      const valid=connected()&&s.status==='ready'&&!locked()&&s.value?.job?.running===false&&c?.id===confirmation.command.card
        &&slot?.key===confirmation.command.layer&&equal(c.deploySource,confirmation.card_source)&&equal(s.value?.editSource,confirmation.source);
      dialog.querySelector('#deploy-confirm').disabled=!valid||!dialog.querySelector('#deploy-accept').checked;
      dialog.querySelector('#deploy-error').hidden=!!valid;
    }
    function show(review){
      confirmation=copy(review);wanted=null;
      const limits=review.card_source.known_limits, resources=review.resource_review;
      const budget=v=>(v/1024).toFixed(1)+' GiB';
      dialog.innerHTML=("<form method=\"dialog\" class=\"dialog-content\"><h2 id=\"deploy-title\">"+esc(review.mode==='repair'?tr("confirm_repair","Repair this model?"):review.mode==='add'?tr("confirm_add","Add this model?"):tr("confirm_replace","Replace this model?")))+("</h2><dl class=\"operation-facts\"><dt>"+esc(tr("c040","Target device"))+"</dt><dd>")+esc(review.device||tr("c041","Device configured on the server"))+("</dd><dt>"+esc(tr("c042","Execution stage"))+"</dt><dd>")+esc(review.slot_label)+("</dd><dt>"+esc(tr("c043","Current model"))+"</dt><dd>")+esc(review.current?.card_id||review.current?.hf_id||tr("c044","No current stage"))+("</dd><dt>"+esc(tr("c045","Deployment model"))+"</dt><dd>")+esc(review.command.card)+'</dd><dt>'+esc(tr('review_license',"License"))+'</dt><dd data-preserve-text>'+esc(review.card_source.license||tr('review_revision_unknown',"Not verified"))+'</dd><dt>'+esc(tr('review_revision',"Model revision"))+'</dt><dd data-preserve-text>'+esc(review.card_source.provenance?.revision||review.card_source.provenance?.catalog?.revision||tr('review_revision_unknown',"Not verified"))+'</dd></dl>'
        +(review.mode==='repair'&&review.command.layer==='detector'?'<p class="field-help">'+esc(tr('repair_detector_note',"Prepare the same detector engine again. This does not replace it with another model."))+'</p>':'')
        +(resources?("<section class=\"deployment-budget\"><h3>"+esc(tr("c046","Estimated memory after deployment"))+"</h3><p>"+esc(tr("c047","Estimated chain memory after replacing the model: ")))+budget(resources.low_mb)+' ~ '+budget(resources.high_mb)+(resources.unknown.length?tr("unknown_sizes"," + {count} items of unknown size",{count:resources.unknown.length}):'')+'</p><p>'+esc(resources.risk==='high'?tr("c050","This exceeds currently available RAM. Deployment may run out of memory."):resources.risk==='unknown'?tr("c051","There is not enough information to assess available memory."):tr("c052","This is within currently available RAM. Actual usage may be higher than estimated."))+("</p><details><summary>"+esc(tr("c053","Memory estimate basis"))+"</summary><p>")+esc(resources.basis)+'</p><p>'+esc(resources.note)+'</p></details></section>':'')
        +("<div class=\"operation-warning\"><strong>"+esc(tr("c054","The current search may stop."))+"</strong><p>"+esc(tr("c055","The server stops the runner before preparing the model. The search may remain stopped if preparation or configuration saving fails. The reporting model may also pause when model preparation requires it."))+"</p></div>")
        +("<p>"+esc(tr("c056","The configuration is saved after conversion, device transfer, and checks. Search does not restart automatically. Replacing an attribute model also requires preparing the query again."))+"</p>")
        +(usage(review.card_source.family,review.command.layer)?'<p class="open-vocab-usage">'+esc(usage(review.card_source.family,review.command.layer))+'</p>':'')
        +(Array.isArray(limits)&&limits.length?("<h3>"+esc(tr("c057","Limits recorded on the card"))+"</h3><ul>")+limits.map(l=>'<li>'+esc(l)+'</li>').join('')+'</ul>':("<p class=\"field-help\">"+esc(tr("c058","No limits are recorded on the card. Support for every condition is not guaranteed."))+"</p>"))
        +("<label class=\"deploy-ack\"><input id=\"deploy-accept\" type=\"checkbox\">"+esc(tr("c059","I have reviewed the model, stage, and effects on stopping and restarting the search."))+"</label><p id=\"deploy-error\" class=\"form-error\" role=\"alert\" hidden>"+esc(tr("c060","The model, configuration, or connection changed. Go back and review it again."))+"</p><div class=\"dialog-actions\"><button type=\"button\" class=\"button secondary-button\" data-action=\"deploy-cancel\">"+esc(tr("c033","Back"))+"</button><button id=\"deploy-confirm\" type=\"submit\" class=\"button primary\" disabled>"+esc(tr("c023","Model deployment request"))+"</button></div></form>");
      dialog.showModal();dialog.querySelector('[data-action=deploy-cancel]').focus();sync();
    }
    const main=document.querySelector('#main');
    const click=e=>{
      const action=e.target.closest('[data-action]')?.dataset.action;
      if(action==='deploy-archive-review'&&canArchiveLegacy(state)){archiveWanted=true;redraw();return;}
      if(action==='deploy-archive-cancel'){archiveWanted=false;redraw();return;}
      if(action==='deploy-archive-confirm'){
        if(!archiveWanted||!canArchiveLegacy(state)||!main.querySelector('#deploy-archive-accept')?.checked)return;
        archiveWanted=false;bridge?.archiveLegacyDeployment?.(JSON.stringify({acknowledge_unknown:true}));return;
      }
      if(action==='deploy-result'){bridge?.refresh();return;}
      if(action!=='deploy-review'||!bridge||locked()||!connected()||snapshot().status!=='ready')return;
      const v=snapshot().value,c=card(),slot=selection().slot;if(reason(c,v,slot))return;
      wanted={card:c.id,layer:slot.key};state={outcome:'checking',action:'deploy',busy:true,message:"Checking the model and current configuration again.",app_message_key:"model_controls.deploy.c061"};redraw();
      bridge.prepare(JSON.stringify({action:'deploy',card:c.id,layer:slot.key,source:v.editSource,card_source:c.deploySource}));
    };
    const change=e=>{if(e.target.id==='deploy-archive-accept'){const button=main.querySelector('[data-action=deploy-archive-confirm]');if(button)button.disabled=!e.target.checked||!canArchiveLegacy(state);return;}if(e.target.id==='model-deploy-slot'&&card()){preferences.set(key(card().id),e.target.value);redraw();}};
    main.addEventListener('click',click);main.addEventListener('change',change);
    dialog.addEventListener('change',sync);dialog.addEventListener('cancel',()=>{confirmation=null;});
    dialog.addEventListener('click',e=>{if(e.target.closest('[data-action]')?.dataset.action==='deploy-cancel')hide();});
    dialog.addEventListener('submit',e=>{e.preventDefault();sync();if(!confirmation||dialog.querySelector('#deploy-confirm').disabled)return;const token=confirmation.token;hide();state={outcome:'sending',action:'deploy',busy:true,message:"Requesting model deployment.",app_message_key:"model_controls.deploy.c062"};redraw();bridge.submit(token);});
    const changed=raw=>{try{const value=JSON.parse(raw),finished=['saved','rejected','unknown','failed'].includes(value.outcome)&&value.outcome!==state.outcome;state={...value,app_message_key:null};if(disposed)return;redraw();sync();
      if(state.action==='deploy'&&state.outcome==='review'&&wanted&&wanted.card===card()?.id&&wanted.layer===selection().slot?.key)show(state.review);
      if(finished)root.EfantasPaneNavigation?.reveal(document.querySelector('.model-deploy-status'),{block:'center'});
    }catch(_) {}};
    bridge?.stateChanged.connect(changed);
    return {panel,statusPanel,sync,hide,snapshot:()=>copy(state),connect:()=>bridge?.refresh(),reviewDefault(id,layer,repair=false){
      if(typeof repair!=='boolean'||repair&&!['matcher','detector'].includes(layer))return false;
      if(root.EfantasCompatibility?.snapshot()?.target?.permissions?.deploy===false)return false;
      const v=snapshot().value,c=card();
      if(!bridge||!connected()||locked()||snapshot().status!=='ready'||v?.job?.running!==false||c?.id!==id)return false;
      const slot=choices(c,v,slots).find(s=>s.key===layer);
      const blocker=reasonCode(c,v,slot);if(blocker&&!(repair&&['matcher','detector'].includes(layer)&&blocker==='same_model'))return false;
      preferences.set(key(id),layer);wanted={card:id,layer};
      state={outcome:'checking',action:'deploy',busy:true,message:"Checking the default model and current configuration again.",app_message_key:"model_controls.deploy.c064"};redraw();
      bridge.prepare(JSON.stringify({action:'deploy',card:id,layer,source:v.editSource,card_source:c.deploySource,setup_repair:repair}));return true;
    },destroy(){disposed=true;bridge?.stateChanged.disconnect(changed);main.removeEventListener('click',click);main.removeEventListener('change',change);dialog.remove();}};
  }
  const api={choices,reason,reasonCode,usage,canArchiveLegacy,slotLabel,create};root.EfantasModelDeploy=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
