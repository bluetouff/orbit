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
  const row={at,first:at-3,last:at-1,low:'Bitstamp',high:'Coinbase',bps:20,streak:2,baseline:12,
    percentile:100,relative:1.2,z:1.1,unusual:1,qualified:1};
  const series=['bitcoin','ethereum','solana','chainlink','bittensor','dex:ethereum','dex:chainlink'].map(key=>{
    const history=key==='ethereum'?[row]:[];
    return {key,count:history.length,history,results:{1:horizon,24:horizon}};
  });
  return {version:1,start:at-7200,end:at-7200+604800,at,finished:false,slots:25,expected:25,series};
}

async function main(){
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'orbit-private-'));
  const stamp=new Date().toISOString(),now=Math.floor(Date.now()/1000);
  const coins=Array.from({length:35},(_,i)=>({id:['bitcoin','ethereum'][i]||'test-'+i,symbol:['btc','eth'][i]||'t'+i,
    name:['Bitcoin','Ethereum'][i]||'Test '+i,current_price:i+1,market_cap:100000-i,market_cap_rank:i+1,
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
