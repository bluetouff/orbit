'use strict';
// Deliberately different past and present assets, rankings and returns.
module.exports=function fixture(stamp){
  const at=Date.parse(stamp);
  const ago=ms=>new Date(at-ms).toISOString();
  const day=ago(2*86400000).slice(0,10);
  const seal={day,seq:72,hash:'d'.repeat(64),collections:80,gaps:2,events:{recovering:20}};
  const market={mode:'broad',n:119,up:84,down:29,ahead:52,median:1.75,spread:3.1,btc:2.1};
  const sectors=Object.entries({ai:7,defi:10,l1:9,l2:6,rwa:4,infra:4,memes:8}).map(([key,size],i)=>({
    key,size,ids:Array.from({length:size},(_,j)=>key+'-asset-'+j),rank:i+1,prior:7-i,now:3-i,before:i-2,ahead:size-3
  }));
  const wave={start:ago(7200000),size:51,covered:50,above:2,thin:true,hits:[
    {id:'test-2',start:ago(1200000),last:stamp,status:'live',change:1.25},
    {id:'test-3',start:ago(1100000),last:ago(500000),status:'failed',change:-1.3},
    {id:'test-4',start:ago(500000),last:stamp,status:'live',change:2.4}]};
  const close={seq:72,at:day+'T23:56:01Z',hash:seal.hash,active:{leading:['past-only']},wave:null,sectors:[],market:null};
  const report={day,hash:seal.hash,close,fr:day+' UTC · 80 relevés.',en:day+' UTC · 80 observations.'};
  const hourly={...close,at:ago(3600000),seq:104,hash:'c'.repeat(64),market:{...market,mode:'split',up:55,down:60,spread:8},sectors};
  const observatory={
    version:1,since:ago(86400000),
    quality:{'test-2':{phase:'confirmed',base:false,peak:2,kept:62.5},
      'test-3':{phase:'exited',base:false,peak:0,kept:null},'test-4':{phase:'rolling',base:true,peak:2.4,kept:100}},
    sectors:Object.fromEntries(sectors.map(s=>[s.key,{tag:s.now<=0?'behind':'rotation',top:s.now>0?45:null,without:s.now-1}])),
    points:Array.from({length:25},(_,i)=>({at:ago((24-i)*3600000),mode:i<21?'split':'broad',
      all:[[70-i,119],[28+i,119],[85-i,119]],filtered:[[40+i,92],[50-i,92],[76-i,92]]})),
    fragility:{concentration:{n:12,total:119,share:65},decline:{at:ago(3600000),n:117,change:-15},
      correlation:null,stalled:{n:100,busy:2},failures:{n:4,lost:1},flags:[true,true,null,true,false],alert:true},
    memory:{'test-2':{group:'broad/ahead/busy/moderate',samples:[[12,0,-1,3,7,-4],[8,1],[1,0],[0,0]]}},
    study:[24,168].flatMap(hours=>['alert','other'].map(tag=>({hours,tag,n:2,missed:0,median:null,down:null}))),
    reliability:['broad','all'].map(regime=>({kind:'recovering',hours:24,regime,n:20,missed:0,nextDue:null,
      stats:{move:1,btc:.5,peer:2,edge:-1,beats:14,hits:11,trend:[7,4]}}))
  };
  return {seal,observatory,radar:{version:1,market,sectors,wave,hours:[hourly],reports:[report],
    preview:{fr:'Dernier relevé à 12:00 UTC.',en:'Last observation at 12:00 UTC.'}}};
};
