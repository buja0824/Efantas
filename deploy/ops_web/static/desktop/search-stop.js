/* Stop has its own confirmation, sharing the native journal with other mutations. */
(function(root){
  'use strict';
  const tr = (key, fallback, values = {}) => root.EfantasLocale?.t?.('device_search_stop.' + key, values, fallback) ?? fallback.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  const appMessage=item=>item?.app_message_key ? root.EfantasLocale?.t?.(item.app_message_key,{},item.message||'')??item.message : item.message;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function pin(s){return s.connected&&Number.isSafeInteger(s.searchGeneration)&&s.searchGeneration>=0&&['running','deploying','error'].includes(s.task?.status)
    ?{action:'stop_search',expected_generation:s.searchGeneration}:null;}
  function create(bridge,snapshot,redraw){
    let state={outcome:'idle'},wanted=false,confirmation=null,disposed=false;
    const dialog=document.createElement('dialog');dialog.id='search-stop-dialog';dialog.setAttribute('aria-labelledby','stop-title');document.body.append(dialog);
    const usable=()=>!!(bridge?.allowStop&&pin(snapshot())&&!state.busy&&!state.unresolved);
    const button=(action,label,disabled=false)=>'<button type="button" class="button secondary-button" data-action="stop-'+action+'"'+(disabled?' disabled':'')+'>'+label+'</button>';
    function panel(){
      const own=state.action==='stop_search';
      return ("<section class=\"panel search-stop\" data-key=\"search-stop\"><div class=\"section-heading\"><h2>" + esc(tr("stop_the_current_search", "Stop the current search")) + "</h2></div><div class=\"operation-content\"><p>" + esc(tr("review_and_stop_the_running_or_preparing_search_stored", "Review and stop the running or preparing search. Stored models and findings are retained.")) + "</p>")
        +button('review',tr("review_the_search_to_stop", "Review the search to stop"),!usable())
        +(!bridge?.allowStop?("<p class=\"field-help\">" + esc(tr("enable_search_stop_in_app_change_workspace_to_use", "Enable Search stop in App → Change workspace to use this feature.")) + "</p>"):'')
        +(own||state.busy||state.unresolved?'<div class="sample-command-status" role="status"><strong>'+esc(own?({stopped:tr("stop_command_completed", "Stop command completed"),stop_failed:tr("stop_failed", "Stop failed"),unknown:tr("stop_outcome_unconfirmed", "Stop outcome unconfirmed"),stopping:tr("stopping", "Stopping"),rejected:tr("stop_rejected_review_again", "Stop rejected; review again"),checking:tr("checking_search", "Checking search"),sending:tr("sending_stop_request", "Sending stop request"),review:tr("review_stop_details", "Review stop details")}[state.outcome]||tr("check_search", "Check search")):tr("checking_another_request_s_outcome", "Checking another request’s outcome"))+'</strong><p>'+esc(appMessage(state))+'</p>'+(own&&state.command_id?("<small>" + esc(tr("command", "Command ")))+esc(state.command_id)+'</small>':'')+'</div>':'')
        +button('refresh',tr("refresh_outcome", "Refresh outcome"))+("<p class=\"field-help\">" + esc(tr("if_a_change_request_is_pending_or_has_an", "If a change request is pending or has an unconfirmed outcome, retrieve its result first. Stop completion belongs to that command; a new search may have started afterward.")) + "</p></div></section>");
    }
    function hide(){wanted=false;confirmation=null;if(dialog.open)dialog.close();}
    function sync(){
      if(!confirmation||!dialog.open)return;
      const s=snapshot(),b=confirmation.command.baseline;
      const valid=usable()&&s.searchGeneration===b.generation&&(s.task?.id||null)===(b.query_id||null)&&s.task?.request===b.request&&s.task?.status===b.status;
      dialog.querySelector('#stop-confirm').disabled=!valid||!dialog.querySelector('#stop-accept').checked;
      dialog.querySelector('#stop-error').hidden=!!valid;
    }
    function show(review){
      confirmation=review;wanted=false;const b=review.command.baseline;
      dialog.innerHTML=("<form method=\"dialog\" class=\"dialog-content\"><h2 id=\"stop-title\">" + esc(tr("stop_this_search", "Stop this search?")) + "</h2><dl class=\"operation-facts\">")
        +[[tr("target_device", "Target device"),review.device||tr("device_configured_on_the_server", "Device configured on the server")],[tr("request", "Request"),b.request||tr("not_available", "Not available")],[tr("query", "Query"),b.query_id||tr("preparing", "Preparing")],[tr("search_generation", "Search generation"),b.generation]].map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+("</dl><p>" + esc(tr("the_current_search_and_any_preparing_execution_will_stop", "The current search and any preparing execution will stop. The server and app remain open, and stored models and findings are retained.")) + "</p>")
        +("<label class=\"deploy-ack\"><input id=\"stop-accept\" type=\"checkbox\">" + esc(tr("i_have_checked_which_search_will_stop", "I have checked which search will stop.")) + "</label><p id=\"stop-error\" class=\"form-error\" hidden>" + esc(tr("the_search_or_connection_changed_go_back_and_check", "The search or connection changed. Go back and check again.")) + "</p><div class=\"dialog-actions\">")+button('cancel',tr("go_back", "Go back"))+("<button type=\"submit\" id=\"stop-confirm\" class=\"button primary\" disabled>" + esc(tr("request_search_stop", "Request search stop")) + "</button></div></form>");
      dialog.showModal();dialog.querySelector('[data-action=stop-cancel]').focus({preventScroll:true});dialog.scrollTop=0;sync();
    }
    const main=document.querySelector('#main');
    const click=e=>{const action=e.target.closest('[data-action]')?.dataset.action;
      if(action==='stop-refresh'){bridge?.refresh();root.EfantasDesktop.provider.refresh();}
      if(action!=='stop-review'||!usable())return;
      wanted=true;state={action:'stop_search',busy:true,outcome:'checking',message:"Checking the current search.",app_message_key:'device_search_stop.checking_the_current_search'};redraw();bridge.prepare(JSON.stringify(pin(snapshot())));
    };
    main.addEventListener('click',click);dialog.addEventListener('change',sync);
    dialog.addEventListener('cancel',()=>{wanted=false;confirmation=null;});
    dialog.addEventListener('click',e=>{if(e.target.closest('[data-action]')?.dataset.action==='stop-cancel')hide();});
    dialog.addEventListener('submit',e=>{e.preventDefault();sync();if(!confirmation||dialog.querySelector('#stop-confirm').disabled)return;const token=confirmation.token;hide();bridge.submit(token);});
    const changed=raw=>{try{state=JSON.parse(raw);if(disposed)return;redraw();sync();if(state.action==='stop_search'&&state.outcome==='review'&&wanted)show(state.review);}catch(_){}};
    bridge?.stateChanged.connect(changed);
    return {panel,sync,hide,snapshot:()=>JSON.parse(JSON.stringify(state)),connect:()=>bridge?.refresh(),destroy(){disposed=true;bridge?.stateChanged.disconnect(changed);main.removeEventListener('click',click);dialog.remove();}};
  }
  const api={pin,create};root.EfantasSearchStop=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
