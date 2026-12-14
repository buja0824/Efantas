'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ko=require('./fixtures/ko/reading_parent.test.json');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const en={heading:'Read text',line:'Text line',score:'Reading score',unlinked:'The text could not be linked to a specific object.',frame:'Session frame number'};
function renderer(language){
  const root=vm.createContext({console,Date,Intl});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','display-copy.js','photo-tasks.js']){
    root.module={exports:{}};
    vm.runInContext(fs.readFileSync(path.join(base,file),'utf8'),root,{filename:file});
  }
  root.EfantasLocale.setLanguage(language);
  return root.EfantasPhotoTasks;
}
function signFixture(kind='image',textRole='text',concept='text'){
  const input_id='input_sign',frame_index=kind==='image'?0:47;
  const ref=object_id=>({input_id,frame_index,object_id});
  const frame_ref={input_id,frame_index,...(kind==='image'?{}:{captured_at:'2026-11-07T00:00:00Z'})};
  const detection=(id,label,role_id,bbox,parent)=>({kind:'detection',object_ref:ref(id),frame_ref,role_id,label,bbox,score:.8,...(parent?{parent_ref:ref(parent)}:{})});
  const predicate=id=>({kind:'predicate',object_ref:ref(id),value:'unknown',reason_code:'parent_ambiguous',
    condition_results:[{condition_id:'contains_exit',value:'unknown',reason_code:'parent_ambiguous'}]});
  const items=[
    detection('sign_1','sign','sign',[100,100,700,400]),
    detection('sign_2','sign','sign',[450,100,900,400]),
    detection('text_1','text',textRole,[130,150,250,200],'sign_1'),
    detection('text_2','text',textRole,[510,240,620,290]),
    {kind:'text',object_ref:ref('text_1'),status:'read',text:'LEFT',score:.95},
    {kind:'text',object_ref:ref('text_2'),status:'read',text:'EXIT',score:.95},
    predicate('sign_1'),predicate('sign_2')
  ];
  return {input:{input_id,kind},
    task:{action:'find',roles:[{role_id:'sign',concept:'sign'},{role_id:textRole,concept,parent_role_id:'sign'}],
      conditions:[{condition_id:'contains_exit',role_id:textRole,kind:'text',operator:'contains',value:'EXIT'}],
      output:{kind:'answer',role_id:'sign',evidence:['boxes','text']}},
    plan:{nodes:[{block:kind==='image'?'source.image':'source.session_frame'},
      {block:'detect.open',params:{role_id:'sign'}},{block:'objects.deduplicate'},
      {block:'detect.text',params:{role_id:textRole,parent_role_id:'sign'}},{block:'ocr.text'},
      {block:'predicate.text',params:{join_by_parent:true}},
      {block:'match.parent',params:{role_id:'sign',child_role_id:textRole,child_kind:'text'}},{block:'output.matches'}]},
    run:{run_id:'run_sign',input_ids:[input_id],state:'succeeded',result:{complete:true,summary:'Fixture result',data:{items}}},evidence:[]};
}
const visible=html=>html.replace(/<details\b[\s\S]*?<\/details>/g,'');
const text=html=>html.replace(/<[^>]+>/g,' ').replace(/\s+/g,' ').trim();
function readingCards(html){
  return [...html.matchAll(/<article class="pt-card" data-reading-object="[^"]*">[\s\S]*?<\/article>/g)].map(match=>match[0]);
}

for(const kind of ['image','camera','screen']){
  test(kind+' parent-output text search keeps the unassigned OCR line and original reading copy visible',()=>{
    for(const language of ['ko','en']){
      const ui=renderer(language),copy=language==='ko'?ko:en;
      for(const role of ['general','developer']){
        for(const [textRole,concept] of [['text','text'],['custom_line',ko.concept]]){
          const state=signFixture(kind,textRole,concept),before=JSON.stringify(state);
          const html=ui.renderResult(state,0,{role}),shown=visible(html),cards=readingCards(shown);
          assert.match(shown,/class="pt-reading-results"/);assert.ok(shown.includes('<h3>'+copy.heading+'</h3>'));
          assert.equal(cards.length,2);assert.doesNotMatch(shown,/class="pt-child"/);
          const linked=cards.find(card=>card.includes('text_1')),unassigned=cards.find(card=>card.includes('text_2'));
          assert.ok(linked.includes('LEFT'));assert.ok(linked.includes('sign_1'));assert.ok(!linked.includes(copy.unlinked));
          assert.ok(unassigned.includes('EXIT'));assert.ok(unassigned.includes(copy.unlinked));
          assert.ok(unassigned.includes('<dt>'+copy.score+'</dt><dd>0.95</dd>'));
          assert.doesNotMatch(unassigned,/sign_1|sign_2/);
          if(kind==='image')assert.equal(text(unassigned),copy.line+' text_2 '+copy.unlinked+' EXIT '+copy.score+' 0.95');
          else{
            assert.ok(unassigned.includes('<dt>'+copy.frame+'</dt><dd>47</dd>'));
            assert.ok(unassigned.includes('2026-11-07T00:00:00Z'));
            assert.doesNotMatch(shown,/data-current-frame-object=|data-video-track=/);
            assert.equal(ui.videoRun(state),false);
          }
          assert.equal(JSON.stringify(state),before);
        }
      }
    }
  });
}

test('text producers require their own nonblank role; plate producers also require the matching output role',()=>{
  for(const language of ['ko','en']){
    const ui=renderer(language);
    for(const outputRole of [undefined,null,7,'',' ','sign','custom_output']){
      for(const producerRole of [undefined,null,7,'',' ','text','custom_output']){
        for(const block of ['detect.text','detect.within','ocr.text']){
          const state=signFixture();state.task.output.role_id=outputRole;
          state.plan.nodes=[{block,params:{role_id:producerRole}}];
          const validProducer=typeof producerRole==='string'&&producerRole.trim().length>0;
          const expected=validProducer&&(block==='detect.text'||block==='detect.within'&&producerRole===outputRole);
          assert.equal(ui.renderResult(state).includes('class="pt-reading-results"'),expected,
            JSON.stringify({language,outputRole,producerRole,block}));
        }
      }
    }
  }
});
