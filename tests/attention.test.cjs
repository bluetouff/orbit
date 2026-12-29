'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const C=require('../web/core.js');
const end='2026-01-02T10:00:00Z',at=Date.parse(end)+1000;
const reading={kind:'divergence',authors:19,baseline:9.5};
const hour={end,covered:true,progress:24,signals:{ethereum:reading}};
const row={kind:'divergence',n:10,pending:1,missed:2,hours:24,median:1,btc:.1,peers:10};
const data={version:1,hour,windows:[row]};

test('hourly attention requires fresh coverage, qualified assets and a complete baseline',()=>{
  const social=C.normalizeSocial(data,at);
  assert.equal(social.hour.signals.get('ethereum').authors,19);
  assert.equal(social.windows[0].btc,.1);
  assert.equal(C.normalizeSocial(null,at),null);
  for(const patch of [{covered:false},{end:'2026-01-02T09:00:00Z'},{progress:23},{signals:{test:reading}},
    {signals:{ethereum:{...reading,authors:18}}},{signals:{ethereum:{...reading,kind:'<img>'}}}]){
    assert.equal(C.normalizeSocial({...data,hour:{...hour,...patch}},at),null);
  }
  assert.equal(C.normalizeSocial({...data,hour:null},at).windows.length,1);
  assert.equal(C.normalizeSocial({...data,hour:{...hour,progress:0,covered:false,signals:{}}},at).hour.signals.size,0);
});
test('outcomes suppress low coverage and small samples independently of the source',()=>{
  for(const patch of [{n:9},{missed:3},{median:NaN}]){
    const checked=C.normalizeSocial({...data,windows:[{...row,...patch}]},at);
    assert.equal(checked.windows[0].median,undefined);
    assert.equal(checked.windows[0].btc,undefined);
  }
  assert.equal(C.normalizeSocial({...data,windows:[row,row]},at),null);
  assert.equal(C.normalizeSocial({...data,windows:[{...row,hours:720}]},at),null);
  assert.equal(C.normalizeSocial({...data,windows:[{...row,peers:9}]},at).windows[0].btc,undefined);
});
