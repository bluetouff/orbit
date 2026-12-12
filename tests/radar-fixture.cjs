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
  return {seal,radar:{version:1,market,sectors,wave,hours:[hourly],reports:[report],
    preview:{fr:'Dernier relevé à 12:00 UTC.',en:'Last observation at 12:00 UTC.'}}};
};
