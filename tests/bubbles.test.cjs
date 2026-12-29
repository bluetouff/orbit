'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const B=require('../web/bubbles.js');
const C=require('../web/core.js');

test('bubble layout survives settings and watchlist imports without changing the default',()=>{
  const data={version:1,coins:['bitcoin'],settings:{layout:'bubbles',tf:'7d',base:'BTC'}};
  assert.equal(C.importWatchlist(JSON.stringify(data)).settings.layout,'bubbles');
  assert.equal(C.settings({layout:'bubble'}).layout,'map');
});

test('direction in USD and relative wealth in BTC are independent, with aligned observations only',()=>{
  const stamp='2026-01-01T00:00:00Z',now=Date.parse(stamp);
  for(const [btc,usd,side,opposite] of [[10,5,'behind',true],[-10,-5,'ahead',true],[0,0,'level',false],
    [5,-2,'behind',false],[-2,5,'ahead',false],[2,0,'behind',false],[-100,5,'unknown',false]]){
    const coins=[btc,usd].map((value,i)=>({id:i?'asset':'bitcoin',symbol:'x',name:'Test',current_price:1,market_cap:100,total_volume:10,
      last_updated:stamp,[C.TF['24h']]:value}));
    const read=()=>{
      const snapshot=C.normalizeSnapshot({coins,snapshot:stamp,status:{coingecko_markets:{policy:'demo-250-v1',fetched_at:stamp,ok:true}}});
      return B.compare(usd,C.analyze(snapshot,'24h',now).byId.get('asset').relativeBTC);
    };
    assert.equal(read().side,side);
    assert.equal(read().opposite,opposite);
    coins[1].last_updated=new Date(now-60000).toISOString();
    assert.equal(read().side,side);
    coins[1].last_updated=new Date(now-60001).toISOString();
    assert.deepEqual(read(),{side:'unknown',btc:null,opposite:false});
  }
  for(const [usd,relative] of [[null,{dated:true,value:1}],[1,{dated:false,value:-1}],[1,{dated:true,value:NaN}],[1,null]]){
    assert.deepEqual(B.compare(usd,relative),{side:'unknown',btc:null,opposite:false});
  }
});

test('only live confirmations and actual false starts from the 24h wave get markers',()=>{
  const hits=['live','failed','ended','interrupted','live'].map((status,i)=>({status,id:'id'+i}));
  const quality=Object.fromEntries(['confirmed','exited','exited','interrupted','rolling'].map((phase,i)=>['id'+i,{phase}]));
  const data={radar:{wave:{hits}},observatory:{quality}};
  assert.deepEqual([...B.reversals(data,'24h')],[['id0','confirmed'],['id1','failed']]);
  for(const tf of ['1h','7d','30d'])assert.equal(B.reversals(data,tf).size,0);
  assert.equal(B.reversals(null,'24h').size,0);
});

test('packing shares a scale and leaves each circle inside its lane without intersections',()=>{
  assert.deepEqual(B.pack([{w:0,h:200,weights:[1]}]),[]);
  assert.deepEqual(B.weights([null,0,NaN],'perf'),[.1,.1,.1]);
  assert.deepEqual(B.weights([1,4],'market_cap'),[.55,1]);
  for(const n of [1,2,6,50,100])for(const metric of ['perf','market_cap','total_volume']){
    const values=Array.from({length:n},(_,i)=>i===1?1e9:i%13);
    const fields=[{w:278,h:390,weights:B.weights(values,metric)},{w:178,h:220,weights:[.1,1]}];
    const packed=B.pack(fields);
    assert.deepEqual(packed,B.pack(fields));
    const scale=packed[1][1].r;
    for(const [k,nodes] of packed.entries()){
      const {w,h,weights}=fields[k];
      assert.equal(nodes.length,weights.length);
      for(const [i,a] of nodes.entries()){
        assert.ok(a.r>0&&Math.abs(a.r-scale*Math.sqrt(weights[i]))<1e-7);
        assert.ok(a.x>=a.r-1e-7&&a.y>=a.r-1e-7&&a.x+a.r<=w+1e-7&&a.y+a.r<=h+1e-7);
        for(const b of nodes.slice(0,i))assert.ok(Math.hypot(a.x-b.x,a.y-b.y)>=a.r+b.r-1e-7);
      }
    }
  }
});
