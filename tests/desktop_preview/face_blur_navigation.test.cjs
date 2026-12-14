
const koFixtures = require('./fixtures/ko/face_blur_navigation.test.json');
/* Privacy-setting discovery must remain presentation-only until explicit consent. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
const locale=require('../../deploy/ops_web/static/desktop/locale.js');
const hub=require('../../deploy/ops_web/static/desktop/feature-hub.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
const aliases={
  ko:[...koFixtures.shared.ko_text.split(' '),koFixtures.shared.ko_text_2,koFixtures.shared.ko_text_3,koFixtures.shared.ko_text_4,koFixtures.shared.ko_text_5,koFixtures.shared.ko_text_6,koFixtures.shared.ko_text_7,koFixtures.shared.ko_text_8,koFixtures.shared.ko_text_9,koFixtures.shared.ko_text_10,koFixtures.shared.ko_text_11,koFixtures.shared.ko_text_12,koFixtures.shared.ko_text_13,koFixtures.shared.ko_text_14,koFixtures.shared.ko_text_15,koFixtures.shared.ko_text_16,koFixtures.shared.ko_text_17],
  en:[...'face faces blur blurring unblur mosaic pixelate pixelated pixelation anonymize anonymise anonymization anonymisation de-identify redact privacy original'.split(' '),'mask faces','maskfaces','de identify','blurred','anonymized','masking','de-identification']
};
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');

async function settingsFixture(){
  const listeners=new Map(),requests=[],writes=[],nativeCalls=[];
  const face={hidden:false,dataset:{},closest:selector=>selector==='[data-key="face-blur-settings"]'?face:null};
  const language={hidden:false,dataset:{}};
  const query={value:''},scope={value:'all'},count={textContent:''};
  const nodes=new Map([
    ['[data-key="face-blur-settings"]',face],['[data-key="app-language"]',language],
    ['#settings-query',query],['#settings-scope',scope],['#settings-search-count',count]
  ]);
  const main={querySelector:selector=>nodes.get(selector)||null,contains:node=>node===face||node===language};
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],
    querySelector:selector=>selector==='#main'?main:nodes.get(selector)||null,
    addEventListener(name,callback){if(!listeners.has(name))listeners.set(name,[]);listeners.get(name).push(callback);},
    dispatchEvent(event){for(const callback of listeners.get(event.type)||[])callback(event);}};
  const context=vm.createContext({Intl,document,Event:class{constructor(type){this.type=type;}},
    MutationObserver:class{observe(){}disconnect(){}},addEventListener(){},
    fetch(...args){requests.push(args);throw Error('Search must not send requests.');},
    EfantasPlatform:{ready:Promise.resolve(),settingsApi:null,
      preferences:{get:(key,fallback)=>fallback,setStored:(...args)=>writes.push(args)},
      taskExtensions:{openFaceBlurSettings(){nativeCalls.push('open');}}},
    EfantasTaskExtensions:{renderFaceBlurSettings:()=>'<section data-key="face-blur-settings"><button disabled data-extension-action="face-blur-settings">Face blur</button></section>'}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','app-settings.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context);
  await Promise.resolve();
  const send=(type,target)=>document.dispatchEvent({type,target});
  return {context,settings:context.EfantasAppSettings,face,language,count,requests,writes,nativeCalls,
    search(value){query.value=value;send('input',{id:'settings-query',value});},
    scope(value){scope.value=value;send('change',{id:'settings-scope',value,matches:()=>false});}};
}

test('every requested face-blur synonym reaches the same feature and command in all roles and both languages',()=>{
  let nativeCalls=0;
  const value=hub.create({EfantasLocale:locale,EfantasWorkbench:workbench,
    fetch(){throw Error('Feature search cannot issue requests.');},
    EfantasPlatform:{taskExtensions:{openFaceBlurSettings(){nativeCalls++;}}}});
  try{
    for(const language of ['ko','en']){
      locale.setLanguage(language);
      for(const role of ['beginner','general','developer','researcher']){
        for(const alias of [...aliases.ko,...aliases.en]){
          const rows=value.search(alias,role);
          assert.ok(rows.some(row=>row.matchingSections.some(section=>section.id==='face-blur-settings')),language+'/'+role+'/'+alias);
          const command=value.searchCommands(alias,role).find(row=>row.featureId==='face-blur-settings');
          assert.equal(command?.id,'feature:face-blur-settings',language+'/'+role+'/'+alias);
          assert.equal(command.route,'settings');
        }
      }
    }
    assert.ok(value.searchCommands('ＦＡＣＥ ＢＬＵＲ').some(row=>row.featureId==='face-blur-settings'));
    assert.equal(nativeCalls,0);
  }finally{locale.setLanguage('ko');value.destroy();}
});

test('settings uses the dedicated native-settings entry and does not activate it during rendering or filtering',async()=>{
  const f=await settingsFixture();
  assert.match(f.settings.render(),/data-key="face-blur-settings"/);
  assert.match(f.settings.render(),/disabled data-extension-action="face-blur-settings"/);
  for(const language of ['ko','en']){
    f.context.EfantasLocale.setLanguage(language);
    for(const alias of [...aliases.ko,...aliases.en]){
      f.search(alias);assert.equal(f.face.hidden,false,language+'/'+alias);
      assert.equal(f.face.dataset.settingsScope,'server');
    }
  }
  f.search('ＦＡＣＥ ＢＬＵＲ');assert.equal(f.face.hidden,false);
  f.search('synthetic_private_api_key_not_a_setting');assert.equal(f.face.hidden,true);
  assert.deepEqual(f.requests,[]);assert.deepEqual(f.writes,[]);assert.deepEqual(f.nativeCalls,[]);
});

test('first settings render attaches state and card handlers without opening or writing settings',async()=>{
  const f=await settingsFixture(),calls=[];
  f.context.EfantasTaskExtensions.install=platform=>{
    assert.equal(platform,f.context.EfantasPlatform);calls.push('install');
  };
  f.context.EfantasTaskExtensions.afterRender=()=>calls.push('afterRender');
  f.settings.afterRender();
  assert.deepEqual(calls,['install','afterRender']);
  assert.deepEqual(f.requests,[]);assert.deepEqual(f.writes,[]);assert.deepEqual(f.nativeCalls,[]);
});

test('face-blur settings belong to the server scope and deep navigation clears an unrelated search',async()=>{
  const f=await settingsFixture();
  f.search('blur');f.scope('server');assert.equal(f.face.hidden,false);
  f.scope('app');assert.equal(f.face.hidden,true);
  f.scope('environment');assert.equal(f.face.hidden,true);
  assert.equal(f.settings.reveal(f.face),true);
  assert.equal(f.face.hidden,false);
  assert.deepEqual(JSON.parse(JSON.stringify(f.settings.filterSnapshot())),{query:'',scope:'all'});
  assert.deepEqual(f.requests,[]);assert.deepEqual(f.nativeCalls,[]);
});

test('activating the matching feature only reveals the card and cannot open native settings or mutate privacy',()=>{
  const revealed=[],location={hash:'#features'};
  let nativeCalls=0,focusCount=0;
  const target={hidden:true,tagName:'SECTION',parentElement:null,hasAttribute:()=>false,
    matches:()=>false,setAttribute(){},focus(){focusCount++;}};
  const main={querySelector:selector=>selector==='[data-key="face-blur-settings"]'?target:null};
  const value=hub.create({EfantasWorkbench:workbench,location,
    document:{querySelector:selector=>selector==='#main'?main:null},
    EfantasPlatform:{taskExtensions:{openFaceBlurSettings(){nativeCalls++;}}},
    EfantasAppSettings:{reveal(node){assert.equal(node,target);target.hidden=false;}},
    EfantasPaneNavigation:{reveal(node){assert.equal(node,target);revealed.push(node);}},
    fetch(){throw Error('Navigation cannot change privacy settings.');}});
  assert.equal(value.open('face-blur-settings'),true);
  assert.equal(location.hash,'#settings');
  assert.equal(value.afterRender('settings'),true);
  assert.equal(value.afterRender('settings'),false);
  assert.equal(revealed.length,1);assert.equal(focusCount,1);assert.equal(nativeCalls,0);
});
