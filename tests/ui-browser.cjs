// Deterministic, loopback-only CI coverage. Synthetic fixtures never reach production.
'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process');
const C=require('../web/core.js');
const radarFixture=require('./radar-fixture.cjs');

async function main(){
  const tmp=await fs.mkdtemp(path.join(os.tmpdir(),'orbit-ui-fixture-'));
  const screenshots=path.resolve('test-results');await fs.mkdir(screenshots,{recursive:true});
  await fs.writeFile(path.join(tmp,'snapshot.json'),JSON.stringify({coins:[]}));
  const server=spawn(process.env.PYTHON||'python3',['scripts/preview.py','--port','0','--snapshot',path.join(tmp,'snapshot.json'),'--logos',tmp],{stdio:['ignore','pipe','pipe']});
  const origin=await new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(new Error('Preview did not start')),10000);
    server.once('error',reject);server.once('exit',code=>reject(new Error('Preview exited '+code)));
    server.stdout.on('data',body=>{const match=body.toString().match(/http:\/\/127\.0\.0\.1:\d+/);if(match){clearTimeout(timeout);resolve(match[0]);}});
  });
  let browser,page;
  try{
    browser=await chromium.launch({headless:true});
    const context=await browser.newContext({locale:'fr-FR',viewport:{width:1440,height:950}});
    page=await context.newPage();const errors=[],external=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',request=>{if(new URL(request.url()).origin!==origin)external.push(request.url());});
    let fail=false,stale=false,cold=false,attention=false;
    await context.route('**/data.json',route=>{
      if(fail)return route.fulfill({status:503,body:'Unavailable'});
      const stamp=new Date(Date.now()-(stale?3600000:0)).toISOString();
      const coins=Array.from({length:120},(_,i)=>({id:i===0?'bitcoin':i===1?'tether':'test-'+i,symbol:i===0?'btc':i===1?'usdt':'t'+i,name:i===0?'Bitcoin':i===1?'Tether':'Test '+i,has_logo:false,current_price:i+1,market_cap:(121-i)*1000,market_cap_rank:i+1,total_volume:i===2?1000000:i+1,last_updated:stamp,...Object.fromEntries(Object.values(C.TF).map(k=>[k,i===2?30:i%7-3]))}));
      coins[2][C.TF['7d']]=-10;
      coins[5][C.TF['1h']]=.003;
      coins[3][C.TF['24h']]=-5;
      coins[3][C.TF['7d']]=-12;
      const sample={days:90,activityDays:90,vol7:2,vol30:2.5,drawdown30:-10,rank90:96,corr30:.8,beta30:1.2,
        downDays30:10,resist30:70,beta90:1.3,drawdown90:-15,corr90:.85,expansion:true};
      const indicators={version:1,asOf:stamp,since:new Date(Date.parse(stamp)-91*86400000).toISOString(),
        sample:stamp,observed:stamp,metrics:{bitcoin:sample,tether:sample},pairIds:['bitcoin','tether'],pairs:[.75],
        journal:[{kind:'recovering',horizon:1,n:5,median:8,worst:-10,market:3,wins:4,losses:1,missed:2,pending:4},
          {kind:'recovering',horizon:7,n:0,median:null,worst:null,market:null,wins:0,losses:0,missed:0,pending:11}]};
      const example={kind:'recovering',scope:'all',hours:24,n:20,missed:4,nextDue:null,grade:'weakened',
        median:-2,btc:2,control:3,edge:-5,worst:-7,wins:4,falseSignals:16,recentFalse:8};
      const {seal,radar,observatory}=radarFixture(stamp);
      observatory.reliability.push({kind:'crossing',hours:168,regime:'all',n:0,missed:0,stats:null,
        nextDue:new Date(Date.parse(stamp)+168*3600000).toISOString()});
      indicators.research={version:1,observed:stamp,since:indicators.since,sequence:108,hash:'e'.repeat(64),
        seals:[seal],radar,observatory,recovery:{start:radar.wave.start,total:51,first:['test-2'],recovered:radar.wave.hits[0].start},
        macro:{generated:stamp,received:stamp,indices:{us:{value:40,tone:'moderate',observed:stamp,published:stamp,retrieved:stamp,nominal:true}}},
        windows:[example,{...example,scope:'us/moderate'},
          {kind:'recovering',scope:'all',n:0,missed:0,grade:'building',hours:168,nextDue:new Date(Date.parse(stamp)+3600000).toISOString()},{kind:'volume',hours:1,scope:'all',n:1,missed:0,grade:'building',nextDue:null}]};
      if(attention){
        const replay=(offset,move)=>{
          const at=new Date(Date.parse(stamp)-offset*3600000).toISOString();
          return {...radar.hours[0],at,seq:106-offset,active:{recovering:['retired-id']},
            bubbles:[['bitcoin','btc',2.1,at,null,null],['retired-id',null,move,at,'confirmed',null],
              ['ethereum','oldeth',1,at,null,'awakening'],['test-2','t2',0,at,null,null]]};
        };
        radar.hours=[replay(1,-2),replay(2,5),replay(4,4)];
        Object.assign(coins[7],{id:'ethereum',symbol:'eth',name:'Ethereum'});
        const end=new Date(Math.floor(Date.parse(stamp)/3600000)*3600000).toISOString();
        indicators.research.social={version:1,hour:{end,progress:24,covered:true,signals:{
          ethereum:{kind:'awakening',authors:16,baseline:7},bitcoin:{kind:'concentrated',authors:42,baseline:30}}},
          windows:[{kind:'awakening',hours:24,n:10,missed:1,pending:2,median:2,btc:1,peers:10}]};
      }
      const daily=cold?{ok:false,http_status:503,attempted_at:stamp}:{ok:true,fetched_at:stamp};
      const fear_greed=cold?null:{value:22,label:'Extreme Fear',observed_at:stamp,change_7d:-2,change_30d:8};
      const votes=cold?{}:{bitcoin:{...daily,up:60,down:40},ethereum:{...daily,up:0,down:100},
        solana:{...daily,up:75.34,down:24.66},chainlink:{...daily,up:48,down:52},bittensor:{ok:false}};
      if(cold){
        const since=new Date(Date.parse(stamp)-900000).toISOString();
        Object.assign(coins[0],{low_24h:.8,high_24h:1.25});
        coins[1][C.TF['7d']]=-10;
        Object.assign(indicators,{since,sample:since,pairIds:[],pairs:[],
          metrics:{bitcoin:{days:0,activityDays:0},tether:{days:0,activityDays:0}},
          journal:[1,7].map(horizon=>({kind:'recovering',horizon,n:0,median:null,worst:null,market:null,wins:0,losses:0,missed:0,pending:3,
            nextDue:new Date(Date.parse(since)+horizon*86400000).toISOString(),
            examples:[{id:'test-2',since,change:4.5},{id:'test-3',since,change:-2},{id:'test-4',since:stamp,change:null}]}))});
      }
      const checked=Math.floor(Date.parse(stamp)/1000);
      const spreads={daily:{bitcoin:{checked,samples:[{at:checked,from:checked-12,to:checked-4,low:'Binance',high:'Uniswap V3',bps:20,quote:'USDT'}]}},connect:{}};
      return route.fulfill({json:{snapshot:stamp,coins,indicators,fear_greed,votes,spreads,status:{coingecko_markets:{ok:true,policy:'demo-250-v1',fetched_at:stamp},alternative_me:daily,coingecko_votes:daily}}});
    });
    await page.goto(origin+'/web/');await page.waitForFunction(()=>state.snapshot);
    assert.match(await page.locator('#exploreMarket').textContent(),/Lancer Orbit2/);
    assert.equal(await page.locator('.view-pair [data-shot]').count(),2);
    assert.equal(await page.locator('footer .l0g-mark').getAttribute('href'),'https://l0g.fr/');
    assert.equal(await page.locator('#pulseGroups b').evaluateAll(ns=>ns.reduce((sum,n)=>sum+Number(n.textContent),0)),119);
    await page.locator('#pulseGroups [data-group=middle]').click();
    assert.equal(await page.locator('#pulseRel').getAttribute('data-tone'),'up');
    await page.locator('#pulseAsset').click();
    await page.locator('#assetDialog[open]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#pulseDivergence').click();
    await page.locator('#insightDialog[open]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#openSpreads').click();
    assert.match(await page.locator('#insightContent').innerText(),/Binance .*Uniswap V3/);
    await page.keyboard.press('Escape');
    await page.locator('[data-orbit=bitcoin]').click();
    assert.equal(await page.locator('#assetIdentity h2').innerText(),'Bitcoin');
    await page.keyboard.press('Escape');
    stale=true;
    await page.reload();await page.waitForFunction(()=>state.snapshot);
    assert.ok(await page.locator('#atlasStatus').isVisible());
    assert.ok(await page.locator('#pulseBoard').isHidden());
    assert.equal(await page.locator('#atlasAhead').textContent(),'Indisponible');
    assert.ok(await page.locator('#atlasReplay').isDisabled());
    stale=false;await page.evaluate(()=>refresh());
    await page.locator('#exploreMarket').click();
    assert.equal(await page.evaluate(()=>state.view),'market');
    assert.equal(await page.evaluate(()=>state.selected.size),0);
    await page.locator('#bubbleBenchmark').waitFor();
    await page.locator('#homeLink').click();
    const homeBackground=await page.locator('#shell').evaluate(el=>getComputedStyle(el).backgroundColor);
    const mapPreview=page.locator('.view-pair [data-shot=map]');
    await mapPreview.click();
    await page.locator('#shotDialog[open] img[src$="map-fr.webp"]').evaluate(img=>img.decode());
    await page.locator('#shotMagnify').click();
    assert.equal(await page.locator('#shotZoom').getAttribute('aria-pressed'),'true');
    assert.ok(await page.locator('.shot-frame').evaluate(el=>el.scrollWidth>el.clientWidth));
    await page.keyboard.press('Escape');
    await page.waitForSelector('#shotDialog',{state:'hidden'});
    assert.ok(await mapPreview.evaluate(el=>document.activeElement===el));
    await page.locator('[data-explore=map]').click();
    await page.locator('.tile-hit').first().waitFor();
    assert.equal(await page.locator('#shell').evaluate(el=>getComputedStyle(el).backgroundColor),homeBackground);
    await page.locator('#homeLink').click();
    await page.locator('#navFaq').click();await page.locator('#faqSearch').waitFor();
    assert.equal(await page.locator('#shell').evaluate(el=>getComputedStyle(el).backgroundColor),homeBackground);
    for(const [lang,width] of [['en',1440],['fr',320]]){
      await page.setViewportSize({width,height:820});
      await page.locator('[data-lang='+lang+']').click();
      assert.equal(await page.locator('#faqAnswers details:visible').count(),17);
      assert.match(await page.locator('#faqTitle').innerText(),lang==='fr'?/Comprendre Orbit/:/Understanding Orbit/);
      assert.ok(await page.locator('.site-nav a.launch-app').isVisible());
      assert.ok(await page.locator('#exploreMarket').isHidden());
      const previews=page.locator('#faqAnswers [data-shot]');
      assert.equal(await previews.count(),9);
      for(const preview of await previews.all()){
        const answer=preview.locator('..');
        if(!await answer.evaluate(el=>el.open))await answer.locator('summary').click();
        await preview.scrollIntoViewIfNeeded();
        const key=await preview.getAttribute('data-shot');
        await preview.locator('img[src$="/'+key+'-'+lang+'.webp"]').evaluate(img=>img.decode());
      }
      await previews.first().click();
      assert.equal(await page.locator('#shotMagnify').getAttribute('aria-pressed'),'false');
      await page.locator('#shotZoom').click();
      assert.equal(await page.locator('#shotMagnify').getAttribute('aria-pressed'),'true');
      await page.locator('#shotDialog [data-close]').click();
      await page.locator('#faqSearch').fill('BLUESKY');
      assert.equal(await page.locator('#faqAnswers details:visible').count(),1);
      assert.match(await page.locator('#faqAnswers details[open]').innerText(),/Bluesky/);
      await page.locator('#faqSearch').fill('<script>');
      assert.ok(await page.locator('#faqEmpty').isVisible());
      await page.locator('#faqTopics [data-topic="5"]').click();
      assert.equal(await page.locator('.paper-donate').getAttribute('href'),lang==='fr'?'https://l0g.fr/soutenir/':'https://l0g.fr/en/support/');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    await page.setViewportSize({width:1440,height:950});
    await page.locator('#navHome').click();
    await page.waitForURL(origin+'/web/?view=home');
    await page.locator('#orbitBrief > a').waitFor();
    assert.ok(await page.locator('#orbitBrief').isVisible());
    assert.ok(await page.locator('#orbitBrief .obs-headlines a').count()>=3);
    await page.locator('#orbitBrief > a').click();
    await page.locator('#alert-limit').selectOption('5');
    await page.locator('#alert-risk').check();
    assert.equal(await page.locator('#orbitBrief [data-alert=true]').count(),1);
    await page.keyboard.press('Escape');
    await page.locator('#buildWatchlist').click();await page.locator('#welcomeSearch').fill('Bitcoin');await page.getByRole('button',{name:'Ajouter Bitcoin',exact:true}).click();await page.locator('#finishWelcome').click();
    assert.ok(await page.locator('#bubbleBenchmark').isVisible());
    assert.equal(await page.locator('.orbit-bubble').count(),0);
    await page.locator('#bubbleBenchmark').click();
    assert.equal(await page.locator('#assetIdentity h2').innerText(),'Bitcoin');
    await page.keyboard.press('Escape');
    await page.locator('[data-layout=map]').click();
    await page.locator('#signalsToggle').click();
    await page.reload();await page.waitForSelector('.tile-hit');assert.equal(await page.locator('#watchCount').textContent(),'1');
    // Map and Bubbles share live signals, but the canvas never shows archived prices.
    await page.locator('[data-bmode=signals]').click();
    await page.locator('#mapMessage:not([hidden])').waitFor();
    assert.match(await page.locator('#mapMessageTitle').innerText(),/Aucun signal actif/);
    await page.locator('#resetFilter').click();
    await page.locator('[data-tile=bitcoin]').waitFor();
    assert.equal(await page.locator('#signalsToggleLabel').innerText(),'Seuils');
    await page.locator('[data-view="market"]').click();
    const mapPick=page.locator('[data-tile="test-2"]');
    await mapPick.waitFor();
    assert.ok(await page.locator('#bubbleFields').isHidden());
    assert.ok(await page.locator('[data-bmode=replay]').isHidden());
    assert.ok(await page.locator('#bubbleMotion').isHidden());
    for(const width of [320,390,768,1260,1440,2080]){
      await page.setViewportSize({width,height:900});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      const layout=await page.evaluate(()=>{
        const rect=id=>document.getElementById(id).getBoundingClientRect();
        const stage=rect('stage');
        return {top:stage.top,height:stage.height,below:rect('orbitBrief').top>=stage.bottom,
          overflow:document.documentElement.scrollWidth>innerWidth+1,
          clipped:[...document.querySelectorAll('.tile-signal')].some(n=>n.scrollWidth>n.clientWidth+1)};
      });
      assert.ok(layout.below&&!layout.overflow&&!layout.clipped,JSON.stringify({width,layout}));
      assert.ok(layout.top<(width>=1260?170:310)&&layout.height>450,JSON.stringify({width,layout}));
    }
    await page.setViewportSize({width:1440,height:950});
    const liveFlags=el=>[el.dataset.signals,el.dataset.match,el.dataset.turn,el.dataset.reversal,el.dataset.signalRing,el.getAttribute('aria-label')];
    const tileFlags=await mapPick.evaluate(liveFlags);
    assert.deepEqual(tileFlags.slice(1,5),['aligned','recovering','confirmed','pattern']);
    await page.locator('[data-bmode=signals]').click();
    await page.locator('[data-tile=bitcoin]').waitFor({state:'detached'});
    assert.equal(await page.locator('.tile-hit:not([data-cue])').count(),0);
    await page.locator('[data-isolate=failed]').click();
    await page.locator('.tile-hit').nth(1).waitFor({state:'detached'});
    assert.equal(await page.locator('[data-tile=test-3]').getAttribute('data-reversal'),'failed');
    await page.locator('[data-isolate=confirmed]').click();
    await mapPick.waitFor();
    assert.match(await mapPick.locator('.tile-signal').innerText(),/Convergence/);
    await mapPick.focus();
    assert.equal(await page.locator('#tileTooltip').innerText(),tileFlags[5]);
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('.bubble-reason b').innerText(),'Convergence');
    await page.keyboard.press('Escape');
    await page.locator('[data-bmode=market]').click();
    await page.locator('.tile-hit').nth(99).waitFor();
    await page.locator('[data-base="BTC"]').click();
    assert.match(await page.locator('#breadthSummary').textContent(),/devant le BTC/);
    await page.waitForFunction(()=>document.querySelector('[data-tile="test-2"]')?.getAttribute('aria-label').includes('34,0% BTC'));
    await page.locator('#analysisOpen').click();
    await page.locator('[data-insight="rotation"]').click();
    await page.locator('#rotation-recovering').click();
    await page.locator('.tile-hit').nth(1).waitFor({state:'detached'});
    await page.locator('[data-tile="test-2"]').waitFor();assert.equal(await page.locator('.tile-hit').count(),1);
    await page.locator('[data-tile="test-2"]').click();
    assert.match(await page.locator('.history-block').textContent(),/Reprise/);
    assert.ok(await page.locator('.obs-memory').isVisible());
    await page.setViewportSize({width:320,height:780});
    assert.ok(await page.locator('.obs-memory').evaluate(d=>d.scrollWidth<=d.clientWidth));
    await page.setViewportSize({width:1440,height:950});
    assert.match(await page.locator('.obs-memory').innerText(),/Précédents comparables/);
    assert.equal(await page.locator('.obs-memory .obs-memory-row').count(),3);
    assert.equal(await page.locator('.obs-memory .metric-line').count(),1);
    await page.keyboard.press('Escape');
    await page.locator('#filterSelect').selectOption('all');await page.locator('.tile-hit').nth(99).waitFor();
    await page.locator('#filterSelect').selectOption('heavyRise');
    await page.locator('.tile-hit').nth(1).waitFor({state:'detached'});
    assert.equal(await page.locator('.tile-hit').count(),1);
    await page.locator('[data-base="USD"]').click();
    await page.locator('#filterSelect').selectOption('divergence');await page.locator('[data-tf="7d"]').click();
    await page.locator('.tile-hit').nth(99).waitFor();
    assert.equal(await page.locator('#filterSelect').inputValue(),'all');assert.equal(await page.locator('#filterSelect option[value="divergence"]').evaluate(e=>e.disabled),true);
    assert.match(await page.locator('#filterNotice').textContent(),/24H/);assert.equal(await page.locator('.tile-hit').count(),100);
    await page.locator('[data-tf="24h"]').click();assert.equal(await page.locator('#filterSelect option[value="divergence"]').evaluate(e=>e.disabled),false);
    assert.equal(await page.locator('.tile-hit[tabindex="0"]').count(),1);
    await page.locator('.tile-hit').first().focus();await page.keyboard.press('ArrowRight');await page.keyboard.press('Enter');
    await page.locator('#assetDialog[open]').waitFor();await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement.dataset.tile==='tether',null,{timeout:2000});
    assert.equal(await page.evaluate(()=>document.activeElement.dataset.tile),'tether');
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.locator('[data-layout="bubbles"]').click();
    await page.locator('.orbit-bubble').first().waitFor();
    assert.deepEqual(await page.locator('[data-bubble=test-2]').evaluate(liveFlags),tileFlags);
    const motion=page.locator('#bubbleMotion');
    const moving=enabled=>page.waitForFunction(flag=>document.getElementById('bubbleView').dataset.moving===String(flag),enabled,{timeout:3500});
    await moving(false);
    assert.equal(await motion.textContent(),'Animer');
    const recovering=page.locator('[data-isolate=recovering]');
    assert.match(await recovering.textContent(),/Reprise.*T2/);
    assert.match(await page.locator('[data-bubble="test-2"]').getAttribute('aria-label'),/six premiers jours.*dernières 24 h/);
    await recovering.click();
    assert.equal(await page.locator('.orbit-bubble[data-turn=recovering]').count(),1);
    assert.equal(await page.locator('.orbit-bubble').count(),1);
    await recovering.click();
    await page.emulateMedia({reducedMotion:'no-preference'});
    await moving(true);
    const placement=()=>page.locator('.orbit-bubble').evaluateAll(nodes=>nodes.map(b=>b.style.translate));
    const before=await placement();
    await page.waitForFunction(old=>[...document.querySelectorAll('.orbit-bubble')].some((b,i)=>b.style.translate!==old[i]),before,{timeout:2000});
    const pick=page.locator('[data-bubble="test-2"]');
    await pick.focus();
    const pinned=await pick.evaluate(b=>b.style.translate);
    await page.waitForTimeout(140);
    assert.equal(await pick.evaluate(b=>b.style.translate),pinned);
    await page.keyboard.press('Enter');await page.locator('#assetDialog[open]').waitFor();await moving(false);
    await page.keyboard.press('Escape');await moving(true);
    await motion.click();await moving(false);
    const paused=await placement();
    await page.waitForTimeout(140);
    assert.deepEqual(await placement(),paused);
    assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('orbit.settings.v2')).bubbleMotion),false);
    await motion.click();await moving(true);
    await page.emulateMedia({reducedMotion:'reduce'});await moving(false);
    assert.equal(await page.locator('#stage').isHidden(),true);
    assert.equal(await page.locator('[data-bubble]').count(),99);
    assert.equal(await page.locator('[data-bubble="bitcoin"]').count(),0);
    assert.equal(await page.locator('#bubbleOthers [data-bubble="test-7"][data-side=level]').count(),1);
    assert.match(await page.locator('#bubbleFocus').textContent(),/En baisse en USD, devant le BTC/);
    await page.locator('#bubbleFocus').click();
    const isolated=await page.locator('.orbit-bubble').count();
    assert.ok(isolated>0&&isolated<99);
    assert.equal(await page.locator('.orbit-bubble[data-tone=down][data-side=ahead]').count(),isolated);
    await page.locator('#bubbleFocus').click();
    assert.equal(await page.locator('[data-bubble="test-2"][data-reversal=confirmed][data-signal-ring=pattern]').count(),1);
    await page.locator('[data-isolate=failed]').click();
    assert.equal(await page.locator('.orbit-bubble').count(),1);
    assert.equal(await page.locator('.orbit-bubble[data-reversal=failed]').getAttribute('data-bubble'),'test-3');
    await page.locator('[data-isolate=confirmed]').click();
    // A single filtered asset should resize with the available field, including
    // its labels. Exercise going to a large screen and returning without a reload.
    const resizeBubbles=async(width,height)=>{
      await page.setViewportSize({width,height});
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))));
    };
    const dimensions=()=>page.locator('.orbit-bubble').evaluate(b=>{
      const rect=b.getBoundingClientRect();
      return [rect.width,...['.bubble-name','.bubble-return','.bubble-caption'].map(s=>{
        const item=b.querySelector(s),box=item.getBoundingClientRect();
        return box.width>0&&box.left>=rect.left&&box.right<=rect.right&&box.top>=rect.top&&box.bottom<=rect.bottom
          ?parseFloat(getComputedStyle(item).fontSize):0;
      })];
    });
    await resizeBubbles(1440,950);
    const laptop=await dimensions();
    await resizeBubbles(3840,2160);
    const wide=await dimensions();
    assert.ok(wide.every((n,i)=>laptop[i]>0&&n>laptop[i]*1.5));
    await resizeBubbles(1440,950);
    assert.deepEqual(await dimensions(),laptop);
    await page.locator('.orbit-bubble').focus();
    assert.match(await page.locator('#bubbleTip').innerText(),/34,0% BTC.*Rebond confirmé/);
    await page.keyboard.press('Enter');await page.locator('#assetDialog[open]').waitFor();
    assert.equal(await page.locator('#assetIdentity h2').innerText(),'Test 2');
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement.dataset.bubble==='test-2');
    await page.locator('[data-isolate=confirmed]').click();
    await page.locator('[data-base=BTC]').click();
    assert.equal(await page.locator('[data-bubble=tether]').getAttribute('data-tone'),'up');
    await page.locator('[data-tf="7d"]').click();
    assert.equal(await page.locator('[data-reversal],[data-signal-ring=pattern]').count(),0);
    await page.locator('[data-base=USD]').click();await page.locator('[data-tf="1h"]').click();
    assert.equal(await page.locator('[data-bubble="test-5"] .bubble-return').textContent(),'+0,003%');
    assert.ok(await page.locator('#bubbleRotations').isHidden());
    assert.equal(await page.locator('[data-turn]').count(),0);
    await page.locator('[data-tf="24h"]').click();
    await page.locator('#sizeSelect').selectOption('market_cap');
    await page.locator('#sizeSelect').selectOption('total_volume');
    assert.match(await page.locator('[data-bubble="test-2"]').getAttribute('aria-label'),/Volume/);
    await page.locator('#sizeSelect').selectOption('perf');
    await page.locator('[data-lang=en]').click();
    assert.match(await page.locator('#bubbleFocus').textContent(),/Down in USD, ahead of BTC/);
    await page.locator('[data-lang=fr]').click();
    for(const [width,height] of [[320,720],[390,720],[820,720],[1260,720],[1280,720],[1560,900],[2080,1060],[3440,1440],[3840,2160],[1440,950]]){
      await resizeBubbles(width,height);
      assert.ok(await page.evaluate(()=>{
        const rect=selector=>document.querySelector(selector).getBoundingClientRect();
        const donation=rect('.project-links .support-link'),btc=rect('#bubbleBenchmark'),area=rect('#bubbleFields');
        const left=rect('.bubble-lane[data-side=behind]'),right=rect('.bubble-lane[data-side=ahead]');
        const stacked=getComputedStyle(document.querySelector('#bubbleFields')).flexDirection==='column';
        const between=stacked
          ?left.bottom<=btc.top&&btc.bottom<=right.top&&Math.abs(btc.left+btc.width/2-area.left-area.width/2)<2
          :left.right<=btc.left&&btc.right<=right.left&&Math.abs(btc.left+btc.width/2-(left.right+right.left)/2)<2;
        return document.documentElement.scrollWidth<=innerWidth&&rect('#bubbleView').bottom<=rect('.map-footer').top+1&&
          btc.width>0&&between&&
          donation.width>=32&&donation.height>=32&&donation.left>=0&&donation.right<=innerWidth&&
          rect('#orbitBrief').bottom<=rect('.map-section').bottom+1&&
          (innerWidth<1260||(rect('.app-header').height<=85&&rect('#bubbleFields').height>=innerHeight*.72))&&
          (innerWidth>390||rect('.app-header').height<200)&&
          [...document.querySelectorAll('.orbit-bubble')].every(b=>{
            const r=b.getBoundingClientRect(),box=b.parentElement.getBoundingClientRect();
            const name=b.querySelector('.bubble-name').getBoundingClientRect();
            const style=getComputedStyle(b);
            return style.backgroundColor!=='rgba(0, 0, 0, 0)'&&style.borderTopStyle==='solid'&&parseFloat(style.borderTopWidth)>=1&&
              name.width>0&&name.width<=r.width+1&&r.width>0&&r.left>=box.left-1&&r.right<=box.right+1&&r.top>=box.top-1&&r.bottom<=box.bottom+1;
          });
      }),'bubble layout '+width);
    }
    await page.locator('.orbit-bubble[tabindex="0"]').focus();await page.keyboard.press('ArrowRight');
    assert.equal(await page.locator('.orbit-bubble[tabindex="0"]:focus').count(),1);
    // Keep 98 comparable assets and reverse the imbalance without reloading.
    for(const behind of [9,89,49]){
      await page.evaluate(n=>{
        state.snapshot.coins.forEach((coin,i)=>{
          coin[C.TF['24h']]=i===0||i===99?0:i<=n?-1:1;
        });
        render();
      },behind);
      for(const [width,height] of [[1705,855],[390,844]]){
        await resizeBubbles(width,height);
        const {counts,share,colors}=await page.evaluate(()=>{
          const lanes=[...document.querySelectorAll('.bubble-lane')];
          const area=document.querySelector('#bubbleFields').getBoundingClientRect();
          const btc=document.querySelector('#bubbleBenchmark').getBoundingClientRect();
          const stacked=getComputedStyle(document.querySelector('#bubbleFields')).flexDirection==='column';
          const share=stacked?(btc.top+btc.height/2-area.top)/area.height:(btc.left+btc.width/2-area.left)/area.width;
          return {counts:lanes.map(l=>l.querySelectorAll('.orbit-bubble').length),share,
            colors:lanes.map(l=>getComputedStyle(l.querySelector('.orbit-bubble')).backgroundColor)};
        });
        assert.deepEqual(counts,[behind,98-behind]);
        assert.notEqual(colors[0],colors[1]);
        assert.ok(behind===9?share<.3:behind===89?share>.7:Math.abs(share-.5)<.01,'BTC position '+share+' at '+width);
      }
    }
    await resizeBubbles(1440,950);
    await page.reload();await page.locator('#bubbleBenchmark').waitFor();
    assert.equal(await page.locator('.orbit-bubble').count(),0);
    await page.locator('[data-view=market]').click();
    await page.locator('#filterSelect').selectOption('heavyRise');
    assert.equal(await page.locator('.orbit-bubble').count(),1);
    await page.locator('#filterSelect').selectOption('all');
    await page.emulateMedia({reducedMotion:'no-preference'});
    await moving(true);
    await page.locator('[data-layout="list"]').click();await moving(false);
    assert.equal(await page.locator('#assetRows tr').count(),100);
    await page.locator('#assetSearch').fill('Bitcoin');assert.equal(await page.locator('#assetRows tr').count(),1);
    await page.locator('[data-list-asset="bitcoin"]').click();await page.keyboard.press('Escape');
    await page.waitForFunction(()=>document.activeElement.dataset.listAsset==='bitcoin',null,{timeout:2000});
    assert.equal(await page.evaluate(()=>document.activeElement.dataset.listAsset),'bitcoin');
    await page.locator('#assetSearch').fill('<img src=x onerror=alert(1)>');assert.equal(await page.locator('#assetRows tr').count(),0);assert.equal(await page.locator('#listEmpty').isVisible(),true);
    await page.locator('#assetSearch').fill('');await page.locator('#sortSelect').selectOption('performance');
    assert.equal(await page.locator('#assetRows button').first().getAttribute('data-list-asset'),'test-2');
    await page.locator('#referenceSelect').selectOption('screened');
    assert.equal(await page.evaluate(()=>state.analysis.byId.get('tether').available),false);
    assert.equal(await page.locator('[data-list-asset="tether"]').count(),1);
    await page.locator('.reference-details summary').click();assert.match(await page.locator('#referenceNote').textContent(),/2026-10-03/);
    await page.locator('.reference-details summary').click();
    for(const lang of ['fr','en']){
      await page.locator(`[data-lang="${lang}"]`).click();
      for(const width of [1440,768,390,320]){
        await page.setViewportSize({width,height:950});
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`${lang} ${width}`);
        assert.equal(await page.locator('#assetList').evaluate(e=>e.scrollWidth>e.clientWidth),false,`list overflow ${lang} ${width}`);
        assert.equal(await page.evaluate(()=>document.querySelector('#assetList').getBoundingClientRect().bottom<=document.querySelector('.map-section').getBoundingClientRect().bottom),true,`list overlaps following section ${lang} ${width}`);
        await page.screenshot({path:path.join(screenshots,`list-${lang}-${width}.png`)});
      }
    }
    await page.locator('#settingsBtn').click();
    const downloadPromise=page.waitForEvent('download');await page.locator('#exportBtn').click();
    const download=await downloadPromise,exported=JSON.parse(await fs.readFile(await download.path(),'utf8'));
    assert.equal(exported.settings.layout,'list');assert.equal(exported.settings.reference,'screened');
    await page.locator('#importFile').setInputFiles({name:'bad.json',mimeType:'application/json',buffer:Buffer.from('{"version":1,"coins":["../private"]}')});
    await page.waitForFunction(()=>document.getElementById('toast').textContent.includes('Invalid asset'));assert.equal(await page.locator('#watchCount').textContent(),'1');
    await page.locator('#importFile').setInputFiles({name:'valid.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify({version:1,coins:['tether'],settings:{layout:'list',reference:'screened',tf:'7d',filter:'divergence'}}))});
    await page.locator('#confirmImport').click();assert.equal(await page.locator('#watchCount').textContent(),'2');assert.equal(await page.locator('#filterSelect').inputValue(),'all');
    await page.reload();await page.waitForFunction(()=>state.snapshot);assert.equal(await page.locator('#assetList').isVisible(),true);assert.equal(await page.locator('#referenceSelect').inputValue(),'screened');
    for(const lang of ['fr','en']){
      await page.locator('[data-lang="'+lang+'"]').click();
      for(const width of [320,390,768,1440]){
        await page.setViewportSize({width,height:800});
        for(const view of ['rotation','risk','sentiment','journal','research','radar']){
          await page.locator('#analysisOpen').click();
          await page.locator('[data-insight="'+view+'"]').click();
          const dialog=page.locator('#insightDialog');
          await dialog.waitFor();
          if(view==='sentiment'){
            assert.equal(await dialog.locator('.vote-row').count(),5);
            assert.match(await dialog.innerText(),lang==='fr'?/Peur extrême/:/Extreme Fear/);
            assert.match(await dialog.innerText(),/22\/100/);
            assert.match(await dialog.innerText(),/-2 pts/);assert.match(await dialog.innerText(),/\+8 pts/);
            assert.match(await dialog.locator('.vote-row').nth(1).innerText(),/100[,.]00 ?%/);
            assert.match(await dialog.locator('.vote-row').last().innerText(),lang==='fr'?/Indisponible/:/Unavailable/);
            assert.equal(await dialog.locator('.sentiment-index a').getAttribute('href'),'https://alternative.me/crypto/fear-and-greed-index/');
            assert.equal(await dialog.locator('.sentiment-votes a').getAttribute('href'),'https://www.coingecko.com/en/api');
          }
          if(view==='risk'){
            assert.match(await dialog.innerText(),/0[,.]75/);
            await page.locator('#riskPair').selectOption('tether');
            await page.locator('#horizon-90').click();assert.match(await dialog.innerText(),/1[,.]30/);
            await page.locator('#horizon-30').click();
          }
          if(view==='radar'){
            assert.match(await dialog.innerText(),lang==='fr'?/Hausse généralisée/:/Broad advance/);
            assert.match(await dialog.innerText(),lang==='fr'?/Faux départ/:/False start/);
            assert.match(await dialog.innerText(),/1[.,]25%/);
            assert.match(await dialog.innerText(),lang==='fr'?/Rebond confirmé/:/Confirmed rebound/);
            for(const view of ['sectors','breadth','fragility','reliability','briefing','changes','replay','report']){
              await page.locator('#radar-'+view).click();
              assert.ok(await dialog.evaluate(d=>d.scrollWidth<=d.clientWidth),'overflow '+lang+' '+view+' '+width);
              if(view==='sectors'){
                assert.equal(await dialog.locator('.radar-row').count(),7);
                assert.match(await dialog.innerText(),/↑ 6/);
              }
              if(view==='breadth'){
                assert.equal(await dialog.locator('svg circle').count(),25);
                await page.locator('#breadth-2').click();
                await page.locator('#breadth-universe').selectOption('true');
                assert.match(await dialog.locator('.obs-chart').innerText(),/52\/92/);
                await page.locator('#breadth-universe').selectOption('false');
                await page.locator('#breadth-1').click();
              }
              if(view==='fragility'){
                assert.equal(await dialog.locator('.obs-flag').count(),5);
                assert.equal(await dialog.locator('.obs-flag[data-active=true]').count(),3);
              }
              if(view==='reliability'){
                assert.match(await dialog.innerText(),/11\/20/);
                await page.locator('#reliable-regime').selectOption('broad');
                assert.match(await dialog.innerText(),/7\/10 → 4\/10/);
                await page.locator('#reliable-168').click();
                assert.equal(await dialog.locator('.obs-score').count(),0);
                assert.equal(await dialog.locator('.obs-pending').count(),0);
                await page.locator('#reliable-regime').selectOption('all');
                assert.match(await dialog.locator('.obs-pending').innerText(),/UTC/);
                assert.match(await dialog.innerText(),lang==='fr'?/avant l’activation/:/earlier windows/);
                await page.locator('#reliable-24').click();
                await page.locator('#reliable-regime').selectOption('all');
              }
              if(view==='briefing'){
                assert.equal(await page.locator('#alert-limit').inputValue(),'5');
                assert.equal(await page.locator('#alert-risk').isChecked(),true);
              }
              if(view==='changes'){
                assert.match(await dialog.innerText(),/Bitcoin/);
                assert.match(await dialog.innerText(),/0[,.]00%/);
                assert.deepEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem('orbit.visit.v1')).rows.map(r=>r.id)),['bitcoin','tether']);
              }
              if(view==='replay'){
                assert.match(await dialog.innerText(),/past-only/);
                assert.doesNotMatch(await dialog.innerText(),/Test 2/);
                await page.locator('#radar-choice').selectOption('replay/72');
                assert.match(await dialog.innerText(),lang==='fr'?/Aucun relevé sectoriel/:/Sector data unavailable/);
                assert.equal(await dialog.locator('.radar-summary').count(),0);
              }
              if(view==='report'){
                assert.match(await dialog.innerText(),lang==='fr'?/provisoire/:/provisional/);
                await page.locator('#radar-choice').selectOption({index:1});
                assert.match(await dialog.innerText(),lang==='fr'?/80 relevés/:/80 observations/);
                assert.match(page.url(),/#report\/\d{4}-\d{2}-\d{2}$/);
                if(width===390){
                  const download=page.waitForEvent('download');
                  await dialog.locator('.seal-links button').click();
                  const file=await download;
                  assert.ok(file.suggestedFilename().endsWith('-'+lang+'.md'));
                  const content=await fs.readFile(await file.path(),'utf8');
                  assert.ok(content.includes('d'.repeat(64))&&content.includes('https://orbit.l0g.fr/#report/'));
                  assert.ok(!content.includes('tether'));
                }
              }
              if(width===320&&lang==='fr')await dialog.screenshot({path:path.join(screenshots,'radar-'+view+'-fr.png')});
            }
            await page.locator('#radar-radar').click();
          }
          if(view==='research'){
            assert.match(await dialog.locator('.resilience').first().innerText(),/T3/);
            assert.match(await dialog.innerText(),/40\/100/);
            assert.match(await dialog.innerText(),lang==='fr'?/Signal affaibli/:/Weakened/);
            await page.locator('#researchScope').selectOption('us/moderate');
            assert.match(await dialog.innerText(),/16\/20/);
            await page.locator('#researchScope').selectOption('all');
            await page.locator('#horizon-1').click();
            assert.equal(await dialog.locator('.metric-line').count(),0);
            await page.locator('#horizon-24').click();
            await dialog.locator('.seal-links a').first().click();
            await dialog.getByText('d'.repeat(64)).waitFor({timeout:3000});
          }
          if(view==='journal'){
            assert.match(await dialog.innerText(),/80[,.]0%/);
            await page.locator('#horizon-7').click();assert.match(await dialog.innerText(),/11/);
            assert.equal(await dialog.locator('.metric-line').count(),0);
            await page.locator('#horizon-1').click();
          }
          assert.ok(await dialog.evaluate(d=>d.scrollWidth<=d.clientWidth),'overflow '+lang+' '+view+' '+width);
          if(width===320||width===1440)await page.screenshot({path:path.join(screenshots,view+'-'+lang+'-'+width+'.png')});
          await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
        }
      }
    }
    await page.locator('[data-list-asset="bitcoin"]').click();
    await page.locator('#assetTab-market').click();
    assert.match(await page.locator('#assetPane-market').innerText(),/60\.00%/);
    await page.keyboard.press('Escape');
    // Force two exact local thresholds. Preferences and triggers stay off the wire.
    await page.evaluate(()=>{
      const previous=JSON.parse(localStorage.getItem('orbit.visit.v1'));
      previous.rows.forEach(r=>r.price/=1.05);
      previous.context.leaders=['defi'];
      previous.context.alert=false;
      localStorage.setItem('orbit.visit.v1',JSON.stringify(previous));
    });
    await page.reload();await page.waitForFunction(()=>state.snapshot);
    await page.locator('#orbitBrief > a').click();
    await page.locator('#alert-limit').waitFor({timeout:3000});
    assert.equal(await page.locator('.obs-trigger').count(),2,await page.locator('#insightDialog').innerText());
    assert.match(await page.locator('.obs-trigger').first().innerText(),/±5%/);
    assert.match(await page.locator('#orbitBrief').innerText(),/Alerts · 2/);
    await page.locator('#alert-limit').selectOption('10');
    assert.equal(await page.locator('.obs-trigger').count(),0);
    await page.keyboard.press('Escape');
    // Wait for the native dialog close event to remove the deep link before reload.
    await page.waitForFunction(()=>!location.hash&&!document.getElementById('insightDialog').open);
    cold=true;
    await page.reload();await page.waitForFunction(()=>state.snapshot);
    assert.match(await page.locator('#sourceStatus').textContent(),/HTTP 503/);
    await page.locator('[data-tf="24h"]').click();
    assert.equal(await page.locator('.signal-rotations').count(),0);
    await page.locator('#referenceSelect').selectOption('all');
    assert.equal(await page.locator('#panelCount').textContent(),'0');
    assert.match(await page.locator('.signal-rotations').textContent(),/Recovery/);
    await page.locator('[data-list-asset="bitcoin"]').click();
    await page.locator('#assetTab-market').click();
    assert.match(await page.locator('#assetPane-market').innerText(),/HTTP 503/);
    assert.doesNotMatch(await page.locator('#assetPane-market').innerText(),/60\.00%/);
    await page.keyboard.press('Escape');
    for(const lang of ['fr','en']){
      await page.locator('[data-lang="'+lang+'"]').click();
      for(const width of [320,1440]){
        await page.setViewportSize({width,height:800});
        const dialog=page.locator('#insightDialog');
        await page.locator('#analysisOpen').click();
        await page.locator('[data-insight="risk"]').click();
        assert.match(await dialog.innerText(),/-20[,.]0%/);
        assert.doesNotMatch(await dialog.innerText(),/0\/30|N\/A/);
        assert.equal(await dialog.locator('progress').count(),0);
        assert.ok(await dialog.evaluate(d=>d.scrollWidth<=d.clientWidth));
        await dialog.screenshot({path:path.join(screenshots,'cold-risk-'+lang+'-'+width+'.png')});
        await page.keyboard.press('Escape');
        await page.locator('#analysisOpen').click();
        await page.locator('[data-insight="journal"]').click();
        const first=await dialog.locator('.tracking-summary').innerText();
        assert.match(first,/UTC/);assert.match(await dialog.innerText(),/\+4[,.]50%/);
        assert.doesNotMatch(await dialog.innerText(),/0 évalués|0 measured|N\/A/);
        assert.equal(await dialog.locator('.pending-asset').count(),3);
        await page.locator('#horizon-7').click();
        assert.notEqual(await dialog.locator('.tracking-summary').innerText(),first);
        assert.ok(await dialog.evaluate(d=>d.scrollWidth<=d.clientWidth));
        await dialog.screenshot({path:path.join(screenshots,'cold-journal-'+lang+'-'+width+'.png')});
        await page.locator('#horizon-1').click();
        await page.locator('#pending-recovering-test-2').click();
        assert.equal(await page.locator('#assetTitle').innerText(),'Test 2');
        await page.keyboard.press('Escape');await page.keyboard.press('Escape');
      }
    }
    await page.locator('#analysisOpen').click();
    await page.locator('[data-insight="radar"]').click();
    await page.locator('#radar-changes').click();
    await page.locator('#radar-privacy').click();
    await page.reload();await page.waitForFunction(()=>state.snapshot);
    assert.deepEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem('orbit.visit.v1'))),{disabled:true});
    assert.equal(await page.evaluate(()=>localStorage.getItem('orbit.alerts.v1')),null);
    await page.locator('#radar-privacy').click();
    assert.match(await page.locator('#insightDialog').innerText(),/First observation saved/);
    await page.keyboard.press('Escape');
    fail=true;await page.evaluate(()=>refresh());assert.match(await page.locator('#connectionStatus').textContent(),/interrupted/);
    assert.ok(await page.locator('#orbitBrief').isHidden());
    fail=false;stale=true;
    // Reload clears the in-memory previous snapshot so stale source handling is tested directly.
    await page.reload();await page.waitForFunction(()=>state.snapshot);
    assert.equal(await page.evaluate(()=>C.quoteState(state.snapshot,coins()[0]).usable),false);
    assert.equal(await page.locator('#orbitBrief').isVisible(),false);
    assert.equal(await page.locator('.signal-rotations').count(),0);
    assert.match(await page.locator('#assetRows').textContent(),/Unavailable/);
    await page.locator('[data-layout=bubbles]').click();
    await page.locator('.orbit-bubble[data-tone=missing]').first().waitFor();
    assert.equal(await page.locator('.orbit-bubble:not([data-side=unknown]),[data-reversal],[data-signal-ring]').count(),0);
    assert.ok(await page.locator('#bubbleFocus').isHidden());
    await moving(false);
    assert.ok(await page.locator('#bubbleRotations').isHidden());
    assert.ok(await motion.isHidden());
    await page.locator('[data-layout=map]').click();
    await page.locator('.tile-hit').first().waitFor();
    assert.equal(await page.locator('.tile-hit[data-cue],.tile-hit[data-current=true],.tile-signal').count(),0);
    await page.locator('[data-bmode=signals]').click();
    await page.locator('#mapMessage:not([hidden])').waitFor();
    assert.equal(await page.locator('#mapMessageTitle').innerText(),'Signals unavailable');
    await page.locator('[data-layout=list]').click();
    await page.locator('#analysisOpen').click();
    await page.locator('[data-insight="journal"]').click();
    assert.match(await page.locator('#insightContent').innerText(),/tracking unavailable/);await page.keyboard.press('Escape');
    await page.locator('#analysisOpen').click();
    await page.locator('[data-insight="radar"]').click();
    assert.match(await page.locator('#insightContent').innerText(),/Radar data unavailable/);
    await page.keyboard.press('Escape');
    stale=false;await page.evaluate(()=>refresh());assert.equal(await page.evaluate(()=>state.analysis.current),true);
    attention=true;
    await page.goto(origin+'/web/?view=bubbles');
    await page.locator('.orbit-bubble').first().waitFor();
    assert.equal(await page.evaluate(()=>state.view),'market');
    assert.equal(await page.evaluate(()=>JSON.parse(localStorage.getItem('orbit.settings.v2')).layout),'list');
    await page.locator('[data-tf="24h"]').click();
    await page.locator('#filterSelect').selectOption('all');
    for(const [lang,width] of [['fr',320],['en',1440]]){
      await page.setViewportSize({width,height:820});
      await page.locator('[data-lang="'+lang+'"]').click();
      assert.equal(await page.locator('.insight-links button svg[aria-hidden=true]').count(),7);
      const support=page.locator('.project-links .support-link');
      assert.equal(await support.getAttribute('href'),lang==='fr'?'https://l0g.fr/soutenir/':'https://l0g.fr/en/support/');
      assert.equal(await support.getAttribute('aria-label'),lang==='fr'?'Donner sur l0g.fr':'Donate on l0g.fr');
      assert.ok(await support.locator('svg[aria-hidden=true]').isVisible());
      if(width===320){
        assert.ok(await page.locator('#filterSelect').isHidden());
        await page.locator('#mobileFilters').click();
        assert.ok(await page.locator('#sizeSelect').isVisible());
        await page.locator('#mobileFilters').click();
      }
      const marketMode=page.locator('[data-bmode=market]');
      const focusMode=page.locator('[data-bmode=signals]');
      const replayMode=page.locator('[data-bmode=replay]');
      const full=await page.locator('.orbit-bubble').count();
      await focusMode.click();
      assert.equal(await focusMode.getAttribute('aria-pressed'),'true');
      assert.ok(await page.locator('.orbit-bubble').count()<full);
      assert.equal(await page.locator('.orbit-bubble:not([data-cue])').count(),0);
      assert.equal(await page.locator('[data-bubble="test-2"]').getAttribute('data-match'),'aligned');
      await page.locator('[data-bubble="test-2"]').press('Enter');
      await page.locator('#assetDialog[open]').waitFor();
      assert.equal(await page.locator('.bubble-reason b').innerText(),'Convergence');
      assert.match(await page.locator('.bubble-reason span').innerText(),/Reprise|Recovery/);
      await page.keyboard.press('Escape');
      assert.ok(await page.locator('[data-isolate=fresh]').isVisible());
      await page.locator('[data-isolate=aligned]').click();
      assert.equal(await page.locator('.orbit-bubble:not([data-match=aligned])').count(),0);
      await marketMode.click();
      assert.equal(await page.locator('.orbit-bubble').count(),full);
      await replayMode.click();
      assert.ok(await support.isVisible());
      const seek=pos=>page.locator('#replaySeek').evaluate((e,n)=>{e.value=n;e.dispatchEvent(new Event('input'));},pos);
      assert.ok(await page.locator('#replayExit').isVisible());
      assert.equal(await page.locator('#replaySeek').inputValue(),'20');
      assert.equal(await page.locator('#bubbleFields [data-bubble]').count(),3);
      assert.equal(await page.locator('[data-bubble=ethereum] .bubble-name').textContent(),'OLDETH');
      assert.ok(await page.locator('#signalsPanel').isHidden());
      await page.locator('#bubbleBenchmark').click();
      assert.match(await page.locator('#bubbleReadout').innerText(),/Archive.*BTC.*2[.,]10% USD/);
      assert.equal(await page.locator('#assetDialog').isVisible(),false);
      await page.locator('[data-bubble=ethereum]').click();
      assert.match(await page.locator('#bubbleReadout').innerText(),/OLDETH/);
      assert.equal(await page.locator('#assetDialog').isVisible(),false);
      await seek(21);
      assert.ok(await page.locator('#bubbleBenchmark').isHidden());
      assert.ok(await page.locator('.bubble-empty').isVisible());
      assert.equal(await page.locator('.orbit-bubble').count(),0);
      await seek(22);
      assert.equal(await page.locator('[data-bubble=retired-id]').getAttribute('data-side'),'ahead');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await page.locator('#replayRun').click();
      await page.waitForFunction(()=>document.getElementById('replaySeek').value==='23',null,{timeout:4500});
      assert.equal(await page.locator('[data-bubble=retired-id]').getAttribute('data-side'),'behind');
      await page.locator('.cross-trail[data-side=behind][aria-hidden=true]').first().waitFor({state:'attached',timeout:2000});
      await page.locator('#replayExit').click();
      assert.equal(await page.locator('.cross-trail').count(),0);
      assert.equal(await marketMode.getAttribute('aria-pressed'),'true');
      assert.equal(await page.locator('[data-bubble=retired-id]').count(),0);
      const social=page.locator('#bubbleKey [data-isolate=social]');
      await social.waitFor({timeout:4000});
      assert.match(await social.innerText(),lang==='fr'?/Réveil social/:/Social awakening/);
      assert.ok(await page.locator('#bubbleBenchmark.has-attention').isVisible());
      await replayMode.click();
      await page.locator('[data-layout=map]').click();
      await page.locator('[data-tile=bitcoin][data-social]').waitFor();
      assert.equal(await marketMode.getAttribute('aria-pressed'),'true');
      assert.ok(await page.locator('#bubbleReplay').isHidden());
      assert.equal(await page.locator('[data-tile=retired-id]').count(),0);
      await page.locator('[data-layout=bubbles]').click();
      await social.click();
      assert.equal(await page.locator('.orbit-bubble').count(),1);
      const eth=page.locator('[data-bubble=ethereum]');
      assert.match(await eth.getAttribute('aria-label'),/Bluesky/);
      assert.ok(await eth.locator('.bubble-dots').isVisible());
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      await page.locator('[data-layout=map]').click();
      await page.locator('[data-tile=ethereum][data-social]').waitFor();
      assert.equal(await page.locator('.tile-hit').count(),1);
      assert.equal(await social.getAttribute('aria-pressed'),'true');
      assert.match(await page.locator('.tile-hit').getAttribute('aria-label'),/Bluesky/);
      assert.ok(await page.locator('.tile-signal').isVisible());
      await page.locator('[data-layout=bubbles]').click();
      await eth.focus();await page.keyboard.press('Enter');
      assert.match(await page.locator('#assetDialog .social-reading').innerText(),/16/);
      await page.keyboard.press('Escape');
      await social.click();
      await page.locator('#analysisOpen').click();
      await page.locator('[data-insight=sentiment]').click();
      assert.equal(await page.locator('#insightDialog .social-reading').count(),2);
      await page.keyboard.press('Escape');
      await page.locator('#analysisOpen').click();
      await page.locator('[data-insight=research]').click();
      await page.locator('#horizon-24').click();
      assert.match(await page.locator('.social-result').innerText(),/BTC/);
      await page.keyboard.press('Escape');
      await page.locator('[data-tf="7d"]').click();
      assert.equal(await social.count(),0);
      await page.locator('[data-tf="24h"]').click();
    }
    await page.locator('#homeLink').click();
    await page.locator('#pulseGroups [data-group=up]').click();
    await page.locator('#pulseExamples [data-coin=test-2]').click();
    await page.locator('#pulsePlay').click();
    await page.evaluate(()=>render());
    assert.match(await page.locator('#pulsePlay').innerText(),/Pause/);
    await page.locator('#pulseNow').click();
    await page.locator('#pulseSeek').press('ArrowLeft');
    assert.match(await page.locator('#pulseDate').innerText(),/Archive/);
    assert.ok(await page.locator('#pulseAsset').isDisabled());
    await page.locator('#pulseNow').click();
    assert.ok(await page.locator('#pulseAsset').isEnabled());
    await page.locator('#atlasReplay').click();
    assert.ok(await page.locator('#replaySeek').isVisible());
    await page.locator('#replayExit').click();
    fail=true;await page.evaluate(()=>refresh());
    assert.equal(await page.locator('[data-social],.bubble-social').count(),0);
    fail=false;await page.evaluate(()=>refresh());
    await page.locator('[data-layout=map]').click();
    await page.locator('.tile-hit').first().waitFor();
    assert.equal(new URL(page.url()).search,'');
    assert.deepEqual(await context.cookies(),[]);assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
    console.log('PASS: browser FR/EN, 320/390/768/1260/1440/2080, map/signals, bubbles/focus/replay/motion/rotations/BTC/Radar, list/search/sort, reference, filter, keyboard, import/export, persistence, outage and recovery, no third-party calls.');
  }catch(error){if(page)await page.screenshot({path:path.join(screenshots,'failure.png'),fullPage:true});throw error;}
  finally{if(browser)await browser.close();server.kill();await fs.rm(tmp,{recursive:true,force:true});}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
