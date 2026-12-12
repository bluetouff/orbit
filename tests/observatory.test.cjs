'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const O=require('../web/observatory.js');
const R=require('../web/radar.js');
const fixture=require('./radar-fixture.cjs');
const stamp='2026-01-05T00:01:00Z',now=Date.parse(stamp);
const decode=({observatory,radar})=>O.normalize(observatory,radar,now-7*86400000,now);

test('dated deep links and strict local comparison data',()=>{
  for(const name of ['briefing','breadth','fragility','reliability']){
    assert.deepEqual(R.route('#'+name),[name]);
    assert.equal(R.route('#'+name+'/1'),null);
  }
  const context={mode:'broad',n:40,ahead:20,alert:null};
  const visit={at:now,rows:[],v:1,context};
  assert.deepEqual(R.decodeVisit(visit,now),visit);
  assert.ok(R.decodeVisit({at:now,rows:[],v:1},now));
  const saved=O.context(fixture(stamp));
  assert.deepEqual(saved.leaders,['ai']);
  assert.ok(R.decodeVisit({...visit,context:saved},now));
  assert.equal(R.decodeVisit({...visit,context:{...saved,leaders:['toString']}},now),null);
  saved.wave.start=new Date(now+5).toISOString();
  assert.equal(R.decodeVisit({...visit,context:saved},now),null);
  for(const change of [{mode:'__proto__'},{n:1},{ahead:41},{alert:0},{alert:{}},{history:[]}]){
    assert.equal(R.decodeVisit({...visit,context:{...context,...change}},now),null);
  }
});
test('public observation is coherent with market, wave, sectors and measured flags',()=>{
  const data=fixture(stamp);
  assert.deepEqual(decode(data),data.observatory);
  for(const mutate of [
    o=>o.since='2027-01-01T00:00:00Z',o=>o.since='2026-01-04T01:00:00+01:00',
    o=>o.points.at(-1).all[1][0]++,o=>o.points[0].filtered[1]=[1,19],o=>o.points[1].at=o.points[0].at,
    o=>o.points[2].mode='toString',o=>o.points.at(-1).mode='stress',
    o=>o.quality['test-2'].peak=0,o=>o.quality['test-3'].phase='confirmed',
    o=>o.quality['test-2'].kept=101,o=>o.quality['test-3'].base='true',
    o=>o.sectors.ai.top=-1,o=>o.sectors.ai.tag='constructor',
    o=>o.fragility.flags[0]=false,o=>o.fragility.alert=null,
    o=>o.fragility.failures.lost=5,o=>o.fragility.decline.at=stamp,
    o=>o.fragility.correlation={n:20,before:.1,after:1.1,at:stamp},
    o=>o.study[0].median=0,o=>o.study[1]=o.study[0],
  ]){
    const sample=fixture(stamp);
    mutate(sample.observatory);
    assert.equal(decode(sample),null,String(mutate));
  }
  data.observatory.fragility.failures=null;
  data.observatory.fragility.flags[4]=null;
  assert.equal(decode(data),null);
  data.observatory.fragility.alert=null;
  assert.ok(decode(data));
});
test('rejects premature statistics, fabricated trends and impossible distributions',()=>{
  for(const mutate of [
    o=>o.memory['test-2'].group='mixed/ahead/busy/moderate',
    o=>o.memory['test-2'].samples[0][0]=9,o=>o.memory['test-2'].samples[0][1]=4,
    o=>o.memory['test-2'].samples[0][3]=10,o=>o.memory['test-2'].samples[0][5]=1,
    o=>o.memory['test-2'].samples[0][2]=NaN,o=>o.memory['test-2'].samples[1][0]=10,
    o=>o.reliability[0].n=19,o=>o.reliability[0].missed=6,o=>o.reliability[0].stats.hits=21,
    o=>o.reliability[0].kind='busyFlat',o=>o.reliability[0].stats.trend=[0,11],
    o=>o.reliability.push(o.reliability[0]),o=>o.reliability[0].regime='toString',
    o=>o.reliability[0].kind='<bad>',o=>o.reliability[0].hours=12
  ]){
    const sample=fixture(stamp);
    mutate(sample.observatory);
    assert.equal(decode(sample),null,String(mutate));
  }
  const data=fixture(stamp);
  Object.assign(data.observatory.reliability[0],{n:0,missed:0,stats:null});
  assert.equal(decode(data),null);
  data.observatory.reliability[0].nextDue=new Date(now+86400001).toISOString();
  assert.equal(decode(data),null);
  data.observatory.reliability[0].nextDue=new Date(now+3600000).toISOString();
  assert.ok(decode(data));
});
test('compute acceleration on consecutive closed UTC hours only and preserve coverage gaps',()=>{
  const points=fixture(stamp).observatory.points.slice(-4);
  [30,40,55,10].forEach((v,i)=>{points[i].all[1]=[v,100];});
  assert.deepEqual(O.momentum(O.series(points,1,false)),{delta:15,acceleration:5});
  assert.deepEqual(O.series(points,1,true).at(-1).pair,[26,92]);
  points[1].all[1]=null;
  assert.equal(O.momentum(O.series(points,1,false)),null);
  points[1].all[1]=[10,100];
  points[0].at='2026-01-04T02:00:00Z';
  assert.equal(O.momentum(O.series(points,1,false)),null);
  assert.equal(O.momentum(O.series(points.slice(1),1,false)),null);
});
