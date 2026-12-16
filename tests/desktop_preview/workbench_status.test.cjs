/* Existing snapshots feed diagnostics; opening a lower tab never starts work. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {collect,endpoint}=require('../../deploy/ops_web/static/desktop/workbench-status.js');

function freeze(value) {
  if(value&&typeof value==='object'){
    Object.freeze(value);
    for(const item of Object.values(value))freeze(item);
  }
  return value;
}

test('a new profile is unobserved rather than a failed analysis',()=>{
  for(const input of [{},{photo:{supported:null,connection:'unavailable',phase:'connecting'}},
    {photo:{connection:'checking',supported:null,busy:true},preparation:{status:'loading'}},
    {preparation:{status:'waiting'}}]){
    const result=collect(input);
    assert.equal(result.observed,false);
    assert.equal(result.connections.analysis_ready,null);
    assert.deepEqual(result.problems,[]);
    assert.deepEqual(result.events,[]);
  }
});

test('a model that needs preparation is a warning, not a runtime failure',()=>{
  const result=collect({photo:{last_read_at:'2026-10-21T09:00:00Z',connection:'ready',
    plan:{readiness:{state:'needs_setup',reasons:[{code:'model_missing',message:'Prepare the selected detector.'}]}}},
    preparation:{status:'ready',items:[{id:'detector',required:true,state:'missing'}]}});
  assert.equal(result.observed,true);
  assert.equal(result.connections.analysis_ready,true);
  assert.ok(result.problems.some(row=>row.severity==='warning'&&row.target==='preparation'));
  assert.ok(result.problems.every(row=>row.severity!=='error'));
});

test('unsupported or unanswered planning conditions do not invent an execution error',()=>{
  for(const state of ['unsupported','needs_clarification','ready']){
    const result=collect({photo:{last_read_at:'2026-10-21T09:00:00Z',connection:'ready',
      plan:{readiness:{state,reasons:[{message:'Review the requested condition.'}]}}}});
    assert.ok(result.problems.every(row=>row.severity!=='error'),state);
  }
});

test('an observed connection loss and an uncertain command remain warnings',()=>{
  const result=collect({photo:{last_read_at:'2026-10-21T09:00:00Z',connection:'offline',
    pending_command:{uncertain:true},pending_session_command:{uncertain:true}}});
  assert.equal(result.connections.analysis_ready,false);
  assert.ok(result.problems.some(row=>row.code==='connection'&&row.target==='connections'));
  assert.equal(result.problems.filter(row=>row.code==='uncertain').length,1);
  assert.ok(result.problems.every(row=>row.severity==='warning'));
});

test('an uncertain session remains a warning after its pending command is gone',()=>{
  const value=collect({photo:{session_uncertain:true,pending_session_command:null}});
  assert.deepEqual(value.problems,[{severity:'warning',code:'uncertain',detail:'',target:'activity'}]);
  assert.deepEqual(collect({photo:{session_uncertain:false}}).problems,[]);
  assert.deepEqual(collect({photo:{session_uncertain:'true'}}).problems,[]);
});

test('an unknown command outcome is a problem only once its request is no longer in flight, and names its command',()=>{
  const seen={last_read_at:'2026-12-15T00:00:00Z',connection:'ready'};
  const start={kind:'start',command_id:'command-1',uncertain:true,can_resend:false};
  // In flight the receipt already exists, but the analysis page says it is checking: nothing to review yet.
  assert.deepEqual(collect({photo:{...seen,busy:true,pending_command:start}}).problems,[]);
  // A lost reply, or a receipt restored at start.
  assert.deepEqual(collect({photo:{...seen,busy:false,pending_command:{...start,can_resend:true}}}).problems,
    [{severity:'warning',code:'uncertain',detail:'',target:'activity',ref:'command-1'}]);
  assert.equal(collect({photo:{...seen,pending_command:{...start,command_id:'command-2'}}}).problems[0].ref,'command-2');
  // A capture command the same way.
  const capture={...seen,session_uncertain:true,pending_session_command:{kind:'session.start',command_id:'capture-1'}};
  assert.deepEqual(collect({photo:{...capture,busy:true}}).problems,[]);
  assert.deepEqual(collect({photo:capture}).problems,[{severity:'warning',code:'uncertain',detail:'',target:'activity',ref:'capture-1'}]);
});

test('reported analysis, execution and preparation failures are retained',()=>{
  const result=collect({photo:{error:{code:'read_failed',message:'Could not read the response.'},
    run:{run_id:'run-current',state:'failed',error:{code:'engine_failed',message:'The detector stopped.'}}},
    preparation:{status:'error',server_error:{code:'fetch_failed',message:'Preparation status failed.'},
      last_result:{state:'failed',error:{code:'download_failed',message:'The model download failed.'}}}});
  assert.equal(result.problems.filter(row=>row.severity==='error').length,4);
  assert.ok(result.problems.some(row=>row.detail==='The detector stopped.'&&row.target==='analysis-results'));
  assert.ok(result.problems.some(row=>row.detail==='The model download failed.'&&row.target==='preparation'));
});

test('cancelled preparation and inactive leftover run errors are not new failures',()=>{
  const result=collect({photo:{run:{state:'cancelled',error:{message:'Synthetic leftover.'}}},
    preparation:{last_result:{state:'cancelled',error:{message:'User cancelled.'}}}});
  assert.deepEqual(result.problems,[]);
});

test('output includes the selected run and unscoped observations but excludes a different run',()=>{
  const result=collect({photo:{run:{run_id:'run-current'},events:[
    {run_id:'run-old',at:'old',node_id:'old-node',state:'failed',info:'Do not show old execution.'},
    {run_id:'run-current',at:'current',node_id:'detector',state:'succeeded',info:{message:'Current execution.'}},
    {at:'unscoped',state:'checking',info:'Unscoped app observation.'},
  ]}});
  assert.deepEqual(result.events.map(row=>row.at),['current','unscoped']);
  assert.ok(!JSON.stringify(result.events).includes('run-old'));
  assert.ok(!JSON.stringify(result.events).includes('Do not show old execution.'));
});

test('output is bounded to recent observations while source HTML remains literal for the renderer',()=>{
  const html='<img src=x onerror="syntheticOnly()">';
  const input={photo:{run:{run_id:'run-current'},events:Array.from({length:105},(_,index)=>({
    run_id:'run-current',at:String(index),node_id:'node',state:'succeeded',info:index===104?html:'x'.repeat(1700)
  }))}};
  const result=collect(input);
  assert.equal(result.events.length,100);
  assert.equal(result.events[0].at,'5');
  assert.equal(result.events.at(-1).detail,html);
  assert.ok(result.events.every(row=>row.detail.length<=1600));
  // Escaping belongs to workbench-shell rendering; collection never parses HTML.
  assert.equal(input.photo.events.at(-1).info,html);
});

test('HTTP endpoints expose only an origin, protocol and effective port',()=>{
  assert.deepEqual(endpoint('https://synthetic-user:synthetic-secret@example.invalid:8443/private/path?api_key=synthetic#fragment'),{
    origin:'https://example.invalid:8443',protocol:'https',port:'8443'
  });
  assert.deepEqual(endpoint('http://example.invalid/path'),{origin:'http://example.invalid',protocol:'http',port:'80'});
  assert.deepEqual(endpoint('https://example.invalid/path'),{origin:'https://example.invalid',protocol:'https',port:'443'});
  assert.deepEqual(endpoint('http://[::1]:8790/internal'),{origin:'http://[::1]:8790',protocol:'http',port:'8790'});
});

test('invalid and non-HTTP endpoint protocols never become connections',()=>{
  for(const value of [undefined,null,'','not a URL','//example.invalid/path','file:///tmp/synthetic',
    'javascript:syntheticOnly()','data:text/plain,synthetic','ftp://example.invalid/path','ws://example.invalid:8080']){
    assert.equal(endpoint(value),null,String(value));
    assert.equal(collect({connection:{origin:value}}).connections.endpoint,null,String(value));
  }
});

test('the configured endpoint fallback still strips credentials, query, fragment and paths',()=>{
  const result=collect({origin:'http://fallback-user:fallback-secret@example.invalid:8790/private?token=synthetic#hidden'});
  assert.deepEqual(result.connections.endpoint,{origin:'http://example.invalid:8790',protocol:'http',port:'8790'});
  assert.ok(!JSON.stringify(result.connections).match(/fallback-user|fallback-secret|private|token|hidden/));
});

test('diagnostic JSON includes state metadata without serializing source snapshots',()=>{
  const marker='SMOKE_SYNTHETIC_PRIVATE_SENTINEL';
  const result=collect({photo:{connection:'ready',supported:true,phase:'running',busy:false,last_read_at:'2026-10-21T09:00:00Z',
    request_text:marker,draft:{requestText:marker},api_key:marker,input:{path:'/synthetic/'+marker},
    images:{frame:'data:image/png;base64,'+marker},plan:{plan_revision:4,nodes:[{params:{path:marker}}]},
    run:{state:'succeeded',result:{text:marker}},evidence:[{text:marker}]},
    server:{connected:true,stream:'ready',lastUpdated:'2026-10-21T09:00:00Z',api_key:marker,events:[{note:marker}]},
    preparation:{status:'ready',items:[{model:{path:marker}}]},llm:{server:{api_key:marker}}});
  const diagnostic=JSON.stringify(result.diagnostic);
  assert.ok(!diagnostic.includes(marker));
  assert.ok(!diagnostic.includes('data:image'));
  assert.ok(!diagnostic.includes('/synthetic/'));
  assert.equal(result.diagnostic.plan_revision,4);
  assert.equal(result.diagnostic.run_state,'succeeded');
  assert.equal(result.diagnostic.supported,true);
});

test('a malformed plan revision cannot smuggle nested sensitive data into diagnostic JSON',()=>{
  const marker='SMOKE_SYNTHETIC_BAD_REVISION_SENTINEL';
  for(const revision of [{request:marker,image:marker,api_key:marker,model_path:marker},[marker],marker,-1,NaN,Infinity,1.5]){
    const result=collect({photo:{plan:{plan_revision:revision}}});
    assert.equal(result.diagnostic.plan_revision,null,'Malformed revision must remain unknown.');
    assert.ok(!JSON.stringify(result.diagnostic).includes(marker));
  }
  for(const revision of [0,1,19])assert.equal(collect({photo:{plan:{plan_revision:revision}}}).diagnostic.plan_revision,revision);
});

test('collecting diagnostics neither mutates inputs nor calls supplied runtime controls',()=>{
  const calls=[];
  const input=freeze({photo:{connection:'ready',last_read_at:'2026-10-21T09:00:00Z',run:{run_id:'run-current',state:'running'},
    events:[{run_id:'run-current',at:'now',state:'running',info:'Running.'}],
    refresh:()=>calls.push('refresh'),watch:()=>calls.push('watch'),start:()=>calls.push('start')},
    preparation:{status:'ready',refresh:()=>calls.push('prepare')},connection:{state:'ready',origin:'http://example.invalid'}});
  const before=JSON.stringify(input);
  collect(input);
  assert.equal(JSON.stringify(input),before);
  assert.deepEqual(calls,[]);
});
