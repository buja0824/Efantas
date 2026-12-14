'use strict';
const koFixtures = require('./fixtures/ko/korean_voice.test.json');
const retainedOps = require('./fixtures/ko/legacy_retained.test.json');
const retainedSources = require('./fixtures/ko/legacy_sources.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const context=vm.createContext({Intl});
  // A review draft can be checked before the shared catalog is merged.
  if(process.env.EFANTAS_TEST_VOICE_CATALOG){
    context.EfantasLocaleCatalog={version:1,languages:{ko:{locale:'ko-KR'},en:{locale:'en-US'}},messages:JSON.parse(fs.readFileSync(process.env.EFANTAS_TEST_VOICE_CATALOG,'utf8'))};
  }else for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  vm.runInContext(fs.readFileSync(path.join(desktop,'locale.js'),'utf8'),context);
  return {messages:context.EfantasLocaleCatalog.messages,locale:context.EfantasLocale};
}

test('Korean app catalog avoids stiff formal request and question endings outside legal and retained copy',()=>{
  const {messages}=harness(),stiff=[];
  for(const [key,value] of Object.entries(messages)){
    // Approved v0.4 Appendix A quotes are legal copy, not authored app prose; the typed consent
    // sentence is pinned exactly, and the other legal keys are skipped below.
    if(key==='native.terms.typed_prompt'){
      assert.equal(value.ko,koFixtures.korean_app_catalog_uses_formal_sentences_while.expected);
      continue;
    }
    // These previously shipped prompts must stay exactly as they are.
    if(Object.hasOwn(retainedOps,key)){
      assert.equal(value.ko,retainedOps[key].message);
      continue;
    }
    // Legal copy and the retained operations page literals (legacy_sources) keep their shipped wording.
    if(key.startsWith('native.terms.')||Object.hasOwn(retainedSources,key))continue;
    // Search aliases keep earlier titles and descriptions word for word, so old wording still finds the same route.
    if(/(^|\.)aliases(\.|$)/.test(key))continue;
    // The installer manager texts and the request templates sent to the server are compatibility
    // data pinned byte for byte by the Python installer and source-language tests.
    if(key.startsWith('p5.packaging.')||key.startsWith('analysis.native.form.description.'))continue;
    // Sentences older local LLM clients sent; the app recognises them only byte for byte.
    if(key.startsWith('native.local_llm.progress_source.'))continue;
    const tokens=value.ko.match(new RegExp(koFixtures.korean_app_catalog_uses_formal_sentences_while.pattern, "gu"))||[];
    for(const token of tokens)stiff.push(`${key}: ${token}`);
  }
  assert.deepEqual(stiff,[]);
  assert.equal(messages['analysis.task.no'].ko,koFixtures.korean_app_catalog_uses_formal_sentences_while.expected_2);
  assert.equal(messages['analysis.task.yes'].ko,koFixtures.korean_app_catalog_uses_formal_sentences_while.expected_3);
  assert.equal(messages['analysis.step.request'].ko,koFixtures.korean_app_catalog_uses_formal_sentences_while.expected_4);
});

test('instructions and questions retain the correct Korean grammatical mood',()=>{
  const {messages}=harness();
  assert.equal(messages['workbench.search_question'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected);
  assert.equal(messages['connection_view.where'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected_2);
  assert.equal(messages['notice.missing_choice'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected_3);
  assert.equal(messages['analysis.confirmation.vote_true'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected_4);
  assert.equal(messages['analysis.confirmation.vote_false'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected_5);
  assert.equal(messages['analysis.confirmation.claim'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected_6);
  assert.equal(messages['native.p2.analysis.prompt_plan.3102303ca7'].ko,koFixtures.instructions_and_questions_retain_the_correct_korean.expected_7);
  for(const value of Object.values(messages))assert.doesNotMatch(value.ko,new RegExp(koFixtures.instructions_and_questions_retain_the_correct_korean.pattern, "u"));
});

test('formal Korean preserves irregular stems and resource or execution limits',()=>{
  const {messages}=harness();
  assert.equal(messages['analysis.request.people_note'].ko,koFixtures.formal_korean_preserves_irregular_stems_and_resource.expected);
  assert.match(messages['compatibility.capacity.high'].ko,new RegExp(koFixtures.formal_korean_preserves_irregular_stems_and_resource.pattern, "u"));
  assert.match(messages['help.terms.block.effect'].ko,new RegExp(koFixtures.formal_korean_preserves_irregular_stems_and_resource.pattern_2, "u"));
  assert.equal(messages['help.terms.zoom.effect'].ko,koFixtures.formal_korean_preserves_irregular_stems_and_resource.expected_2);
});

test('download and registration consent stays explicit and deletion preserves source files',()=>{
  const {messages}=harness();
  for(const key of ['te.server_file.consent','te.model.download_consent','setup.consent.download'])assert.match(messages[key].ko,new RegExp(koFixtures.download_and_registration_consent_stays_explicit_and.pattern, "u"),key);
  assert.match(messages['te.server_file.consent'].ko,new RegExp(koFixtures.download_and_registration_consent_stays_explicit_and.pattern_2, "u"));
  assert.match(messages['te.model.remove_confirm'].ko,new RegExp(koFixtures.download_and_registration_consent_stays_explicit_and.pattern_3, "u"));
});

test('user request examples and affirmative or negative answers remain distinct from app instructions',()=>{
  const {messages}=harness();
  assert.equal(messages['analysis.request.photo_example'].ko,koFixtures.user_request_examples_and_affirmative_or_negative.expected);
  assert.equal(messages['analysis.request.video_example'].ko,koFixtures.user_request_examples_and_affirmative_or_negative.expected_2);
  assert.equal(messages['te.model.test_request'].ko,koFixtures.user_request_examples_and_affirmative_or_negative.expected_3);
  assert.match(messages['workflow.guide.request_help'].ko,new RegExp(koFixtures.user_request_examples_and_affirmative_or_negative.pattern, "u"));
  assert.match(messages['analysis.capture.all_note'].ko,new RegExp(koFixtures.user_request_examples_and_affirmative_or_negative.pattern_2, "u"));
});

test('locale interpolation never changes Korean data supplied by a user or server',()=>{
  const {locale,messages}=harness(),raw=koFixtures.locale_interpolation_never_changes_korean_data_supplied.raw,before=raw;
  locale.setLanguage('ko');const ko=locale.t('notice.missing_choice',{field:raw});
  assert.equal(ko,`'${raw}${koFixtures.locale_interpolation_never_changes_korean_data_supplied.template_suffix}`);
  locale.setLanguage('en');const en=locale.t('notice.missing_choice',{field:raw});
  assert.equal(en,`Select an option for ${raw}.`);assert.equal(raw,before);
  assert.equal(messages['analysis.task.no'].en,'No');
  assert.equal(messages['analysis.task.yes'].en,'Yes');
  assert.equal(messages['connection_view.where'].en,'Choose analysis device');
});

test('retained prompts match their original source lines and exact catalog keys',()=>{
  const {messages}=harness(),crypto=require('node:crypto');
  const hashes={
  "p5.ops.23e48c0cb019a9": "5f636c09e77d4a73202f33b5a8e9de17f5ffd26a470eb916079c4a827b2b0e3b",
  "p5.ops.e0ccd48164429e": "3ffb2e4d907d9a279f0f5d99d767a414147a4387e054e8e9b42d9714cfa9b942",
  "p5.packaging.windows.dd004efc49a6ec": "21a727580d3fd70df0722d65fb0fa1c10e2331a58179a8ba0580f5236556bff5",
  "p5.packaging.windows.5727b098ba6757": "8b51e6e16cc221188c19c02a7a8fed1ba6fece6c4f3441c1896b6599e160b56f",
  "p5.packaging.windows.efca2b1b824e35": "080581d4cfe7e3779148629f874c0b8ee2d5614c9bc6a8491431d9b2e4ecd5fd",
  "p5.ops.fa2f5c9c00237f": "ae86fffd61b314026d19eac9f990adeab5729ce7c30583aa02f129ff310c90bb",
  "p5.ops.de4f78498713fb": "d185e0072e14824986051431be3fc55dcd5a0845b435492490e8bc1455ea9677",
  "p5.ops.789371c8aa64db": "7034bbfa44ad44cad8fb0029ab7cede08e8d8639411c2ecfa4d3235d8608da52",
  "p5.ops.12d8f76a4bd43c": "0f995d0262f10c5c600f78ce6cf0e390194ae60fe69497131945756ca823e9a4",
  "p5.ops.e13b3013a89430": "ef8c3c6f5ab36b42a7e971681bc87bebe72e508ed035eca467f46ad526896efe",
  "p5.ops.8ddc1dafcd8ea2": "e3d122d699a21137fac47fee60a05b018780db116bcf07fc10adfd506d7f6c64",
  "p5.ops.0ca08428c490f2": "394348c4f57a2ea1b659b8ec28bcdd5c2013e2e62b2baafc637485d99e8fb45f",
  "p5.ops.085c6ff521532b": "9cd5868c7218f5538dc5995d6c56ea7ae3d63deab5bcfe75d6e82f4d4f37421d",
  "p5.ops.4a8cdb7eb4e378": "f1d5055558827baad8af25501f4c8dde532b411cb8094a459ebdf01496da1d52",
  "p5.ops.f8c5c7ecab617f": "32a29a8dfd3993e8ac2a313cb24fac5afc307db608f331ce31fceb65e51d3fad",
  "p5.ops.73372c261df42a": "9e2bb1c1a0c7966de6a2de4a2a1558a1d4a6af9640bfac712af04a92b64e9f7e",
  "p5.ops.a3c77e2521de07": "636e142861fa8c2589696441d8fd8632d9c8eadec2e19ad78b9cfe92d07e6eca",
  "p5.ops.887429ac9e64e1": "5707bafe40af6c1331f8507585b94e004002256f270c06024fb579b575c8dbf6",
  "p5.ops.cf242b0182cc5b": "9d79f2184a64ead70868973737b5c80d243304d1f46d7ecf2ee23a418321ab87",
  "p5.ops.06e679b1a1f3cc": "527130576dc44c4ffd89b24b022c0cd38fc5e2f117cde56525fc59d5f114d0f5",
  "p5.ops.0ae105122ee4d2": "c762d02e8389c4f8864a1441a26ed061e8507c82ec27137bdea6cb669f689866",
  "p5.ops.977708745e65ac": "88e82acaf9f6959f4a53a7694372453345ea002cc7c3680ea1b9a9d7c03e0bb5",
  "p5.ops.2e493c4938e819": "bae9e1f4ff541eb94f27993f7b430ed1d66cc63622982b6d401b6c24dffd514c",
  "p5.ops.97997b6819824a": "d185e0072e14824986051431be3fc55dcd5a0845b435492490e8bc1455ea9677",
  "p5.ops.5198fc47c2a485": "5ce0678e64f08c077d372e11402ec36bfef5b6daf3172f770260a9f8e9802bff",
  "p5.ops.0b7cd5f8b577af": "97dc53bec21190b6dfed4fce860fb45cc1c8b6f4384a383161bd3a7c68d591c1",
  "p5.ops.3dd315a6daf188": "79c538116e4e1ed2e0a8b1d609dc824e01fdf8a00a1cefec19c207037bd8fc81",
  "p5.ops.8affc1c029a059": "a5a29d99c9921346f4342c2a2cab064da9283041f69ec956457d12fbecb7d363",
  "p5.ops.7e9ee6cb4433cc": "95b1159a3f8af6c00fdcd4264a25a5e0ec1996369455c7aa7eb5107f46aa2f71",
  "p5.ops.b07e3783267cdb": "341a62c94db68fc4587f4f85a3b23a2bf03358928b1e2065c6a722e787e49ad3",
  "p5.ops.ec651c29d93823": "9e2bb1c1a0c7966de6a2de4a2a1558a1d4a6af9640bfac712af04a92b64e9f7e"
};
  const previousOpsKeys={'p5.ops.23e48c0cb019a9':true,'p5.ops.e0ccd48164429e':true};
  // The old review screen (moved to an English source on 2026-11-20) keeps its shipped Korean prompts verbatim.
  const reviewOpsKeys=Object.fromEntries(["p5.ops.fa2f5c9c00237f", "p5.ops.de4f78498713fb", "p5.ops.789371c8aa64db", "p5.ops.12d8f76a4bd43c", "p5.ops.e13b3013a89430", "p5.ops.8ddc1dafcd8ea2", "p5.ops.0ca08428c490f2", "p5.ops.085c6ff521532b", "p5.ops.4a8cdb7eb4e378", "p5.ops.f8c5c7ecab617f", "p5.ops.73372c261df42a", "p5.ops.a3c77e2521de07", "p5.ops.887429ac9e64e1", "p5.ops.cf242b0182cc5b", "p5.ops.06e679b1a1f3cc", "p5.ops.0ae105122ee4d2", "p5.ops.977708745e65ac", "p5.ops.2e493c4938e819", "p5.ops.97997b6819824a", "p5.ops.5198fc47c2a485", "p5.ops.0b7cd5f8b577af", "p5.ops.3dd315a6daf188", "p5.ops.8affc1c029a059", "p5.ops.7e9ee6cb4433cc", "p5.ops.b07e3783267cdb", "p5.ops.ec651c29d93823"].map(key=>[key,true]));
  const review=fs.readFileSync(path.join(desktop,'../review.js'),'utf8')+fs.readFileSync(path.join(desktop,'../review.html'),'utf8');
  const current=fs.readFileSync(path.join(desktop,'../device.js'),'utf8');
  const windows=fs.readFileSync(path.resolve(__dirname,'../../deploy/desktop_preview/packaging/windows_installer.py'),'utf8');
  assert.deepEqual(Object.keys(retainedOps).sort(),Object.keys(hashes).sort());
  for(const [key,value] of Object.entries(retainedOps)){
    assert.equal(crypto.createHash('sha256').update(value.source_line).digest('hex'),hashes[key]);
    assert.ok(value.source_line.includes(value.message));
    assert.equal(messages[key].ko,value.message);
    if(Object.hasOwn(hashes,key)&&Object.hasOwn(previousOpsKeys,key))assert.ok(current.includes('opsText('+JSON.stringify(key)+','));
    else if(Object.hasOwn(reviewOpsKeys,key))assert.ok(review.includes(key),key);
    else assert.ok(windows.includes(key));
  }
});
