/* Photo tasks use the native same-server transport. Browser networking is disabled. */
(function (root) {
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const tr = (key,fallback,values={}) => root.EfantasLocale?.t(key,values,fallback) || String(fallback).replace(/\{(\w+)\}/g,(match,name)=>Object.hasOwn(values,name)?String(values[name]):match);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const arr = value => Array.isArray(value) ? value : [];
  const display = value => typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? uiText("analysis.detail.no_information","No information"));
  // Sentence dashes read as ': '; an en dash inside a range (0.0–1.8 s) stays a range.
  const copy = value => (value==null?tr('analysis.detail.no_information',"No information"):display(value)).replace(/\s*—\s*|\s+–\s+/g, ': ');
  const label = (map,key) => {
    const group=map===states?'state':map===readyLabels?'ready':map===truthLabels?'truth':map===blocks?'block':map===attributeNames?'attribute':map===valueNames?'value':null;
    return Object.hasOwn(map,key) ? (group?tr('analysis.'+group+'.'+key,map[key]):map[key]) : copy(key);
  };
  const states = {get queued(){return uiText("analysis.state.queued","Queued");},get preparing(){return uiText("analysis.state.preparing","Preparing");},get running(){return uiText("analysis.state.running","Analyzing");},get cancelling(){return uiText("analysis.state.cancelling","Cancelling");},get succeeded(){return uiText("analysis.state.succeeded","Completed");},get failed(){return uiText("analysis.state.failed","Failed");},get cancelled(){return uiText("analysis.state.cancelled","Cancelled");},get interrupted(){return uiText("analysis.state.interrupted","Interrupted");},get pending(){return uiText("analysis.state.pending","Pending");},get skipped(){return uiText("analysis.state.skipped","Skipped");}};
  const readyLabels = {get ready(){return uiText("analysis.ready.ready","Ready");},get needs_setup(){return uiText("analysis.ready.needs_setup","Setup needed");},get needs_clarification(){return uiText("analysis.ready.needs_clarification","Clarification needed");},get unsupported(){return uiText("analysis.ready.unsupported","Unsupported request");}};
  const truthLabels = {get true(){return uiText("analysis.truth.true","Matches");},get false(){return uiText("analysis.truth.false","Does not match");},get unknown(){return uiText("analysis.truth.unknown","Unknown");}};
  const blocks = {get 'source.session_frame'(){return uiText("analysis.block.source.session_frame","Current frame");},get 'detect.text'(){return uiText("analysis.block.detect.text","Detect text lines");},get 'source.image'(){return uiText("analysis.block.source.image","Read image");},get 'source.video'(){return uiText("analysis.block.source.video","Read video");},get 'source.session'(){return uiText("analysis.block.source.session","Read live input");},get 'select.track'(){return uiText("analysis.block.select.track","Select target");},get 'detect.hf'(){return uiText("analysis.block.detect.hf","Detect with an added model");},get 'attribute.color'(){return uiText("analysis.block.attribute.color","Check pixel color");},get 'example.match'(){return uiText("analysis.block.example.match","Compare with reference image");},get 'identity.face'(){return uiText("analysis.block.identity.face","Compare reference faces");},get 'track.video'(){return uiText("analysis.block.track.video","Track video targets");},get detect(){return uiText("analysis.block.detect","Detect targets");},get 'detect.open'(){return uiText("analysis.block.detect.open","Open-vocabulary detection");},get 'objects.deduplicate'(){return uiText("analysis.block.objects.deduplicate","Remove duplicate detections");},get 'detect.within'(){return uiText("analysis.block.detect.within","Detect license plates");},get 'ocr.text'(){return uiText("analysis.block.ocr.text","Read text");},get 'predicate.text'(){return uiText("analysis.block.predicate.text","Check text condition");},get 'attribute.phrase'(){return uiText("analysis.block.attribute.phrase","Rank free-text candidates");},get 'attribute.clip'(){return uiText("analysis.block.attribute.clip","Check target attributes");},get 'match.parent'(){return uiText("analysis.block.match.parent","Match conditions on the same target");},get 'objects.filter'(){return uiText("analysis.block.objects.filter","Select matching targets");},get 'aggregate.count'(){return uiText("analysis.request.count","Count");},get 'output.answer'(){return uiText("analysis.block.output.answer","Summarize results");},get 'output.matches'(){return uiText("analysis.block.output.matches","Summarize condition matches");}};
  const reasons = {get needs_confirmation(){return uiText("analysis.reason.needs_confirmation","A person or a model must check whether this condition applies.");},get policy_person_phrase_disabled(){return uiText("analysis.reason.policy_person_phrase_disabled","Free-form conditions about people are off. Enable them in settings after giving the separate consent.");},get person_description_in_concept(){return uiText("analysis.reason.person_description_in_concept","Use person as the target, and put descriptions such as age or posture in conditions.");},get person_targets_in_object_plan(){return uiText("analysis.reason.person_targets_in_object_plan","The detected target appears to be a person. Make a new request with person as the target.");},get selection_not_found(){return uiText("analysis.reason.selection_not_found","The selected target could not be found again in that scene.");},get observations_disagree(){return uiText("analysis.reason.observations_disagree","Observations from different scenes disagree.");},get example_similarity_unsure(){return uiText("analysis.reason.example_similarity_unsure","It is unclear whether the target resembles the reference image.");},get example_weaker_match(){return uiText("analysis.reason.example_weaker_match","Another target is a closer match.");},get unverified_identity(){return uiText("analysis.reason.unverified_identity","The accuracy of this face identification judgment has not been verified. Face identification can be wrong; have a person check it directly.");},get face_not_found(){return uiText("analysis.reason.face_not_found","No face was found.");},get face_too_small(){return uiText("analysis.reason.face_too_small","The face is too small or cropped.");},get identity_unsure(){return uiText("analysis.reason.identity_unsure","It is unclear whether this is the reference person.");},get identity_single_observation(){return uiText("analysis.reason.identity_single_observation","A match in one scene was not enough to confirm the judgment.");},get policy_identity_disabled(){return uiText("analysis.reason.policy_identity_disabled","Enable person identification and give consent in settings before using it.");},get policy_identity_realtime_disabled(){return uiText("analysis.reason.policy_identity_realtime_disabled","Live person identification is off.");},get policy_identity_collected_realtime_disabled(){return uiText("analysis.reason.policy_identity_collected_realtime_disabled","Live identification from collected references is off.");},get plate_not_found(){return uiText("analysis.reason.plate_not_found","No license plate was found.");},get ocr_low_confidence(){return uiText("analysis.reason.ocr_low_confidence","The text could not be read with sufficient confidence.");},get format_mismatch(){return uiText("analysis.reason.format_mismatch","The recognized text has fewer characters than required.");},get majority_vote(){return uiText("analysis.reason.majority_vote","Observations differed; the result was selected by majority vote.");},get insufficient(){return uiText("analysis.reason.insufficient","There is not enough evidence to decide.");},get condition_not_covered(){return uiText("analysis.reason.condition_not_covered","Some requested conditions are missing from the interpretation.");},get occluded(){return uiText("analysis.reason.occluded","The target is occluded.");},get region_missing(){return uiText("analysis.reason.region_missing","The analysis region is missing or too small.");},get parent_ambiguous(){return uiText("analysis.reason.parent_ambiguous","It is unclear which target this text belongs to.");},get text_not_found(){return uiText("analysis.reason.text_not_found","No text was found on this target.");},get text_not_read(){return uiText("analysis.reason.text_not_read","The text on this target was not read.");},get interpretation_incomplete(){return uiText("analysis.reason.interpretation_incomplete","Some parts of the request could not be turned into conditions.");},get model_artifact_missing(){return uiText("analysis.reason.model_artifact_missing","Prepare the analysis engine.");},get model_weights_missing(){return uiText("analysis.reason.model_weights_missing","Prepare the model files.");},get dependency_missing(){return uiText("analysis.reason.dependency_missing","Install the required packages on the server.");},get ocr_model_missing(){return uiText("analysis.reason.ocr_model_missing","Prepare the text recognition model.");},get server_restarted(){return uiText("analysis.reason.server_restarted","The run was interrupted when the server restarted.");},get attribute_unreliable(){return uiText("analysis.reason.attribute_unreliable","Measurements do not support a reliable judgment for this condition.");},get attribute_low_confidence(){return uiText("analysis.reason.attribute_low_confidence","The judgment score is below the threshold.");},get unmeasured(){return uiText("analysis.reason.unmeasured","Not measured: the precision of this attribute judgment has not been verified.");}};
  const attributeNames={get identity(){return uiText("analysis.attribute.identity","Reference person comparison");},get 'top.color'(){return uiText("analysis.attribute.top.color","Top color");},get 'bottom.color'(){return uiText("analysis.attribute.bottom.color","Bottom color");},get 'hair.color'(){return uiText("analysis.attribute.hair.color","Hair color");},get 'headwear.type'(){return uiText("analysis.attribute.headwear.type","Headwear type");},get 'headwear.color'(){return uiText("analysis.attribute.headwear.color","Headwear color");},get 'outerwear.type'(){return uiText("analysis.attribute.outerwear.type","Outerwear type");},get 'outerwear.material'(){return uiText("analysis.attribute.outerwear.material","Outerwear material");},get 'outerwear.color'(){return uiText("analysis.attribute.outerwear.color","Outerwear color");},get eyewear(){return uiText("analysis.attribute.eyewear","Eyewear");},get bag(){return uiText("analysis.attribute.bag","Bag");},get gender(){return uiText("analysis.attribute.gender","Gender expression");},get color(){return uiText("analysis.attribute.color","Color");},get body_type(){return uiText("analysis.attribute.body_type","Vehicle type");},get taxi(){return uiText("analysis.attribute.taxi","Taxi");},get emergency(){return uiText("analysis.attribute.emergency","Emergency vehicle type");}};
  const identityValues={get match(){return uiText("analysis.identity.value.match","Judged a reference-person match");},get 'no match'(){return uiText("analysis.identity.value.no match","Judged not to match the reference person");},get unsure(){return uiText("analysis.truth.unknown","Unknown");}};
  const valueNames={get red(){return uiText("analysis.value.red","Red");},get orange(){return uiText("analysis.value.orange","Orange");},get yellow(){return uiText("analysis.value.yellow","Yellow");},get green(){return uiText("analysis.value.green","Green");},get blue(){return uiText("analysis.value.blue","Blue");},get purple(){return uiText("analysis.value.purple","Purple");},get pink(){return uiText("analysis.value.pink","Pink");},get black(){return uiText("analysis.value.black","Black");},get white(){return uiText("analysis.value.white","White");},get gray(){return uiText("analysis.value.gray","Gray");},get brown(){return uiText("analysis.value.brown","Brown");},get beige(){return uiText("analysis.value.beige","Beige");},get silver(){return uiText("analysis.value.silver","Silver");},get blond(){return uiText("analysis.value.blond","Blond");},get hat(){return uiText("analysis.value.hat","Hat");},get cap(){return uiText("analysis.value.cap","Cap");},get helmet(){return uiText("analysis.value.helmet","Helmet");},get none(){return uiText("analysis.value.none","None");},get jacket(){return uiText("analysis.value.jacket","Jacket");},get coat(){return uiText("analysis.value.coat","Coat");},get shirt(){return uiText("analysis.value.shirt","Shirt");},get 't-shirt'(){return uiText("analysis.value.t-shirt","T-shirt");},get dress(){return uiText("analysis.value.dress","Dress");},get vest(){return uiText("analysis.value.vest","Vest");},get glasses(){return uiText("analysis.attribute.eyewear","Eyewear");},get sunglasses(){return uiText("analysis.value.sunglasses","Sunglasses");},get backpack(){return uiText("analysis.value.backpack","Backpack");},get handbag(){return uiText("analysis.value.handbag","Handbag");},get man(){return uiText("analysis.value.man","Male");},get male(){return uiText("analysis.value.man","Male");},get woman(){return uiText("analysis.value.woman","Female");},get female(){return uiText("analysis.value.woman","Female");},get sedan(){return uiText("analysis.value.sedan","Sedan");},get hatchback(){return uiText("analysis.value.hatchback","Hatchback");},get van(){return uiText("analysis.value.van","Van");},get pickup(){return uiText("analysis.value.pickup","Pickup truck");},get truck(){return uiText("analysis.value.truck","Truck");},get bus(){return uiText("analysis.value.bus","Bus");},get motorcycle(){return uiText("analysis.value.motorcycle","Motorcycle");},get taxi(){return uiText("analysis.value.taxi","Taxi");},get police(){return uiText("analysis.value.police","Police car");},get ambulance(){return uiText("analysis.value.ambulance","Ambulance");},get 'fire truck'(){return uiText("analysis.value.fire truck","Fire truck");},get true(){return uiText("analysis.value.true","Yes");},get false(){return uiText("analysis.value.false","No");}};
  const basicRole = role => !['developer','researcher','api'].includes(role);
  const terminalStates = new Set(['succeeded','failed','cancelled','interrupted']);
  const finiteRange = (value,min,max) => typeof value==='number'&&Number.isFinite(value)&&value>=min&&value<=max;
  const activeStates = new Set(['queued','preparing','running','cancelling']);
  const interpretationWaiting = state => state.connection==='ready'&&state.supported===true&&state.busy===true&&state.phase==='interpreting';
  const needsReviewCheck = (state,draft) => !draft.confirmed&&!photoActionBlock(state,{...draft,confirmed:true},'confirm-task');
  Object.assign(valueNames,{get person(){return uiText("analysis.value.person","Person");},get vehicle(){return uiText("analysis.value.vehicle","Vehicle");},get car(){return uiText("analysis.value.car","Passenger car");},get dog(){return uiText("analysis.value.dog","Dog");},get cat(){return uiText("analysis.value.cat","Cat");},get bottle(){return uiText("analysis.value.bottle","Bottle");},get cup(){return uiText("analysis.value.cup","Cup");},get license_plate(){return uiText("analysis.value.license_plate","License plate");},get 'license plate'(){return uiText("analysis.value.license_plate","License plate");},get text(){return uiText("analysis.value.text","Text line");},get sign(){return uiText("analysis.value.sign","Sign");},get beanie(){return uiText("analysis.value.beanie","Beanie");},get 'knit cap'(){return uiText("analysis.value.knit cap","Knit cap");},get 'brimmed hat'(){return uiText("analysis.value.brimmed hat","Brimmed hat");},get 'bucket hat'(){return uiText("analysis.value.bucket hat","Bucket hat");},get leather(){return uiText("analysis.value.leather","Leather");},get denim(){return uiText("analysis.value.denim","Denim");},get puffer(){return uiText("analysis.value.puffer","Puffer");},get fleece(){return uiText("analysis.value.fleece","Fleece");},get fabric(){return uiText("analysis.value.fabric","Fabric");}});
  const badge = (text,tone='') => '<span class="pt-badge '+esc(tone)+'">'+esc(copy(text))+'</span>';
  const facts = rows => '<dl class="pt-facts">'+rows.filter(([,value])=>value !== undefined).map(([key,value,preserve,helpId])=>'<dt'+(helpId?' data-help-label data-help-id="'+esc(helpId)+'"':'')+'>'+esc(key)+'</dt><dd'+(preserve?' data-preserve-text':'')+'>'+esc(preserve?display(value):copy(value))+'</dd>').join('')+'</dl>';
  const bullets = values => '<ul>'+arr(values).map(value=>'<li>'+esc(copy(value))+'</li>').join('')+'</ul>';
  const details = (id,title,body) => '<details data-photo-disclosure="'+esc(id)+'" data-preserve-open><summary>'+esc(title)+'</summary>'+body+'</details>';
  const raw = value => '<pre data-preserve-text>'+esc(JSON.stringify(value,null,2))+'</pre>';
  const blockedInfo = (message,selector='',target='',actionLabel=tr("analysis.guard.resolve","Show what to fix")) => ({message,selector,target,actionLabel});
  const blockedAttributes = info => info?.message?' aria-disabled="true" data-blocked-message="'+esc(info.message)+'"'+(info.selector?' data-blocked-selector="'+esc(info.selector)+'"':'')+(info.target?' data-blocked-target="'+esc(info.target)+'"':'')+((info.selector||info.target)?' data-blocked-action-label="'+esc(info.actionLabel)+'"':''):'';
  const button = (action,text,disabled=false,extra='',after='') => '<button type="button" data-photo-action="'+esc(action)+'"'+(disabled?.message?blockedAttributes(disabled):disabled?' disabled':'')+extra+'>'+esc(text)+after+'</button>';
  // An icon-only control carries its whole name in aria-label and the same text as its tooltip.
  const refreshIcon = '<svg class="pt-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M20 12a8 8 0 1 1-2.34-5.66L20 9"/><path d="M20 4v5h-5"/></svg>';
  const iconButton = (action,name,icon,disabled=false,className='') => '<button type="button" class="pt-icon-button'+(className?' '+esc(className):'')+'" data-photo-action="'+esc(action)+'" aria-label="'+esc(name)+'" title="'+esc(name)+'"'+(disabled?.message?blockedAttributes(disabled):disabled?' disabled':'')+'>'+icon+'</button>';
  // Opens the shared in-app viewer (image-viewer.js) on the figure's own picture; the visible words stay in the name.
  const viewLargeIcon = '<span class="iv-open-icon" aria-hidden="true"></span>';
  const viewLarge = name => '<button type="button" class="pt-view-large iv-open" data-image-viewer-open aria-label="'+esc(tr('analysis.evidence.view_large_named',"View larger: {name}",{name}))+'">'+viewLargeIcon+'<span>'+esc(tr('analysis.evidence.view_large',"View larger"))+'</span></button>';
  const preparationItems = new Set(['runtime','detector','attribute_matcher','attribute_verifier','open_detector','plate_detector','ocr','person_reid','llm']);
  const preparationRoutes = new Set(['preparation','task-models','identity','references','settings']);
  function preparationTarget(reason,plan) {
    const node=arr(plan?.nodes).find(n=>n.node_id===reason.node_id);
    const capability=reason.required_capability||node?.block;
    if(reason.code==='device_runtime_missing')return {route:'preparation',item:'runtime'};
    if(capability==='detect.hf')return {route:'task-models'};
    if(capability==='identity.face'||capability==='identity')return {route:'identity'};
    const items={'detect':'detector','detect.open':'open_detector','detect.within':'plate_detector','ocr.text':'ocr','detect.text':'ocr','ocr.output':'ocr','attribute.clip':'attribute_matcher','attribute.phrase':'attribute_matcher','detect.example':'attribute_matcher','attribute.clip.verifier':'attribute_verifier','attribute.verifier':'attribute_verifier','person_reid':'person_reid','track.person_reid':'person_reid'};
    const item=(Object.hasOwn(items,capability)?items[capability]:null)||(preparationItems.has(capability)?capability:null);
    if(item==='llm')return {route:'settings',item};
    return item?{route:'preparation',item}:{route:'preparation'};
  }
  function preparationTargets(state) {
    const readiness=state?.readiness||state?.plan?.readiness;
    if(readiness?.state!=='needs_setup')return [];
    const found=arr(readiness.reasons).map(reason=>preparationTarget(reason||{},state?.plan));
    if(!found.length)found.push({route:'preparation'});
    return [...new Map(found.map(target=>[JSON.stringify(target),target])).values()];
  }
  function preparationTitle(target) {
    const names={runtime:uiText("analysis.prepare.item.runtime","Analysis environment"),detector:uiText("analysis.prepare.item.detector","Base detector"),attribute_matcher:uiText("analysis.prepare.item.attribute_matcher","Attribute model"),attribute_verifier:uiText("analysis.prepare.item.attribute_verifier","Attribute verifier"),open_detector:uiText("analysis.prepare.item.open_detector","Open-vocabulary detector"),plate_detector:uiText("analysis.prepare.item.plate_detector","License plate detector"),ocr:uiText("analysis.block.ocr.text","Read text"),person_reid:uiText("analysis.prepare.item.person_reid","Person tracking model"),llm:uiText("analysis.prepare.item.llm","LLM connection")};
    return target.item?tr('analysis.prepare.item.'+target.item,names[target.item]):tr('analysis.prepare.route.'+target.route,{'preparation':uiText("analysis.run.prepare_link","Analysis preparation"),'task-models':uiText("analysis.prepare.route.task-models","Analysis models"),'identity':uiText("analysis.view.identity","Person comparison"),'references':uiText("analysis.prepare.route.references","References"),'settings':uiText("analysis.prepare.item.llm","LLM connection")}[target.route]);
  }
  function preparationButton(target) {
    return button('open-preparation',tr('analysis.prepare.open_target','Review {target}',{target:preparationTitle(target)}),false,' data-value="'+esc(JSON.stringify(target))+'"');
  }
  function photoConnectionBlock(state,write=true) {
    if(state.connection!=='ready')return blockedInfo(state.connection==='checking'?tr("analysis.guard.wait_connection","Checking the device connection. Try again when it finishes."):tr("analysis.guard.connect","Complete the previous step (device connection) first."),'','#connections',tr("analysis.guard.connect_action","Connect a device"));
    if(state.supported!==true)return blockedInfo(state.supported===false?tr("analysis.guard.server_unsupported","This server does not support this analysis feature. Check its version."):tr("analysis.guard.checking_features","Checking the server’s analysis features. Please wait."),'','#connections',tr("analysis.guard.settings","Connection settings"));
    if(state.busy)return blockedInfo(tr("analysis.guard.busy","A request is in progress. Try again when it finishes."));
    if(write&&state.can_write!==true){
      if(state.mutation_blocker)return blockedInfo(copy(state.mutation_blocker),'','#connections',tr("analysis.guard.settings","Connection settings"));
      // The action names the fix: Device connection opens with its permission step in view, which reconnects this
      // device with the permission or opens the connection options.
      return blockedInfo(tr("analysis.guard.permission","This connection cannot send analysis requests. Reconnect this device on the Device connection page to get permission."),'','#connections',tr("analysis.guard.permission_action","Get permission"));
    }
    return null;
  }
  function photoRequestBlock(state,draft,kind) {
    if(!state.input)return blockedInfo(tr("analysis.guard.input","Choose a photo, video, or live input before continuing."),'#photo-input','#photo-tasks',tr("analysis.guard.input_action","Choose input"));
    if(kind==='text'){
      if(!draft.requestText.trim())return blockedInfo(tr("analysis.guard.request","Enter a target or describe the task."),'#photo-request-text','',tr("analysis.guard.request_action","Write request"));
      const support=interpretationProfiles(state.capabilities);
      if(!support.profiles.includes(draft.llmProfile)||!support.available[draft.llmProfile])return {...blockedInfo(tr("analysis.guard.llm","This LLM is unavailable. Set it up or choose another interpretation method."),'','#settings',tr("analysis.guard.llm_settings","LLM settings")),profileUnavailable:true};
    }
    if(kind==='form'){
      if(draft.kind==='reading'&&!readingSupported(state))return blockedInfo(tr("analysis.guard.reading_input","Text reading is unavailable for this input. Check the input type and server features."),'#photo-input');
      if(draft.kind==='attributes'&&!attributeFormValid(draft,state.capabilities))return blockedInfo(draft.attributeTarget==='object'&&!objectNounValid(draft.objectNoun,state.capabilities)?tr("analysis.guard.object_noun","Enter a supported object name."):tr("analysis.guard.attributes","Choose an attribute, value, and comparison for every condition."),'#photo-request');
      if(draft.kind==='plate'&&!draft.plateText.trim())return blockedInfo(tr("analysis.guard.plate_text","Enter the letters or numbers to find on license plates."),'#photo-plate-text','',tr("analysis.guard.text_action","Enter text"));
      if(isVideoInput(state.input)&&!['attributes','plate','reading'].includes(draft.kind)&&!videoTargetValid(draft.videoTarget,state.capabilities))return blockedInfo(tr("analysis.guard.video_target","Enter a supported English object name and check the available models."),'#photo-video-target');
    }
    return null;
  }
  function photoActionBlock(state,draft,name,value='',planOverrides={}) {
    if(name==='compose-step'){
      if(value==='input')return null;
      if(!state.input)return blockedInfo(tr("analysis.guard.compose_input","Complete input selection first. Choose a photo, video, or live input."),'#photo-input','',tr("analysis.guard.input_action","Choose input"));
      if(['confirm','plan','execute'].includes(value)&&!state.task)return blockedInfo(tr("analysis.guard.compose_request","Complete request entry first. Enter and interpret your request."),'#photo-request','',tr("analysis.guard.request_action","Write request"));
      if(value==='execute'&&!state.plan)return blockedInfo(tr("analysis.guard.compose_review","Review the interpreted request and create a plan first."),'#photo-confirm','',tr("analysis.guard.review_action","Review interpretation"));
      return null;
    }
    const readActions=new Set(['session-sources','sessions-list','session-refresh','session-recover','session-acknowledge','quick-refresh','quick-history','quick-recover']);
    const writeActions=new Set(['clarification-resubmit','choose-image','choose-input','server-path','input-path','submit-text','submit-form','clarification-submit','confirm-task','confirm-plan','start-run','session-start','screen-region','session-preview','session-capture','session-reference','session-clip','session-live','quick-quote','quick-start','reset']);
    if(!readActions.has(name)&&!writeActions.has(name))return null;
    const transport=photoConnectionBlock(state,!readActions.has(name));if(transport)return transport;
    if(readActions.has(name))return null;
    if(['confirm-task','confirm-plan','start-run','session-start','screen-region','quick-start','reset'].includes(name)&&(state.pending_command||state.pending_session_command))return blockedInfo(tr("analysis.guard.previous_pending","The previous request result is still unknown. Check ongoing work first."),'','#activity',tr("analysis.guard.receipt_action","Check request result"));
    if(['confirm-task','confirm-plan','start-run','reset'].includes(name)&&activeStates.has(state.run?.state))return blockedInfo(state.run.state==='cancelling'?tr("analysis.guard.stop_pending","Analysis is stopping. Wait until it stops."):tr("analysis.guard.run_active","Analysis is running. Finish or stop it first."),'','#activity',tr("analysis.guard.activity_action","View ongoing work"));
    if(['server-path','input-path'].includes(name)&&!draft.serverPath.trim())return blockedInfo(tr("analysis.guard.server_path","Enter a file path on the server PC."),'#photo-server-path','',tr("analysis.guard.path_action","Enter a file path"));
    if(name==='submit-text'||name==='submit-form')return photoRequestBlock(state,draft,name==='submit-text'?'text':'form');
    if(name==='clarification-submit'&&(draft.clarificationStale||draft.requestText.trim()&&draft.requestText.trim()!==state.request_text?.trim()))return blockedInfo(tr('analysis.guard.request_changed',"The request changed. Return to request entry and interpret it again."),'#photo-request');
    if(name==='clarification-submit'&&(state.clarification_resubmit_required||!state.clarification||!draft.clarificationReply.trim()&&!draft.clarificationOption))return blockedInfo(tr("analysis.guard.clarification","Enter or select an additional explanation."),'#photo-clarification-reply','',tr("analysis.guard.clarification_action","Add an explanation"));
    if(['confirm-task','confirm-plan','start-run'].includes(name)){
      // A current-scene plan takes its frame from its own capture session, so that capture must be on. It comes first:
      // when the capture is off, confirming the request or the plan again cannot help.
      const frameSource=arr(state.plan?.nodes).find(n=>n.block==='source.session_frame'),planSession=frameSource?.params?.session_id;
      const otherSession=typeof planSession==='string'&&typeof state.session?.session_id==='string'&&planSession!==state.session.session_id;
      if(name==='start-run'&&frameSource&&(otherSession||state.session?.state!=='active')){
        // The reason names what helps: a stalled capture is still on (waiting may be enough); another capture is selected while
        // this plan's own one is still listed as on (select it again); otherwise the capture is off, failed or missing.
        if(!otherSession&&state.session?.state==='stalled')return blockedInfo(tr('analysis.rerun.capture_stalled',"The capture is not receiving new frames. Wait, or check the capture."));
        if(otherSession&&arr(state.sessions).some(row=>row?.session_id===planSession&&['active','stalled'].includes(row.state)))return blockedInfo(tr('analysis.rerun.capture_other',"Select the capture this analysis uses."));
        return blockedInfo(tr('analysis.rerun.capture_off',"The capture this analysis uses is not on. Start the capture and make a new analysis from it."));
      }
      if(!state.input)return blockedInfo(tr("analysis.guard.previous_input","Complete input selection first."),'#photo-input');
      if(!state.task||draft.changed)return blockedInfo(draft.changed?tr("analysis.guard.request_changed","The request changed. Return to request entry and interpret it again."):tr("analysis.guard.compose_request","Complete request entry first. Enter and interpret your request."),'#photo-request','',tr("analysis.request.interpret","Interpret request"));
      if(name==='confirm-task'&&!draft.confirmed)return blockedInfo(tr("analysis.guard.task_unconfirmed","Read the interpreted objects, conditions, and execution constraints, then select the confirmation checkbox."),'#photo-confirm-task','',tr("analysis.prepare.review_request","Review request"));
      if(name!=='confirm-task'&&(!state.task_confirmed||draft.warningReviewRequired))return blockedInfo(tr("analysis.guard.task_review","Review objects, conditions, and execution constraints, then create a plan."),'#photo-confirm','',tr("analysis.guard.review_action","Review interpretation"));
      if(name!=='confirm-task'&&!state.plan)return blockedInfo(tr("analysis.guard.plan_missing","No plan yet. Create one after reviewing the interpreted request."),'#photo-confirm');
      if(name!=='confirm-task'&&Object.keys(planOverrides).length)return blockedInfo(tr("analysis.guard.plan_edits","The plan has unapplied edits. Apply or discard them first."),'#photo-plan','',tr("analysis.guard.plan_settings_action","Check plan settings"));
      if(name!=='confirm-task'&&state.plan?.readiness?.state!=='ready'){
        const missing=arr(state.plan?.readiness?.reasons||state.readiness?.reasons).find(r=>r.message||reasons[r.code]);
        if(['unsupported','needs_clarification'].includes(state.plan?.readiness?.state))return blockedInfo(tr("analysis.guard.unsupported_plan","This plan cannot start analysis.")+(missing?' '+copy(missing.message||reasons[missing.code]):tr("analysis.guard.check_support"," Check the supported request scope.")),'#photo-request','',tr("analysis.prepare.review_request","Review request"));
        return blockedInfo(tr("analysis.guard.prepare","Analysis preparation is required.")+(missing?' '+copy(missing.message||reasons[missing.code]):tr("analysis.guard.prepare_details"," Check required models and supported features.")),'','#preparation',tr("analysis.run.prepare","Prepare analysis"));
      }
      if(name==='start-run'&&state.plan_confirmed===false)return blockedInfo(tr("analysis.guard.plan_unconfirmed","Review models and blocks, then confirm this plan version."),'#photo-plan','',tr("workbench.next_plan_action","Review plan"));
    }
    if(['session-start','screen-region'].includes(name)){
      if(['starting','active','stalled'].includes(state.session?.state))return blockedInfo(tr("analysis.guard.capture_active","Capture is already on. Stop it before changing the input."),'','#activity',tr("analysis.guard.capture_action","View capture status"));
      if(!state.session_sources)return blockedInfo(tr("analysis.guard.sources","Load available screens and cameras first."),'.pt-session-panel');
      if(draft.sessionKind==='screen'&&state.session_sources.screen?.available===false)return blockedInfo(tr('analysis.session.no_server_screen',"The server has no screen available for capture.")+' '+tr('analysis.session.no_server_screen_help',"Check that a display is available on the server, or capture this PC’s screen instead."),'.pt-capture-unavailable');
      if(draft.sessionKind==='camera'){
        const stream=cameraStreams(state).find(row=>row.source_id===draft.sessionDevice);
        if(stream?.in_use)return blockedInfo(tr('analysis.session.stream_in_use',"Another analysis is using this input. Stop its session or device search, then refresh the input list."),'.pt-session-panel');
        if(!stream&&!arr(state.session_sources.camera?.devices).some(d=>String(typeof d==='object'?d.device??d.index??d.path:d)===draft.sessionDevice))return blockedInfo(tr("analysis.guard.camera","Select a camera to capture."),'.pt-session-panel');
      }
      if(draft.sessionKind==='screen'&&draft.screenMode==='window'&&!arr(state.session_sources.screen?.windows).some(w=>w.window_id===draft.sessionWindow))return blockedInfo(tr("analysis.guard.window","Select a window to capture."),'.pt-session-panel');
      if(!draft.captureConsent)return blockedInfo(tr("analysis.guard.capture_consent","Check what will be captured and select the consent checkbox."),'#photo-capture-consent','',tr("analysis.guard.capture_consent_action","Review capture consent"));
      if(name==='session-start'&&!sessionStartBody(state,draft))return blockedInfo(tr("analysis.guard.capture_settings","Check the capture region, frame rate, and buffer duration."),'.pt-session-panel');
    }
    if(['session-preview','session-capture','session-reference','session-clip','session-live'].includes(name)){
      if(state.session?.state!=='active')return blockedInfo(tr("analysis.guard.capture_first_frame","Prepare live input first. Start capture and wait for the first frame."),'#photo-input');
      if(name==='session-clip'&&(!finiteRange(state.session.buffer_s,1,600)||!finiteRange(Number(draft.sessionClip),1,state.session.buffer_s)))return blockedInfo(tr("analysis.guard.clip_range","Choose a duration within the recent-frame buffer."),'#photo-session-clip');
      if(name==='session-live'&&!finiteRange(Number(draft.sessionDuration),5,600))return blockedInfo(tr("analysis.guard.duration_range","Enter an observation duration from 5 to 600 seconds."),'#photo-session-duration');
    }
    if(name==='quick-quote'&&(!state.input||!draft.quickText.trim()))return !state.input?photoRequestBlock(state,draft,'input'):blockedInfo(tr("analysis.guard.quick_text","Enter a question for the external LLM."),'#photo-quick-text');
    if(name==='quick-start'){
      if(['running','queued'].includes(state.quick_answer?.state))return blockedInfo(tr("analysis.guard.quick_active","The external LLM is answering. Wait before sending another question."));
      if(!quickQuoteBound(state,draft))return blockedInfo(tr("analysis.guard.quick_quote","Review the current input, question, and estimated cost first."),'.pt-quick-answer');
      if(!draft.quickConsent)return blockedInfo(tr("analysis.guard.quick_consent","Review the data to send and agree before contacting the external LLM."),'#photo-quick-consent','',tr("analysis.guard.quick_consent_action","Review transfer consent"));
    }
    return null;
  }
  function reason(item,role='developer') {
    const code=typeof item?.reason_code==='string'?item.reason_code:typeof item?.code==='string'?item.code:null;
    const original=typeof item?.reason==='string'&&item.reason?item.reason:typeof item?.message==='string'&&item.message?item.message:null;
    if(!code&&!original)return '';
    const known=code!==null&&Object.hasOwn(reasons,code);
    const shown=known?tr('analysis.reason.'+code,reasons[code]):original||tr('analysis.detail.no_reason',"No decision reason");
    // Presentation never depends on equality with a translated server sentence.
    // Preserve its exact text in the same folded detail in every UI language.
    const heading='<p class="pt-reason"'+(!known&&original?' data-preserve-text':'')+'>'+esc(shown)+(!basicRole(role)&&code?' <code>'+esc(code)+'</code>':'')+'</p>';
    return heading+(code?details('reason-'+code,tr('analysis.detail.reason',"Decision details"),
      '<dl class="pt-facts"><dt>'+esc(tr('analysis.ready.reason_code',"Reason code"))+'</dt><dd>'+esc(code)+'</dd>'
      +(known&&original?'<dt>'+esc(tr('analysis.detail.server_description',"Server description"))+'</dt><dd data-preserve-text>'+esc(original)+'</dd>':'')+'</dl>'):'');
  }
  const refKey = ref => ref && typeof ref.input_id === 'string' && Number.isInteger(ref.frame_index) && typeof ref.object_id === 'string' ? JSON.stringify([ref.input_id,ref.frame_index,ref.object_id]) : null;
  const equalRef = (a,b) => refKey(a) !== null && refKey(a) === refKey(b);
  const planIsVideo = plan => arr(plan?.nodes).some(n=>['source.video','source.session'].includes(n.block));
  const currentDetector = plan => arr(plan?.nodes).find(n=>['detect','detect.open','detect.hf','detect.example','track.video'].includes(n.block));
  const detectorKind = node => node?.block==='track.video'?node.params?.detector:({'detect':'coco','detect.open':'open','detect.hf':'hf','detect.example':'example'}[node?.block]||null);
  const currentFrameRun = state => arr(state.plan?.nodes).some(n=>n.block==='source.session_frame');
  // The plan of the run on screen: a loaded plan with another id or revision never describes this run.
  const runPlan = state => {
    const plan=state.plan,run=state.run;
    if(!plan||!run)return null;
    if(typeof run.plan_id==='string'&&typeof plan.plan_id==='string'&&run.plan_id!==plan.plan_id)return null;
    if(Number.isInteger(run.plan_revision)&&Number.isInteger(plan.plan_revision)&&run.plan_revision!==plan.plan_revision)return null;
    return plan;
  };
  // How a live-input run answers: one scene analyzed once, or a timed watch answered once at the end.
  const runMode = state => {
    const nodes=arr(runPlan(state)?.nodes);
    if(nodes.some(n=>n.block==='source.session_frame'))return {kind:'frame'};
    const watch=nodes.find(n=>n.block==='source.session'),seconds=Number(watch?.params?.duration_s);
    return watch?{kind:'watch',seconds:Number.isFinite(seconds)&&seconds>0?Math.round(seconds):null}:null;
  };
  const readingRun = state => {
    const role = state.task?.output?.role_id;
    return arr(state.plan?.nodes).some(node=>node.block==='detect.text'
      ? typeof node.params?.role_id === 'string' && node.params.role_id.trim().length > 0
      : node.block==='detect.within' && typeof role === 'string' && role.trim().length > 0 && node.params?.role_id === role);
  };
  const videoRun = state => !currentFrameRun(state)&&(isVideoInput(state.input)||planIsVideo(state.plan)||arr(state.run?.result?.data?.items).some(i=>i.kind==='count'&&i.scope==='unique_tracks'||i.kind==='detection'&&i.track_ref));
  const videoScope = state => JSON.stringify([state.server_instance_id,state.run?.run_id,arr(state.run?.input_ids)]);
  const trackKey = ref => ref&&typeof ref.input_id==='string'&&typeof ref.session_id==='string'&&typeof ref.track_id==='string'&&ref.track_id?JSON.stringify([ref.input_id,ref.session_id,ref.track_id]):null;
  const isVideoInput = input => ['video','camera','screen'].includes(input?.kind);
  const countLabel = (scope,sameIdentity=false) => scope==='appearances'?(sameIdentity?tr("analysis.count.identity_appearances","Appearances classified as the reference person"):tr("analysis.count.appearances","Appearances")):scope==='unique_tracks'?(sameIdentity?tr("analysis.count.identity_tracks","Objects classified as the reference person"):tr("analysis.count.tracks","Distinct tracks")):tr("analysis.count.frame","Count in one frame");
  const timeText = value => Number.isFinite(value)&&value>=0 ? tr("analysis.detail.seconds","{seconds}s",{seconds:value.toFixed(2)}) : tr("analysis.detail.no_information","No information");
  function timelineFor(state) {
    const t=state.timeline,run=state.run;
    return t&&run&&t.run_id===run.run_id&&t.session_id===run.run_id&&arr(run.input_ids).includes(t.input_id)?t:null;
  }
  function timelineTrackValid(state,track) {
    const t=timelineFor(state);
    return !!t&&!!trackKey(track?.track_ref)&&track.track_ref.input_id===t.input_id&&track.track_ref.session_id===t.session_id&&typeof track.object_id==='string';
  }
  function segmentValid(segment) {
    return segment&&Number.isFinite(segment.start_s)&&segment.start_s>=0&&Number.isFinite(segment.end_s)&&segment.end_s>=segment.start_s&&Number.isInteger(segment.frame_index)&&segment.frame_index>=0&&Number.isFinite(segment.pts_s)&&segment.pts_s>=segment.start_s&&segment.pts_s<=segment.end_s&&Array.isArray(segment.bbox)&&segment.bbox.length===4&&segment.bbox.every(Number.isFinite)&&segment.bbox[0]>=0&&segment.bbox[1]>=0&&segment.bbox[2]>segment.bbox[0]&&segment.bbox[3]>segment.bbox[1]&&typeof segment.evidence_id==='string';
  }
  function timelineEvidenceBound(state,evidence) {
    const t=timelineFor(state);
    if(!t||!evidence||evidence.kind!=='overlay'||evidence.input_id!==t.input_id||evidence.track_ref?.session_id!==t.session_id||evidence.track_ref?.input_id!==t.input_id)return false;
    return arr(t.tracks).filter(track=>timelineTrackValid(state,track)&&trackKey(track.track_ref)===trackKey(evidence.track_ref)).some(track=>arr(track.segments).some(segment=>segmentValid(segment)&&segment.evidence_id===evidence.evidence_id&&segment.frame_index===evidence.frame_index&&segment.pts_s===evidence.pts_s&&JSON.stringify(segment.bbox)===JSON.stringify(evidence.bbox)&&(!evidence.object_ref||evidence.object_ref.input_id===t.input_id&&evidence.object_ref.frame_index===segment.frame_index&&evidence.object_ref.object_id===track.object_id)&&Number.isInteger(evidence.frame_size?.width)&&Number.isInteger(evidence.frame_size?.height)&&segment.bbox[2]<=evidence.frame_size.width&&segment.bbox[3]<=evidence.frame_size.height));
  }
  function validProgress(state) {
    const run=state.run;
    return arr(state.events).concat(state.progress?[state.progress]:[]).filter(e=>e.type==='progress'&&e.unit==='samples'&&Number.isSafeInteger(e.seq)&&e.seq>=0&&e.session_id===run?.run_id&&arr(run?.input_ids).includes(e.input_id)&&Number.isSafeInteger(e.done)&&e.done>=0&&(e.total===null||Number.isSafeInteger(e.total)&&e.total>0&&e.done<=e.total)).sort((a,b)=>a.seq-b.seq).at(-1);
  }
  function renderProcessed(state) {
    const p=timelineFor(state)?.processed;
    if(!p)return '';
    const stopped={max_samples:tr("analysis.processed.max_samples","Maximum sampled frames reached"),max_tracks:tr("analysis.processed.max_tracks","Track limit reached"),session_stalled:tr("analysis.processed.stalled","Input interrupted"),session_stopped:tr("analysis.processed.stopped","Capture session ended")};
    return '<aside class="'+(p.complete===false?'pt-unknown':'pt-processed')+'" aria-label="'+esc(tr('analysis.processed.label',"Actual processing range"))+'">'+(p.complete===false?'<strong>'+esc(tr("analysis.processed.partial","Partial result processed only through {time}.",{time:timeText(p.last_pts_s)}))+'</strong>':('<strong>'+esc(tr("analysis.processed.label","Actual processing range"))+'</strong>'))+facts([[tr("analysis.processed.first","Start time"),timeText(p.first_pts_s)],[tr("analysis.processed.last","Last processed time"),timeText(p.last_pts_s)],[tr("analysis.processed.samples","Sampled frames processed"),p.samples],[tr("analysis.processed.frames","Source frames processed"),p.frames_read],[tr("analysis.plan.sample_fps","Target sample rate (frames/second)"),p.target_fps,false,"analysis.plan.sample_fps"],[tr("analysis.processed.actual_fps","Actual sample rate (frames/second)"),p.effective_fps],[tr("analysis.processed.reason","Stop reason"),p.stopped?stopped[p.stopped]||p.stopped:undefined]])+('<p class="pt-muted">'+esc(tr("analysis.processed.note","Scenes outside this range were not analyzed."))+'</p></aside>');
  }
  function renderTimeline(state,page=0) {
    const t=timelineFor(state);if(!t)return '';
    const tracks=arr(t.tracks).filter(track=>timelineTrackValid(state,track)).slice(0,2000),pages=Math.max(1,Math.ceil(tracks.length/24)),current=Math.min(Math.max(0,page),pages-1),start=current*24;
    const extent=tracks.reduce((max,track)=>arr(track.segments).slice(0,64).filter(segmentValid).reduce((last,s)=>Math.max(last,s.end_s),max),Math.max(Number.isFinite(t.duration_s)?t.duration_s:0,Number.isFinite(t.processed?.last_pts_s)?t.processed.last_pts_s:0,1));
    const boundIds=new Set(arr(state.evidence).filter(e=>eligibleEvidence(state,e)).map(e=>e.evidence_id));
    const bars=(segments,id)=>'<svg class="pt-time-axis" viewBox="0 0 1000 40" preserveAspectRatio="none" role="group" aria-label="'+esc(tr("analysis.timeline.track_label","Appearance intervals for {id}",{id}))+'">'+arr(segments).filter(segmentValid).slice(0,64).map((s,index)=>{const evidence=arr(state.evidence).find(e=>e.evidence_id===s.evidence_id),eligible=boundIds.has(evidence?.evidence_id),title=tr("analysis.timeline.segment_label","Interval {number}: {start} to {end}{action}",{number:index+1,start:timeText(s.start_s),end:timeText(s.end_s),action:eligible?tr('analysis.timeline.open_evidence',", open evidence image"):tr('analysis.timeline.load_evidence',", load the evidence list first")});return '<g'+(eligible?' data-photo-action="load-evidence" data-value="'+esc(s.evidence_id)+'" tabindex="0" role="button"':' role="img"')+' aria-label="'+esc(title)+'"><title>'+esc(title)+'</title><rect class="pt-time-bar'+(eligible?'':' unavailable')+'" x="'+Math.min(1000,s.start_s/extent*1000).toFixed(3)+'" y="6" width="'+Math.max(3.5,Math.min(1000,(s.end_s-s.start_s)/extent*1000)).toFixed(3)+'" height="28" rx="4"></rect></g>';}).join('')+'</svg>';
    const cuts=arr(t.scene_cuts).filter(s=>Number.isFinite(s)&&s>=0&&s<=extent);
    let html=('<section class="pt-timeline" aria-label="'+esc(tr("analysis.timeline.label","Video appearance timeline"))+'"><h3 data-help-label>'+esc(tr("analysis.timeline.heading","Appearance timeline"))+'</h3><p>'+esc(tr("analysis.timeline.note","Bars show appearance intervals recorded by the server. Evidence images load only when you select an interval or button."))+'</p>')+renderProcessed(state)+facts([[tr("analysis.timeline.range","Time range"),tr("analysis.timeline.range_value","0s–{last}",{last:timeText(extent)})],[tr("analysis.timeline.link","Track linking"),t.link==='appearance'?tr("analysis.timeline.appearance_link","Link by appearance"):t.link],[tr("analysis.plan.appearance_gap","Appearance interval gap (seconds)"),t.appearance_gap_s],[tr("analysis.timeline.cuts","Scene cuts"),tr("analysis.timeline.cut_count","{count}",{count:cuts.length})],[tr("analysis.timeline.monochrome","Monochrome video"),t.monochrome===true?tr("analysis.timeline.monochrome_limit","Monochrome: appearance linking is limited"):t.monochrome===false?tr("analysis.timeline.color","Color"):undefined]])+(t.selection?.matched===false?('<p class="pt-unknown">'+esc(tr("analysis.timeline.no_match","The selected object was not found again. Other objects are not treated as the same object."))+'</p>'):'');
    if(cuts.length)html+='<p class="pt-muted">'+esc(tr("analysis.timeline.cut_times","Scene cut times:"))+' '+esc(cuts.slice(0,64).map(timeText).join(', '))+(cuts.length>64?tr("analysis.timeline.more_cuts"," and {count} more",{count:cuts.length-64}):'')+'</p>';
    if(t.identity){const identity=arr(t.identity.segments).filter(s=>Number.isFinite(s.start_s)&&s.start_s>=0&&Number.isFinite(s.end_s)&&s.end_s>=s.start_s&&arr(s.tracks).every(id=>tracks.some(track=>track.track_ref.track_id===id)));html+=('<aside class="pt-identity-summary"><h4>'+esc(tr("analysis.timeline.identity","Intervals classified as the reference person"))+'</h4><p class="pt-unknown">'+esc(tr("analysis.timeline.identity_note","Face identification can be wrong. Do not use this result alone to disadvantage someone. These intervals join track fragments over time and do not establish identity."))+'</p>')+facts([[tr("analysis.timeline.joined","Joined intervals"),identity.length],[tr("analysis.timeline.visible","Visible time (seconds)"),t.identity.visible_s]])+'<ol>'+identity.slice(0,64).map(s=>'<li>'+esc(timeText(s.start_s))+' ~ '+esc(timeText(s.end_s))+'</li>').join('')+'</ol></aside>';}
    html+='<p>'+esc(tr("analysis.tracks.range","Tracks {first}–{last} of {total}",{total:tracks.length,first:tracks.length?start+1:0,last:Math.min(start+24,tracks.length)}))+'</p>';
    const visible=tracks.slice(start,start+24),ordered=[...visible.filter(tr=>tr.match==='unknown'),...visible.filter(tr=>tr.match!=='unknown')];
    html+='<div class="pt-timeline-tracks">'+ordered.map(track=>'<article class="pt-timeline-track'+(track.selected?' selected':'')+(track.match==='unknown'?' unsure':'')+'" data-timeline-track="'+esc(trackKey(track.track_ref))+'"><h4>'+esc(tr("analysis.tracks.title","Track {id}",{id:track.track_ref.track_id}))+': '+esc(label(valueNames,track.label))+'</h4>'+badge(track.selected?tr("analysis.plan.selection","Selected object"):label(truthLabels,track.match),track.selected?'current':'pt-verdict '+(track.match==='true'?'success':track.match==='unknown'?'attention':track.match==='false'?'negative':''))+(track.match==='unknown'?('<p class="pt-unknown">'+esc(tr("analysis.timeline.unknown","This fragment is undecided. Check object results for reasons such as a missing or small face, or only one observation."))+'</p>'):'')+bars(track.segments,track.track_ref.track_id)+facts([[tr("analysis.timeline.first","First seen"),timeText(track.first_s)],[tr("analysis.timeline.last","Last seen"),timeText(track.last_s)],[tr("analysis.timeline.visible","Visible time (seconds)"),track.visible_s],[tr("analysis.timeline.frames","Observed frames"),track.frames_seen],[tr("analysis.timeline.fragments","Merged track fragments"),track.fragments]])+'<ol class="pt-segment-list">'+arr(track.segments).filter(segmentValid).slice(0,64).map(s=>{const e=arr(state.evidence).find(item=>item.evidence_id===s.evidence_id);return '<li>'+esc(timeText(s.start_s))+' ~ '+esc(timeText(s.end_s))+(e&&boundIds.has(e.evidence_id)?renderImage(state,e,true):('<p class="pt-muted">'+esc(tr("analysis.timeline.no_evidence","The evidence list for this interval has not loaded yet."))+'</p>'))+'</li>';}).join('')+'</ol></article>').join('')+'</div><div class="pt-button-row">'+button('video-page',tr("analysis.tracks.previous","Previous tracks"),current===0,' data-value="'+esc(JSON.stringify({scope:videoScope(state),page:current-1}))+'"')+button('video-page',tr("analysis.tracks.next","Next tracks"),current===pages-1,' data-value="'+esc(JSON.stringify({scope:videoScope(state),page:current+1}))+'"')+'</div>';
    const events=arr(t.events).filter(e=>['appeared','disappeared','reappeared'].includes(e.type)&&Number.isFinite(e.pts_s)&&e.pts_s>=0&&tracks.some(track=>trackKey(track.track_ref)===trackKey(e.track_ref))).sort((a,b)=>a.pts_s-b.pts_s);
    html+=details('timeline-events',tr("analysis.timeline.events_count","Appearance events in time order ({count})",{count:t.events_total??events.length}),'<ol class="pt-events">'+events.slice(0,120).map(e=>'<li>'+esc(timeText(e.pts_s))+': '+esc(tr("analysis.tracks.title","Track {id}",{id:e.track_ref.track_id}))+' '+esc(label({appeared:tr("analysis.timeline.appeared","Appeared"),disappeared:tr("analysis.timeline.disappeared","Disappeared"),reappeared:tr("analysis.timeline.reappeared","Reappeared")},e.type))+(e.at_range_start?tr("analysis.timeline.range_start"," (already visible at processing start)"):'')+'</li>').join('')+'</ol>'+(events.length>120?('<p>'+esc(tr("analysis.timeline.event_limit","Showing the first 120 events. The full record is available in the server result."))+'</p>'):''));
    return html+'</section>';
  }
  function renderEvidencePaging(state) {
    if(!state.run)return '';
    const total=state.evidence_total,loaded=arr(state.evidence).length;
    return '<div class="pt-evidence-paging">'+(Number.isSafeInteger(total)?'<p>'+esc(tr("analysis.evidence.loaded_count","Loaded {loaded} / {total} evidence entries. Open images separately.",{loaded,total}))+'</p>':'')+(state.evidence_next_cursor?button('evidence-more',tr("analysis.evidence.more","Load more evidence entries"),state.busy||state.connection!=='ready'):'')+(videoRun(state)?button('timeline-refresh',tr("analysis.evidence.timeline_refresh","Refresh appearance intervals"),state.busy||state.connection!=='ready'):'')+'</div>';
  }
  function numberedDetections(state) {
    const input=state.input,run=state.run;
    if(!run||input?.kind!=='image'||!input.source||!arr(run.input_ids).includes(input.input_id))return [];
    return arr(run.result?.data?.items).filter(item=>item.kind==='detection'&&refKey(item.object_ref)&&item.object_ref.input_id===input.input_id&&item.object_ref.frame_index>=0&&item.frame_ref?.input_id===item.object_ref.input_id&&item.frame_ref?.frame_index===item.object_ref.frame_index&&!item.parent_ref&&/^.+_[1-9][0-9]*$/.test(item.object_ref.object_id)).slice(0,100);
  }
  function renderCapture(state,draft,blocked) {
    const source=state.input?.source,video=state.input?.kind==='video',captured=state.input?.kind==='image'&&source;
    if(!state.capabilities?.capture&&!captured)return '';
    let html=video?details('video-capture',tr("analysis.capture.video","Capture a video frame"),('<label for="photo-capture-time">'+esc(tr("analysis.capture.time","Capture time (seconds)"))+'</label><input id="photo-capture-time" type="number" data-photo-field="captureTime" min="0" step="0.1" value="')+esc(draft.captureTime)+('"><p class="pt-muted">'+esc(tr("analysis.capture.video_note","Choose a time from the original video or timeline. The frame is imported as an image. This screen does not play the video."))+'</p>')+button('capture-input',tr("analysis.capture.action","Capture the selected time"),blocked)) : '';
    if(captured)html+='<aside class="pt-capture-source">'+badge(tr("analysis.capture.ready","Selected frame captured"))+facts([[tr("analysis.capture.source_kind","Original source type"),source.kind],[tr("analysis.capture.source_time","Original time"),timeText(source.pts_s)],[tr("analysis.capture.source_frame","Original frame number"),source.frame_index]])+('<p>'+esc(tr("analysis.capture.all_note","Ask to find all visible objects, then select an object number in the result to track it in the original video."))+'</p>')+button('capture-find-all',tr("analysis.capture.all","Find all objects in this frame"),blocked)+button('captured-source',tr("analysis.capture.return","Return to the original video or live input"),blocked)+'</aside>';
    const detections=numberedDetections(state);
    if(detections.length)html+=('<section class="pt-numbered-objects" aria-label="'+esc(tr("analysis.capture.choice_label","Objects to select in this frame"))+'"><h3>'+esc(tr("analysis.capture.choice_title","Select object to track"))+'</h3><p>'+esc(tr("analysis.capture.choice_note","Select the number shown in the evidence image. Tracking does not start automatically."))+'</p><div class="pt-button-row">')+detections.map(d=>button('select-object',tr("analysis.capture.object_choice","{number}: {object} (score {score})",{number:d.object_ref.object_id.match(/_([0-9]+)$/)[1],object:label(valueNames,d.label),score:display(d.score)}),blocked,' data-value="'+esc(JSON.stringify({scope:videoScope(state),object_id:d.object_ref.object_id,input_id:d.object_ref.input_id,run_id:state.run.run_id}))+'" aria-pressed="'+(state.task_options?.selection===state.run.run_id+':'+d.object_ref.object_id)+'"')).join('')+('</div><p>'+esc(tr("analysis.capture.next_note","After selecting an object, return to the original input and request tracking or an appearance count."))+'</p></section>');
    return html;
  }
  function captureConsentBinding(state) {
    const record=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
    const sources=state?.session_sources,caps=state?.capabilities?.sessions;
    if(typeof state?.server_instance_id!=='string'||!state.server_instance_id||!record(sources)||!record(caps))return null;
    const screen=sources.screen;
    // Only this field has a translation-independent server code. Legacy and
    // unknown reasons remain in the binding, as do all other source fields.
    const translatedReason=record(screen)&&screen.available===false&&typeof screen.reason==='string'
      &&['wayland','no_display','no_xcb','pillow_unusable'].includes(screen.reason_code)?screen.reason_code:null;
    // The server localizes these documented guidance strings. Source IDs,
    // geometry, availability, limits and every unrecognized field still bind.
    const withoutText=(value,keys)=>{if(!record(value))return value;const result={...value};for(const key of keys)if(typeof result[key]==='string')result[key]='';return result;};
    let stableSources={...withoutText(sources,['storage']),camera:withoutText(sources.camera,['also']),app:withoutText(sources.app,['how','note'])};
    if(record(stableSources.app))stableSources.app={...stableSources.app,ingest:withoutText(stableSources.app.ingest,['note'])};
    // Avoid introducing undefined keys into legacy source documents.
    for(const key of ['camera','app'])if(!Object.hasOwn(sources,key))delete stableSources[key];
    if(record(stableSources.app)&&!Object.hasOwn(sources.app,'ingest'))delete stableSources.app.ingest;
    if(Object.hasOwn(sources,'streams'))stableSources.streams=withoutText(sources.streams,['how']);
    if(translatedReason){const stableScreen={...screen};delete stableScreen.reason;stableSources={...stableSources,screen:stableScreen};}
    // Session capability guidance is translated too. Keep the structure and
    // every operational or unknown value in the binding; mask only strings at
    // the documented presentation paths, without adding missing fields.
    const stableCaps=withoutText(caps,['how','consent','preview','storage']);
    if(Array.isArray(caps.use))stableCaps.use=caps.use.map(value=>typeof value==='string'?'':value);
    if(Object.hasOwn(caps,'camera_streams'))stableCaps.camera_streams=withoutText(caps.camera_streams,['how']);
    if(Object.hasOwn(caps,'app_capture')){
      stableCaps.app_capture=withoutText(caps.app_capture,['how','ingest']);
      if(record(stableCaps.app_capture)&&Object.hasOwn(caps.app_capture,'source')){
        stableCaps.app_capture.source=withoutText(caps.app_capture.source,['label','mode']);
      }
    }
    const seen=new Set();
    const canonical=value=>{
      if(value===null||typeof value==='string'||typeof value==='boolean')return value;
      if(typeof value==='number'&&Number.isFinite(value))return value;
      if(typeof value!=='object'||seen.has(value))throw Error();
      seen.add(value);
      const result=Array.isArray(value)?value.map(canonical):Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])]));
      seen.delete(value);return result;
    };
    try{return JSON.stringify(canonical([state.server_instance_id,stableSources,stableCaps,translatedReason]));}
    catch(_){return null;}
  }
  function cameraStreams(state) {
    if(state.capabilities?.sessions?.camera_streams?.supported!==true||state.session_sources?.streams?.available!==true)return [];
    const items=arr(state.session_sources.streams.items),seen=new Set();
    if(items.length>100)return [];
    for(const row of items){
      if(!row||typeof row!=='object'||Array.isArray(row)||typeof row.source_id!=='string'||!/^stream:[A-Za-z0-9_-]{1,32}$/.test(row.source_id)||row.name!==row.source_id.slice(7)||typeof row.in_use!=='boolean'||seen.has(row.source_id))return [];
      seen.add(row.source_id);
    }
    return items;
  }
  function ownCameraStream(state,sourceId) {
    const session=state.session;
    return !!session?.session_id&&session.kind==='camera'&&['starting','active','stalled'].includes(session.state)
      &&session.source?.device===sourceId&&(!session.server_instance_id||session.server_instance_id===state.server_instance_id);
  }
  function sessionStartBody(state,draft) {
    const sources=state.session_sources,caps=state.capabilities?.sessions;
    if(!caps||!sources||!draft.captureConsent)return null;
    const fps=Number(draft.sessionFps),buffer=Number(draft.sessionBuffer),limits=sources.limits||{};
    if(!Number.isFinite(fps)||fps<(limits.fps?.[0]??1)||fps>(limits.fps?.[1]??10)||!Number.isFinite(buffer)||buffer<(limits.buffer_s?.[0]??2)||buffer>(limits.buffer_s?.[1]??60))return null;
    let kind=draft.sessionKind,source;
    if(kind==='camera'){
      if(String(draft.sessionDevice).startsWith('stream:')){
        const stream=cameraStreams(state).find(row=>row.source_id===draft.sessionDevice);
        if(!stream||stream.in_use)return null;
        source={device:stream.source_id};
      }else{
        const device=arr(sources.camera?.devices).find(d=>String(typeof d==='object'?d.device??d.index??d.path:d)===draft.sessionDevice);
        if(!sources.camera?.available||device===undefined)return null;
        source={device:typeof device==='object'?device.device??device.index??device.path:device};
      }
    }else if(kind==='screen'){
      if(!sources.screen?.available||!arr(sources.screen.modes).includes(draft.screenMode))return null;
      if(draft.screenMode==='full'){
        if(draft.sessionMonitor!=='all'&&!arr(sources.screen.monitors).some(m=>m.name===draft.sessionMonitor))return null;
        source={mode:'full',monitor:draft.sessionMonitor};
      }else if(draft.screenMode==='window'){
        if(!arr(sources.screen.windows).some(w=>w.window_id===draft.sessionWindow))return null;
        source={mode:'window',window_id:draft.sessionWindow};
      }else if(draft.screenMode==='region'){
        const rect=['regionX','regionY','regionW','regionH'].map(key=>Number(draft[key]));
        if(!rect.every(Number.isSafeInteger)||rect[2]<=0||rect[3]<=0)return null;
        const monitors=arr(sources.screen.monitors),left=Math.min(...monitors.map(m=>m.rect?.[0])),top=Math.min(...monitors.map(m=>m.rect?.[1])),right=Math.max(...monitors.map(m=>m.rect?.[0]+m.rect?.[2])),bottom=Math.max(...monitors.map(m=>m.rect?.[1]+m.rect?.[3]));
        if(!monitors.length||rect[0]<left||rect[1]<top||rect[0]+rect[2]>right||rect[1]+rect[3]>bottom)return null;
        source={mode:'region',rect};
      }
    }else return null;
    return {kind,source,fps,buffer_s:buffer,consent:{capture:true}};
  }
  // Which live-capture input is the analysis input now: a clip of recent frames or the live input itself.
  function preparedSessionInput(state) {
    const input=state.input,sess=state.session;
    if(!input||!sess?.session_id)return '';
    if(input.kind==='video'&&input.origin==='session_clip'&&input.source?.session_id===sess.session_id)return 'clip';
    if(['camera','screen'].includes(input.kind)&&input.input_id===sess.input_id&&input.session_id===sess.session_id)return 'live';
    return '';
  }
  function sessionInputChoice(state,draft,action,text) {
    const chosen=preparedSessionInput(state)===(action==='session-clip'?'clip':'live');
    return button(action,text,photoActionBlock(state,draft,action),' class="pt-prepared-choice" aria-pressed="'+chosen+'"',chosen?'<span class="pt-choice-mark" aria-hidden="true">'+esc(tr("analysis.session.selected","Selected"))+'</span>':'');
  }
  function renderSessions(state,draft,blocked,role='developer') {
    if(!state.capabilities?.sessions)return '';
    if(!root.EfantasAppCapture?.render)return renderServerSessions(state,draft,blocked,role);
    const sess=state.session,active=['starting','active','stalled'].includes(sess?.state);
    let html=root.EfantasAppCapture.render(state);
    if(sess){html+=('<section class="pt-session-live" aria-label="'+esc(tr("analysis.session.label","Capture input on the analysis server"))+'"><h4>'+esc(tr("analysis.session.heading","Input received by the analysis server"))+'</h4>')+facts([[tr("analysis.session.state","Status"),label({starting:tr("analysis.session.first_frame","Waiting for the first frame"),active:tr("analysis.session.receiving","Receiving frames"),stalled:tr("analysis.session.waiting","Waiting for new frames"),stopped:tr("analysis.session.stopped","Stopped"),failed:tr("setup.result.failed","Failed")},sess.state)],[tr("analysis.session.recent_frames","Recent buffered frames"),sess.buffered],[tr("analysis.session.actual_fps","Actual capture rate"),sess.fps_actual]])+renderError(state.session_error,role)+'<div class="pt-button-row">'+button('session-refresh',tr("analysis.session.refresh_server","Check server status"),state.busy||state.connection!=='ready')+button('session-stop',tr("analysis.session.stop_server","Stop server capture"),!active||state.busy||state.connection!=='ready'||!!state.pending_session_command)+'</div>';
      if(sess.state==='active'){html+='<div class="pt-button-row">'+button('session-preview',tr("analysis.session.preview_server","View the frame received by the server"),photoActionBlock(state,draft,'session-preview'))+button('session-capture',tr("analysis.session.stage_frame","Prepare analysis from this frame"),photoActionBlock(state,draft,'session-capture'))+button('session-reference',tr("analysis.session.reference_image","Use this frame as a reference image"),photoActionBlock(state,draft,'session-reference'))+('</div><div class="pt-region-fields"><label for="photo-session-clip">'+esc(tr("analysis.session.recent_seconds","How many recent seconds should be analyzed?"))+'<input id="photo-session-clip" type="number" data-photo-field="sessionClip" min="1" max="')+esc(finiteRange(sess.buffer_s,1,600)?sess.buffer_s:15)+'" value="'+esc(draft.sessionClip)+('"></label><label for="photo-session-duration">'+esc(tr("analysis.session.future_seconds","How many seconds should be observed?"))+'<input id="photo-session-duration" type="number" data-photo-field="sessionDuration" min="5" max="600" value="')+esc(draft.sessionDuration)+'"></label></div><div class="pt-button-row">'+sessionInputChoice(state,draft,'session-clip',tr("analysis.session.stage_clip","Prepare a clip from recent frames"))+sessionInputChoice(state,draft,'session-live',tr("analysis.session.stage_live","Prepare live video analysis"))+('</div><p class="pt-muted">'+esc(tr("analysis.session.stage_note","Prepare the input, then write your request. Analysis starts only after you review and run the plan."))+'</p>');
        const image=state.session_preview;if(typeof image==='string'&&/^data:image\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(image)){const alt=tr("analysis.session.preview_alt","Frame actually received by the analysis server");html+='<figure class="pt-session-preview" data-viewer-key="session:preview"><img src="'+esc(image)+('" alt="'+esc(alt)+'" data-image-viewer><figcaption>'+esc(tr("analysis.session.preview_note","This frame was received by the server."))+viewLarge(alt)+'</figcaption></figure>');}
      }html+='</section>';
    }
    return html+details('server-capture-advanced',tr("analysis.session.advanced","Use another device’s camera or screen (advanced)"),renderServerSessions(state,draft,blocked,role));
  }
  function renderServerSessions(state,draft,blocked,role='developer') {
    if(!state.capabilities?.sessions)return '';
    const source=state.session_sources,sess=state.session,sessionActive=['starting','active','stalled'].includes(sess?.state),valid=!!sessionStartBody(state,draft);
    const choice=(name,value,text,unavailable=false,description='')=>button('session-choice',text,blocked||sessionActive||unavailable,' data-value="'+esc(JSON.stringify({name,value}))+'" aria-pressed="'+(draft[name]===String(value))+'"'+(description?' aria-describedby="'+esc(description)+'"':''));
    let html=('<section class="pt-session-panel" aria-label="'+esc(tr("analysis.session.server_label","Live camera or screen analysis"))+'"><h3>'+esc(tr("analysis.session.server_heading","View a camera or screen live"))+'</h3><p class="pt-unknown">'+esc(tr("analysis.session.server_note","Uses the connected server PC’s screen or camera. If it is a different PC, this app’s screen is not captured."))+'</p>')+button('session-sources',tr("analysis.session.sources","Check available screens and cameras"),photoActionBlock(state,draft,'session-sources'))+button('sessions-list',tr("analysis.session.list","List active captures"),photoActionBlock(state,draft,'sessions-list'))+renderError(state.session_error,role)+(state.session_error?.code==='source_invalid'&&Array.isArray(state.session_error?.details?.cameras)?('<p class="pt-unknown">'+esc(tr("analysis.session.invalid_camera","This device does not provide camera frames. Select another camera from the server list and give consent again. Capture will not restart automatically."))+'</p>'):'')+(state.session_uncertain?('<p class="pt-unknown">'+esc(tr("analysis.session.uncertain","The capture-start result is unknown. Check existing sessions in the list. Capture will not restart automatically."))+'</p>'):'')+(arr(state.sessions).length?'<div class="pt-button-row">'+state.sessions.slice(0,24).map(row=>button('session-select',label({active:tr("analysis.session.on","Capture on"),stalled:tr("analysis.session.stalled","Input stalled"),stopped:tr("analysis.session.stopped","Stopped"),starting:tr("analysis.session.starting","Starting")},row.state)+': '+(row.label||row.session_id),state.busy,' data-value="'+esc(row.session_id)+'"')).join('')+'</div>':'');
    if(state.pending_session_command){html+=('<aside class="pt-session-receipt"><h4>'+esc(tr("analysis.session.receipt","Capture command result"))+'</h4><p>')+esc(label({started:tr("analysis.session.command_started","The server is processing the request."),interrupted:tr("analysis.session.command_interrupted","The server stopped before returning a result. Check the current session list.")},state.session_command_status?.state||tr("analysis.session.command_missing","No response received. Check using the command ID.")))+('</p><p>'+esc(tr("analysis.session.command_label","Command ID:"))+' ')+esc(state.pending_session_command.command_id)+'</p>'+button('session-recover',tr("analysis.session.recover","Check result by command ID"),state.busy||state.connection!=='ready')+(state.session_command_status?.state==='interrupted'?button('session-acknowledge',tr("analysis.session.acknowledge","Clear the record after checking the status"),state.busy||state.connection!=='ready'):'')+('<p class="pt-muted">'+esc(tr("analysis.session.recover_note","This check does not start or stop capture."))+'</p></aside>');}
    else if(state.session_command_status?.state==='not_received')html+=('<p class="pt-unknown">'+esc(tr("analysis.session.not_received","The server did not receive the previous capture command. It was not resent automatically. Check the settings before sending a new request."))+'</p>');
    if(source){html+='<div class="pt-button-row">'+arr(state.capabilities.sessions.kinds).map(kind=>choice('sessionKind',kind,kind==='screen'?tr("analysis.session.server_screen","Server PC screen"):tr("analysis.session.server_camera","Server PC camera"))).join('')+'</div>';
      if(draft.sessionKind==='screen')html+=(source.screen?.available?'<div class="pt-button-row">'+arr(source.screen.modes).map(mode=>choice('screenMode',mode,label({full:tr("analysis.session.full","Entire screen"),window:tr("analysis.session.window","One window"),region:tr("analysis.session.region","Screen region")},mode))).join('')+'</div>'+ (draft.screenMode==='full'?'<div class="pt-button-row">'+choice('sessionMonitor','all',tr("analysis.session.all_monitors","All monitors"))+arr(source.screen.monitors).map(m=>choice('sessionMonitor',m.name,m.name+' ('+arr(m.rect).join(', ')+')')).join('')+'</div>':draft.screenMode==='window'?'<div class="pt-button-row">'+arr(source.screen.windows).map(w=>choice('sessionWindow',w.window_id,w.title||w.window_id)).join('')+('</div><p class="pt-muted">'+esc(tr("analysis.session.window_note","Window titles are shown only in this app. Other windows may cover part of the selected capture."))+'</p>'):'' +(state.capabilities.sessions.preview?('<p>'+esc(tr("analysis.session.region_note","Give capture consent below, then drag to select a region on the server screen. Previews load only when requested and are not saved."))+'</p>')+button('screen-region',tr("analysis.session.pick_region","Select a region on the server screen"),photoActionBlock(state,draft,'screen-region')):('<p>'+esc(tr("analysis.session.no_preview","This server has no region preview. Enter coordinates manually."))+'</p>'))+'<div class="pt-region-fields">'+[['regionX',tr("analysis.session.x","Left X")],['regionY',tr("analysis.session.y","Top Y")],['regionW',tr("capture.width","Width")],['regionH',tr("capture.height","Height")]].map(([key,title])=>'<label for="photo-'+key+'">'+title+'<input id="photo-'+key+'" type="number" step="1" data-photo-field="'+key+'" value="'+esc(draft[key])+'"></label>').join('')+'</div>'+facts(arr(source.screen.monitors).map(m=>[tr("analysis.session.monitor_coordinates","{name} coordinates",{name:m.name}),arr(m.rect).join(', ')]))):'');
      if(draft.sessionKind==='camera')html+=source.camera?.available?'<div class="pt-button-row">'+arr(source.camera.devices).map(d=>{const id=typeof d==='object'?d.device??d.index??d.path:d;return choice('sessionDevice',String(id),typeof d==='object'?d.name||d.label||String(id):tr("analysis.session.camera_number","Camera {id}",{id}));}).join('')+'</div>':cameraStreams(state).length?'<p class="pt-muted">'+esc(tr('analysis.session.no_direct_camera',"No camera is connected directly to this server. Choose a camera input from another device below."))+'</p>':('<p class="pt-unknown">'+esc(tr("analysis.session.no_camera","No available camera found on the server."))+'</p>');
      if(draft.sessionKind==='camera'&&state.capabilities.sessions.camera_streams?.supported===true){
        const streams=cameraStreams(state);
        html+='<fieldset class="pt-camera-streams"><legend>'+esc(tr('analysis.session.streams',"Camera inputs from other devices"))+'</legend>'+(streams.length?streams.map(row=>{
          const own=ownCameraStream(state,row.source_id),id='pt-stream-'+row.name+'-status';
          const message=own?tr('analysis.session.stream_own',"This capture session is using this input. Turn capture off before choosing another input."):row.in_use?tr('analysis.session.stream_in_use',"Another analysis is using this input. Stop its session or device search, then refresh the input list."):'';
          return '<div class="pt-stream-option"'+(own?' data-stream-current="true"':'')+'>'+choice('sessionDevice',row.source_id,row.name,row.in_use,message?id:'')+(message?'<p class="pt-muted" id="'+id+'">'+esc(message)+'</p>':'')+'</div>';
        }).join(''):'<p class="pt-muted">'+esc(tr('analysis.session.streams_empty',"No camera-node input is registered. Prepare one in Device connection, then refresh the input list."))+'</p>')+'</fieldset>';
      }
      html+=('<div class="pt-region-fields"><label for="photo-session-fps" data-help-label>'+esc(tr("analysis.session.fps","Capture rate (frames/second)"))+'<input id="photo-session-fps" type="number" data-photo-field="sessionFps" min="')+esc(finiteRange(source.limits?.fps?.[0],1,60)?source.limits.fps[0]:1)+'" max="'+esc(finiteRange(source.limits?.fps?.[1],1,60)?source.limits.fps[1]:10)+'" value="'+esc(draft.sessionFps)+('"></label><label for="photo-session-buffer" data-help-label>'+esc(tr("analysis.session.buffer","Recent-frame buffer (seconds)"))+'<input id="photo-session-buffer" type="number" data-photo-field="sessionBuffer" min="')+esc(finiteRange(source.limits?.buffer_s?.[0],1,600)?source.limits.buffer_s[0]:2)+'" max="'+esc(finiteRange(source.limits?.buffer_s?.[1],1,600)?source.limits.buffer_s[1]:60)+'" value="'+esc(draft.sessionBuffer)+'"></label></div><p class="pt-muted">'+esc(copy(source.storage||''))+'</p><label class="pt-check"><input id="photo-capture-consent" type="checkbox"'+(draft.captureConsent?' checked':'')+(blocked||sessionActive?' disabled':'')+('><span>'+esc(tr("analysis.session.consent","I agree to capture the selected server screen or camera and have checked for sensitive information."))+'</span></label>')+button('session-start',tr("analysis.session.start","Start capture session"),photoActionBlock(state,draft,'session-start'));
    }
    if(draft.sessionKind==='screen'&&source?.screen?.available===false)html+='<aside class="pt-capture-unavailable" role="status"><strong>'+esc(tr('analysis.session.no_server_screen',"The server has no screen available for capture."))+'</strong><p>'+esc(tr('analysis.session.no_server_screen_help',"Check that a display is available on the server, or capture this PC’s screen instead."))+'</p>'+(source.screen.reason||source.screen.why_unavailable?'<p data-preserve-text>'+esc(source.screen.reason||source.screen.why_unavailable)+'</p>':'')+'</aside>';
    if(sess){html+='<aside class="pt-session-live '+(sessionActive?'active':'')+'" role="status">'+badge(sessionActive?tr("analysis.session.active","● Capture on"):sess.state==='stopped'?tr("analysis.session.off","Capture off"):tr("analysis.session.check","Check capture status"),sessionActive?'current':'')+facts([[tr("analysis.session.state","Status"),label({starting:tr("analysis.session.starting","Starting"),active:tr("analysis.session.frame_receiving","Receiving frames"),stalled:tr("analysis.session.stalled","Input stalled"),stopped:tr("analysis.session.stopped","Stopped"),failed:tr("setup.result.failed","Failed")},sess.state)],[tr("analysis.session.actual_fps","Actual capture rate"),sess.fps_actual],[tr("analysis.session.buffered","Buffered frames"),sess.buffered],[tr("analysis.session.frame_age","Time since last frame (seconds)"),sess.last_frame_age_s],[tr("analysis.session.idle_stop","Idle time until automatic stop (seconds)"),sess.idle_stop_in_s],[tr("analysis.session.max_age","Time until maximum session age (seconds)"),sess.max_age_in_s]])+(sess.state==='stalled'?('<p class="pt-unknown">'+esc(tr("workbench.capture_stalled","No new scenes are arriving. Previous scenes are not shown as live."))+'</p>'):'')+'<div class="pt-button-row">'+button('session-refresh',tr("analysis.session.check","Check capture status"),state.busy||state.connection!=='ready')+button('session-stop',tr("capture.stop","Stop capture"),!sessionActive||state.busy||state.connection!=='ready'||!!state.pending_session_command)+'</div></aside>';
      if(sessionActive){html+='<div class="pt-button-row">'+button('session-preview',tr("analysis.session.preview","Preview the current frame"),photoActionBlock(state,draft,'session-preview'))+button('session-capture',tr("analysis.session.capture","Capture the current frame"),photoActionBlock(state,draft,'session-capture'))+button('session-reference',tr("analysis.session.reference","Use this frame as a reference"),photoActionBlock(state,draft,'session-reference'))+'</div>'+(('<div class="pt-region-fields"><label for="photo-session-clip">'+esc(tr("analysis.session.recent_seconds","How many recent seconds should be analyzed?"))+'<input id="photo-session-clip" type="number" data-photo-field="sessionClip" min="1" max="')+esc(finiteRange(sess.buffer_s,1,600)?sess.buffer_s:'')+'" value="'+esc(draft.sessionClip)+('"></label><label for="photo-session-duration">'+esc(tr("analysis.session.future_seconds","How many seconds should be observed?"))+'<input id="photo-session-duration" type="number" data-photo-field="sessionDuration" min="5" max="600" value="')+esc(draft.sessionDuration)+'"></label></div>')+sessionInputChoice(state,draft,'session-clip',tr("analysis.session.clip","Register the recent N seconds as video"))+sessionInputChoice(state,draft,'session-live',tr("analysis.session.stage_live","Prepare live video analysis"))+('<p>'+esc(tr("analysis.session.analysis_note","Select the input, write a request, then review the plan. You can analyze one current frame or track objects over an observation period. Selecting an input does not start analysis."))+'</p>');}
      const preview=typeof state.session_preview==='string'?state.session_preview:state.session_preview?.data_url;if(typeof preview==='string'&&/^data:image\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(preview)&&sess.state==='active'){const alt=tr("analysis.session.requested_preview_alt","Server capture frame loaded by the user");html+='<figure class="pt-session-preview" data-viewer-key="session:preview"><img src="'+esc(preview)+('" alt="'+esc(alt)+'" data-image-viewer><figcaption>'+esc(tr("analysis.session.requested_preview_note","This is a requested preview, not automatic live playback."))+viewLarge(alt)+'</figcaption></figure>');}
    }
    return html+'</section>';
  }
  function quickQuoteBound(state,draft) {
    const q=state.quick_quote;
    return !!q&&q.input_id===state.input?.input_id&&q.server_instance_id===state.server_instance_id&&q.text===draft.quickText.trim()&&q.available===true&&q.sends_external===true&&q.consent_required==='external_send'&&validQuote(q.quote_id);
  }
  function renderQuickAnswer(state,draft,blocked,role='developer') {
    if(!state.capabilities?.quick_answer)return '';
    const q=state.quick_quote,answer=state.quick_answer,bound=quickQuoteBound(state,draft);
    const errorOptions={allowInterpretationRetry:false,interpretationHints:false,showRetryability:true};
    return ('<section class="pt-quick-answer" aria-label="'+esc(tr("analysis.quick.label","Quick external LLM answer"))+'"><h3>'+esc(tr("analysis.quick.heading","Ask an external LLM directly"))+' <span class="pt-badge">'+esc(tr("analysis.detail.optional","Optional"))+'</span></h3><p>'+esc(tr("analysis.quick.note","Sends the input directly to an external LLM without configuring model blocks. Answers are separate from block-based evidence."))+'</p><label for="photo-quick-text">'+esc(tr("analysis.quick.question","Question for the external LLM"))+'</label><textarea id="photo-quick-text" data-photo-field="quickText" maxlength="500">')+esc(draft.quickText)+'</textarea>'+button('quick-quote',tr("analysis.quick.quote","Review data and estimated cost"),photoActionBlock(state,draft,'quick-quote'))+renderError(state.quick_error,role,errorOptions)+(q?'<aside class="pt-quick-quote">'+badge(q.available?tr("analysis.quick.quoted","Quote received"):tr("analysis.quick.unavailable","Currently unavailable"),q.available?'':'attention')+facts([[tr("analysis.quick.provider","LLM provider"),q.provider],[tr("analysis.plan.model","Model"),q.provider_model],[tr("analysis.confirmation.sent","Data sent"),q.what_is_sent],[tr("analysis.confirmation.cost","Estimated cost (USD)"),q.estimate?.cost_usd],[tr("analysis.quick.basis","Estimate basis"),q.estimate?.basis],[tr("analysis.quick.why","Why unavailable"),q.why_unavailable]])+renderFaceBlurNote(q.face_blur)+'<p class="pt-unknown">'+esc(copy(q.privacy||''))+'</p><p>'+esc(copy(q.note||''))+'</p><label class="pt-check"><input id="photo-quick-consent" type="checkbox"'+(draft.quickConsent?' checked':'')+(!bound||blocked?' disabled':'')+('><span>'+esc(tr("analysis.quick.consent","I agree to send this input and question to the external LLM."))+'</span></label>')+button('quick-start',tr("analysis.quick.start","Agree and send the question"),photoActionBlock(state,draft,'quick-start'))+'</aside>':'')+(answer?('<article class="pt-quick-result"><h4>'+esc(tr("analysis.quick.answer_heading","External LLM answer"))+' ')+badge(tr("analysis.quick.no_evidence","No block evidence"),'attention')+'</h4>'+badge(label(states,answer.state))+renderError(answer.error,role,errorOptions)+('<p class="pt-request">'+esc(copy(answer.answer||''))+'</p>')+'<p class="pt-unknown">'+esc(copy(answer.note||tr("analysis.quick.answer_note","This answer is unverified. Run an analysis plan for bounding-box or track-interval evidence.")))+'</p>'+facts([[tr("analysis.quick.actual_cost","Actual cost (USD)"),answer.cost_usd],[tr("analysis.quick.seconds","Processing time (seconds)"),answer.seconds],[tr("analysis.quick.actual_sent","Data actually sent"),answer.sent]])+button('quick-refresh',tr("analysis.quick.refresh","Check answer status"),state.busy||state.connection!=='ready')+'</article>':'')+(state.pending_command?.kind==='quick_answer'&&state.pending_command?.uncertain?('<p>'+esc(tr("analysis.quick.uncertain","The external question result is unknown. Check its record before resending."))+'</p>')+button('quick-recover',tr("analysis.quick.recover","Check the external question record"),state.busy||state.connection!=='ready'):'')+button('quick-history',tr("analysis.quick.history","External questions for this input"),state.busy||state.connection!=='ready')+(arr(state.quick_answers).length?details('quick-history',tr("analysis.quick.history_count","Previous external questions ({count})",{count:state.quick_answers.length}),arr(state.quick_answers).slice(0,24).map(a=>'<article>'+badge(label(states,a.state))+'<p>'+esc(copy(a.text))+'</p><p>'+esc(copy(a.answer||''))+'</p>'+facts([[tr("analysis.quick.cost","Cost (USD)"),a.cost_usd]])+'</article>').join('')):'')+'</section>';
  }

  function videoInputSupport(capabilities) {
    const source=capabilities?.inputs?.video;
    const extensions=arr(source?.extensions).filter(e=>typeof e==='string'&&/^\.[a-z0-9]{2,8}$/.test(e));
    return {available:arr(capabilities?.inputs?.kinds).includes('video')&&extensions.length>0,extensions,upload_max_bytes:Number.isSafeInteger(source?.upload_max_bytes)&&source.upload_max_bytes>0?source.upload_max_bytes:null,note:source?.note};
  }
  function videoTargetValid(value,capabilities) {
    const noun=typeof value==='string'?value.trim():'';
    return /^[a-z][a-z -]{0,40}$/.test(noun)&&(arr(capabilities?.models).some(m=>['detect','detect.hf'].includes(m.block)&&[...arr(m.concepts),...arr(m.classes)].includes(noun))||openVocabulary(capabilities).length>0);
  }
  function videoChildEvidenceBound(state,evidence,parentDetection) {
    // A plate crop uses its vehicle's track, but keeps its own object_ref.
    // The best plate observation can differ from the vehicle representative.
    // Join exact object/parent/track references and validate each observation;
    // a nearby box or timeline entry alone cannot authorize this child image.
    const sameRecord=(a,b)=>a&&b&&typeof a==='object'&&typeof b==='object'&&!Array.isArray(a)&&!Array.isArray(b)&&Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(key=>Object.hasOwn(b,key)&&a[key]===b[key]);
    const run=state.run,items=arr(run?.result?.data?.items),track=evidence?.track_ref;
    if(evidence?.kind!=='crop'||!refKey(evidence.object_ref)||!refKey(evidence.parent_ref)||!trackKey(track)
        ||evidence.run_id!==run?.run_id||track.session_id!==run?.run_id||track.input_id!==evidence.input_id
        ||!arr(run.input_ids).includes(evidence.input_id)||!arr(run.result?.evidence_ids).includes(evidence.evidence_id)
        ||arr(state.evidence).filter(e=>e.evidence_id===evidence.evidence_id).length!==1)return false;
    const children=items.filter(d=>d.kind==='detection'&&sameRecord(d.object_ref,evidence.object_ref));
    if(children.length!==1||Object.hasOwn(children[0],'track_ref'))return false;
    const child=children[0],parents=items.filter(d=>d.kind==='detection'&&sameRecord(d.object_ref,child.parent_ref));
    const observationValid=row=>{
      const ref=row?.object_ref,frame=row?.frame_ref,box=row?.bbox,keys=frame&&Object.keys(frame);
      return !!refKey(ref)&&Object.keys(ref).length===3&&ref.input_id===evidence.input_id&&ref.frame_index>=0
        &&/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$(?![\s\S])/.test(ref.object_id)
        &&!!frame&&!Array.isArray(frame)&&['input_id','frame_index','pts_s','width','height'].every(k=>Object.hasOwn(frame,k))
        &&keys.every(k=>['input_id','frame_index','pts_s','width','height','captured_at'].includes(k))
        &&frame.input_id===ref.input_id&&Number.isInteger(frame.frame_index)&&frame.frame_index===ref.frame_index
        &&Number.isFinite(frame.pts_s)&&frame.pts_s>=0
        &&Number.isInteger(frame.width)&&frame.width>0&&Number.isInteger(frame.height)&&frame.height>0
        &&(!Object.hasOwn(frame,'captured_at')||typeof frame.captured_at==='string'&&/^\d{4}-\d\d-\d\dT.*(?:Z|[+-]\d\d:\d\d)$/.test(frame.captured_at)&&Number.isFinite(Date.parse(frame.captured_at)))
        &&Array.isArray(box)&&box.length===4&&box.every(Number.isFinite)
        &&box[0]>=0&&box[1]>=0&&box[2]>box[0]&&box[3]>box[1]&&box[2]<=frame.width&&box[3]<=frame.height;
    };
    if(parents.length!==1||parents[0]!==parentDetection||parents[0].parent_ref!=null
        ||!sameRecord(evidence.parent_ref,child.parent_ref)||!sameRecord(parents[0].track_ref,track)
        ||Object.keys(track).length!==3||!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$(?![\s\S])/.test(track.track_id)
        ||!observationValid(parents[0])||!observationValid(child))return false;
    const frame=child.frame_ref,bbox=child.bbox;
    if(evidence.object_ref.frame_index!==evidence.frame_index
        ||frame.input_id!==evidence.input_id||frame.frame_index!==evidence.frame_index||frame.pts_s!==evidence.pts_s
        ||!sameRecord(evidence.frame_size,{width:frame.width,height:frame.height})
        ||!Array.isArray(bbox)||bbox.length!==4||!bbox.every(Number.isFinite)||bbox[0]<0||bbox[1]<0
        ||bbox[2]<=bbox[0]||bbox[3]<=bbox[1]||bbox[2]>frame.width||bbox[3]>frame.height
        ||JSON.stringify(evidence.bbox)!==JSON.stringify(bbox))return false;
    return true;
  }
  function videoTrackGroups(state) {
    const run=state.run,items=arr(run?.result?.data?.items),seen=new Set(),evidenceByTrack=new Map(),ids=new Set(arr(run?.result?.evidence_ids));
    for(const e of arr(state.evidence)){
      const key=trackKey(e.track_ref);if(!key||e.run_id!==run?.run_id||!ids.has(e.evidence_id))continue;
      if(!evidenceByTrack.has(key))evidenceByTrack.set(key,[]);evidenceByTrack.get(key).push(e);
    }
    return items.filter(d=>{
      const key=trackKey(d.track_ref),frame=d.frame_ref,object=d.object_ref;
      if(d.kind!=='detection'||d.parent_ref!=null||!key||seen.has(key)||d.track_ref.session_id!==run.run_id||!arr(run.input_ids).includes(d.track_ref.input_id)||object?.input_id!==d.track_ref.input_id||frame?.input_id!==d.track_ref.input_id||!refKey(object)||object.frame_index<0||object.frame_index!==frame.frame_index||!Number.isFinite(frame.pts_s)||frame.pts_s<0)return false;
      const bbox=d.bbox;
      if(!Number.isInteger(frame.width)||!Number.isInteger(frame.height)||frame.width<1||frame.height<1||!Array.isArray(bbox)||bbox.length!==4||!bbox.every(Number.isFinite)||bbox[0]<0||bbox[1]<0||bbox[2]<=bbox[0]||bbox[3]<=bbox[1]||bbox[2]>frame.width||bbox[3]>frame.height)return false;
      seen.add(key);return true;
    }).map(detection=>{
      const candidates=evidenceByTrack.get(trackKey(detection.track_ref))||[];
      const direct=candidates.filter(e=>e.input_id===detection.track_ref.input_id&&equalRef(e.object_ref,detection.object_ref)&&e.frame_index===detection.frame_ref.frame_index&&e.pts_s===detection.frame_ref.pts_s&&e.frame_size?.width===detection.frame_ref.width&&e.frame_size?.height===detection.frame_ref.height&&JSON.stringify(e.bbox)===JSON.stringify(detection.bbox));
      const children=candidates.filter(e=>videoChildEvidenceBound(state,e,detection));
      return {detection,evidence:direct.concat(children)};
    });
  }
  function renderInput(state,draft,blocked) {
    const support=videoInputSupport(state.capabilities),input=state.input,video=input?.kind==='video',limit=support.upload_max_bytes===null?null:Math.floor(support.upload_max_bytes/1048576),progress=state.input_upload;
    const live=['camera','screen'].includes(input?.kind),kindName=label({image:tr("analysis.detail.photo","image"),video:tr("analysis.input.video_kind","Saved video"),camera:tr("analysis.input.camera_kind","Live camera"),screen:tr("analysis.input.screen_kind","Live screen capture")},input?.kind);
    const upload=progress&&Number.isFinite(progress.sent)&&Number.isFinite(progress.total)&&progress.total>0&&progress.sent>=0&&progress.sent<=progress.total?("<div class=\"pt-upload-status\" role=\"status\"><label for=\"photo-input-upload\">"+esc(tr("analysis.input.uploading","Uploading the file"))+"</label><progress id=\"photo-input-upload\" max=\"")+progress.total+'" value="'+progress.sent+'"></progress><p>'+Math.floor(progress.sent/1048576)+' / '+Math.ceil(progress.total/1048576)+' MB</p></div>':'';
    return button(support.available?'choose-input':'choose-image',support.available?tr("analysis.input.pick_files","Choose a photo or video from this PC"):tr("analysis.input.pick_photo","Choose a photo"),photoActionBlock(state,draft,support.available?'choose-input':'choose-image'),input?'':' class="button primary"')+upload
      +(input?'<div class="pt-input">'+badge(live?tr("analysis.input.live_ready","Live input selected"):video?tr("analysis.input.video_ready","Video added"):tr("analysis.input.photo_ready","Photo added"),'success')+facts([[tr("analysis.input.type","Input type"),kindName],[live?tr("analysis.input.name","Input name"):tr("analysis.input.file","File"),input.name],[tr("analysis.input.location","Source location"),live?tr("analysis.input.server_capture","Capture session on the connected server"):input.origin==='upload'?tr("analysis.input.upload_origin","Uploaded from this PC"):tr("analysis.input.server_pc","Server PC")],[tr("analysis.input.resolution","Resolution"),input.probe?.width?input.probe.width+' × '+input.probe.height:undefined],[tr("analysis.input.duration","Video duration (s)"),video?input.probe?.duration_s:undefined],[tr("analysis.input.fps","Source frame rate (fps)"),video?input.probe?.fps:undefined,false,"analysis.input.fps"],[tr("analysis.input.frames","Total frames"),video?input.probe?.frames:undefined]])+(input.probe?.decodable===false?("<p class=\"pt-error\" role=\"alert\">"+esc(tr("analysis.input.invalid","This file cannot be read. Choose another file."))+"</p>"):'')+'</div>':("<p class=\"pt-muted\">"+esc(tr("analysis.input.upload_note","The selected file is uploaded to the connected server."))+"</p>"))
      +(support.available?'<p class="pt-muted">'+esc(tr("analysis.input.video_extensions","Supported video formats:"))+' '+esc(support.extensions.join(', '))+'. '+(limit===null?tr("analysis.input.no_video_limit","The server did not report a video upload limit."):tr("analysis.input.video_limit","For videos over {limit} MB, copy the file to the server PC and register it in the advanced settings below.",{limit}))+'</p>':(state.connection==='ready'?'<p class="pt-muted">'+esc(tr("analysis.input.image_only","This server supports photo input. Update the server to check whether video is supported."))+'</p>':'<p class="pt-muted">'+esc(tr("analysis.input.connect_first","Connect to a server to see which photo and video formats you can upload."))+'</p>'))
      +details('server-path',support.available?tr("analysis.input.server_files","Use a file on the server (advanced)"):tr("analysis.input.server_photo","Use a photo on the server (advanced)"),("<label for=\"photo-server-path\">"+esc(tr("analysis.input.server_path","File path on the server"))+"</label><input id=\"photo-server-path\" data-photo-field=\"serverPath\" value=\"")+esc(draft.serverPath)+'" placeholder="'+(support.available?'/absolute/path/video.mp4':'/absolute/path/photo.jpg')+("\" spellcheck=\"false\"><p class=\"pt-muted\">"+esc(tr("analysis.input.path_note","The full path of a file already stored on the connected server. If the server runs on a different PC, do not enter a path from this PC."))+"</p>")+button(support.available?'input-path':'server-path',tr("analysis.input.register","Add server file"),photoActionBlock(state,draft,support.available?'input-path':'server-path')));
  }
  function renderVideoForm(state,draft,blocked) {
    const support=videoInputSupport(state.capabilities),valid=(support.available||['camera','screen'].includes(state.input?.kind))&&videoTargetValid(draft.videoTarget,state.capabilities),kind=['attributes','plate','reading'].includes(draft.kind)?draft.kind:'video';
    const countCaps=state.capabilities?.actions?.count,findCaps=state.capabilities?.actions?.find,conditionKinds=arr(countCaps?.condition_kinds).concat(arr(findCaps?.condition_kinds)),scopes=countScopes(state);
    let html=('<div class="pt-button-row" aria-label="'+esc(tr("analysis.form.video_label","Video analysis options"))+'">')+button('form-kind',tr("analysis.form.video","Find or track objects"),false,' data-value="video" aria-pressed="'+(kind==='video')+'"')+(conditionKinds.includes('attribute')?button('form-kind',tr("analysis.form.attributes","Attribute conditions"),false,' data-value="attributes" aria-pressed="'+(kind==='attributes')+'"'):'')+(conditionKinds.includes('text')?button('form-kind',tr("analysis.form.plate","License plate text"),false,' data-value="plate" aria-pressed="'+(kind==='plate')+'"'):'')+(readingSupported(state)?button('form-kind',tr("analysis.form.current_text","Read currently visible text"),false,' data-value="reading" aria-pressed="'+(kind==='reading')+'"'):'')+'</div>';
    if(kind==='reading')return html+renderReadingHelp(state)+button('submit-form',tr("analysis.form.read_frame","Request text reading for this frame"),photoActionBlock(state,draft,'submit-form'));
    if(kind==='attributes')html+=renderAttributeForm(draft,state.capabilities);
    else if(kind==='plate')html+=("<label for=\"photo-plate-text\">"+esc(tr("analysis.request.plate_label","Letters or numbers to find on the plate"))+"</label><input id=\"photo-plate-text\" data-photo-field=\"plateText\" maxlength=\"128\" value=\"")+esc(draft.plateText)+'"><div class="pt-button-row">'+[['contains',tr("analysis.request.contains","Contains")],['equals',tr("analysis.request.equals","Exact match")]].map(([value,title])=>button('form-operator',title,false,' data-value="'+value+'" aria-pressed="'+(draft.operator===value)+'"')).join('')+('</div><p>'+esc(tr("analysis.form.plate_disagreement","Conflicting readings across observations are marked unknown."))+'</p>');
    else html+=('<p>'+esc(tr("analysis.form.video_note","Choose an object for this video. This form supports unfiltered finding and counting distinct tracks."))+'</p><label for="photo-video-target" data-help-label>'+esc(tr("analysis.form.target_noun","English object name"))+'</label><input id="photo-video-target" data-photo-field="videoTarget" maxlength="41" value="')+esc(draft.videoTarget)+('" placeholder="'+esc(tr("analysis.form.video_example","Example: dog, person, german shepherd"))+'" spellcheck="false"><p class="pt-muted">'+esc(tr("analysis.form.video_names","Use a registered object name or an English common noun supported by the server. Use LLM interpretation for natural-language requests."))+'</p>')+(!valid?('<p class="pt-unknown">'+esc(tr("analysis.form.detector_missing","No detector for this name was found. Check the English name and supported server models."))+'</p>'):'');
    html+=('<div class="pt-button-row" aria-label="'+esc(tr("analysis.form.video_output","Video result options"))+'">')+[['count',draft.videoScope==='frame'?tr("analysis.form.frame_count","Count in the current frame"):draft.videoScope==='appearances'?tr("analysis.form.appearance_count","Count appearances"):tr("analysis.form.track_count","Count distinct tracks")],['find',tr("analysis.form.track_find","Find tracked objects")],...(trackFormSupported(state,kind)?[['track',tr("analysis.form.track","Track this object")]]:[])].map(([value,title])=>button('form-action',title,false,' data-value="'+value+'" aria-pressed="'+(draft.videoAction===value)+'"')).join('')+'</div>';
    if(draft.videoAction==='count'&&scopes.length)html+='<fieldset><legend data-help-label>'+(['camera','screen'].includes(state.input?.kind)?tr("analysis.form.live_scope","Live counting scope"):tr("analysis.form.video_scope","Video counting scope"))+'</legend><div class="pt-button-row">'+scopes.map(scope=>button('video-scope',scope==='frame'?tr("analysis.form.frame_scope","One current frame"):countLabel(scope),false,' data-value="'+scope+'" aria-pressed="'+(draft.videoScope===scope)+'"')).join('')+'</div><p class="pt-muted">'+(draft.videoScope==='frame'?tr("analysis.form.frame_scope_note","Analyzes one frame from when analysis starts. Capture time is shown in the result. "):'')+(''+esc(tr("analysis.form.appearance_note","Appearances count track intervals. They do not guarantee distinct object counts or every appearance in the video."))+'</p></fieldset>');
    if(!scopes.includes('appearances'))html+=('<p class="pt-muted">'+esc(tr("analysis.form.no_appearance","This server does not support appearance counts. Check plan readiness and alternatives for other requests."))+'</p>');
    if(state.task_options?.selection)html+=('<p class="pt-status">'+esc(tr("analysis.form.selection_note","The selected object is included in the request. Choose tracking or an appearance count."))+'</p>');
    return html+facts([[tr("analysis.llm.server_note","Server information"),support.note]])+button('submit-form',tr("analysis.form.submit","Request analysis for this object"),photoActionBlock(state,draft,'submit-form'));
  }
  function trackFormSupported(state,kind) {
    const track=state.capabilities?.actions?.track;if(!track)return false;
    const inputs=Array.isArray(track.inputs)?track.inputs:['video'];
    return inputs.includes(state.input?.kind)&&(kind==='video'||arr(track.condition_kinds).includes(kind==='plate'?'text':'attribute'));
  }
  function readingSupported(state) {
    const declaration=state.capabilities?.reading;
    return !!(['image','camera','screen'].includes(state.input?.kind)&&declaration&&typeof declaration==='object'&&!Array.isArray(declaration)&&typeof declaration.what==='string'&&Array.isArray(declaration.shapes));
  }
  function countScopes(state) {
    const allowed=['camera','screen'].includes(state.input?.kind)?['frame','unique_tracks','appearances']:['unique_tracks','appearances'];
    return arr(state.capabilities?.actions?.count?.scopes).filter(scope=>allowed.includes(scope));
  }
  function renderReadingHelp(state) {
    const declaration=state.capabilities?.reading;
    return ('<p>'+esc(tr("analysis.reading.form_note","Finds and reads visible text lines. It does not classify meanings such as dates or prices, or perform calculations."))+'</p>')+facts([[tr("analysis.reading.characters","Supported characters"),declaration?.scripts],[tr("analysis.reading.range","Verified scope"),declaration?.quality]])+('<p class="pt-unknown">'+esc(tr("analysis.reading.form_caution","Small text or stylized signs may be missed or misread. Check the original image."))+'</p>');
  }
  function clarificationTitle(state) {
    const clarification=state.clarification;
    if(clarification?.origin==='server')return clarification.reason==='interpretation_incomplete'?tr('analysis.clarification.incomplete',"Some requested conditions were omitted"):tr('analysis.clarification.server',"The server asks you to confirm the request scope");
    if(clarification?.origin==='model')return tr('analysis.clarification.model',"The model asks you to clarify the request");
    const codes=arr(state.readiness?.reasons).map(reason=>reason?.code);
    return codes.includes('interpretation_incomplete')?tr("analysis.clarification.incomplete","Some requested conditions were omitted"):codes.includes('inexpressible_request')?tr("analysis.clarification.unsupported","This part is not currently supported"):tr("analysis.clarification.more","Add a little more detail");
  }
  const canonical=value=>Array.isArray(value)?value.map(canonical):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])])):value;
  const clarificationContext=state=>JSON.stringify(canonical([state.server_instance_id,state.input?.input_id,state.input?.kind,state.request_text?.trim(),state.task_options||{},state.reference_input?.input_id]));
  function clarificationChoices(state) {
    const declaration=state.capabilities?.interpretation?.clarification,c=state.clarification;
    if(declaration?.version!==1||declaration.choices!==true||typeof c?.clarification_id!=='string'||c.clarification_id.length!==29||!/^clar_[0-9a-f]{24}$/.test(c.clarification_id)||!Array.isArray(c.choices))return null;
    const seen=new Set();
    for(const choice of c.choices){if(!choice||typeof choice.option_id!=='string'||choice.option_id.length!==16||!/^opt_[0-9a-f]{12}$/.test(choice.option_id)||seen.has(choice.option_id)||typeof choice.label!=='string'||!choice.label.trim())return null;seen.add(choice.option_id);}
    return c.choices;
  }
  function clarificationBinding(state) {
    const choices=clarificationChoices(state);
    return choices?JSON.stringify([clarificationContext(state),state.clarification.clarification_id,choices.map(c=>c.option_id).sort()]):JSON.stringify([clarificationContext(state),state.clarification||null]);
  }
  function renderClarificationChoices(state,draft) {
    const choices=clarificationChoices(state);
    return '<div class="pt-button-row">'+(choices?choices.map(choice=>button('clarification-option',choice.label,false,' data-value="'+esc(choice.option_id)+'" aria-pressed="'+(draft.clarificationOption===choice.option_id)+'"')):arr(state.clarification.options).map(option=>button('clarification-choice',display(option),false,' data-value="'+esc(display(option))+'"'))).join('')+'</div>';
  }
  function requestLimits(state) {
    const kinds=arr(state.capabilities?.not_expressible?.kinds).filter(value=>typeof value==='string'&&value.trim());
    return kinds.length?details('request-limits',tr("analysis.request.unsupported","Requests not currently supported"),bullets(kinds)):'';
  }
  function renderScopeNotice(state) {
    const scope=state.run?.quality?.scope||state.plan?.quality?.scope,parts=arr(state.interpretation?.unexpressed).filter(value=>typeof value==='string'&&value.trim());
    return (parts.length?('<aside class="pt-unknown" role="note"><strong>'+esc(tr("analysis.scope.omitted","Request parts excluded from this result"))+'</strong><p>')+esc(parts.join(', '))+'</p></aside>':'')+(typeof scope==='string'&&scope.trim()?('<aside class="pt-result-scope" role="note"><strong>'+esc(tr("analysis.scope.heading","Scope of this answer"))+'</strong><p>')+esc(copy(scope))+'</p></aside>':'')+renderCurrentFrameInfo(state);
  }
  function renderCurrentFrameInfo(state) {
    if(!currentFrameRun(state))return '';
    const frames=arr(state.run?.result?.data?.items).map(item=>item.frame_ref).filter(ref=>ref&&arr(state.run?.input_ids).includes(ref.input_id)&&Number.isInteger(ref.frame_index)&&ref.frame_index>=0);
    const frame=frames.find(ref=>typeof ref.captured_at==='string')||frames[0];
    // The capture time reads in local time; the server's exact value stays in the datetime attribute.
    const at=frame?.captured_at,ms=typeof at==='string'?Date.parse(at):NaN;
    const when=Number.isFinite(ms)?'<time datetime="'+esc(at)+'">'+esc(new Intl.DateTimeFormat(root.EfantasLocale?.language?.()==='en'?'en-US':'ko-KR',{month:'long',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(ms)))+'</time>':at===undefined?'':esc(copy(at));
    return ('<p class="pt-status">'+esc(tr("analysis.frame.note","This result is one scene, taken when the analysis started and analyzed once. It does not update by itself."))+'</p>')+'<dl class="pt-facts">'+(frame?.frame_index!==undefined?'<dt>'+esc(tr("analysis.frame.number","Session frame number"))+'</dt><dd>'+esc(frame.frame_index)+'</dd>':'')+(when?'<dt>'+esc(tr("analysis.frame.time","Capture time"))+'</dt><dd>'+when+'</dd>':'')+'</dl>';
  }
  function renderReadObjects(state,grouped,role) {
    if(!readingRun(state)||!grouped.readings.length)return '';
    return ('<section class="pt-reading-results" aria-label="'+esc(tr("analysis.reading.heading","Read text"))+'"><h3>'+esc(tr("analysis.reading.heading","Read text"))+'</h3><p class="pt-muted">'+esc(tr("analysis.reading.note","Text reading is separate from object attributes. It does not interpret meanings, dates, or prices."))+'</p><div class="pt-cards">')+grouped.readings.map(({target,texts,parent,evidence})=>'<article class="pt-card" data-reading-object="'+esc(refKey(target.object_ref))+'"><h4>'+esc(label(valueNames,target.label||'text'))+' '+esc(target.object_ref.object_id)+'</h4>'+facts([[tr("analysis.reading.parent","Linked object"),parent?label(valueNames,parent.label)+' '+parent.object_ref.object_id:undefined],[tr("analysis.reading.frame","Session frame number"),currentFrameRun(state)?target.object_ref.frame_index:undefined],[tr("analysis.frame.time","Capture time"),currentFrameRun(state)?target.frame_ref?.captured_at:undefined]])+(!parent&&arr(state.task?.roles).find(role=>role.role_id===target.role_id)?.parent_role_id?('<p class="pt-unknown">'+esc(tr("analysis.reading.unlinked","The text could not be linked to a specific object."))+'</p>'):'')+texts.map(text=>'<p class="pt-read-text"><strong>'+(text.status==='read'?esc(display(text.text)):tr("analysis.reading.unreadable","Text could not be read"))+'</strong></p>'+facts([[tr("analysis.reading.score","Reading score"),text.score]])+reason(text,role)).join('')+evidence.map(e=>renderImage(state,e,false,{role})).join('')+'</article>').join('')+'</div></section>';
  }
  function renderDetectedObjects(state,grouped) {
    if(!currentFrameRun(state))return '';
    const summarized=new Set([...grouped.groups.map(group=>refKey(group.predicate.object_ref)),...grouped.readings.map(group=>refKey(group.target.object_ref))]);
    const targets=grouped.detections.filter(target=>!target.parent_ref&&refKey(target.object_ref)&&target.object_ref.frame_index>=0&&arr(state.run?.input_ids).includes(target.object_ref.input_id)&&!summarized.has(refKey(target.object_ref)));
    return targets.length?('<section class="pt-detected-objects"><h3>'+esc(tr("analysis.detected.heading","Objects in the captured frame"))+'</h3><div class="pt-cards">')+targets.map(target=>'<article class="pt-card" data-current-frame-object="'+esc(refKey(target.object_ref))+'"><h4>'+esc(label(valueNames,target.label))+' '+esc(target.object_ref.object_id)+'</h4>'+facts([[tr("analysis.frame.number","Session frame number"),target.object_ref.frame_index],[tr("analysis.frame.time","Capture time"),target.frame_ref?.captured_at],[tr("analysis.detail.detection_score","Detection score"),target.score],[tr("analysis.detail.bounds","Original bounds"),target.bbox]])+'</article>').join('')+'</div></section>':'';
  }
  function renderRunProgress(state) {
    if(!videoRun(state)||!state.run)return '';
    const run=state.run,nodes=arr(run.node_states),active=nodes.filter(n=>n.state==='running'),p=validProgress(state),sourceIds=arr(state.plan?.nodes).filter(n=>['source.video','source.session'].includes(n.block)).map(n=>n.node_id),trackIds=arr(state.plan?.nodes).filter(n=>n.block==='track.video').map(n=>n.node_id);
    const source=arr(state.events).filter(e=>e.run_id===undefined||e.run_id===run.run_id).filter(e=>sourceIds.includes(e.node_id)&&e.state==='succeeded'&&e.info&&typeof e.info==='object').at(-1)?.info;
    const tracked=arr(state.events).filter(e=>e.run_id===undefined||e.run_id===run.run_id).filter(e=>trackIds.includes(e.node_id)&&e.state==='succeeded'&&e.info&&typeof e.info==='object').at(-1)?.info;
    return ('<aside class="pt-video-progress" role="status" aria-label="'+esc(tr("analysis.progress.label","Video processing status"))+'"><h3>'+esc(tr("analysis.progress.heading","Current processing task"))+'</h3>')+(activeStates.has(run.state)?'<p class="pt-processing"><span class="pt-processing-dot" aria-hidden="true"></span>'+esc(active.length?active.map(n=>label(blocks,arr(state.plan?.nodes).find(plan=>plan.node_id===n.node_id)?.block||n.node_id)).join(', '):label(states,run.state))+'</p>':'<p>'+esc(label(states,run.state))+'</p>')+(p?'<label for="photo-video-progress">'+esc(p.total===null?tr("analysis.progress.unknown_total","Frames processed: {done}. The total length is not known yet.",{done:p.done}):tr("analysis.progress.total","{done} / {total} frames processed",{done:p.done,total:p.total}))+'</label><progress id="photo-video-progress"'+(p.total===null?'':' max="'+p.total+'" value="'+p.done+'"')+'></progress>'+facts([[tr("analysis.progress.time","Processed time"),timeText(p.pts_s)],[tr("analysis.processed.frames","Source frames processed"),p.frames_read],[tr("analysis.progress.tracks","Track fragments so far"),p.tracks],[tr("analysis.processed.actual_fps","Actual sample rate (frames/second)"),p.effective_fps]])+('<p class="pt-muted">'+esc(tr("analysis.progress.sample_note","This is the number of samples processed. It is not a final object count or an accuracy measure."))+'</p>'):activeStates.has(run.state)?('<p class="pt-muted">'+esc(tr("analysis.progress.no_ratio","The server does not report a completion ratio. Actual block states are shown without estimating finish time."))+'</p>'):'')+facts([[tr("analysis.processed.actual_fps","Actual sample rate (frames/second)"),source?.effective_fps],[tr("analysis.processed.frames","Source frames processed"),tracked?.frames_read],[tr("analysis.processed.samples","Sampled frames processed"),tracked?.sampled],[tr("analysis.progress.seconds","Server processing time (seconds)"),tracked?.seconds]])+'</aside>';
  }
  function matchText(expr,depth=0) {
    if (!expr || depth > 16) return tr("analysis.task.match_raw","Check the raw condition expression");
    if (expr.op === 'condition') return String(expr.condition_id);
    if (expr.op === 'not') return tr("analysis.task.match_not","Not ({condition})",{condition:matchText(expr.arg,depth+1)});
    return label({all:tr("analysis.task.match_all","All conditions"),any:tr("analysis.task.match_any","Any condition"),at_least:tr("analysis.task.match_at_least","At least {count} conditions",{count:expr.k})},expr.op)+' ('+arr(expr.args).map(x=>matchText(x,depth+1)).join(', ')+')';
  }
  function renderInterpretation(interpretation,role='developer') {
    if(!interpretation)return '';
    const profile=label({auto:tr("analysis.llm.auto","Automatic"),local:tr("analysis.interpretation.server_local","Local LLM on the connected server"),external:tr("analysis.llm.external","External LLM API"),sample:tr("analysis.interpretation.sample","Sample rules")},interpretation.profile||tr("analysis.interpretation.no_profile","No interpretation profile in the response"));
    const fallback=interpretation.fallback;
    const fallbackMessage=fallback?.reason==='llm_quota_exhausted'?tr("analysis.interpretation.quota_fallback","A local model interpreted the request because the external LLM reached its credit or usage limit."):fallback?.reason==='llm_failed'?tr("analysis.interpretation.failure_fallback","A local model interpreted the request because the external LLM connection failed."):tr("analysis.interpretation.changed","The server changed the interpretation profile. Check the reason below.");
    return '<div class="pt-interpretation">'+badge(interpretation.model==='sample-rules'?tr("analysis.interpretation.sample_badge","Interpreted by sample rules"):tr("analysis.interpretation.llm_badge","LLM interpretation"))+facts([[tr("analysis.llm.heading","Interpretation LLM"),profile,false,"analysis.llm.heading"],...(!basicRole(role)?[[tr("analysis.interpretation.recorded_model","Model recorded in the response"),interpretation.model]]:[])])+(basicRole(role)&&interpretation.model?details('interpretation-model',tr("analysis.interpretation.model_details","Interpretation model"),facts([[tr("analysis.interpretation.recorded_model","Model recorded in the response"),interpretation.model]])):'')+(fallback?('<aside class="pt-unknown"><strong data-help-label>'+esc(tr("analysis.interpretation.fallback","Local fallback"))+'</strong><p>')+esc(fallbackMessage)+'</p>'+(basicRole(role)?details('interpretation-fallback',tr("analysis.interpretation.fallback_details","Fallback details"),facts([[tr("analysis.interpretation.previous_profile","Previous profile"),fallback.from],[tr("analysis.interpretation.reason_code","Change reason code"),fallback.reason],[tr("analysis.detail.server_description","Server description"),fallback.message]])):facts([[tr("analysis.interpretation.previous_profile","Previous profile"),fallback.from],[tr("analysis.interpretation.reason_code","Change reason code"),fallback.reason],[tr("analysis.detail.server_description","Server description"),fallback.message]]))+'</aside>':'')+'</div>';
  }
  function validatedUnexpressedHints(task,interpretation,taskSha256) {
    const parts=interpretation?.unexpressed,hints=interpretation?.unexpressed_hints;
    if(!task||typeof taskSha256!=='string'||!/^[a-f0-9]{64}$/.test(taskSha256)||!Array.isArray(parts)||!Array.isArray(hints)||parts.length!==hints.length||parts.length>256||task.match?.semantics!=='strict')return [];
    // Optional, negated and threshold branches cannot justify a positive hint.
    const positive=new Set();let budget=256;
    function visit(expr,depth=0){
      if(!expr||typeof expr!=='object'||Array.isArray(expr)||depth>32||--budget<0)return;
      if(expr.op==='condition'&&typeof expr.condition_id==='string')positive.add(expr.condition_id);
      else if(expr.op==='all'&&Array.isArray(expr.args))expr.args.slice(0,256).forEach(arg=>visit(arg,depth+1));
    }
    visit(task.match.expr);
    if(budget<0)return [];
    return parts.flatMap((part,index)=>{
      const hint=hints[index];
      if(typeof part!=='string'||!part.trim()||!hint||typeof hint!=='object'||Array.isArray(hint)||hint.kind!=='maybe_in_text_condition'||hint.task_sha256!==taskSha256||!positive.has(hint.condition_id))return [];
      const conditions=arr(task.conditions).filter(c=>c?.condition_id===hint.condition_id),roles=arr(task.roles).filter(r=>r?.role_id===hint.role_id);
      if(conditions.length!==1||roles.length!==1)return [];
      const condition=conditions[0],role=roles[0];
      if(condition.kind!=='text'||condition.role_id!==hint.role_id||typeof role.concept!=='string'||role.concept!==hint.concept||!['contains','equals'].includes(condition.operator)||condition.operator!==hint.operator||typeof condition.value!=='string'||!condition.value.trim()||condition.value!==hint.value)return [];
      return [{part,condition_id:condition.condition_id,role_id:condition.role_id,concept:role.concept,operator:condition.operator,value:condition.value}];
    });
  }
  function renderUnexpressedHints(task,interpretation,taskSha256) {
    const hints=validatedUnexpressedHints(task,interpretation,taskSha256);
    // These are exact request/TaskSpec data to compare, not punctuation-ready
    // app prose. Preserve their bytes through both copy() and DOM copy helpers.
    const literalFacts=rows=>'<dl class="pt-facts">'+rows.map(([key,value])=>'<dt>'+esc(key)+'</dt><dd data-preserve-text>'+esc(value)+'</dd>').join('')+'</dl>';
    return hints.length?'<aside class="pt-unknown pt-condition-hints" role="note"><h4>'+esc(tr('analysis.task.condition_check_heading',"Check how this condition was represented"))+'</h4><p>'+esc(tr('analysis.task.condition_check_note',"This part may be represented by a text condition. Compare your request with the actual condition."))+'</p>'+hints.map(hint=>'<article data-unexpressed-hint="'+esc(hint.condition_id)+'"><p><strong>'+esc(tr('analysis.task.original_part',"Original request part"))+':</strong> <span data-preserve-text>'+esc(hint.part)+'</span></p>'+literalFacts([[tr('analysis.task.condition_target',"Condition target"),hint.concept],[tr('analysis.task.condition_operator',"Operator"),hint.operator],[tr('analysis.task.condition_value',"Condition value"),JSON.stringify(hint.value)],[tr('analysis.detail.condition_id',"Condition ID"),hint.condition_id],[tr('analysis.task.role',"Role"),hint.role_id]])+'</article>').join('')+'</aside>':'';
  }
  function renderInterpretationWarnings(interpretation) {
    const warnings=arr(interpretation?.warnings).filter(w=>w&&typeof w==='object');
    const unexpressed=arr(interpretation?.unexpressed).filter(x=>typeof x==='string'&&x.trim());
    if(!warnings.length&&!unexpressed.length)return '';
    const titles={condition_not_covered:tr("analysis.reason.condition_not_covered","Some requested conditions are missing from the interpretation."),request_part_not_expressed:tr("analysis.warning.request_part","This part is excluded from analysis"),concept_not_covered:tr("analysis.warning.concept","A requested object may be missing"),constraint_not_covered:tr("analysis.warning.constraint","An execution constraint may be missing")};
    return ('<aside class="pt-interpretation-warnings" role="note" aria-label="'+esc(tr("analysis.warning.label","Interpretation review"))+'"><h4>'+esc(tr("analysis.warning.heading","Check for omitted request details"))+'</h4><p>'+esc(tr("analysis.warning.note","These warnings do not block execution. Edit and reinterpret the request if the conditions differ from what you intended."))+'</p>')+(unexpressed.length?('<p><strong>'+esc(tr("analysis.warning.omitted","Excluded request parts:"))+'</strong> ')+'<span data-preserve-text>'+esc(unexpressed.join(', '))+'</span></p>':'')+'<ul>'+warnings.map(w=>'<li><strong>'+esc(titles[w.code]||tr("analysis.warning.other","Review needed"))+'</strong><p>'+esc(copy(w.message||tr("analysis.warning.server_fallback","The server reported an interpretation warning.")))+'</p>'+facts([[tr("analysis.warning.code","Warning code"),w.code],[tr("analysis.warning.path","Item to review"),w.path]])+'</li>').join('')+'</ul></aside>';
  }
  function renderTask(task,interpretation,role='developer',taskSha256=null) {
    if (!task) return '';
    const audience=role,roles=arr(task.roles),literalLabel=(map,value)=>Object.hasOwn(map,value)?label(map,value):display(value),roleName=id=>literalLabel(valueNames,roles.find(r=>r.role_id===id)?.concept || id);
    return '<p class="pt-request" data-preserve-text>'+esc(task.request)+'</p>'+(interpretation?.summary?'<p>'+esc(copy(interpretation.summary))+'</p>':'')
      +renderInterpretation(interpretation,role)
      +(typeof interpretation?.reply?.text==='string'?facts([[tr('analysis.clarification.applied_reply',"Applied clarification"),interpretation.reply.text,true],[tr('analysis.clarification.selected_label',"Selected answer"),interpretation.reply.label,true]]):'')
      +facts([[tr("analysis.task.action","Task"),label({find:tr("analysis.request.find","Find"),count:tr("analysis.request.count","Count"),track:tr("analysis.task.track","Track")},task.action)],[tr("analysis.task.result_role","Result object"),roleName(task.output?.role_id),true],[tr("analysis.task.output","Output format"),label({answer:tr("analysis.task.answer","Answer"),matches:tr("analysis.task.matches","Condition results"),tracks:tr("analysis.task.tracks","Track results")},task.output?.kind)],[tr("analysis.task.aggregate","Counting method"),task.aggregate?countLabel(task.aggregate.scope):undefined],...(!basicRole(role)?[[tr("analysis.detail.input","Input"),arr(task.inputs).map(i=>i.input_id).join(', ')]]:[])])
      +(task.aggregate?.scope==='unique_tracks'?('<p class="pt-unknown">'+esc(tr("analysis.task.unique_note","Distinct tracks may not equal distinct objects. Occlusion or re-entry can split one object into several tracks."))+'</p>'):'')
      +('<h4>'+esc(tr("analysis.task.objects","Objects and conditions"))+'</h4><div class="pt-cards">')+roles.map(role=>'<article class="pt-card"><strong data-preserve-text>'+esc(literalLabel(valueNames,role.concept))+'</strong>'+facts([...(!basicRole(audience)?[[tr("analysis.task.role","Role"),role.role_id,true]]:[]),[tr("analysis.task.parent","Parent object"),role.parent_role_id?roleName(role.parent_role_id):undefined,true]])+'</article>').join('')+'</div>'
      +(arr(task.conditions).length?'<ul class="pt-conditions">'+task.conditions.map(c=>'<li><strong data-preserve-text>'+esc(roleName(c.role_id))+'</strong>: '+esc(label(attributeNames,c.attribute||tr("analysis.task.text","Text")))+' <span data-preserve-text data-task-condition-value>'+esc(c.attribute&&Object.hasOwn(valueNames,c.value)?label(valueNames,c.value):display(c.value))+'</span> ('+esc(label({contains:tr("analysis.request.contains","Contains"),equals:tr("analysis.task.equals","Equals"),not_equals:tr("analysis.task.not_equals","Does not equal")},c.operator))+')'+facts([...(!basicRole(role)?[[tr("analysis.detail.condition_id","Condition ID"),c.condition_id]]:[]),[tr("analysis.task.case","Letter case"),c.case_sensitive===undefined?undefined:c.case_sensitive?tr("analysis.task.case_sensitive","Case-sensitive"):tr("analysis.task.case_insensitive","Case-insensitive")]])+'</li>').join('')+'</ul>':('<p>'+esc(tr("analysis.task.no_conditions","No additional attribute or text conditions."))+'</p>'))
      +(task.match?('<p><strong>'+esc(tr("analysis.task.combine","Combined conditions:"))+'</strong> ')+esc(task.match.semantics==='legacy_min_groups'?tr("analysis.task.legacy_match","Legacy relaxed match: {count} conditions / {conditions}",{count:task.match.min_true,conditions:arr(task.match.condition_ids).join(', ')}):tr("analysis.task.strict_match","Strict match: {condition}",{condition:matchText(task.match.expr)}))+'</p>':'')
      +("<h4>"+esc(tr("analysis.task.constraints","Execution limits"))+"</h4>")+(task.constraints?facts(Object.entries(task.constraints).map(([key,value])=>[label({commercial_only:tr("analysis.task.commercial_only","Models allowing commercial use only"),execution:tr("analysis.task.execution","Execution location"),max_memory_mb:tr("analysis.task.memory","Memory limit (MB)"),max_latency_ms:tr("analysis.task.latency","Processing time limit (ms)"),max_external_cost_usd:tr("analysis.task.cost","External API cost limit (USD)")},key),typeof value==='boolean'?(value?tr("analysis.task.yes","Yes"):tr("analysis.task.no","No")):value])):('<p>'+esc(tr("analysis.task.no_constraints","No constraints recorded. Check that your conditions and intended use are included."))+'</p>'))
      +(arr(interpretation?.assumptions).length?("<h4>"+esc(tr("analysis.task.assumptions","Interpretation assumptions"))+"</h4>")+bullets(interpretation.assumptions):'')
      +(arr(interpretation?.repairs).length?("<h4>"+esc(tr("analysis.task.repairs","Format corrections"))+"</h4>")+bullets(interpretation.repairs):'')
      +details('task-json',tr("analysis.task.raw","Raw task specification"),raw(task))+renderInterpretationWarnings(interpretation)+renderUnexpressedHints(task,interpretation,taskSha256);
  }
  function renderQualityMetrics(metrics) {
    const rows=metrics&&typeof metrics==='object'&&!Array.isArray(metrics)?Object.entries(metrics):[];
    if(!rows.length)return '';
    const cells=rows.map(([key,value])=>{
      const attrMetric=/^[^:]+:[^=]+=/.test(key),unreliable=typeof value==='string'&&/^unreliable(?:\(|$)/.test(value);
      let state=tr("analysis.quality.server","Server measurement"),shown=display(value),tone='';
      if(typeof value==='string'&&/^unmeasured(?:\(|$)/.test(value)){state=tr("analysis.quality.unmeasured","Not measured");shown=value==='unmeasured'?tr("analysis.quality.unmeasured_note","No measurement evidence for this condition."):value;tone='attention';}
      else if(unreliable){state=tr("analysis.quality.unreliable","Unreliable measurement");shown=value; tone='attention';}
      else if(attrMetric&&typeof value==='number'&&value>=0&&value<=1){state=tr("analysis.quality.precision","Measured precision");shown=String(value);}
      const negativeSuffix=(root.EfantasLegacyKorean?.["c187.renderer.negative_suffix"]??" (not)");
      const shownKey=key.endsWith(negativeSuffix)?key.slice(0,-negativeSuffix.length)+tr('analysis.quality.negative_suffix'," (not)"):key;
      return '<tr><th scope="row">'+esc(copy(shownKey))+'</th><td>'+badge(state,tone)+'</td><td>'+esc(shown)+'</td></tr>';
    }).join('');
    return ("<div class=\"pt-quality-metrics\"><h4 data-help-label>"+esc(tr("analysis.quality.precision","Measured precision"))+"</h4><p class=\"pt-muted\">"+esc(tr("analysis.quality.metric_note","Precision describes the evaluation dataset, not accuracy on this input or an individual detection score."))+("</p><div class=\"pt-table-scroll\"><table><thead><tr><th scope=\"col\">"+esc(tr("analysis.quality.metric_key","Condition or metric"))+"</th><th scope=\"col\">"+esc(tr("analysis.quality.metric_state","Measurement status"))+"</th><th scope=\"col\">"+esc(tr("analysis.quality.metric_value","Value"))+"</th></tr></thead><tbody>"))+cells+'</tbody></table></div></div>';
  }
  function renderReadiness(readiness,quality,inputKind='image',plan=null,context=null) {
    const reasonsHtml=arr(readiness?.reasons).map((reason,index)=>{
      const required=readiness.state==='needs_setup',target=required?preparationTarget(reason,plan):null;
      return '<section class="pt-setup-reason">'+(target?'<h4>'+esc(preparationTitle(target))+' '+badge(tr('analysis.prepare.required',"Required for this request"),'attention').replace('<span ','<span data-help-label ')+'</h4>':'')+'<p>'+esc(copy(reason.message))+'</p>'+(target?preparationButton(target):'')+details('preparation-reason-'+index,tr('analysis.prepare.technical',"Details"),facts([[tr('analysis.ready.reason_code',"Reason code"),reason.code],[tr('analysis.ready.block',"Affected block"),reason.node_id],[tr('analysis.ready.feature',"Required feature"),reason.required_capability]]))+(reasons[reason.code]?'<p class="pt-muted">'+esc(tr('analysis.reason.'+reason.code,reasons[reason.code]))+'</p>':'')+renderIdentityPolicy(reason.code)+'</section>';
    }).join('');
    const readinessBody=readiness?reasonsHtml+(arr(readiness.alternatives).length?'<h4>'+esc(tr('analysis.ready.alternatives',"Alternatives"))+'</h4>'+bullets(readiness.alternatives):'')+(arr(readiness.reasons).some(r=>['policy_identity_disabled','policy_identity_realtime_disabled'].includes(r.code))?button('identity-settings',tr("analysis.ready.identity_settings","Open identity settings")):'')+(readiness.state==='needs_setup'?(!arr(readiness.reasons).length?preparationButton({route:'preparation'}):'')+'<p class="pt-muted">'+esc(tr('analysis.prepare.review_note',"After preparation, review the request and create a new plan. Analysis will not start automatically."))+'</p>':'')+(arr(readiness.reasons).some(r=>r.code==='ocr_model_missing'||r.code==='dependency_missing')?details('ocr-preparation',tr("analysis.ready.ocr","Prepare OCR on the server"),('<p>'+esc(tr("analysis.ready.ocr_note","If OCR packages or models are missing, ask the server administrator to run the command below. This screen does not run installation commands."))+'</p><code>bash deploy/pc_tools/install_ocr.sh --python &lt;'+esc(tr('analysis.ready.server_python',"server Python path"))+'&gt;</code>')):''):'';
    const qualityBody=quality?("<p>"+esc(tr("analysis.quality.note","A runnable plan does not guarantee accurate results."))+"</p>")+(!quality.confirmed?'<p class="pt-unknown">'+esc(tr("analysis.quality.input_unverified","Accuracy for this {input} is unverified. Existing measurements may not apply to it.",{input:inputKind==='video'?tr('analysis.detail.video',"video"):inputKind==='image'?tr('analysis.detail.photo',"image"):inputKind}))+'</p>':'')+facts([[tr("analysis.quality.basis","Evidence type"),label({none:tr("analysis.quality.basis_none","None"),probe:tr("analysis.quality.basis_probe","Probe result"),measured:tr("analysis.quality.basis_measured","Measurement result")},quality.basis)],[tr("analysis.quality.scope","Scope"),quality.scope]])+renderQualityMetrics(quality.metrics)+(quality.metrics?details('quality-metrics',tr("analysis.quality.raw","Raw quality metrics"),raw(quality.metrics)):''):'';
    return '<section class="pt-readiness-summary"><div class="pt-button-row">'
      +(readiness?badge(label(readyLabels,readiness.state),readiness.state==='ready'?'success':'attention'):'')
      +(quality?badge(quality.confirmed?tr("analysis.quality.yes","Quality evidence available"):tr("analysis.quality.no","Accuracy not verified"),quality.confirmed?'':'attention'):'')+'</div>'
      +(quality?'<p class="pt-quality-notice" data-quality-notice>'+esc(tr('analysis.quality.always_note',"Being ready or finished does not guarantee accurate results."))+'</p>':'')
      +(readinessBody?'<div class="pt-readiness-reasons">'+readinessBody+'</div>':'')
      +(quality?renderCollectedExclusion(quality,plan,context):'')
      +(quality?details('plan-quality',tr('analysis.quality.details',"Accuracy information and measurement evidence"),qualityBody):'')+'</section>';
  }
  function renderCollectedExclusion(quality,plan,context) {
    // Older plans can record an exclusion without recording its cause. The
    // input type and legacy scope sentence cannot supply that missing fact.
    let statement=null,reason=null;
    if(context&&Object.hasOwn(context,'plan_facts')){
      const f=context.plan_facts;
      if(f&&plan&&f.plan_id===plan.plan_id&&Number.isSafeInteger(f.plan_revision)&&f.plan_revision===plan.plan_revision&&Number.isSafeInteger(f.excluded_references)&&f.excluded_references>0){
        statement=tr('analysis.identity.exclusion_count',"Collected references excluded from this plan: {count}.",{count:f.excluded_references});
        if(Object.hasOwn(f,'excluded_by'))reason=['collect_enabled','collected_realtime_enabled'].includes(f.excluded_by)?f.excluded_by:null;
      }
    }else{
      const pattern=root.EfantasLegacyKorean?.['plan.collected_exclusion_pattern'];
      if(typeof quality?.scope==='string'&&typeof pattern==='string'&&pattern.length){
        try{statement=quality.scope.match(new RegExp(pattern))?.[0]||null;}catch(_){statement=null;}
      }
    }
    const heading=reason==='collected_realtime_enabled'?tr('analysis.identity.exclusion_heading',"Some references were excluded from this live analysis"):tr('analysis.identity.exclusion_general_heading',"Some references were excluded from this analysis");
    const note=reason==='collect_enabled'?tr('analysis.identity.exclusion_collect_note',"Collected references were excluded because collection is disabled or its consent is pending. Check settings and consent, then create a new plan."):reason==='collected_realtime_enabled'?tr('analysis.identity.exclusion_note',"Only references you added directly are used. To use collected references, give separate consent in settings and create a new plan."):tr('analysis.identity.exclusion_unknown_note',"The exclusion reason is unavailable. Check identity settings and references, then create a new plan.");
    return statement?'<aside class="pt-collected-exclusion" role="status"><strong>'+esc(heading)+'</strong><p>'+esc(copy(statement))+'</p><p>'+esc(note)+'</p>'+button('identity-settings',tr("analysis.ready.identity_settings","Open identity settings"))+'</aside>':'';
  }
  function renderIdentityPolicy(code) {
    if(code==='policy_person_phrase_disabled')return ('<aside class="pt-identity-policy"><h4>'+esc(tr("analysis.identity.phrase_heading","Check free-text person settings"))+'</h4><p>'+esc(tr("analysis.identity.phrase_note","Free-text person conditions, such as age or posture, are off by default. They are separate from face identification and require agreement to the server’s terms."))+'</p>')+button('identity-settings',tr("analysis.identity.phrase_action","Open free-text person settings"))+('<p class="pt-muted">'+esc(tr("analysis.identity.phrase_review","After changing settings, review the request and create a new plan. This button only opens settings."))+'</p></aside>');
    if(['person_description_in_concept','person_targets_in_object_plan'].includes(code))return ('<aside class="pt-identity-policy"><h4>'+esc(tr("analysis.identity.person_heading","Review the request as a person search"))+'</h4><p>')+(code==='person_description_in_concept'?tr("analysis.identity.person_concept","Set the target to a person and add descriptions such as age or posture as separate conditions."):tr("analysis.identity.person_plan","A possible person was found in an object plan. Submit a person request instead of reusing this object plan."))+'</p>'+button('new-plan-review',tr("analysis.identity.review_action","Review request conditions"))+('<p class="pt-muted">'+esc(tr("analysis.identity.review_note","Opens interpretation review. If objects or conditions differ, edit the request and interpret it again. Previous runs are not restarted automatically."))+'</p></aside>');
    if(!['policy_identity_collected_realtime_disabled','policy_collect_disabled'].includes(code))return '';
    return ('<aside class="pt-identity-policy"><h4>'+esc(tr("analysis.identity.choice_heading","Choose one of these options"))+'</h4><p>'+esc(code==='policy_collect_disabled'?tr("analysis.identity.policy_collect_note","All references for this person were collected online and cannot be used for this analysis. Check collection settings and consent, or add a reference directly."):tr("analysis.identity.collected_note","All references for this person were collected online, so live analysis cannot use them with the current settings. Photos and recorded videos can use them."))+'</p><div class="pt-button-row">')+button('identity-settings',tr("analysis.identity.collected_action","Enable collected references in settings"))+button('identity-references',tr("analysis.identity.reference_action","Add references directly"))+('</div><p class="pt-muted">'+esc(tr("analysis.identity.collected_review","After changing settings or references, review the request and create a new plan. These buttons do not start identification or analysis."))+'</p></aside>');
  }
  function videoNodeFacts(node) {
    const p=node.params||{};
    if(node.block==='source.session')return facts([[tr("analysis.plan.duration","Observation duration (seconds)"),p.duration_s],[tr("analysis.plan.from_frame","Starting session frame"),p.from_seq]])+('<p>'+esc(tr("analysis.plan.session_note","Observes the capture session on the connected server."))+'</p>');
    if(node.block==='source.video')return facts([[tr("analysis.plan.sample_fps","Target sample rate (frames/second)"),p.sample_fps,false,"analysis.plan.sample_fps"],[tr("analysis.plan.max_samples","Maximum sampled frames"),p.max_samples,false,"analysis.plan.max_samples"]])+('<p class="pt-muted">'+esc(tr("analysis.plan.sample_note","Long videos may use wider sampling intervals. Check the completed run for the actual processing rate."))+'</p>');
    if(node.block==='track.video')return facts([[tr("analysis.plan.detector","Detector type"),label({coco:tr("analysis.plan.coco","Registered detector"),open:tr("analysis.plan.open","Open-vocabulary detection")},p.detector)],[tr("analysis.plan.score","Detection threshold"),p.score_min,false,"analysis.plan.score"],[tr("analysis.plan.iou","Box overlap threshold"),p.iou_min,false,"analysis.plan.iou"],[tr("analysis.plan.max_gap","Allowed tracking gap (seconds)"),p.max_gap_s,false,"analysis.plan.max_gap"],[tr("analysis.plan.min_frames","Minimum observed frames"),p.min_frames,false,"analysis.plan.min_frames"],[tr("analysis.plan.link","Appearance linking"),p.link],[tr("analysis.plan.link_gap","Maximum re-entry linking gap (seconds)"),p.link_max_gap_s],[tr("analysis.plan.appearance_gap","Appearance interval gap (seconds)"),p.appearance_gap_s],[tr("analysis.plan.crop_max","Maximum crop side"),p.obs_max_side],[tr("analysis.plan.selection","Selected object"),p.select?JSON.stringify(p.select):undefined],[tr("analysis.plan.targets","Target objects"),arr(p.detector==='open'?p.queries:p.classes).join(', ')]])+('<p class="pt-muted">'+esc(tr("analysis.plan.readonly_note","Overlap and gap thresholds are read-only. Only settings allowed by the server can be changed below."))+'</p>');
    return '';
  }
  function renderPlan(plan,readiness,run,context=null) {
    const nodes=arr(plan?.nodes), nodeStates=new Map(arr(run?.node_states).map(n=>[n.node_id,n.state]));
    return renderReadiness(readiness || plan?.readiness,plan?.quality,planIsVideo(plan)?'video':'image',plan,context)
      +(plan?facts([[tr("analysis.plan.id","Plan ID"),plan.plan_id],[tr("analysis.plan.revision","Plan version to review"),plan.plan_revision]])+'<div class="pt-graph" aria-label="'+esc(tr("analysis.plan.graph_label","{input} analysis blocks",{input:planIsVideo(plan)?tr('analysis.detail.video',"video"):tr('analysis.detail.photo',"image")}))+'">'+nodes.map(n=>{const state=nodeStates.get(n.node_id)||'pending';return '<article class="pt-node '+esc(state)+'" data-key="photo-node-'+esc(n.node_id)+'"><h4>'+esc(label(blocks,n.block))+'</h4>'+badge(label(states,state),state==='running'?'current':state==='succeeded'?'success':'')+facts([[tr("analysis.plan.block_id","Block ID"),n.node_id],[tr("analysis.plan.model","Model"),n.model?.card_id],[tr("analysis.plan.model_version","Model version"),n.model?.revision],[tr("analysis.plan.score","Detection threshold"),n.block==='track.video'?undefined:n.params?.score_min,false,"analysis.plan.score"],[tr("analysis.plan.verifier","Attribute verifier"),n.block==='attribute.clip'?(n.params?.verifier?.card_id||tr("analysis.plan.unused","Not used")):undefined]])+videoNodeFacts(n)+(n.block==='detect.open'?('<p class="pt-open-query">'+esc(tr("analysis.plan.english_query","English query:"))+' <strong>')+esc(arr(n.params?.queries).join(', '))+'</strong></p>':'')+(['attribute.clip','attribute.color'].includes(n.block)&&n.params?.target_type==='object'?facts([[tr("analysis.plan.attribute_object","Object for attribute checks"),n.params.object_noun]]):'')+(n.block==='attribute.clip'?facts([[tr("analysis.plan.attribute_vocabulary","Attribute vocabulary"),n.params?.domain==='warehouse_demo'?tr("analysis.plan.warehouse","Warehouse safety (example)"):n.params?.domain==='urban_street'?tr("analysis.plan.urban","Urban street"):n.params?.domain],[tr("analysis.plan.attribute_version","Attribute vocabulary version"),n.params?.domain_version]]):'')+(n.block==='attribute.color'?facts([[tr("analysis.plan.rule","Rule used"),tr("analysis.plan.pixel_rule","Built-in pixel color rule")],[tr("analysis.plan.present_ratio","Color ratio for true"),n.params?.present_min],[tr("analysis.plan.absent_ratio","Color ratio for false"),n.params?.absent_max]])+('<p>'+esc(tr("analysis.plan.pixel_note","Uses pixel color ratios, not model similarity. Built-in rules do not appear in the model license list."))+'</p>'):'')+(n.block==='identity.face'?facts([[tr("analysis.plan.references","Reference faces"),arr(n.params?.references).length],[tr("analysis.plan.reference_rule","Reference comparison rule"),n.params?.reference_rule==='centroid'?tr("analysis.plan.centroid","Compare with the mean reference features"):n.params?.reference_rule==='max'?tr("analysis.plan.max_reference","Use the highest reference score"):n.params?.reference_rule],[tr("analysis.plan.terms_version","Accepted terms version"),n.params?.terms_version]])+(n.params?.reference_rule==='centroid'?('<p class="pt-muted">'+esc(tr("analysis.plan.centroid_note","Compares with averaged reference face features. More references do not establish identity or guarantee accuracy."))+'</p>'):n.params?.reference_rule==='max'?('<p class="pt-muted">'+esc(tr("analysis.plan.max_reference_note","Uses the highest comparison score among references. It does not establish identity or guarantee accuracy."))+'</p>'):''):'')+(n.block==='aggregate.count'&&n.params?.same_identity===true?('<p class="pt-unknown">'+esc(tr("analysis.plan.identity_count_note","Groups fragments classified as the same reference person. This differs from counting track IDs, and identity classifications may be wrong."))+'</p>'):'')+details('node-'+n.node_id,tr("analysis.plan.details","Details"),facts([[tr("analysis.plan.block","Block"),n.block],[tr("analysis.plan.version","Version"),n.block_version],[tr("analysis.plan.model_version","Model version"),n.model?.revision]])+raw(n.params))+'</article>';}).join('')+'</div>'
      +details('plan-edges',tr("analysis.plan.edges","Block connections"),'<ul>'+arr(plan.edges).map(e=>'<li><code>'+esc(e.from.node_id+'.'+e.from.port)+'</code> → <code>'+esc(e.to.node_id+'.'+e.to.port)+'</code></li>').join('')+'</ul>')
      +details('licenses',tr("analysis.plan.licenses_count","Model licenses ({count})",{count:arr(plan.licenses).length}),arr(plan.licenses).map(l=>'<article class="pt-card"><h4>'+esc(l.card_id)+'</h4>'+facts([[tr("analysis.plan.license","License"),l.license],[tr("analysis.plan.commercial","Commercial use"),label({allowed:tr("analysis.plan.commercial_allowed","Recorded as allowed"),conditional:tr("analysis.plan.commercial_conditional","Recorded as conditional"),noncommercial:tr("analysis.plan.noncommercial","Noncommercial use"),unknown:tr("analysis.plan.commercial_unknown","Unverified")},l.commercial_use)]])+bullets(l.obligations)+arr(l.evidence).map(e=>facts([[tr("analysis.plan.evidence_source","Source"),e.url],[tr("analysis.plan.description","Description"),e.description]])).join('')+'</article>').join('')+("<p>"+esc(tr("analysis.plan.license_note","License information is supplied by the server. Check the terms before use."))+"</p>"))
      +details('plan-json',tr("analysis.plan.raw","Raw plan"),raw(plan)):'');
  }
  const planScope = state => JSON.stringify([state.server_instance_id,state.input?.input_id,state.task?.task_id,state.plan?.plan_id,state.plan?.plan_revision]);
  function planEditSupport(capabilities) {
    const allowed=capabilities?.plan_edits?.allowed,result={};
    if(!allowed||typeof allowed!=='object'||Array.isArray(allowed))return result;
    const detector=arr(allowed.detector?.values).filter(value=>['coco','open'].includes(value));
    if(detector.length)result.detector={values:detector,meaning:allowed.detector.meaning};
    const score=allowed.score_min;
    if(score&&Number.isFinite(score.min)&&Number.isFinite(score.max)&&score.min>=0.1&&score.max<=0.9&&score.min<=score.max)result.score_min={min:score.min,max:score.max,meaning:score.meaning,defaults:Object.fromEntries(Object.entries(score.defaults||{}).filter(([key,value])=>['coco','open'].includes(key)&&Number.isFinite(value)&&value>=score.min&&value<=score.max))};
    const verifier=arr(allowed.verifier?.values).filter(value=>typeof value==='boolean');
    if(verifier.length)result.verifier={values:verifier,meaning:allowed.verifier.meaning};
    const duration=allowed.duration_s;
    if(duration&&Number.isFinite(duration.min)&&Number.isFinite(duration.max)&&duration.min>=5&&duration.max<=600&&duration.min<=duration.max)result.duration_s={min:duration.min,max:duration.max,meaning:duration.meaning};
    return result;
  }
  function planEditorUnavailable(state) {
    const detectors=arr(state.plan?.nodes).filter(node=>['detect','detect.open','detect.hf','detect.example','track.video'].includes(node.block));
    // The published editor only selects coco/open. Never turn a registered,
    // reference, missing or ambiguous detector into an implicit coco override.
    if(detectors.length!==1||!['coco','open'].includes(detectorKind(detectors[0])))return tr('analysis.editor.preserve_model',"The current model is kept. Execution settings for this plan cannot be changed here.");
    return null;
  }
  function checkedPlanEdits(state,overrides,support) {
    const detector=currentDetector(state.plan),values={};
    if(support.detector)values.detector=detectorKind(detector);
    if(support.score_min)values.score_min=detector?.params?.score_min;
    if(support.duration_s)values.duration_s=arr(state.plan?.nodes).find(node=>node.block==='source.session')?.params?.duration_s;
    if(support.verifier)values.verifier=arr(state.plan?.nodes).some(node=>node.block==='attribute.clip'&&!!node.params?.verifier);
    Object.assign(values,overrides);
    const valid=Object.entries(values).every(([name,value])=>['score_min','duration_s'].includes(name)?support[name]&&Number.isFinite(value)&&value>=support[name].min&&value<=support[name].max:support[name]?.values.includes(value));
    return {values,valid};
  }
  function renderPlanEditor(state,overrides) {
    if(!state.plan)return '';
    const support=planEditSupport(state.capabilities),scope=planScope(state),locked=state.busy||state.connection!=='ready'||!state.can_write||state.supported!==true||!!state.pending_command||activeStates.has(state.run?.state);
    const current=currentDetector(state.plan);if(planIsVideo(state.plan))delete support.verifier;if(!arr(state.plan?.nodes).some(n=>n.block==='source.session'))delete support.duration_s;
    const choice=(name,value,text,selected)=>button('plan-edit-choice',text,locked,' data-value="'+esc(JSON.stringify({scope,name,value}))+'" aria-pressed="'+selected+'"');
    let html=('<section class="pt-plan-editor" aria-label="'+esc(tr("analysis.editor.label","Execution settings"))+'"><h3>'+esc(tr("analysis.editor.label","Execution settings"))+' <span class="pt-badge">'+esc(tr("analysis.detail.optional","Optional"))+'</span></h3><p>'+esc(tr("analysis.editor.note","Keeps the input, objects, and conditions. Changes only settings allowed by the server. Review the new plan after applying edits."))+'</p>');
    const unavailable=planEditorUnavailable(state);if(unavailable)return html+'<p class="pt-muted">'+esc(unavailable)+'</p></section>';
    if(!Object.keys(support).length)return html+('<p class="pt-muted">'+esc(tr("analysis.editor.unavailable","No editable settings reported by this server."))+'</p></section>');
    if(support.detector)html+=('<fieldset><legend data-help-label>'+esc(tr("analysis.plan.detector","Detector type"))+'</legend><div class="pt-button-row">')+support.detector.values.map(value=>choice('detector',value,value==='coco'?tr("analysis.plan.coco","Registered detector"):tr("analysis.plan.open","Open-vocabulary detection"),value===(overrides.detector??detectorKind(current)))).join('')+'</div><p class="pt-muted">'+esc(copy(support.detector.meaning))+'</p></fieldset>';
    if(support.score_min)html+=("<label for=\"photo-plan-score\" data-help-label>"+esc(tr("analysis.plan.score","Detection threshold"))+"</label><input type=\"number\" id=\"photo-plan-score\" data-plan-edit-field=\"score_min\" data-plan-scope=\"")+esc(scope)+'" min="'+support.score_min.min+'" max="'+support.score_min.max+'" step="0.01" value="'+esc(Object.hasOwn(overrides,'score_min')?overrides.score_min:current?.params?.score_min??'')+'"'+(locked?' disabled':'')+'><p class="pt-muted">'+esc(tr("analysis.editor.range","Allowed range: {min}–{max}.",{min:support.score_min.min,max:support.score_min.max}))+ ' '+esc(copy(support.score_min.meaning))+'</p>';
    if(support.duration_s)html+=('<label for="photo-plan-duration" data-help-label>'+esc(tr("analysis.plan.duration","Observation duration (seconds)"))+'</label><input id="photo-plan-duration" type="number" data-plan-edit-field="duration_s" data-plan-scope="')+esc(scope)+'" min="'+support.duration_s.min+'" max="'+support.duration_s.max+'" value="'+esc(overrides.duration_s??arr(state.plan.nodes).find(n=>n.block==='source.session')?.params?.duration_s??'')+'"'+(locked?' disabled':'')+('><p>'+esc(tr("analysis.editor.duration_note","Review the new plan after changing the observation duration."))+'</p>');
    if(support.verifier)html+=("<fieldset><legend data-help-label>"+esc(tr("analysis.plan.verifier","Attribute verifier"))+"</legend><div class=\"pt-button-row\">")+support.verifier.values.map(value=>choice('verifier',value,value?tr("analysis.editor.use","Use"):tr("analysis.plan.unused","Not used"),value===(overrides.verifier??arr(state.plan.nodes).some(n=>n.block==='attribute.clip'&&!!n.params?.verifier)))).join('')+'</div><p class="pt-muted">'+esc(copy(support.verifier.meaning))+'</p></fieldset>';
    const checked=checkedPlanEdits(state,overrides,support),valid=Object.entries(overrides).length>0&&checked.valid;
    if(!checked.valid)html+='<p class="pt-unknown">'+esc(tr('analysis.editor.invalid_settings',"The plan settings could not be verified. Check the detection score and observation time, or review the request and create a new plan."))+'</p>';
    html+='<div class="pt-button-row">'+button('plan-edit-apply',tr("analysis.editor.apply","Apply edits and create a plan"),locked||!valid,' data-value="'+esc(scope)+'"')+button('plan-edit-discard',tr("analysis.editor.discard","Discard edits"),locked||!Object.keys(overrides).length,' data-value="'+esc(scope)+'"')+'</div>';
    if(Object.keys(overrides).length)html+=('<p class="pt-unknown">'+esc(tr("analysis.editor.pending","You have unapplied edits. Apply them or discard them before starting analysis."))+'</p>');
    return html+'</section>';
  }
  function resultGroups(run,evidence=[]) {
    const items=arr(run?.result?.data?.items),detections=items.filter(i=>i.kind==='detection'),predicates=items.filter(i=>i.kind==='predicate'),counts=items.filter(i=>i.kind==='count');
    const detectionByRef=new Map(),childrenByParent=new Map(),attributesByRef=new Map(),textsByRef=new Map(),evidenceByRef=new Map();
    const append=(map,key,value)=>{if(key===null)return;if(!map.has(key))map.set(key,[]);map.get(key).push(value);};
    for(const d of detections){const key=refKey(d.object_ref);if(key!==null&&!detectionByRef.has(key))detectionByRef.set(key,d);append(childrenByParent,refKey(d.parent_ref),d);}
    for(const item of items){if(item.kind==='attribute')append(attributesByRef,refKey(item.object_ref),item);if(item.kind==='text')append(textsByRef,refKey(item.object_ref),item);}
    for(const e of arr(evidence)){if(e.run_id===run?.run_id&&e.kind==='crop'&&e.input_id===e.object_ref?.input_id&&e.frame_index===e.object_ref?.frame_index)append(evidenceByRef,refKey(e.object_ref),e);}
    const groups=predicates.map(predicate=>{const key=refKey(predicate.object_ref),target=detectionByRef.get(key),children=(childrenByParent.get(key)||[]).map(child=>({detection:child,texts:textsByRef.get(refKey(child.object_ref))||[],evidence:(evidenceByRef.get(refKey(child.object_ref))||[]).filter(e=>equalRef(e.parent_ref,predicate.object_ref))}));return {predicate,target,children,attributes:attributesByRef.get(key)||[],evidence:evidenceByRef.get(key)||[]};});
    const readings=[...textsByRef].flatMap(([key,texts])=>{const target=detectionByRef.get(key);return target&&arr(run?.input_ids).includes(target.object_ref?.input_id)?[{target,texts,parent:detectionByRef.get(refKey(target.parent_ref)),evidence:evidenceByRef.get(key)||[]}]:[];});
    return {groups,counts,readings,unknown:new Set(predicates.filter(p=>p.value==='unknown').map(p=>refKey(p.object_ref)).filter(Boolean)).size,detections};
  }
  function eligibleEvidence(state,evidence) {
    const run=state.run;
    const bound=!!run&&!!evidence&&evidence.run_id===run.run_id&&arr(run.input_ids).includes(evidence.input_id)&&arr(run.result?.evidence_ids).includes(evidence.evidence_id);
    if(!bound)return false;
    return !videoRun(state)||videoTrackGroups(state).some(group=>group.evidence.includes(evidence))||timelineEvidenceBound(state,evidence);
  }
  function safeImage(state,evidence) {
    const url=state.images?.[evidence.evidence_id];
    if(!eligibleEvidence(state,evidence))return '';
    return typeof url==='string'&&/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(url)?url:'';
  }
  function faceBlurSettingsAccess() {
    const current=root.EfantasTaskExtensions?.snapshot?.()?.state;
    const ready=current?.can_open_face_blur===true&&!current.busy&&!!current.identity?.face_blur
      &&typeof root.EfantasPlatform?.taskExtensions?.openFaceBlurSettings==='function';
    const blockers={unsupported:['native.face_blur.unsupported',uiText("native.face_blur.unsupported","The connected server does not provide face blurring settings. Update the server and check again.")],unavailable:['native.face_blur.open_unavailable',uiText("native.face_blur.open_unavailable","Check the analysis server connection first.")],admin_required:['native.face_blur.open_admin',uiText("native.face_blur.open_admin","Use a local server or the app’s SSH connection with settings access.")],request_pending:['native.face_blur.open_pending',uiText("native.face_blur.open_pending","Wait for the current request to finish before opening settings.")],unresolved:['native.face_blur.open_unresolved',uiText("native.face_blur.open_unresolved","Check the unresolved analysis request first.")]};
    const reason=blockers[current?.face_blur_open_blocker||(current?.busy?'request_pending':null)]||['native.face_blur.check_server',uiText("native.face_blur.check_server","Connect to an analysis server to check support and current settings.")];
    return {ready,reason:ready?'':tr(...reason)};
  }
  function faceBlurSettingsControls() {
    const access=faceBlurSettingsAccess();
    return button('face-blur-settings',tr('analysis.face_blur.settings',"Face blurring settings"),!access.ready)
      +(access.reason?'<p class="pt-muted pt-face-blur-blocker" role="status">'+esc(access.reason)+'</p>':'');
  }
  function faceBlurSettingsButton() {
    return '<div class="pt-face-blur-settings" data-photo-face-blur-settings>'+faceBlurSettingsControls()+'</div>';
  }
  function updateFaceBlurSettingsButtons() {
    const html=faceBlurSettingsControls();
    for(const node of root.document?.querySelectorAll?.('[data-photo-face-blur-settings]')||[]){
      if(node.__efantasFaceBlurControls===html)continue;
      node.innerHTML=html;node.__efantasFaceBlurControls=html;
    }
  }
  function renderFaceBlur(meta) {
    const known=meta&&['all','partial','none'].includes(meta.blur)&&['app_identity','app_general','out_identity','out_general','strict','unknown_run'].includes(meta.rule),kind=known?meta.blur:'unknown';
    const messages={all:tr('analysis.face_blur.all',"The server applied face blurring."),partial:tr('analysis.face_blur.partial',"The server applied blurring to some faces."),none:tr('analysis.face_blur.none',"Server face blurring was not applied to this image."),unknown:tr('analysis.face_blur.unknown',"The server did not provide a verified face-blur status for this image.")};
    return '<aside class="pt-face-blur" data-face-blur="'+kind+'"><p>'+esc(messages[kind])+'</p>'+(['all','partial'].includes(kind)?'<p class="pt-muted">'+esc(tr('analysis.face_blur.limitation',"Undetected faces may remain. This does not guarantee full anonymization."))+'</p>':'')+faceBlurSettingsButton()+'</aside>';
  }
  function renderFaceBlurNote(value) {
    if(!value||typeof value!=='object'||typeof value.applied!=='boolean'||typeof value.note!=='string'||!value.note.trim()||value.note.length>4000)return '';
    return '<aside class="pt-face-blur-note" role="note"><p>'+esc(value.note)+'</p>'+faceBlurSettingsButton()+'</aside>';
  }
  function renderImage(state,evidence,alreadyBound=false,options={}) {
    const valid=alreadyBound||eligibleEvidence(state,evidence),source=state.images?.[evidence.evidence_id],url=valid&&typeof source==='string'&&/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(source)?source:'',caption=currentFrameRun(state)?tr("analysis.evidence.current_frame","Captured scene: frame {frame}",{frame:evidence.frame_index})+(evidence.captured_at?' ('+copy(evidence.captured_at)+')':''):evidence.kind==='crop'&&evidence.parent_ref?tr("analysis.evidence.crop","Object crop"):evidence.track_ref?tr("analysis.evidence.track_frame","Representative frame for track {track} ({seconds}s)",{track:evidence.track_ref.track_id,seconds:evidence.pts_s}):evidence.kind==='crop'?tr("analysis.evidence.crop","Object crop"):tr("analysis.evidence.photo","Analyzed image");
    const save=valid?'<div class="pt-evidence-export">'+button('export-evidence',tr("analysis.evidence.export","Save a copy with faces blurred"),state.busy||state.connection!=='ready'||state.evidence_export?.state==='checking',' data-value="'+esc(evidence.evidence_id)+'"')+('<p class="pt-muted">'+esc(tr("analysis.evidence.blur_note","Blurs detected faces and head regions. Undetected faces may remain, and other people may not be fully covered in video frames."))+'</p></div>'):'';
    return (url?'<figure class="pt-evidence '+(options.compact?'pt-primary-evidence ':'')+(evidence.kind==='crop'?'crop':'')+'" data-viewer-key="'+esc('evidence:'+evidence.evidence_id)+'" data-viewer-caption="'+esc(caption)+'"><img src="'+esc(url)+'" alt="'+esc(caption)+'" loading="'+(options.compact?'eager':'lazy')+'" data-image-viewer><figcaption>'+esc(caption)+(!basicRole(options.role||'developer')?'<span>'+esc(evidence.evidence_id)+'</span>':'')+viewLarge(caption)+'</figcaption></figure>'+renderFaceBlur(state.image_blur?.[evidence.evidence_id]):'<p class="pt-muted">'+esc(tr("analysis.evidence.not_loaded","{caption} has not loaded yet.",{caption}))+'</p>'+(valid?button('load-evidence',tr("analysis.evidence.load","Load image"),state.busy||state.connection!=='ready',' data-value="'+esc(evidence.evidence_id)+'"'):''))+(options.compact?details('primary-evidence-save',tr("analysis.evidence.save","Save evidence image"),save):save);
  }
  function primaryEvidence(state) {
    const eligible=arr(state.evidence).filter(e=>eligibleEvidence(state,e)&&['overlay','frame'].includes(e.kind));
    return eligible.find(e=>e.kind==='overlay'&&safeImage(state,e))||eligible.find(e=>safeImage(state,e))||eligible.find(e=>e.kind==='overlay')||eligible[0]||null;
  }
  function renderAnswer(state,role='developer') {
    const run=state.run,result=run?.result;
    if(!result)return '';
    const evidence=primaryEvidence(state);
    return '<div class="pt-answer-body"><div class="pt-answer-heading">'+badge(result.complete?tr("analysis.results.complete","Complete results"):tr("analysis.results.partial","Partial results"),result.complete?'success':'attention')+(run.quality?.confirmed===false?badge(tr("analysis.quality.no","Accuracy not verified"),'attention'):'')+(activeStates.has(run.state)?badge(tr('analysis.state.running',"Analyzing"),'current'):'')+modeBadge(state)+'</div>'
      +(needsConfirmation(state)?('<p class="pt-muted">'+esc(tr("analysis.answer.original_note","This is the original run summary. Check the review ledger below for the current reviewed result."))+'</p>'):'')+'<p class="pt-answer-summary" data-answer-summary>'+esc(copy(result.summary||tr("analysis.results.no_summary","No summary is available. Review the details below.")))+'</p>'+renderScopeNotice(state)
      +(evidence?renderImage(state,evidence,false,{compact:true,role}):'<p class="pt-muted">'+(arr(result.evidence_ids).length?tr("analysis.results.loading_evidence","Loading evidence."):tr("analysis.results.no_image","No evidence image is available for this result."))+'</p>')+'</div>';
  }
  function modeBadge(state) {
    const mode=runMode(state);
    if(!mode)return '';
    if(mode.kind==='frame')return badge(tr('analysis.mode.frame',"One scene · analyzed once"),'pt-run-mode');
    return badge(activeStates.has(state.run?.state)?tr('analysis.mode.watching',"Watching · answers at the end"):mode.seconds?tr('analysis.mode.watched',"Watched {seconds} s · one answer at the end",{seconds:mode.seconds}):tr('analysis.mode.watched_plain',"Watched · one answer at the end"),'pt-run-mode');
  }
  function historyTime(value) {
    if(typeof value!=='string'||!value.trim())return tr("analysis.history.no_time","Time unavailable");
    const date=new Date(value);
    if(!Number.isFinite(date.getTime()))return tr("analysis.history.no_time","Time unavailable");
    return new Intl.DateTimeFormat(root.EfantasLocale?.language()==='en'?'en-US':'ko-KR',{month:'long',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(date);
  }
  function renderHistory(state) {
    return '<div class="pt-history">'+(arr(state.runs).map(row=>{
      const meta=state.run_labels?.[row.run_id],privateLabel=meta?.private===true;
      const request=!privateLabel&&typeof meta?.request==='string'&&meta.request.trim()?meta.request:'';
      const names=arr(meta?.inputs).filter(i=>i&&arr(row.input_ids).includes(i.input_id)&&typeof i.name==='string'&&i.name.trim()).map(i=>i.name);
      const summary=typeof row.result?.summary==='string'&&row.result.summary.trim()?row.result.summary:'';
      return '<article class="pt-history-item">'+button('select-run',request||summary||tr("analysis.history.no_request","Analysis without a recorded request"),state.busy,' data-value="'+esc(row.run_id)+'" aria-pressed="'+(state.selected_run_id===row.run_id)+'"')
        +'<p class="pt-history-meta">'+esc(names.join(', ')||tr("analysis.history.no_input_name","Input name unavailable"))+'<span>'+esc(historyTime(row.created_at))+' : '+esc(label(states,row.state))+'</span></p>'
        +(summary&&summary!==(request||summary)?'<p class="pt-history-summary">'+esc(copy(summary))+'</p>':'')
        +details('history-'+row.run_id,tr("analysis.run.details","Run details"),facts([[tr("analysis.run.id","Run ID"),row.run_id],[tr("analysis.history.request","Request"),privateLabel?tr("analysis.history.private_request","Hidden from the list because the request may contain personal information."):request||tr("analysis.history.request_missing","Request text is not in the list. Select the run to inspect it.")],[tr("analysis.detail.input_id","Input ID"),arr(row.input_ids).join(', ')],[tr("analysis.run.created","Run started"),row.created_at]]))+'</article>';
    }).join('')||('<p class="pt-muted">'+esc(tr("analysis.history.empty","No saved runs yet."))+'</p>'))+'</div>';
  }
  function renderAttribute(item,task,target,role='developer') {
    const requested=arr(task?.conditions).find(c=>c.condition_id===item.condition_id&&c.role_id===target?.role_id);
    return '<article class="pt-attribute" data-photo-attribute="'+esc(item.attribute)+'" data-condition-id="'+esc(item.condition_id)+'" data-object-ref="'+esc(refKey(item.object_ref))+'"><h5>'+esc(label(attributeNames,item.attribute))+'</h5>'+badge(label(truthLabels,item.truth),'pt-verdict '+(item.truth==='true'?'success':item.truth==='unknown'?'attention':item.truth==='false'?'negative':''))+facts([[tr("analysis.detail.condition_id","Condition ID"),item.condition_id],[tr("analysis.attribute.requested","Requested condition"),requested?display(requested.value)+' ('+label({equals:tr("analysis.task.equals","Equals"),not_equals:tr("analysis.task.not_equals","Does not equal")},requested.operator)+')':undefined],[item.attribute==='identity'?tr('analysis.identity.comparison_result',"Comparison result"):tr("analysis.attribute.top_label","Top observed label"),item.attribute==='identity'&&Object.hasOwn(identityValues,item.value)?tr('analysis.identity.value.'+item.value,identityValues[item.value]):item.value],[item.score_kind==='similarity'?tr("analysis.attribute.similarity","Similarity"):item.score_kind==='heuristic'?tr("analysis.attribute.pixel_ratio","Requested color pixel ratio"):tr("analysis.attribute.score","Decision score"),item.score,false,(item.score_kind==='similarity'?null:(item.score_kind==='heuristic'?null:"analysis.attribute.score"))],[tr("analysis.attribute.score_kind","Score type"),label({similarity:tr("analysis.attribute.similarity_kind","Similarity (not accuracy)"),heuristic:tr("analysis.attribute.heuristic_kind","Pixel color rule (not accuracy)"),probability:tr("analysis.attribute.probability_kind","Model score")},item.score_kind)],[tr("analysis.attribute.threshold","Decision threshold"),item.threshold,false,"analysis.attribute.threshold"],[tr("analysis.attribute.dataset","Measurement dataset"),item.dataset||item.calibration?.dataset],[tr("analysis.attribute.model","Model used"),item.model_ref?.card_id],[tr("analysis.plan.model_version","Model version"),item.model_ref?.revision]])+reason(item,role)+('<p class="pt-muted"><span data-help-label>'+esc(tr("analysis.attribute.score","Decision score"))+'</span>'+esc(tr("analysis.attribute.score_note"," is a model output or rule calculation. Similarity measures resemblance; pixel ratio measures color area. Neither is accuracy or measured precision."))+'</p></article>');
  }
  function renderVideoTracks(state,page=0) {
    const groups=videoTrackGroups(state),pages=Math.max(1,Math.ceil(groups.length/24)),current=Math.min(Math.max(0,page),pages-1),start=current*24;
    const nav=button('video-page',tr("analysis.tracks.previous","Previous tracks"),current===0,' data-value="'+esc(JSON.stringify({scope:videoScope(state),page:current-1}))+'"')+button('video-page',tr("analysis.tracks.next","Next tracks"),current===pages-1,' data-value="'+esc(JSON.stringify({scope:videoScope(state),page:current+1}))+'"');
    return ('<section class="pt-video-tracks" aria-label="'+esc(tr("analysis.tracks.label","Video tracks"))+'"><h3>'+esc(tr("analysis.tracks.heading","Representative frames by track"))+'</h3><p class="pt-muted">'+esc(tr("analysis.tracks.note","Occlusion or re-entry can split one object into several tracks. Track numbers apply only to this run. Images load only when requested."))+'</p>')+(groups.length?'<p>'+esc(tr("analysis.tracks.range","Tracks {first}–{last} of {total}",{total:groups.length,first:start+1,last:Math.min(start+24,groups.length)}))+'</p><div class="pt-video-track-list">'+groups.slice(start,start+24).map(({detection:d,evidence})=>{const primary=evidence.filter(e=>!e.parent_ref).slice(0,1),children=evidence.filter(e=>e.kind==='crop'&&e.parent_ref);return '<article class="pt-card pt-video-track" data-video-track="'+esc(trackKey(d.track_ref))+('"><h4>'+esc(tr("analysis.task.track","Track"))+' ')+esc(d.track_ref.track_id)+': '+esc(label(valueNames,d.label))+'</h4>'+facts([[tr("analysis.tracks.time","Representative time (seconds)"),d.frame_ref.pts_s,false,"analysis.tracks.time"],[tr("analysis.tracks.frame","Representative frame"),d.frame_ref.frame_index],[tr("analysis.detail.detection_score","Detection score"),d.score],[tr("analysis.attribute.score_kind","Score type"),d.score_kind],[tr("analysis.tracks.input","Analyzed input"),d.track_ref.input_id],[tr("analysis.tracks.model","Detection model"),d.model_ref?.card_id]])+(primary.length?primary.map(e=>renderImage(state,e)).join(''):('<p class="pt-muted">'+esc(tr("analysis.tracks.no_evidence","No matching evidence image for this track."))+'</p>'))+children.map(e=>'<div class="pt-child" data-video-child-evidence="'+esc(e.evidence_id)+'"><h5>'+esc(tr('analysis.evidence.crop',"Object crop"))+'</h5>'+renderImage(state,e)+'</div>').join('')+'</article>';}).join('')+'</div><div class="pt-button-row">'+nav+'</div>':('<p>'+esc(tr("analysis.tracks.empty","No tracks to display. Zero can be a valid result. Check the run status and server description."))+'</p>'))+'</section>';
  }
  function sameIdentityCount(state,count) {
    return arr(state.plan?.nodes).some(n=>n.block==='identity.face'&&n.params?.role_id===count.role_id)&&arr(state.plan?.nodes).some(n=>n.block==='aggregate.count'&&n.params?.same_identity===true&&n.params?.role_id===count.role_id&&n.params?.scope===count.scope);
  }
  function renderCount(state,c) {
    if(!c.complete&&needsConfirmation(state)){
      const n=new Set(arr(state.run?.result?.data?.items).filter(i=>i.kind==='attribute'&&i.reason_code==='needs_confirmation').map(i=>refKey(i.object_ref))).size;
      const dc=confirmationBound(state)?state.confirmation.derived?.count:null;
      if(dc?.complete)return '<div class="pt-count"><strong>'+esc(dc.value)+'</strong><span>'+esc(countLabel(dc.scope))+': '+esc(tr("analysis.count.reviewed","Reviewed count"))+'</span></div><p class="pt-muted">'+esc(tr("analysis.count.review_note","Recounted the original run's candidates ({count}) using the review ledger. Reviewers and unresolved conditions are shown below.",{count:n}))+'</p>';
      return '<div class="pt-count"><strong>'+esc(tr("analysis.count.candidates","Candidates needing review: {count}",{count:n}))+'</strong><span>'+esc(countLabel(c.scope))+': '+esc(tr("analysis.count.not_final","Not a final answer"))+'</span></div>';
    }
    return '<div class="pt-count"><strong>'+esc(c.value)+'</strong><span>'+esc(countLabel(c.scope,sameIdentityCount(state,c)))+': '+(c.complete?tr("analysis.count.complete","Count complete"):tr("analysis.count.partial","Partial count"))+'</span></div>';
  }
  function renderResult(state,videoPage=0,options={}) {
    const role=options.role||'developer';
    const run=state.run;if(!run)return '';
    const result=run.result;if(!result)return ('<p>'+esc(tr("analysis.result.no_result","No result yet. Check the run status and error details."))+'</p>');
    const grouped=resultGroups(run,state.evidence),displayedGroups=videoRun(state)?grouped.groups.slice(Math.max(0,videoPage)*24,Math.max(0,videoPage)*24+24):grouped.groups,identity=arr(state.task?.conditions).some(c=>c.attribute==='identity')||arr(state.plan?.nodes).some(n=>n.block==='identity.face');
    return (identity?('<p class="pt-unknown">'+esc(tr("analysis.result.identity_note","Face identification can be wrong. Do not use this result alone to disadvantage someone. It classifies a match to a reference person and does not establish identity."))+'</p>'):'')+(options.headline===false?'':badge(result.complete?tr("analysis.results.complete","Complete results"):tr("analysis.results.partial","Partial results"),result.complete?'success':'attention')+'<p class="pt-request">'+esc(copy(result.summary))+'</p>')
      +grouped.counts.filter(c=>!['unique_tracks','appearances'].includes(c.scope)||c.session_id===run.run_id&&arr(run.input_ids).includes(c.input_id)).map(c=>renderCount(state,c)+facts([[tr("analysis.result.count_target","Counted object"),label(valueNames,c.role_id)],[tr("analysis.result.count_scope","Count scope"),countLabel(c.scope,sameIdentityCount(state,c))]])).join('')
      +(videoRun(state)?('<p class="pt-unknown">'+esc(tr("analysis.result.tracking_note","Distinct tracks do not establish the number of distinct objects. Appearances count track intervals; a broken track can count one object more than once. Check the server summary for concurrent counts and processing scope."))+'</p>')+renderEvidencePaging(state)+(timelineFor(state)?renderTimeline(state,videoPage):renderVideoTracks(state,videoPage)):'')
      +(grouped.counts.length&&grouped.unknown?'<p class="pt-unknown">'+esc(tr("analysis.result.excluded","Undecided objects excluded from the count: {count}.",{count:grouped.unknown}))+'</p>':'')
      +'<p class="pt-muted">'+(grouped.counts.some(c=>c.value===0)?tr("analysis.result.zero_note","Zero can be a valid result. "):'')+(''+esc(tr("analysis.result.complete_note","A completed count means processing has finished. It does not guarantee that no objects were missed."))+'</p>')
      +(!videoRun(state)&&options.primaryEvidence!==false?arr(state.evidence).filter(e=>e.run_id===run.run_id&&['frame','overlay'].includes(e.kind)).map(e=>renderImage(state,e)).join(''):'')
      +(displayedGroups.length?('<h4>'+esc(tr("analysis.result.object_heading","Results by object"))+'</h4><p class="pt-muted">'+esc(tr("analysis.result.object_note","Conditions are grouped for the same object in the same input and frame. Observations of different people or vehicles are not combined."))+'</p><div class="pt-cards pt-object-results">')+displayedGroups.map(group=>'<article class="pt-card" data-photo-result-object="'+esc(refKey(group.predicate.object_ref))+'"><h4>'+esc(label(valueNames,group.target?.label||tr("analysis.result.object","Object")))+' '+esc(group.predicate.object_ref?.object_id)+('</h4><p><strong>'+esc(tr("analysis.result.verdict","Final decision"))+'</strong> ')+badge(label(truthLabels,group.predicate.value),'pt-verdict pt-final '+(group.predicate.value==='true'?'success':group.predicate.value==='unknown'?'attention':group.predicate.value==='false'?'negative':''))+'</p>'+reason(group.predicate,role)
        +arr(group.predicate.condition_results).map(c=>'<p><strong>'+esc(arr(state.task?.conditions).find(condition=>condition.condition_id===c.condition_id)?.kind==='text'?tr("analysis.result.text_condition","Text condition"):tr("analysis.result.attribute_condition","Object attribute condition"))+'</strong>: '+(basicRole(role)?tr("analysis.result.condition_number","Condition {number}",{number:arr(group.predicate.condition_results).indexOf(c)+1}):'<code>'+esc(c.condition_id)+'</code>')+': '+esc(label(truthLabels,c.value))+'</p>'+reason(c,role)).join('')
        +group.evidence.map(e=>renderImage(state,e,false,{role})).join('')
        +(group.attributes.length?('<div class="pt-attributes"><h5 data-help-label>'+esc(tr("analysis.result.attribute_condition","Object attribute condition"))+'</h5>')+group.attributes.map(item=>renderAttribute(item,state.task,group.target,role)).join('')+'</div>':'')
        +(readingRun(state)?[]:group.children).map(child=>'<div class="pt-child"><h5>'+esc(label(valueNames,child.detection.label||'text'))+' '+esc(child.detection.object_ref.object_id)+'</h5>'+child.texts.map(t=>'<p><strong>'+(t.status==='unreadable'?tr("analysis.reading.unreadable","Text could not be read"):esc(display(t.text)))+'</strong></p>'+reason(t,role)).join('')+child.evidence.map(e=>renderImage(state,e,false,{role})).join('')+'</div>').join('')
        +(basicRole(role)?details('object-'+group.predicate.object_ref?.object_id,tr("analysis.result.object_details","Object details"),facts([[tr("analysis.detail.input","Input"),group.predicate.object_ref?.input_id],[tr("analysis.detail.frame","Frame"),group.predicate.object_ref?.frame_index],[tr("analysis.detail.bounds","Original bounds"),group.target?.bbox]])):facts([[tr("analysis.detail.input","Input"),group.predicate.object_ref?.input_id],[tr("analysis.detail.frame","Frame"),group.predicate.object_ref?.frame_index],[tr("analysis.detail.bounds","Original bounds"),group.target?.bbox]]))+'</article>').join('')+'</div>':'')
      +renderReadObjects(state,grouped,role)+renderDetectedObjects(state,grouped)+renderConfirmation(state,role,options.confirmationPage||0,options.confirmationConsent||false)
      +details('result-json',videoRun(state)&&arr(result.data?.items).length>240?tr("analysis.result.raw_limited","Result and original coordinates (first 240 items)"):tr("analysis.result.raw","Result and original coordinates"),raw(videoRun(state)&&arr(result.data?.items).length>240?{...result.data,items:result.data.items.slice(0,240),preview_note:tr("analysis.result.preview_note","Showing the first 240 of {count} items. The full result remains in the server run data.",{count:result.data.items.length})}:result.data));
  }
  const needsConfirmation = state => arr(state.run?.result?.data?.items).some(item=>item.reason_code==='needs_confirmation'||arr(item.condition_results).some(row=>row.reason_code==='needs_confirmation'));
  const confirmationScope = state => JSON.stringify([state.server_instance_id,state.run?.run_id,state.run?.plan_id,state.run?.plan_revision]);
  // Quote IDs bind the provider, model, targets and cost on the server. Display
  // text can change with Accept-Language without changing that authorization.
  const confirmationQuoteBinding = info => {
    const external=arr(info?.methods).find(method=>method.method==='external_vlm');
    return JSON.stringify([external?.quote_id??null,external?.available??null,info?.blocked?.code??null]);
  };
  const quickQuoteBinding = quote => JSON.stringify([quote?.input_id,quote?.text,quote?.available,quote?.quote_id??null]);
  const improvementOptionsBinding = info => JSON.stringify([info?.run_id,arr(info?.options).map(option=>[option.option_id,option.available,option.quote_id])]);
  function quoteErrorBinding(error) {
    if(!error)return null;
    const {message,...binding}=error;
    if(binding.details&&typeof binding.details==='object'&&!Array.isArray(binding.details)){
      const {what_is_sent,...details}=binding.details;
      if(details.estimate&&typeof details.estimate==='object'&&!Array.isArray(details.estimate)){
        const {basis,...estimate}=details.estimate;details.estimate=estimate;
      }
      binding.details=details;
    }
    // Retain numeric evidence, the quote ID and unknown fields. Only the known
    // translated sentences above are presentation; do not erase error details.
    return binding;
  }
  function confirmationBound(state) {
    const info=state.confirmation,run=state.run;
    return !!(run&&run.state==='succeeded'&&info&&info.run_id===run.run_id&&info.server_instance_id===state.server_instance_id&&state.task?.task_id===run.task_id);
  }
  function confirmationTargets(state) {
    if(!confirmationBound(state))return [];
    const known=new Map(arr(state.task.conditions).map(c=>[c.condition_id,c]));
    return arr(state.confirmation.targets).filter(t=>{
      const condition=known.get(t.condition_id),claim=arr(state.confirmation.conditions).find(c=>c.condition_id===t.condition_id);
      const d=arr(state.run.result?.data?.items).find(i=>i.kind==='detection'&&equalRef(i.object_ref,t.object_ref));
      return condition&&claim&&arr(state.run.result?.data?.items).some(i=>i.kind==='attribute'&&equalRef(i.object_ref,t.object_ref)&&i.condition_id===t.condition_id&&i.reason_code==='needs_confirmation')&&condition.attribute===claim.attribute&&JSON.stringify(condition.value)===JSON.stringify(claim.value)&&condition.operator===claim.operator&&d&&t.object_id===t.object_ref?.object_id&&t.crop_uri===`/api/v1/runs/${state.run.run_id}/objects/${t.object_id}/crop.jpg`&&JSON.stringify(d.bbox)===JSON.stringify(t.bbox)&&JSON.stringify(d.frame_ref)===JSON.stringify(t.frame_ref);
    }).sort((a,b)=>a.condition_id.localeCompare(b.condition_id)||a.order-b.order);
  }
  function renderConfirmation(state,role='developer',page=0,externalConsent=false) {
    if(!needsConfirmation(state))return '';
    const blocked=state.busy||!state.can_write||state.connection!=='ready',bound=confirmationBound(state),info=bound?state.confirmation:null;
    let html=('<section id="photo-confirmation" class="pt-confirmation" aria-label="'+esc(tr("analysis.confirmation.label","Free-text condition review"))+'"><h3>'+esc(tr("analysis.confirmation.heading","Review candidates"))+'</h3><p>'+esc(tr("analysis.confirmation.note","Unlisted conditions produce similarity-ranked candidates rather than verified matches. Similarity is not accuracy. Reviews appear separately and keep the original run unchanged."))+'</p>')+button('confirmation-refresh',tr("analysis.confirmation.refresh","Refresh candidates and review status"),state.busy||state.connection!=='ready')+renderError(state.confirmation_error,role);
    if(!info)return html+('<p class="pt-unknown">'+esc(tr("analysis.confirmation.loading","Loading candidates. The count at this stage is not a final answer."))+'</p></section>');
    const provenance=info.counts?.by||{},dc=info.derived?.count;
    html+=('<aside class="pt-confirmation-result"><h4>'+esc(tr("analysis.confirmation.current","Current reviewed result"))+'</h4>')+facts([[tr("analysis.confirmation.matched","Matches conditions"),info.derived?.matched],[tr("analysis.confirmation.unmatched","Does not match"),info.derived?.not_matched],[tr("analysis.confirmation.undecided","Undecided"),info.derived?.undecided],[tr("analysis.confirmation.user_claims","Claims reviewed by you"),provenance.user],[tr("analysis.confirmation.local_claims","Claims reviewed by a local model"),provenance.local_vlm],[tr("analysis.confirmation.external_claims","Claims reviewed by an external model"),provenance.external_vlm],[tr("analysis.confirmation.decided","Already decided by other conditions"),info.counts?.decided_without_confirmation],[tr("analysis.confirmation.improved","Conditions from uncertainty review"),info.counts?.from_improvements]])+(dc?'<p class="pt-derived-count"><strong>'+esc(dc.value===null?tr("analysis.confirmation.no_count","Cannot recount"):dc.complete?dc.value:tr("analysis.confirmation.count_so_far","Reviewed count so far: {count}",{count:dc.value}))+'</strong> : '+esc(countLabel(dc.scope))+' ('+(dc.complete?tr("analysis.confirmation.complete","Review complete"):tr("analysis.confirmation.incomplete","Incomplete"))+')</p>'+('<p>'+esc(copy(dc.note||(!dc.complete?tr("analysis.confirmation.pending_count","Unreviewed candidates or other unknown conditions remain. Do not use this count as a final answer."):'')))+'</p>'):'')+'<p>'+esc(copy(info.summary))+('</p><p class="pt-muted">'+esc(tr("analysis.confirmation.model_note","Model answers of “no” or “unsure” remain unverified. Your review takes priority. The server applies negated conditions."))+'</p></aside>');
    if(info.blocked)html+=renderError(info.blocked,role);
    const job=info.job,running=job?.state==='running';
    if(job)html+='<aside class="pt-confirmation-job" role="status"><h4>'+esc(tr("analysis.confirmation.job_title","Model review: {state}",{state:label(states,job.state)}))+'</h4>'+facts([[tr("analysis.confirmation.method","Review method"),job.method==='local_vlm'?tr("analysis.confirmation.local","Local model"):tr("analysis.confirmation.external","External model")],[tr("analysis.confirmation.provider_model","Actual model used"),job.provider_model],[tr("analysis.confirmation.progress","Review progress"),job.done+' / '+job.total],[tr("analysis.confirmation.model_yes","Claim is true"),job.yes],[tr("analysis.confirmation.model_no","Model answered no"),job.no],[tr("analysis.confirmation.model_unsure","Model was unsure"),job.unsure],[tr("analysis.confirmation.skipped","Skipped candidates"),job.skipped]])+'<progress max="'+esc(Math.max(1,job.total||1))+'" value="'+esc(job.done||0)+'"></progress><p>'+esc(copy(job.summary||''))+'</p>'+(job.error_detail?renderError(job.error_detail,role):'')+(job.stopped_by?renderError(job.stopped_by,role):'')+button('confirmation-cancel',tr("analysis.confirmation.stop","Stop model review"),blocked||!running||!!state.confirmation_command,' data-value="'+esc(confirmationScope(state))+'"')+'</aside>';
    for(const method of arr(info.methods).filter(m=>['local_vlm','external_vlm'].includes(m.method))){
      const local=method.method==='local_vlm',enabled=method.available===true&&!info.blocked&&!running&&!state.confirmation_command;
      html+='<article class="pt-confirmation-method"><h4>'+esc(local?tr("analysis.confirmation.local_title","Review with the server’s local vision model"):tr("analysis.confirmation.external_title","Review with an external vision model"))+'</h4>'+badge(local?tr("analysis.confirmation.local_privacy","Images stay on the server"):tr("analysis.confirmation.external_privacy","Image crops are sent externally"),local?'':'attention')+facts([[tr("analysis.confirmation.provider","Provider"),method.provider],[tr("analysis.plan.model","Model"),method.model_title||method.provider_model],[tr("analysis.confirmation.targets","Candidates for this review"),method.targets],[tr("analysis.confirmation.already_asked","Candidates already answered by this model"),method.already_asked],[tr("analysis.confirmation.seconds","Estimated time (seconds)"),method.estimate?.seconds],...(!local?[[tr("analysis.confirmation.cost","Estimated cost (USD)"),method.estimate?.cost_usd]]:[]),[tr("analysis.confirmation.sent","Data sent"),method.what_is_sent]])+renderFaceBlurNote(method.face_blur)+'<p>'+esc(copy(method.effect||''))+'</p><p class="pt-unknown">'+esc(copy(method.evidence_note||''))+'</p>';
      if(!method.available)html+='<p class="pt-unknown">'+esc(copy(method.why_unavailable||tr("analysis.confirmation.unavailable","Currently unavailable.")))+'</p>'+(local?('<a href="#settings" data-local-llm-open>'+esc(tr("analysis.confirmation.local_prepare","Prepare a local LLM and image input files"))+'</a>'):'');
      if(!local&&info.about==='person')html+=('<p class="pt-person-send" role="note">'+esc(tr("analysis.confirmation.person_send","Image crops containing people are sent to an external provider. They may include faces."))+'</p>');
      if(!local)html+='<label class="pt-check"><input id="photo-confirmation-consent" type="checkbox"'+(externalConsent?' checked':'')+((!enabled&&!state.confirmation_command)||blocked?' disabled':'')+('><span>'+esc(tr("analysis.confirmation.consent","I agree to send these candidate image crops and claims to an external model."))+'</span></label>');
      html+=button(local?'confirmation-local':'confirmation-external',local?tr("analysis.confirmation.run_local","Review candidates with a local model"):tr("analysis.confirmation.run_external","Agree and review with an external model"),blocked||!enabled||!local&&!externalConsent,' data-value="'+esc(confirmationScope(state))+'"')+'</article>';
    }
    if(state.confirmation_command)html+=('<aside class="pt-unknown"><p>'+esc(tr("analysis.confirmation.receipt","The review result has not arrived. No new request is sent automatically. Check the status, then use the same command ID if needed."))+'</p>')+facts([[tr("analysis.confirmation.command_id","Command ID"),state.confirmation_command.command_id]])+(state.confirmation_command.method==='local_vlm'?button('confirmation-resend',tr("analysis.confirmation.recover_local","Check the result with the same local review command"),state.busy||state.connection!=='ready',' data-value="'+esc(confirmationScope(state))+'"'):('<p>'+esc(tr("analysis.confirmation.recover_external_note","Check a fresh quote and consent before resending an external review."))+'</p>')+button('confirmation-resend-external',tr("analysis.confirmation.recover_external","Check the result with the same external review command"),state.busy||state.connection!=='ready'||!externalConsent,' data-value="'+esc(confirmationScope(state))+'"'))+'</aside>';
    const targets=confirmationTargets(state),pages=Math.max(1,Math.ceil(targets.length/12)),index=Math.min(Math.max(0,page),pages-1);
    const user=arr(info.methods).find(m=>m.method==='user'&&m.available===true);
    html+=renderFaceBlurNote(arr(info.methods).find(m=>m.method==='user')?.face_blur);
    if(!state.confirmation_can_user)html+=('<p class="pt-muted">'+esc(tr("analysis.confirmation.permission","Saving your review requires administrator access through a server on this PC or the app’s SSH connection. The app handles the admin token without displaying it or sending it to an LLM."))+'</p>');
    html+='<div class="pt-confirmation-targets">'+targets.slice(index*12,index*12+12).map(t=>{
      const claim=arr(info.conditions).find(c=>c.condition_id===t.condition_id),url=state.confirmation_images?.[t.crop_uri],loaded=typeof url==='string'&&/^data:image\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(url),value=JSON.stringify({scope:confirmationScope(state),object_id:t.object_id,condition_id:t.condition_id});
      return '<article class="pt-card"><h4>'+esc(tr("analysis.confirmation.candidate","Candidate {number}",{number:t.order}))+': '+esc(t.object_id)+('</h4><p class="pt-confirmation-claim"><strong>'+esc(tr("analysis.confirmation.claim","Is this claim true?"))+'</strong><br>')+esc(claim?.claim||'')+'</p>'+(claim?.negate?('<p class="pt-muted">'+esc(tr("analysis.confirmation.negation_note","This is a negated condition. Answer whether the displayed claim is true; the server applies the condition."))+'</p>'):'')+facts([[tr("analysis.attribute.similarity_kind","Similarity (not accuracy)"),t.similarity],[tr("analysis.confirmation.verdict","Claim review"),t.verdict==='true'?tr("analysis.confirmation.true","True"):t.verdict==='false'?tr("analysis.confirmation.false","False"):tr("analysis.confirmation.unverified","Unverified")],[tr("analysis.confirmation.by","Reviewed by"),label({user:tr("analysis.confirmation.user","You"),local_vlm:tr("analysis.confirmation.local","Local model"),external_vlm:tr("analysis.confirmation.external","External model")},t.by||tr("analysis.confirmation.unverified","Unverified"))],[tr("analysis.confirmation.answer_model","Answering model"),t.model||t.asked?.model],[tr("analysis.confirmation.last_answer","Last model answer"),t.asked?.answer],[tr("analysis.confirmation.more","Further review"),t.settled?tr("analysis.confirmation.settled","Result decided by other conditions"):tr("analysis.confirmation.more_note","Review unverified conditions")]])+(t.hint?('<p class="pt-unknown">'+esc(tr("analysis.confirmation.no_hint","The model answered “no”, but this has not been confirmed as false."))+'</p>'):'')+(loaded?'<img class="pt-confirmation-crop" src="'+esc(url)+'" alt="'+esc(tr('analysis.face_blur.candidate_crop',"Image crop for this candidate"))+'">'+renderFaceBlur(state.confirmation_image_blur?.[t.crop_uri]):button('confirmation-crop',tr("analysis.confirmation.load_crop","View candidate image"),state.busy||state.connection!=='ready',' data-value="'+esc(value)+'"'))+'<div class="pt-button-row">'+[['true',tr("analysis.confirmation.vote_true","The claim is true")],['false',tr("analysis.confirmation.vote_false","The claim is false")],['unset',tr("analysis.confirmation.vote_unset","Withdraw my answer")]].map(([verdict,title])=>button('confirmation-review',title,blocked||!loaded||!state.confirmation_can_user||!user||!!info.blocked||!!state.confirmation_command,' data-value="'+esc(JSON.stringify({...JSON.parse(value),verdict}))+'"')).join('')+'</div></article>';
    }).join('')+'</div><div class="pt-button-row">'+button('confirmation-page',tr("analysis.confirmation.previous","Previous candidates"),index===0,' data-value="'+(index-1)+'"')+button('confirmation-page',tr("analysis.confirmation.next","Next candidates"),index===pages-1,' data-value="'+(index+1)+'"')+'</div></section>';
    return html;
  }

  function renderError(error,role='developer',{allowInterpretationRetry=true,interpretationHints=true,showRetryability=false}={}) {
    if(!error)return '';
    if(error.code==='face_safe_unavailable'){
      const reason=error.details?.reason,wording=reason==='models_missing'?tr('analysis.face_blur.models_missing',"The face detector is missing. Download it in face-blurring settings to display this image."):reason==='anonymized_copy_missing'?tr('analysis.face_blur.copy_missing',"A blurred copy is missing. Create new evidence in a new run."):reason==='processing_failed'?tr('analysis.face_blur.processing_failed',"Face blurring failed. The original image was not displayed instead."):tr('analysis.face_blur.unavailable',"The image was not displayed because face-blurring rules could not be met.");
      return '<aside class="pt-error pt-face-blur-error" role="alert"><h3>'+esc(tr('analysis.error.title',"Check this before continuing"))+'</h3><p>'+esc(wording)+'</p>'+faceBlurSettingsButton()+details('face-blur-error',tr('analysis.error.details',"Error details"),'<p>'+esc(copy(error.message))+'</p>'+facts([[tr('analysis.error.code',"Error code"),error.code]])+(error.details?raw(error.details):''))+'</aside>';
    }
    const hints=interpretationHints?{llm_quota_exhausted:tr('analysis.error.llm_quota_exhausted',"Check your LLM account billing and usage limits. You can also use a local LLM or the form below."),llm_failed:tr('analysis.error.llm_failed',"Could not connect to the LLM. Check the connection, then retry or use the form below."),llm_unavailable:tr('analysis.error.llm_unavailable',"No LLM connection is configured on the server. Check the connection settings or use the form below."),local_llm_unavailable:tr('analysis.error.local_llm_unavailable',"The connected server could not prepare the local LLM. Check the server message below, or use an external LLM or the form."),interpretation_invalid:tr('analysis.error.interpretation_invalid',"Could not interpret the request. Rephrase it or use the form below."),plan_revision_conflict:tr('analysis.error.plan_revision_conflict',"The plan version has changed. Review the details and create the plan again."),server_instance_mismatch:tr('analysis.error.server_instance_mismatch',"The connected server has changed. Reconnect to the original server to check the run status.")}:{};
    if(interpretationHints)Object.assign(hints,{"clarification_id_required":tr("analysis.error.clarification_id_required","The clarification information is missing. Update the app and interpret the original request again."),"clarification_id_invalid":tr("analysis.error.clarification_id_invalid","The clarification information is invalid. Interpret the original request again."),"option_id_invalid":tr("analysis.error.option_id_invalid","The option information is invalid. Choose one of the displayed options again."),"clarification_answer_required":tr("analysis.error.clarification_answer_required","Choose an option or enter an explanation, then send it."),"clarification_not_found":tr("analysis.error.clarification_not_found","The clarification record could not be found. Interpret the original request again."),"clarification_expired":tr("analysis.error.clarification_expired","The clarification has expired. Interpret the original request again."),"clarification_mismatch":tr("analysis.error.clarification_mismatch","The request, input, target or references have changed. Interpret the original request again."),"clarification_option_not_found":tr("analysis.error.clarification_option_not_found","That option does not belong to this clarification. Choose from the displayed options."),"reply_too_long":tr("analysis.error.reply_too_long","The additional explanation is too long. Shorten it and send it again.")});
    return '<aside class="pt-error" role="alert"><h3>'+esc(tr('analysis.error.title',"Check this before continuing"))+'</h3><p>'+esc(copy(hints[error.code]||error.message))+'</p>'+(basicRole(role)?details('error-code',tr('analysis.error.show_code',"Show error code"),facts([[tr('analysis.error.code',"Error code"),error.code]])):facts([[tr('analysis.error.code',"Error code"),error.code]]))+(hints[error.code]?'<p>'+esc(copy(error.message))+'</p>':'')+(showRetryability&&typeof error.retryable==='boolean'?facts([[tr('analysis.error.retryability',"Server retry classification"),error.retryable?tr('analysis.error.retryable_true',"Retryable"):tr('analysis.error.retryable_false',"Not retryable")]]):'')+renderIdentityPolicy(error.code)+(error.details?details('error-details',tr('analysis.error.details',"Error details"),raw(error.details)):'')+(error.code==='local_llm_unavailable'?("<p><a href=\"#settings\" data-local-llm-open>"+esc(tr("analysis.llm.prepare","Set up a local LLM"))+"</a></p>"):'')+(allowInterpretationRetry&&error.code==='llm_failed'?button('retry-text',tr('analysis.error.retry',"Retry interpretation")): '')+(interpretationHints&&['clarification_not_found','clarification_expired','clarification_mismatch'].includes(error.code)?button('clarification-resubmit',tr('analysis.clarification.resubmit',"Interpret the original request again")):'')+'</aside>';
  }
  function renderGeneratedLanguageNotice(capabilities) {
    const language=capabilities?.interpretation?.generated_text_language;
    if(language!=='request'&&language!=='source')return '';
    const message=language==='request'
      ?tr('analysis.llm.generated_language.request',"New interpretation explanations are requested in the app language.")
      :tr('analysis.llm.generated_language.source',"Interpretation explanations use the server’s source language.");
    return '<aside class="pt-generated-language" data-generated-text-language="'+language+'"><p class="pt-muted">'+esc(message)+'</p>'
      +details('generated-text-language',tr('analysis.llm.generated_language.more',"About the explanation language"),
        '<p>'+esc(tr('analysis.llm.generated_language.limits',"The model may answer in another language, and some server notices may keep their original language. Existing generated interpretation text stays in the language in which it was created."))+'</p>')+'</aside>';
  }
  function interpretationProfiles(capabilities) {
    const source=capabilities?.interpretation;
    if(source==null)return {declared:false,profiles:['auto'],available:{auto:true}};
    if(typeof source!=='object'||Array.isArray(source)||!Array.isArray(source.profiles)||!source.profiles.length||!source.profiles.every(p=>typeof p==='string')||!source.available||typeof source.available!=='object'||Array.isArray(source.available))return {declared:true,profiles:[],available:{}};
    const profiles=['auto','local','external'].filter(p=>source.profiles.includes(p)&&(!source.sample||p==='auto'));
    return {...source,declared:true,profiles,available:Object.fromEntries(profiles.map(p=>[p,p==='auto'?source.available.auto!==false:source.available[p]===true]))};
  }
  function attributeVocabulary(capabilities,domain='urban_street') {
    const source=capabilities?.attributes,targets={},other=source?.other_domains;
    const chosen=domain==='urban_street'||domain===source?.domain?source:other&&Object.hasOwn(other,domain)?other[domain]:null;
    if(!chosen||!chosen.targets||typeof chosen.targets!=='object'||Array.isArray(chosen.targets)||!Array.isArray(source?.operators))return {targets,operators:[],available:false};
    for(const [target,attributes] of Object.entries(chosen.targets)){
      if(!target||!attributes||typeof attributes!=='object'||Array.isArray(attributes))continue;
      const entries=Object.entries(attributes).filter(([name,values])=>name&&Array.isArray(values)&&values.length&&values.every(v=>typeof v==='string'&&v.length));
      if(entries.length)targets[target]=Object.fromEntries(entries);
    }
    const operators=source.operators.filter(op=>['equals','not_equals'].includes(op));
    return {targets,operators,available:!!Object.keys(targets).length&&!!operators.length,domain,version:chosen.version};
  }
  function openVocabulary(capabilities) {
    return arr(capabilities?.models).filter(model=>model?.block==='detect.open'&&model.open_vocabulary?.language==='en'&&model.open_vocabulary.pattern==='^[a-z][a-z \\-]{0,40}$');
  }
  function objectNounValid(value,capabilities) {
    const noun=typeof value==='string'?value.trim():'';
    if(!/^[a-z][a-z -]{0,40}$/.test(noun)||['person','vehicle','car','truck','bus','motorcycle'].includes(noun))return false;
    return openVocabulary(capabilities).length>0||arr(capabilities?.models).some(model=>model?.block==='detect'&&arr(model.concepts).includes(noun));
  }
  function renderObjectNoun(draft,capabilities) {
    const models=openVocabulary(capabilities),example=models[0]?.open_vocabulary?.example||'cup';
    return ('<label for="photo-object-noun" data-help-label>'+esc(tr("analysis.object.noun_label","English name of the object"))+'</label><input id="photo-object-noun" data-photo-field="objectNoun" value="')+esc(draft.objectNoun)+'" maxlength="41" placeholder="'+esc(tr("analysis.object.example_value","Example: {example}",{example}))+'" spellcheck="false">'
      +('<p class="pt-muted">'+esc(tr("analysis.object.noun_note","For unlisted objects, use an English common noun such as tumbler or cup. Unsupported names are not replaced with different objects. Ask the LLM to translate if needed."))+'</p>')
      +models.map(model=>facts([[tr("analysis.object.model","Open-vocabulary model"),model.card_id],[tr("analysis.object.language","Language"),model.open_vocabulary.language],[tr("analysis.object.pattern","Input format"),model.open_vocabulary.pattern],[tr("analysis.object.example","Example"),model.open_vocabulary.example],[tr("analysis.llm.server_note","Server information"),model.open_vocabulary.note],[tr("group.models","Model preparation"),model.available?tr("setup.state.ready","Ready"):tr("analysis.object.check_plan","Check readiness in the plan")]])).join('')
      +(draft.objectNoun&&!objectNounValid(draft.objectNoun,capabilities)?('<p class="pt-unknown">'+esc(tr("analysis.object.noun_invalid","Use an English common noun of up to 41 characters, with lowercase letters, spaces, or hyphens. For people or vehicles, choose that target above."))+'</p>'):'');
  }
  const improvementKey = target => JSON.stringify([target?.object_id,target?.condition_id]);
  const improvementRunScope = state => JSON.stringify([state.server_instance_id,state.run?.run_id,state.run?.plan_id,state.run?.plan_revision,state.run?.input_ids]);
  const improvementScope = state => JSON.stringify([improvementRunScope(state),state.client_improvement_generation||0]);
  const terminalImprovements = new Set(['succeeded','failed','interrupted']);
  const validQuote = value => typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
  function improvementRecords(state) {
    const records=[...arr(state.improvement_options?.records),...arr(state.improvement_history),state.improvement].filter(record=>record?.run_id===state.run?.run_id&&typeof record.improvement_id==='string');
    return [...new Map(records.map(record=>[record.improvement_id,record])).values()];
  }
  const newImprovementDraft = () => ({option:'',externalConsent:false,labels:{},target:'',page:0});
  function improvementTargets(state) {
    const info=state.improvement_options,run=state.run;
    if(!run||run.state!=='succeeded'||info?.run_id!==run.run_id||info.server_instance_id&&info.server_instance_id!==state.server_instance_id)return [];
    const items=arr(run.result?.data?.items),seen=new Set(),objects=new Map(),attributes=new Map(),conditions=new Map();
    for(const item of items){
      if(item.kind==='detection'&&Number.isInteger(item.object_ref?.frame_index)&&item.object_ref.frame_index>=0&&arr(run.input_ids).length===1&&item.object_ref.input_id===run.input_ids[0]){const key=item.object_ref.object_id;objects.set(key,[...arr(objects.get(key)),item]);}
      if(item.kind==='attribute'){const key=JSON.stringify([refKey(item.object_ref),item.condition_id]);attributes.set(key,[...arr(attributes.get(key)),item]);}
    }
    for(const condition of arr(state.task?.conditions)){const key=JSON.stringify([condition.role_id,condition.condition_id]);conditions.set(key,[...arr(conditions.get(key)),condition]);}
    return arr(info.targets).flatMap(target=>{
      if(!target||typeof target.object_id!=='string'||typeof target.condition_id!=='string'||seen.has(improvementKey(target)))return [];
      seen.add(improvementKey(target));
      const detections=arr(objects.get(target.object_id));
      if(detections.length!==1)return [];
      const detection=detections[0],observations=arr(attributes.get(JSON.stringify([refKey(detection.object_ref),target.condition_id])));
      if(observations.length!==1||observations[0].truth!=='unknown'||!['attribute_unreliable','attribute_low_confidence'].includes(observations[0].reason_code)||observations[0].reason_code!==target.reason_code)return [];
      const requested=arr(conditions.get(JSON.stringify([detection.role_id,target.condition_id])));
      if(state.task?.task_id!==run.task_id||requested.length!==1||requested[0].kind!=='attribute'||requested[0].attribute!==target.attribute||JSON.stringify(requested[0].value)!==JSON.stringify(target.value)||!['equals','not_equals'].includes(requested[0].operator))return [];
      if(Object.hasOwn(target,'crop_uri')&&(!equalRef(target.object_ref,detection.object_ref)||!Array.isArray(target.bbox)||!Array.isArray(detection.bbox)||!target.bbox.every((value,index)=>Number.isFinite(value)&&value===detection.bbox[index])||target.bbox.length!==4||!target.frame_ref||!detection.frame_ref||!['input_id','frame_index','pts_s','width','height','captured_at'].every(key=>target.frame_ref[key]===detection.frame_ref[key])||!Number.isFinite(target.frame_ref.pts_s)||target.frame_ref.pts_s<0||!Number.isInteger(target.frame_ref.width)||target.frame_ref.width<1||!Number.isInteger(target.frame_ref.height)||target.frame_ref.height<1||target.bbox[2]>target.frame_ref.width||target.bbox[3]>target.frame_ref.height||target.frame_ref.input_id!==detection.object_ref.input_id||target.frame_ref.frame_index!==detection.object_ref.frame_index||target.operator!==requested[0].operator||typeof target.crop_uri!=='string'||target.crop_uri!==`/api/v1/runs/${run.run_id}/objects/${target.object_id}/crop.jpg`||/[/?#]/.test(target.object_id)||/[/?#]/.test(run.run_id)))return [];
      return [{...target,detection,observation:observations[0],condition:requested[0]}];
    });
  }
  function targetPreview(state,target) {
    const detection=target.detection,bbox=detection?.bbox;
    if(!Array.isArray(bbox)||bbox.length!==4||!bbox.every(Number.isFinite)||bbox[0]<0||bbox[1]<0||bbox[2]<=bbox[0]||bbox[3]<=bbox[1])return null;
    if(Object.hasOwn(target,'crop_uri')){
      if(!improvementTargets(state).some(item=>improvementKey(item)===improvementKey(target)&&item.crop_uri===target.crop_uri))return null;
      const url=state.improvement_images?.[target.crop_uri];
      return typeof url==='string'&&/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(url)?{kind:'clean-crop',url,bbox}:null;
    }
    const crop=arr(state.evidence).find(e=>e.kind==='crop'&&equalRef(e.object_ref,detection.object_ref)&&e.input_id===detection.object_ref.input_id&&e.frame_index===detection.object_ref.frame_index&&JSON.stringify(e.bbox)===JSON.stringify(bbox)&&safeImage(state,e));
    if(crop)return {kind:'crop',evidence:crop,url:safeImage(state,crop),bbox};
    const frame=arr(state.evidence).find(e=>['frame','overlay'].includes(e.kind)&&e.input_id===detection.object_ref.input_id&&e.frame_index===detection.object_ref.frame_index&&safeImage(state,e));
    const width=frame?.frame_size?.width,height=frame?.frame_size?.height;
    if(!frame||!Number.isInteger(width)||!Number.isInteger(height)||width<1||height<1||bbox[2]>width||bbox[3]>height)return null;
    if(detection.frame_ref&&(detection.frame_ref.width!==width||detection.frame_ref.height!==height||detection.frame_ref.input_id!==frame.input_id||detection.frame_ref.frame_index!==frame.frame_index))return null;
    if(state.input?.input_id===frame.input_id&&state.input.probe&&(state.input.probe.width!==width||state.input.probe.height!==height))return null;
    return {kind:frame.kind,evidence:frame,url:safeImage(state,frame),bbox,width,height};
  }
  function renderTargetPreview(state,target) {
    const preview=targetPreview(state,target),detection=target.detection;
    if(!preview){
      if(Object.hasOwn(target,'crop_uri'))return ('<p class="pt-muted">'+esc(tr('analysis.face_blur.crop_not_loaded',"The target region has not loaded. View the image before reviewing it."))+'</p>')+button('improvement-crop',tr('analysis.face_blur.load_crop',"Load target region"),state.busy||state.connection!=='ready',' data-value="'+esc(JSON.stringify({scope:improvementScope(state),object_id:target.object_id,condition_id:target.condition_id}))+'"');
      const candidates=arr(state.evidence).filter(e=>eligibleEvidence(state,e)&&e.input_id===detection.object_ref.input_id&&e.frame_index===detection.object_ref.frame_index&&(['frame','overlay'].includes(e.kind)||e.kind==='crop'&&equalRef(e.object_ref,detection.object_ref)&&JSON.stringify(e.bbox)===JSON.stringify(detection.bbox)));
      return ('<p class="pt-unknown">'+esc(tr("analysis.improvement.evidence_needed","Load an evidence image showing this object before reviewing it."))+'</p>')+candidates.map(e=>button('load-evidence',tr("analysis.improvement.load_evidence","Load evidence image"),state.busy||state.connection!=='ready',' data-value="'+esc(e.evidence_id)+'"')).join('');
    }
    if(preview.kind==='clean-crop')return '<figure class="pt-review-preview"><img src="'+esc(preview.url)+'" alt="'+esc(tr('analysis.face_blur.target_crop',"Target region for {id}",{id:target.object_id}))+'"><figcaption>'+esc(target.object_id)+': '+esc(tr('analysis.face_blur.crop_note',"The target region has no analysis overlays or margins. Face blurring follows server settings."))+'</figcaption></figure>'+renderFaceBlur(state.improvement_image_blur?.[target.crop_uri]);
    if(preview.kind==='crop')return renderImage(state,preview.evidence);
    const [x1,y1,x2,y2]=preview.bbox;
    return ('<figure class="pt-review-preview"><svg role="img" aria-label="'+esc(tr("analysis.improvement.area_label","Object area for this condition"))+'" viewBox="0 0 ')+preview.width+' '+preview.height+'"><image href="'+esc(preview.url)+'" width="'+preview.width+'" height="'+preview.height+'"/><rect x="'+x1+'" y="'+y1+'" width="'+(x2-x1)+'" height="'+(y2-y1)+'" fill="none" stroke="#efb900" stroke-width="4" vector-effect="non-scaling-stroke"/></svg><figcaption>'+esc(tr("analysis.improvement.outline","Yellow outline: original area of {id}.",{id:target.object_id}))+' '+(preview.kind==='overlay'?tr("analysis.improvement.overlay_note","The image includes analysis overlays."):tr('analysis.face_blur.frame_note',"This is the analyzed scene. Face blurring follows server settings."))+'</figcaption></figure>'+renderFaceBlur(state.image_blur?.[preview.evidence.evidence_id]);
  }
  function renderCollected(collected) {
    if(!collected||typeof collected!=='object'||Array.isArray(collected))return '';
    return ('<h5>'+esc(tr("analysis.improvement.collected","Correction records on the server"))+'</h5>')+facts(Object.entries(collected).map(([name,count])=>[name,tr("analysis.improvement.label_counts","True: {yes} / False: {no}",{yes:display(count?.yes),no:display(count?.no)})]))+('<p class="pt-muted">'+esc(tr("analysis.improvement.collected_note","These counts are records stored on the analysis server. The server allows remeasurement after 20 records per label; they do not guarantee 20 distinct images."))+'</p>');
  }
  function renderImprovementRecord(state,record,role='developer') {
    if(!record||record.run_id!==state.run?.run_id)return '';
    const predicates=arr(state.run.result?.data?.items).filter(item=>item.kind==='predicate');
    const knownState=['running','succeeded','failed','interrupted'].includes(record.state);
    const differentRunning=improvementRecords(state).some(item=>item.state==='running'&&item.improvement_id!==record.improvement_id);
    return '<article class="pt-improvement-record" data-improvement-id="'+esc(record.improvement_id)+'"><h4>'+esc(tr("analysis.improvement.record_title","Server review record {id}",{id:record.improvement_id}))+'</h4>'+badge(knownState?label({running:tr("analysis.improvement.running","Uncertainty review in progress"),succeeded:tr("analysis.improvement.succeeded","Review record completed"),failed:tr("analysis.improvement.failed","Review failed"),interrupted:tr("analysis.improvement.interrupted","Review interrupted")},record.state):tr("analysis.improvement.saved","Saved record: review needed"),record.state==='running'?'current':record.state==='succeeded'?'success':'attention')
      +facts([[tr("analysis.improvement.method","Method"),label({vlm_verify:tr("analysis.improvement.vlm","Review with an external VLM"),user_review:tr("analysis.improvement.user","Review manually")},record.option_id)],[tr("analysis.improvement.run_id","Original run ID"),record.run_id],[tr("analysis.attribute.model","Model used"),record.provider_model]])+(record.summary?'<p>'+esc(copy(record.summary))+'</p>':'')+renderError(record.error,role)
      +(record.binding_unavailable===true?('<p class="pt-unknown">'+esc(tr("analysis.improvement.binding_missing","This older record lacks server and quote details, so it cannot be checked against the approved settings. Review a fresh method and quote before starting again."))+'</p>'):'')
      +(record.state==='running'?('<p>'+esc(tr("analysis.improvement.polling","Checking the existing result. Reopening this screen does not submit another review."))+'</p>'):'')
      +(record.state==='interrupted'?('<p class="pt-unknown">'+esc(tr("analysis.improvement.restart","The server restarted and interrupted this review. It will not restart automatically. Check a fresh method and quote to start again."))+'</p>'):'')
      +button('improvement-record',tr("analysis.improvement.load_record","Load record"),state.busy||state.connection!=='ready'||differentRunning,' data-value="'+esc(JSON.stringify({scope:improvementScope(state),improvement_id:record.improvement_id}))+'"')
      +(arr(record.answers).length?('<div class="pt-table-scroll"><table class="pt-review-table"><thead><tr><th>'+esc(tr("analysis.improvement.target_condition","Object and condition"))+'</th><th>'+esc(tr("analysis.improvement.original_verdict","Original decision"))+'</th><th>'+esc(tr("analysis.improvement.vlm_answer","VLM answer"))+'</th><th>'+esc(tr("analysis.improvement.applied_column","Applied to the review record"))+'</th><th>'+esc(tr("analysis.improvement.evidence","Evidence"))+'</th></tr></thead><tbody>')+record.answers.map(a=>'<tr><th>'+esc(a.object_id)+'<br>'+esc(a.condition_id)+('</th><td>'+esc(tr("analysis.improvement.unknown","Unknown"))+'</td><td>')+esc(label({yes:tr("analysis.improvement.yes","Yes"),no:tr("analysis.improvement.no","No"),unsure:tr("analysis.improvement.unsure","Unsure"),error:tr("analysis.improvement.error","Review error")},a.answer))+'</td><td>'+esc(a.applied===true?tr("analysis.improvement.applied","Applied"):tr("analysis.improvement.not_applied","Not applied"))+'</td><td>'+esc(copy(a.claim||''))+'<br>'+esc(copy(a.reason||''))+'</td></tr>').join('')+('</tbody></table></div><p class="pt-muted">'+esc(tr("analysis.improvement.answers_note","Only VLM “yes” answers are applied to the review record. “No” and “unsure” do not change the original decision. The original run stays unchanged."))+'</p>'):'')
      +(arr(record.reviewed).length?'<div class="pt-cards">'+record.reviewed.map(r=>{const original=predicates.filter(p=>p.object_ref?.object_id===r.object_id);return '<article class="pt-card"><h5>'+esc(r.object_id)+'</h5>'+facts([[tr("analysis.improvement.original_result","Original result"),label(truthLabels,r.original)],[tr("analysis.improvement.reviewed_result","Reviewed result"),label(truthLabels,r.reviewed)],[tr("analysis.improvement.changed_by","Conditions supporting the change"),arr(r.changed_by).join(', ')]])+(original.length!==1||original[0].value!==r.original?('<p class="pt-unknown">'+esc(tr("analysis.improvement.link_note","Check the link between the original and reviewed record. This screen does not change the original result."))+'</p>'):'')+'</article>';}).join('')+'</div>':'')
      +(record.saved!==undefined?facts([[tr("analysis.improvement.saved_labels","Saved labels"),record.saved],[tr("analysis.improvement.rejected_labels","Rejected labels"),arr(record.rejected).length]])+renderCollected(record.collected):'')+'</article>';
  }
  function renderImprovements(state,draft,role='developer') {
    const run=state.run;if(!run?.result)return '';
    const info=state.improvement_options?.run_id===run.run_id?state.improvement_options:null,targets=improvementTargets(state),scope=improvementScope(state);
    const writable=state.connection==='ready'&&state.supported===true&&state.can_write===true&&!state.busy&&!state.pending_command;
    const records=improvementRecords(state),running=records.some(record=>record.state==='running');
    const unresolved=records.some(record=>!['running','succeeded','failed','interrupted'].includes(record.state)&&record.improvement_id!==state.improvement?.improvement_id);
    const quoteInvalid=['quote_changed','quote_required'].includes(state.improvement_error?.code);
    const targetCount=arr(run.result.data?.items).filter(i=>i.kind==='attribute'&&i.truth==='unknown'&&['attribute_unreliable','attribute_low_confidence'].includes(i.reason_code)).length;
    if(!info&&!targetCount&&!state.improvement&&!arr(state.improvement_history).length)return '';
    const choice=(action,text,payload,disabled=false)=>button(action,text,disabled,' data-value="'+esc(JSON.stringify({...payload,scope}))+'"');
    let html=('<section class="pt-improvements" aria-label="'+esc(tr("analysis.improvement.label","Review unknown results"))+'"><h3>'+esc(tr("analysis.improvement.label","Review unknown results"))+' <span class="pt-badge">'+esc(tr("analysis.detail.optional","Optional"))+'</span></h3><p>'+esc(tr("analysis.improvement.note","Review may take time or incur costs. It runs only when you choose a method, and leaves the original result unchanged."))+'</p>')+choice('improvement-options',info||quoteInvalid?tr("analysis.improvement.refresh_options","Refresh review methods"):tr("analysis.improvement.options","Check review methods"),{run_id:run.run_id},state.busy||state.connection!=='ready'||run.state!=='succeeded');
    if(state.improvement_error)html+=renderError(state.improvement_error,role);
    if(quoteInvalid){const fresh=state.improvement_error?.details?.quote||{},estimate=state.improvement_error?.details?.estimate||fresh.estimate||{};html+=('<aside class="pt-unknown"><h4>'+esc(tr("analysis.improvement.quote_heading","Check the updated quote"))+'</h4><p>'+esc(tr("analysis.improvement.quote_note","No external request has started. Check the updated quote, refresh review methods, and agree to the transfer again."))+'</p>')+facts([[tr("analysis.improvement.new_provider","Updated provider"),fresh.provider],[tr("analysis.improvement.new_model","Updated model"),fresh.model],[tr("analysis.improvement.host","Destination host"),fresh.url_host],[tr("analysis.improvement.target_count","Number of objects"),fresh.targets],[tr("analysis.improvement.new_cost","Updated estimated cost (USD)"),estimate.cost_usd],[tr("analysis.improvement.new_calls","Updated estimated calls"),estimate.calls]])+'</aside>';}
    if(unresolved)html+=('<p class="pt-unknown">'+esc(tr("analysis.improvement.unresolved","An existing review status is unknown. Load its record below before starting another review."))+'</p>');
    if(info){
      html+=(info.policy?'<p class="pt-muted">'+esc(copy(info.policy))+'</p>':'')+(info.note?'<p>'+esc(copy(info.note))+'</p>':'');
      if(arr(info.targets).length!==targets.length)html+=('<p class="pt-unknown">'+esc(tr("analysis.improvement.invalid_targets","Some object crops could not be verified. Manual labels cannot be submitted for those conditions."))+'</p>');
      html+='<div class="pt-cards">'+arr(info.options).map(option=>{
        const supported=['vlm_verify','user_review'].includes(option.option_id),estimate=option.estimate||{},trial=option.evidence;
        return '<article class="pt-card"><h4>'+esc(copy(option.title))+'</h4>'+badge(option.sends_external?tr("analysis.improvement.external","Images sent externally"):tr("analysis.improvement.no_external","No external transfer"),option.sends_external?'attention':'')+facts([[tr("analysis.confirmation.cost","Estimated cost (USD)"),estimate.cost_usd],[tr("analysis.improvement.calls","Estimated calls"),estimate.calls],[tr("analysis.improvement.seconds","Estimated processing time (seconds)"),estimate.seconds],[tr("analysis.improvement.minutes","Estimated manual review time (minutes)"),estimate.user_minutes],[tr("analysis.improvement.basis","Estimate basis"),estimate.basis],[tr("analysis.improvement.sent","Data sent"),option.what_is_sent],[tr("analysis.improvement.provider","Provider used"),option.quote?.provider||option.provider],[tr("analysis.improvement.model","Model used"),option.quote?.model||option.provider_model],[tr("analysis.improvement.host","Destination host"),option.quote?.url_host],[tr("analysis.improvement.quote_id","Quote ID"),option.quote_id]])+renderFaceBlurNote(option.face_blur)+(option.effect?'<p>'+esc(copy(option.effect))+'</p>':'')
          +(trial?details('improvement-trial-'+option.option_id,tr("analysis.improvement.trial","Method trial evidence"),facts([[tr("analysis.improvement.trial_date","Trial date"),trial.date],[tr("analysis.improvement.trial_model","Trial model"),trial.model],[tr("analysis.improvement.trial_label","Trial label"),trial.label],[tr("analysis.improvement.yes_precision","Yes precision"),trial.yes_precision],[tr("analysis.improvement.yes_recall","Yes recall"),trial.yes_recall],[tr("analysis.improvement.no_precision","No precision"),trial.no_precision],[tr("analysis.improvement.unsure_rate","Unsure rate"),trial.unsure_rate],[tr("analysis.improvement.samples","Trial data"),trial.samples]])+('<p class="pt-muted">'+esc(tr("analysis.improvement.trial_note","These measurements apply to this model, label, and trial data. They do not measure other conditions or accuracy for the current image."))+'</p>')):'' )
          +(option.available!==true?'<p class="pt-unknown">'+esc(copy(option.why_unavailable||tr("analysis.improvement.unavailable","Currently unavailable.")))+'</p>':'')+choice('improvement-select',tr("analysis.improvement.select","Select this method"),{option_id:option.option_id},!writable||running||!supported||option.available!==true)+(draft.option===option.option_id?badge(tr("analysis.improvement.selected","Selected method"),'current'):'')+'</article>';
      }).join('')+'</div>';
      const selected=arr(info.options).find(o=>o.option_id===draft.option&&o.available===true);
      if(selected?.option_id==='vlm_verify')html+=(validQuote(selected.quote_id)?'':('<p class="pt-unknown">'+esc(tr("analysis.improvement.quote_missing","No valid quote received. Refresh review methods or update the server."))+'</p>'))+'<label class="pt-check"><input type="checkbox" id="photo-improvement-consent" data-improvement-scope="'+esc(scope)+'"'+(draft.externalConsent?' checked':'')+(quoteInvalid||!validQuote(selected.quote_id)?' disabled':'')+('><span>'+esc(tr("analysis.improvement.consent","I agree to send object crops and questions to an external provider. Crops of people may include faces."))+'</span></label>')+choice('improvement-start',tr("analysis.improvement.start","Start VLM review with this consent"),{option_id:'vlm_verify'},!writable||running||unresolved||quoteInvalid||!validQuote(selected.quote_id)||!draft.externalConsent||!targets.length||targets.length!==arr(info.targets).length);
      if(selected?.option_id==='user_review'){
        const page=Math.min(Math.max(0,draft.page||0),Math.max(0,Math.ceil(targets.length/24)-1)),visible=targets.slice(page*24,page*24+24);
        html+=('<h4>'+esc(tr("analysis.improvement.manual_heading","Review objects and conditions manually"))+'</h4><p>'+esc(tr("analysis.improvement.manual_note","Choose whether the outlined object matches the condition. Skip it if you are unsure. Labels and crops are saved on the analysis server as correction data."))+'</p>')
          +(state.task?.request?('<p class="pt-request" data-preserve-text>'+esc(tr("analysis.improvement.original_request","Original request:"))+' ')+esc(state.task.request)+'</p>':'')
          +'<p>'+esc(tr("analysis.improvement.range","Conditions {first}–{last} of {total}.",{total:targets.length,first:targets.length?page*24+1:0,last:Math.min(targets.length,page*24+24)}))+'</p><div class="pt-button-row">'
          +choice('improvement-page',tr("analysis.improvement.previous","Previous conditions"),{page:page-1},page===0||running)+choice('improvement-page',tr("analysis.improvement.next","Next conditions"),{page:page+1},(page+1)*24>=targets.length||running)+'</div><div class="pt-review-targets">'
          +visible.map(target=>{
            const key=improvementKey(target),active=draft.target===key,shown=active&&!!targetPreview(state,target),answer=draft.labels[key];
            return '<article class="pt-card" data-review-target="'+esc(key)+'"><h5>'+esc(target.object_id)+': '+esc(label(attributeNames,target.attribute))+' '+esc(label(valueNames,target.value))+' ('+esc(label({equals:tr('analysis.value.true',"Yes"),not_equals:tr('analysis.value.false',"No")},target.condition.operator))+')</h5>'
              +choice('improvement-preview',tr("analysis.improvement.preview","View this object area"),{object_id:target.object_id,condition_id:target.condition_id},running)+(active?renderTargetPreview(state,target):'')
              +facts([[tr("analysis.detail.condition_id","Condition ID"),target.condition_id],[tr("analysis.detail.bounds","Original bounds"),target.detection.bbox]])+reason(target)+'<div class="pt-button-row">'
              +['yes','no'].map(value=>choice('improvement-answer',value==='yes'?tr("analysis.improvement.matches","Matches this condition"):tr("analysis.improvement.not_matches","Does not match this condition"),{object_id:target.object_id,condition_id:target.condition_id,answer:value},!writable||running||!shown).replace(' data-value=', ' aria-pressed="'+(answer===value)+'" data-value=')).join('')
              +choice('improvement-answer-clear',tr("analysis.improvement.clear","Clear selection"),{object_id:target.object_id,condition_id:target.condition_id},!writable||running)+'</div></article>';
          }).join('')+'</div>'+renderCollected(selected.collected)+choice('improvement-start',tr("analysis.improvement.save","Save selected labels"),{option_id:'user_review'},!writable||running||unresolved||!targets.some(t=>['yes','no'].includes(draft.labels[improvementKey(t)])&&targetPreview(state,t)));
      }
    }
    html+=records.map(r=>renderImprovementRecord(state,r,role)).join('');
    return html+'</section>';
  }
  function attributeFormValid(draft,capabilities) {
    const vocabulary=attributeVocabulary(capabilities,draft.attributeDomain),attributes=vocabulary.targets[draft.attributeTarget];
    return !!attributes&&(draft.attributeTarget!=='object'||objectNounValid(draft.objectNoun,capabilities))&&['find','count'].includes(draft.action)&&arr(draft.conditions).length>0&&draft.conditions.length<=32&&draft.conditions.every(c=>Object.hasOwn(attributes,c.attribute)&&attributes[c.attribute].includes(c.value)&&vocabulary.operators.includes(c.operator));
  }
  function renderAttributeForm(draft,capabilities) {
    const vocabulary=attributeVocabulary(capabilities,draft.attributeDomain),attributes=vocabulary.targets[draft.attributeTarget]||{};
    if(!vocabulary.available)return ('<p class="pt-unknown">'+esc(tr("analysis.attributes.no_vocabulary","The server did not provide an attribute list. Check its version and connection. Unsupported attributes are not replaced with different meanings."))+'</p>');
    const choice=(action,text,rowId,value,selected)=>button(action,text,false,' data-value="'+esc(JSON.stringify({row_id:rowId,value}))+'" aria-pressed="'+selected+'"');
    const rows=arr(draft.conditions).map((c,index)=>{
      const validAttribute=Object.hasOwn(attributes,c.attribute),values=validAttribute?attributes[c.attribute]:[];
      return '<fieldset class="pt-condition-row" data-photo-attribute-row="'+esc(c.row_id)+'"><legend>'+esc(tr("analysis.attributes.condition_number","Condition {number}",{number:index+1}))+'</legend>'
        +details('attribute-name-'+c.row_id,tr("analysis.attributes.attribute_title","Attribute: {attribute}",{attribute:c.attribute?label(attributeNames,c.attribute):tr('analysis.attributes.choose',"Choose an option")}),'<div class="pt-button-row">'+Object.keys(attributes).map(name=>choice('attribute-name',label(attributeNames,name)+' ('+name+')',c.row_id,name,c.attribute===name)).join('')+'</div>')
        +(c.attribute&&!validAttribute?'<p class="pt-unknown">'+esc(tr("analysis.attributes.unsupported","The current object does not support {attribute}. Choose another attribute or remove this condition.",{attribute:c.attribute}))+'</p>':'')
        +details('attribute-value-'+c.row_id,tr("analysis.attributes.value_title","Value: {value}",{value:c.value?label(valueNames,c.value)+' ('+c.value+')':tr('analysis.attributes.choose',"Choose an option")}),validAttribute?'<div class="pt-button-row">'+values.map(value=>choice('attribute-value',Object.hasOwn(valueNames,value)?label(valueNames,value)+' ('+value+')':value,c.row_id,value,c.value===value)).join('')+'</div>':('<p>'+esc(tr("analysis.attributes.choose_attribute","Choose an attribute first."))+'</p>'))
        +(c.value&&!values.includes(c.value)?('<p class="pt-unknown">'+esc(tr("analysis.attributes.invalid_value","This value is not in the current attribute list. It will not be replaced automatically."))+'</p>'):'')
        +'<div class="pt-button-row" aria-label="'+esc(tr("analysis.attributes.comparison_label","Comparison for condition {number}",{number:index+1}))+'">'+vocabulary.operators.map(operator=>choice('attribute-operator',label({equals:tr("analysis.value.true","Yes"),not_equals:tr("analysis.value.false","No")},operator),c.row_id,operator,c.operator===operator)).join('')+'</div>'
        +choice('attribute-remove',tr("analysis.attributes.remove","Remove this condition"),c.row_id,'',false)+'</fieldset>';
    }).join('');
    return ('<fieldset><legend data-help-label>'+esc(tr("analysis.plan.attribute_vocabulary","Attribute vocabulary"))+'</legend><div class="pt-button-row">')+['urban_street',...Object.keys(capabilities?.attributes?.other_domains||{})].map(domain=>button('attribute-domain',domain==='urban_street'?tr("analysis.attributes.urban","Urban street vocabulary"):domain==='warehouse_demo'?tr("analysis.plan.warehouse","Warehouse safety (example)"):domain,false,' data-value="'+esc(domain)+'" aria-pressed="'+(draft.attributeDomain===domain)+'"')).join('')+('</div><p class="pt-muted">'+esc(tr("analysis.attributes.vocabulary_note","One request uses one vocabulary. The server pins its domain and version in the plan. Other vocabularies may be unmeasured."))+'</p></fieldset><h4 data-help-label>'+esc(tr("analysis.form.attributes","Attribute conditions"))+'</h4><div class="pt-button-row" aria-label="'+esc(tr("analysis.attributes.target_label","Object for attribute checks"))+'">')+Object.keys(vocabulary.targets).map(target=>button('attribute-target',label({person:tr("analysis.value.person","Person"),vehicle:tr("analysis.value.vehicle","Vehicle"),object:tr("analysis.attributes.object","Object")},target),false,' data-value="'+target+'" aria-pressed="'+(draft.attributeTarget===target)+'"')).join('')+'</div>'
      +(draft.attributeTarget==='object'?renderObjectNoun(draft,capabilities):'')+('<p><strong data-help-label>'+esc(tr("analysis.attributes.all","All conditions on the same object"))+'</strong>'+esc(tr("analysis.attributes.all_note"," must match. Conditions from different objects are not combined."))+'</p>')
      +(rows||('<p class="pt-muted">'+esc(tr("analysis.attributes.empty","Add a condition and choose its attribute and value."))+'</p>'))+button('attribute-add',tr("analysis.attributes.add","Add an attribute condition"),draft.conditions.length>=32)
      +('<p class="pt-muted">'+esc(tr("analysis.attributes.support_note","Choose only attributes and values reported by the server. Specific conditions are not broadened into other meanings. This form supports up to 32 conditions that must all match."))+'</p>');
  }
  const initial = () => ({supported:null,connection:'unavailable',can_write:false,busy:false,phase:'connecting',input:null,task:null,plan:null,run:null,runs:[],events:[],evidence:[],images:{},request_text:'',task_confirmed:false});
  const newDraft = () => ({requestText:'',serverPath:'',inputMode:'file',kind:'people',attributeDomain:'urban_street',videoScope:'unique_tracks',captureTime:'0',sessionKind:'screen',screenMode:'full',sessionMonitor:'all',sessionWindow:'',sessionDevice:'',sessionFps:'5',sessionBuffer:'15',sessionClip:'5',sessionDuration:'20',regionX:'0',regionY:'0',regionW:'640',regionH:'480',captureConsent:false,pendingSessionDuration:false,quickText:'',quickConsent:false,plateText:'7',operator:'contains',action:'find',videoTarget:'person',videoAction:'count',clarificationReply:'',clarificationOption:'',clarificationStale:false,confirmed:false,changed:false,warningReviewRequired:false,llmProfile:'auto',attributeTarget:'person',objectNoun:'',conditions:[],nextCondition:1,assistantNotice:''});
  function create(bridge,onChange=()=>{}) {
    let state=initial(),draft=newDraft(),disposed=false,started=false,watching=false,focus=null;
    let improvementDraft=newImprovementDraft();
    let planOverrides={},scoreEdited=false,videoPage=0;
    let currentView="compose",composeSelection=null,historyRunId=null;
    let preparationContext=null,preparationFocus=false,preparationGeneration=0;
    let improvementGeneration=0;
    let draftRevision=0,submittedRevision=null;
    let faceBlurBridge=null;
    const faceBlurStateChanged=()=>Promise.resolve().then(()=>{if(!disposed)updateFaceBlurSettingsButtons();});
    function bindFaceBlurState(){
      const next=root.EfantasPlatform?.taskExtensions||null;if(faceBlurBridge===next)return;
      faceBlurBridge?.stateChanged?.disconnect?.(faceBlurStateChanged);faceBlurBridge=next;
      faceBlurBridge?.stateChanged?.connect?.(faceBlurStateChanged);
    }
    const requestFields=new Set(['requestText','kind','plateText','operator','action','videoTarget','videoAction','videoScope','attributeDomain','llmProfile','attributeTarget','objectNoun','conditions','clarificationReply']);
    const bound=new WeakSet(),openDetails=new Set();
    let composingEmit=false;   // a redraw an IME composition asked for — done at compositionend, so the field is not replaced while a syllable is being composed
    let confirmationPage=0,confirmationConsent=false;
    let interpretationClock=null;
    function elapsedInterpretation(){
      const started=Date.parse(state.interpretation_started_at),seconds=Number.isFinite(started)?Math.max(0,Math.floor((Date.now()-started)/1000)):0;
      return tr('analysis.request.elapsed',"{seconds} s elapsed",{seconds});
    }
    function syncInterpretationClock(){
      const active=interpretationWaiting(state);
      if(!active&&interpretationClock!==null){root.clearInterval?.(interpretationClock);interpretationClock=null;}
      if(active&&interpretationClock===null&&root.setInterval)interpretationClock=root.setInterval(()=>{
        if(disposed)return;
        for(const node of root.document?.querySelectorAll?.('[data-photo-interpretation-elapsed]')||[])node.textContent=elapsedInterpretation();
      },1000);
    }
    const emit=()=>{if(!disposed){syncInterpretationClock();onChange();}};
    root.document?.addEventListener?.('app-locale-changed',emit);
    const canWrite=()=>state.connection==='ready'&&state.supported===true&&state.can_write===true&&!state.busy;
    const taskIdentity = value => JSON.stringify([value.input?.input_id,value.task,value.plan?.plan_id,value.plan?.plan_revision]);
    const preparationBinding=()=>JSON.stringify([state.server_instance_id,state.input?.input_id,state.task,draftRevision]);
    function preparationSnapshot() {
      if(preparationContext&&preparationContext.binding!==preparationBinding())preparationContext=null;
      return preparationContext?{active:true,route:preparationContext.route,item:preparationContext.item,returned:preparationContext.returned,token:preparationContext.token}:{active:false};
    }
    function renderPreparationReturn(route='preparation') {
      const context=preparationSnapshot();if(!context.active)return '';
      const action=Object.values(routeFor).includes(route)?' data-photo-action="return-analysis"':' data-analysis-preparation="return"';
      return '<aside class="pt-preparation-return" data-key="analysis-preparation-return" role="status"><div><strong>'+esc(tr('analysis.prepare.continue',"Continue preparing your analysis"))+'</strong>'+(state.input?'<p class="pt-preparation-input" data-preserve-text>'+esc(state.input.name||state.input.input_id)+'</p>':'')+'<p>'+esc(tr('analysis.prepare.preserved',"Your input and request are kept. Return after reviewing preparation."))+'</p></div><button type="button" class="button secondary-button"'+action+' data-value="'+esc(context.token)+'">'+esc(tr('analysis.prepare.back',"Return to analysis"))+'</button></aside>';
    }
    function afterPreparationRender(route) {
      const context=preparationSnapshot();if(!context.active||!preparationFocus||route!==context.route)return;
      const reveal=()=>{
        if(!preparationFocus||preparationSnapshot().token!==context.token||root.location?.hash!=='#'+route)return;
        const selector=route==='preparation'&&context.item?'[data-key="setup-'+context.item+'"]':route==='settings'&&context.item==='llm'?'#local-llm':null;
        const node=selector?root.document?.querySelector?.(selector):null;if(!node)return;
        if(route==='settings')root.EfantasAppSettings?.reveal(node);
        preparationFocus=false;
        node.classList?.add('analysis-preparation-highlight');node.setAttribute?.('tabindex','-1');
        for(let parent=node.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;
        root.EfantasPaneNavigation?.reveal(node,{block:'center'});node.focus?.({preventScroll:true});
      };
      if(root.requestAnimationFrame)root.requestAnimationFrame(reveal);else reveal();
    }
    function accept(packet) {
      if(disposed)return;
      try {
        const parsed=typeof packet==='string'?JSON.parse(packet):packet;
        if(!parsed||typeof parsed!=='object'||Array.isArray(parsed))throw Error();
        const next={...parsed};
        if(!next||typeof next!=='object'||Array.isArray(next))throw Error();
        if(['clarification_not_found','clarification_expired','clarification_mismatch'].includes(next.error?.code)){next.clarification=null;next.clarification_resubmit_required=true;}
        // A task is immutable. Polls that omit interpretation metadata must not
        // erase warnings the user has already reviewed for that same task.
        if(state.task&&next.task&&state.input?.input_id===next.input?.input_id&&JSON.stringify(state.task)===JSON.stringify(next.task)){
          const warnings=[...arr(state.interpretation?.warnings),...arr(next.interpretation?.warnings)];
          const oldParts=arr(state.interpretation?.unexpressed),incomingParts=arr(next.interpretation?.unexpressed),explicitParts=Array.isArray(next.interpretation?.unexpressed);
          const sameParts=!explicitParts||JSON.stringify(oldParts)===JSON.stringify(incomingParts);
          // Keep original warnings visible; positional hints must not be zipped
          // onto a merged, reordered or shortened list from a later response.
          const parts=sameParts?oldParts:[...oldParts,...incomingParts.filter(part=>!oldParts.includes(part))];
          const previousHints=sameParts&&state.task_sha256===next.task_sha256&&typeof next.task_sha256==='string'?state.interpretation?.unexpressed_hints:undefined;
          if(warnings.length||parts.length){
            next.interpretation={...state.interpretation,...next.interpretation,warnings:[...new Map(warnings.map(w=>[JSON.stringify(w),w])).values()],unexpressed:parts};
            if(Object.hasOwn(parsed.interpretation||{},'unexpressed_hints')){
              if(JSON.stringify(parts)!==JSON.stringify(incomingParts))delete next.interpretation.unexpressed_hints;
            }else if(previousHints!==undefined)next.interpretation.unexpressed_hints=previousHints;
            else delete next.interpretation.unexpressed_hints;
          }
        }
        if(confirmationScope(state)!==confirmationScope(next)){confirmationPage=0;confirmationConsent=false;}
        if(confirmationQuoteBinding(state.confirmation)!==confirmationQuoteBinding(next.confirmation))confirmationConsent=false;
        const sameClarification=!!clarificationChoices(state)&&!!clarificationChoices(next)&&clarificationBinding(state)===clarificationBinding(next);
        const warningsFor=value=>arr(value?.warnings).map(w=>{if(!sameClarification||state.clarification.origin!=='server'||typeof w?.code!=='string')return w;const {message,...stable}=w;return stable;});
        const warningChanged=JSON.stringify([warningsFor(state.interpretation),arr(state.interpretation?.unexpressed)])!==JSON.stringify([warningsFor(next.interpretation),arr(next.interpretation?.unexpressed)]);
        if(planScope(state)!==planScope(next)){planOverrides={};scoreEdited=false;const live=arr(next.plan?.nodes).find(n=>n.block==='source.session'),n=Number(draft.sessionDuration);if(live&&draft.pendingSessionDuration===JSON.stringify([next.server_instance_id,next.input?.input_id])&&isVideoInput(next.input)&&Number.isFinite(n)&&n>=5&&n<=600&&n!==live.params?.duration_s){planOverrides.duration_s=n;draft.pendingSessionDuration=false;}}
        if(videoScope(state)!==videoScope(next))videoPage=0;
        if(taskIdentity(state)!==taskIdentity(next)||warningChanged)draft.confirmed=false;
        if(JSON.stringify(state.task)!==JSON.stringify(next.task))draft.warningReviewRequired=false;
        else if(warningChanged&&next.task_confirmed)draft.warningReviewRequired=true;
        if(state.input?.input_id!==next.input?.input_id){submittedRevision=null;draft.changed=false;draft.quickConsent=false;const scopes=countScopes(next);if(scopes.length&&!scopes.includes(draft.videoScope))draft.videoScope=scopes.includes('unique_tracks')?'unique_tracks':scopes[0];if(draft.kind==='reading'&&!readingSupported(next))draft.kind='people';}
        if(state.server_instance_id!==next.server_instance_id)draft.pendingSessionDuration=false;
        if(quickQuoteBinding(state.quick_quote)!==quickQuoteBinding(next.quick_quote)||state.server_instance_id!==next.server_instance_id)draft.quickConsent=false;
        const previousCaptureBinding=captureConsentBinding(state),nextCaptureBinding=captureConsentBinding(next);
        if(previousCaptureBinding===null||nextCaptureBinding===null||previousCaptureBinding!==nextCaptureBinding)draft.captureConsent=false;
        if(next.screen_region?.selection_id!==state.screen_region?.selection_id&&next.screen_region?.server_instance_id===next.server_instance_id&&arr(next.screen_region?.rect).length===4){['regionX','regionY','regionW','regionH'].forEach((key,index)=>draft[key]=String(next.screen_region.rect[index]));draft.screenMode='region';draft.captureConsent=false;}
        if(JSON.stringify(state.task)!==JSON.stringify(next.task)){
          // _new_task clears the old task while awaiting the server. Keep the
          // submitted revision through that gap: a later reply must not approve
          // edits the user made after the request was sent.
          if(next.task)draft.changed=submittedRevision!==null&&draftRevision!==submittedRevision;
          else if(submittedRevision===null)draft.changed=false;
        }
        if(clarificationBinding(state)!==clarificationBinding(next)){draft.clarificationReply='';draft.clarificationOption='';draft.clarificationStale=false;if(state.clarification||next.clarification)draft.confirmed=false;}
        if(next.error?.code==='clarification_option_not_found')draft.clarificationOption='';
        const quoteErrorChanged=['quote_changed','quote_required'].includes(next.improvement_error?.code)&&JSON.stringify(quoteErrorBinding(next.improvement_error))!==JSON.stringify(quoteErrorBinding(state.improvement_error));
        if(improvementRunScope(state)!==improvementRunScope(next)||improvementOptionsBinding(state.improvement_options)!==improvementOptionsBinding(next.improvement_options)||quoteErrorChanged){improvementDraft=newImprovementDraft();improvementGeneration++;}
        const previousStep=stepState(),previousAnswer=!!state.run?.result&&terminalStates.has(state.run?.state);
        state={...initial(),...next,client_improvement_generation:improvementGeneration};
        preparationSnapshot();
        if(preparationContext?.returned&&state.plan&&preparationContext.plan!==JSON.stringify([state.plan.plan_id,state.plan.plan_revision]))preparationContext=null;
        if(stepState()!==previousStep){composeSelection=null;if(currentView==='compose')focus={id:'photo-'+stepState(),reveal:true};}
        if(currentView==='compose'&&!previousAnswer&&completedRunBound()&&state.run.result)focus={id:'photo-answer',reveal:true};
        emit();
      }
      catch(_){state.error={code:'response_invalid',message:tr("analysis.client.response_invalid","Could not read the server response. Check the connection.")};emit();}
    }
    function invoke(method,...args) {
      if(disposed)return;
      if(typeof bridge?.[method]!=='function'){state.error={code:'bridge_unavailable',message:tr("analysis.client.bridge_missing","Image analysis is unavailable. Check the server connection and app version.")};emit();return;}
      try {bridge[method](...args);}catch(_){state.error={code:'bridge_failed',message:tr("analysis.client.invoke_failed","Could not send the request. Check the connection.")};emit();}
    }
    function start() {
      if(started||disposed)return;started=true;
      try {bridge?.stateChanged?.connect?.(accept);if(typeof bridge?.getState==='function')bridge.getState(accept);else emit();}catch(_){state.error={code:'bridge_failed',message:tr("analysis.client.state_invalid","Could not read the image analysis state.")};emit();}
    }
    function watch(value) {watching=!!value;start();invoke('watch',watching);}
    function setDraft(key,value) {
      if(!Object.hasOwn(draft,key))return;
      const changed=draft[key]!==value;draft[key]=value;
      if(changed&&state.clarification&&requestFields.has(key)&&!['clarificationReply','llmProfile'].includes(key)){draft.clarificationReply='';draft.clarificationOption='';draft.clarificationStale=true;}
      if(changed&&key==='quickText')draft.quickConsent=false;
      if(changed&&['sessionKind','screenMode','sessionMonitor','sessionWindow','sessionDevice','sessionFps','sessionBuffer','regionX','regionY','regionW','regionH'].includes(key))draft.captureConsent=false;
      if(changed&&requestFields.has(key)){
        draftRevision++;draft.confirmed=false;
        if(state.task||submittedRevision!==null)draft.changed=true;
      }
    }
    function prepareRequest(text) {
      if(disposed||typeof text!=='string'||!text.trim()||text.length>8000)return false;
      if(!canWrite()||state.pending_command||activeStates.has(state.run?.state)){
        draft.assistantNotice=tr("analysis.client.assistant_blocked","Cannot insert a request yet. Check the connection and permissions, then finish the active analysis or pending command.");emit();return false;
      }
      if(draft.changed||draft.requestText.trim()&&draft.requestText.trim()!==text.trim()&&draft.requestText.trim()!==(state.request_text||'').trim()){
        draft.assistantNotice=tr("analysis.client.assistant_unsent","You have an unsent request. Review it first; the assistant will not overwrite it automatically.");emit();return false;
      }
      setDraft('requestText',text.trim());draft.confirmed=false;
      if(state.task||state.plan)draft.changed=true;
      draft.assistantNotice=tr("analysis.client.assistant_staged","The assistant’s request is ready. Check the input and text, then request interpretation. Analysis has not started.");emit();return true;
    }
    function prepareInput(kind){
      if(disposed||!['image','photo','video','camera','screen'].includes(kind)||state.busy||state.pending_command||state.pending_session_command||activeStates.has(state.run?.state))return false;
      draft.inputMode=['camera','screen'].includes(kind)?'live':'file';
      if(draft.inputMode==='live')draft.sessionKind=kind;
      draft.captureConsent=false;composeSelection='input';openDetails.add('compose-input');focus={id:'photo-input',reveal:true};emit();
      return true;
    }
    function submitRequest(method,...args) {
      // Dispatch is not acceptance. Native validation can reject the request
      // while leaving the previous approved task/plan in place.
      submittedRevision=draftRevision;draft.changed=!!state.task||draft.changed;draft.confirmed=false;
      invoke(method,...args);
    }
    function submitText(text,reply=null) {
      const support=interpretationProfiles(state.capabilities);
      if(!support.profiles.includes(draft.llmProfile)){state.error={code:'llm_profile_not_supported',message:tr("analysis.client.profile_unsupported","The server does not support this interpretation profile. Check your choice or update the server."),details:{supported:support.profiles}};emit();return;}
      if(!support.available[draft.llmProfile]){state.error={code:draft.llmProfile==='local'?'local_llm_unavailable':'llm_profile_unavailable',message:tr("analysis.client.profile_unavailable","This interpretation LLM is unavailable on the connected server. Check connection settings first.")};emit();return;}
      if(reply!==null){if(typeof bridge?.submitClarificationWithProfile==='function')submitRequest('submitClarificationWithProfile',text,reply,draft.llmProfile);else {state.error={code:'bridge_unavailable',message:tr("analysis.client.clarification_unsupported","This app cannot send a separate clarification. Update the app and request again.")};emit();}return;}
      if(typeof bridge?.submitTextWithProfile==='function')submitRequest('submitTextWithProfile',text,draft.llmProfile);
      else if(draft.llmProfile==='auto')submitRequest('submitText',text);
      else {state.error={code:'llm_profile_unavailable',message:tr("analysis.client.profile_bridge","This app connection does not support selecting an interpretation LLM. Check the app version.")};emit();}
    }
    function action(name,value) {
      if(disposed)return;
      if(name==='stop-interpretation-wait'){if(interpretationWaiting(state))invoke('stopWaitingForInterpretation');return;}
      if(name==='face-blur-settings'){if(faceBlurSettingsAccess().ready)root.EfantasPlatform.taskExtensions.openFaceBlurSettings();return;}
      if(name==='open-preparation'){
        let target;try{target=typeof value==='string'?JSON.parse(value):value;}catch(_){return;}
        if(!target||typeof target!=='object'||Array.isArray(target)||!preparationRoutes.has(target.route)||Object.keys(target).some(key=>!['route','item'].includes(key))||target.item!==undefined&&(!preparationItems.has(target.item)||!['preparation','settings'].includes(target.route)||target.route==='settings'&&target.item!=='llm'))return;
        preparationContext={...target,binding:preparationBinding(),stage:composeSelection||stepState(),plan:JSON.stringify([state.plan?.plan_id,state.plan?.plan_revision]),returned:false,token:'prepare-'+(++preparationGeneration)};
        preparationFocus=true;if(root.location)root.location.hash='#'+target.route;emit();return;
      }
      if(name==='return-analysis'){
        const context=preparationSnapshot();if(!context.active||value&&value!==context.token)return;
        preparationContext.returned=true;
        const stage=preparationContext.stage;
        composeSelection=['confirm','plan','execute'].includes(stage)&&state.task?'confirm':state.input?'request':'input';
        openDetails.add('compose-'+composeSelection);focus={id:'photo-'+composeSelection,reveal:true};
        if(root.location)root.location.hash='#photo-tasks';emit();return;
      }
      const denied=photoActionBlock(state,draft,name,value,planOverrides);
      if(denied){
        // Keep the existing native-facing error metadata for an unsupported
        // interpretation profile; the new notice adds a visible explanation.
        if(name==='submit-text'&&denied.profileUnavailable)submitText(draft.requestText.trim());
        const onAction=denied.selector||denied.target?()=>{
          if(denied.target){if(root.location)root.location.hash=denied.target;return;}
          const step=denied.selector.match(/^#photo-(input|request|confirm|plan)(?:$|-)/)?.[1];
          if(step){composeSelection=step;openDetails.add('compose-'+step);focus={id:'photo-'+step,reveal:true};if(currentView!=='compose'&&root.location)root.location.hash='#photo-tasks';emit();}
          const reveal=()=>{const node=root.document?.querySelector?.(denied.selector);if(!node)return;for(let parent=node.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;if(node.tagName==='DETAILS')node.open=true;root.EfantasPaneNavigation?.reveal(node,{block:'center'});node.focus?.({preventScroll:true});};
          if(root.requestAnimationFrame)root.requestAnimationFrame(reveal);else reveal();
        }:undefined;
        root.EfantasActionNotice?.show?.({message:denied.message,key:'photo-'+name,actionLabel:denied.actionLabel,onAction});
        return;
      }
      if(name==='compose-step'){if(['input','request','confirm','plan','execute'].includes(value)){composeSelection=value;openDetails.add('compose-'+value);focus={id:'photo-'+value,reveal:true};emit();}return;}
      if(name==='input-mode'){if(['file','live'].includes(value)){draft.inputMode=value;composeSelection='input';openDetails.add('compose-input');emit();}return;}
      if(name.startsWith('plan-edit-')||name==='confirm-plan'){
        if(!canWrite()||!state.plan||state.pending_command||activeStates.has(state.run?.state)||draft.changed||draft.warningReviewRequired)return;
        const unavailable=planEditorUnavailable(state);
        if(name.startsWith('plan-edit-')&&unavailable){root.EfantasActionNotice?.show?.({message:unavailable,key:'photo-plan-editor-unavailable'});return;}
        if(name==='plan-edit-choice'){
          let payload;try{payload=typeof value==='string'?JSON.parse(value):value;}catch(_){return;}
          const support=planEditSupport(state.capabilities);if(planIsVideo(state.plan))delete support.verifier;if(!arr(state.plan?.nodes).some(n=>n.block==='source.session'))delete support.duration_s;
          if(payload?.scope!==planScope(state)||!support[payload.name]?.values?.includes(payload.value))return;
          planOverrides={...planOverrides,[payload.name]:payload.value};
          if(payload.name==='detector'&&!scoreEdited&&Object.hasOwn(support.score_min?.defaults||{},payload.value))planOverrides.score_min=support.score_min.defaults[payload.value];
          emit();return;
        }
        if(value!==planScope(state))return;
        if(name==='plan-edit-discard'){planOverrides={};scoreEdited=false;emit();return;}
        if(name==='confirm-plan'&&!Object.keys(planOverrides).length&&state.plan_confirmed===false&&state.plan.readiness?.state==='ready'){invoke('confirmPlan');return;}
        if(name==='plan-edit-apply'&&Object.keys(planOverrides).length){
          const support=planEditSupport(state.capabilities);if(planIsVideo(state.plan))delete support.verifier;if(!arr(state.plan?.nodes).some(n=>n.block==='source.session'))delete support.duration_s;
          const checked=checkedPlanEdits(state,planOverrides,support);
          if(!checked.valid){root.EfantasActionNotice?.show?.({message:tr('analysis.editor.invalid_settings',"The plan settings could not be verified. Check the detection score and observation time, or review the request and create a new plan."),key:'photo-plan-editor-invalid'});return;}
          invoke('editPlan',JSON.stringify(checked.values));return;
        }
        return;
      }
      if(name.startsWith('confirmation-')){
        if(!['confirmation-refresh','confirmation-page','confirmation-crop','confirmation-review','confirmation-local','confirmation-external','confirmation-cancel','confirmation-resend','confirmation-resend-external'].includes(name))return;
        if(state.connection!=='ready'||state.busy||!state.run)return;
        if(name==='confirmation-refresh'){invoke('refreshConfirmation');return;}
        if(name==='confirmation-page'){const page=Number(value);if(Number.isInteger(page)&&page>=0&&page<Math.ceil(confirmationTargets(state).length/12)){confirmationPage=page;emit();}return;}
        let payload;try{payload=JSON.parse(value);}catch(_){payload=null;}
        const scope=payload?.scope||value;
        if(scope!==confirmationScope(state)||!confirmationBound(state))return;
        if(name==='confirmation-crop'||name==='confirmation-review'){
          const t=confirmationTargets(state).find(t=>t.object_id===payload?.object_id&&t.condition_id===payload?.condition_id);if(!t)return;
          if(name==='confirmation-crop')invoke('loadConfirmationCrop',t.object_id,t.condition_id);
          else if(canWrite()&&!state.confirmation_command&&state.confirmation_can_user&&state.confirmation_images?.[t.crop_uri]&&['true','false','unset'].includes(payload.verdict))invoke('reviewConfirmation',t.object_id,t.condition_id,payload.verdict);
          return;
        }
        const resend=['confirmation-resend','confirmation-resend-external'].includes(name),local=['confirmation-local','confirmation-resend'].includes(name),method=name==='confirmation-cancel'?'cancel':local?'local_vlm':'external_vlm';
        if(!state.can_write||state.pending_command||state.pending_session_command)return;
        const option=arr(state.confirmation.methods).find(m=>m.method===method);
        if(method!=='cancel'&&!resend&&option?.available!==true)return;
        const body={method};
        if(method==='external_vlm'){if(!confirmationConsent||!validQuote(option?.quote_id))return;body.consent={external_send:true};body.expected_quote_id=option.quote_id;}
        confirmationConsent=false;invoke(resend?'resendConfirmation':'startConfirmation',JSON.stringify(body));emit();return;
      }
      if(name.startsWith('improvement-')){
        if(videoRun(state)||arr(state.plan?.nodes).some(n=>n.block==='identity.face'))return;
        let payload;try{payload=typeof value==='string'?JSON.parse(value):value;}catch(_){return;}
        if(!payload||payload.scope!==improvementScope(state)||!state.run||state.run.state!=='succeeded'||state.connection!=='ready'||state.busy)return;
        if(name==='improvement-options'){if(payload.run_id===state.run.run_id)invoke('getImprovementOptions',state.run.run_id);return;}
        if(name==='improvement-crop'){
          const target=improvementTargets(state).find(item=>item.object_id===payload.object_id&&item.condition_id===payload.condition_id&&Object.hasOwn(item,'crop_uri'));
          if(target)invoke('getImprovementCrop',state.run.run_id,target.object_id);return;
        }
        if(name==='improvement-record'){
          if(improvementRecords(state).some(record=>record.state==='running'&&record.improvement_id!==payload.improvement_id))return;
          if(improvementRecords(state).some(r=>r.improvement_id===payload.improvement_id))invoke('getImprovement',payload.improvement_id);return;
        }
        if(!canWrite()||state.pending_command||state.improvement?.run_id===state.run.run_id&&state.improvement.state==='running')return;
        const info=state.improvement_options;
        if(info?.run_id!==state.run.run_id)return;
        const option=arr(info.options).find(o=>o.option_id===payload.option_id&&o.available===true&&['vlm_verify','user_review'].includes(o.option_id));
        if(name==='improvement-select'){
          if(option){improvementDraft={...newImprovementDraft(),option:option.option_id,target:improvementTargets(state)[0]?improvementKey(improvementTargets(state)[0]):''};emit();}return;
        }
        if(name==='improvement-page'&&improvementDraft.option==='user_review'){
          const targets=improvementTargets(state);
          if(Number.isInteger(payload.page)&&payload.page>=0&&payload.page<Math.ceil(targets.length/24)){improvementDraft.page=payload.page;improvementDraft.target=improvementKey(targets[payload.page*24]);emit();}return;
        }
        if(name==='improvement-preview'&&improvementDraft.option==='user_review'){
          const target=improvementTargets(state).slice(improvementDraft.page*24,improvementDraft.page*24+24).find(t=>t.object_id===payload.object_id&&t.condition_id===payload.condition_id);
          if(target){improvementDraft.target=improvementKey(target);emit();}return;
        }
        if(['improvement-answer','improvement-answer-clear'].includes(name)){
          if(improvementDraft.option!=='user_review'||!arr(info.options).some(o=>o.option_id==='user_review'&&o.available===true))return;
          const target=improvementTargets(state).find(t=>t.object_id===payload.object_id&&t.condition_id===payload.condition_id);
          if(!target)return;
          if(name==='improvement-answer-clear')delete improvementDraft.labels[improvementKey(target)];
          else if(improvementDraft.target===improvementKey(target)&&targetPreview(state,target)&&['yes','no'].includes(payload.answer))improvementDraft.labels[improvementKey(target)]=payload.answer;
          emit();return;
        }
        if(name==='improvement-start'&&option&&improvementDraft.option===option.option_id){
          if(improvementRecords(state).some(record=>(!terminalImprovements.has(record.state)&&record.improvement_id!==state.improvement?.improvement_id)||record.state==='running'))return;
          const body={option_id:option.option_id};
          if(option.option_id==='vlm_verify'){
            const targets=improvementTargets(state);
            if(!targets.length||targets.length!==arr(info.targets).length||!improvementDraft.externalConsent||option.sends_external!==true||option.consent_required!=='external_send'||!validQuote(option.quote_id)||['quote_changed','quote_required'].includes(state.improvement_error?.code))return;
            body.consent={external_send:true};body.expected_quote_id=option.quote_id;
          }else{
            body.labels=improvementTargets(state).filter(t=>targetPreview(state,t)&&['yes','no'].includes(improvementDraft.labels[improvementKey(t)])).map(t=>({object_id:t.object_id,condition_id:t.condition_id,answer:improvementDraft.labels[improvementKey(t)]}));
            if(!body.labels.length)return;
            if(validQuote(option.quote_id))body.expected_quote_id=option.quote_id;
          }
          improvementDraft=newImprovementDraft();invoke('startImprovement',state.run.run_id,JSON.stringify(body));emit();
        }
        return;
      }
      if(['identity-settings','identity-references'].includes(name)){if(state.connection==='ready'&&!state.busy)root.EfantasTaskExtensions?.action?.(name);return;}
      if(name==='refresh'){invoke('refresh');return;}
      if(['timeline-refresh','evidence-more','session-sources','session-refresh','session-recover','session-acknowledge','quick-refresh','quick-history','quick-recover','sessions-list'].includes(name)){
        if(state.busy||state.connection!=='ready')return;
        const methods={'timeline-refresh':'refreshTimeline','evidence-more':'loadMoreEvidence','session-sources':'refreshSessionSources','session-refresh':'refreshSession','session-recover':'recoverSessionCommand','session-acknowledge':'acknowledgeInterruptedSessionCommand','quick-refresh':'refreshQuickAnswer','quick-history':'listQuickAnswers','quick-recover':'recoverQuickAnswerCommand','sessions-list':'refreshSessions'};
        if(name==='evidence-more'&&!state.evidence_next_cursor)return;
        // Receipt lookup uses GET; acknowledging interruption only clears the
        // local receipt after the existing native confirmation and binding checks.
        if(['session-recover','session-acknowledge'].includes(name)&&!state.pending_session_command)return;
        if(name==='session-acknowledge'&&state.session_command_status?.state!=='interrupted')return;
        invoke(methods[name]);return;
      }
      if(name==='session-select'){if(!state.busy&&state.connection==='ready'&&arr(state.sessions).some(row=>row.session_id===value))invoke('selectSession',value);return;}
      if(name==='session-choice'){
        if(!canWrite()||['starting','active','stalled'].includes(state.session?.state))return;
        let p;try{p=JSON.parse(value);}catch(_){return;}
        if(!['sessionKind','screenMode','sessionMonitor','sessionWindow','sessionDevice'].includes(p?.name)||typeof p.value!=='string')return;
        setDraft(p.name,p.value);emit();return;
      }
      if(name==='select-object'){
        if(!canWrite()||state.pending_command||activeStates.has(state.run?.state))return;
        let p;try{p=JSON.parse(value);}catch(_){return;}
        const found=numberedDetections(state).find(d=>d.object_ref.object_id===p?.object_id&&d.object_ref.input_id===p?.input_id);
        if(found&&p.scope===videoScope(state)&&p.run_id===state.run?.run_id){if(videoTargetValid(found.label,state.capabilities))draft.videoTarget=found.label;draft.confirmed=false;draft.changed=!!state.task;draft.clarificationReply='';draft.clarificationOption='';draft.clarificationStale=!!state.clarification;invoke('setTaskOptions',JSON.stringify({selection:state.run.run_id+':'+found.object_ref.object_id}));}return;
      }
      if(name==='new-plan-review'){if(currentView!=='compose'){composeSelection='confirm';openDetails.add('compose-confirm');if(root.location)root.location.hash='#photo-tasks';return;}const section=root.document?.getElementById('photo-confirm');root.EfantasPaneNavigation?.reveal(section,{block:'start'});root.document?.getElementById('photo-confirm-task')?.focus?.({preventScroll:true});return;}
      if(name==='recover-improvement'){if(state.connection==='ready'&&!state.busy&&state.pending_command?.kind==='improvement'&&state.pending_command.can_recover)invoke('recoverImprovementCommand');return;}
      if(name==='select-run'){if(!state.busy){submittedRevision=null;draft.changed=false;draft.confirmed=false;focus={id:'photo-result',reveal:true};invoke('selectRun',value);}return;}
      if(name==='load-evidence'){const evidence=arr(state.evidence).find(e=>e.evidence_id===value);if(!state.busy&&state.connection==='ready'&&eligibleEvidence(state,evidence))invoke('loadEvidence',value);return;}
      if(name==='export-evidence'){const evidence=arr(state.evidence).find(e=>e.evidence_id===value);if(!state.busy&&state.connection==='ready'&&state.evidence_export?.state!=='checking'&&eligibleEvidence(state,evidence))invoke('exportEvidence',value);return;}
      if(name==='video-page'){
        let payload;try{payload=typeof value==='string'?JSON.parse(value):value;}catch(_){return;}
        const total=timelineFor(state)?arr(timelineFor(state).tracks).filter(t=>timelineTrackValid(state,t)).length:videoTrackGroups(state).length;
        if(payload?.scope===videoScope(state)&&Number.isInteger(payload.page)&&payload.page>=0&&payload.page<Math.ceil(total/24)){videoPage=payload.page;emit();}return;
      }
      if(name==='form-kind'){const kinds=arr(state.capabilities?.actions?.count?.condition_kinds).concat(arr(state.capabilities?.actions?.find?.condition_kinds));if(['plate','people','attributes','video','reading'].includes(value)&&(value==='reading'?readingSupported(state):!isVideoInput(state.input)||value==='video'||value==='attributes'&&kinds.includes('attribute')||value==='plate'&&kinds.includes('text'))){setDraft('kind',value);if(draft.videoAction==='track'&&!trackFormSupported(state,['attributes','plate'].includes(value)?value:'video'))setDraft('videoAction','count');}emit();return;}
      if(name==='video-scope'){if(countScopes(state).includes(value))setDraft('videoScope',value);emit();return;}
      if(name==='attribute-domain'){if(attributeVocabulary(state.capabilities,value).available){setDraft('attributeDomain',value);setDraft('conditions',[]);const targets=attributeVocabulary(state.capabilities,value).targets;if(!Object.hasOwn(targets,draft.attributeTarget))setDraft('attributeTarget',Object.keys(targets)[0]);}emit();return;}
      if(name==='form-operator'){setDraft('operator',value==='equals'?'equals':'contains');emit();return;}
      if(name==='form-action'){if(value==='track'&&!trackFormSupported(state,['attributes','plate'].includes(draft.kind)?draft.kind:'video'))return;setDraft(isVideoInput(state.input)?'videoAction':'action',value==='count'?'count':value==='track'?'track':'find');emit();return;}
      if(name==='llm-profile'){const support=interpretationProfiles(state.capabilities);if(support.profiles.includes(value)&&support.available[value])setDraft('llmProfile',value);emit();return;}
      if(name==='attribute-target'){if(Object.hasOwn(attributeVocabulary(state.capabilities,draft.attributeDomain).targets,value))setDraft('attributeTarget',value);emit();return;}
      if(name==='attribute-add'){
        if(attributeVocabulary(state.capabilities,draft.attributeDomain).available&&draft.conditions.length<32){const row={row_id:'attribute-'+draft.nextCondition++,attribute:'',value:'',operator:attributeVocabulary(state.capabilities,draft.attributeDomain).operators.includes('equals')?'equals':''};setDraft('conditions',[...draft.conditions,row]);}emit();return;
      }
      if(['attribute-name','attribute-value','attribute-operator','attribute-remove'].includes(name)){
        let payload;try{payload=typeof value==='string'?JSON.parse(value):value;}catch(_){return;}
        if(!payload||typeof payload!=='object'||!draft.conditions.some(c=>c.row_id===payload.row_id))return;
        const vocabulary=attributeVocabulary(state.capabilities,draft.attributeDomain),attributes=vocabulary.targets[draft.attributeTarget]||{};
        if(name==='attribute-remove')setDraft('conditions',draft.conditions.filter(c=>c.row_id!==payload.row_id));
        else setDraft('conditions',draft.conditions.map(c=>{
          if(c.row_id!==payload.row_id)return c;
          if(name==='attribute-name'&&Object.hasOwn(attributes,payload.value))return {...c,attribute:payload.value,value:c.attribute===payload.value?c.value:''};
          if(name==='attribute-value'&&Object.hasOwn(attributes,c.attribute)&&attributes[c.attribute].includes(payload.value))return {...c,value:payload.value};
          if(name==='attribute-operator'&&vocabulary.operators.includes(payload.value))return {...c,operator:payload.value};
          return c;
        }));emit();return;
      }
      if(name==='clarification-choice'){if(!clarificationChoices(state)&&arr(state.clarification?.options).includes(value))setDraft('clarificationReply',String(value));emit();return;}
      if(name==='clarification-option'){if(canWrite()&&!draft.clarificationStale&&clarificationChoices(state)?.some(choice=>choice.option_id===value))draft.clarificationOption=value;emit();return;}
      if(!canWrite())return;
      if(name==='session-start'){
        const body=sessionStartBody(state,draft);if(body&&!['starting','active','stalled'].includes(state.session?.state)){draft.captureConsent=false;invoke('startSession',JSON.stringify(body));emit();}return;
      }
      if(name==='screen-region'){if(canWrite()&&draft.sessionKind==='screen'&&draft.screenMode==='region'&&draft.captureConsent&&state.capabilities?.sessions?.preview&&!state.pending_session_command&&!state.pending_command){invoke('chooseScreenRegion',JSON.stringify({source:{mode:'full',monitor:draft.sessionMonitor||'all'},consent:{capture:true}}));}return;}
      if(name==='session-stop'){if(['starting','active','stalled'].includes(state.session?.state))invoke('stopSession');return;}
      if(name==='session-preview'){if(state.session?.state==='active')invoke('loadSessionPreview',0);return;}
      if(name==='session-capture'||name==='session-reference'){if(state.session?.state==='active')invoke('captureSession',JSON.stringify({seconds_ago:0,...(name==='session-reference'?{reference:true}:{})}));return;}
      if(name==='session-clip'){const n=Number(draft.sessionClip);if(state.session?.state==='active'&&finiteRange(state.session.buffer_s,1,600)&&Number.isFinite(n)&&n>=1&&n<=state.session.buffer_s)invoke('captureSession',JSON.stringify({clip_s:n}));return;}
      if(name==='session-live'){const n=Number(draft.sessionDuration);if(state.session?.state==='active'&&Number.isFinite(n)&&n>=5&&n<=600){draft.pendingSessionDuration=JSON.stringify([state.server_instance_id,state.session.input_id]);invoke('selectSessionInput');draft.assistantNotice=tr("analysis.client.live_staged","Live input selected. Review the request, set the observation duration to {seconds} seconds, and confirm the new plan. Analysis has not started.",{seconds:n});emit();}return;}
      if(name==='capture-reference'){if(state.session?.state==='active')invoke('captureSession',JSON.stringify({seconds_ago:0,reference:true}));else if(state.input?.kind==='video'){const pts=Number(draft.captureTime);if(Number.isFinite(pts)&&pts>=0)invoke('captureInput',JSON.stringify({pts_s:pts,reference:true}));}return;}
      if(name==='capture-input'){const pts=Number(draft.captureTime),duration=state.input?.probe?.duration_s;if(state.input?.kind==='video'&&Number.isFinite(pts)&&pts>=0&&(!Number.isFinite(duration)||pts<duration))invoke('captureInput',JSON.stringify({pts_s:pts}));return;}
      if(name==='capture-find-all'){if(state.input?.kind==='image'&&state.input.source)submitRequest('submitForm',JSON.stringify({kind:'objects',target:'anything',action:'find'}));return;}
      if(name==='captured-source'){if(state.input?.kind==='image'&&state.input.source)invoke('useCapturedSource');return;}
      if(name==='quick-quote'){if(state.input&&draft.quickText.trim()&&draft.quickText.length<=500){draft.quickConsent=false;invoke('quoteQuickAnswer',draft.quickText.trim());}return;}
      if(name==='quick-start'){if(quickQuoteBound(state,draft)&&draft.quickConsent&&!state.pending_command&&!['running','queued'].includes(state.quick_answer?.state)){draft.quickConsent=false;invoke('startQuickAnswer',JSON.stringify({consent:{external_send:true},expected_quote_id:state.quick_quote.quote_id}));emit();}return;}
      if(name==='choose-image')invoke('chooseImage');
      if(name==='choose-input')invoke('chooseInput');
      if(name==='server-path'&&draft.serverPath.trim())invoke('registerServerPath',draft.serverPath.trim());
      if(name==='input-path'&&draft.serverPath.trim())invoke('registerInputPath',draft.serverPath.trim());
      if(name==='submit-text'&&state.input&&draft.requestText.trim())submitText(draft.requestText.trim());
      if(name==='retry-text'&&state.error?.code==='llm_failed'&&state.input)submitText(state.request_text||draft.requestText);
      if(name==='submit-form'&&state.input){
        const video=isVideoInput(state.input),scope=video&&['frame','appearances'].includes(draft.videoScope)?{scope:draft.videoScope}:{},kind=video&&!['attributes','plate','reading'].includes(draft.kind)?'video':draft.kind,action=video?draft.videoAction:draft.action;
        if(action==='track'&&!trackFormSupported(state,kind))return;
        if(kind==='reading'){if(readingSupported(state))submitRequest('submitForm',JSON.stringify({kind:'reading',...(['camera','screen'].includes(state.input?.kind)?{scope:'frame'}:{})}));}
        else if(kind==='video'){if((videoInputSupport(state.capabilities).available||['camera','screen'].includes(state.input.kind))&&videoTargetValid(draft.videoTarget,state.capabilities)&&(!scope.scope||countScopes(state).includes(scope.scope)))submitRequest('submitForm',JSON.stringify({kind:'video',target:draft.videoTarget.trim(),action,...scope}));}
        else if(kind==='attributes'){if(attributeFormValid(draft,state.capabilities))submitRequest('submitForm',JSON.stringify({kind:'attributes',target:draft.attributeTarget,...(draft.attributeTarget==='object'?{object_noun:draft.objectNoun.trim()}:{}),action,...scope,...(draft.attributeDomain!=='urban_street'?{domain:draft.attributeDomain}:{}),conditions:draft.conditions.map(({attribute,operator,value})=>({attribute,operator,value}))}));}
        else if(kind==='people'||draft.plateText.trim())submitRequest('submitForm',JSON.stringify({kind,text:draft.plateText.trim(),operator:draft.operator,action:kind==='people'?'count':action,...scope}));
      }
      if(name==='clarification-submit'&&state.clarification){
        const choices=clarificationChoices(state),text=(state.request_text||draft.requestText).trim();
        if(choices&&typeof bridge?.submitClarificationChoiceWithProfile==='function'){
          const answer={clarification_id:state.clarification.clarification_id};
          if(choices.some(choice=>choice.option_id===draft.clarificationOption))answer.option_id=draft.clarificationOption;
          if(draft.clarificationReply.trim())answer.reply=draft.clarificationReply.trim();
          if(answer.option_id||answer.reply)submitRequest('submitClarificationChoiceWithProfile',text,JSON.stringify(answer),draft.llmProfile);
        }else if(draft.clarificationReply.trim())submitText(text,draft.clarificationReply.trim());
      }
      if(name==='clarification-resubmit'&&state.clarification_resubmit_required)submitText(state.request_text);
      if(name==='confirm-task'&&state.task&&draft.confirmed&&!draft.changed){draft.warningReviewRequired=false;invoke('confirmTask');}
      if(name==='start-run'&&state.task_confirmed&&state.plan_confirmed!==false&&!Object.keys(planOverrides).length&&!draft.changed&&!draft.warningReviewRequired&&state.plan?.readiness?.state==='ready'&&!activeStates.has(state.run?.state))invoke('startRun');
      if(name==='cancel-run'&&activeStates.has(state.run?.state)&&state.run.state!=='cancelling')invoke('cancelRun');
      if(name==='resend'&&state.pending_command?.can_resend)invoke('resendCommand');
      if(name==='replace-cancel'&&state.pending_command?.can_replace)invoke('replaceLegacyCancel');
      if(name==='reset'){composeSelection=null;openDetails.clear();draft=newDraft();improvementDraft=newImprovementDraft();planOverrides={};scoreEdited=false;videoPage=0;draftRevision=0;submittedRevision=null;invoke('resetDraft');emit();}
    }
    function saveView() {
      const container=root.document?.getElementById('photo-tasks-view');if(!container)return;
      const active=root.document.activeElement;
      if(!focus?.reveal&&active&&container.contains(active)&&active.id)focus={id:active.id,start:active.selectionStart,end:active.selectionEnd,scroll:active.scrollTop};
      container.querySelectorAll('details[data-photo-disclosure]').forEach(node=>{if(node.dataset.photoDisclosure.startsWith('compose-'))return;if(node.open)openDetails.add(node.dataset.photoDisclosure);else openDetails.delete(node.dataset.photoDisclosure);});
    }
    function renderAll(mode) {
      saveView();const writable=canWrite(),blocked=!writable,input=state.input,videoSupport=videoInputSupport(state.capabilities),isVideo=isVideoInput(input);
      const unavailable=state.connection==='unavailable';
      const section=(id,title,body,current)=>'<section id="photo-'+id+'" class="pt-section'+(current?' pt-current':'')+'"'+(current?' aria-current="step"':'')+'><h2>'+title+'</h2>'+body+'</section>';
      const selected=(a,b)=>' aria-pressed="'+(a===b)+'"';
      let html='<div id="photo-tasks-view" class="photo-tasks"><header class="page-heading"><h1 data-help-label>'+ (videoSupport.available?tr("analysis.legacy.title_video","Photo and video analysis"):tr("analysis.legacy.title_image","Photo analysis"))+('</h1><p>'+esc(tr("analysis.legacy.intro","Choose a file and describe your task. Review the interpretation and plan before starting analysis."))+'</p></header>');
      html+='<aside class="pt-status" role="status">'+(unavailable?(("<p>"+esc(tr("analysis.legacy.connect","Photo analysis requires a connection to an analysis server. Connect to a server on this PC or another device."))+"</p><a href=\"#connections\">")+esc(tr("analysis.guard.connect_action","Connect a device"))+"</a>"):state.supported===false?('<p>'+esc(tr("analysis.legacy.unsupported","The connected server does not support the photo analysis API. Update it and check again."))+'</p>'):state.connection==='checking'?('<p>'+esc(tr("analysis.legacy.checking","Checking the server’s photo analysis features."))+'</p>'):'<p>'+esc(copy(state.message||tr("analysis.legacy.status","Showing task status received from the server.")))+'</p>'+facts([[tr("analysis.status.server_id","Server ID"),state.server_instance_id]])+(state.mutation_blocker?'<p class="pt-unknown">'+esc(copy(state.mutation_blocker))+'</p>':!state.can_write?('<p>'+esc(tr("analysis.legacy.readonly","This connection is read-only. Check analysis request permissions in connection settings."))+'</p>'):''))+button('refresh',tr("analysis.legacy.refresh","Refresh status"),state.busy||unavailable)+'</aside>';
      html+=renderError(state.error)+(state.busy?('<p class="pt-busy" role="status">'+esc(tr("analysis.legacy.busy","Processing the request."))+'</p>'):'');
      html+=section('input',videoSupport.available?tr("analysis.legacy.input_video","1. Choose a photo or video"):tr("analysis.legacy.input_image","1. Choose a photo"),renderInput(state,draft,blocked)+renderCapture(state,draft,blocked)+details('sessions',tr("analysis.legacy.sessions","Use a live screen or camera"),renderSessions(state,draft,blocked))+renderQuickAnswer(state,draft,blocked),!input);
      if(root.EfantasTaskExtensions?.render)html+=root.EfantasTaskExtensions.render(state);
      const photoForm='<div class="pt-button-row">'+button('form-kind',tr("analysis.request.people","Count people"),false,' data-value="people"'+selected(draft.kind,'people'))+button('form-kind',tr("analysis.request.plate","Find vehicles by license plate"),false,' data-value="plate"'+selected(draft.kind,'plate'))+button('form-kind',tr("analysis.legacy.attribute_form","Find by person, vehicle, or object attributes"),false,' data-value="attributes"'+selected(draft.kind,'attributes'))+(readingSupported(state)?button('form-kind',tr("analysis.request.read_text","Read visible text"),false,' data-value="reading"'+selected(draft.kind,'reading')):'')+'</div>'
        +(draft.kind==='reading'?renderReadingHelp(state):draft.kind==='attributes'?renderAttributeForm(draft,state.capabilities):draft.kind==='plate'?("<label for=\"photo-plate-text\">"+esc(tr("analysis.request.plate_label","Letters or numbers to find on the plate"))+"</label><input id=\"photo-plate-text\" data-photo-field=\"plateText\" value=\"")+esc(draft.plateText)+('" maxlength="128"><div class="pt-button-row" aria-label="'+esc(tr("analysis.legacy.text_comparison","Text comparison"))+'">')+button('form-operator',tr("analysis.request.contains","Contains"),false,' data-value="contains"'+selected(draft.operator,'contains'))+button('form-operator',tr("analysis.request.equals","Exact match"),false,' data-value="equals"'+selected(draft.operator,'equals'))+('</div><p class="pt-muted">'+esc(tr("analysis.legacy.plate_note","Vehicles include cars, trucks, buses, and motorcycles. License plate text is compared without spaces or symbols."))+'</p>'):("<p>"+esc(tr("analysis.request.people_note","Counts people detected in one photo."))+"</p>"))
        +(!['people','reading'].includes(draft.kind)?('<div class="pt-button-row" aria-label="'+esc(tr("analysis.legacy.output","Result options"))+'">')+button('form-action',tr("analysis.request.find","Find"),false,' data-value="find"'+selected(draft.action,'find'))+button('form-action',tr("analysis.request.count","Count"),false,' data-value="count"'+selected(draft.action,'count'))+'</div>':'')
        +button('submit-form',tr("analysis.request.submit_form","Use these conditions"),photoActionBlock(state,draft,'submit-form'));
      const form=isVideo?renderVideoForm(state,draft,blocked):photoForm;
      const support=interpretationProfiles(state.capabilities);
      const profileHelp={auto:support.sample?tr("analysis.llm.sample_note","Uses sample rules without calling an LLM."):tr("analysis.legacy.auto","Uses the server’s default interpretation profile. Check the result for the actual model and fallback."),local:tr("analysis.legacy.local","Uses the connected server’s local LLM, which may be on a different device from this app."),external:tr("analysis.legacy.external","Uses the external LLM API configured on the server. API charges may apply.")};
      const profilePicker=("<fieldset class=\"pt-llm-picker\"><legend data-help-label>"+esc(tr("analysis.llm.heading","Interpretation LLM"))+"</legend><div class=\"pt-button-row\">")+[['auto',tr("analysis.llm.auto","Automatic")],['local',tr("analysis.llm.local","Local LLM on server")],['external',tr("analysis.llm.external","External LLM API")]].filter(([value])=>support.profiles.includes(value)).map(([value,title])=>button('llm-profile',title,!support.available[value],' data-value="'+value+'"'+selected(draft.llmProfile,value))).join('')+'</div><p>'+esc(profileHelp[draft.llmProfile]||tr("analysis.llm.choose_again","Choose a request interpretation method."))+'</p>'+renderGeneratedLanguageNotice(state.capabilities)
        +(!support.declared?('<p class="pt-muted">'+esc(tr("analysis.legacy.no_profile_support","LLM profile selection support is unknown. Use automatic selection or update the server."))+'</p>'):'')
        +(!support.profiles.length?('<p class="pt-unknown">'+esc(tr("analysis.legacy.no_profiles","No supported interpretation profile was found. Check the server version or use the form below."))+'</p>'):'')
        +(!support.profiles.includes(draft.llmProfile)||!support.available[draft.llmProfile]?('<p class="pt-unknown">'+esc(tr("analysis.legacy.profile_unavailable","The selected interpretation profile is unavailable. Check settings or choose another profile."))+'</p>'):'')
        +(support.profiles.includes('local')&&!support.available.local?(("<p>"+esc(tr("analysis.legacy.prepare_local","Prepare a local LLM on the connected server first."))+" <a href=\"#settings\" data-local-llm-open>")+esc(tr("analysis.llm.prepare","Set up a local LLM"))+"</a></p>"):'')
        +(support.profiles.includes('external')&&!support.available.external?("<p class=\"pt-muted\">"+esc(tr("analysis.llm.external_missing","The server’s external LLM API is not ready."))+"</p>"):'')
        +facts([[tr("analysis.llm.server_note","Server information"),support.note],[tr("analysis.llm.server_model","Local model on server"),support.local_model],[tr("analysis.legacy.auto_details","Automatic selection details"),support.fallback?.auto]])+'</fieldset>';
      html+=section('request',tr("analysis.legacy.request","2. Describe your task"),(draft.assistantNotice?'<p class="pt-status" role="status">'+esc(draft.assistantNotice)+'</p>':'')+("<label for=\"photo-request-text\">"+esc(tr("analysis.request.heading","What to find"))+"</label><textarea id=\"photo-request-text\" data-photo-field=\"requestText\" rows=\"3\" maxlength=\"8000\" placeholder=\"")+(isVideo?tr("analysis.request.video_example","Example: Find dogs in this video"):tr("analysis.request.photo_example","Example: How many people are in this photo?"))+'">'+esc(draft.requestText)+'</textarea>'+profilePicker+('<p class="pt-muted">'+esc(tr("analysis.legacy.llm_note","Interpretation uses the server’s configured LLM. External API charges may apply."))+'</p>')+button('submit-text',tr("analysis.request.interpret","Interpret request"),photoActionBlock(state,draft,'submit-text'))+requestLimits(state)+details('request-form',tr("analysis.request.form","Use a form without an LLM"),form),!!input&&!state.task&&!state.clarification);
      if(state.clarification)html+=section('clarification',clarificationTitle(state),'<p class="pt-request">'+esc(copy(state.clarification.question))+'</p>'+renderInterpretation(state.interpretation)+renderClarificationChoices(state,draft)+("<label for=\"photo-clarification-reply\">"+esc(tr("analysis.request.extra","Additional details"))+"</label><textarea id=\"photo-clarification-reply\" data-photo-field=\"clarificationReply\" rows=\"2\">")+esc(draft.clarificationReply)+('</textarea><p class="pt-muted">'+esc(tr("analysis.legacy.clarification_note","Choose an option and add details. Your original request is kept, and your reply is sent as a clarification."))+'</p>')+details('original-request',tr("analysis.request.original","Original request"),'<p data-preserve-text>'+esc(state.request_text||draft.requestText)+'</p>')+button('clarification-submit',tr("analysis.request.send_extra","Send details"),photoActionBlock(state,draft,'clarification-submit')),true);
      if(state.task)html+=section('confirm',tr("analysis.legacy.confirm","3. Review the request"),renderTask(state.task,state.interpretation,'developer',state.task_sha256)+(draft.warningReviewRequired?('<p class="pt-unknown">'+esc(tr("analysis.legacy.warning","New review details appeared. Read them and confirm the request before creating a plan."))+'</p>'):'')+(draft.changed?('<p class="pt-unknown">'+esc(tr("analysis.legacy.changed","You edited the input. Resubmit the request above and review the new interpretation."))+'</p>'):'')+'<label class="pt-check"><input type="checkbox" id="photo-confirm-task"'+(draft.confirmed?' checked':'')+("><span>"+esc(tr("analysis.confirm.checkbox","I checked the target, conditions, and execution limits."))+"</span></label>")+(needsReviewCheck(state,draft)?'<p id="photo-confirm-hint" class="pt-required-note" role="status">'+esc(tr('analysis.confirm.required_hint',"Required: select the checkbox above to create a plan."))+'</p>':'')+button('confirm-task',state.plan?tr("analysis.confirm.replan","Review and rebuild plan"):tr("analysis.confirm.plan","Review and create plan"),photoActionBlock(state,draft,'confirm-task'))+('<p class="pt-muted">'+esc(tr("analysis.legacy.confirm_note","Correct the request above if needed and submit it again. This step does not start analysis."))+'</p>'),!state.plan);
      if(state.plan||state.readiness&&state.task)html+=section('plan',tr("analysis.legacy.plan","4. Review the execution plan"),renderPlan(state.plan,state.readiness,state.run,state)+renderPlanEditor(state,planOverrides)+(state.plan&&state.plan_confirmed===false?('<p class="pt-unknown">'+esc(tr("analysis.legacy.plan_notice","The plan was created or changed. Review its models and settings, then confirm this version."))+'</p>')+button('confirm-plan',tr('analysis.plan.approve_version',"Approve plan version {revision}",{revision:state.plan.plan_revision}),photoActionBlock(state,draft,'confirm-plan','',planOverrides),' data-value="'+esc(planScope(state))+'"'):'')+button('start-run',tr("analysis.run.start","Start analysis with this plan"),photoActionBlock(state,draft,'start-run','',planOverrides),' class="button primary"'),!!state.plan&&!state.run);
      if(state.pending_command?.uncertain)html+='<aside class="pt-status">'+(state.pending_command.kind==='improvement'?('<p>'+esc(tr("analysis.pending.improvement","The review result is still unknown. Use its command ID to check the saved result; checking does not run it again."))+'</p>')+button('recover-improvement',tr("analysis.pending.check","Check request result"),state.connection!=='ready'||state.busy||!state.pending_command.can_recover)+(state.pending_command.legacy_unbound?('<p class="pt-unknown">'+esc(tr("analysis.pending.unbound_improvement","This older app request lacks server or quote details. Check its result first. It is not resent automatically."))+'</p>'):button('resend',tr("analysis.pending.resend","Manually resend the same request"),blocked||!state.pending_command.can_resend)):state.pending_command.legacy_unbound?('<p>'+esc(tr("analysis.pending.old_cancel","This older stop request lacks server verification details. Check the original server and run state before sending a new stop request."))+'</p>')+button('replace-cancel',tr("analysis.pending.replace_cancel","Check the server, then request a stop again"),blocked||!state.pending_command.can_replace):('<p>'+esc(tr("analysis.pending.polling","Checking whether the server received the request using the same command ID, without creating a duplicate run."))+'</p>')+button('resend',tr("analysis.pending.recover","Check result with the same command ID"),blocked||!state.pending_command.can_resend))+'</aside>';
      if(state.run){const run=state.run;html+=section('run',tr("analysis.legacy.run","5. Progress and results"),badge(label(states,run.state),run.state==='succeeded'?'success':run.state==='running'?'current':'attention')+facts([[tr("analysis.run.id","Run ID"),run.run_id],[tr("analysis.run.updated","Last updated"),run.updated_at]])+(run.state==='cancelling'?('<p>'+esc(tr("analysis.legacy.cancelling","Processing cancellation. Wait for the cancelled status."))+'</p>'):'')+(run.state==='interrupted'?('<p>'+esc(tr("analysis.legacy.interrupted","The run was interrupted. It will not restart automatically. Review the input and request before starting a new run."))+'</p>'):'')+renderError(run.error)+(run.error?.code==='config_changed'?('<p class="pt-unknown">'+esc(tr("analysis.legacy.config_changed","Models or decision settings changed after approval, so the run did not start. Review the request and create a new plan. Previous runs are not restarted automatically."))+'</p>')+button('new-plan-review',tr("analysis.run.new_plan","Create a new plan")):'')+renderReadiness(null,run.quality,videoRun(state)?'video':'image',run,state)+renderRunProgress(state)+button('cancel-run',tr("analysis.run.stop","Stop analysis"),blocked||!activeStates.has(run.state)||run.state==='cancelling')+details('run-events',tr("analysis.legacy.events_count","Run events ({count})",{count:arr(state.events).length}),'<ol class="pt-events">'+arr(state.events).map(e=>'<li><time>'+esc(e.at)+'</time> '+esc(e.node_id?e.node_id+': ':'')+esc(label(states,e.state))+(e.info?' '+esc(copy(e.info)):'')+'</li>').join('')+'</ol>')+renderResult(state,videoPage,{confirmationPage,confirmationConsent})+(!videoRun(state)&&!arr(state.plan?.nodes).some(n=>n.block==='identity.face')?renderImprovements(state,improvementDraft):''),true);}
      html+=section('history',tr("analysis.legacy.history","Saved runs"),('<p>'+esc(tr("analysis.legacy.history_note","App and MCP runs can be checked using the same ID. Selecting a saved run does not start analysis."))+'</p><div class="pt-history">')+(arr(state.runs).map(run=>button('select-run',label(states,run.state)+' · '+run.run_id,state.busy,' data-value="'+esc(run.run_id)+'"'+selected(state.selected_run_id,run.run_id))).join('')||('<p class="pt-muted">'+esc(tr("analysis.history.empty","No saved runs yet."))+'</p>'))+'</div>'+button('reset',videoSupport.available?tr("analysis.legacy.reset_video","Prepare a new photo or video analysis"):tr("analysis.legacy.reset_image","Prepare a new photo analysis"),blocked),false);
      return html+'</div>';
    }
    const viewTitles={compose:uiText("analysis.view.compose","Start analysis"),activity:uiText("analysis.view.activity","Activity"),results:uiText("analysis.view.results","Analysis results"),models:uiText("analysis.prepare.route.task-models","Analysis models"),identity:uiText("analysis.view.identity","Person comparison"),references:uiText("analysis.view.references","References")};
    const viewTitle=view=>view==='models'?tr('analysis.models.heading',"Analysis models"):tr('analysis.view.'+view,viewTitles[view]);
    const routeFor={compose:'photo-tasks',activity:'activity',results:'analysis-results',models:'task-models',identity:'identity',references:'references'};
    const link=(view,title)=>'<a class="pt-view-link" href="#'+routeFor[view]+'">'+esc(title||viewTitle(view))+'</a>';
    function completedRunBound() {
      const run=state.run,task=state.task,plan=state.plan,input=state.input;
      return !!run&&terminalStates.has(run.state)&&!!task&&!!plan&&!!input
        &&run.task_id===task.task_id&&run.plan_id===plan.plan_id&&run.plan_revision===plan.plan_revision
        &&plan.task_id===task.task_id&&arr(run.input_ids).includes(input.input_id)
        &&arr(plan.inputs).some(i=>i.input_id===input.input_id)&&arr(task.inputs).some(i=>i.input_id===input.input_id)
        &&(!state.server_instance_id||run.server_instance_id===state.server_instance_id)
        &&!draft.changed&&!draft.warningReviewRequired&&!state.clarification&&!Object.keys(planOverrides).length;
    }
    function stepState() {
      if(!state.input)return 'input';
      if(!state.task||state.clarification||draft.changed)return 'request';
      // Restoring a completed run does not approve another execution. It only
      // tells navigation that this bound task has already passed these stages.
      if(completedRunBound())return 'execute';
      if(!state.task_confirmed||draft.warningReviewRequired)return 'confirm';
      if(!state.plan||state.plan_confirmed===false||Object.keys(planOverrides).length)return 'plan';
      return 'execute';
    }
    function focusedSection(id,title,body,current=false) {
      return '<section id="photo-'+id+'" data-photo-section="'+({result:'results',sessions:'sessions',run:'run'}[id]||id)+'" tabindex="-1" class="pt-section'+(current?' pt-current':'')+'"'+(current?' aria-current="step"':'')+'><h2>'+esc(title)+'</h2>'+body+'</section>';
    }
    function renderStatus(role,view) {
      const unavailable=state.connection==='unavailable';
      // A short title, then only the messages that need attention; refresh is an icon at the end of the bar.
      const messages=unavailable?("<p>"+esc(tr("analysis.status.connect_note","Connect to an analysis server on this PC or another device."))+"</p><a href=\"#connections\">"+esc(tr("analysis.status.connect","Open connection settings"))+"</a>"):state.supported===false?("<p>"+esc(tr("analysis.status.unsupported","This server does not support the analysis API. Update it and try again."))+"</p>"):state.connection==='checking'?("<p>"+esc(tr("analysis.status.checking","Checking the server’s analysis features."))+"</p>"):(state.message?'<p>'+esc(copy(state.message))+'</p>':'')+(state.mutation_blocker?'<p class="pt-unknown">'+esc(copy(state.mutation_blocker))+'</p>' : (state.write_allowed===false||(!Object.hasOwn(state,'write_allowed')&&!state.can_write))?("<p>"+esc(state.any_write_allowed===true?tr("workbench.next_permission_title","This connection does not allow analysis requests.")+" "+tr("workbench.next_readonly_help","Check request permissions in Connection settings before starting analysis."):tr("analysis.status.readonly","This connection is read-only. Enable analysis requests in connection settings."))+"</p>"):'');
      const links=(view!=='compose'?link('compose',tr("analysis.status.back","Back to request")):'')+((state.pending_command||state.pending_session_command)&&view!=='activity'?link('activity',tr("analysis.status.pending","View pending command")):'');
      // A connected bar with nothing to report says so in one line instead of standing empty.
      const idle=!messages&&state.connection==='ready'?'<p class="pt-status-note">'+esc(view==='compose'&&!state.input&&!state.session?tr("analysis.status.ready_input","Analysis server connected · Choose an input to begin"):tr("analysis.status.ready","Analysis server connected"))+'</p>':'';
      return '<aside class="pt-status pt-connection-summary" role="status"><strong class="pt-status-title">'+esc(tr("analysis.status.title","Task status"))+'</strong>'+(messages||idle)+(links?'<div class="pt-button-row">'+links+'</div>':'')+(['developer','researcher'].includes(role)?details('server-identity',tr("analysis.status.server","Server details"),facts([[tr("analysis.status.server_id","Server ID"),state.server_instance_id]])):'')+iconButton('refresh',tr("analysis.status.refresh","Refresh task status"),refreshIcon,state.busy||unavailable,'pt-status-refresh')+'</aside>'+renderError(state.error,role)+(state.busy?(interpretationWaiting(state)?'<div class="pt-busy pt-interpreting" role="status"><strong>'+esc(tr('analysis.request.interpreting',"Interpreting the request."))+'</strong><span data-photo-interpretation-elapsed>'+esc(elapsedInterpretation())+'</span>'+button('stop-interpretation-wait',tr('analysis.request.stop_waiting',"Stop waiting"))+'<p>'+esc(tr('analysis.request.wait_note',"Stopping this wait does not stop LLM processing on the server."))+'</p></div>':("<p class=\"pt-busy\" role=\"status\">"+esc(tr("analysis.status.busy","Processing the request. Wait for the result before sending again."))+"</p>")):'');
    }
    function renderRequestBody(blocked,isVideo,role) {
      const selected=(a,b)=>' aria-pressed="'+(a===b)+'"';
      const photoForm='<div class="pt-button-row">'+button('form-kind',tr("analysis.request.people","Count people"),false,' data-value="people"'+selected(draft.kind,'people'))+button('form-kind',tr("analysis.request.plate","Find vehicles by license plate"),false,' data-value="plate"'+selected(draft.kind,'plate'))+button('form-kind',tr("analysis.request.attributes","Find by attributes"),false,' data-value="attributes"'+selected(draft.kind,'attributes'))+(readingSupported(state)?button('form-kind',tr("analysis.request.read_text","Read visible text"),false,' data-value="reading"'+selected(draft.kind,'reading')):'')+'</div>'
        +(draft.kind==='reading'?renderReadingHelp(state):draft.kind==='attributes'?renderAttributeForm(draft,state.capabilities):draft.kind==='plate'?("<label for=\"photo-plate-text\">"+esc(tr("analysis.request.plate_label","Letters or numbers to find on the plate"))+"</label><input id=\"photo-plate-text\" data-photo-field=\"plateText\" value=\"")+esc(draft.plateText)+'" maxlength="128"><div class="pt-button-row">'+button('form-operator',tr("analysis.request.contains","Contains"),false,' data-value="contains"'+selected(draft.operator,'contains'))+button('form-operator',tr("analysis.request.equals","Exact match"),false,' data-value="equals"'+selected(draft.operator,'equals'))+("</div><p class=\"pt-muted\">"+esc(tr("analysis.request.plate_note","Plate text is compared without spaces or punctuation."))+"</p>"):("<p>"+esc(tr("analysis.request.people_note","Counts people detected in one photo."))+"</p>"))
        +(!['people','reading'].includes(draft.kind)?'<div class="pt-button-row">'+button('form-action',tr("analysis.request.find","Find"),false,' data-value="find"'+selected(draft.action,'find'))+button('form-action',tr("analysis.request.count","Count"),false,' data-value="count"'+selected(draft.action,'count'))+'</div>':'')
        +button('submit-form',tr("analysis.request.submit_form","Use these conditions"),photoActionBlock(state,draft,'submit-form'));
      const support=interpretationProfiles(state.capabilities),help={auto:support.sample?tr("analysis.llm.sample_note","Uses sample rules without calling an LLM."):tr("analysis.llm.auto_note","Uses the server’s default LLM. The response shows which model was used."),local:tr("analysis.llm.local_note","Uses the connected server’s local LLM, which may be on another device."),external:tr("analysis.llm.external_note","Uses the external API configured on the server. API charges may apply.")};
      const picker=("<fieldset class=\"pt-llm-picker\"><legend data-help-label>"+esc(tr("analysis.llm.heading","Interpretation LLM"))+"</legend><div class=\"pt-button-row\">")+[['auto',tr("analysis.llm.auto","Automatic")],['local',tr("analysis.llm.local","Local LLM on server")],['external',tr("analysis.llm.external","External LLM API")]].filter(([value])=>support.profiles.includes(value)).map(([value,title])=>button('llm-profile',title,!support.available[value],' data-value="'+value+'"'+selected(draft.llmProfile,value))).join('')+'</div><p>'+esc(help[draft.llmProfile]||tr("analysis.llm.choose_again","Choose a request interpretation method."))+'</p>'+renderGeneratedLanguageNotice(state.capabilities)
        +(!support.profiles.includes(draft.llmProfile)||!support.available[draft.llmProfile]?("<p class=\"pt-unknown\">"+esc(tr("analysis.llm.unavailable","The selected interpretation method is unavailable. Choose another method or check connection settings."))+"</p>"):'')
        +(support.profiles.includes('local')&&!support.available.local?'<p>'+preparationButton({route:'settings',item:'llm'})+'</p>':'')
        +(support.profiles.includes('external')&&!support.available.external?("<p class=\"pt-muted\">"+esc(tr("analysis.llm.external_missing","The server’s external LLM API is not ready."))+"</p>"):'')
        +facts([[tr("analysis.llm.server_note","Server information"),support.note],[tr("analysis.llm.server_model","Local model on server"),support.local_model]])+'</fieldset>';
      // The stage's process blocks in drawing order (see stageBlocks): the request text, how it is interpreted, sending
      // it, the details the server asks for (only while it asks) and the other ways to ask.
      const asked=!!state.clarification;
      // The server answered this exact request: with a task, or with a question about it.
      const answered=(!!state.task||asked)&&!draft.changed;
      const profileReady=support.profiles.includes(draft.llmProfile)&&support.available[draft.llmProfile]===true;
      const profileName=label({auto:tr("analysis.llm.auto","Automatic"),local:tr("analysis.llm.local","Local LLM on server"),external:tr("analysis.llm.external","External LLM API")},draft.llmProfile);
      return [
        // A form request, or a request restored after a restart, leaves the local text empty; the answer still counts.
        {key:'text',title:tr('analysis.process.request.text',"Write the request"),step:{level:'required',done:!!draft.requestText.trim()||answered},
          body:(draft.assistantNotice?'<p class="pt-status" role="status">'+esc(draft.assistantNotice)+'</p>':'')+("<label for=\"photo-request-text\">"+esc(tr("analysis.request.heading","What to find"))+"</label><textarea id=\"photo-request-text\" data-photo-field=\"requestText\" rows=\"3\" maxlength=\"8000\" placeholder=\"")+(isVideo?tr("analysis.request.video_example","Example: Find dogs in this video"):tr("analysis.request.photo_example","Example: How many people are in this photo?"))+'">'+esc(draft.requestText)+'</textarea>'},
        {key:'llm',title:tr('analysis.process.request.llm',"Choose how to interpret"),step:{level:'recommended',done:profileReady,note:profileReady?tr('analysis.process.note.method',"Chosen: {name}",{name:profileName}):tr("analysis.llm.unavailable","The selected interpretation method is unavailable. Choose another method or check connection settings.")},body:picker},
        {key:'interpret',title:tr('analysis.process.request.interpret',"Interpret the request"),step:{level:'required',done:answered,note:draft.changed?tr("analysis.confirm.changed","The request changed. Send it again and review the new interpretation."):asked&&answered?tr('analysis.process.note.asked',"More details were requested. Answer below."):''},
          body:button('submit-text',tr("analysis.request.interpret","Interpret request"),photoActionBlock(state,draft,'submit-text'))+requestLimits(state)},
        asked?{key:'details',title:tr('analysis.process.request.details',"Add more details"),step:{level:'required',done:false},body:renderClarification(blocked)}:null,
        {key:'more',title:tr('analysis.process.request.more',"Other ways to ask"),step:{level:'optional',done:null},
          body:details('request-form',tr("analysis.request.form","Use a form without an LLM"),isVideo?renderVideoForm(state,draft,blocked):photoForm)
            +'<div class="pt-button-row">'+link('references',tr("analysis.request.references","Prepare image or person references"))+link('identity',tr("analysis.request.identity","Find a registered person"))+preparationButton({route:'task-models'})+'</div>'
            +details('quick-answer',tr("analysis.request.quick","Ask an external LLM (optional)"),renderQuickAnswer(state,draft,blocked,role))},
      ];
    }
    function renderClarification(blocked) {
      if(!state.clarification)return '';
      return '<aside id="photo-clarification" class="pt-clarification"><h3>'+esc(clarificationTitle(state))+'</h3><p class="pt-request">'+esc(copy(state.clarification.question))+'</p>'+renderInterpretation(state.interpretation)+renderClarificationChoices(state,draft)+("<label for=\"photo-clarification-reply\">"+esc(tr("analysis.request.extra","Additional details"))+"</label><textarea id=\"photo-clarification-reply\" data-photo-field=\"clarificationReply\" rows=\"2\">")+esc(draft.clarificationReply)+'</textarea>'+details('original-request',tr("analysis.request.original","Original request"),'<p data-preserve-text>'+esc(state.request_text||draft.requestText)+'</p>')+button('clarification-submit',tr("analysis.request.send_extra","Send details"),photoActionBlock(state,draft,'clarification-submit'))+'</aside>';
    }
    // One compose stage as process blocks (process-steps.js): each block's suggested order, how much it matters and
    // whether it is done. A row is {key,title,step,body}, or {body} for a part drawn as it is (the live capture panel
    // draws its own blocks). Only the current stage marks the block to do next. The data-key keeps each block in place
    // when a redraw adds or removes another one. Without process-steps.js (unit tests that load this file alone) the
    // same parts are joined in the same order.
    function stageBlocks(stage,rows,live) {
      const shown=rows.filter(Boolean),ps=root.EfantasProcessSteps;
      if(typeof ps?.plan!=='function'||typeof ps.block!=='function')return shown.map(row=>row.body).join('');
      const planned=ps.plan(shown.map(row=>row.step||null));
      return shown.map((row,index)=>{
        const step=planned[index];
        if(!step)return row.body;
        return ps.block(live?step:{...step,current:false},'<h3 class="pt-process-title">'+esc(row.title)+'</h3>',row.body,
          {className:'pt-process'+(row.body?'':' pt-process-head-only'),extra:' data-key="photo-process-'+stage+'-'+row.key+'" data-photo-process="'+row.key+'"'});
      }).join('');
    }
    function renderCompose(role,blocked) {
      const input=state.input,isVideo=isVideoInput(input),current=stepState(),selected=composeSelection||current;
      const steps=[['input',tr("analysis.step.input","Choose input"),tr("analysis.step.input_hint","Photo, video, or live input")],['request',tr("analysis.step.request","Write request"),tr("analysis.step.request_hint","Describe what to find")],['confirm',tr("analysis.step.confirm","Review request"),tr("analysis.step.confirm_hint","Review the target and conditions")],['plan',tr("analysis.step.plan","Review plan"),tr("analysis.step.plan_hint","Review the models and blocks")],['execute',tr("analysis.step.execute","Start analysis"),tr("analysis.step.execute_hint","Run the reviewed plan")]];
      const reachable=id=>id==='input'||id==='request'&&!!input||id==='confirm'&&!!state.task||id==='plan'&&!!state.task||id==='execute'&&!!state.plan;
      const summaryFor=id=>id==='input'?(input?.name||tr("analysis.input.empty","Choose an input")):id==='request'?(state.request_text||draft.requestText||tr("analysis.request.empty","Describe the task")):id==='confirm'?(state.task_confirmed?tr("analysis.request.reviewed","Request reviewed"):tr("analysis.request.review_needed","Review the request")):id==='plan'?(state.plan?tr(state.plan_confirmed?'analysis.plan.reviewed_version':'analysis.plan.review_version',uiText("p2.analysis.photo_tasks.b585142ecb74","Plan revision {revision}")+(state.plan_confirmed?uiText("p2.analysis.photo_tasks.3028548608ea"," confirmed"):uiText("p2.analysis.photo_tasks.e092351a4a92"," needs confirmation")),{revision:state.plan.plan_revision}):tr("analysis.plan.empty","Prepare a plan")):label(states,state.run?.state||'pending');
      let html=(completedRunBound()&&state.run?.result?('<section id="photo-answer" data-photo-section="answer" tabindex="-1" class="pt-section pt-answer pt-current" aria-label="'+esc(tr("analysis.compose.answer_label","Analysis result summary"))+'">')+renderAnswer(state,role)+renderRerun()+'<div class="pt-button-row">'+link('results',tr("analysis.run.view_results","View results"))+'</div></section>':'')+('<nav class="pt-step-nav" aria-label="'+esc(tr("analysis.compose.steps_label","Analysis preparation steps"))+'">')+steps.map(([id,title],index)=>'<button type="button" data-photo-action="compose-step" data-value="'+id+'" class="'+(id===selected?'selected':'')+'" aria-current="'+(id===current?'step':'false')+'"'+(!reachable(id)?blockedAttributes(photoActionBlock(state,draft,'compose-step',id)):'')+'><span class="pt-step-number">'+(index+1)+'</span><span>'+esc(title)+(id===current?("<small>"+esc(tr("analysis.step.current","Current step"))+"</small>"):'')+'</span></button>').join('')+'</nav>';
      if(state.input||state.task||state.run||draft.requestText.trim()||state.session)html+='<div class="pt-compose-tools">'+button('reset',tr("analysis.run.new","New analysis"),photoActionBlock(state,draft,'reset'))+'</div>';
      if(preparationSnapshot().active&&preparationContext.returned)html+='<aside class="pt-preparation-return" data-key="analysis-preparation-resumed"><strong>'+esc(tr('analysis.prepare.resumed',"Continue by reviewing the request"))+'</strong><p>'+esc(tr('analysis.prepare.review_note',"After preparation, review the request and create a new plan. Analysis will not start automatically."))+'</p>'+button('compose-step',tr('analysis.prepare.review_request',"Review request"),false,' data-value="'+(state.task?'confirm':state.input?'request':'input')+'"')+'</aside>';
      const sourceMode=draft.inputMode;
      // A server without live sessions offers one input method: no switch, unless the draft is on live and needs the way back.
      const sourceChoices=!state.capabilities?.sessions&&sourceMode==='file'?'':'<div class="pt-source-choices" aria-label="'+esc(tr('analysis.input.method',"Input method"))+'">'+button('input-mode',tr("analysis.input.files","Photo or saved video"),false,' data-value="file" aria-pressed="'+(sourceMode==='file')+'"')+(state.capabilities?.sessions?button('input-mode',tr("analysis.input.live","Live screen or camera"),false,' data-value="live" aria-pressed="'+(sourceMode==='live')+'"'):'')+'</div>';
      const capture=renderCapture(state,draft,blocked),inputName=typeof input?.name==='string'?input.name.trim():'';
      const method=sourceChoices?{key:'method',title:tr('analysis.input.method',"Input method"),step:{level:'optional',done:null},body:sourceChoices}:null;
      const file={key:'file',title:tr('analysis.process.input.file',"Choose the file to analyze"),step:{level:'required',done:!!input,note:inputName?tr('analysis.process.note.input',"Chosen: {name}",{name:inputName}):''},body:renderInput(state,draft,blocked)};
      const frame=capture?{key:'frame',title:tr('analysis.process.input.frame',"Capture a frame"),step:{level:'optional',done:input?.kind==='image'&&!!input.source},body:capture}:null;
      // On a fresh analysis, keep the primary file picker above optional source switches. Once an input is selected,
      // keep source switches first. In live mode the capture panel draws its own blocks, so it is not wrapped here.
      const inputRows=sourceMode==='live'?[method,{body:renderSessions(state,draft,blocked,role)},input?{body:'<p class="pt-selection-summary">'+esc(tr("analysis.compose.selected_input","Selected analysis input:"))+' '+esc(input.name||label({camera:tr("capture.camera","Camera"),screen:tr("analysis.compose.screen","Screen capture")},input.kind))+'</p>'}:null]:!input?[file,frame,method]:[method,file,frame];
      // A changed request or new warnings undo every later stage's done mark until the request is reviewed again.
      const stale=draft.changed||draft.warningReviewRequired,staleNote=draft.changed?tr("analysis.confirm.changed","The request changed. Send it again and review the new interpretation."):draft.warningReviewRequired?tr("analysis.confirm.new_warning","There is new information to review. Check the request again."):'';
      // Creating the plan clears the checkbox (a new plan is a new review); the server's confirmation keeps the block done.
      const confirmedOnServer=!!state.task_confirmed&&!stale;
      // A restored finished run of this exact task, plan and input passed these steps (the stage badges say so too);
      // running again still needs the confirmation and the approval, so their controls stay as they are.
      const passed=completedRunBound(),passedNote=tr('analysis.process.note.passed',"Based on the finished analysis. To run it again, do this step again.");
      // A plan the server did not mark ready can be neither approved nor started (the native side refuses both), so the
      // approval and start blocks claim nothing for it. When models are missing, the way on is to prepare them and then
      // create a new plan: that plan, and the confirmation it needs again, are the blocks not done.
      const planState=state.plan?.readiness?.state,planBlocked=!!state.plan&&typeof planState==='string'&&planState!=='ready'&&!passed;
      const needsSetup=planBlocked&&planState==='needs_setup';
      const checkDone=draft.confirmed||!needsSetup&&confirmedOnServer||passed;
      const confirmRows=state.task?[
        {key:'read',title:tr('analysis.process.confirm.read',"Read the interpretation"),step:{level:'recommended',done:null},body:renderTask(state.task,state.interpretation,role,state.task_sha256)+(draft.warningReviewRequired?("<p class=\"pt-unknown\">"+esc(tr("analysis.confirm.new_warning","There is new information to review. Check the request again."))+"</p>"):'')+(draft.changed?("<p class=\"pt-unknown\">"+esc(tr("analysis.confirm.changed","The request changed. Send it again and review the new interpretation."))+"</p>"):'')},
        {key:'check',title:tr('analysis.process.confirm.check',"Confirm the request"),step:{level:'required',done:checkDone,note:draft.confirmed||!checkDone?'':confirmedOnServer?tr('analysis.process.note.confirmed',"You already confirmed this request."):passed?passedNote:''},body:'<label class="pt-check"><input type="checkbox" id="photo-confirm-task"'+(draft.confirmed?' checked':'')+(blocked?' disabled':'')+("><span>"+esc(tr("analysis.confirm.checkbox","I checked the target, conditions, and execution limits."))+"</span></label>")+(needsReviewCheck(state,draft)&&!checkDone?'<p id="photo-confirm-hint" class="pt-required-note" role="status">'+esc(tr('analysis.confirm.required_hint',"Required: select the checkbox above to create a plan."))+'</p>':'')},
        {key:'plan',title:tr('analysis.process.confirm.plan',"Create the plan"),step:{level:'required',done:!!state.plan&&confirmedOnServer&&!needsSetup||passed,note:needsSetup?tr('analysis.prepare.review_note',"After preparation, review the request and create a new plan. Analysis will not start automatically."):!(state.plan&&confirmedOnServer)&&passed?passedNote:''},body:button('confirm-task',state.plan?tr("analysis.confirm.replan","Review and rebuild plan"):tr("analysis.confirm.plan","Review and create plan"),photoActionBlock(state,draft,'confirm-task'))+("<p class=\"pt-muted\">"+esc(tr("analysis.confirm.no_run","This step does not start analysis."))+"</p>")},
      ]:[{body:"<p class=\"pt-muted\">"+esc(tr("analysis.confirm.placeholder","The interpreted request will appear here."))+"</p>"}];
      // Unapplied plan edits block the approval and the start, so that optional block is required until they are applied or discarded.
      const editor=renderPlanEditor(state,planOverrides),pendingEdits=Object.keys(planOverrides).length>0;
      const planRows=state.plan||state.readiness?[
        {key:'review',title:tr('analysis.process.plan.review',"Read the plan"),step:{level:'recommended',done:null},body:renderPlan(state.plan,state.readiness,state.run,state)},
        editor?{key:'settings',title:tr('analysis.process.plan.settings',"Change plan settings"),step:{level:pendingEdits?'required':'optional',done:pendingEdits?false:null,note:pendingEdits?tr("analysis.guard.plan_edits","The plan has unapplied edits. Apply or discard them first."):''},body:editor}:null,
        // A server without plan approval (plan_confirmed missing) has no such block. Once approved, only the head stays.
        state.plan&&typeof state.plan_confirmed==='boolean'?{key:'approve',title:tr('analysis.process.plan.approve',"Approve this plan version"),step:{level:'required',done:planBlocked?null:state.plan_confirmed&&!stale||passed,note:state.plan_confirmed?stale?staleNote:tr('analysis.plan.reviewed_version',"Plan version {revision}: reviewed",{revision:state.plan.plan_revision}):passed?passedNote:''},
          body:state.plan_confirmed?'':("<p class=\"pt-unknown\">"+esc(tr("analysis.plan.review_notice","This plan is new or changed. Review its settings and approve this version."))+"</p>")+button('confirm-plan',tr('analysis.plan.approve_version',"Approve plan version {revision}",{revision:state.plan.plan_revision}),photoActionBlock(state,draft,'confirm-plan','',planOverrides),' data-value="'+esc(planScope(state))+'"')}:null,
      ]:[{body:"<p class=\"pt-muted\">"+esc(tr("analysis.plan.placeholder","Review the interpreted request to prepare a plan."))+"</p>"}];
      const executionBlocked=blocked||!!state.pending_command||!!state.pending_session_command||!state.task_confirmed||state.plan_confirmed===false||!!Object.keys(planOverrides).length||draft.changed||draft.warningReviewRequired||state.plan?.readiness?.state!=='ready'||activeStates.has(state.run?.state);
      // Starting is done once a run of this plan exists; following it comes after the start.
      const started=!!runPlan(state);
      const executeRows=[
        {key:'start',title:tr('analysis.process.execute.start',"Start the analysis"),step:{level:'required',done:planBlocked?null:started&&!stale,note:started?stale?staleNote:tr('analysis.process.note.run',"Run status: {state}",{state:label(states,state.run.state)}):''},
          body:(state.run?'':"<p>"+esc(tr("analysis.run.start_note","Start when the plan is ready. Analysis runs only after you press the button."))+"</p>")+(executionBlocked&&!activeStates.has(state.run?.state)?('<p class="pt-muted">'+esc(tr('analysis.run.prepare_note',"Complete the required steps and prepare any missing models."))+' <a href="#preparation">'+esc(tr('analysis.run.prepare_link',"Analysis preparation"))+'</a></p>'):'')+button('start-run',tr("analysis.run.start","Start analysis with this plan"),photoActionBlock(state,draft,'start-run','',planOverrides),' class="button primary"')},
        state.run?{key:'progress',title:tr('analysis.process.execute.progress',"Progress and results"),step:{level:'optional',done:null},body:badge(label(states,state.run.state),state.run.state==='succeeded'?'success':'current')+(basicRole(role)?details('compose-run-info',tr("analysis.run.details","Run details"),facts([[tr("analysis.run.id","Run ID"),state.run.run_id]])):facts([[tr("analysis.run.id","Run ID"),state.run.run_id]]))+'<div class="pt-button-row">'+link('activity',tr("analysis.run.view_activity","View progress"))+link('results',tr("analysis.run.view_results","View results"))+'</div>'}:null,
      ];
      const blocksFor=(id,rows)=>stageBlocks(id,rows,id===current);
      const bodies={input:blocksFor('input',inputRows),request:blocksFor('request',renderRequestBody(blocked,isVideo,role)),confirm:blocksFor('confirm',confirmRows),plan:blocksFor('plan',planRows),execute:blocksFor('execute',executeRows)};
      for(const [id,title,description]of steps){
        const complete=steps.findIndex(s=>s[0]===id)<steps.findIndex(s=>s[0]===current)||completedRunBound(),open=(!completedRunBound()&&(id===selected||id===current))||composeSelection===id||openDetails.has('compose-'+id);
        if(!reachable(id)&&id!==current){html+='<section class="pt-stage-placeholder"><h2>'+esc(title)+'</h2><p>'+esc(tr('analysis.step.locked',"Complete {step} to open this step.",{step:steps[Math.max(0,steps.findIndex(s=>s[0]===id)-1)][1]}))+'</p></section>';continue;}
        html+='<details id="photo-'+id+'" data-photo-section="'+({confirm:'interpretation',execute:'run'}[id]||id)+'" tabindex="-1" class="pt-stage pt-section'+(id===current?' pt-current':'')+'" data-photo-disclosure="compose-'+id+'"'+(open?' open':'')+'><summary><span class="pt-stage-heading"><span class="pt-step-number">'+(steps.findIndex(s=>s[0]===id)+1)+'</span><span>'+esc(title)+'<small>'+esc(summaryFor(id))+'</small></span></span>'+badge(complete?tr("analysis.step.reviewed","Reviewed"):id===current?tr("analysis.step.required","Required"):tr("analysis.step.selected","Selected"),complete?'success':id===current?'current required':'')+'</summary>'+bodies[id]+'</details>';
      }
      return html;
    }
    function renderPending(blocked) {
      const command=state.pending_command;if(!command?.uncertain)return '';
      return ('<aside class="pt-session-receipt"><h3>'+esc(tr("analysis.pending.heading","Checking request result"))+'</h3><p>'+esc(tr("analysis.pending.note","A request has no response yet. Checking its result first; no new request is sent automatically."))+'</p>')+facts([[tr("analysis.confirmation.command_id","Command ID"),command.command_id],[tr("analysis.pending.kind","Request type"),command.kind]])+(command.kind==='improvement'?button('recover-improvement',tr("analysis.pending.check","Check request result"),state.connection!=='ready'||state.busy||!command.can_recover)+(command.legacy_unbound?('<p class="pt-unknown">'+esc(tr("analysis.pending.old","This older request lacks server verification details. Check its existing result first."))+'</p>'):button('resend',tr("analysis.pending.resend","Manually resend the same request"),blocked||!command.can_resend)):command.legacy_unbound?button('replace-cancel',tr("analysis.pending.replace_cancel","Check the server, then request a stop again"),blocked||!command.can_replace):button('resend',tr("analysis.pending.recover","Check result with the same command ID"),blocked||!command.can_resend))+'</aside>';
    }
    function renderActivity(role,blocked) {
      const run=state.run;
      let html=renderPending(blocked);
      if(run){html+=focusedSection('run',tr("analysis.run.current","Current run"),badge(label(states,run.state),run.state==='running'?'current':run.state==='succeeded'?'success':'attention')+facts([[tr("analysis.run.id","Run ID"),run.run_id],[tr("analysis.run.updated","Last updated"),run.updated_at]])+renderError(run.error,role)+(run.state==='cancelling'?("<p>"+esc(tr("analysis.run.stopping","Stopping the analysis. Wait for the final status."))+"</p>"):'')+(run.state==='interrupted'?("<p>"+esc(tr("analysis.run.interrupted","The run was interrupted on the server. It will not restart automatically."))+"</p>"):'')+(run.error?.code==='config_changed'?("<p>"+esc(tr("analysis.run.config_changed","Models or settings changed. Review the request and plan again."))+"</p>")+button('new-plan-review',tr("analysis.run.new_plan","Create a new plan")):'')+renderRunProgress(state)+button('cancel-run',tr("analysis.run.stop","Stop analysis"),blocked||!activeStates.has(run.state)||run.state==='cancelling')+'<div class="pt-button-row">'+link('results',tr("analysis.run.results_evidence","View results and evidence"))+link('compose',tr("analysis.run.review_request","Review request and plan"))+'</div>',true);
        html+=focusedSection('active-blocks',tr("analysis.run.nodes","Block progress"),renderPlan(state.plan,state.readiness,run,state));
        html+=focusedSection('execution-log',tr("analysis.run.events","Run log"),'<ol class="pt-events">'+arr(state.events).slice(-120).map(e=>'<li><time>'+esc(e.at)+'</time> '+esc(e.node_id?e.node_id+': ':'')+esc(label(states,e.state))+(e.info?' '+esc(copy(e.info)):'')+'</li>').join('')+'</ol>'+ (arr(state.events).length>120?("<p class=\"pt-muted\">"+esc(tr("analysis.run.recent_events","Showing the latest 120 events."))+"</p>"):''));
      }else html+=focusedSection('run',tr("analysis.run.not_started","No analysis has started yet"),("<p>"+esc(tr("analysis.run.not_started_note","Review the request and plan, then start analysis. An active capture does not start analysis."))+"</p>")+link('compose',tr("analysis.run.prepare","Prepare analysis")));
      html+=focusedSection('sessions',tr("analysis.run.sessions","Live input and capture"),renderSessions(state,draft,blocked,role)||("<p>"+esc(tr("analysis.run.no_capture","The connected server does not support live capture."))+"</p>"));
      if(root.EfantasTaskExtensions?.render)html+=root.EfantasTaskExtensions.render(state,'activity');
      if(state.quick_answer||state.pending_command?.kind==='quick_answer')html+=details('activity-quick-answer',tr("analysis.run.external_status","External LLM request status"),renderQuickAnswer(state,draft,blocked,role));
      return html;
    }
    // A finished current-scene run can take a new scene with the same approved plan (the same start-run action and guards).
    function renderRerun() {
      const run=state.run;
      if(!run||activeStates.has(run.state)||runMode(state)?.kind!=='frame')return '';
      return '<div class="pt-rerun">'+button('start-run',tr('analysis.rerun.button',"Analyze the current scene again"),photoActionBlock(state,draft,'start-run','',planOverrides))
        +'<p class="pt-muted">'+esc(tr('analysis.rerun.note',"Takes a new scene at the moment you press it and analyzes it once with the same plan. To keep watching, ask for a count over time, such as “How many people pass by while you watch?” (up to 600 seconds, one answer at the end; reading text always uses one scene)."))+'</p></div>';
    }
    function renderResults(role,blocked) {
      const run=state.run;
      if(run?.run_id&&historyRunId!==run.run_id)openDetails.delete('run-history');
      historyRunId=run?.run_id||null;
      let html='';
      if(run){
        const info=facts([[tr("analysis.run.id","Run ID"),run.run_id],[tr("analysis.run.created","Run started"),run.created_at]])+renderReadiness(null,run.quality,videoRun(state)?'video':'image',run,state);
        html+=focusedSection('result',tr("analysis.view.results","Analysis results"),renderAnswer(state,role)+renderRerun()+renderError(run.error,role)
          +(activeStates.has(run.state)?("<p class=\"pt-unknown\">"+esc(tr("analysis.results.running","Analysis is still running. These are partial results; do not treat them as complete."))+"</p>")+link('activity',tr("analysis.results.view_progress","View progress and stop controls")):'')
          +details('result-info',tr("analysis.results.info","Run details and accuracy"),info)
          +renderResult(state,videoPage,{role,headline:false,primaryEvidence:false,confirmationPage,confirmationConsent})
          +details('result-request',tr("analysis.results.request","Analyzed request and plan"),renderTask(state.task,state.interpretation,role,state.task_sha256)+renderPlan(state.plan,state.readiness,run,state)),true);
      }else html+=focusedSection('result',tr("analysis.results.choose","Choose a result"),("<p>"+esc(tr("analysis.results.choose_note","Choose a previous run or start a new analysis."))+"</p>")+link('compose',tr("analysis.results.new","Start a new analysis")));
      html+='<details id="photo-history" data-photo-section="history" data-photo-disclosure="run-history" class="pt-section pt-history-panel"'+(!run?' open':'')+'><summary>'+esc(tr("analysis.history.heading","Saved runs ({count})",{count:arr(state.runs).length}))+'</summary><p>'+esc(tr("analysis.results.history_note","Selecting a run opens its saved results without starting a new analysis."))+'</p>'+renderHistory(state)+'</details>';
      if(run&&!videoRun(state)&&!arr(state.plan?.nodes).some(n=>n.block==='identity.face'))html+=details('result-improvements',tr("analysis.results.improve","Review uncertain results"),renderImprovements(state,improvementDraft,role));
      if(state.capabilities?.quick_answer)html+=details('result-quick-answer',tr("analysis.results.questions","External LLM answers and history"),renderQuickAnswer(state,draft,blocked,role));
      return html;
    }
    function render(role,view='compose') {
      if(view==='all')return renderAll(role);
      if(!Object.hasOwn(viewTitles,view))view='compose';
      const previousView=currentView;
      saveView();currentView=view;
      // Returning from results after inspecting a plan must reveal the answer,
      // not restore a now-obsolete scroll offset far down the preparation flow.
      // Only the view transition moves focus; polls preserve the user's reading.
      if(view==='compose'&&previousView!==view&&completedRunBound()&&state.run?.result&&!focus?.reveal)focus={id:'photo-answer',reveal:true,defer:true,runId:state.run.run_id};
      const blocked=!canWrite(),subtitle={compose:tr("analysis.subtitle.compose","Choose an input, describe the task, review the interpretation and plan, then start."),activity:tr("analysis.subtitle.activity","View current runs and capture sessions, or stop them."),results:tr("analysis.subtitle.results","Review results, evidence, and appearance intervals."),models:tr("analysis.subtitle.models","Find models, check their terms, and prepare them."),identity:tr("analysis.subtitle.identity","Compare with registered people. Settings and consent are managed separately."),references:tr("analysis.subtitle.references","Prepare reference images and web candidates. Collection is off by default.")};
      let html='<div id="photo-tasks-view" class="photo-tasks pt-focused-view" data-analysis-view="'+view+'" data-analysis-role="'+esc(role)+'"><header class="page-heading"><h1 data-help-label>'+esc(viewTitle(view))+'</h1><p>'+subtitle[view]+'</p></header>'+renderStatus(role,view);
      if(view==='models')html+='<p class="pt-muted" data-analysis-model-scope>'+esc(tr('analysis.models.scope',"Manage models for new analyses."))+' <a href="#models">'+esc(tr('analysis.models.device_link',"View device search models"))+'</a></p>';
      if(view!=='compose')html+=renderPreparationReturn(routeFor[view]);
      if(view==='compose')html+=renderCompose(role,blocked);
      else if(view==='activity')html+=renderActivity(role,blocked);
      else if(view==='results')html+=renderResults(role,blocked);
      else if(root.EfantasTaskExtensions?.render)html+=root.EfantasTaskExtensions.render(state,view);
      else html+=focusedSection('extensions',tr("analysis.status.check_connection","Check connection"),("<p>"+esc(tr("analysis.status.missing_extension","Model and reference tools could not load. Reopen the app."))+"</p>"));
      return html+'</div>';
    }
    function afterRender() {
      const container=root.document?.getElementById('photo-tasks-view');if(!container||disposed)return;start();
      root.EfantasAppCapture?.afterRender?.(root.EfantasPlatform,state);
      root.EfantasTaskExtensions?.install?.(root.EfantasPlatform,publicApi);root.EfantasTaskExtensions?.afterRender?.();
      bindFaceBlurState();updateFaceBlurSettingsButtons();
      if(!bound.has(container)){bound.add(container);container.addEventListener('keydown',event=>{const target=event.target.closest?.('svg [data-photo-action][role=button]');if(target&&container.contains(target)&&['Enter',' '].includes(event.key)){event.preventDefault();action(target.dataset.photoAction,target.dataset.value);}});container.addEventListener('click',event=>{const summary=event.target.closest?.('.pt-stage > summary');if(summary&&container.contains(summary)){const node=summary.parentElement;Promise.resolve().then(()=>{if(node.open)openDetails.add(node.dataset.photoDisclosure);else openDetails.delete(node.dataset.photoDisclosure);});}const target=event.target.closest?.('[data-photo-action]');if(target&&container.contains(target)&&!target.disabled)action(target.dataset.photoAction,target.dataset.value);});container.addEventListener('compositionend',event=>{const key=event.target.dataset?.photoField;if(key&&composingEmit){composingEmit=false;setDraft(key,event.target.value);emit();}});container.addEventListener('input',event=>{const key=event.target.dataset?.photoField;if(key){const wasChanged=draft.changed,wasEmpty=['requestText','serverPath','clarificationReply','plateText'].includes(key)?!String(draft[key]).trim():null,wasValid=key==='objectNoun'?objectNounValid(draft.objectNoun,state.capabilities):key==='videoTarget'?videoTargetValid(draft.videoTarget,state.capabilities):null;setDraft(key,event.target.value);if(['quickText','captureTime','sessionFps','sessionBuffer','sessionClip','sessionDuration','regionX','regionY','regionW','regionH'].includes(key)||wasEmpty!==null&&wasEmpty!==!String(draft[key]).trim()||draft.changed&&!wasChanged||key==='objectNoun'&&wasValid!==objectNounValid(draft.objectNoun,state.capabilities)||key==='videoTarget'&&wasValid!==videoTargetValid(draft.videoTarget,state.capabilities)){if(event.isComposing)composingEmit=true;else emit();}}if(['score_min','duration_s'].includes(event.target.dataset?.planEditField)&&event.target.dataset.planScope===planScope(state)&&planEditSupport(state.capabilities)[event.target.dataset.planEditField]&&!planEditorUnavailable(state)&&canWrite()&&!state.pending_command&&!activeStates.has(state.run?.state)){const name=event.target.dataset.planEditField;if(name==='score_min')scoreEdited=true;planOverrides={...planOverrides,[name]:event.target.value===''?null:Number(event.target.value)};emit();}});container.addEventListener('change',event=>{if(event.target.id==='photo-confirmation-consent'&&confirmationBound(state)&&state.can_write&&!state.busy){confirmationConsent=event.target.checked;emit();}if(event.target.id==='photo-capture-consent'&&canWrite()){draft.captureConsent=event.target.checked;emit();}if(event.target.id==='photo-quick-consent'&&canWrite()&&quickQuoteBound(state,draft)){draft.quickConsent=event.target.checked;emit();}if(event.target.id==='photo-confirm-task'){draft.confirmed=event.target.checked;emit();}if(event.target.id==='photo-improvement-consent'&&event.target.dataset.improvementScope===improvementScope(state)&&improvementDraft.option==='vlm_verify'&&canWrite()&&!state.pending_command&&!['quote_changed','quote_required'].includes(state.improvement_error?.code)&&validQuote(arr(state.improvement_options?.options).find(option=>option.option_id==='vlm_verify')?.quote_id)){improvementDraft.externalConsent=event.target.checked;emit();}});}
      container.querySelectorAll('details[data-photo-disclosure]').forEach(node=>{if(openDetails.has(node.dataset.photoDisclosure))node.open=true;});
      if(focus){
        const pending=focus;focus=null;
        const restore=()=>{
          if(disposed||pending.defer&&(currentView!=='compose'||state.run?.run_id!==pending.runId||!completedRunBound()))return;
          const node=root.document.getElementById(pending.id),current=root.document.getElementById('photo-tasks-view');
          if(node&&current?.contains(node)){node.focus({preventScroll:true});if(pending.reveal)root.EfantasPaneNavigation?.reveal(node,{block:'start'});if(Number.isInteger(pending.start)&&typeof node.setSelectionRange==='function')node.setSelectionRange(pending.start,pending.end);if(Number.isFinite(pending.scroll))node.scrollTop=pending.scroll;}
        };
        // The host restores per-route scroll after afterRender. A completed
        // answer's explicit return target must follow that one restoration.
        if(pending.defer&&root.requestAnimationFrame)root.requestAnimationFrame(restore);else restore();
      }
    }
    const publicApi={render,afterRender,watch,preparationSnapshot,renderPreparationReturn,afterPreparationRender,currentStage:stepState,revealSection(name){const id={input:'input',request:'request',interpretation:'confirm',plan:'plan',run:'execute'}[name];if(!id)return false;action('compose-step',id);return true;},action,setDraft,prepareRequest,prepareInput,accept,chooseReference(){if(canWrite()&&!state.pending_command&&!activeStates.has(state.run?.state)){invoke('chooseReference');return true;}return false;},setTaskOptions(value){if(canWrite()&&!state.pending_command&&!activeStates.has(state.run?.state)&&value&&typeof value==='object'&&!Array.isArray(value)){draft.confirmed=false;draft.changed=!!state.task;draft.clarificationReply='';draft.clarificationOption='';draft.clarificationStale=!!state.clarification;invoke('setTaskOptions',JSON.stringify(value));return true;}return false;},extensionSnapshot:()=>({state:{can_write:state.can_write,busy:state.busy,input:state.input,reference_input:state.reference_input,task_options:state.task_options}}),snapshot:()=>JSON.parse(JSON.stringify({state,draft,improvementDraft,planOverrides})),assistantSnapshot:()=>({state,current_stage:stepState(),draft:{changed:draft.changed,warningReviewRequired:draft.warningReviewRequired},watching}),destroy(){disposed=true;if(interpretationClock!==null)root.clearInterval?.(interpretationClock);interpretationClock=null;root.document?.removeEventListener?.('app-locale-changed',emit);try{faceBlurBridge?.stateChanged?.disconnect?.(faceBlurStateChanged);if(watching)bridge?.watch?.(false);bridge?.stateChanged?.disconnect?.(accept);}catch(_){}draft=newDraft();improvementDraft=newImprovementDraft();planOverrides={};preparationContext=null;state=initial();}};
    return publicApi;
  }
  const api={runMode,validatedUnexpressedHints,renderUnexpressedHints,renderFaceBlur,renderFaceBlurNote,preparationTargets,photoActionBlock,blockedAttributes,create,needsConfirmation,confirmationBound,confirmationTargets,renderConfirmation,renderAnswer,renderHistory,primaryEvidence,sameIdentityCount,isVideoInput,timelineFor,timelineEvidenceBound,validProgress,renderProcessed,renderTimeline,renderEvidencePaging,numberedDetections,renderCapture,captureConsentBinding,sessionStartBody,preparedSessionInput,renderSessions,quickQuoteBound,renderQuickAnswer,renderTask,renderPlan,videoInputSupport,videoTargetValid,videoTrackGroups,videoScope,renderVideoTracks,renderInput,renderVideoForm,renderRunProgress,renderPlanEditor,planScope,planEditSupport,renderReadiness,renderResult,renderError,renderInterpretation,renderInterpretationWarnings,renderScopeNotice,renderCurrentFrameInfo,clarificationTitle,readingSupported,renderReadObjects,videoRun,renderQualityMetrics,clarificationChoices,clarificationBinding,renderCollectedExclusion,renderAttributeForm,attributeVocabulary,attributeFormValid,openVocabulary,objectNounValid,interpretationProfiles,renderGeneratedLanguageNotice,resultGroups,refKey,equalRef,safeImage,improvementScope,improvementTargets,targetPreview,renderImprovements,renderImprovementRecord,states};
  root.EfantasPhotoTasks=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof window!=='undefined'?window:globalThis);
