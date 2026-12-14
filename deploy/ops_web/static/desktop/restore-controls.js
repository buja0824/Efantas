/* Restore exercise is provided by an authenticated native fixture capability. */
(function(root) {
  'use strict';
  const uiText=(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback;
  const changeView = root.EfantasConfigChanges || require('./config-changes.js');
  const ownMessage=packet=>packet?.app_message_key?.startsWith('p2.controls.')?uiText(packet.app_message_key,packet.message):packet.message;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
  function changeSummary(changes) {
    return changes ? changeView.render(changes,true) : '';
  }
  function create(bridge, snapshot, connected, redraw) {
    let state = { available:false, busy:false, unresolved:false, outcome:'idle', message:"Checking the restoration practice server.",app_message_key:"p2.controls.restore_controls.c084" };
    let confirmation = null;
    const dialog = document.createElement('dialog');
    dialog.id = 'restore-dialog'; dialog.setAttribute('aria-labelledby','restore-title'); document.body.append(dialog);
    const selected = () => { const s=snapshot(); return s.value?.history.items.find(r=>r.name===s.selected); };
    const sameRejected = () => state.outcome==='rejected' && state.retryable===false && selected()
      && state.confirmed?.name===selected().name && state.confirmed?.candidate_token===selected().token
      && state.confirmed?.expected_revision===snapshot().value?.requested.revision;
    const usable = () => connected() && state.available && !state.busy && !state.unresolved && !sameRejected()
      && snapshot().status==='ready' && snapshot().deviceStatus==='ready' && selected()?.preview?.status==='ready';
    const pin = () => ({ name:selected().name, candidate_token:selected().token, expected_revision:selected().preview.revision, preview:selected().preview.changes });
    function panel() {
      return ("<section class=\"panel restore-controls\" data-key=\"restore-controls\"><div class=\"section-heading\"><h2>"+esc(uiText("p2.controls.restore_controls.c085","Restore sample configuration"))+"</h2><span class=\"badge\">"+esc(uiText("p2.controls.restore_controls.c086","Temporary data"))+"</span></div><div class=\"operation-content\"><p>"+esc(uiText("p2.controls.restore_controls.c087","Practice restoring the sample configuration to the selected candidate. This does not change a real device or running models."))+"</p>")
        + '<button class="button primary" data-action="restore-review"'+(usable()?'':' disabled')+(">"+esc(uiText("p2.controls.restore_controls.c088","Review restoring the selected candidate"))+"</button>")
        + (selected() && selected().preview?.status!=='ready'?("<p class=\"operation-warning\">"+esc(uiText("p2.controls.restore_controls.c089","Review the change summary before restoring. Check the configuration view if the server is outdated or the calculation failed."))+"</p>"):'')
        + '<div class="sample-command-status" role="status" aria-live="polite"><strong>'+esc(state.outcome==='saved'?uiText("p2.controls.restore_controls.c090","Configuration saved"):state.outcome==='failed'?uiText("p2.controls.config_restore.c057","Save outcome unconfirmed"):state.outcome==='unknown'?uiText("device_search_restart.outcome_unconfirmed","Outcome unconfirmed"):state.outcome==='in_progress'?uiText("p2.controls.config_restore.c056","Server processing"):state.outcome==='rejected'?(state.retryable===false?uiText("p2.controls.restore_controls.c091","Change request conditions"):uiText("p2.controls.restore_controls.c092","Review request again")):state.busy?uiText("p2.controls.restore_controls.c093","Processing request"):uiText("p2.controls.restore_controls.c094","Restoration practice"))+'</strong><p>'+esc(ownMessage(state))+'</p>'
        + (state.saved_revision?("<p>"+esc(uiText("model_controls.chain.c023","Saved configuration: "))+"<code>")+esc(state.saved_revision)+("</code></p><p>"+esc(uiText("p2.controls.restore_controls.c095","Compare with the runner start record to check whether execution reflects the configuration. This practice does not restart the runner."))+"</p>"):'')
        + (state.command_id?("<p class=\"field-help\">"+esc(uiText("p2.controls.restore_controls.c096","Request ID: ")))+esc(state.command_id)+'</p>':'')
        + (state.outcome==='saved'?changeSummary(state.changes):'')
        + ("<button class=\"quiet-link\" data-action=\"restore-refresh\">"+esc(uiText("p2.controls.restore_controls.c097","Check processing status again"))+"</button></div></div></section>");
    }
    function sync() {
      if (!confirmation || !dialog.open) return;
      const valid = usable() && JSON.stringify(confirmation)===JSON.stringify(pin());
      dialog.querySelector('#restore-confirm').disabled = !valid;
      const error=dialog.querySelector('#restore-error'); error.hidden=valid;
      error.textContent=valid?'':uiText("p2.controls.restore_controls.c098","The configuration, candidate, or connection changed during review. Go back and check again.");
    }
    function show() {
      if (!usable()) return;
      confirmation = pin(); const item=selected();
      dialog.innerHTML=("<div class=\"dialog-content\"><div class=\"eyebrow\">"+esc(uiText("p2.controls.restore_controls.c085","Restore sample configuration"))+"</div><h2 id=\"restore-title\">"+esc(uiText("p2.controls.restore_controls.c099","Restore the previous configuration?"))+"</h2><dl class=\"confirmation\"><dt>"+esc(uiText("p2.controls.restore_controls.c100","Stage"))+"</dt><dd>")+esc(item.name)+("</dd><dt>"+esc(uiText("model_controls.deploy.c043","Current model"))+"</dt><dd>")+esc(item.currentKnown?(item.current?.card||item.current?.model||(item.current?uiText("setup.model.no_info","No information"):uiText("p2.controls.restore_controls.c102","Not in the current configuration"))):uiText("setup.model.no_info","No information"))+("</dd><dt>"+esc(uiText("p2.controls.config_restore.c074","Model to restore"))+"</dt><dd>")+esc(item.card||item.model||uiText("setup.model.no_info","No information"))+("</dd><dt>"+esc(uiText("p2.controls.config_restore.c075","Engine to restore"))+"</dt><dd>")+esc(item.engine||uiText("setup.model.no_info","No information"))+'</dd></dl>'+changeView.render(confirmation.preview)+("<p>"+esc(uiText("p2.controls.restore_controls.c103","Save these changes to the sample configuration. Saving and applying them to the runner are separate steps."))+"</p><p id=\"restore-error\" class=\"form-error\" role=\"alert\" hidden></p><div class=\"dialog-actions\"><button id=\"restore-cancel\" class=\"button secondary-button\">"+esc(uiText("sllm_preparation.action.back","Go back"))+"</button><button id=\"restore-confirm\" class=\"button primary\">"+esc(uiText("p2.controls.restore_controls.c085","Restore sample configuration"))+"</button></div></div>");
      dialog.showModal(); dialog.querySelector('#restore-cancel').focus({preventScroll:true}); dialog.scrollTop=0;
    }
    const click = event => {
      const action=event.target.closest('[data-action]')?.dataset.action;
      if(action==='restore-review') show();
      if(action==='restore-refresh') { bridge.refresh(); root.EfantasDesktop.provider.refresh(); }
    };
    document.querySelector('#main').addEventListener('click',click);
    dialog.addEventListener('click',event=>{
      if(event.target.id==='restore-cancel') { confirmation=null; dialog.close(); }
      if(event.target.id==='restore-confirm' && confirmation && !event.target.disabled) {
        sync(); if(event.target.disabled) return;
        const command=confirmation; confirmation=null; state.busy=true; (state.app_message_key="p2.controls.restore_controls.c104",state.message="Checking the current configuration and candidate.");
        dialog.close(); redraw(); bridge.submit(JSON.stringify(command));
      }
    });
    dialog.addEventListener('cancel',()=>{confirmation=null;});
    const changed=raw=>{state=JSON.parse(raw); redraw(); sync();};
    bridge.stateChanged.connect(changed);
    return { panel,sync,connect:()=>bridge.refresh(),snapshot:()=>structuredClone(state),
      hide(){confirmation=null;if(dialog.open)dialog.close();},
      destroy(){bridge.stateChanged.disconnect(changed);document.querySelector('#main').removeEventListener('click',click);dialog.remove();} };
  }
  root.EfantasRestoreControls={create,changeSummary};
  if(typeof module!=='undefined' && module.exports) module.exports={changeSummary};
})(globalThis);
