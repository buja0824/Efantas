/* Shared rendering of a server-calculated plan and a saved receipt. */
(function(root) {
  'use strict';
  const tr=(key,fallback)=>root.EfantasLocale?.t?.('device_configuration.changes.'+key,{},fallback)??fallback;
  const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const esc = v => String(v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function normalize(raw) {
    if (!object(raw) || !object(raw.layer) || !Object.hasOwn(raw, 'chain')) throw Error('Invalid changes');
    const pair = v => object(v) && Object.hasOwn(v, 'before') && Object.hasOwn(v, 'after');
    if (Object.values(raw.layer).some(v => !pair(v))) throw Error('Invalid layer changes');
    if (raw.chain !== null && (!pair(raw.chain) || [raw.chain.before, raw.chain.after].some(v =>
      !Array.isArray(v) || v.some(name => typeof name !== 'string' || !name) || new Set(v).size !== v.length))) throw Error('Invalid chain changes');
    return JSON.parse(JSON.stringify({layer:raw.layer, chain:raw.chain}));
  }
  function preview(candidate, revision) {
    if (!Object.hasOwn(candidate, 'changes')) return {status:'absent'};
    if (candidate.changes === null) return {status:'unavailable', error:typeof candidate.changes_error === 'string' ? candidate.changes_error : ''};
    try {
      if (candidate.changes_error || !candidate.candidate_token || !revision || candidate.expected_revision !== revision) throw Error('Unpinned changes');
      return {status:'ready', revision, changes:normalize(candidate.changes)};
    } catch (_) { return {status:'invalid'}; }
  }
  function render(raw, saved=false) {
    let changes;
    try { changes=normalize(raw); } catch (_) { return '<p>'+esc(tr('invalid',"The change record format could not be verified."))+'</p>'; }
    const labels={enabled:tr('enabled',"Enabled setting"),when:tr('when',"Execution condition"),combine:tr('combine',"Combination setting"),engine:tr('engine',"Engine"),card_id:tr('card',"Model card"),hf_id:tr('model',"Model"),base:tr('base',"Base stage")};
    const rows=Object.entries(changes.layer).map(([key,v])=>[labels[key] || key,v.before,v.after]);
    if (changes.chain) rows.push([tr('chain',"Chain order"),changes.chain.before,changes.chain.after]);
    const value=v=>esc(JSON.stringify(v));
    return '<section class="config-changes"><h4>'+esc(saved?tr('saved_title',"Server-recorded changes"):tr('preview_title',"Expected changes before saving"))+'</h4>'
      +(rows.length?'<div class="config-changes-scroll"><table><thead><tr><th>'+esc(tr('field',"Field"))+'</th><th>'+esc(saved?tr('before_save',"Before saving"):tr('current',"Current"))+'</th><th>'+esc(saved?tr('saved',"Saved result"):tr('reverted',"After reverting"))+'</th></tr></thead><tbody>'
        +rows.map(([k,b,a])=>'<tr><th scope="row">'+esc(k)+'</th><td>'+value(b)+'</td><td>'+value(a)+'</td></tr>').join('')+'</tbody></table></div>':'<p>'+esc(tr('empty',"No layer settings or chain order changes."))+'</p>')
      +'<p class="field-help">'+esc(saved?tr('saved_note',"This records saved changes. It does not establish the current running state."):tr('preview_note',"This calculation uses the retrieved configuration and candidate. Engine availability and actual execution application require separate checks."))+'</p></section>';
  }
  const api={normalize,preview,render};
  root.EfantasConfigChanges=api;
  if(typeof module!=='undefined' && module.exports)module.exports=api;
})(globalThis);
