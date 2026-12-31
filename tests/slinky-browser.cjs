// Synthetic, local-only report. Verify isolation, import and ring expiry.
'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process');
const C=require('../web/core.js');

function report(at){
  const summary={episodes:0,pending:0,censored:0,missing_gap:0,missing_price:0,
    usd:{n:0,median:null},vs_btc:{n:0,median:null},change_bps:{n:0,median:null}};
  const horizon={all:summary,qualified:summary};
  const row={verdict:'verified',slot:288,at,first:at-3,last:at-1,low:'Bitstamp',high:'Coinbase',bps:20,streak:2,baseline:12,
    percentile:100,relative:1.2,z:1.1,unusual:1,qualified:1};
  const series=['bitcoin','ethereum','solana','chainlink','bittensor','dex:ethereum','dex:chainlink'].map(key=>{
    const history=key==='ethereum'?[row]:[];
    const venues={Coinbase:{market:'operational',mode:null,evidence:'matched',last:at-1,matched:at-1,flags:[],notices:[]},
      Bitstamp:{market:'operational',mode:null,evidence:'matched',last:at-3,matched:at-3,flags:[],notices:[]}};
    const quality=history.length?{verdict:'verified',at,venues}:{verdict:'unverified',at:null,venues:{}};
    return {key,count:history.length,history,checked:history.length,verified:history,verified_count:history.length,
      fragmentation:{count:0,current:null,summary:null,clocks:{trading:[],convergence:[],transfers:[]},timeline:[],impact:{}},
      transitions:[],reopenings:[],rejections:[],incidents:[],quality,results:{1:horizon,6:horizon,24:horizon}};
  });
  return {version:5,start:at-86400,end:at-86400+604800,at,finished:false,slots:289,expected:289,series};
}

function restored(at){
  const data=report(at),s=data.series[1],f=s.fragmentation;
  f.clocks.transfers=[{venue:'Bitstamp',basis:'observed',status:'measured',start:at-2100,end:at-900,seconds:1200}];
  for(const [kind,offset] of [['restore',900],['lock',2100]]){
    const pending={status:'pending'},group={n:0,ranked:0,unusual:0,median:null,pending:1,missing:0,censored:0};
    f.timeline.push({kind,at:at-offset,venue:'Bitstamp',base:at-offset+10,1:pending,6:pending,24:pending});
    f.impact[kind]={1:group,6:group,24:group};
  }
  const row=s.verified[0];
  Object.assign(row,{bps:4,unusual:0,qualified:0,streak:0});
  s.verified.push({...row,slot:287,at:at-300,first:at-303,last:at-301,bps:9});
  s.verified_count=s.count=s.checked=2;
  return data;
}

function taoReport(at){
  const data=restored(at),s=data.series[1];
  data.version=6;
  s.key='bittensor';data.series[4].key='ethereum';
  const pairs=s.verified.map(({slot,at,first,last,low,high,bps})=>({slot,at,first,last,low,high,bps,source:'rescue'}));
  s.verified=[];s.history=[];s.verified_count=s.count=s.checked=0;
  s.quality.verdict='missing';
  for(const v of Object.values(s.quality.venues))Object.assign(v,{last:null,matched:null,evidence:'not_checked'});
  s.quality.venues.Bitstamp.funding='enabled';
  s.quality.venues.Coinbase.funding='unknown';
  s.tao={slot:288,tracked:8,added:2,calls:4,reason:'rescue',anchor:at-900,confirmed:at,
    seen:{Coinbase:{at:at-10,count:7},Bitstamp:{at:null,count:2}},recent:pairs,history:pairs};
  return data;
}

async function main(){
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'orbit-private-'));
  const stamp=new Date().toISOString(),now=Math.floor(Date.now()/1000);
  const coins=Array.from({length:35},(_,i)=>({id:['bitcoin','ethereum','bittensor'][i]||'test-'+i,symbol:['btc','eth','tao'][i]||'t'+i,
    name:['Bitcoin','Ethereum','Bittensor'][i]||'Test '+i,current_price:i+1,market_cap:100000-i,market_cap_rank:i+1,
    last_updated:stamp,total_volume:i+1,...Object.fromEntries(Object.values(C.TF).map(k=>[k,i%7-3]))}));
  const file=path.join(dir,'snapshot.json');
  await fs.writeFile(file,JSON.stringify({snapshot:stamp,coins,status:{coingecko_markets:{ok:true,policy:'demo-250-v1',fetched_at:stamp}}}));
  const server=spawn('python3',['scripts/preview.py','--slinky','--port','0','--logos',dir,'--snapshot',file]);
  let browser;
  try{
    const origin=await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('Preview startup')),10000);
      server.stdout.on('data',d=>{const url=d.toString().match(/http:\/\/127\.0\.0\.1:\d+/);if(url){clearTimeout(timer);resolve(url[0]);}});
    });
    browser=await chromium.launch();
    const page=await browser.newPage({locale:'fr-FR'});
    page.setDefaultTimeout(5000);
    const errors=[],leaks=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',req=>{
      if(!req.url().startsWith(origin+'/web/')||req.method()!=='GET'||/report|study\.sqlite/.test(req.url()))leaks.push(req.url());
    });
    await page.goto(origin+'/web/?view=bubbles');
    await page.locator('[data-tf="24h"]').click();
    const coin=page.locator('.orbit-bubble[data-bubble="ethereum"]');
    await coin.waitFor();
    const ring=page.locator('[data-private-gap]');
    const load=async data=>page.locator('#privateReport input').setInputFiles({
      name:'study.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});
    await page.locator('#privateStudy').click();
    const tao=page.locator('.orbit-bubble[data-bubble="bittensor"] .private-recovery');
    await load(taoReport(now));
    await tao.waitFor({state:'attached'});
    assert.equal(await tao.getAttribute('data-stage'),'confirmed');
    const coverage=page.locator('#privateReport .private-tao');
    assert.match(await coverage.innerText(),/Avec contrôles directs/);
    assert.match(await coverage.innerText(),/4\/8 requêtes/);
    await coverage.locator('summary').click();
    assert.match(await coverage.innerText(),/Bitstamp · 2\/8/);
    await page.setViewportSize({width:320,height:680});
    assert.ok(await coverage.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    for(const mutate of [w=>w.calls=9,w=>w.recent[0].source='__proto__',w=>w.seen.Bitstamp.count=9,
      w=>w.history[0].first=now-80,w=>w.anchor=now+3,w=>w.anchor=now-901,w=>w.confirmed=now+1,w=>w.added=3]){
      const bad=taoReport(now);mutate(bad.series[1].tao);await load(bad);
      await page.getByText('Rapport invalide.').waitFor();
      assert.equal(await tao.count(),0);
    }
    await page.setViewportSize({width:1280,height:840});
    await load(report(now));
    await ring.waitFor({state:'attached'});
    assert.equal(await coin.getAttribute('data-private-gap'),'');
    assert.match(await page.locator('#privateReport').innerText(),/ETH\/USD/);
    await page.setViewportSize({width:360,height:780});
    assert.ok(await page.locator('#privateReport').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.keyboard.press('Escape');
    await page.locator('[data-tf="1h"]').click();
    await ring.waitFor({state:'detached'});
    await page.locator('[data-tf="24h"]').click();
    await ring.waitFor({state:'attached'});
    await page.locator('#bubbleView').evaluate(view=>view.dataset.mode='replay');
    await ring.waitFor({state:'detached'});
    await page.locator('#bubbleView').evaluate(view=>view.dataset.mode='market');
    await ring.waitFor({state:'attached'});
    await page.locator('#privateStudy').click();
    const blocked=report(now),eth=blocked.series[1],q=eth.quality;
    q.verdict='blocked';q.venues.Coinbase.flags=['stale','halted'];q.venues.Coinbase.last=now-30000;
    q.venues.Coinbase.matched=null;q.venues.Bitstamp.flags=['withdrawal'];
    eth.history[0].verdict='blocked';eth.verified=[];eth.verified_count=0;
    eth.incidents=[{kind:'halted',ref:'abcdef123456',venue:'Coinbase',announced:now-600,seen:now-300,last_seen:now,cleared:null,
      1:{status:'pending'},6:{status:'pending'},24:{status:'censored'}}];
    q.venues.Coinbase.market='halted';q.venues.Coinbase.evidence='outside_window';
    await load(blocked);
    await coin.locator('.private-halt').waitFor({state:'attached'});
    assert.equal(await coin.getAttribute('data-private-transfer'),'');
    assert.equal(await ring.count(),0);
    assert.equal(await page.locator('#privateReport a').getAttribute('href'),'https://status.coinbase.com/incidents/abcdef123456');
    await page.keyboard.press('Escape');
    await page.setViewportSize({width:1280,height:840});
    await coin.focus();await page.keyboard.press('Enter');
    await page.locator('#privateAsset').waitFor();
    assert.match(await page.locator('#privateAsset').innerText(),/30000 s/);
    await page.keyboard.press('Escape');
    await page.locator('#privateStudy').click();
    const split=report(now),item=split.series[1];
    item.quality.verdict='fragmented';item.history[0].verdict='fragmented';item.verified=[];item.verified_count=0;
    Object.assign(item.quality.venues.Coinbase,{market:'restricted',flags:['restricted'],mode:'limit_only'});
    item.transitions=[{at:now,venue:'Coinbase',market:'restricted',mode:'limit_only',limits:[]}];
    item.rejections=[{at:now,venue:'Coinbase',reason:'limit_only',count:1}];
    item.reopenings=[{venue:'Coinbase',announced:now-1250,trade:now-1205,detected:now-1200,normalized:now-300,
      seconds:900,status:'normalized',interrupted:null}];
    const pending={basis:'observed',status:'pending',end:null,seconds:null};
    const waiting={n:0,ranked:0,unusual:0,median:null,pending:1,missing:0,censored:0};
    const later={status:'pending'},unmeasured={1:waiting,6:waiting,24:waiting};
    const done={status:'measured',at:now-3600,usd:-2.75,vs_btc:-1.3,n:42,p90:1.75};
    item.fragmentation={count:1,current:{first:now-3,last:now-1,bps:20},
      timeline:[{kind:'split',at:now,venue:'pair',base:null,high:'Coinbase',bps:20,1:later,6:later,24:later},
        {kind:'resume',at:now-7300,venue:'Coinbase',base:now-7200,1:done,6:later,24:later}],
      impact:{split:unmeasured,resume:{...unmeasured,1:{...waiting,n:1,ranked:1,unusual:1,median:-2.75,pending:0}}},
      summary:{at:now,high:'Coinbase',low:'Bitstamp',high_counts:{Coinbase:1,Bitstamp:0},maximum:20,median:20,bps:20},
      clocks:{trading:[{venue:'Coinbase',basis:'announced',start:now-8450,end:now-1250,seconds:7200,status:'measured'}],
        transfers:[{...pending,venue:'Bitstamp',start:now-1000}],convergence:[{...pending,venue:'pair',start:now}]}};
    await load(split);
    await coin.locator('.private-split').waitFor({state:'attached'});
    assert.match(await page.locator('#privateStudy').textContent(),/ETH · Coinbase \+0,200%/);
    assert.match(await coin.getAttribute('aria-description'),/Coinbase \+0,200%/);
    assert.equal(await ring.count(),0);
    const reportView=page.locator('#privateReport'),timeline=reportView.locator('.private-timeline');
    await reportView.locator('[data-key="dex:ethereum"]').click();
    assert.equal(await timeline.count(),0);
    await reportView.locator('[data-key="ethereum"]').click();
    assert.equal(await timeline.locator('.private-rail button').count(),2);
    await timeline.getByRole('button',{name:'Cotation',exact:true}).click();
    assert.equal(await timeline.locator('.private-rail button').count(),1);
    assert.match(await timeline.locator('.private-event').innerText(),/Inhabituel · P90 1,75%/);
    assert.match(await timeline.locator('.private-event').innerText(),/-1,30% vs BTC/);
    await timeline.getByRole('button',{name:'Tout',exact:true}).click();
    await timeline.locator('.private-rail button').last().focus();
    await page.keyboard.press('Enter');
    assert.match(await timeline.locator('.private-event').innerText(),/Reprise confirmée/);
    await timeline.locator('summary').click();
    assert.match(await timeline.innerText(),/1\/1 inhabituels/);
    await timeline.locator('summary').click();
    const card=page.locator('#privateReport .private-fragmentation');
    const details=await card.innerText();
    for(const text of ['Orbit Fragmentation','Coinbase +0,2000% sur Bitstamp','Médiane 0,2000%',
      'Coinbase au-dessus 1/1','Reprise des échanges','2 h 0 min 0 s','Convergence des prix',
      'Retour des transferts','Bitstamp · En attente'])assert.ok(details.includes(text),text);
    await page.getByText('Relevés exclus · 1',{exact:true}).click();
    assert.match(await page.locator('#privateReport').innerText(),/Ordres limites uniquement/);
    await page.setViewportSize({width:320,height:680});
    assert.ok(await page.locator('#privateReport').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.keyboard.press('Escape');
    await coin.focus();await page.keyboard.press('Enter');
    await page.locator('#privateAsset .private-fragmentation').waitFor();
    assert.equal(await page.locator('#privateAsset .private-return:visible').count(),3);
    assert.ok(await page.locator('#privateAsset').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.keyboard.press('Escape');
    await page.locator('#privateStudy').click();
    const recovered=structuredClone(split),s=recovered.series[1];
    s.quality.verdict='price_only';s.fragmentation.current=null;
    s.history.unshift({...s.history[0],verdict:'price_only',bps:4},
      {...s.history[0],verdict:'price_only',bps:9,at:now-300});
    s.history[2].at=now-600;s.fragmentation.summary.at=now-600;
    s.fragmentation.clocks.convergence[0]={venue:'pair',basis:'observed',status:'measured',start:now-600,end:now,seconds:600};
    s.count=s.checked=3;
    await load(recovered);
    await card.waitFor();
    assert.match(await card.innerText(),/0 h 10 min 0 s/);
    assert.match(await card.innerText(),/Bitstamp · En attente/);
    assert.equal(await coin.locator('.private-split').count(),0);
    assert.equal(await ring.count(),0);
    assert.equal(await coin.locator('.private-recovery').count(),0);
    assert.match(await reportView.locator('.private-stage').innerText(),/Reprise à confirmer/);

    const signal=coin.locator('.private-recovery');
    const stage=async(data,key)=>{
      await load(data);
      await reportView.locator('.private-checks[data-stage="'+key+'"]').waitFor();
      assert.equal(await signal.getAttribute('data-stage'),key);
    };
    const missing=restored(now),missingQuality=missing.series[1].quality;
    missingQuality.verdict='missing';
    for(const v of Object.values(missingQuality.venues))Object.assign(v,{last:null,matched:null,evidence:'not_checked'});
    await stage(missing,'missing');
    assert.match(await reportView.innerText(),/Contrôle non lancé, aucune paire Slinky comparable/);
    assert.match(await coin.getAttribute('aria-description'),/Prix à vérifier/);
    assert.equal(await signal.locator('b').innerText(),'?');
    for(const [mutate,key] of [
      [x=>x.verified[1].slot--,'first'],[x=>x.verified[0].bps=10,'wide'],
      [x=>x.verified[1].bps=10,'first'],[x=>Object.assign(x.verified[1],{at:now-391,first:now-394,last:now-392}),'first'],
      [x=>Object.assign(x.fragmentation.clocks.transfers[0],{end:now,seconds:2100}),'waiting'],
      [x=>Object.assign(x.fragmentation.clocks.transfers[0],{end:null,seconds:null,status:'pending'}),'transfers']
    ]){
      const trial=restored(now);mutate(trial.series[1]);await stage(trial,key);
    }
    await stage(restored(now),'confirmed');
    assert.match(await reportView.innerText(),/Retour confirmé/);
    assert.match(await reportView.innerText(),/2\/2/);
    assert.ok(await reportView.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.keyboard.press('Escape');
    await page.setViewportSize({width:1280,height:840});
    await coin.focus();await page.keyboard.press('Enter');
    await page.locator('#privateAsset .private-checks[data-stage="confirmed"]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('[data-lang="en"]').click();
    await page.locator('.private-recovery span',{hasText:'Recovery confirmed'}).waitFor({state:'attached'});
    await page.locator('#bubbleView').evaluate(view=>view.dataset.mode='replay');
    await signal.waitFor({state:'detached'});
    await page.locator('#bubbleView').evaluate(view=>view.dataset.mode='market');
    await signal.waitFor({state:'attached'});
    await page.locator('#privateStudy').click();
    assert.match(await reportView.innerText(),/Post-recovery prices/);
    await reportView.getByRole('button',{name:'Clear',exact:true}).click();
    await signal.waitFor({state:'detached'});
    assert.equal(await coin.getAttribute('aria-description'),null);
    await load(taoReport(now-301));
    await coverage.waitFor();
    assert.match(await coverage.innerText(),/TAO\/USD coverage/);
    assert.equal(await tao.count(),0);
    await load(restored(now-301));
    await reportView.locator('.private-checks').waitFor();
    assert.equal(await signal.count(),0);
    for(const mutate of [f=>f.timeline[0].kind='__proto__',f=>f.timeline[1][1].at=now-3800,
        f=>f.timeline[1][1].n=12,f=>f.impact.resume[1].unusual++,f=>f.timeline[0].high='<script>',
        f=>f.summary.high_counts.Bitstamp++,f=>f.clocks.trading[0].seconds++,
        f=>f.clocks.convergence[0].end=now+1,f=>f.summary.high='<br>']){
      const invalid=structuredClone(split);
      mutate(invalid.series[1].fragmentation);
      await load(invalid);
      await page.getByText(/Rapport invalide|Invalid report/).waitFor();
    }
    item.quality.venues.Coinbase.flags=['stale'];
    await load(split);
    await page.getByText(/Rapport invalide|Invalid report/).waitFor();
    assert.equal(await page.locator('.private-split').count(),0);
    const forged=report(now);forged.series[1].quality.venues.Coinbase.flags=['stale'];
    await load(forged);
    await page.getByText(/Rapport invalide|Invalid report/).waitFor();
    assert.equal(await page.locator('.private-halt,[data-private-transfer],[data-private-gap]').count(),0);
    const legacy=report(now);legacy.version=1;await load(legacy);
    await page.getByText(/Rapport invalide|Invalid report/).waitFor();
    await load(report(now-310));
    await page.locator('#privateReport section').first().waitFor();
    assert.equal(await ring.count(),0);
    const bad=report(now);bad.series[1].history[0].low='<img onerror=alert(1)>';
    await load(bad);
    await page.getByText(/Rapport invalide|Invalid report/).waitFor();
    assert.equal(await page.locator('#privateReport img').count(),0);
    assert.equal(await ring.count(),0);
    await page.reload();
    await coin.waitFor();
    assert.equal(await ring.count(),0);
    assert.deepEqual(errors,[]);assert.deepEqual(leaks,[]);
    assert.equal((await page.request.get(origin+'/web/report.json')).status(),404);
    console.log('Private report and rings verified on desktop and mobile.');
  }finally{if(browser)await browser.close();server.kill();await fs.rm(dir,{recursive:true,force:true});}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
