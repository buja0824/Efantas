/* Draft declarations and select recorded evidence; saving requires a pinned review. */
(function(root){
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const copy=v=>JSON.parse(JSON.stringify(v));
  const object=v=>v!==null && typeof v==='object' && !Array.isArray(v);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fields={get id(){return uiText("p2.analysis.promotion_controls.a8f1ff00d524","Profile ID");},get name(){return uiText("p2.analysis.promotion_controls.01dfd7f13b7f","Support scope name");},get version(){return uiText("analysis.plan.version","Version");},get device(){return uiText("p2.analysis.promotion_controls.a22555e8a0f8","Target device (optional)");},get domain(){return uiText("route.domains.title","Domains");},get environment(){return uiText("p2.analysis.promotion_controls.61d765f2b8b7","Environment (optional)");}};
  const stageNames={get canary(){return uiText("p2.analysis.promotion_controls.b00099122301","Canary stage");},get promoted(){return uiText("p2.analysis.promotion_controls.ce2265ec79b4","Production stage");}};
  const next=v=>v?.stage==='candidate'?'canary':v?.stage==='canary'?'promoted':null;
  function initial(v){
    const p=v.profile.status==='ready'?v.profile.value:{};
    return {revision:v.revision,profile_fields:Object.fromEntries(Object.keys(fields).map(k=>[k,typeof p[k]==='string'?p[k]:''])),
      condition_indices:[],by:'',accepted_limits:false};
  }
  function reason(v,d){
    if (!v || !d) return uiText("p2.analysis.promotion_controls.4476b6462460","Load the card's review record first.");
    if (d.revision!==v.revision) return uiText("p2.analysis.promotion_controls.cd47d7b918ca","The card record changed. Select evidence again from the latest record.");
    if (!next(v)) return uiText("p2.analysis.promotion_controls.3f00738b0f09","The next promotion cannot be requested from this card stage.");
    if (!['ready','none','absent'].includes(v.profile.status)) return uiText("p2.analysis.promotion_controls.971c5d357065","Check the support-scope record format.");
    if (['id','name','version','domain'].some(k=>!d.profile_fields[k].trim())) return uiText("p2.analysis.promotion_controls.364d42530577","Enter the profile ID, name, version and domain.");
    if (!d.by.trim()) return uiText("p2.analysis.promotion_controls.f8d6cd2785b9","Enter the approver's display name.");
    if (v.g1.status!=='ready' || v.g1.value.state!=='pass') return uiText("p2.analysis.promotion_controls.dd429ed9a36b","A passing offline-evaluation record on the server is required.");
    const selected=(v.g2.status==='ready'?v.g2.value.conditions:[])||[];
    if (d.condition_indices.some(i=>!selected[i] || !selected[i].evidenceOk || selected[i].inconsistent || selected[i].mismatch)) return uiText("p2.analysis.promotion_controls.adc4518de801","Check the selected condition's evidence record.");
    if (next(v)==='promoted') {
      const g=v.evidenceSource.gate_g2, chosen=d.condition_indices.map(i=>selected[i]);
      if (!g || ['decision_match','report_reproduce','fps_drop_pct','ram_drift_mb'].some(k=>g[k]==null)) return uiText("p2.analysis.promotion_controls.cdf528d08d52","Required production-promotion measurements are missing.");
      if (chosen.length<2 || new Set(chosen.map(c=>c.illumination.trim().toLowerCase()).filter(Boolean)).size<2) return uiText("p2.analysis.promotion_controls.995c5718d7a5","Select at least two evidence conditions with different illumination.");
    }
    return '';
  }
  function request(v,d){
    if (reason(v,d)) throw Error(reason(v,d));
    return {card_id:v.cardId,to:next(v),expected_revision:v.revision,evidence_source:copy(v.evidenceSource),
      profile_fields:copy(d.profile_fields),condition_indices:[...d.condition_indices],by:d.by.trim(),accepted_limits:true};
  }
  function create(bridge,preferences,origin,snapshot,connected,redraw){
    let status={outcome:'idle'}, confirmation=null, disposed=false;
    const drafts=new Map();
    const dialog=document.createElement('dialog');dialog.id='promotion-dialog';dialog.setAttribute('aria-labelledby','promotion-confirm-title');document.body.append(dialog);
    const key=id=>'promotion-draft:'+origin+':'+id;
    function draft(v){
      if (!drafts.has(v.cardId)) {
        const saved=preferences.get(key(v.cardId),null);
        const valid=object(saved) && typeof saved.revision==='string' && typeof saved.by==='string' && saved.by.length<=80
          && object(saved.profile_fields) && Object.keys(fields).every(k=>typeof saved.profile_fields[k]==='string' && saved.profile_fields[k].length<=500)
          && Array.isArray(saved.condition_indices) && saved.condition_indices.every(i=>Number.isInteger(i) && i>=0);
        drafts.set(v.cardId,valid?{...saved,accepted_limits:false}:initial(v));
      }
      return drafts.get(v.cardId);
    }
    const persist=v=>preferences.set(key(v.cardId),drafts.get(v.cardId));
    const locked=()=>!!(status.busy || status.unresolved);
    function statusPanel(){
      if (status.outcome==='idle') return '';
      return '<section class="promotion-command-status" role="status" data-status="'+esc(status.outcome)+("\""+">"+"<"+"strong"+">"+esc(uiText("p2.analysis.promotion_controls.78d9b26ed080","Approval-request status"))+"<"+"/strong"+">")
        +(status.card_id?'<p>'+esc(status.card_id)+'</p>':'')+'<p>'+esc(status.message)+'</p>'
        +(bridge && status.unresolved?("<"+"button class="+"\""+"button secondary-button"+"\""+" data-action="+"\""+"promotion-result"+"\""+">"+esc(uiText("model_controls.registration.c127","Retrieve processing records again"))+"<"+"/button"+">"):'')+'</section>';
    }
    function panel(){
      const s=snapshot(),v=s.value;
      if (!s.opened || !v || v.cardId!==s.cardId) return '';
      const d=draft(v), why=reason(v,d), conditions=v.g2.status==='ready'?(v.g2.value.conditions||[]):[];
      const available=bridge && connected() && s.status==='ready' && v.approvalContract==='promotion-atomic-v1';
      return ("<"+"section class="+"\""+"promotion-editor"+"\""+" aria-label="+"\""+esc(uiText("p2.analysis.promotion_controls.c12b21e3c614","Promotion preparation"))+"\""+" data-key="+"\""+"promotion-editor-")+esc(v.cardId)+("\""+">"+"<"+"h3"+">"+esc(uiText("p2.analysis.promotion_controls.c12b21e3c614","Promotion preparation"))+"<"+"/h3"+">")
        +("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.promotion_controls.9448eaf6b5ac","Declarations are kept as an app draft and saved with the card on approval. Measurements come from server records."))+"<"+"/p"+">")
        +'<div class="promotion-fields">'+Object.entries(fields).map(([k,label])=>'<label>'+label+'<input id="promotion-field-'+k+'" data-promotion-field="'+k+'" maxlength="500" value="'+esc(d.profile_fields[k])+'"'+(locked()?' disabled':'')+'></label>').join('')+'</div>'
        +("<"+"h4"+">"+esc(uiText("p2.analysis.promotion_controls.86c0ceae2285","Measurement evidence to use"))+"<"+"/h4"+">"+"<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.promotion_controls.f3c11148e959","Only selected conditions are included in this promotion's evidence."))+"<"+"/p"+">")+(conditions.length?'<div class="promotion-evidence-choices">'+conditions.map((c,i)=>'<label><input type="checkbox" data-promotion-condition="'+i+'"'+(d.condition_indices.includes(i)?' checked':'')+(!c.evidenceOk || c.inconsistent || c.mismatch || locked() || d.revision!==v.revision?' disabled':'')+'>'
          +'<span>'+esc(c.name||uiText("p2.analysis.promotion_controls.52bcb55d1764","Condition name not provided"))+' · '+esc(c.illumination||uiText("p2.analysis.promotion_controls.7d1402fcd874","Illumination not provided"))+'<small>'+esc(c.evidence?.id||c.evidence?.sha||uiText("p2.analysis.promotion_controls.b607285fba88","No linked evidence"))+'</small></span></label>').join('')+'</div>':("<"+"p"+">"+esc(uiText("p2.analysis.promotion_controls.5566ee79d151","No recorded measurement conditions to select."))+"<"+"/p"+">"))
        +("<"+"label class="+"\""+"feedback-field"+"\""+">"+esc(uiText("p2.analysis.promotion_controls.dd6c31cb8613","Approver display name"))+"<"+"input id="+"\""+"promotion-by"+"\""+" maxlength="+"\""+"80"+"\""+" value="+"\"")+esc(d.by)+'"'+(locked()?' disabled':'')+'></label>'
        +(d.revision!==v.revision?'<p class="operation-warning">'+esc(why)+'</p><button class="button secondary-button" data-action="promotion-rebase"'+(locked()?' disabled':'')+(">"+esc(uiText("p2.analysis.promotion_controls.3e6d231d2fb6","Keep declaration draft and reselect evidence"))+"<"+"/button"+">"):why?'<p class="field-help">'+esc(why)+'</p>':'')
        +(!bridge?("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.promotion_controls.5b6e76177004","Enable model-promotion approval writes in the server connection settings to save approval."))+"<"+"/p"+">"):v.approvalContract!=='promotion-atomic-v1'?("<"+"p class="+"\""+"operation-warning"+"\""+">"+esc(uiText("p2.analysis.promotion_controls.c130a85eb7d8","This server needs support for approvals bound to a reviewed card. Draft editing remains available."))+"<"+"/p"+">"):'')
        +'<button class="button primary" data-action="promotion-confirm"'+(!available || why || locked()?' disabled':'')+(">"+esc(uiText("p2.analysis.promotion_controls.a3ecb7eac426","Review approval details"))+"<"+"/button"+">"+"<"+"/section"+">");
    }
    function hide(){confirmation=null;if(dialog.open)dialog.close();}
    function sync(){
      if (!confirmation || !dialog.open) return;
      const s=snapshot(),v=s.value;
      const valid=connected() && s.opened && s.status==='ready' && v && v.cardId===confirmation.card_id
        && v.revision===confirmation.expected_revision && v.approvalContract==='promotion-atomic-v1'
        && JSON.stringify(v.evidenceSource)===JSON.stringify(confirmation.evidence_source) && !locked();
      dialog.querySelector('#promotion-save').disabled=!valid || !dialog.querySelector('#promotion-accept').checked;
      dialog.querySelector('#promotion-confirm-error').hidden=!!valid;
    }
    function confirm(){
      const s=snapshot(),v=s.value;
      if (!bridge || !s.opened || !v || !connected() || s.status!=='ready' || locked() || v.approvalContract!=='promotion-atomic-v1') return;
      const d=draft(v);if(reason(v,d))return;
      confirmation=request(v,d);
      const limits=[...(v.limits.status==='ready'?v.limits.value:[uiText("p2.analysis.promotion_controls.3524ad56c16f","Card limitations not provided")]),
        ...(Array.isArray(v.g1.value.disclosures)?v.g1.value.disclosures:[uiText("p2.analysis.promotion_controls.2d432eea3ad3","Evaluation limitations not provided")])];
      const conditions=v.g2.status==='ready'?(v.g2.value.conditions||[]):[];
      dialog.innerHTML='<form method="dialog" class="dialog-content"><h2 id="promotion-confirm-title">'+esc(stageNames[confirmation.to])+(esc(uiText("p2.analysis.promotion_controls.acd07b36220d",": save this approval?"))+"<"+"/h2"+">"+"<"+"p"+">")+esc(v.cardId)+'</p>'
        +("<"+"h3"+">"+esc(uiText("p2.analysis.promotion_controls.677ffc36ddfc","Support scope to save"))+"<"+"/h3"+">"+"<"+"dl class="+"\""+"operation-facts"+"\""+">")+Object.entries(fields).map(([k,label])=>'<dt>'+label+'</dt><dd>'+esc(d.profile_fields[k]||uiText("device_models.not_specified","Not specified"))+'</dd>').join('')+'</dl>'
        +("<"+"h3"+">"+esc(uiText("p2.analysis.promotion_controls.3b4a555567e6","Selected evidence"))+"<"+"/h3"+">"+"<"+"p"+">"+esc(uiText("p2.analysis.promotion_controls.0d8c10908a39","Recorded offline-evaluation pass"))+"<"+"/p"+">")+(d.condition_indices.length?'<ul>'+d.condition_indices.map(i=>'<li>'+esc(conditions[i].name)+' · '+esc(conditions[i].evidence?.id||conditions[i].evidence?.sha)+'</li>').join('')+'</ul>':("<"+"p"+">"+esc(uiText("p2.analysis.promotion_controls.1fa325201e32","No additional conditions selected"))+"<"+"/p"+">"))
        +("<"+"h3"+">"+esc(uiText("p2.analysis.promotion_controls.a1fd9a3cedc6","Limitations to review"))+"<"+"/h3"+">")+(limits.length?'<ul>'+limits.map(v=>'<li>'+esc(typeof v==='string'?v:JSON.stringify(v))+'</li>').join('')+'</ul>':("<"+"p"+">"+esc(uiText("p2.analysis.promotion_controls.52b838f2f460","No limitations recorded. This does not guarantee support in every condition."))+"<"+"/p"+">"))
        +("<"+"p"+">"+esc(uiText("p2.analysis.promotion_controls.31404e888533","Approver: ")))+esc(d.by.trim())+("<"+"/p"+">"+"<"+"label class="+"\""+"promotion-ack"+"\""+">"+"<"+"input id="+"\""+"promotion-accept"+"\""+" type="+"\""+"checkbox"+"\""+">"+esc(uiText("p2.analysis.promotion_controls.db87bc0ca60e","I reviewed the declaration, evidence and limitations. I understand that saving a card stage is separate from deploying a model."))+"<"+"/label"+">")
        +("<"+"p id="+"\""+"promotion-confirm-error"+"\""+" class="+"\""+"form-error"+"\""+" hidden"+">"+esc(uiText("p2.analysis.promotion_controls.946edbd8b3e4","The review record or connection changed. Go back and review again."))+"<"+"/p"+">")
        +("<"+"div class="+"\""+"dialog-actions"+"\""+">"+"<"+"button type="+"\""+"button"+"\""+" class="+"\""+"button secondary-button"+"\""+" data-action="+"\""+"promotion-confirm-cancel"+"\""+">"+esc(uiText("sllm_preparation.action.back","Go back"))+"<"+"/button"+">"+"<"+"button id="+"\""+"promotion-save"+"\""+" type="+"\""+"submit"+"\""+" class="+"\""+"button primary"+"\""+" disabled"+">"+esc(uiText("p2.analysis.promotion_controls.e8ab72b911b0","Save approval"))+"<"+"/button"+">"+"<"+"/div"+">"+"<"+"/form"+">");
      dialog.showModal();dialog.querySelector('#promotion-accept').focus();sync();
    }
    const click=event=>{
      const action=event.target.closest('[data-action]')?.dataset.action;
      if(action==='promotion-confirm')confirm();
      if(action==='promotion-result')bridge?.refresh();
      if(action==='promotion-rebase'){
        const v=snapshot().value;if(!v || locked())return;
        const d=draft(v);d.revision=v.revision;d.condition_indices=[];persist(v);redraw();
      }
    };
    const input=event=>{
      const v=snapshot().value;if(!v || locked())return;
      const d=draft(v),k=event.target.dataset.promotionField;
      if(k && Object.hasOwn(fields,k))d.profile_fields[k]=event.target.value;
      else if(event.target.id==='promotion-by')d.by=event.target.value;
      else return;
      persist(v);if(!event.isComposing)redraw();
    };
    const change=event=>{
      if(!event.target.hasAttribute('data-promotion-condition'))return;
      const v=snapshot().value;if(!v || locked())return;
      const d=draft(v),i=Number(event.target.dataset.promotionCondition);
      d.condition_indices=d.condition_indices.filter(n=>n!==i);if(event.target.checked)d.condition_indices.push(i);d.condition_indices.sort((a,b)=>a-b);persist(v);redraw();
    };
    const main=document.querySelector('#main');main.addEventListener('click',click);main.addEventListener('input',input);main.addEventListener('compositionend',input);main.addEventListener('change',change);
    dialog.addEventListener('change',sync);
    dialog.addEventListener('click',e=>{if(e.target.closest('[data-action]')?.dataset.action==='promotion-confirm-cancel')hide();});
    dialog.addEventListener('cancel',()=>{confirmation=null;});
    dialog.addEventListener('submit',event=>{
      event.preventDefault();sync();if(!confirmation || dialog.querySelector('#promotion-save').disabled)return;
      const body=confirmation;hide();status={outcome:'checking',busy:true,card_id:body.card_id,message:uiText("p2.analysis.promotion_controls.49eb06e55016","Reviewing records before approval.")};redraw();bridge.submit(JSON.stringify(body));
    });
    const changed=raw=>{
      try {
        const value=JSON.parse(raw);if(!object(value))return;
        const newlyFinished=value.outcome!==status.outcome && ['saved','unknown','rejected','failed'].includes(value.outcome);
        status=value;
        if(!disposed){redraw();sync();if(newlyFinished)root.EfantasPaneNavigation?.reveal(document.querySelector('.promotion-command-status'),{block:'center'});}
      } catch(_) { /* Preserve the last valid command state. */ }
    };
    bridge?.stateChanged.connect(changed);
    return {panel,statusPanel,sync,hide,snapshot:()=>copy(status),connect:()=>bridge?.refresh(),
      destroy(){disposed=true;bridge?.stateChanged.disconnect(changed);main.removeEventListener('click',click);main.removeEventListener('input',input);main.removeEventListener('compositionend',input);main.removeEventListener('change',change);dialog.remove();}};
  }
  const api={initial,reason,request,create};root.EfantasPromotionControls=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
