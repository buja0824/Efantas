/* Editable draft only. Native code validates roles and owns all server writes. */
(function(root){
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('graph_editor.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const copy=v=>JSON.parse(JSON.stringify(v));
  const signature=rows=>JSON.stringify((rows||[]).map(n=>({name:n.name,card:n.card,enabled:n.enabled})).sort((a,b)=>a.name.localeCompare(b.name)));
  const position=(v,fallback)=>v&&Number.isFinite(v.x)&&Number.isFinite(v.y)?{x:Math.max(0,Math.min(2400,v.x)),y:Math.max(0,Math.min(1600,v.y))}:fallback;
  function layout(nodes){
    const points={'$input':{x:20,y:40},'$event':{x:1220,y:40},'$report':{x:1520,y:270}};
    const counts={detect:0,attribute:0,llm:0,custom:0};
    for(const n of nodes){const kind=n.kind in counts?n.kind:'custom',i=counts[kind]++;points[n.name]={x:kind==='detect'?320:kind==='llm'?1520:kind==='attribute'?620:920,y:40+i*240};}
    return points;
  }
  function edges(nodes){
    const cv=nodes.filter(n=>n.kind!=='llm'&&n.enabled),detect=cv.filter(n=>n.kind==='detect'),rest=cv.filter(n=>n.kind!=='detect'),out=[];
    for(const n of detect)out.push(['$input',n.name]);
    for(const n of detect)out.push([n.name,rest[0]?.name||'$event']);
    rest.forEach((n,i)=>out.push([n.name,rest[i+1]?.name||'$event']));
    for(const n of nodes.filter(n=>n.kind==='llm'&&n.enabled))out.push(['$event',n.name]);
    out.push(['$event','$report']);return out;
  }
  function create(platform,origin,redraw,submit){
    const key='model-canvas-v1:'+origin,stored=platform.preferences.get(key,{}),savedDraft=Array.isArray(stored.draft)?stored.draft:null;
    let identity='',plan=null,rows=[],recommended=[],nodes=[],selected='',positions=stored.positions||{},zoom=[.5,.75,1,1.25].includes(stored.zoom)?stored.zoom:1;
    let history=[],future=[],pending=false,error='',appErrorKey='',phase='idle',drag=null,advanced=false,modelOpen=false,addOpen=false,loading=false;
    const save=()=>platform.preferences.set(key,{positions,zoom,draft:rows,identity});
    const localStatus=()=>appErrorKey?tr(appErrorKey,appErrorKey==='preset_saved'?"The preset is saved for reuse with this connection.":"No saved preset was found."):error;
    const dirty=()=>!!plan&&(signature(rows)!==signature(plan.composition)||!!error||!!appErrorKey||pending);
    const editable=()=>phase==='review'&&!pending&&!loading;
    const trace=(phase,count=0)=>console.info('[model-picker] '+JSON.stringify({phase,count}));
    const nodeRows=()=>rows.map(r=>({...((plan?.graph.nodes||[]).find(n=>n.name===r.name)||(()=>{const p=plan?.graph.palette.find(p=>p.name===r.name);return {label:p?.label||r.name,slot:p?.slot,kind:p?.slot==='edge_llm'?'llm':['detector','detector2'].includes(p?.slot)?'detect':'attribute',editable:!!p,required:false,toggleable:p?.slot!=='edge_llm',parameters:{},when:['verifier','owl_verifier'].includes(p?.slot)?'matched':'always'};})()),...r}));
    function update(next){history.push(copy(rows));if(history.length>30)history.shift();future=[];rows=copy(next);error='';appErrorKey='';save();redraw();}
    function receive(state){
      phase=state.phase;loading=!!state.loading;
      if(!state.plan?.graph)return;
      const next=state.plan,id=next.request+'|'+next.revision+'|'+(next.preview?.preview_token||'');
      if(id!==identity){modelOpen=false;addOpen=false;identity=id;rows=copy(next.composition);recommended=copy(rows);history=[];future=[];error='';appErrorKey='';selected=rows[0]?.name||'';
        // A saved draft is offered explicitly; never apply it or run it on launch.
      }
      plan=next;
      if(pending&&!state.loading&&!state.graph_validation?.pending){pending=false;error=state.graph_error||'';appErrorKey='';if(!error)rows=copy(next.composition);}
      nodes=nodeRows();save();
    }
    function render(state,mode){
      if(!state.plan?.graph)return '';
      if(plan!==state.plan)receive(state);
      phase=state.phase;loading=!!state.loading;advanced=['developer','researcher'].includes(mode);nodes=nodeRows();
      const auto=layout(nodes);for(const [n,p] of Object.entries(auto))positions[n]=position(positions[n],p);
      const selectedNode=nodes.find(n=>n.name===selected),p=plan.graph.palette.find(p=>p.name===selected);
      const modelChoices=[...new Set([selectedNode?.card,...(p?.cards||[])])].filter(c=>typeof c==='string'&&c);
      const canPick=editable()&&selectedNode?.editable&&modelChoices.length>0;
      const visuals=[{name:'$input',label:tr("input","Video input"),card:plan.source,kind:'input'},...nodes,{name:'$event',label:tr("event","CV event"),card:tr("event_result","Detection and assessment results"),kind:'event'},{name:'$report',label:tr("report","Higher-level LLM report"),card:plan.llm?.report||tr("default_profile","Server default profile"),kind:'llm'}];
      const width=Math.max(1800,...visuals.map(n=>(positions[n.name]?.x||0)+280)),height=Math.max(460,...visuals.map(n=>(positions[n.name]?.y||0)+250));
      const paths=edges(nodes).map(([a,b])=>{const s=positions[a],t=positions[b];if(!s||!t)return '';return '<path d="M'+(s.x+250)+' '+(s.y+90)+' C'+(s.x+285)+' '+(s.y+90)+','+(t.x-40)+' '+(t.y+90)+','+t.x+' '+(t.y+90)+'"/>';}).join('');
      const button=(a,t,disabled=false)=>'<button type="button" class="button secondary-button" data-composer="'+a+'"'+(disabled?' disabled':'')+'>'+t+'</button>';
      return ("<section class=\"panel graph-composer\" tabindex=\"-1\" data-key=\"graph-composer\"><div class=\"section-heading\"><h2 data-help-label>" + esc(tr("title","Model configuration draft")) + "</h2><span class=\"badge\">")+esc(tr("block_count","CV models: {cv} · sLLM models: {sllm}",{cv:nodes.filter(n=>n.kind!=='llm').length,sllm:nodes.filter(n=>n.kind==='llm').length}))+"</span></div><p>"+esc(plan.graph.note)+'</p>'
        +'<div class="gc-toolbar">'+button('recommended',tr("recommended","Recommended configuration"),!editable())+button('current',tr("current","Current device configuration"),!editable())+button('light',tr("required_only","Required stages only"),!editable())+button('verify',tr("add_verification","Add verification stage"),!editable()||!plan.graph.palette.some(p=>['verifier','owl_verifier'].includes(p.slot)&&p.cards.length))
        +button('recover',tr("recover","Restore previous draft"),!editable()||!savedDraft)+button('undo',tr("undo","Undo"),!editable()||!history.length)+button('redo',tr("redo","Redo"),!editable()||!future.length)+button('save',tr("save_preset","Save my preset"))+button('load',tr("load_preset","Load my preset"),!editable())+'</div>'
        +'<div class="gc-toolbar">'+button('add-picker',tr("add_block","Add block"),!editable())+button('arrange',tr("arrange","Arrange automatically"))+("<div class=\"gc-zoom\" role=\"group\" aria-label=\"" + esc(tr("zoom","Canvas zoom")) + "\">")+[.5,.75,1,1.25].map(z=>'<button type="button" class="button secondary-button" data-composer="zoom" data-value="'+z+'" aria-pressed="'+(zoom===z)+'">'+z*100+'%</button>').join('')+("</div><span>" + esc(tr("move_hint","Drag a block title, or select it and use the arrow keys.")) + "</span></div>")
        +(addOpen?("<div class=\"gc-choice-list\" role=\"group\" aria-label=\"" + esc(tr("add_choices","Blocks to add")) + "\">")+plan.graph.palette.filter(p=>!rows.some(n=>n.name===p.name)).map(p=>'<button type="button" data-composer="add-block" data-composer-add="'+esc(p.name)+'"'+(!editable()||!p.cards.length?' disabled':'')+'>'+esc(p.label)+(p.cards.length?'':tr("no_registered_model"," · No registered models"))+'</button>').join('')+("<p>" + esc(tr("unsupported_role","Roles not listed here are not supported by the current server.")) + "</p></div>"):'')
        +("<div class=\"gc-scroll\" tabindex=\"0\" aria-label=\"" + esc(tr("canvas","Model block canvas")) + "\"><div class=\"gc-extent\" data-gc-width=\"")+width+'" data-gc-height="'+height+'"><div class="gc-plane"><svg class="gc-wires" width="'+width+'" height="'+height+'" aria-hidden="true"><defs><marker id="gc-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8"/></marker></defs><g>'+paths+'</g></svg>'
        +visuals.map(n=>{const q=positions[n.name];return '<button type="button" data-gc-node="'+esc(n.name)+'" data-key="gc-'+esc(n.name)+'" class="gc-node gc-'+esc(n.kind)+(n.enabled===false?' is-disabled':'')+'" aria-pressed="'+(selected===n.name)+'"><span class="gc-kind">'+esc(({detect:tr("kind_detect","CV · Detection"),attribute:tr("kind_attribute","CV · Attributes/verification"),llm:n.name==='$report'?tr("kind_report","LLM · Reporting"):tr("kind_llm","sLLM · Device alerts"),input:tr("kind_input","Input"),event:tr("kind_result","Result")})[n.kind]||tr("kind_custom","Extension stage"))+'</span><strong>'+esc(n.label)+'</strong><span class="gc-model" title="'+esc(n.card||'')+'">'+esc(n.name==='$input'?tr("selected_video","Selected video"):(n.card||tr("no_model_information","Model information not reported")).split('/').pop())+'</span><small>'+esc(n.when==='matched'?tr("matched","Verify matched targets"):n.when==='not_matched'?tr("not_matched","Verify unmatched targets"):n.required?tr("required","Required stage · model replaceable"):n.name.startsWith('$')?tr("connection_role","Connection role"):n.enabled===false?tr("disabled","Disabled"):tr("enabled","Enabled"))+'</small>'+(!n.name.startsWith('$')?(root.EfantasModelDiscovery?.mark(n.card)||''):'')+'</button>';}).join('')+'</div></div></div>'
        +'<div class="gc-inspector" data-key="gc-inspector"><h3>'+esc(selectedNode?.label||tr("select_block","Select a block"))+'</h3>'+(selectedNode?'<p class="gc-model-full">'+esc(selectedNode.card||tr("no_model_information","Model information not reported"))+'</p>'+(root.EfantasModelDiscovery?.mark(selectedNode.card)||'')+'<div class="gc-model-picker"><button type="button" class="button secondary-button" data-composer="model-picker" aria-expanded="'+modelOpen+'"'+(!canPick?' disabled':'')+(">" + esc(tr("select_model_count","Choose model ({count})",{count:modelChoices.length})))+"</button><p role=\"status\">"+(pending||loading?tr("picker_loading","Checking the block configuration. Please wait."):!modelChoices.length?tr("picker_empty","No models are available. Register a model first."):modelChoices.length===1?tr("picker_one","Only the current model is registered. Add other models from Model discovery."):tr("picker_note","Choosing a model does not run it. Check the configuration before applying it."))+'</p>'
        +(modelOpen?("<div class=\"gc-choice-list\" role=\"group\" aria-label=\"" + esc(tr("model_choices","Models for this block")) + "\">")+modelChoices.map(c=>'<button type="button" data-composer="pick-model" data-composer-model="'+esc(c)+'" data-slot="'+esc(selected)+'" aria-pressed="'+(selectedNode.card===c)+'"'+(!canPick?' disabled':'')+'><strong>'+esc(c.split('/').pop())+'</strong><span>'+esc(c)+'</span>'+(root.EfantasModelDiscovery?.mark(c)||'')+(selectedNode.card===c?("<small>" + esc(tr("selected","Currently selected")) + "</small>"):'')+'</button>').join('')+'</div>':'')+'</div>'
        +'<label><input type="checkbox" data-composer-enabled'+(selectedNode.enabled?' checked':'')+(!editable()||selectedNode.required||!selectedNode.editable||selectedNode.toggleable===false?' disabled':'')+(">" + esc(tr("use_stage"," Use this stage")) + "</label>")+button('remove',tr("remove","Remove block"),!editable()||selectedNode.required||!selectedNode.editable)
        +(advanced?'<details><summary>'+ (mode==='researcher'?tr("research_parameters","Experiment conditions and parameters"):tr("developer_parameters","Connection roles and parameters"))+("</summary><p>" + esc(tr("parameter_note","These settings are registered with the model. Input size and preprocessing must match the model conversion, so they cannot be edited here.")) + "</p><dl>")+Object.entries(selectedNode.parameters||{}).map(([k,v])=>'<dt data-help-label>'+esc(({input_hw:tr("parameter_input","Input size"),image_size:tr("parameter_input","Input size"),conf_thresh:tr("parameter_threshold","Detection threshold"),combine:tr("parameter_combine","Assessment combination"),target_types:tr("parameter_targets","Targets"),preprocess:tr("parameter_preprocess","Preprocessing"),port:tr("parameter_port","Port"),n_gpu_layers:tr("parameter_gpu_layers","GPU-loaded layer count"),ctx_size:tr("parameter_context","Context length"),n_parallel:tr("parameter_parallel","Concurrent requests"),n_threads:tr("parameter_threads","CPU threads")})[k]||k)+'</dt><dd>'+esc(typeof v==='object'?JSON.stringify(v):v)+'</dd>').join('')+("</dl><p>" + esc(tr("role_prefix","Role: ")))+esc(selectedNode.slot||selectedNode.kind)+tr("condition_prefix"," · Condition: ")+esc(selectedNode.when)+("</p><a href=\"#chain\">" + esc(tr("open_parameters","View execution parameters and inputs/outputs →")) + "</a></details>"):''):("<p>" + esc(tr("connection_note","CV models analyze video. The sLLM uses those results to create alerts, and the higher-level LLM produces a report. The lines show these relationships.")) + "</p>"))+'</div>'
        +(phase==='review'?("<p class=\"gc-optional-note\"><span class=\"guide-kind\" data-kind=\"optional\">" + esc(tr("optional","Optional")) + "</span>" + esc(tr("optional_note"," Change models and detailed settings only when needed. Check the modified configuration using the button below.")) + "</p><div class=\"gc-toolbar\">")+button('validate',pending?tr("checking","Checking draft…"):tr("validate","Check block configuration"),pending)+'<span role="status">'+esc(localStatus()||(dirty()?tr("check_required","Check the modified block configuration first. You can start execution below after the check is complete."):tr("checked","The block configuration has been checked. Starting the search below applies it to the device.")))+'</span></div>':("<p>" + esc(tr("reviewed_note","This is the checked model configuration. View loaded models and recent execution status in the live layers below.")) + "</p>"))+'</section>';
    }
    const main=typeof document==='undefined'?null:document.querySelector('#main');
    function click(e){
      const n=e.target.closest('[data-gc-node]');if(n){if(selected!==n.dataset.gcNode)modelOpen=false;selected=n.dataset.gcNode;redraw();return;}
      const a=e.target.closest('[data-composer]')?.dataset.composer;if(!a)return;
      if(a==='zoom'){const value=Number(e.target.closest('[data-composer]').dataset.value);if([.5,.75,1,1.25].includes(value)){zoom=value;save();redraw();}return;}
      if(a==='arrange'){positions=layout(nodeRows());save();redraw();return;}
      if(a==='save'){platform.preferences.set(key+':preset',rows);error='';appErrorKey='preset_saved';redraw();return;}
      if(!editable())return;
      if(a==='model-picker'){const n=nodeRows().find(n=>n.name===selected);if(!n?.editable)return;modelOpen=!modelOpen;trace(modelOpen?'open':'close',(plan.graph.palette.find(p=>p.name===selected)?.cards||[]).length);redraw();return;}
      if(a==='add-picker'){addOpen=!addOpen;redraw();return;}
      if(a==='pick-model'){
        const button=e.target.closest('[data-composer]'),n=nodeRows().find(n=>n.name===selected),card=button.dataset.composerModel;
        if(button.dataset.slot!==selected||!n?.editable||!(plan.graph.palette.find(p=>p.name===selected)?.cards||[]).includes(card)&&card!==n.card)return;
        modelOpen=false;trace('choose');if(card!==n.card)update(rows.map(r=>r.name===selected?{...r,card}:r));else redraw();return;
      }
      if(a==='add-block'){const p=plan.graph.palette.find(p=>p.name===e.target.closest('[data-composer]').dataset.composerAdd);if(p?.cards.length&&!rows.some(r=>r.name===p.name)){addOpen=false;update([...rows,{name:p.name,card:p.cards[0],enabled:true}]);}return;}
      if(a==='validate'){pending=true;error='';appErrorKey='';redraw();submit(JSON.stringify(rows));return;}
      if(a==='load'){const v=platform.preferences.get(key+':preset',null);if(Array.isArray(v)&&v.length<=64&&v.every(n=>n&&typeof n.name==='string'&&typeof n.card==='string'&&typeof n.enabled==='boolean'))update(v);else{error='';appErrorKey='preset_missing';redraw();}}
      if(a==='recover'&&savedDraft)update(savedDraft);
      if(a==='recommended')update(recommended);
      if(a==='current')update(plan.graph.current||recommended);
      if(a==='light')update(rows.filter(r=>plan.graph.nodes.find(n=>n.name===r.name)?.required||!plan.graph.palette.some(p=>p.name===r.name)));
      if(a==='verify'){const p=plan.graph.palette.find(p=>['verifier','owl_verifier'].includes(p.slot)&&p.cards.length&&!rows.some(n=>n.name===p.name));if(p)update([...rows,{name:p.name,card:p.cards[0],enabled:true}]);}
      if(a==='remove'){const n=nodeRows().find(n=>n.name===selected);if(n?.editable&&!n.required)update(rows.filter(r=>r.name!==selected));}
      if(a==='undo'&&history.length){future.push(copy(rows));rows=history.pop();error='';appErrorKey='';save();redraw();}
      if(a==='redo'&&future.length){history.push(copy(rows));rows=future.pop();error='';appErrorKey='';save();redraw();}
    }
    function change(e){
      if(!editable())return;
      if(e.target.matches('[data-composer-enabled]'))update(rows.map(n=>n.name===selected?{...n,enabled:e.target.checked}:n));
    }
    function down(e){const n=e.target.closest('[data-gc-node]');if(!n||e.button!==0)return;if(selected!==n.dataset.gcNode)modelOpen=false;selected=n.dataset.gcNode;drag={id:selected,x:e.clientX,y:e.clientY,start:copy(positions[selected]),node:n};n.setPointerCapture(e.pointerId);}
    function move(e){if(!drag)return;positions[drag.id]=position({x:drag.start.x+(e.clientX-drag.x)/zoom,y:drag.start.y+(e.clientY-drag.y)/zoom},drag.start);const p=positions[drag.id];drag.node.style.left=p.x+'px';drag.node.style.top=p.y+'px';}
    function up(){if(!drag)return;drag=null;save();redraw();}
    function keydown(e){if(e.key==='Escape'&&(modelOpen||addOpen)){e.preventDefault();modelOpen=false;addOpen=false;trace('close');redraw();main?.querySelector('[data-composer=model-picker]')?.focus();return;}const n=e.target.closest('[data-gc-node]'),offset={ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowUp:[0,-20],ArrowDown:[0,20]}[e.key];if(!n||!offset)return;e.preventDefault();selected=n.dataset.gcNode;const p=positions[selected];positions[selected]=position({x:p.x+offset[0],y:p.y+offset[1]},p);save();redraw();}
    const events={click,change,pointerdown:down,pointermove:move,pointerup:up,pointercancel:up,keydown};for(const [n,f] of Object.entries(events))main?.addEventListener(n,f);
    return {render,receive,dirty,afterRender(){if(drag)return;const extent=main?.querySelector('.gc-extent');if(!extent)return;const w=Number(extent.dataset.gcWidth),h=Number(extent.dataset.gcHeight);extent.style.width=w*zoom+'px';extent.style.height=h*zoom+'px';const plane=extent.querySelector('.gc-plane');plane.style.width=w+'px';plane.style.height=h+'px';plane.style.transform='scale('+zoom+')';for(const node of plane.querySelectorAll('[data-gc-node]')){const p=positions[node.dataset.gcNode];if(p){node.style.left=p.x+'px';node.style.top=p.y+'px';}}},dragging:()=>!!drag,snapshot:()=>({rows:copy(rows),positions:copy(positions),dirty:dirty(),pending,error:localStatus()}),destroy(){for(const [n,f] of Object.entries(events))main?.removeEventListener(n,f);}};
  }
  const api={create,layout,edges,signature,position};root.EfantasGraphComposer=api;if(typeof module!=='undefined')module.exports=api;
})(globalThis);
