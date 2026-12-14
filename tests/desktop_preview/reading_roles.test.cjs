'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const fixture=require('./fixtures/ko/app_feedback.test.json');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function renderer(language){
  const root=vm.createContext({console,Date,Intl});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','display-copy.js','photo-tasks.js']){
    root.module={exports:{}};
    vm.runInContext(fs.readFileSync(path.join(base,file),'utf8'),root,{filename:file});
  }
  root.EfantasLocale.setLanguage(language);
  return root.EfantasPhotoTasks;
}
function vehicleFixture(kind='image',count=1){
  const input_id='input1',run_id='run1',items=[],evidence=[],images={};
  for(let index=0;index<count;index++){
    const frame_index=kind==='image'?0:index,object_ref={input_id,frame_index,object_id:'car'+index};
    const child_ref={input_id,frame_index,object_id:'plate'+index};
    const track_ref={input_id,session_id:run_id,track_id:'track'+index};
    const frame_ref={input_id,frame_index,pts_s:index,width:640,height:480};
    items.push(
      {kind:'detection',label:'car',role_id:'car',object_ref,frame_ref,bbox:[1,2,300,400],...(kind==='video'?{track_ref}:{})},
      {kind:'detection',label:'license plate',role_id:'plate',object_ref:child_ref,parent_ref:object_ref,frame_ref,bbox:[20,30,100,60]},
      {kind:'text',object_ref:child_ref,status:'read',text:'PLATE_'+index+'_7',score:.9},
      {kind:'predicate',object_ref,value:'true',condition_results:[{condition_id:'plate_text',value:'true'}]}
    );
    const crop={evidence_id:'crop'+index,run_id,input_id,frame_index,kind:'crop',object_ref:child_ref,parent_ref:object_ref,
      pts_s:index,bbox:[20,30,100,60],frame_size:{width:640,height:480},...(kind==='video'?{track_ref}:{})};
    evidence.push(crop);images[crop.evidence_id]='data:image/jpeg;base64,YWJj';
  }
  return {input:{input_id,kind},connection:'ready',busy:false,
    task:{action:'find',roles:[{role_id:'car',concept:'vehicle'},{role_id:'plate',concept:fixture.reading.plate,parent_role_id:'car'}],
      conditions:[{condition_id:'plate_text',role_id:'plate',kind:'text',operator:'contains',value:'7'}],
      output:{kind:'answer',role_id:'car',evidence:['boxes','crop','text']}},
    plan:{nodes:[{block:kind==='video'?'source.video':'source.image'},
      {block:'detect.within',params:{role_id:'plate',parent_role_id:'car'}},{block:'ocr.text'},{block:'output.matches'}]},
    run:{run_id,input_ids:[input_id],state:'succeeded',result:{complete:true,summary:'Fixture result',evidence_ids:evidence.map(e=>e.evidence_id),data:{items}}},
    evidence,images};
}
function objectCards(html){
  return [...html.matchAll(/<article class="pt-card" data-photo-result-object="[^"]*">[\s\S]*?<\/article>/g)].map(match=>match[0]);
}
test('reading output follows the producer role binding, not OCR presence, evidence names or display language',()=>{
  for(const language of ['ko','en']){
    const ui=renderer(language);
    for(const [block,concept] of [['detect.text',fixture.reading.text],['detect.within',fixture.reading.plate],['detect.text','text'],['detect.within','license plate']]){
      for(const role_id of ['custom_output','text','plate']){
        const state=vehicleFixture();state.task.output.role_id=role_id;
        state.task.roles=[{role_id:'car',concept:'vehicle'},{role_id,concept,parent_role_id:'car'}];
        state.task.conditions=[];
        state.run.result.data.items=state.run.result.data.items.filter(item=>item.kind!=='predicate');
        state.run.result.data.items[1].role_id=role_id;
        state.plan.nodes=[{block:'source.image'},{block,params:{role_id,parent_role_id:'car'}},{block:'ocr.text'}];
        const before=JSON.stringify(state),html=ui.renderResult(state);
        assert.match(html,/class="pt-reading-results"/);assert.match(html,/data-reading-object=/);
        assert.match(html,/PLATE_0_7/);assert.equal(JSON.stringify(state),before);
      }
    }
    for(const output of [{}, {role_id:''}, {role_id:' '}, {role_id:null}, {role_id:7}, {role_id:'plate',evidence:['text']}]){
      for(const node of [{block:'detect.text'},{block:'detect.within',params:{}},{block:'ocr.text',params:{role_id:output.role_id}}]){
        const state=vehicleFixture();state.task.output=output;state.plan.nodes=[node];
        assert.doesNotMatch(ui.renderResult(state),/class="pt-reading-results"/);
      }
    }
  }
});
test('a photo vehicle search keeps plate text and its bound crop within the vehicle card',()=>{
  for(const language of ['ko','en']){
    const state=vehicleFixture(),ui=renderer(language),before=JSON.stringify(state),html=ui.renderResult(state);
    assert.doesNotMatch(html,/pt-reading-results|data-reading-object=/);
    const cards=objectCards(html);assert.equal(cards.length,1);
    assert.match(cards[0],/class="pt-child"/);assert.match(cards[0],/plate0/);assert.match(cards[0],/PLATE_0_7/);
    assert.match(cards[0],/<img src="data:image\/jpeg;base64,YWJj"/);
    assert.equal(JSON.stringify(state),before);
  }
});
test('a 200-vehicle video stays paginated and does not create 200 extra reading cards',()=>{
  for(const language of ['ko','en']){
    const state=vehicleFixture('video',200),ui=renderer(language),before=JSON.stringify(state);
    for(const [page,first,count] of [[0,0,24],[1,24,24],[8,192,8]]){
      const html=ui.renderResult(state,page,{role:'general'}),cards=objectCards(html);
      assert.equal(cards.length,count);assert.doesNotMatch(html,/pt-reading-results|data-reading-object=/);
      assert.equal((html.match(/data-video-track=/g)||[]).length,count);
      for(let index=0;index<count;index++){
        assert.match(cards[index],new RegExp('PLATE_'+(first+index)+'_7'));
        assert.match(cards[index],/class="pt-child"/);assert.match(cards[index],/<img src="data:image\/jpeg;base64,YWJj"/);
      }
    }
    assert.equal(JSON.stringify(state),before);
  }
});
