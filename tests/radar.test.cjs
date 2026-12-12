'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const C=require('../web/core.js');
const R=require('../web/radar.js');
const fixture=require('./radar-fixture.cjs');
const stamp='2026-01-05T00:01:00Z',now=Date.parse(stamp);
function snapshot(){
  const coins=Array.from({length:24},(_,i)=>({id:i?'asset-'+i:'bitcoin',symbol:'a'+i,name:'Test '+i,current_price:i+1,
    last_updated:stamp,market_cap:100,total_volume:i+1,[C.TF['24h']]:i===1?10:1,[C.TF['7d']]:i===1?-10:1}));
  return {coins,snapshot:stamp,status:{coingecko_markets:{policy:'demo-250-v1',fetched_at:stamp,ok:true}}};
}
test('only allow explicit public routes and typed archive links',()=>{
  assert.deepEqual(R.route('#replay/1'),['replay','1']);
  assert.deepEqual(R.route('#report/2026-01-01'),['report','2026-01-01']);
  for(const s of ['#replay/x','#report/../../x','#radar/1','#sectors?x=5','#changes/asset-1','#report/2026-01-01#x'])
    assert.equal(R.route(s),null);
});
test('reject untrusted report markup, future or repeated replays and contradictory coverage',()=>{
  const {radar,seal}=fixture(stamp);
  const normalize=r=>R.normalize(r,now,108,[seal],now-7*86400000);
  assert.equal(normalize(radar),radar);
  for(const bad of [
    r=>r.reports[0].fr='[test](https://bad.example)',r=>r.reports[0].day='2026-01-01',
    r=>r.reports[0].hash='0'.repeat(64),r=>r.reports[0].close.active={volume:['<script>']},
    r=>r.hours[0].at=stamp,r=>r.hours[0].seq=108,r=>r.hours.push(r.hours[0]),
    r=>r.wave.hits[0].change='0',r=>r.wave.hits[1].status='ended',r=>r.wave.thin=false,
    r=>r.market.up=NaN,r=>r.market.mode='constructor',r=>r.market.ahead=true,r=>r.sectors[1].ids[0]='ai-asset-1',
    r=>r.sectors[0].now=Infinity,r=>r.sectors[1]=null,r=>r.sectors[0].prior=3,r=>r.sectors[0].key='__proto__'
  ]){
    const clone=structuredClone(radar);bad(clone);assert.equal(normalize(clone),null,String(bad));
  }
});
test('visit comparisons use dated prices, independent of filters or selected period',()=>{
  const raw=snapshot(),selected=new Set(['asset-1','absent']);
  const old=R.capture(C.normalizeSnapshot(raw),selected,now);
  assert.equal(old.rows.length,1);
  assert.equal(old.rows[0].phase,'recovering');
  assert.deepEqual(old.rows[0].signals,['high-24h','thinRise']);
  assert.equal(R.compare(old.rows[0],old.rows[0]),null);
  const next=structuredClone(old.rows[0]);
  Object.assign(next,{price:3,time:now+60000,phase:'leading',signals:['volume']});
  assert.deepEqual(R.compare(old.rows[0],next),{change:50,phase:['recovering','leading'],added:['volume'],removed:['high-24h','thinRise']});
  next.signals=null;
  assert.equal(R.compare(old.rows[0],next).removed,null);
  assert.equal(R.compare(old.rows[0],{...next,id:'asset-2'}),null);
});
test('no local snapshot from absent, stale, future or unverified prices',()=>{
  const selected=new Set(['asset-1']);
  for(const mutation of [
    r=>r.status.coingecko_markets.ok=false,r=>r.coins[1].last_updated=null,r=>r.coins[1].current_price=0,
    r=>r.coins[1].last_updated=new Date(now+1000).toISOString(),
    r=>r.coins[1].last_updated=new Date(now-601000).toISOString()
  ]){
    const d=snapshot();mutation(d);assert.equal(R.capture(C.normalizeSnapshot(d),selected,now),null);
  }
  assert.equal(R.capture(C.normalizeSnapshot(snapshot()),selected,now+700000),null);
  const raw=R.capture(C.normalizeSnapshot(snapshot()),selected,now);
  for(const field of [{id:'<img>'},{phase:'__proto__'},{signals:['bad']},{price:Infinity},{time:now+1},{time:now-601000}])
    assert.equal(R.decodeVisit({...raw,rows:[{...raw.rows[0],...field}]},now),null);
});
