/* Common task extensions: every write requires a user action and native transport. */
(function (root) {
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const copy=value=>String(value??'').replace(/\s*[—–]\s*/g,': ');
  const arr=value=>Array.isArray(value)?value:[];
  const t=(key,ko,values={})=>root.EfantasLocale?.t?.(key,values,ko)??ko.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const commercialUse=value=>({allowed:t('te.use.allowed',"Commercial use allowed"),conditional:t('te.use.conditional',"Check usage conditions"),noncommercial:t('te.use.noncommercial',"Noncommercial use only"),unknown:t('te.use.unknown',"Commercial use unconfirmed")}[value]||t('te.use.unknown',"Commercial use unconfirmed"));
  let bridge=null,controller=null,connected=false,state={sources:[],candidates:[],detectors:[],identity:null,busy:false,can_write:false};
  const draft={concept:'',source:'hf',consents:new Set(),maps:new Map(),region:['','','',''],files:new Map(),labels:new Map(),noticeConsents:new Set(),serverPath:'',serverConcept:'',serverConsent:false};
  const bound=new WeakSet();
  const openSections=new Set();
  const closedSections=new Set();
  const serverFileChoices=new Map();
  let focus=null,referenceScope=null,renderedView="all",presentationMessage=null;
  const button=(action,text,disabled=false,value='')=>'<button type="button" data-extension-action="'+esc(action)+'" data-value="'+esc(value)+'"'+(disabled?' disabled':'')+'>'+esc(text)+'</button>';
  function publicPhoto(){return controller?.extensionSnapshot?.()?.state||controller?.snapshot?.()?.state||{};}
  function invoke(method,value){if(!bridge||typeof bridge[method]!=='function')return;try{value===undefined?bridge[method]():bridge[method](typeof value==='object'?JSON.stringify(value):value);}catch(_){} }
  function safeURL(url){try{const value=new URL(url);return value.protocol==='https:'&&!value.username&&!value.password?url:null;}catch(_){return null;}}
  function weightsSize(value){
    if(!Number.isFinite(value)||value<0)return t('te.size.unknown',"Unknown");
    const unit=value>=1000?'GB':'MB',amount=unit==='GB'?value/1000:value;
    const formatted=root.EfantasLocale?.number?.(amount,{maximumFractionDigits:2})??amount.toLocaleString('ko-KR',{maximumFractionDigits:2});
    return amount>0&&amount<0.01?t('te.size.less_than',"Less than 0.01 {unit}",{unit}):formatted+' '+unit;
  }
  const noticeID=(key,notice)=>JSON.stringify([key,notice]);
  function sha256UTF8(text){
    // Synchronous so a click binds the exact displayed copy before any redraw.
    const bytes=[];
    for(const char of text){const cp=char.codePointAt(0);if(cp>=0xd800&&cp<=0xdfff)throw new Error('invalid Unicode');
      if(cp<128)bytes.push(cp);else if(cp<2048)bytes.push(192|(cp>>6),128|(cp&63));else if(cp<65536)bytes.push(224|(cp>>12),128|((cp>>6)&63),128|(cp&63));else bytes.push(240|(cp>>18),128|((cp>>12)&63),128|((cp>>6)&63),128|(cp&63));}
    const length=bytes.length*8;bytes.push(128);while(bytes.length%64!==56)bytes.push(0);
    for(let shift=56;shift>=0;shift-=8)bytes.push(shift>=32?Math.floor(length/2**shift)&255:(length>>>shift)&255);
    const k=[0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
    const h=[0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19],ror=(x,n)=>(x>>>n)|(x<<(32-n));
    for(let offset=0;offset<bytes.length;offset+=64){const w=[];
      for(let i=0;i<16;i++)w[i]=(bytes[offset+4*i]<<24)|(bytes[offset+4*i+1]<<16)|(bytes[offset+4*i+2]<<8)|bytes[offset+4*i+3];
      for(let i=16;i<64;i++){const a=w[i-15],b=w[i-2];w[i]=(w[i-16]+(ror(a,7)^ror(a,18)^(a>>>3))+w[i-7]+(ror(b,17)^ror(b,19)^(b>>>10)))|0;}
      let [a,b,c,d,e,f,g,z]=h;for(let i=0;i<64;i++){const first=(z+(ror(e,6)^ror(e,11)^ror(e,25))+((e&f)^((~e)&g))+k[i]+w[i])|0,second=((ror(a,2)^ror(a,13)^ror(a,22))+((a&b)^(a&c)^(b&c)))|0;z=g;g=f;f=e;e=(d+first)|0;d=c;c=b;b=a;a=(first+second)|0;}
      for(const [i,value] of [a,b,c,d,e,f,g,z].entries())h[i]=(h[i]+value)|0;
    }return h.map(value=>(value>>>0).toString(16).padStart(8,'0')).join('');
  }
  const record=value=>value&&typeof value==='object'&&!Array.isArray(value);
  const displayText=value=>typeof value==='string'?'':value;
  function noticeBinding(notice){
    // A versioned consent key identifies translated copies of the same notice.
    // Older/unversioned notices still require their exact displayed text.
    return record(notice)&&typeof notice.version==='string'&&notice.version.length>0
      &&typeof notice.consent_key==='string'&&/^[A-Za-z][A-Za-z0-9_]{0,127}$/.test(notice.consent_key)
      ?{...notice,...(Object.hasOwn(notice,'text')?{text:displayText(notice.text)}:{})}:notice;
  }
  function modelBinding(card){
    if(!record(card))return card;
    const value={...card};
    // These response paths are documented server presentation copy. Keep their
    // presence, types and array lengths; every other field remains binding.
    for(const field of ['why_not','label_map_basis','quality','license_note'])if(Object.hasOwn(value,field))value[field]=displayText(value[field]);
    if(Array.isArray(value.obligations))value.obligations=value.obligations.map(displayText);
    if(record(value.onnx)&&Object.hasOwn(value.onnx,'check'))value.onnx={...value.onnx,check:displayText(value.onnx.check)};
    if(record(value.export_hint)){
      value.export_hint={...value.export_hint};
      for(const field of ['what','caution'])if(Object.hasOwn(value.export_hint,field))value.export_hint[field]=displayText(value.export_hint[field]);
    }
    if(Object.hasOwn(value,'license_notice'))value.license_notice=noticeBinding(value.license_notice);
    return value;
  }
  function noticeConsentBinding(raw){
    try{const value=JSON.parse(raw);return Array.isArray(value)&&value.length===2?JSON.stringify([value[0],noticeBinding(value[1])]):null;}catch(_){return null;}
  }
  function noticeChecked(key,notice,form=draft){
    const wanted=JSON.stringify([key,noticeBinding(notice)]);
    return [...(form.noticeConsents||[])].some(raw=>noticeConsentBinding(raw)===wanted);
  }
  function setNoticeConsent(raw,checked){
    const wanted=noticeConsentBinding(raw);if(wanted===null)return;
    for(const old of draft.noticeConsents)if(noticeConsentBinding(old)===wanted)draft.noticeConsents.delete(old);
    if(checked)draft.noticeConsents.add(raw);
  }
  const normalizedConcept=value=>{
    const name=String(value??'').trim().toLowerCase().replace(/\s+/g,' ');
    return name.length>3&&name.endsWith('s')&&!name.endsWith('ss')?name.slice(0,-1):name;
  };
  function reviewContextFor(key,current=state){
    const review=current.model_review;
    return review&&(key==='server-file'?review.mode==='file'&&review.path===draft.serverPath.trim()&&review.concept===normalizedConcept(draft.serverConcept):review.mode==='hf'&&review.card_id===key&&review.concept===current.concept)?review:null;
  }
  function reviewFor(key,current=state){
    const review=reviewContextFor(key,current),card=arr(current.candidates).find(c=>c.card_id===key),file=card?.format==='onnx'?onnxFileChoices(key,card,current).selected:null;
    return review&&(key==='server-file'||(review.file||null)===(file||null))?review:null;
  }
  function modelNotices(key,card,current=state){
    const selected=card?.format==='onnx'?onnxFileChoices(key,card,current).selected:null,matches=n=>card?.format!=='onnx'||!record(n?.target)||typeof n.target.file!=='string'||n.target.file===selected;
    const rows=[...arr(reviewFor(key,current)?.notices)].filter(matches),candidate=card?.license_notice;
    // A server rejection describes the current repository revision. Never
    // reinsert stale search-card metadata over that response. Same-target
    // pre/post download notices with different file obligations remain distinct.
    const superseded=candidate&&rows.some(n=>n.version!==candidate.version||JSON.stringify(n.target??null)!==JSON.stringify(candidate.target??null));
    if(candidate&&matches(candidate)&&!superseded){
      const index=rows.findIndex(n=>JSON.stringify(noticeBinding(n))===JSON.stringify(noticeBinding(candidate)));
      if(index<0)rows.unshift(candidate);else rows[index]=candidate;}
    return rows.filter(n=>n&&typeof n.text==='string'&&typeof n.consent_key==='string');
  }
  function noticesReady(key,card,current=state,form=draft){return modelNotices(key,card,current).every(n=>noticeChecked(key,n,form));}
  function previewNotice(key,card,current=state){
    const notice=card?.license_notice,selected=card?.format==='onnx'?onnxFileChoices(key,card,current).selected:null;
    return card?.format==='onnx'&&record(notice?.target)&&typeof notice.target.file==='string'&&notice.target.file!==selected
      &&typeof notice.text==='string'&&!modelNotices(key,card,current).length?notice:null;
  }
  function onnxFileChoices(key,card,current=state,form=draft){
    const review=reviewContextFor(key,current),error=review?current.error:null,remembered=serverFileChoices.get(key);
    const choices=serverChoices(error?.details)||(remembered?.scope===fileChoicesScope(key,card,current)?remembered:null);
    const listedFiles=arr(card?.onnx?.files).filter(validOnnxChoice),hasServerFiles=choices!==null;
    // Current server metadata supersedes the search card, including an explicit
    // absent default. A different user choice remains theirs to change.
    const defaultFile=hasServerFiles&&Object.hasOwn(choices,'default_file')?choices.default_file:card?.onnx?.file;
    const validDefault=validOnnxChoice({file:defaultFile});
    const cardSize=Number.isFinite(card?.weights_mb)&&card.weights_mb>=0?{mb:card.weights_mb}:{};
    let files=hasServerFiles?choices.files:listedFiles.length?listedFiles:validDefault?[{file:defaultFile,...cardSize}]:[];
    const appendDefault=hasServerFiles?Object.hasOwn(choices,'default_file'):Number.isInteger(card?.onnx?.more_files)&&card.onnx.more_files>0;
    if(validDefault&&appendDefault&&!files.some(row=>row.file===defaultFile))
      files=[...files,{file:defaultFile,...(hasServerFiles?{}:cardSize)}];
    const selected=form.files?.get(key)||defaultFile||'',missing=!!selected&&(hasServerFiles||files.length>0?!files.some(row=>row.file===selected):form.files?.has(key)&&selected!==defaultFile);
    return {files,selected,missing,unselected:!selected&&(hasServerFiles||files.length>0||error?.code==='file_required'),show:missing||hasServerFiles||files.length>1||(!selected&&files.length>0)||error?.code==='file_required'};
  }
  const validOnnxChoice=row=>record(row)&&typeof row.file==='string'&&row.file.length>0&&row.file.length<=4096
    &&row.file.toLowerCase().endsWith('.onnx')&&!/[\x00-\x1f]/.test(row.file);
  function serverChoices(details){
    if(!record(details)||!Array.isArray(details.files)||!details.files.every(validOnnxChoice)
        ||Object.hasOwn(details,'default_file')&&details.default_file!==null&&!validOnnxChoice({file:details.default_file})
        ||Object.hasOwn(details,'more_files')&&(!Number.isInteger(details.more_files)||details.more_files<0))return null;
    const result={files:details.files.map(row=>({...row}))};
    if(Object.hasOwn(details,'default_file')&&(details.default_file===null||validOnnxChoice({file:details.default_file})))result.default_file=details.default_file;
    if(Number.isInteger(details.more_files)&&details.more_files>=0)result.more_files=details.more_files;
    return result;
  }
  const fileChoicesScope=(key,card,current)=>JSON.stringify([current.server_instance_id,current.concept,key,modelBinding(card)]);
  function rememberFileChoices(current){
    for(const [key,remembered] of serverFileChoices){const card=arr(current.candidates).find(c=>c.card_id===key);
      if(!card||registeredCard(card,current)||remembered.scope!==fileChoicesScope(key,card,current))serverFileChoices.delete(key);}
    const review=current.model_review,card=arr(current.candidates).find(c=>c.card_id===review?.card_id),choices=serverChoices(current.error?.details);
    if(card&&!registeredCard(card,current)&&reviewContextFor(card.card_id,current)&&choices)
      serverFileChoices.set(card.card_id,{scope:fileChoicesScope(card.card_id,card,current),...choices});
  }
  const needsOnnxFile=(key,card,current=state,form=draft)=>{if(card?.format!=='onnx')return false;const choices=onnxFileChoices(key,card,current,form);return choices.missing||choices.unselected;};
  function renderOnnx(key,card,current=state,form=draft){
    const review=reviewFor(key,current),error=review?current.error:null,details=error?.details||{};
    const {files,selected,missing,unselected,show}=onnxFileChoices(key,card,current,form);
    return (show?'<fieldset class="te-file-picker"><legend>'+esc(t('te.onnx.file',"Choose an ONNX file"))+'</legend>'+(missing||unselected?'<p class="te-note" role="status">'+esc(missing?t('te.onnx.file_changed',"The selected file is no longer in the current list. Choose a file again."):t('te.onnx.select_file',"Select the ONNX file to use."))+'</p>':'')+files.map(row=>button('onnx-file',row.file+' ('+weightsSize(row.mb)+')',current.busy,JSON.stringify([key,row.file])).replace('<button ','<button aria-pressed="'+(selected===row.file)+'" ')).join('')+'</fieldset>':'')
      +(error&&['labels_required','bad_label_map'].includes(error.code)?'<p class="te-note" role="status">'+esc(error.message)+'</p>'+(arr(details.labels).length?'<p class="te-class-list">'+esc(t('te.onnx.classes',"Model classes"))+': '+arr(details.labels).map(v=>esc(v)).join(', ')+'</p>':'')+(arr(details.class_count_candidates).length?'<p>'+esc(t('te.onnx.class_counts',"Possible class counts"))+': '+arr(details.class_count_candidates).map(esc).join(', ')+'</p>':''):'')
      +'<details data-preserve-open data-extension-disclosure="'+esc('onnx-classes:'+key)+'"'+(error&&['labels_required','bad_label_map'].includes(error.code)?' open':'')+'><summary>'+esc(t('te.onnx.class_options',"Class names and target mapping (if needed)"))+'</summary><label>'+esc(t('te.onnx.class_names',"Class names: one per line, in model order"))+'<textarea rows="3" data-extension-labels="'+esc(key)+'" placeholder="'+esc(t('te.onnx.class_placeholder',"Only needed if the file has no class names"))+'">'+esc(form.labels?.get(key)||'')+'</textarea></label><label>'+esc(t('te.onnx.target_map',"Map model classes to targets (JSON)"))+'<textarea rows="3" data-extension-map="'+esc(key)+'" placeholder="'+esc(t('te.onnx.map_placeholder',"Example: {\"model class name\":\"pothole\"}"))+'">'+esc(form.maps.get(key)||'')+'</textarea></label><p class="te-note">'+esc(t('te.onnx.class_help',"Leave blank to use class names from the file. Check the model documentation for the order of class numbers and names."))+'</p></details>'
      +renderModelNotices(key,card,current,form);
  }
  function renderModelNotices(key,card,current=state,form=draft){
    const preview=previewNotice(key,card,current);
    return (preview?'<section class="te-license-notice te-license-preview"><h5>'+esc(t('te.model.terms_preview',"Repository terms preview"))+'</h5><p class="te-notice-original" data-preserve-text>'+esc(preview.text)+'</p><p class="te-note">'+esc(t('te.model.terms_preview_scope',"This notice applies to {file}. Check the selected file’s notice from the server and confirm it separately.",{file:preview.target.file}))+'</p></section>':'')
      +modelNotices(key,card,current).map(n=>'<section class="te-license-notice"><h5>'+esc(t('te.model.terms',"Model usage terms"))+'</h5><p class="te-notice-original" data-preserve-text>'+esc(n.text)+'</p><label class="te-check"><input type="checkbox" data-extension-notice="'+esc(noticeID(key,n))+'"'+(noticeChecked(key,n,form)?' checked':'')+'><span>'+esc(t('te.model.terms_ack',"I have reviewed the terms above."))+'</span></label></section>').join('');
  }
  function renderExportHint(card){
    const hint=card.export_hint;if(!hint||typeof hint!=='object')return '';
    return '<details data-preserve-open data-extension-disclosure="'+esc('export:'+card.card_id)+'"><summary>'+esc(t('te.export.title',"Prepare an ONNX file"))+'</summary><p>'+esc(hint.what||t('te.export.instructions',"Register a file exported to ONNX."))+'</p>'+(hint.caution?'<p>'+esc(hint.caution)+'</p>':'')+(typeof hint.example==='string'?'<pre class="te-export-example" data-preserve-text>'+esc(hint.example)+'</pre>'+button('copy-export',t('te.export.copy',"Copy example command"),false,card.card_id):'')+'<p class="te-note">'+esc(t('te.export.copy_only',"The app does not run this command or open the .pt file."))+'</p></details>';
  }
  function renderServerFile(current=state,form=draft){
    const ready=!!String(form.serverPath||'').trim()&&!!String(form.serverConcept||'').trim()&&form.serverConsent&&noticesReady('server-file',null,current,form);
    return '<details id="task-server-model" class="te-section" data-preserve-open><summary>'+esc(t('te.server_file.title',"Register an existing ONNX file"))+'</summary><p>'+esc(t('te.server_file.help',"Register a file on the connected analysis server. This does not upload a file from this PC."))+'</p><label>'+esc(t('te.server_file.path',"File path on the server"))+'<input data-extension-field="serverPath" value="'+esc(form.serverPath)+'" placeholder="'+esc(t('te.server_file.path_placeholder',"Example: /models/detector.onnx or C:\\models\\detector.onnx"))+'"></label><label>'+esc(t('te.model.target',"Target to find (English)"))+'<input data-extension-field="serverConcept" value="'+esc(form.serverConcept)+'" placeholder="'+esc(t('te.model.target_placeholder',"Example: pothole"))+'" maxlength="41"></label>'+renderOnnx('server-file',null,current,form)+'<label class="te-check"><input type="checkbox" data-extension-field="serverConsent"'+(form.serverConsent?' checked':'')+'><span>'+esc(t('te.server_file.consent',"I agree to have this file checked and registered. The original file is kept."))+'</span></label>'+button('register-server-model',t('te.server_file.register',"Register file"),!current.can_write||current.busy||!ready)+'</details>';
  }
  function registeredCard(card,current=state){return card.installed===true||arr(current.detectors).some(c=>c.card_id===card.card_id);}
  function testConcepts(card,current=state){
    const classes=arr(card.classes).filter(value=>typeof value==='string'&&value.trim());
    // Remember the target confirmed at registration. Older responses may omit it;
    // show each known target rather than silently choosing a sorted first class.
    for(const selected of [card.registration_concept,current.concept])if(classes.includes(selected))return [selected];
    return [...new Set(classes)];
  }
  function testButtons(card,current){
    const choices=testConcepts(card,current);
    return choices.map(concept=>button('test-model',choices.length===1?t('te.model.test',"Test this target"):t('te.model.test_target',"Test {concept}",{concept}),current.busy,concept)).join('');
  }
  function renderCard(card,current=state,form=draft){
    const title=card.title||card.hf_id||card.card_id||t('te.model.candidate',"Model candidate"),url=safeURL(card.url);
    const writable=current.can_write&&!current.busy;
    const registered=registeredCard(card,current),installable=!registered&&card.source==='hf'&&card.runnable===true;
    const sizeKnown=Number.isFinite(card.weights_mb)&&card.weights_mb>=0;
    const mapping=form.maps.get(card.card_id)||JSON.stringify(card.label_map_suggestion||{},null,2);
    const unknownLicense=t('te.model.unknown_license',"Unknown license");
    const facts=[['te.model.author',uiText("te.model.author","Author"),card.author],['te.model.type',uiText("te.model.type","Model type"),card.type],['te.model.images',uiText("te.model.images","Images"),card.images],['te.model.class_count',uiText("te.model.class_count","Class count"),card.class_count],['te.model.classes',uiText("te.model.classes","Classes"),arr(card.classes).join(', ')],['te.model.hosted',uiText("te.model.hosted","Hosted model"),card.has_hosted_model===true?t('te.common.yes',"Available"):card.has_hosted_model===false?t('te.common.no',"Unavailable"):null],['te.model.model_count',uiText("te.model.model_count","Model count"),card.model_count],['te.model.latest',uiText("te.model.latest","Latest version"),card.latest_version],['te.model.stars',uiText("te.model.stars","Stars"),card.stars],['te.model.downloads',uiText("te.model.downloads","Downloads"),card.downloads],['te.model.updated',uiText("te.model.updated","Updated"),card.updated],['te.model.license_tag',uiText("te.model.license_tag","License tag"),card.license_tag]];
    return '<article class="te-card" data-model-card="'+esc(card.card_id)+'"><h4>'+esc(title)+'</h4><div class="te-tags"><span>'+esc(card.source||'hf')+'</span><span>'+esc(card.license||unknownLicense)+'</span><span>'+esc(commercialUse(card.commercial_use))+'</span><span>'+esc(registered?t('te.model.registered',"Registered"):card.runnable?t('te.model.runnable',"Runnable format"):t('te.model.unavailable',"Cannot run this format"))+'</span></div>'
      +(url?'<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(t('te.model.open_card',"View model card"))+'</a>':'')
      +(card.source==='roboflow'?'<dl class="te-model-facts">'+facts.filter(x=>x[2]!==undefined&&x[2]!==null&&x[2]!=='').map(([key,label,value])=>'<div><dt>'+esc(t(key,label))+'</dt><dd>'+esc(value)+'</dd></div>').join('')+'</dl>':'')
      +(arr(card.obligations).length?'<p><strong>'+esc(t('te.model.conditions',"Usage conditions"))+'</strong></p><ul>'+arr(card.obligations).map(v=>'<li>'+esc(v)+'</li>').join('')+'</ul>':'')
      +(card.license_note?'<p class="te-note">'+esc(card.license_note)+'</p>':'')
      +(card.license_notice_after_download===true?'<p class="te-note te-license-after-download">'+esc(t('te.model.terms_after_download',"If the downloaded files contain additional terms, they are shown again before registration. Review them and confirm your consent."))+'</p>':'')
      +(card.why_not?'<p class="te-note">'+esc(card.why_not)+'</p>':'')
      +'<dl class="te-model-facts"><div><dt>'+esc(t('te.model.file_size',"Model file size"))+'</dt><dd>'+esc(weightsSize(card.weights_mb))+'</dd></div></dl><p class="te-note">'+esc(sizeKnown?t('te.model.size_reported',"File size reported by the server. Settings and other files may also be downloaded."):t('te.model.size_missing',"The server could not determine the file size."))+'</p>'
      +renderExportHint(card)
      +(installable?(card.format==='onnx'?renderOnnx(card.card_id,card,current,form):renderModelNotices(card.card_id,card,current,form)+'<p>'+esc(copy(card.label_map_basis||t('te.model.check_labels',"Check the model labels.")))+'</p><details data-preserve-open data-extension-disclosure="'+esc('model-labels:'+card.card_id)+'"><summary>'+esc(t('te.model.label_title',"Check model labels and target names"))+'</summary><label>'+esc(t('te.model.label_map',"Label mapping (JSON)"))+'<textarea rows="4" data-extension-map="'+esc(card.card_id)+'">'+esc(mapping)+'</textarea></label><p>'+esc(t('te.model.label_example',"Example: {\"LABEL_0\":\"pothole\"}. Verify suggested labels with a test run."))+'</p></details>')+'<label class="te-check"><input type="checkbox" data-extension-consent="'+esc(card.card_id)+'"'+(form.consents.has(card.card_id)?' checked':'')+'><span>'+esc(t('te.model.download_consent',"I agree to download and register this model on the server."))+'</span></label>'+button('install-model',previewNotice(card.card_id,card,current)?t('te.model.check_selected_terms',"Check selected file terms"):t('te.model.register',"Register this model"),!writable||!form.consents.has(card.card_id)||!noticesReady(card.card_id,card,current,form)||needsOnnxFile(card.card_id,card,current,form),card.card_id):'')+'</article>';
  }
  function executionText(value){
    if(!record(value))return t('te.model.execution_unknown',"No expected device information is available. Check run statistics after execution.");
    if(value.basis==='expected'&&((value.device==='cpu'&&value.provider==='CPUExecutionProvider')||(value.device==='cuda'&&value.provider==='CUDAExecutionProvider')))
      return t('te.model.execution_expected',"Expected device: {device} ({provider}). Check run statistics for the actual device.",{device:value.device.toUpperCase(),provider:value.provider});
    return t('te.model.execution_unavailable',"The execution device is unavailable. Check the analysis server’s ONNX runtime.");
  }
  function renderModels(current=state,form=draft){
    const options=arr(current.sources),busy=current.busy;
    return '<details class="te-section" data-preserve-open id="task-model-library"><summary>'+esc(t('te.library.title',"Model library: find another model"))+'</summary><p>'+esc(t('te.library.help',"Search for targets not covered by registered models. Model quality is not guaranteed; test the model with your own input after registering it."))+'</p>'
      +'<div class="te-search"><label>'+esc(t('te.library.target',"Target name (English)"))+'<input data-extension-field="concept" value="'+esc(form.concept)+'" maxlength="41" placeholder="'+esc(t('te.model.target_placeholder',"Example: pothole"))+'"></label><fieldset class="te-source-picker"><legend>'+esc(t('te.library.sources',"Search sources"))+'</legend><div class="te-actions">'+options.map(s=>'<button type="button" data-extension-action="source-choice" data-value="'+esc(s.source)+'" aria-pressed="'+(s.source===form.source)+'"'+(s.search!==true||busy?' disabled':'')+'>'+esc(s.name||s.source)+(s.search!==true?' ('+esc(t('te.library.needs_setup',"Setup needed"))+')':'')+'</button>').join('')+'</div></fieldset>'+button('search-models',t('te.library.search',"Search models"),busy||!form.concept.trim())+'</div>'
      +options.filter(s=>s.search!==true).map(s=>'<p class="te-note">'+esc(s.name||s.source)+': '+esc(copy(s.needs||s.note||t('te.library.server_setup',"Server setup is required.")))+'</p>').join('')
      +(!busy&&!current.error&&!arr(current.candidates).length&&current.model_search?.concept===current.concept&&current.model_search?.source===current.source?'<p class="te-search-empty" role="status">'+esc(t('te.library.no_results',"No model candidates found. Try another English name."))+'</p>':'')
      +'<div class="te-cards">'+arr(current.candidates).map(c=>renderCard(c,current,form)).join('')+'</div>'
      +'<h4>'+esc(t('te.library.installed',"Models registered on this server"))+'</h4><div class="te-installed">'+(arr(current.detectors).map(c=>'<article class="te-card"><strong>'+esc(c.title||c.name||c.hf_id||c.card_id)+'</strong><p>'+esc(arr(c.classes).join(', '))+'</p><p>'+esc(c.license||t('te.model.unknown_license',"Unknown license"))+': '+esc(commercialUse(c.commercial_use))+'</p><p>'+esc(copy(c.quality||t('te.model.quality_missing',"Quality has not been measured")))+'</p>'+(c.runtime==='onnxruntime'?'<details data-preserve-open data-extension-disclosure="'+esc('installed:'+c.card_id)+'"><summary>'+esc(t('te.model.file_info',"File details"))+'</summary><p>'+esc(c.file||c.name||'')+'</p><p>'+esc(executionText(c.execution))+'</p><p>SHA-256: '+esc(c.sha256||t('te.model.unverified',"Not confirmed"))+'</p></details>':'')+testButtons(c,current)+button('remove-model',t('te.model.remove',"Remove model registration"),!current.can_write||busy,c.card_id)+'</article>').join('')||'<p>'+esc(t('te.library.empty',"No additional models are registered."))+'</p>')+'</div><p class="te-note">'+esc(t('te.library.cache_help',"Removing registration also deletes the stored ONNX copy. The original file is kept. Downloads remain in the server cache. Kaggle and Roboflow currently support search only."))+'</p></details>'+renderServerFile(current,form)+'<div class="te-actions"><a class="button secondary-button" href="#photo-tasks">'+esc(t('te.library.back',"Back to analysis"))+'</a></div>';
  }
  function regionValue(photo,form=draft){
    const ref=photo.reference_input;
    if(!ref?.input_id||ref.kind!=='image')return null;
    if(form.region.every(v=>v===''))return ref.input_id;
    const nums=form.region.map(Number),p=ref.probe||{};
    if(form.region.some(v=>v==='')||nums.some(n=>!Number.isSafeInteger(n))||!(0<=nums[0]&&nums[0]<nums[2]&&0<=nums[1]&&nums[1]<nums[3])||nums[2]-nums[0]<16||nums[3]-nums[1]<16||p.width&&nums[2]>p.width||p.height&&nums[3]>p.height)return null;
    return ref.input_id+'#'+nums.join(',');
  }
  function renderRetention(status){
    const counts=status?.retention_incomplete;
    if(!counts||typeof counts!=='object'||Array.isArray(counts))return '';
    const rows=[['persons','native.identity.retention_persons',uiText("native.identity.retention_persons","Expired people: {count}")],
      ['runs','native.identity.retention_runs',uiText("native.identity.retention_runs","Identity run results: {count}")],
      ['collections','native.identity.retention_collections',uiText("native.identity.retention_collections","Expired collections: {count}")],
      ['check_failed','native.identity.retention_checks',uiText("native.identity.retention_checks","Incomplete cleanup steps: {count}. More data may remain.")]];
    const known=rows.filter(([key])=>Object.prototype.hasOwnProperty.call(counts,key));
    if(known.some(([key])=>!Number.isSafeInteger(counts[key])||counts[key]<0))return '';
    const remaining=known.filter(([key])=>counts[key]>0);
    if(!remaining.length)return '';
    return '<aside class="te-note te-retention" role="status"><strong>'+esc(t('native.identity.retention_pending',"Some expired data could not be cleaned up. The server will try again."))+'</strong><ul>'
      +remaining.map(([key,message,fallback])=>'<li>'+esc(t(message,fallback,{count:counts[key]}))+'</li>').join('')
      +'</ul><p>'+esc(t('te.identity.retention_check',"Check cleanup again in identity settings. These counts may overlap with cleanup for disabled features and are not added together."))+'</p></aside>';
  }
  function faceBlurCardBody(current=state){
    const policy=current.identity?.face_blur,rows=policy?.categories;
    const blocker={unsupported:['native.face_blur.unsupported',uiText("native.face_blur.unsupported","The connected server does not provide face blurring settings. Update the server and check again.")],unavailable:['native.face_blur.open_unavailable',uiText("native.face_blur.open_unavailable","Check the analysis server connection first.")],admin_required:['native.face_blur.open_admin',uiText("native.face_blur.open_admin","Use a local server or the app’s SSH connection with settings access.")],request_pending:['native.face_blur.open_pending',uiText("native.face_blur.open_pending","Wait for the current request to finish before opening settings.")],unresolved:['native.face_blur.open_unresolved',uiText("native.face_blur.open_unresolved","Check the unresolved analysis request first.")]};
    const reason=current.face_blur_open_blocker&&blocker[current.face_blur_open_blocker];
    return '<h3>'+esc(t('features.section.face-blur-settings.title',"Face blurring settings"))+'</h3><p>'+esc(t('native.face_blur.help',"Check a category to blur its faces. The identification target is unblurred by default for review. Other categories are blurred by default."))+'</p>'
      +(rows?'<dl class="te-identity-status">'+['app_others','app_target','app_general','out_identity','out_general'].map(key=>'<div><dt>'+esc(t('native.face_blur.category.'+key,({app_others:uiText("native.face_blur.category.app_others","Other faces in identification results"),app_target:uiText("native.face_blur.category.app_target","Target face in identification results"),app_general:uiText("native.face_blur.category.app_general","Faces in other analysis results"),out_identity:uiText("native.face_blur.category.out_identity","Faces in identification images sent externally"),out_general:uiText("native.face_blur.category.out_general","Faces in other images sent externally")})[key]))+'</dt><dd>'+esc(rows[key]?.pending?t('native.face_blur.pending_short',"Consent pending: blurred now"):rows[key]?.blur===true?t('native.face_blur.on_short',"Blurred"):rows[key]?.blur===false?t('native.face_blur.off_short',"Blurring off"):t('te.identity.unknown',"Not confirmed by the server"))+'</dd></div>').join('')+'</dl>':'<p>'+esc(reason?t(...reason):t('native.face_blur.check_server',"Connect to an analysis server to check support and current settings."))+'</p>')
      +'<p class="te-note">'+esc(t('native.face_blur.limits',"Undetected faces may remain. Preview, the legacy live monitor, original inputs, internal model processing, reference faces and internet collection candidates are not covered. Blurring can make hats or glasses difficult to review."))+'</p>'
      +(reason?'<p class="te-note" role="status">'+esc(t(...reason))+'</p>':'')
      +(['write_unavailable','face_blur_unsupported','admin_token_unavailable','loopback_only'].includes(current.error?.code)?'<p class="te-error" role="alert">'+esc(copy(current.error.message||''))+'</p>':'')
      +button('face-blur-settings',t('native.face_blur.open',"Open face blurring settings"),!current.can_open_face_blur||current.busy||!policy);
  }
  function renderFaceBlurSettings(current=state){
    return '<section data-key="face-blur-settings" data-face-blur-settings-card class="panel app-settings-card task-extensions">'+faceBlurCardBody(current)+'</section>';
  }
  function bindFaceBlurCards(){
    for(const card of root.document?.querySelectorAll?.('[data-face-blur-settings-card]')||[]){
      if(card.__efantasFaceBlurBound)continue;
      card.__efantasFaceBlurBound=true;
      card.addEventListener('click',event=>{
        const node=event.target.closest?.('[data-extension-action="face-blur-settings"]');
        if(node&&card.contains(node)&&!node.disabled){event.stopPropagation();action('face-blur-settings');}
      });
    }
  }
  function renderReferences(photo=publicPhoto(),current=state,form=draft,view='all'){
    const ref=photo.reference_input,options=photo.task_options||{},status=current.identity;
    const scope=JSON.stringify([state.server_instance_id,ref?.input_id]);
    if(form===draft&&scope!==referenceScope){referenceScope=scope;draft.region=['','','',''];}
    const examples='<details class="te-section" data-preserve-open id="task-references"><summary>'+esc(t('te.reference.title',"Find from a reference image"))+'</summary><p>'+esc(t('te.reference.help',"Use a reference image for characters, logos or objects that are difficult to name. Faces use separate person identification settings."))+'</p><div class="te-actions">'+button('choose-reference',t('te.reference.choose',"Choose reference image"),!photo.can_write||photo.busy)+button('capture-reference',t('te.reference.capture',"Capture this scene as a reference"),!photo.can_write||photo.busy||!['video','camera','screen'].includes(photo.input?.kind))+'</div>'
      +(ref?'<p class="te-note">'+esc(t('te.reference.selected',"Selected reference"))+': '+esc(copy(ref.name||ref.input_id))+'</p><div class="te-actions">'+button('crop-reference',t('te.reference.crop',"Drag to select a region"),!photo.can_write||photo.busy)+button('use-example',t('te.reference.use',"Find similar objects"),!photo.can_write||photo.busy||!regionValue(photo,form))+'</div><details data-preserve-open data-extension-disclosure="reference-region"><summary>'+esc(t('te.reference.region_title',"Enter a reference region (optional)"))+'</summary><p>'+esc(t('te.reference.region_help',"Enter pixel coordinates, or leave them blank to use the whole image."))+'</p><div class="te-region">'+[t('te.reference.left',"Left x"),t('te.reference.top',"Top y"),t('te.reference.right',"Right x"),t('te.reference.bottom',"Bottom y")].map((label,i)=>'<label>'+label+'<input type="number" min="0" step="1" data-extension-region="'+i+'" value="'+esc(form.region[i])+'"></label>').join('')+'</div></details>':'<p class="te-note">'+esc(t('te.reference.choose_help',"Choose a reference image separate from the input you want to analyze."))+'</p>')
      +(options.example?'<p class="te-selection">'+esc(t('te.reference.example_active',"Current reference: objects similar to the image"))+'</p>':'')
      +'<div class="te-actions">'+button('clear-reference-option',t('te.reference.clear',"Clear reference conditions"),!photo.can_write||photo.busy||!options.example&&!options.identity)+'</div><p class="te-note">'+esc(t('te.reference.changed_help',"After changing the reference, review the request and execution plan again."))+'</p></details>';
    const identity='<section id="task-identity" class="te-section"><h3>'+esc(t('te.identity.title',"Person comparison settings"))+'</h3><p>'+esc(status?status.enabled?t('te.identity.enabled',"Person identification is on."):t('te.identity.disabled',"Person identification is off."):t('te.identity.status_missing',"Check person identification status on the server."))+'</p>'
      +(status?'<dl class="te-identity-status" aria-label="'+esc(t('te.identity.status',"Person identification status"))+'">'+[[t('te.identity.identification',"Person identification"),status.enabled],[t('te.identity.realtime',"Live identification"),status.realtime_enabled],[t('te.identity.collection',"Online photo collection"),status.collect_enabled],[t('te.identity.collected_realtime',"Live identification from collected references"),status.collected_realtime_enabled],[t('te.identity.person_phrases',"Free-text person conditions"),status.person_phrases_enabled]].map(([name,value])=>'<div><dt>'+esc(name)+'</dt><dd>'+esc(value===true?t('te.identity.on',"On"):value===false?t('te.identity.off',"Off"):t('te.identity.unknown',"Not confirmed by the server"))+'</dd></div>').join('')+'</dl><p class="te-note">'+esc(t('te.identity.collected_help',"Live identification from collected references is off by default. Enable live identification, then consent separately. Turning off live identification also turns this off."))+'</p>':'')
      +(status?.needs_reconsent?'<p class="te-note">'+esc(t('te.identity.terms_changed',"The terms have changed. Please review and consent again."))+'</p>':'')
      +(status?.person_phrases_needs_reconsent?'<p class="te-note">'+esc(t('te.identity.phrases_changed',"Free-text person conditions are off because new consent is required. Review this separately from person identification consent."))+'</p>':'')
      +renderRetention(status)
      +'<div class="te-actions">'+button('face-blur-settings',t('features.section.face-blur-settings.title',"Face blurring settings"),!current.can_open_face_blur||current.busy||!status?.face_blur)+'</div>'
      +'<p>'+esc(t('te.identity.safety_help',"Face identification can be wrong. Do not take adverse action based only on a result. Settings and reference management require a server on this PC or the app’s SSH connection."))+'</p><div class="te-actions">'+button('identity-settings',t('te.identity.settings',"Person identification settings"),!current.can_admin||current.busy)+button('identity-references',t('te.identity.references',"Manage reference people"),!current.can_admin||current.busy)+button('identity-audit',t('te.identity.audit',"View audit records"),!current.can_read||current.busy)+'</div>'
      +(status?.enabled?'<h4>'+esc(t('te.identity.select',"Select a registered person"))+'</h4><div class="te-actions">'+arr(status.persons).map((p,i)=>button('select-identity',t('te.identity.anonymous_person',"Reference person {number} ({id})",{number:i+1,id:p.person_id}),!photo.can_write||photo.busy,p.person_id)).join('')+'</div>':'')
      +(options.identity?'<p class="te-selection">'+esc(t('te.identity.active',"Current reference: a registered person"))+'</p>':'')
      +'<div class="te-actions">'+button('clear-reference-option',t('te.reference.clear',"Clear reference conditions"),!photo.can_write||photo.busy||!options.example&&!options.identity)+'</div><p class="te-note">'+esc(t('te.identity.changed_help',"After changing reference or person conditions, review the request and execution plan. Person labels, image sources and face crops are shown only in the dedicated app panel."))+'</p></section>';

    const collection='<section id="task-collection" class="te-section te-collection-native"><h3>'+esc(t('te.collection.title',"Find person reference photos online"))+'</h3><p>'+esc(status?.collect_enabled?t('te.collection.enabled',"Online collection is on."):t('te.collection.disabled',"Online collection is off by default."))+' '+esc(t('te.collection.consent_help',"Review the server terms in person identification settings and type the confirmation phrase before using this feature."))+'</p><p>'+esc(t('te.collection.private_help',"Review photos and faces yourself and select them one at a time. Queries, labels, sources, photos and audit records are shown only in the dedicated app panel and are not sent to an LLM."))+'</p>'+button('identity-collections',t('te.collection.open',"Find and review candidates"),!current.can_admin||current.busy)+'</section>';

    return view==='identity'?identity:view==='references'?examples+collection:examples+identity+collection;
  }
  const phaseNames={queued:['te.phase.queued',uiText("te.phase.queued","Queued")],planning:['te.phase.planning',uiText("te.phase.planning","Checking required files")],downloading:['te.phase.downloading',uiText("te.phase.downloading","Downloading")],checking:['te.phase.checking',uiText("te.phase.checking","Checking downloaded files")],verifying:['te.phase.checking',uiText("te.phase.checking","Checking downloaded files")],registering:['te.phase.registering',uiText("te.phase.registering","Registering")]};
  function progressView(p){
    if(!p||typeof p!=='object')return '';
    const pct=Number.isFinite(p.percent)?Math.max(0,Math.min(100,p.percent)):null,mb=v=>Number.isFinite(v)?(v/1e6).toFixed(1)+' MB':'?';
    const rate=Number.isFinite(p.rate_bytes_per_s)&&p.rate_bytes_per_s>0?' · '+(p.rate_bytes_per_s/1e6).toFixed(1)+' MB/s':'';
    const duration=Number.isFinite(p.eta_s)?(p.eta_s>=60?t('te.progress.minutes',"{count} min",{count:Math.round(p.eta_s/60)}):t('te.progress.seconds',"{count} sec",{count:Math.round(p.eta_s)})):'';
    const eta=duration?' · '+t('te.progress.remaining',"About {duration} remaining",{duration}):'';
    const phase=phaseNames[p.phase];
    return '<div class="te-progress"><p><strong>'+esc(phase?t(...phase):p.phase)+'</strong>'+(p.cancel_requested?' · '+esc(t('te.progress.cancel_requested',"Cancellation requested")):'')+'</p>'
      +(pct!==null?'<progress max="100" value="'+pct.toFixed(1)+'" aria-label="'+esc(t('te.progress.received',"Downloaded amount"))+'">'+pct.toFixed(1)+'%</progress>':'')
      +'<p>'+(pct!==null?pct.toFixed(1)+'% · ':'')+esc(mb(p.bytes_done))+' / '+esc(mb(p.bytes_total))+esc(rate)+esc(eta)+'</p></div>';
  }
  function errorView(error){
    if(!error||typeof error!=='object')return '';
    const guidance=error.message_key?t(error.message_key,error.message||'',error.message_values||{}):error.message;
    const original=error.server_error&&typeof error.server_error==='object'?error.server_error:null;
    const code=original?.code||error.code,diagnostics=original?.details??original?.detail??error.details;
    const originalText=original&&typeof original.message==='string'?'<p class="te-server-error-message" data-preserve-text>'+esc(original.message)+'</p>':'',
      originalCode=code?'<p>'+esc(t('te.error.code',"Error code"))+': <code>'+esc(code)+'</code></p>':'',
      originalDetails=diagnostics!==undefined?'<pre data-preserve-text>'+esc(JSON.stringify(diagnostics,null,2))+'</pre>':'';
    // An old server can suggest an action this reviewed card cannot perform.
    // Keep that receipt intact, behind details, below the app's recovery step.
    const replaced=original&&original.code!==error.code&&['format_changed','model_search_required'].includes(error.code);
    return '<aside class="te-error" role="alert"><p>'+esc(copy(guidance))+'</p>'
      +(replaced?'<details class="te-server-error-details" data-preserve-open data-extension-disclosure="'+esc('model-original-error:'+sha256UTF8(JSON.stringify(original)))+'"><summary>'+esc(t('te.error.original',"View the original server response"))+'</summary>'+originalText+originalCode+originalDetails+'</details>':originalText+(originalCode||originalDetails?'<details class="te-server-error-details" data-preserve-open data-extension-disclosure="model-error-details"><summary>'+esc(t('common.technical_details',"Technical details"))+'</summary>'+originalCode+originalDetails+'</details>':''))+'</aside>';
  }
  function content(photo=publicPhoto(),view=renderedView){
    const command=state.command,commandLabels={sending:['te.command.sending',uiText("te.command.sending","Sending request")],started:['te.command.started',uiText("te.command.started","Processing on the server")],succeeded:['te.command.succeeded',uiText("te.command.succeeded","Completed")],failed:['te.command.failed',uiText("te.command.failed","Failed")],cancelled:['te.command.cancelled',uiText("te.command.cancelled","Cancelled")],interrupted:['te.command.interrupted',uiText("te.command.interrupted","Interrupted: check whether changes were applied")],unconfirmed:['te.command.unconfirmed',uiText("te.command.unconfirmed","Response needs confirmation")],not_received:['te.command.not_received',uiText("te.command.not_received","The server did not receive the request")]};
    const titles={models:['te.view.models',uiText("te.view.models","Prepare additional models")],identity:['te.view.identity',uiText("te.view.identity","Person comparison")],references:['te.view.references',uiText("te.view.references","References and online candidates")],activity:['te.view.activity',uiText("te.view.activity","Model and settings changes")]};
    const emptySearch=(view==='all'||view==='models')&&!state.busy&&!state.error&&!arr(state.candidates).length&&state.model_search?.concept===state.concept&&state.model_search?.source===state.source;
    const message=presentationMessage?t('te.model.bad_map',"Check the label mapping JSON."):state.message_key?t(state.message_key,state.message||'',state.message_values||{}):emptySearch?null:state.message;
    return '<h3>'+esc(t(...(titles[view]||['te.view.all',uiText("te.view.all","Models and references (optional)")])))+'</h3>'+(message&&message!==state.error?.message?'<p class="te-status" role="status">'+esc(copy(message))+'</p>':'')+errorView(state.error)
      +(command?'<aside class="te-command" aria-label="'+esc(t('te.command.record',"Change request history"))+'"><strong>'+esc(t(...(commandLabels[command.state]||['te.command.check_record',uiText("te.command.check_record","Check request history")])))+'</strong><p>'+esc(t('te.command.id',"Command ID"))+': '+esc(command.command_id)+'</p>'+(command.state==='started'?progressView(state.command_progress)+'<p>'+esc(t('te.command.progress_help',"The server reports progress and completion. You can cancel during download; partial downloads will be deleted."))+'</p>':'')+(['sending','started','unconfirmed','interrupted'].includes(command.state)?button('check-command',t('te.command.check',"Check result by command ID"),state.busy):'')+(command.state==='started'&&state.can_cancel?button('cancel-command',t('te.command.cancel',"Cancel download"),false):'')+'</aside>':'')
      +'<div class="te-actions">'+button('refresh',t('te.common.refresh',"Refresh library and settings"),state.busy)+'</div>'
      +(state.uncertain?'<aside class="te-error" role="alert"><p>'+esc(t('te.command.uncertain_help',"The previous request has not been confirmed. It will not be sent again automatically. Refresh and check the registered models and settings."))+'</p>'+button('acknowledge',t('te.command.acknowledge',"I checked whether changes were applied"),state.busy)+'</aside>':'')
      +(view==='all'||view==='models'?renderModels():'')+(view==='all'||view==='identity'||view==='references'?renderReferences(photo,state,draft,view):'');
  }
  const disclosureKey=node=>node.dataset?.extensionDisclosure||node.id;
  function saveView(){
    const panel=root.document?.getElementById('task-extensions-panel');if(!panel)return;
    for(const node of panel.querySelectorAll('details[data-preserve-open]')){const key=disclosureKey(node);if(key)node.open?openSections.add(key):openSections.delete(key);}
    const active=root.document.activeElement;
    if(active&&panel.contains(active))for(const attribute of ['data-extension-field','data-extension-map','data-extension-labels','data-extension-region','data-extension-consent','data-extension-notice'])if(active.hasAttribute(attribute)){focus={attribute,value:active.getAttribute(attribute),start:active.selectionStart,end:active.selectionEnd,scroll:active.scrollTop};break;}
  }
  function afterRender(){
    bindFaceBlurCards();
    const panel=root.document?.getElementById('task-extensions-panel');if(!panel)return;
    for(const node of panel.querySelectorAll('details[data-preserve-open]')){const key=disclosureKey(node);if(closedSections.has(key))node.open=false;else if(openSections.has(key))node.open=true;}
    if(focus){const node=[...panel.querySelectorAll('['+focus.attribute+']')].find(n=>n.getAttribute(focus.attribute)===focus.value);if(node){node.focus({preventScroll:true});if(Number.isInteger(focus.start)&&(['text','search','url','tel','password'].includes(node.type)||node.tagName==='TEXTAREA'))node.setSelectionRange(focus.start,focus.end);node.scrollTop=focus.scroll;}focus=null;}
    bind(panel);
  }
  function render(photo,view='all'){saveView();renderedView=['all','models','identity','references','activity'].includes(view)?view:'all';return '<section id="task-extensions-panel" class="task-extensions" data-extension-view="'+renderedView+'">'+content(photo,renderedView)+'</section>';}
  function paint(){
    for(const card of root.document?.querySelectorAll?.('[data-face-blur-settings-card]')||[]){
      const html=faceBlurCardBody();if(card.__efantasFaceBlurHTML===html)continue;
      const focused=card.contains(root.document.activeElement);card.innerHTML=html;card.__efantasFaceBlurHTML=html;
      if(focused)card.querySelector('[data-extension-action="face-blur-settings"]:not(:disabled)')?.focus({preventScroll:true});
    }
    bindFaceBlurCards();
    const panel=root.document?.getElementById('task-extensions-panel');if(!panel)return;saveView();panel.innerHTML=content();afterRender();
  }
  const consentScope=value=>JSON.stringify([value.server_instance_id,value.can_write,value.concept,arr(value.candidates).map(modelBinding)]);
  const noticeModelScope=value=>JSON.stringify([value.server_instance_id,value.concept,arr(value.candidates).map(modelBinding)]);
  const noticeScope=value=>JSON.stringify([value.server_instance_id,value.concept,arr(value.candidates).map(modelBinding),record(value.model_review)?{...value.model_review,...(Array.isArray(value.model_review.notices)?{notices:value.model_review.notices.map(noticeBinding)}:{})}:value.model_review]);
  function accept(raw){try{const value=typeof raw==='string'?JSON.parse(raw):raw;if(!value||typeof value!=='object'||Array.isArray(value))return;const scopeChanged=consentScope(state)!==consentScope(value),noticeModelChanged=noticeModelScope(state)!==noticeModelScope(value);if(scopeChanged){draft.consents.clear();draft.serverConsent=false;}if(noticeScope(state)!==noticeScope(value)){
    // can_write also turns off during a pending request. It blocks actions but
    // does not change the identity of an already reviewed, bound notice.
    if(noticeModelChanged)draft.noticeConsents.clear();
    else {const allowed=new Set();for(const card of arr(value.candidates))for(const notice of modelNotices(card.card_id,card,value))allowed.add(JSON.stringify([card.card_id,noticeBinding(notice)]));for(const notice of modelNotices('server-file',null,value))allowed.add(JSON.stringify(['server-file',noticeBinding(notice)]));for(const checked of draft.noticeConsents)if(!allowed.has(noticeConsentBinding(checked)))draft.noticeConsents.delete(checked);}
    draft.serverConsent=false;
  }rememberFileChoices(value);state=value;presentationMessage=null;paint();}catch(_){} }
  function modelOptions(key,card){
    if(key!=='server-file'&&needsOnnxFile(key,card))throw new Error('selected ONNX file is not available');
    const value={},raw=draft.maps.get(key)||(card?.format!=='onnx'?JSON.stringify(card?.label_map_suggestion||{}):'');
    if(raw.trim()){const map=JSON.parse(raw);if(!map||typeof map!=='object'||Array.isArray(map))throw new Error();if(Object.keys(map).length)value.label_map=map;}
    const labels=draft.labels.get(key)||'';if(labels.trim())value.labels=labels.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
    if(key!=='server-file'&&card?.format==='onnx'){const file=onnxFileChoices(key,card).selected;if(file)value.file=file;}
    value.consent={};const forms=arr(state.model_ack_forms),bound=forms.includes('object')||forms.includes('list');
    for(const notice of modelNotices(key,card))if(noticeChecked(key,notice)){
      if(!bound){value.consent[notice.consent_key]=true;continue;}
      if(typeof notice.version!=='string'||!notice.version||typeof notice.text!=='string')throw new Error('notice binding missing');
      const ack={version:notice.version,target:notice.target??null,text_sha256:sha256UTF8(notice.text)},previous=value.consent[notice.consent_key];
      const rows=previous?(Array.isArray(previous)?[...previous,ack]:[previous,ack]):[ack];
      if(rows.length===1&&forms.includes('object'))value.consent[notice.consent_key]=ack;
      else if(forms.includes('list'))value.consent[notice.consent_key]=rows;
      else throw new Error('notice list unsupported');
    }
    return value;
  }
  function action(name,value){
    if(name==='face-blur-settings'){if(state.can_open_face_blur&&!state.busy&&state.identity?.face_blur)invoke('openFaceBlurSettings');return;}
    if(name==='refresh'){invoke('refresh');return;}
    if(name==='copy-export'){if(arr(state.candidates).some(c=>c.card_id===value&&typeof c.export_hint?.example==='string'))invoke('copyExportExample',value);return;}
    if(name==='onnx-file'){
      try{const [key,file]=JSON.parse(value),card=arr(state.candidates).find(c=>c.card_id===key),files=onnxFileChoices(key,card).files;
        if(!state.busy&&files.some(f=>f.file===file)){draft.files.set(key,file);draft.consents.delete(key);draft.noticeConsents.clear();paint();}}
      catch(_){}return;
    }
    if(name==='register-server-model'){
      if(!state.can_write||state.busy||!draft.serverConsent||!draft.serverPath.trim()||!draft.serverConcept.trim()||!noticesReady('server-file',null))return;
      try{draft.serverPath=draft.serverPath.trim();draft.serverConcept=draft.serverConcept.trim();const options=modelOptions('server-file');options.consent.register=true;draft.serverConsent=false;invoke('registerServerModel',{path:draft.serverPath.trim(),concept:draft.serverConcept.trim(),...options});}
      catch(_){presentationMessage='bad_map';paint();}return;
    }
    if(name==='source-choice'){if(arr(state.sources).some(s=>s.source===value&&s.search===true)){draft.source=value;draft.consents.clear();paint();}return;}
    if(name==='select-identity'){const photo=publicPhoto();if(photo.can_write&&!photo.busy&&arr(state.identity?.persons).some(p=>p.person_id===value))invoke('selectIdentity',value);return;}
    if(name==='check-command'){invoke('checkCommand');return;}
    if(name==='cancel-command'){if(state.can_cancel)invoke('cancelCommand');return;}
    if(name==='search-models'){invoke('searchModels',{concept:draft.concept.trim(),source:draft.source});return;}
    if(name==='choose-reference'){controller?.chooseReference?.();return;}
    if(name==='capture-reference'){controller?.action?.('capture-reference');return;}
    if(name==='crop-reference'){invoke('openReferenceRegion');return;}
    if(name==='use-example'){const photo=publicPhoto(),val=regionValue(photo);if(val)controller?.setTaskOptions?.({...photo.task_options,example:val,identity:null});return;}
    if(name==='clear-reference-option'){controller?.setTaskOptions?.({...publicPhoto().task_options,example:null,identity:null});return;}
    if(name==='identity-settings'){invoke('openIdentitySettings');return;}
    if(name==='identity-references'){invoke('openReferences');return;}
    if(name==='identity-audit'){invoke('openAudit');return;}
    if(name==='identity-collections'){invoke('openCollections');return;}
    if(name==='acknowledge'){if(root.confirm?.(t('te.command.acknowledge_confirm',"Have you checked registered models and settings to see whether the previous request was applied?")))invoke('acknowledgeUncertain');return;}
    if(name==='test-model'){if(!state.busy&&arr(state.detectors).some(card=>testConcepts(card).includes(value)))controller?.prepareRequest?.(t('te.model.test_request',"Find {concept} in this input",{concept:value}));return;}
    if(name==='remove-model'){if(state.can_write&&root.confirm?.(t('te.model.remove_confirm',"Remove this model registration? The stored ONNX copy will also be deleted. The original file and download cache will be kept.")))invoke('removeModel',{card_id:value,confirmed:true});return;}
    if(name==='install-model'&&state.can_write&&!state.busy&&draft.consents.has(value)){
      const card=arr(state.candidates).find(c=>c.card_id===value);if(!card||registeredCard(card)||card.source!=='hf'||card.runnable!==true||!noticesReady(value,card)||needsOnnxFile(value,card))return;
      let options;try{options=modelOptions(value,card);}catch(_){presentationMessage='bad_map';paint();return;}
      options.consent.download=true;
      const body={card_id:value,concept:state.concept,...options};
      draft.consents.delete(value);invoke('installModel',body);
    }
  }
  function bind(panel){
    if(bound.has(panel))return;bound.add(panel);
    panel.addEventListener('click',event=>{
      const summary=event.target.closest?.('summary'),details=summary?.parentElement;
      if(details?.matches('details[data-preserve-open]')&&panel.contains(details)){const key=disclosureKey(details);if(details.open){closedSections.add(key);openSections.delete(key);}else{closedSections.delete(key);openSections.add(key);}}
      const node=event.target.closest?.('[data-extension-action]');if(node&&panel.contains(node)&&!node.disabled)action(node.dataset.extensionAction,node.dataset.value);
    });
    panel.addEventListener('input',event=>{
      const node=event.target,field=node.dataset.extensionField;
      if(field==='concept'){draft.concept=node.value;const button=panel.querySelector('[data-extension-action="search-models"]');if(button)button.disabled=state.busy||!node.value.trim();}
      if(['serverPath','serverConcept'].includes(field)){draft[field]=node.value;draft.serverConsent=false;draft.noticeConsents.clear();const checkbox=panel.querySelector('[data-extension-field="serverConsent"]');if(checkbox)checkbox.checked=false;}
      if(node.dataset.extensionMap)draft.maps.set(node.dataset.extensionMap,node.value);
      if(node.dataset.extensionLabels)draft.labels.set(node.dataset.extensionLabels,node.value);
      if(node.dataset.extensionRegion!==undefined){draft.region[Number(node.dataset.extensionRegion)]=node.value;const button=panel.querySelector('[data-extension-action="use-example"]');if(button)button.disabled=!publicPhoto().can_write||publicPhoto().busy||!regionValue(publicPhoto());}
      updateControls(panel);
    });
    panel.addEventListener('change',event=>{
      const node=event.target;
      if(node.dataset.extensionField==='source'){draft.source=node.value;draft.consents.clear();}
      if(node.dataset.extensionConsent)node.checked?draft.consents.add(node.dataset.extensionConsent):draft.consents.delete(node.dataset.extensionConsent);
      if(node.dataset.extensionNotice)setNoticeConsent(node.dataset.extensionNotice,node.checked);
      if(node.dataset.extensionField==='serverConsent')draft.serverConsent=node.checked;
      if(node.dataset.extensionField==='person'&&node.value)invoke('selectIdentity',node.value);
      updateControls(panel);
    });
  }
  function updateControls(panel){
    for(const target of panel.querySelectorAll('[data-extension-action="install-model"]')){const key=target.dataset.value,card=arr(state.candidates).find(c=>c.card_id===key);target.disabled=!state.can_write||state.busy||!card||registeredCard(card)||!draft.consents.has(key)||!noticesReady(key,card)||needsOnnxFile(key,card);}
    const server=panel.querySelector('[data-extension-action="register-server-model"]');
    if(server)server.disabled=!state.can_write||state.busy||!draft.serverConsent||!draft.serverPath.trim()||!draft.serverConcept.trim()||!noticesReady('server-file',null);
  }
  function install(platform,photoController){
    controller=photoController||controller;const next=platform?.taskExtensions;
    if(next&&next!==bridge){bridge=next;connected=false;}
    if(bridge&&!connected){connected=true;bridge.stateChanged?.connect?.(accept);bridge.getState?.(accept);bridge.watch?.(true);}
    const panel=root.document?.getElementById('task-extensions-panel');if(panel)bind(panel);
    bindFaceBlurCards();
  }
  const api={render,install,afterRender,renderModels,renderCard,renderReferences,renderFaceBlurSettings,renderServerFile,renderExportHint,modelOptions,sha256UTF8,regionValue,safeURL,action,accept,snapshot:()=>({state,draft}),destroy(){try{bridge?.watch?.(false);bridge?.stateChanged?.disconnect?.(accept);}catch(_){}connected=false;bridge=null;controller=null;focus=null;referenceScope=null;presentationMessage=null;openSections.clear();closedSections.clear();serverFileChoices.clear();draft.region=['','','',''];draft.consents.clear();draft.maps.clear();draft.files.clear();draft.labels.clear();draft.noticeConsents.clear();draft.serverPath='';draft.serverConcept='';draft.serverConsent=false;}};
  // Language changes repaint presentation only: no accept(), refresh() or native write.
  root.document?.addEventListener?.('app-locale-changed',paint);
  root.EfantasTaskExtensions=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof window!=='undefined'?window:globalThis);
