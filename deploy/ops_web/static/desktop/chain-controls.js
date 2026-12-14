/* Edit one saved chain step at a time; native code prepares and sends the command. */
(function(root){
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.('model_controls.chain.'+key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,key)=>Object.hasOwn(values,key)?String(values[key]):token);
  const appMessage=packet=>packet?.app_message_key?.startsWith('model_controls.chain.')?(root.EfantasLocale?.t?.(packet.app_message_key,{},packet.message)??packet.message):packet?.message;
  const appError=(key,message)=>Object.assign(new Error(message),{app_message_key:key});
  const copy=v=>JSON.parse(JSON.stringify(v));
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  function initial(value,name){
    const layer=value.layers.find(l=>l.name===name);
    return {name,source:copy(value.editSource),enabled:layer.enabled,base:false,targets:(layer.targets||[]).join(', ')};
  }
  function request(value,draft,action){
    if(!value?.editSource || !equal(value.editSource,draft.source))throw appError("model_controls.chain.c001","The configuration changed. Edit the latest configuration.");
    if(!value.layers.some(l=>l.name===draft.name))throw appError("model_controls.chain.c002","Select the stage again.");
    return {name:draft.name,source:copy(draft.source),action,enabled:draft.enabled,base:draft.base,
      target_types:draft.targets.split(',').map(t=>t.trim()).filter(Boolean)};
  }
  function create(bridge,preferences,origin,snapshot,connected,redraw){
    let status={outcome:'idle'},confirmation=null,disposed=false,wanted=false;
    const drafts=new Map(),key='chain-edit:'+origin;
    const saved=preferences.get(key,null);
    let selected=typeof saved?.name==='string'?saved.name:null;
    if(saved && saved.source && typeof saved.enabled==='boolean' && typeof saved.base==='boolean' && typeof saved.targets==='string')drafts.set(saved.name,saved);
    const dialog=document.createElement('dialog');dialog.id='chain-dialog';dialog.setAttribute('aria-labelledby','chain-confirm-title');document.body.append(dialog);
    const locked=()=>!!(status.busy||status.unresolved);
    function draft(value){
      if(!value.layers.some(l=>l.name===selected))selected=value.layers[0]?.name;
      if(!selected||!value.editSource)return null;
      if(!drafts.has(selected))drafts.set(selected,initial(value,selected));
      return drafts.get(selected);
    }
    function panel(){
      const s=snapshot(),v=s.value;
      if(!v)return '';
      const d=draft(v),layer=v.layers.find(l=>l.name===selected),stale=d&&!equal(d.source,v.editSource);
      const core=layer&&(layer.base||layer.name===v.layers.find(l=>l.type==='attribute')?.name);
      const usable=!!(bridge&&connected()&&s.status==='ready'&&d&&!stale&&!locked()&&v.job?.running===false);
      return ("<section class=\"panel chain-editor\" data-key=\"chain-editor\"><div class=\"section-heading\"><h2>"+esc(tr("c003","Edit execution stages"))+"</h2><span class=\"badge\">"+esc(tr("c004","Save configuration"))+"</span></div><div class=\"operation-content\">")
        +("<p>"+esc(tr("c005","Change a stage or remove an auxiliary stage from the configuration. After saving, check the applied configuration before restarting."))+"</p>")
        +(!d?("<p>"+esc(tr("c006","The original chain configuration is unavailable. Check the server configuration response."))+"</p>"):("<div class=\"chain-edit-fields\"><label>"+esc(tr("c007","Stage to edit"))+"<select id=\"chain-edit-name\"")+(locked()?' disabled':'')+'>'+v.layers.map(l=>'<option value="'+esc(l.name)+'"'+(selected===l.name?' selected':'')+'>'+esc(l.name)+'</option>').join('')+'</select></label>'
        +("<label>"+esc(tr("c008","Enabled setting"))+"<select id=\"chain-edit-enabled\"")+(locked()||stale?' disabled':'')+'>'+ (typeof d.enabled!=='boolean'?("<option selected disabled>"+esc(tr("c009","Enabled state unavailable"))+"</option>"):'') +'<option value="true"'+(d.enabled===true?' selected':'')+(">"+esc(tr("c027","On"))+"</option><option value=\"false\"")+(d.enabled===false?' selected':'')+(core?' disabled':'')+(">"+esc(tr("c028","Off"))+"</option></select></label>")
        +("<label>"+esc(tr("c012","Applicable target types"))+"<input id=\"chain-edit-targets\" maxlength=\"2048\" placeholder=\""+esc(tr("targets_placeholder","Example: leaf, package; leave empty for all"))+"\" value=\"")+esc(d.targets)+'"'+(locked()||stale?' disabled':'')+'></label></div>'
        +("<p class=\"field-help\">"+esc(tr("c013","Separate target IDs with commas. Available target types are listed in the domain definition. Leave this empty to remove the type restriction."))+"</p>")
        +(layer.type==='detect'&&!layer.base?'<label class="chain-edit-base"><input id="chain-edit-base" type="checkbox"'+(d.base?' checked':'')+(locked()||stale?' disabled':'')+(">"+esc(tr("c014","Use as the default detector"))+"</label>"):'')
        +(core?("<p class=\"field-help\">"+esc(tr("c015","The default detector and primary matcher cannot be disabled or removed. Replace models from the model library."))+"</p>"):'')
        +(stale?("<p class=\"operation-warning\">"+esc(tr("c016","The saved configuration changed. Your draft is retained."))+"</p><button class=\"button secondary-button\" data-action=\"chain-reset\"")+(locked()?' disabled':'')+(">"+esc(tr("c017","Discard the draft and edit the latest configuration"))+"</button>"):'')
        +'<div class="chain-edit-actions"><button class="button primary" data-action="chain-review"'+(usable?'':' disabled')+(">"+esc(tr("c018","Review configuration changes"))+"</button><button class=\"button secondary-button\" data-action=\"chain-remove\"")+(usable&&!core?'':' disabled')+(">"+esc(tr("c019","Remove this stage from the configuration"))+"</button></div>"))
        +(!bridge?("<p class=\"field-help\">"+esc(tr("c020","Enable chain configuration saving in the server connection settings to review and save changes."))+"</p>"):v.job?.running!==false?("<p class=\"field-help\">"+esc(tr("c021","Configuration can be saved after device work finishes and its state is received."))+"</p>"):'')
        +(status.outcome!=='idle'?("<div class=\"chain-command-status\" role=\"status\"><strong>"+esc(tr("c022","Configuration change request"))+"</strong><p>")+esc(appMessage(status))+'</p>'+(status.saved_revision?("<p>"+esc(tr("c023","Saved configuration: "))+"<code>")+esc(status.saved_revision)+("</code></p><a class=\"button secondary-button\" href=\"#configuration\">"+esc(tr("c024","Check applied configuration and restart →"))+"</a>"):'')+(status.unresolved?("<button class=\"button secondary-button\" data-action=\"chain-result\">"+esc(tr("c025","View processing records"))+"</button>"):'')+'</div>':'')+'</div></section>';
    }
    function hide(){wanted=false;confirmation=null;if(dialog.open)dialog.close();}
    function sync(){
      if(!confirmation||!dialog.open)return;
      const s=snapshot(),valid=connected()&&s.status==='ready'&&equal(s.value?.editSource,confirmation.source)&&!locked()&&s.value?.job?.running===false;
      dialog.querySelector('#chain-save').disabled=!valid||!dialog.querySelector('#chain-accept').checked;
      dialog.querySelector('#chain-confirm-error').hidden=valid;
    }
    const showValue=v=>v===null?tr("c026","Remove from configuration"):typeof v==='boolean'?(v?tr("c027","On"):tr("c028","Off")):Array.isArray(v)?v.join(', ')||tr("c029","No type restriction"):typeof v==='object'?(v.card_id||v.hf_id||v.engine||JSON.stringify(v)):String(v);
    function show(review){
      confirmation=copy(review);wanted=false;
      dialog.innerHTML='<form method="dialog" class="dialog-content"><h2 id="chain-confirm-title">'+(review.action==='remove_layer'?tr("c030","Remove this stage from the configuration?"):tr("c031","Save these stage settings?"))+'</h2><p>'+esc(review.command.name)+'</p><div class="chain-change-list">'
        +review.changes.map(c=>'<div><strong>'+esc(c.name)+' · '+esc(({enabled:tr("c008","Enabled setting"),base:tr("c032","Default detector"),target_types:tr("c033","Applicable targets")})[c.field]||c.field)+'</strong><span>'+esc(showValue(c.before))+'</span><span aria-hidden="true">→</span><span>'+esc(showValue(c.after))+'</span></div>').join('')+'</div>'
        +(!equal(review.chain.before,review.chain.after)?("<p>"+esc(tr("c034","Order to save: ")))+esc(review.chain.after.join(' → '))+'</p>':'')
        +("<p>"+esc(tr("c035","Changes are saved to the PC and device configuration. The running runner will not restart automatically.")))+(review.action==='remove_layer'?tr("c036"," Model engine files remain on the device."):'')+("</p><label class=\"chain-ack\"><input id=\"chain-accept\" type=\"checkbox\">"+esc(tr("c037","I have reviewed these changes and understand that restarting is a separate step."))+"</label><p id=\"chain-confirm-error\" class=\"form-error\" hidden>"+esc(tr("c038","The configuration or connection changed. Go back and review it again."))+"</p><div class=\"dialog-actions\"><button type=\"button\" class=\"button secondary-button\" data-action=\"chain-cancel\">"+esc(tr("c039","Back"))+"</button><button id=\"chain-save\" type=\"submit\" class=\"button primary\" disabled>"+esc(tr("c004","Save configuration"))+"</button></div></form>");
      dialog.showModal();dialog.querySelector('[data-action=chain-cancel]').focus();sync();
    }
    const main=document.querySelector('#main');
    const click=e=>{
      const action=e.target.closest('[data-action]')?.dataset.action,v=snapshot().value;
      if(action==='chain-result'){bridge?.refresh();return;}
      if(!v||locked())return;
      if(action==='chain-reset'){drafts.set(selected,initial(v,selected));preferences.set(key,drafts.get(selected));redraw();}
      if(action==='chain-review'||action==='chain-remove'){
        if(!bridge||!connected()||snapshot().status!=='ready')return;
        try{const body=request(v,draft(v),action==='chain-remove'?'remove_layer':'set_layer');wanted=true;status={outcome:'checking',busy:true,message:"Reviewing changes before saving.",app_message_key:"model_controls.chain.c040"};redraw();bridge.prepare(JSON.stringify(body));}
        catch(error){status={outcome:'rejected',message:error.message,app_message_key:error.app_message_key||null};redraw();}
      }
    };
    const input=e=>{
      if(!e.target.id.startsWith('chain-edit-')||locked())return;
      const v=snapshot().value;if(!v)return;
      if(e.target.id==='chain-edit-name'){selected=e.target.value;preferences.set(key,draft(v));redraw();return;}
      const d=draft(v);if(!d)return;
      if(e.target.id==='chain-edit-enabled')d.enabled=e.target.value==='true';
      if(e.target.id==='chain-edit-base')d.base=e.target.checked;
      if(e.target.id==='chain-edit-targets')d.targets=e.target.value;
      preferences.set(key,d);if(!e.isComposing)redraw();
    };
    main.addEventListener('click',click);main.addEventListener('input',input);main.addEventListener('change',input);main.addEventListener('compositionend',input);
    dialog.addEventListener('change',sync);
    dialog.addEventListener('cancel',()=>{confirmation=null;});
    dialog.addEventListener('click',e=>{if(e.target.closest('[data-action]')?.dataset.action==='chain-cancel')hide();});
    dialog.addEventListener('submit',e=>{e.preventDefault();sync();if(!confirmation||dialog.querySelector('#chain-save').disabled)return;const token=confirmation.token;hide();status={outcome:'sending',busy:true,message:"Saving the configuration.",app_message_key:"model_controls.chain.c041"};redraw();bridge.submit(token);});
    const changed=raw=>{try{status={...JSON.parse(raw),app_message_key:null};if(disposed)return;redraw();sync();if(status.outcome==='review'&&['set_layer','remove_layer'].includes(status.action)&&wanted)show(status.review);}catch(_) {}};
    bridge?.stateChanged.connect(changed);
    return {panel,sync,hide,connect:()=>bridge?.refresh(),snapshot:()=>copy(status),destroy(){disposed=true;bridge?.stateChanged.disconnect(changed);main.removeEventListener('click',click);main.removeEventListener('input',input);main.removeEventListener('change',input);main.removeEventListener('compositionend',input);dialog.remove();}};
  }
  const api={initial,request,create};root.EfantasChainControls=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
