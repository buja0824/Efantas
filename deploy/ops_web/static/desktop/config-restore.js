/* Production restore uses the same native command journal as chain edits/deploy. */
(function(root) {
  'use strict';
  const uiText=(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback;
  const changes = root.EfantasConfigChanges || require('./config-changes.js');
  const ownMessage=packet=>packet?.app_message_key?.startsWith('p2.controls.')?uiText(packet.app_message_key,packet.message):packet.message;
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  function pin(snapshot) {
    const item = snapshot.value?.history.items.find(r => r.name === snapshot.selected);
    if (!item || item.preview?.status !== 'ready' || !item.token || !item.engine
        || item.preview.revision !== snapshot.value.requested.revision) return null;
    return {action:'restore_layer', name:item.name, candidate_token:item.token,
      expected_revision:item.preview.revision, preview:changes.normalize(item.preview.changes)};
  }
  function sameRejected(state, input) {
    return !!(input && state.action === 'restore_layer' && state.outcome === 'rejected' && state.retryable === false
      && ['name','candidate_token','expected_revision'].every(k => input[k] === state.confirmed?.[k]));
  }
  function create(bridge, snapshot, connected, redraw) {
    let state = {outcome:'idle'}, confirmation = null, wanted = null, disposed = false;
    const dialog = document.createElement('dialog');
    dialog.id = 'config-restore-dialog'; dialog.setAttribute('aria-labelledby','config-restore-title'); document.body.append(dialog);
    const locked = () => state.busy || state.unresolved;
    const usable = () => !!(bridge && connected() && snapshot().status === 'ready' && snapshot().deviceStatus === 'ready'
      && snapshot().value?.device.query.usable && !locked() && pin(snapshot()) && !sameRejected(state,pin(snapshot())));
    function panel() {
      const own = state.action === 'restore_layer';
      return ("<section class=\"panel server-restore\" data-key=\"server-restore\"><div class=\"section-heading\"><h2>"+esc(uiText("p2.controls.config_restore.c047","Restore the selected previous configuration"))+"</h2><span class=\"badge\">"+esc(uiText("p2.controls.config_restore.c048","Save to server and device"))+"</span></div><div class=\"operation-content\">")
        + ("<p>"+esc(uiText("p2.controls.config_restore.c049","Save the previous model and settings for the stage selected above to the PC and device. This does not restore the entire system to an earlier point."))+"</p>")
        + '<button class="button primary" data-action="config-restore-review"'+(usable()?'':' disabled')+(">"+esc(uiText("p2.controls.config_restore.c050","Review restoration"))+"</button>")
        + (!bridge?("<p class=\"field-help\">"+esc(uiText("p2.controls.config_restore.c051","Enable saving previous configurations in the server connection settings to use this feature."))+"</p>"):'')
        + (bridge && !pin(snapshot())?("<p class=\"field-help\">"+esc(uiText("p2.controls.config_restore.c052","Select a restoration candidate that provides a change summary."))+"</p>"):'')
        + (sameRejected(state,pin(snapshot()))?("<p class=\"operation-warning\">"+esc(uiText("p2.controls.config_restore.c053","A request with the same conditions was rejected. Check the target, engine, and other conditions, then review a changed candidate or configuration."))+"</p>"):'')
        + ((own || locked())?'<div class="sample-command-status" role="status"><strong>'+esc(own?({saved:uiText("p2.controls.config_restore.c054","Restored configuration saved"),rejected:uiText("p2.controls.config_restore.c055","Review restoration request"),in_progress:uiText("p2.controls.config_restore.c056","Server processing"),failed:uiText("p2.controls.config_restore.c057","Save outcome unconfirmed"),unknown:uiText("device_search_restart.outcome_unconfirmed","Outcome unconfirmed")}[state.outcome] || uiText("p2.controls.config_restore.c059","Restoration request")):uiText("p2.controls.config_restore.c060","Checking another configuration change"))+'</strong><p>'+esc(ownMessage(state))+'</p>'
          + (own && state.saved_revision?("<p>"+esc(uiText("model_controls.chain.c023","Saved configuration: "))+"<code>")+esc(state.saved_revision)+("</code></p><p>"+esc(uiText("p2.controls.config_restore.c062","Search does not restart automatically. Compare the saved device configuration with the runner start record on this screen. Prepare the query again if the attribute model changed."))+"</p>"):'')
          + (own && state.outcome === 'saved' && state.changes?changes.render(state.changes,true):'')
          + ("<div class=\"deploy-links\"><button class=\"button secondary-button\" data-action=\"config-restore-refresh\">"+esc(uiText("p2.controls.config_restore.c063","Refresh receipt and configuration"))+"</button><a class=\"button secondary-button\" href=\"#chain\">"+esc(uiText("p2.controls.config_restore.c064","View execution chain"))+"</a><a class=\"button secondary-button\" href=\"#tasks\">"+esc(uiText("model_controls.deploy.c026","View tasks"))+"</a></div></div>"):'')
        + ("<p class=\"field-help\">"+esc(uiText("p2.controls.config_restore.c066","The server checks that the engine exists on the device when requested. File existence does not guarantee successful model execution. Restart the runner separately."))+"</p></div></section>");
    }
    function hide() { wanted=null; confirmation=null; if(dialog.open) dialog.close(); }
    function sync() {
      if(!confirmation || !dialog.open) return;
      const valid=usable() && equal(pin(snapshot()),confirmation.intent);
      dialog.querySelector('#config-restore-confirm').disabled=!valid || !dialog.querySelector('#config-restore-accept').checked;
      dialog.querySelector('#config-restore-error').hidden=!!valid;
    }
    function show(review) {
      confirmation=review; wanted=null;
      const model=v=>v?.card_id || v?.hf_id || uiText("device_models.model_id_unknown","Model identifier not reported");
      dialog.innerHTML=("<form method=\"dialog\" class=\"dialog-content\"><h2 id=\"config-restore-title\">"+esc(uiText("p2.controls.config_restore.c068","Save the previous configuration for this stage?"))+"</h2><dl class=\"operation-facts\"><dt>"+esc(uiText("device_models.device","Target device"))+"</dt><dd>")+esc(review.device||uiText("device_search_restart.device_configured_on_the_server","Device configured on the server"))+("</dd><dt>"+esc(uiText("p2.controls.config_restore.c071","Stage to restore"))+"</dt><dd>")+esc(review.command.name)+("</dd><dt>"+esc(uiText("model_controls.deploy.c043","Current model"))+"</dt><dd>")+esc(review.current?model(review.current):uiText("device_configuration.stage_absent_from_current_configuration","Stage absent from current configuration"))+("</dd><dt>"+esc(uiText("p2.controls.config_restore.c074","Model to restore"))+"</dt><dd>")+esc(model(review.candidate))+("</dd><dt>"+esc(uiText("p2.controls.config_restore.c075","Engine to restore"))+"</dt><dd>")+esc(review.candidate.engine)+'</dd></dl>'
        + changes.render(review.changes)
        + ("<p>"+esc(uiText("p2.controls.config_restore.c076","The stage settings shown above change along with the model and engine. Removed stages may be added again. Saving is rejected if the engine is missing on the device."))+"</p>")
        + ("<p>"+esc(uiText("p2.controls.config_restore.c077","This request saves the configuration without starting or stopping the runner. Restart separately to apply it. Prepare the query again if the attribute model changes."))+"</p>")
        + ("<label class=\"deploy-ack\"><input id=\"config-restore-accept\" type=\"checkbox\">"+esc(uiText("p2.controls.config_restore.c078","I have reviewed the stage, changes, and need for a separate restart."))+"</label>")
        + ("<p id=\"config-restore-error\" class=\"form-error\" hidden>"+esc(uiText("p2.controls.config_restore.c079","The configuration, candidate, or connection changed. Go back and review again."))+"</p><div class=\"dialog-actions\"><button class=\"button secondary-button\" type=\"button\" data-action=\"config-restore-cancel\">"+esc(uiText("sllm_preparation.action.back","Go back"))+"</button><button id=\"config-restore-confirm\" type=\"submit\" class=\"button primary\" disabled>"+esc(uiText("p2.controls.config_restore.c081","Save previous configuration"))+"</button></div></form>");
      dialog.showModal(); dialog.querySelector('[data-action=config-restore-cancel]').focus({preventScroll:true}); dialog.scrollTop=0; sync();
    }
    const main=document.querySelector('#main');
    const click=e=>{
      const action=e.target.closest('[data-action]')?.dataset.action;
      if(action==='config-restore-refresh'){bridge?.refresh();root.EfantasDesktop.provider.refresh();return;}
      if(action!=='config-restore-review' || !usable())return;
      wanted=pin(snapshot()); state={action:'restore_layer',outcome:'checking',busy:true,message:"Checking the restoration candidate and current configuration again.",app_message_key:"p2.controls.config_restore.c082"}; redraw();
      bridge.prepare(JSON.stringify(wanted));
    };
    main.addEventListener('click',click);
    dialog.addEventListener('change',sync);
    dialog.addEventListener('cancel',()=>{confirmation=null;});
    dialog.addEventListener('click',e=>{if(e.target.closest('[data-action]')?.dataset.action==='config-restore-cancel')hide();});
    dialog.addEventListener('submit',e=>{
      e.preventDefault();sync();if(!confirmation || dialog.querySelector('#config-restore-confirm').disabled)return;
      const token=confirmation.token;hide();state={action:'restore_layer',outcome:'checking',busy:true,message:"Refreshing the reviewed restoration before sending it.",app_message_key:"p2.controls.config_restore.c083"};redraw();bridge.submit(token);
    });
    const changed=raw=>{try{
      state=JSON.parse(raw);if(disposed)return;redraw();sync();
      if(state.action==='restore_layer' && state.outcome==='review' && wanted && equal(wanted,pin(snapshot())))show(state.review);
    }catch(_) {}};
    bridge?.stateChanged.connect(changed);
    return {panel,sync,hide,snapshot:()=>JSON.parse(JSON.stringify(state)),connect:()=>bridge?.refresh(),
      destroy(){disposed=true;bridge?.stateChanged.disconnect(changed);main.removeEventListener('click',click);dialog.remove();}};
  }
  const api={pin,sameRejected,create};root.EfantasConfigRestore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
