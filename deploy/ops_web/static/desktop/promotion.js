/* Card-scoped promotion review. Declarations and recorded measurements stay separate. */
(function (root) {
  'use strict';
  const dateLocale=()=>root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const copy = value => JSON.parse(JSON.stringify(value));
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function text(value, required=false) {
    if (value == null && !required) return '';
    if (typeof value!=='string' || (required && !value.trim())) throw Error('Invalid review text');
    return value;
  }
  function optional(raw, key, check) {
    if (!Object.hasOwn(raw,key)) return {status:'absent'};
    if (raw[key]===null) return {status:'none'};
    try { return {status:'ready', value:check(raw[key])}; }
    catch (_) { return {status:'invalid'}; }
  }
  function record(value) {
    if (!object(value)) throw Error('Invalid record');
    return copy(value);
  }
  function strings(value) {
    if (!Array.isArray(value) || value.some(v=>typeof v!=='string')) throw Error('Invalid list');
    return [...value];
  }
  function normalize(raw, cardId) {
    if (!object(raw) || text(raw.card_id,true)!==cardId) throw Error('Wrong card');
    const candidate=optional(raw,'candidate',record);
    return {cardId, revision:text(raw.revision,true), stage:text(raw.stage,true), by:text(raw.by), at:text(raw.at), note:text(raw.note),
      approvalContract:text(raw.approval_contract), evidenceSource:copy({gate_g1:raw.gate_g1??null,gate_g2:raw.gate_g2??null}),
      profile:optional(raw,'profile',record), candidate,
      g1:optional(raw,'gate_g1',value=>{ const g=record(value); text(g.state,true); return g; }),
      g2:optional(raw,'gate_g2',value=>{
        const g=record(value);
        if (g.conditions!=null && !Array.isArray(g.conditions)) throw Error('Invalid conditions');
        g.conditions=g.conditions==null?null:g.conditions.map(c=>{
          try {
            if (!object(c) || typeof c.evidence_ok!=='boolean') throw Error('Invalid condition');
            const name=text(c.name), illumination=text(c.illumination);
            const evidence=c.evidence==null?null:record(c.evidence);
            for (const key of ['kind','id','sha','candidate_id','session','at']) if (evidence) text(evidence[key]);
            const cid=candidate.status==='ready'?candidate.value.candidate_id:null;
            const mismatch=!!(evidence?.candidate_id && cid && evidence.candidate_id!==cid);
            return {status:'ready',name,illumination,evidence,mismatch,
              inconsistent:c.evidence_ok && (!evidence || !(evidence.id || evidence.sha) || mismatch), evidenceOk:c.evidence_ok};
          } catch (_) { return {status:'invalid'}; }
        });
        return g;
      }),
      gaps:optional(raw,'condition_gap',strings), limits:optional(raw,'known_limits',strings), accepted:optional(raw,'accepted_limits',strings)};
  }
  function createStore(bridge) {
    let visible=false, disposed=false;
    let state={cardId:null,opened:false,status:'idle',value:null,updatedAt:null,changed:false};
    const listeners=new Set();
    const emit=()=>{if (!disposed) listeners.forEach(fn=>fn(copy(state)));};
    const watch=()=>bridge.watchPromotion(visible && state.opened && state.cardId ? state.cardId : '');
    function receive(raw) {
      if (disposed || !visible || !state.opened) return;
      try {
        const packet=JSON.parse(raw);
        if (!object(packet)) throw Error('Invalid packet');
        if (packet.cardId!==state.cardId) return;
        if (packet.status==='ready') {
          const value=normalize(packet.data,state.cardId);
          if (typeof packet.receivedAt!=='string' || Number.isNaN(Date.parse(packet.receivedAt))) throw Error('Invalid receipt');
          state={...state,value,status:'ready',updatedAt:packet.receivedAt,
            changed:state.changed || !!(state.value && state.value.revision!==value.revision)};
        } else state.status=['unavailable','unsupported','denied','offline','invalid'].includes(packet.status)?packet.status:'invalid';
      } catch (_) {state.status='invalid';}
      emit();
    }
    bridge.promotionReady.connect(receive);
    return {
      snapshot:()=>copy(state),
      subscribe(fn){listeners.add(fn);fn(copy(state));return ()=>listeners.delete(fn);},
      select(cardId){
        if (disposed || state.cardId===cardId) return;
        state={cardId,opened:false,status:'idle',value:null,updatedAt:null,changed:false};watch();emit();
      },
      setVisible(value){
        if (disposed || visible===value) return;
        visible=value;
        if (visible && state.opened) state.status='loading';
        watch();emit();
      },
      open(){if (disposed || !visible || !state.cardId || state.opened) return;state.opened=true;state.status='loading';watch();emit();},
      close(){if (disposed) return;state.opened=false;watch();emit();},
      destroy(){disposed=true;listeners.clear();bridge.promotionReady.disconnect(receive);bridge.watchPromotion('');},
    };
  }
  const valueText=value=>value==null?uiText("device_operations.no_record","No record"):typeof value==='boolean'?(value?uiText("analysis.task.yes","Yes"):uiText("analysis.improvement.no","No")):object(value)||Array.isArray(value)?JSON.stringify(value,null,2):String(value);
  function facts(rows) {
    return '<dl class="operation-facts promotion-facts">'+rows.map(([name,value])=>'<dt>'+esc(name)+'</dt><dd>'+esc(valueText(value))+'</dd>').join('')+'</dl>';
  }
  const names={get id(){return uiText("p2.analysis.promotion.a8f1ff00d524","Profile ID");},get name(){return uiText("p2.analysis.promotion.253d1510caf5","Name");},get version(){return uiText("analysis.plan.version","Version");},get device(){return uiText("p2.analysis.promotion.e13f0cd95a18","Device");},get domain(){return uiText("route.domains.title","Domains");},get targets(){return uiText("analysis.result.object","Object");},get environment(){return uiText("p2.analysis.promotion.5d36e09c3271","Environment");},get conditions(){return uiText("p2.analysis.promotion.99028c99b250","Measurement conditions");},
    get candidate_id(){return uiText("device_operations.candidate_id","Candidate ID");},get derived(){return uiText("p2.analysis.promotion.2173b09acf47","Derived artifact");},get head_sha256(){return uiText("p2.analysis.promotion.db8a34e0aa49","Head hash");},get test_sources(){return uiText("p2.analysis.promotion.8271550a4551","Evaluation data sources");},get scorer_version(){return uiText("p2.analysis.promotion.929683cbe631","Scorer version");},
    get thresholds(){return uiText("analysis.attribute.threshold","Decision threshold");},get reproduces_original(){return uiText("p2.analysis.promotion.99a97fca0b4c","Original report reproduction");},get decision_match(){return uiText("p2.analysis.promotion.7de12cf2a269","Decision agreement");},get report_reproduce(){return uiText("p2.analysis.promotion.3d118758a3fd","Report reproduction");},get fps_drop_pct(){return uiText("p2.analysis.promotion.137b47ae9285","FPS decrease (%)");},get ram_drift_mb(){return uiText("p2.analysis.promotion.d7521bbd2ac4","Memory change (MB)");}};
  const stages={get candidate(){return uiText("p2.analysis.promotion.7baf75f51c9d","Candidate");},get canary(){return uiText("p2.analysis.promotion.b00099122301","Canary stage");},get promoted(){return uiText("p2.analysis.promotion.ce2265ec79b4","Production stage");},get demoted(){return uiText("p2.analysis.promotion.cda9798a1c93","Demoted stage");}};
  const label=(map,key)=>Object.hasOwn(map,key)?map[key]:key;
  const list=values=>'<ul>'+values.map(v=>'<li>'+esc(valueText(v))+'</li>').join('')+'</ul>';
  function section(title,field,body) {
    const empty={absent:uiText("p2.analysis.promotion.4c64374d9dbb","This server does not provide this field."),none:uiText("p2.analysis.promotion.f1661934adf9","No record."),invalid:uiText("p2.analysis.promotion.2f4ca9d30d8b","Could not verify the response format.")};
    return '<section class="promotion-section"><h3>'+title+'</h3>'+(field.status==='ready'?body(field.value):'<p class="field-help">'+empty[field.status]+'</p>')+'</section>';
  }
  function render(state,connected) {
    if (!state.cardId) return '';
    if (!state.opened) return ("<"+"button class="+"\""+"button secondary-button"+"\""+" data-action="+"\""+"promotion-open"+"\""+">"+esc(uiText("p2.analysis.promotion.85fbea23a7e4","Open promotion review"))+"<"+"/button"+">");
    const fresh=connected && state.status==='ready';
    const messages={loading:uiText("p2.analysis.promotion.803250c674ee","Loading promotion review."),unavailable:uiText("p2.analysis.promotion.e2e4c8f19e19","Could not find this card's review. The card may have been deleted or the server may not support this query."),
      unsupported:uiText("p2.analysis.promotion.85b36f6da120","This server does not support promotion-review queries."),denied:uiText("p2.analysis.promotion.ef522d085d89","Promotion review is inaccessible."),offline:uiText("p2.analysis.promotion.d68917e03a0b","Could not load promotion review."),invalid:uiText("p2.analysis.promotion.3116d0ffcd66","Could not verify the promotion-review response.")};
    let html='<section class="promotion-review" data-key="promotion-'+esc(state.cardId)+("\""+" aria-label="+"\""+esc(uiText("p2.analysis.promotion.94bdae8bf901","Model promotion review"))+"\""+">"+"<"+"div class="+"\""+"section-heading"+"\""+">"+"<"+"h2"+">"+esc(uiText("p2.analysis.promotion.edfa42300afa","Promotion review"))+"<"+"/h2"+">"+"<"+"button class="+"\""+"button secondary-button"+"\""+" data-action="+"\""+"promotion-close"+"\""+">"+esc(uiText("shell.close","Close"))+"<"+"/button"+">"+"<"+"/div"+">")
      +("<"+"p"+">"+esc(uiText("p2.analysis.promotion.903055865ee1","Review declared scope and evaluation records. Card stage and actual device deployment are checked separately."))+"<"+"/p"+">")
      +'<div class="operation-receipt" role="status">'+(!connected?("<"+"p"+">"+esc(uiText("local_models.check_the_server_connection","Check the server connection."))+"<"+"/p"+">"):'')
      +(state.status!=='ready'?'<p>'+messages[state.status]+'</p>':'')
      +(state.updatedAt?'<small>'+(fresh?uiText("device_models.receipt_at","Retrieved: "):uiText("device_models.receipt_last","Last valid receipt: "))+esc(new Date(state.updatedAt).toLocaleString(dateLocale(),{hour12:false}))+(fresh?'':uiText("device_configuration.the_records_below_may_be_out_of_date"," · The records below may be out of date."))+'</small>':'')+'</div>';
    const v=state.value;
    if (!v) return html+'</section>';
    html+=(state.changed?("<"+"p class="+"\""+"operation-warning"+"\""+">"+esc(uiText("p2.analysis.promotion.25bd4225c43d","The card changed during review. Check the refreshed records."))+"<"+"/p"+">"):'')
      +facts([[uiText("device_configuration.changes.card","Model card"),v.cardId],[uiText("p2.analysis.promotion.bb74987b5434","Card stage"),(fresh?'':uiText("device_tasks.last_received","Last received: "))+label(stages,v.stage)],[uiText("p2.analysis.promotion.d544a3ada766","Promotion author"),v.by||null],[uiText("p2.analysis.promotion.7434d9b751a7","Promotion recorded at"),v.at||null]])
      +section(uiText("p2.analysis.promotion.61b3808cc658","Declared support scope"),v.profile,profile=>("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.promotion.43be1471fb90","This scope was declared by the registrant. It does not indicate completed measurements."))+"<"+"/p"+">")+(Object.keys(profile).length?facts(Object.entries(profile).map(([k,val])=>[label(names,k),val])):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.d41a6ab1e2ef","The declaration is empty."))+"<"+"/p"+">")))
      +section(uiText("p2.analysis.promotion.9f9d2b84c8f6","Candidate source"),v.candidate,c=>facts(['candidate_id','derived','head_sha256','test_sources','scorer_version'].map(k=>[names[k],c[k]])))
      +section(uiText("p2.analysis.promotion.e55a240326c8","Offline evaluation"),v.g1,g=>{
        const verdicts={pass:uiText("p2.analysis.promotion.a2332f092234","Recorded pass"),fail:uiText("p2.analysis.promotion.b6e0316541df","Recorded failure"),insufficient:uiText("p2.analysis.promotion.fb431473336b","Decision pending: insufficient data")};
        return facts([[uiText("p2.analysis.promotion.fb77d92a3c6b","Decision"),label(verdicts,g.state)]])
          +("<"+"h4"+">"+esc(uiText("p2.analysis.promotion.5d0270b290c6","Decision reasons"))+"<"+"/h4"+">")+(Array.isArray(g.reasons)?g.reasons.length?list(g.reasons):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.8366202ebeba","No reasons recorded."))+"<"+"/p"+">"):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.e07fd07d5fe8","No reason list provided."))+"<"+"/p"+">"))
          +("<"+"h4"+">"+esc(uiText("p2.analysis.promotion.f3db2255b0ca","Disclosed evaluation limitations"))+"<"+"/h4"+">")+(Array.isArray(g.disclosures)?g.disclosures.length?list(g.disclosures):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.00ae9ccd2ba6","No limitations recorded."))+"<"+"/p"+">"):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.82c00d6e41f3","No limitations list provided."))+"<"+"/p"+">"))
          +facts(['thresholds','reproduces_original'].map(k=>[names[k],g[k]]));
      })
      +section(uiText("p2.analysis.promotion.cf51bca7e80b","Condition-specific evidence"),v.g2,g=>{
        let result=facts(['decision_match','report_reproduce','fps_drop_pct','ram_drift_mb'].map(k=>[names[k],g[k]]));
        result+=("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.promotion.ff6cd9df4886","This evidence is recorded on the server. File existence, hash matches and coverage of the declared profile have not been verified."))+"<"+"/p"+">");
        if (g.conditions===null) return result+("<"+"p"+">"+esc(uiText("p2.analysis.promotion.02790323f61e","No conditions list provided."))+"<"+"/p"+">");
        if (!g.conditions.length) return result+("<"+"p"+">"+esc(uiText("p2.analysis.promotion.efb4371d1e51","No measurement conditions recorded."))+"<"+"/p"+">");
        return result+'<ol class="promotion-conditions">'+g.conditions.map(c=>{
          if (c.status!=='ready') return ("<"+"li"+">"+esc(uiText("p2.analysis.promotion.9c4ecbad1e03","Could not verify this condition's format."))+"<"+"/li"+">");
          const ev=c.evidence;
          return '<li><h4>'+esc(c.name||uiText("p2.analysis.promotion.52bcb55d1764","Condition name not provided"))+'</h4>'
            +facts([[uiText("p2.analysis.promotion.5e96164d2424","Illumination"),c.illumination||null],[uiText("p2.analysis.promotion.fcb55caa9bb1","Server assessment of evidence records"),c.inconsistent?uiText("p2.analysis.promotion.171b7f0205a6","Inconsistent response: review required"):c.evidenceOk?uiText("p2.analysis.promotion.69268d016fb5","Evidence record accepted"):uiText("p2.analysis.promotion.a387e7c56bea","Evidence record not accepted")]])
            +(c.mismatch?("<"+"p class="+"\""+"operation-warning"+"\""+">"+esc(uiText("p2.analysis.promotion.8e96260da69f","Evidence from a different candidate is linked."))+"<"+"/p"+">"):'')
            +(ev?facts([[uiText("analysis.quality.basis","Evidence type"),ev.kind],[uiText("p2.analysis.promotion.1bd0a531ece3","Report ID"),ev.id],[uiText("p2.analysis.promotion.a6d0f60eb532","Evidence hash"),ev.sha],[uiText("p2.analysis.promotion.e613de0e875c","Evidence candidate ID"),ev.candidate_id],[uiText("p2.analysis.promotion.b06f04d1d261","Collection session"),ev.session],[uiText("p2.analysis.promotion.6e5562c17c00","Measurement recorded at"),ev.at]]):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.a303cc6aca93","No measured evidence is linked."))+"<"+"/p"+">"))+'</li>';
        }).join('')+'</ol>';
      })
      +section(uiText("p2.analysis.promotion.0d84d13248ce","Measurement-condition guidance"),v.gaps,g=>g.length?list(g):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.78f67c3ac02a","The server reported no missing measurement conditions. This does not mean full promotion approval or actual deployment is complete."))+"<"+"/p"+">"))
      +section(uiText("model_controls.deploy.c057","Limits recorded on the card"),v.limits,g=>g.length?list(g):("<"+"p"+">"+esc(uiText("device_models.known_limits_empty","No limits are recorded. This does not imply support in all conditions."))+"<"+"/p"+">"))
      +section(uiText("p2.analysis.promotion.1b459fc0977f","Limitations accepted at promotion"),v.accepted,g=>g.length?list(g):("<"+"p"+">"+esc(uiText("p2.analysis.promotion.c8d7ca751583","No accepted limitations recorded."))+"<"+"/p"+">"))
      +(v.note?'<p>'+esc(v.note)+'</p>':'')
      +("<"+"p class="+"\""+"field-help"+"\""+">"+esc(uiText("p2.analysis.promotion.dec7ff5c36cc","Review support scope and evidence in promotion preparation."))+"<"+"/p"+">");
    return html+'</section>';
  }
  const api={normalize,createStore,render};
  if (typeof module!=='undefined' && module.exports) module.exports=api;
  root.EfantasPromotion=api;
})(globalThis);
