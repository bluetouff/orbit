'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const C=require('../web/core.js');
const stamp='2026-01-01T00:00:00Z',now=Date.parse(stamp);
function fixture(){
  const coins=Array.from({length:24},(_,i)=>({id:i===0?'bitcoin':i===1?'tether':'asset-'+i,symbol:'t'+i,name:'Test '+i,
    last_updated:stamp,current_price:i+1,market_cap:1000,total_volume:i+1,[C.TF['24h']]:i===0?10:5,[C.TF['7d']]:i===0?20:30}));
  return {coins,snapshot:stamp,status:{coingecko_markets:{policy:'demo-250-v1',fetched_at:stamp,ok:true}}};
}
test('cross-currency counts keep the same dated cohort and exclude BTC and screened IDs',()=>{
  const data=fixture();
  data.coins[2][C.TF['24h']]=15;
  data.coins[3].last_updated=new Date(now-61000).toISOString();
  const s=C.normalizeSnapshot(data),a=C.analyze(s,'24h',now,'screened');
  assert.deepEqual(C.breadth(s.coins,a,'USD'),{up:21,n:21,total:22});
  assert.deepEqual(C.breadth(s.coins,a,'BTC'),{up:1,n:21,total:22});
  assert.deepEqual(C.breadth(s.coins.slice(0,4),a,'BTC'),{up:1,n:1,total:2});
  const sorted=C.sortedCoins(s.coins,'performance',a,'24h',()=>true,'fr','BTC');
  assert.equal(sorted[0].id,'asset-2');assert.equal(sorted.at(-1).id,'asset-3');
  assert.equal(C.breadth(s.coins,C.analyze(s,'24h',now+420001),'BTC').n,0);
});
test('rotation uses two disjoint compound intervals, independent of the displayed return',()=>{
  const data=fixture();
  for(const [first,last,phase] of [[10,-5,'fading'],[-10,2,'recovering'],[5,3,'leading'],[-2,-3,'lagging'],[.5,2,'neutral'],[-1,-.5,'neutral']]){
    data.coins[2][C.TF['24h']]=110*(1+last/100)-100;
    data.coins[2][C.TF['7d']]=120*(1+first/100)*(1+last/100)-100;
    const a=C.analyze(C.normalizeSnapshot(data),'1h',now);
    const r=a.byId.get('asset-2').rotation;
    assert.equal(r.phase,phase);assert.ok(Math.abs(r.first-first)<1e-10);assert.ok(Math.abs(r.day-last)<1e-10);
    assert.equal(a.byId.get('bitcoin').rotation,null);
  }
});
test('no rotation with a missing, temporally mismatched or singular price factor',()=>{
  for(const key of [C.TF['24h'],C.TF['7d'],'last_updated']){
    for(const i of [0,2])for(const value of [null,key==='last_updated'?new Date(now-61000).toISOString():-100]){
      const data=fixture();data.coins[i][key]=value;
      assert.equal(C.analyze(C.normalizeSnapshot(data),'24h',now).byId.get('asset-2').rotation,null);
    }
  }
});
test('price × activity enforces return direction, magnitude, turnover and the 24H boundary',()=>{
  for(const [p,z,a,result]of [[4,1.5,1,'heavyRise'],[2,1.5,-.5,'thinRise'],[-1,-1.5,1,'heavyFall'],
    [.5,0,2.1,'busyFlat'],[-.5,-5,2,null],[-2,1.7,-1,null],[1,1.49,-1,null],[3,3,null,null],[3,4,0,null]]){
    assert.equal(C.activityPattern(p,z,a),result);
  }
  for(const key of Object.keys(C.PATTERNS)){
    assert.equal(C.settings({tf:'1h',filter:key}).filter,'all');
    assert.equal(C.settings({tf:'24h',filter:key}).filter,key);
  }
  const input={version:1,coins:[],settings:{tf:'30d',base:'BTC',filter:'lagging'}};
  const prefs=C.importWatchlist(JSON.stringify(input)).settings;
  assert.equal(prefs.base,'BTC');assert.equal(prefs.filter,'lagging');
  assert.equal(C.settings({base:'btc',filter:'__proto__'}).base,'USD');
});
function history(){
  const data=fixture(),m={days:90,activityDays:90,rank90:95,vol7:2,beta30:0,corr30:null,drawdown30:-5,resist30:70,downDays30:5};
  data.indicators={version:1,asOf:stamp,since:stamp,observed:stamp,sample:stamp,metrics:{bitcoin:m,tether:m,'asset-2':m},
    pairIds:['bitcoin','tether','asset-2'],pairs:[.8,-.4,null],journal:[{kind:'recovering',horizon:7,n:1,median:5,worst:5,market:2,wins:1,losses:0,missed:0,pending:1}]};
  return data;
}
test('rank among 24h peers respects ties, phase and screened exclusions independently of the visible period',()=>{
  const data=fixture();
  data.coins[1][C.TF['24h']]=7;
  data.coins[2][C.TF['24h']]=6;
  data.coins[3][C.TF['24h']]=6;
  data.coins[4][C.TF['7d']]=-20;
  const s=C.normalizeSnapshot(data);
  for(const tf of Object.keys(C.TF)){
    const all=C.analyze(s,tf,now).byId,subset=C.analyze(s,tf,now,'screened').byId;
    assert.equal(all.get('asset-2').rotation.rank,2);
    assert.equal(all.get('asset-3').rotation.rank,2);
    assert.equal(all.get('asset-5').rotation.rank,4);
    assert.equal(subset.get('asset-2').rotation.rank,1);
    assert.equal(subset.get('asset-2').rotation.total,21);
    assert.equal(subset.get('tether').rotation.rank,undefined);
  }
});
test('research strips unmeasured returns, premature downgrades and unavailable macro cohorts',()=>{
  const data=history();
  const row={n:2,missed:0,kind:'leading',hours:24,scope:'all',grade:'building',median:1,nextDue:null};
  data.indicators.research={since:stamp,observed:stamp,version:1,sequence:2,seals:[],hash:'a'.repeat(64),
    windows:[row,{...row,scope:'us/calm'},{...row,kind:'constructor'},{...row,kind:'lagging',grade:'weakened'}]};
  const result=C.normalizeSnapshot(data).indicators.research;
  assert.equal(result.windows.length,1);assert.equal(result.windows[0].median,undefined);
  data.indicators.research.hash='<script>';
  assert.equal(C.normalizeSnapshot(data).indicators.research,null);
});
test('triangular correlation lookup is symmetric, handles zero variance and unknown pairs',()=>{
  const s=C.normalizeSnapshot(history()).indicators;
  assert.equal(C.pairCorrelation(s,'bitcoin','asset-2'),-.4);
  assert.equal(C.pairCorrelation(s,'asset-2','bitcoin'),-.4);
  assert.equal(C.pairCorrelation(s,'bitcoin','tether'),.8);
  assert.equal(C.pairCorrelation(s,'asset-2','tether'),null);
  assert.equal(C.pairCorrelation(s,'bitcoin','bitcoin'),null);
  assert.equal(C.pairCorrelation(s,'bitcoin','other'),null);
  assert.equal(s.metrics.get('asset-2').beta30,0);
  assert.equal(s.journal[0].wins,1);
});
test('bad statistics cannot affect market data or create results before sufficient history',()=>{
  const input=history(),d=input.indicators;
  d.pairs=[-5,1,1];d.metrics.bitcoin.days=2;d.metrics.bitcoin.activityDays=20;
  d.journal.push({...d.journal[0],kind:'__proto__'},{...d.journal[0],kind:'volume',wins:2});
  const normalized=C.normalizeSnapshot(input).indicators;
  assert.equal(normalized.metrics.get('bitcoin').rank90,null);
  assert.equal(normalized.metrics.get('bitcoin').vol7,undefined);
  assert.equal(normalized.metrics.get('bitcoin').drawdown30,undefined);
  assert.equal(C.pairCorrelation(normalized,'bitcoin','tether'),null);
  assert.equal(normalized.journal.length,1);
  for(const invalid of [{version:0},{asOf:'bad'},{since:'bad'},{observed:'2026-02-01T00:00:00Z'},{sample:'bad'}]){
    const s=C.normalizeSnapshot({...input,indicators:{...d,...invalid}});
    assert.equal(s.indicators,null);assert.equal(s.coins.length,24);
  }
});
test('24H range uses the low as denominator and current retreat uses the high',()=>{
  const data=fixture();
  const range=(low,high,at=now)=>{
    Object.assign(data.coins[2],{current_price:90,low_24h:low,high_24h:high});
    const s=C.normalizeSnapshot(data);
    return C.dailyRange(s,s.coins[2],at);
  };
  assert.deepEqual(range(80,100),{range:25,fromHigh:-10});
  assert.deepEqual(range(90,90),{range:0,fromHigh:0});
  for(const [low,high] of [[0,100],[80,89],[91,100],[80,null],[true,100],[1e-305,1e305]]){
    assert.equal(range(low,high),null);
  }
  assert.equal(range(80,100,now+420001),null);
  data.coins[2].last_updated=null;
  assert.equal(range(80,100),null);
});
test('pending signal times and interim returns never create measured outcomes',()=>{
  const data=history(),ago=new Date(now-300000).toISOString();
  const due=new Date(Date.parse(ago)+7*86400000).toISOString();
  data.indicators.since=ago;
  const r=data.indicators.journal[0],entry={id:'asset-2',since:ago,change:7};
  Object.assign(r,{n:0,wins:0,losses:0,nextDue:due,examples:[entry]});
  const row=()=>C.normalizeSnapshot(data).indicators.journal[0];
  assert.deepEqual(row().examples,[entry]);
  assert.equal(row().median,null);
  assert.equal(row().nextDue,due);
  for(const invalid of [{id:'bitcoin'},{id:'<svg>'},{id:5},{since:'invalid'},{since:new Date(now+10000).toISOString()}]){
    r.examples=[{...entry,...invalid}];
    assert.deepEqual(row().examples,[]);
  }
  for(const invalid of [{change:Infinity},{change:true},{change:'2'},{since:stamp}]){
    r.examples=[{...entry,...invalid}];
    assert.equal(row().examples[0].change,null);
  }
  r.examples=[entry];
  for(const when of [stamp,'bad',new Date(now+8*86400000).toISOString()]){
    r.nextDue=when;
    assert.deepEqual(row().examples,[]);
    assert.equal(row().nextDue,null);
  }
});
