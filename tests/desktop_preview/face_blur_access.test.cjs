'use strict';
const koFixtures = require('./fixtures/ko/face_blur_access.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const original={platform:globalThis.EfantasPlatform,extensions:globalThis.EfantasTaskExtensions,document:globalThis.document};
function setup(current){
  const calls=[],listeners=new Set();
  const native={openFaceBlurSettings:()=>calls.push('open'),stateChanged:{connect:cb=>listeners.add(cb),disconnect:cb=>listeners.delete(cb)}};
  globalThis.EfantasPlatform={taskExtensions:native};
  globalThis.EfantasTaskExtensions={snapshot:()=>({state:current})};
  return {calls,listeners,native};
}
function restore(){globalThis.EfantasPlatform=original.platform;globalThis.EfantasTaskExtensions=original.extensions;globalThis.document=original.document;}
function variants(){return [ui.renderFaceBlur({blur:'all',rule:'app_general'}),ui.renderFaceBlurNote({applied:true,note:'Server policy.'}),ui.renderError({code:'face_safe_unavailable',message:'Synthetic 409',details:{reason:'models_missing'}})];}

test('result, consent-note and 409 controls expose each native blocker and cannot bypass it through direct actions',()=>{
  const reasons={unavailable:new RegExp(koFixtures.result_consent_note_and_409_controls_expose.pattern),admin_required:new RegExp(koFixtures.result_consent_note_and_409_controls_expose.pattern_2),request_pending:new RegExp(koFixtures.result_consent_note_and_409_controls_expose.pattern_3),unresolved:new RegExp(koFixtures.result_consent_note_and_409_controls_expose.pattern_4)};
  try{
    for(const [blocker,wording] of Object.entries(reasons)){
      const value={can_admin:true,can_write:true,can_open_face_blur:false,face_blur_open_blocker:blocker,identity:{face_blur:{}}},before=structuredClone(value),h=setup(value);
      for(const html of variants()){assert.match(html,/data-photo-action="face-blur-settings"[^>]* disabled/);assert.match(html,wording);assert.match(html,/role="status"/);}
      const controller=ui.create({});controller.action('face-blur-settings');controller.destroy();assert.deepEqual(h.calls,[]);assert.deepEqual(value,before);
    }
  }finally{restore();}
});

test('missing native permission, busy state, absent policy or absent bridge stays closed even when general write permission is true',()=>{
  try{
    for(const value of [{can_write:true,can_admin:true,identity:{face_blur:{}}},{can_open_face_blur:true,busy:true,identity:{face_blur:{}}},{can_open_face_blur:true}]){
      const h=setup(value);for(const html of variants())assert.match(html,/data-photo-action="face-blur-settings"[^>]* disabled/);
      const controller=ui.create({});controller.action('face-blur-settings');controller.destroy();assert.deepEqual(h.calls,[]);
    }
    setup({can_open_face_blur:true,identity:{face_blur:{}}});delete globalThis.EfantasPlatform.taskExtensions.openFaceBlurSettings;
    for(const html of variants())assert.match(html,/data-photo-action="face-blur-settings"[^>]* disabled/);
  }finally{restore();}
});

test('native permission allows only opening settings and revocation prevents an already-rendered control from opening it',()=>{
  const current={can_open_face_blur:true,busy:false,identity:{face_blur:{}}};
  try{
    const h=setup(current),controller=ui.create({});
    for(const html of variants()){assert.match(html,/data-photo-action="face-blur-settings"/);assert.doesNotMatch(html,/data-photo-action="face-blur-settings"[^>]* disabled|pt-face-blur-blocker/);}
    controller.action('face-blur-settings');assert.deepEqual(h.calls,['open']);
    current.can_open_face_blur=false;controller.action('face-blur-settings');assert.deepEqual(h.calls,['open']);controller.destroy();
  }finally{restore();}
});

test('native eligibility changes repaint existing controls without a photo-state poll and disconnect on destroy',async()=>{
  const current={can_open_face_blur:true,busy:false,identity:{face_blur:{}}},node={innerHTML:''},container={addEventListener(){},querySelectorAll(){return [];}};
  try{
    const h=setup(current);
    globalThis.document={getElementById:id=>id==='photo-tasks-view'?container:null,querySelectorAll:selector=>selector==='[data-photo-face-blur-settings]'?[node]:[],addEventListener(){},removeEventListener(){}};
    const controller=ui.create({});controller.afterRender();assert.equal(h.listeners.size,1);assert.doesNotMatch(node.innerHTML,/ disabled/);
    current.can_open_face_blur=false;current.face_blur_open_blocker='admin_required';for(const callback of h.listeners)callback('{}');await Promise.resolve();
    assert.match(node.innerHTML,/ disabled/);assert.match(node.innerHTML,new RegExp(koFixtures.native_eligibility_changes_repaint_existing_controls_without.pattern));assert.deepEqual(h.calls,[]);
    controller.destroy();assert.equal(h.listeners.size,0);
  }finally{restore();}
});
