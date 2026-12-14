/* User opinions are separate from local read marks and reviewed training labels. */
(function(root) {
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const labels = () => ({ true_positive:tr("device_view.correct","Correct"), false_positive:tr("device_legacy.incorrect","Incorrect"), unsure:tr("device_legacy.unsure","Unsure") });
  const object = value => !!value && typeof value === 'object' && !Array.isArray(value);
  const text = value => typeof value === 'string' || typeof value === 'number' ? String(value) : '';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function normalize(event) {
    const origin = object(event.origin) ? event.origin : {};
    const raw = event.feedback ?? null;
    const valid = object(raw) && typeof raw.verdict === 'string' && Object.hasOwn(labels(),raw.verdict)
      && ['at','by','reason'].every(k => raw[k] == null || typeof raw[k] === 'string');
    return { reference:[event.id,event.query_id,event.camera ?? event.camera_id,event.timestamp ?? event.ts,origin.session].map((v,i)=>i===3 && typeof v==='number'?v:text(v)),
      previous:raw, status:raw === null ? 'absent' : valid ? 'ready' : 'invalid',
      verdict:valid ? raw.verdict : null, at:valid ? raw.at : null, by:valid ? raw.by : null, reason:valid ? raw.reason : null,
      session:typeof origin.session === 'string' && origin.session ? origin.session : null,
      originKnown:object(event.origin) && (origin.session === null || typeof origin.session === 'string') };
  }
  function record(event, connected) {
    const f=event.feedback;
    return '<p class="field-help">'+(connected?tr("sllm_preparation.review.server","Server"):tr("device_graph.status.last","Last received state"))+(esc(tr("device_legacy.assessment"," assessment: "))+"<strong>")+esc(f.status==='ready'?labels()[f.verdict]:f.status==='invalid'?tr("device_legacy.check_data_format","Check data format"):tr("device_operations.no_record","No record"))+'</strong>'
      +(f.status==='ready'?' · '+esc(f.by||tr("device_legacy.author_not_provided","Author not provided"))+' · '+esc(f.at||tr("device_legacy.time_not_provided","Time not provided")):'')+'</p>'
      +(f.reason?'<p class="feedback-reason">'+esc(f.reason)+'</p>':'')
      +'<p class="field-help">'+(f.session?tr("device_legacy.this_report_is_linked_to_a_collection_session_and_is_available_when_reviewing_that_segment","This report is linked to a collection session and is available when reviewing that segment."):f.originKnown?tr("device_legacy.this_report_is_not_linked_to_a_collection_session_this_assessment_alone_does_not_create_tr","This report is not linked to a collection session. This assessment alone does not create training data."):tr("device_legacy.collection_session_linkage_was_not_provided","Collection session linkage was not provided."))+'</p>';
  }
  function create(bridge, preferences, snapshot, redraw) {
    let states={}, confirmation=null;
    const dialog=document.createElement('dialog');
    dialog.id='feedback-dialog';dialog.setAttribute('aria-labelledby','feedback-title');document.body.append(dialog);
    const eventById=id=>snapshot().events.find(e=>e.id===id);
    const busy=id=>['checking','sending'].includes(states[id]?.status);
    const stateText=value=>value?.appMessageKey?tr(value.appMessageKey,value.message):value?.message;
    function quick(event) {
      if(!bridge)return ("<small>"+esc(tr("device_legacy.enable_assessment_saving_in_your_connection_permissions_to_leave_feedback","Enable assessment saving in your connection permissions to leave feedback."))+"</small>");
      const disabled=!snapshot().connected||busy(event.id)||event.feedback.status==='invalid';
      return ("<div class=\"feedback-quick\" role=\"group\" aria-label=\""+esc(tr("device_legacy.alert_assessment","Alert assessment"))+"\">")+Object.entries(labels()).map(([verdict,label])=>'<button type="button" class="button secondary-button" data-action="feedback-quick" data-id="'+event.id+'" data-verdict="'+verdict+'" aria-pressed="'+(event.feedback.verdict===verdict)+'"'+(disabled?' disabled':'')+'>'+label+'</button>').join('')
        +(event.feedback.verdict==='false_positive'?'<button type="button" class="quiet-link" data-action="feedback-open" data-id="'+event.id+("\" data-verdict=\"false_positive\">"+esc(tr("device_legacy.add_actual_values_optional","Add actual values (optional)"))+"</button>"):'')+'</div>'
        +(states[event.id]?'<small role="status">'+esc(stateText(states[event.id]))+'</small>':'');
    }
    function sendQuick(id,verdict){
      const event=eventById(id);
      if(!bridge||!event||!Object.hasOwn(labels(),verdict)||!snapshot().connected||busy(id)||event.feedback.status==='invalid')return;
      if(states[id]?.status==='unknown'){show(id,verdict);return;}
      if(event.feedback.verdict===verdict)return; // Keep an existing reason and actual values.
      states[id]={status:'checking',appMessageKey:'device_legacy.saving_alert_assessment',message:tr("device_legacy.saving_alert_assessment","Saving alert assessment.")};
      bridge.submit(JSON.stringify({event_id:id,verdict,reference:event.feedback.reference,previous:event.feedback.previous,by:preferences.get('feedback-by',(root.EfantasLegacyKorean?.['feedback.default_author']??'User')),reason:'',groups:{}}));redraw();
    }
    function panel(event) {
      const s=states[event.id];
      return '<section class="feedback-panel" data-key="feedback-'+event.id+("\"><h3>"+esc(tr("device_legacy.does_this_report_match_your_request","Does this report match your request?"))+"</h3>")
        +record(event,snapshot().connected)+("<p class=\"field-help\">"+esc(tr("device_legacy.your_assessment_is_saved_on_the_server_and_considered_before_image_model_judgments_during_","Your assessment is saved on the server and considered before image-model judgments during calibration. It is separate from reviewed labels and accuracy metrics."))+"</p>")
        +(bridge?("<p>"+esc(tr("device_legacy.record_with_a_reason","Record with a reason"))+"</p><div class=\"feedback-choices\">")+Object.entries(labels()).map(([id,label])=>'<button class="button secondary-button" data-action="feedback-open" data-id="'+event.id+'" data-verdict="'+id+'" aria-pressed="'+(event.feedback.verdict===id)+'"'+(!snapshot().connected||busy(event.id)||event.feedback.status==='invalid'?' disabled':'')+'>'+label+'</button>').join('')+'</div>':'')
        +(s?'<div class="feedback-status" data-status="'+s.status+'" role="status" aria-live="polite">'+esc(stateText(s))+(s.status==='unknown'?("<p>"+esc(tr("device_legacy.review_the_current_record_before_submitting_another_assessment_if_the_earlier_request_was_","Review the current record before submitting another assessment. If the earlier request was saved, a new submission may add another record."))+"</p>"):'')+'</div>':'')
        +(bridge?("<button class=\"quiet-link\" data-action=\"feedback-refresh\">"+esc(tr("device_legacy.refresh_server_records","Refresh server records"))+"</button>"):'')+'</section>';
    }
    function sync() {
      if(!confirmation || !dialog.open)return;
      const event=eventById(confirmation.event_id);
      const valid=snapshot().connected && event && !busy(event.id)
        && JSON.stringify(event.feedback.reference)===JSON.stringify(confirmation.reference)
        && JSON.stringify(event.feedback.previous)===JSON.stringify(confirmation.previous);
      dialog.querySelector('#feedback-save').disabled=!valid;
      dialog.querySelector('#feedback-error').hidden=!!valid;
    }
    function hide(){confirmation=null;if(dialog.open)dialog.close();}
    function show(id,verdict) {
      const event=eventById(id);
      if(!bridge||!event||!Object.hasOwn(labels(),verdict)||!snapshot().connected||busy(id)||event.feedback.status==='invalid')return;
      confirmation={event_id:id,verdict,reference:event.feedback.reference,previous:event.feedback.previous};
      dialog.innerHTML=("<form method=\"dialog\" class=\"dialog-content\"><div class=\"eyebrow\">"+esc(tr("device_legacy.report_assessment","Report assessment"))+"</div><h2 id=\"feedback-title\">")+labels()[verdict]+(esc(tr("device_legacy.save_this_assessment",": save this assessment?"))+"</h2><p>")+esc(event.title)+'</p>'
        +record(event,true)+(verdict==='false_positive'?("<fieldset class=\"feedback-groups\"><legend>"+esc(tr("device_legacy.what_was_actually_present_optional","What was actually present? (optional)"))+"</legend>")+event.attributes.map(([name])=>'<label class="feedback-field">'+esc(name)+'<input data-feedback-group="'+esc(name)+("\" maxlength=\"200\" placeholder=\""+esc(tr("device_legacy.example_blue_wearing_a_safety_helmet","Example: blue, wearing a safety helmet"))+"\" value=\"")+esc(event.feedback.previous?.groups?.[name]||'')+'"></label>').join('')+("<p>"+esc(tr("device_legacy.if_the_attribute_was_absent_explain_it_in_the_reason_below","If the attribute was absent, explain it in the reason below."))+"</p></fieldset>"):'')+("<label class=\"feedback-field\">"+esc(tr("device_legacy.reason_optional","Reason (optional)"))+"<textarea id=\"feedback-reason\" maxlength=\"1000\" rows=\"3\"></textarea></label>")
        +("<label class=\"feedback-field\">"+esc(tr("device_legacy.author_display_name","Author display name"))+"<input id=\"feedback-by\" maxlength=\"80\" required value=\"")+esc(preferences.get('feedback-by',(root.EfantasLegacyKorean?.['feedback.default_author']??'User')))+'"></label>'
        +("<p class=\"field-help\">"+esc(tr("device_legacy.assessments_are_saved_on_the_server_as_new_records_existing_records_are_retained","Assessments are saved on the server as new records. Existing records are retained."))+"</p>")
        +(states[id]?.status==='unknown'?("<p class=\"notice\">"+esc(tr("device_legacy.the_previous_request_s_outcome_is_unknown_review_the_server_record_above_before_submitting","The previous request's outcome is unknown. Review the server record above before submitting a new assessment."))+"</p>"):'')
        +("<p id=\"feedback-error\" class=\"form-error\" hidden>"+esc(tr("device_legacy.the_report_assessment_record_or_connection_changed_return_and_review_it_again","The report, assessment record, or connection changed. Return and review it again."))+"</p>")
        +("<div class=\"dialog-actions\"><button id=\"feedback-cancel\" type=\"button\" class=\"button secondary-button\">"+esc(tr("lifecycle.native.back","Go back"))+"</button><button id=\"feedback-save\" type=\"submit\" class=\"button primary\">"+esc(tr("device_legacy.save_assessment","Save assessment"))+"</button></div></form>");
      dialog.querySelector('#feedback-reason').value=event.feedback.reason||'';
      dialog.lang=root.EfantasLocale?.language?.()||'ko';
      dialog.showModal();dialog.querySelector('#feedback-reason').focus();
    }
    dialog.addEventListener('click',event=>{if(event.target.id==='feedback-cancel')hide();});
    dialog.addEventListener('cancel',()=>{confirmation=null;});
    dialog.addEventListener('submit',event=>{
      event.preventDefault();sync();if(!confirmation||dialog.querySelector('#feedback-save').disabled)return;
      const by=dialog.querySelector('#feedback-by').value.trim();if(!by){dialog.querySelector('#feedback-by').focus();return;}
      const groups=Object.fromEntries([...dialog.querySelectorAll('[data-feedback-group]')].filter(e=>e.value.trim()).map(e=>[e.dataset.feedbackGroup,e.value.trim()]));
      const body={...confirmation,by,reason:dialog.querySelector('#feedback-reason').value.trim(),groups};
      preferences.set('feedback-by',by);hide();
      states[body.event_id]={status:'checking',appMessageKey:'device_legacy.checking_the_report_and_its_current_assessment_record',message:tr("device_legacy.checking_the_report_and_its_current_assessment_record","Checking the report and its current assessment record.")};redraw();bridge.submit(JSON.stringify(body));
    });
    const click=event=>{
      const target=event.target.closest('[data-action]');if(!target)return;
      if(target.dataset.action==='feedback-quick'){event.stopPropagation();sendQuick(target.dataset.id,target.dataset.verdict);}
      if(target.dataset.action==='feedback-open')show(target.dataset.id,target.dataset.verdict);
      if(target.dataset.action==='feedback-refresh')bridge?.refresh();
    };
    document.querySelector('#main').addEventListener('click',click);
    const changed=raw=>{try{states=JSON.parse(raw);redraw();sync();}catch(_){/* Keep prior local request status. */}};
    bridge?.stateChanged.connect(changed);
    return {panel,quick,sync,hide,snapshot:()=>structuredClone(states),connect:()=>bridge?.refresh(),
      destroy(){bridge?.stateChanged.disconnect(changed);document.querySelector('#main').removeEventListener('click',click);dialog.remove();}};
  }
  const api={normalize,record,create};root.EfantasFeedback=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
