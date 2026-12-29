'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const C=require('../web/core.js'),P=require('../web/pulse.js');
const at=Date.parse('2026-01-02T00:10:00Z'),now=at/1000;
const coin={id:'a',symbol:'A'};
function market(btc,values){
  const coins=values.map((v,i)=>({id:'c'+i,[C.TF['24h']]:v}));
  const byId=new Map(coins.map(c=>[c.id,{events:[],relativeBTC:{dated:true,value:100*((100+c[C.TF['24h']])/(100+btc)-1)}}]));
  coins.push({id:'bitcoin',[C.TF['24h']]:btc},{id:'missing',[C.TF['24h']]:50});
  byId.set('missing',{relativeBTC:{dated:false,value:1}});
  return P.market(coins,{byId},btc);
}
test('Pulse separates resistance, ties, stable USD and actual gains on a falling benchmark',()=>{
  const result=market(-5,[-10,-5,-4,-1,0,...Array(15).fill(5)]);
  assert.equal(result.n,20);
  assert.equal(result.ahead,18);
  assert.equal(result.main,'middle');
  assert.deepEqual(result.groups.middle.map(r=>r.usd),[-4,-1]);
  assert.deepEqual(result.groups.flat.map(r=>r.usd),[-5,0]);
  assert.ok(result.groups.middle.every(r=>r.relative>0));
  assert.equal(market(-100,Array(22).fill(10)),null);
  assert.equal(market(1,Array(19).fill(-1)),null);
});
test('Rising and flat benchmarks keep every asset in exactly one group',()=>{
  for(const btc of [5,0]){
    const {groups,n,main}=market(btc,[-1,0,1,5,...Array(20).fill(6)]);
    assert.equal(new Set(Object.values(groups).flat().map(x=>x.coin.id)).size,n);
    assert.equal(main,'up');
    assert.equal(groups.middle.length,btc===5?1:0);
    assert.ok(groups.middle.every(x=>x.usd>0&&x.relative<0));
  }
});
test('Divergences include assets outside the top hundred and use each ID once',()=>{
  const model=market(1,Array(120).fill(2));
  model.groups.up[118].events=[{pattern:'busyFlat'}];
  model.groups.up[119].events=[{pattern:'thinRise'}];
  const rows=P.gaps(model,null,()=>null);
  assert.deepEqual(rows.map(x=>[x.coin.id,x.divergence]),[['c118',false],['c119',true]]);
});
test('Replay preserves holes, uses archived BTC and drops future prices',()=>{
  const slot=(offset,id)=>({record:{frame:{at:new Date(at-offset*3600000).toISOString()},
    benchmark:4,entries:[{coin:{id},btc:-1,usd:2.96}]}});
  const rows=P.series([slot(26,'a'),slot(4,'a'),{record:null},slot(2,'other'),slot(-1,'a')],{coin,usd:-1,relative:2},-3,at);
  assert.deepEqual(rows.map(x=>x?.btc??null),[null,4,null,null,null,-3]);
  assert.equal(rows[1].relative,-1);
  assert.equal(rows.at(-1).time,at);
});
test('Reliability requires the right horizon, direction, sample size and coverage',()=>{
  const sample={hours:24,regime:'all',kind:'recovering',n:12,missed:3,stats:{hits:8}};
  for(const change of [{hours:168},{regime:'risk'},{kind:'leading'},{n:9,missed:0},{missed:4},{stats:null},{stats:{hits:13}}])
    assert.equal(P.score([{...sample,...change}],'recovering'),undefined);
  assert.equal(P.score([sample],'recovering'),sample);
});
const sample={at:now,from:now-18,to:now-2,low:'Kraken',high:'Uniswap V3',bps:20,quote:'USDT'};
function record(samples){return {checked:now,samples};}
function feed(samples){return {daily:{},connect:{bitcoin:record(samples)}};}
test('Invalid venue names, timing, metadata or currency cannot reach the UI',()=>{
  for(const change of [{low:sample.high},{high:'<b>'},{quote:'ETH'},{bps:Infinity},{at:now+1},{from:now-64},{to:now+2},{raw:'extra'}])
    assert.equal(C.normalizeSpreads(feed([{...sample,...change}]),at),null);
  assert.equal(C.normalizeSpreads(feed([sample,sample]),at),null);
  assert.equal(C.normalizeSpreads(feed([sample]),at).connect.bitcoin.samples.length,1);
});
test('Spread persistence breaks on a reversal or gap and percentile requires 10 comparable samples',()=>{
  const rows=Array.from({length:11},(_,i)=>{
    const stamp=now-(10-i)*300;
    return {...sample,at:stamp,from:stamp-10,to:stamp,bps:i===10?15:10+i};
  });
  assert.equal(C.spreadStats(record(rows),'connect',at).percentile,60);
  assert.equal(C.spreadStats(record(rows),'connect',at).streak,11);
  rows[9]={...rows[9],low:sample.high,high:sample.low};
  assert.equal(C.spreadStats(record(rows),'connect',at).streak,1);
  rows[9].quote='USD';
  assert.equal(C.spreadStats(record(rows),'connect',at).percentile,null);
  assert.equal(C.spreadStats(record(rows.slice(0,9).concat(sample)),'connect',at).streak,1);
  assert.equal(C.spreadStats(record(rows),'connect',at+600000),null);
  assert.equal(C.spreadStats(record([sample]),'daily',at+86400000),null);
  assert.equal(C.spreadStats({...record([sample]),checked:now+1},'daily',at+2000),null);
});
