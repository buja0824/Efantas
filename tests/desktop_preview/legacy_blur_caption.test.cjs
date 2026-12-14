'use strict';
const koFixtures = require('./fixtures/ko/legacy_blur_caption.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const context=vm.createContext({document:{documentElement:{lang:'ko'},dispatchEvent(){},querySelectorAll:()=>[]},Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','api-view.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  return context;
}
test('legacy all and partial thumbnails disclose missed faces in both shipped app languages',()=>{
  const h=harness();
  for(const lang of ['ko','en']){
    h.EfantasLocale.setLanguage(lang);
    for(const blur of ['all','partial']){
      const caption=h.EfantasApiView.faceBlurCaption({image:'data:image/jpeg;base64,generated',imageBlur:{blur,rule:'app_general'}});
      assert.match(caption,lang==='ko'?new RegExp(koFixtures.legacy_all_and_partial_thumbnails_disclose_missed.pattern):/Undetected faces may remain/);
      assert.match(caption,lang==='ko'?new RegExp(koFixtures.legacy_all_and_partial_thumbnails_disclose_missed.pattern_2):/does not guarantee full anonymization/);
    }
  }
});
test('missing, unknown and unblurred thumbnails do not claim successful anonymization',()=>{
  const h=harness();h.EfantasLocale.setLanguage('en');
  assert.equal(h.EfantasApiView.faceBlurCaption({imageBlur:{blur:'all'}}),'');
  assert.match(h.EfantasApiView.faceBlurCaption({image:'generated',imageBlur:{blur:'none',rule:'strict'}}),/not applied/);
  for(const imageBlur of [{},{blur:'all',rule:'<script>'},{blur:'<script>all</script>',rule:'strict'}]){
    const caption=h.EfantasApiView.faceBlurCaption({image:'generated',imageBlur});
    assert.match(caption,/did not provide a verified face-blur status/);assert.doesNotMatch(caption,/<script>/);
  }
});
