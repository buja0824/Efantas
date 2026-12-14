'use strict';
const koFixtures = require('./fixtures/ko/assistant_mcp_status.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const {mcpPresentation}=require('../../deploy/ops_web/static/desktop/assistant.js');
test('MCP state codes are localized and never display raw diagnostics',()=>{
  const previous=globalThis.EfantasLocale;
  globalThis.EfantasLocale={language:()=> 'en',t:(_key,_values,fallback)=>fallback};
  try {
    assert.equal(mcpPresentation({mcp_state:'ready',mcp:koFixtures.mcp_state_codes_are_localized_and_never.mcp}),'Read-only connection');
    assert.equal(mcpPresentation({mcp_state:'error',mcp:'/PRIVATE_PATH/trace'}),'Connection error');
    assert.equal(mcpPresentation({mcp_state:'<unknown>',mcp:'PRIVATE_RAW'}),'Status unavailable');
    assert.equal(mcpPresentation({mcp:koFixtures.mcp_state_codes_are_localized_and_never.mcp_2}),'Read-only connection');
    assert.equal(mcpPresentation({mcp:'PRIVATE_RAW'}),'Status unavailable');
    assert.equal(mcpPresentation({mcp_state:null,mcp:koFixtures.mcp_state_codes_are_localized_and_never.mcp_2}),'Status unavailable');
  } finally {globalThis.EfantasLocale=previous;}
});
