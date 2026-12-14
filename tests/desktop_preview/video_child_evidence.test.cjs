'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');

const image='data:image/jpeg;base64,YWJj';
function fixture(){
  const input_id='in_video_child',run_id='run_video_child';
  const frame_ref={input_id,frame_index:12,pts_s:1.2,width:320,height:180};
  const object_ref={input_id,frame_index:12,object_id:'car_t1'};
  const track_ref={input_id,session_id:run_id,track_id:'t1'};
  const parent={kind:'detection',object_ref,frame_ref,track_ref,role_id:'car',label:'car',bbox:[10,10,200,150],score:0.9,score_kind:'probability'};
  const child={kind:'detection',object_ref:{input_id,frame_index:12,object_id:'plate_t1'},parent_ref:structuredClone(object_ref),frame_ref:structuredClone(frame_ref),role_id:'plate',label:'license_plate',bbox:[70,110,130,135],score:0.8,score_kind:'probability'};
  const overlay={evidence_id:run_id+'.e1',run_id,input_id,kind:'overlay',frame_index:12,pts_s:1.2,frame_size:{width:320,height:180},object_ref:structuredClone(object_ref),track_ref:structuredClone(track_ref),bbox:structuredClone(parent.bbox)};
  const crop={evidence_id:run_id+'.e2',run_id,input_id,kind:'crop',frame_index:12,pts_s:1.2,frame_size:{width:320,height:180},object_ref:structuredClone(child.object_ref),parent_ref:structuredClone(child.parent_ref),track_ref:structuredClone(track_ref),bbox:structuredClone(child.bbox)};
  return {connection:'ready',can_write:false,busy:false,input:{input_id,kind:'video'},plan:{nodes:[{block:'source.video'}]},
    run:{run_id,state:'succeeded',input_ids:[input_id],result:{complete:true,summary:'No matching plate',evidence_ids:[overlay.evidence_id,crop.evidence_id],data:{items:[parent,child]}}},
    evidence:[overlay,crop],images:{[overlay.evidence_id]:image,[crop.evidence_id]:image}};
}
function crop(state){return state.evidence.find(e=>e.kind==='crop');}
function rejectChild(state){
  const item=state.evidence.find(e=>e.evidence_id.endsWith('.e2'));
  assert.equal(ui.safeImage(state,item),'');
  assert.equal(ui.videoTrackGroups(state).some(group=>group.evidence.includes(item)),false);
  assert.doesNotMatch(ui.renderVideoTracks(state),/data-video-child-evidence=/);
}

test('an exact direct parent binds an untracked plate crop to its vehicle track',()=>{
  const state=fixture(),groups=ui.videoTrackGroups(state),item=crop(state);
  assert.equal(groups.length,1);
  assert.deepEqual(groups[0].evidence.map(e=>e.evidence_id),state.evidence.map(e=>e.evidence_id));
  assert.equal(ui.safeImage(state,item),image);
  assert.match(ui.renderVideoTracks(state),/data-video-child-evidence="run_video_child.e2"/);
  assert.equal((ui.renderVideoTracks(state).match(/<img /g)||[]).length,2);
  assert.equal(ui.primaryEvidence(state).kind,'overlay');
});

test('a plate crop can use a different observation from its vehicle representative',()=>{
  const state=fixture(),child=state.run.result.data.items[1],item=crop(state);
  child.object_ref.frame_index=child.frame_ref.frame_index=item.frame_index=29;
  child.frame_ref.pts_s=item.pts_s=2.9;
  item.object_ref=structuredClone(child.object_ref);
  assert.notDeepEqual(state.run.result.data.items[0].frame_ref,child.frame_ref);
  assert.equal(ui.safeImage(state,item),image);
  assert.match(ui.renderVideoTracks(state),/data-video-child-evidence="run_video_child.e2"/);
});

test('crop-first server ordering cannot replace the vehicle representative or primary answer image',()=>{
  const state=fixture();state.evidence.reverse();
  const group=ui.videoTrackGroups(state)[0];
  assert.equal(group.evidence[0].kind,'overlay');
  assert.equal(ui.primaryEvidence(state).kind,'overlay');
  const html=ui.renderVideoTracks(state);
  assert.ok(html.indexOf('run_video_child.e1')<html.indexOf('data-video-child-evidence="run_video_child.e2"'));
});

test('a verified crop is available on its own page without being promoted to a parent representative',()=>{
  const state=fixture();state.evidence=[crop(state)];
  assert.equal(ui.safeImage(state,state.evidence[0]),image);
  assert.equal(ui.primaryEvidence(state),null);
  assert.match(ui.renderVideoTracks(state),/data-video-child-evidence="run_video_child.e2"/);
});

test('verified child crops remain explicit read-only image and blurred-export actions',()=>{
  const state=fixture(),item=crop(state),calls=[];
  state.images={};
  const controller=ui.create({loadEvidence:id=>calls.push(['loadEvidence',id]),exportEvidence:id=>calls.push(['exportEvidence',id])});
  controller.accept(state);
  assert.deepEqual(calls,[]);
  assert.match(ui.renderVideoTracks(state),/data-photo-action="load-evidence"[^>]*data-value="run_video_child.e2"/);
  controller.action('load-evidence',item.evidence_id);
  controller.action('export-evidence',item.evidence_id);
  assert.deepEqual(calls,[['loadEvidence',item.evidence_id],['exportEvidence',item.evidence_id]]);
  const changed=structuredClone(state);crop(changed).parent_ref.object_id='foreign_car';controller.accept(changed);
  controller.action('load-evidence',item.evidence_id);controller.action('export-evidence',item.evidence_id);
  assert.equal(calls.length,2);
});

test('child metadata cannot cross a run, input, parent, track, frame, timestamp, frame size or bbox',()=>{
  const changes=[
    e=>{e.run_id='other';},e=>{e.input_id='other';},e=>{e.parent_ref.object_id='other';},
    e=>{e.parent_ref.frame_index++;},e=>{e.object_ref.object_id='other';},e=>{e.object_ref.frame_index++;},
    e=>{e.track_ref.input_id='other';},e=>{e.track_ref.session_id='other';},e=>{e.track_ref.track_id='other';},
    e=>{e.frame_index++;},e=>{e.pts_s++;},e=>{e.frame_size.width++;},e=>{e.frame_size.extra=true;},
    e=>{e.bbox[0]++;},e=>{e.kind='overlay';},e=>{delete e.parent_ref;}
  ];
  for(const change of changes){const state=fixture();change(crop(state));rejectChild(state);}
});

test('only one exact untracked child and one direct root parent can prove a child crop',()=>{
  const changes=[
    state=>{state.run.result.data.items.push(structuredClone(state.run.result.data.items[0]));},
    state=>{state.run.result.data.items.push(structuredClone(state.run.result.data.items[1]));},
    state=>{state.evidence.push(structuredClone(crop(state)));},
    state=>{state.run.result.data.items=state.run.result.data.items.slice(1);},
    state=>{state.run.result.data.items.pop();},
    state=>{state.run.result.data.items[1].track_ref=structuredClone(state.run.result.data.items[0].track_ref);},
    state=>{state.run.result.data.items[1].track_ref=null;},
    state=>{state.run.result.data.items[0].parent_ref={input_id:'in_video_child',frame_index:12,object_id:'grandparent'};},
    state=>{state.run.result.data.items[1].parent_ref.object_id='unrelated';},
    state=>{state.run.result.data.items[0].track_ref.track_id='other';},
    state=>{state.run.result.data.items[1].frame_ref.pts_s++;},
    state=>{state.run.result.data.items[1].frame_ref.width++;},
    state=>{state.run.result.data.items[1].frame_ref.captured_at='unexpected';},
    state=>{crop(state).bbox=state.run.result.data.items[1].bbox=[0,0,321,20];},
    state=>{state.run.result.evidence_ids=state.run.result.evidence_ids.slice(0,1);}
  ];
  for(const change of changes){const state=fixture();change(state);rejectChild(state);}
});

test('the declared direct-parent relation does not invent a full-box-containment requirement',()=>{
  const state=fixture();
  // detect.within can retain a child whose center is inside while an edge
  // extends outside its parent. The exact relationship and frame still bind.
  state.run.result.data.items[1].bbox=crop(state).bbox=[0,110,130,155];
  assert.equal(ui.safeImage(state,crop(state)),image);
});

test('frame key order does not change an otherwise exact direct-parent join',()=>{
  const state=fixture(),frame=state.run.result.data.items[1].frame_ref;
  state.run.result.data.items[1].frame_ref={height:frame.height,width:frame.width,pts_s:frame.pts_s,frame_index:frame.frame_index,input_id:frame.input_id};
  assert.equal(ui.safeImage(state,crop(state)),image);
});


test('different representative frames do not relax object, track or observation checks',()=>{
  const changes=[
    (p,c,e)=>{e.parent_ref.frame_index=29;},(p,c,e)=>{c.parent_ref.object_id='car_other';},
    (p,c,e)=>{e.track_ref.track_id='other';},(p,c,e)=>{c.frame_ref.pts_s=1.2;},
    (p,c,e)=>{c.frame_ref.width='320';},(p,c,e)=>{c.frame_ref.extra=true;},
    (p,c,e)=>{p.frame_ref.pts_s=-1;},(p,c,e)=>{p.frame_ref.frame_index=true;},
    (p,c,e)=>{c.frame_ref=null;},(p,c,e)=>{e.bbox=[0,0,9999,9999];},
    (p,c,e)=>{c.bbox=[0,0,9999,9999];}
  ];
  for(const change of changes){
    const state=fixture(),[parent,child]=state.run.result.data.items,item=crop(state);
    child.object_ref.frame_index=child.frame_ref.frame_index=item.frame_index=29;
    child.frame_ref.pts_s=item.pts_s=2.9;item.object_ref=structuredClone(child.object_ref);
    change(parent,child,item);rejectChild(state);
  }
});


test('a child copying its parent track cannot masquerade as a root when its parent is missing',()=>{
  const state=fixture(),[parent,child]=state.run.result.data.items,item=crop(state);
  child.track_ref=structuredClone(parent.track_ref);
  state.run.result.data.items=[child];state.evidence=[item];delete item.parent_ref;
  rejectChild(state);assert.equal(ui.videoTrackGroups(state).length,0);
});


test('a newline suffix cannot turn malformed child or track identifiers into valid bindings',()=>{
  for(const part of ['object','track']){
    const state=fixture(),[parent,child]=state.run.result.data.items,item=crop(state);
    if(part==='object'){child.object_ref.object_id+='\n';item.object_ref.object_id+='\n';}
    else {parent.track_ref.track_id+='\n';item.track_ref.track_id+='\n';}
    rejectChild(state);
  }
});
