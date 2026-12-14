'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const fixture=require('./fixtures/deploy_slots.json'),ko=require('./fixtures/ko/deploy_labels.json');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
 const element=()=>({setAttribute(){},addEventListener(){},removeEventListener(){},remove(){}});
 const root=vm.createContext({MutationObserver:class{observe(){}},Event:class{},document:{addEventListener(){},dispatchEvent(){},querySelectorAll(){return []},createElement:element,querySelector:element,body:{append(){}}}});
 for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','model-deploy.js'])vm.runInContext(fs.readFileSync(path.join(base,file),'utf8'),root);
 return root;
}
test('actual deployment options switch KO and EN labels while selection IDs stay fixed',()=>{
 const root=harness(),slots=Object.fromEntries(Object.entries(fixture.SLOTS).map(([key,row])=>[key,{...row,label_key:fixture.SLOT_LABEL_KEYS[key]}]));
 const before=JSON.stringify(slots),preferences={get:()=>'',set(){}};
 for(const [key,slot] of Object.entries(slots)){
  const card={id:'fixture-card',tier:'production',family:slot.families[0],extensions:{adapter:'fixture'}};
  const view={status:'ready',selected:card.id,value:{cards:[card],deploySlots:{[key]:'available'},job:{running:false},editSource:{layers:{}},adapters:{status:'ready',supported:[{id:'owlvit',roles:['detect','attribute']}]}}};
  const bridge={deploySlots:JSON.stringify(slots),stateChanged:{connect(){},disconnect(){}}};
  const controller=root.EfantasModelDeploy.create(bridge,preferences,'fixture-origin',()=>view,()=>true,()=>{});
  for(const language of ['ko','en','ko']){
   root.EfantasLocale.setLanguage(language);const html=controller.panel(),label=language==='ko'?ko[key]:slot.label;
   assert.ok(html.includes('value="'+key+'"'),key);assert.ok(html.includes('>'+label+' · '),key+': '+language);
  }
  controller.destroy();
 }
 assert.equal(JSON.stringify(slots),before);
});
test('old native bridges without presentation metadata preserve their raw labels',()=>{
 const root=harness();root.EfantasLocale.setLanguage('ko');
 assert.equal(root.EfantasModelDeploy.slotLabel({label:'Older bridge label'}),'Older bridge label');
 assert.equal(root.EfantasModelDeploy.slotLabel({label:'Future label',label_key:'unknown.slot'}),'Future label');
});
