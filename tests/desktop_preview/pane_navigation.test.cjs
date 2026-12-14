
const koFixtures = require('./fixtures/ko/pane_navigation.test.json');
require('./fixtures/locale_harness.cjs').install();
const {test}=require('node:test');
const assert=require('node:assert/strict');
const nav=require('../../deploy/ops_web/static/desktop/pane-navigation.js');
const photo=require('../../deploy/ops_web/static/desktop/photo-tasks.js');

function tree(){
  const doc={defaultView:{getComputedStyle:node=>node.style}};
  function pane(parent,top,height,overflow,contentHeight=height){
    let value=0;
    const node={parentElement:parent,ownerDocument:doc,clientTop:0,clientLeft:0,
      clientWidth:300,clientHeight:height,scrollWidth:300,scrollHeight:contentHeight,
      style:{overflowX:'hidden',overflowY:overflow},writes:[],scrollLeft:0,
      get scrollTop(){return value},set scrollTop(next){value=next;this.writes.push(next)},
      getBoundingClientRect(){const y=top-(parent?.scrollTop||0);return {top:y,bottom:y+height,left:0,right:300,width:300,height}}};
    return node;
  }
  const body=pane(null,0,900,'auto',3000),hidden=pane(body,100,500,'hidden',3000),main=pane(hidden,110,200,'auto',1000);
  doc.body=body;doc.documentElement={};doc.scrollingElement=body;
  const target={ownerDocument:doc,parentElement:main,isConnected:true,
    getBoundingClientRect(){const top=650-main.scrollTop-hidden.scrollTop-body.scrollTop;return {top,bottom:top+30,left:0,right:100,width:100,height:30}},
    scrollIntoView(){throw Error('The global scrolling API must never be used')},
    focus(options){this.focusOptions=options}};
  return {doc,body,hidden,main,target};
}

test('revealing a field scrolls its real panel and never the hidden dock or document',()=>{
  const f=tree();nav.reveal(f.target,{block:'start'});
  assert.ok(f.main.scrollTop>0);
  assert.deepEqual(f.hidden.writes,[]);assert.deepEqual(f.body.writes,[]);
  assert.equal(f.target.getBoundingClientRect().top,f.main.getBoundingClientRect().top);
});

test('an already shifted hidden ancestor is neither reset nor scrolled by the helper',()=>{
  const f=tree();f.hidden.scrollTop=23;f.hidden.writes=[];
  nav.reveal(f.target,{block:'center'});
  assert.equal(f.hidden.scrollTop,23);assert.deepEqual(f.hidden.writes,[]);
});

test('focus preserves layout and explicitly prevents browser-driven ancestor scrolling',()=>{
  const f=tree();assert.equal(nav.focus(f.target,{block:'center'}),true);
  assert.deepEqual(f.target.focusOptions,{preventScroll:true});assert.deepEqual(f.hidden.writes,[]);
  const before=f.main.scrollTop;nav.focus(f.target,{reveal:false});assert.equal(f.main.scrollTop,before);
});

test('clipping panes and unrelated horizontal axes do not become scroll targets',()=>{
  const f=tree();f.hidden.style.overflowY='clip';f.main.scrollWidth=900;f.main.scrollLeft=17;
  nav.reveal(f.target,{block:'end',inline:'center'});
  assert.ok(f.main.scrollTop>0);assert.equal(f.main.scrollLeft,17);assert.deepEqual(f.hidden.writes,[]);
});

test('nested scrollable panes are adjusted without crossing a non-scrollable boundary',()=>{
  const f=tree();f.hidden.style.overflowY='auto';f.hidden.clientHeight=180;
  nav.reveal(f.target,{block:'nearest'});
  assert.ok(f.main.scrollTop>0);assert.ok(f.hidden.scrollTop>0);assert.deepEqual(f.body.writes,[]);
});

test('unmounted or missing elements are harmless and no viewport API is called',()=>{
  assert.equal(nav.reveal(null),false);assert.equal(nav.focus(null),false);
  assert.equal(nav.reveal({isConnected:false,getBoundingClientRect(){throw Error()}}),false);
});

test('nearest alignment does not move a target already spanning the pane',()=>{
  assert.equal(nav.offset(0,500,100,300,'nearest'),0);
  assert.equal(nav.offset(110,130,100,300,'nearest'),0);
  assert.equal(nav.offset(310,330,100,300,'nearest'),30);
});

test('ready plans keep both visible badges while long quality evidence starts collapsed',()=>{
  const readiness={state:'ready',reasons:[]},quality={confirmed:false,basis:'none',scope:'Literal server scope',metrics:{zero:0}};
  const before=JSON.stringify({readiness,quality}),html=photo.renderReadiness(readiness,quality);
  const summary=html.split('<details')[0];
  assert.match(summary,new RegExp(koFixtures.ready_plans_keep_both_visible_badges_while.pattern));assert.match(summary,new RegExp(koFixtures.ready_plans_keep_both_visible_badges_while.pattern_2));
  assert.doesNotMatch(summary,/pt-card|pt-cards/);
  assert.match(html,/<details data-photo-disclosure="plan-quality" data-preserve-open>/);
  assert.match(html,new RegExp(koFixtures.ready_plans_keep_both_visible_badges_while.pattern_3));assert.match(html,/Literal server scope/);assert.match(html,/<td>0<\/td>/);
  assert.equal(JSON.stringify({readiness,quality}),before);
});

test('preparation blockers and policy actions stay outside the collapsed quality explanation',()=>{
  const readiness={state:'needs_setup',reasons:[{code:'ocr_model_missing',message:'Install OCR <model>'}]};
  const html=photo.renderReadiness(readiness,{confirmed:false,basis:'none'}),visible=html.split('<details data-photo-disclosure="plan-quality"')[0];
  assert.match(visible,/Install OCR &lt;model&gt;/);assert.match(visible,/data-photo-action="open-preparation"/);
  assert.match(visible,new RegExp(koFixtures.preparation_blockers_and_policy_actions_stay_outside.pattern));assert.match(visible,new RegExp(koFixtures.preparation_blockers_and_policy_actions_stay_outside.pattern_2));
  assert.doesNotMatch(html,/<script|<model>/);
});
