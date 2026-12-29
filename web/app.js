'use strict';
const C=OrbitCore,$=id=>document.getElementById(id),t=(key,values)=>OrbitI18n.t(key,values);
const ASSET_BASE=new URL('.',document.currentScript.src);
const FAV_KEY='orbit.favs.v1',SETTINGS_KEY='orbit.settings.v2';
function readStorage(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback;}catch{return fallback;}}
const saved=readStorage(FAV_KEY,[]),preferences=readStorage(SETTINGS_KEY,null);
const state={snapshot:null,selected:new Set((Array.isArray(saved)?saved:[]).filter(id=>typeof id==='string'&&C.ID.test(id)&&!C.isXstock({id})).slice(0,50)),
  settings:C.settings(preferences),view:'fav',onboarding:false,picking:false,analysis:null,loading:true,error:false,activeCoin:null,assetTab:'signals'};
const entryView=new URL(location.href).searchParams.get('view');
const faqPage=entryView==='faq';
state.onboarding=state.selected.size===0||entryView==='home'||faqPage;
if(entryView==='bubbles'){
  state.view='market';state.onboarding=false;state.settings.layout='bubbles';
  if(!preferences)state.settings.signalsOpen=false;
}
let busy=false,refreshTimer,toastTimer,manageLimit=80,pendingImport=null,rects=[],canvasFrame=0;
const logos=new Map(),canvas=$('map'),ctx=canvas.getContext('2d');
const locale=()=>OrbitI18n.language==='fr'?'fr-FR':'en-US';
const decimal=(v,digits=2)=>new Intl.NumberFormat(locale(),{minimumFractionDigits:digits,maximumFractionDigits:digits}).format(v);
const pct=v=>v==null?t('Unavailable'):(v>=0?'+':'')+decimal(v,Math.abs(v)>=10?1:2)+'%';
const price=v=>v==null?t('Unavailable'):new Intl.NumberFormat(locale(),{style:'currency',currency:'USD',minimumFractionDigits:0,maximumFractionDigits:v<1?8:v<100?2:0}).format(v);
const big=v=>v==null?t('Unavailable'):new Intl.NumberFormat(locale(),{notation:'compact',maximumFractionDigits:2,style:'currency',currency:'USD'}).format(v);
const date=v=>C.time(v)===null?t('Unknown'):new Date(v).toLocaleString(OrbitI18n.language==='fr'?'fr-FR':'en-GB',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'UTC'})+' UTC';
const age=ms=>ms==null||ms<0?t('Unknown'):ms<60000?t('Just now'):ms<3600000?t('{n}m ago',{n:Math.floor(ms/60000)}):ms<86400000?t('{n}h ago',{n:Math.floor(ms/3600000)}):t('{n}d ago',{n:Math.floor(ms/86400000)});
const periods={'1h':'1-hour','24h':'24-hour','7d':'7-day','30d':'30-day'};
function el(tag,className,content,translate=true){const n=document.createElement(tag);if(className)n.className=className;if(content!==undefined)n.textContent=translate?t(content):content;return n;}
function icon(name){const n=el('img','icon');n.src=new URL('icons/'+name+'.svg',ASSET_BASE).href;n.alt='';return n;}
function coinImage(c){if(!c.has_logo)return el('span','coin-logo');const n=el('img','coin-logo');n.src='./logos/'+encodeURIComponent(c.id)+'.png';n.alt='';n.loading='lazy';n.addEventListener('error',()=>{n.replaceWith(el('span','coin-logo'));},{once:true});return n;}
function button(label,className,handler){const n=el('button',className,label);n.type='button';if(handler)n.addEventListener('click',handler);return n;}
function toast(message){$('toast').textContent=t(message);$('toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').classList.remove('show'),3500);}
function save(){try{localStorage.setItem(FAV_KEY,JSON.stringify([...state.selected]));localStorage.setItem(SETTINGS_KEY,JSON.stringify(state.settings));}catch{toast('Browser storage is unavailable. Export your watchlist to keep it.');}}
function coins(){return state.snapshot?.coins||[];}
function byId(id){return coins().find(c=>c.id===id);}
function sourceCoins(){return state.view==='market'?coins().slice(0,100):[...state.selected].map(byId).filter(Boolean);}
function mapCoins(){return state.onboarding&&!state.selected.size?['bitcoin','ethereum','solana','chainlink','uniswap','aave'].map(byId).filter(Boolean):sourceCoins();}
function currentReturn(c,tf=state.settings.tf){return C.quoteState(state.snapshot,c).usable?c[C.TF[tf]]:null;}
function displayBase(){return state.onboarding?'USD':state.settings.base;}
function displayReturn(c){
  if(displayBase()==='USD')return currentReturn(c);
  const result=eventsFor(c)?.relativeBTC;
  return result?.dated&&C.quoteState(state.snapshot,c).usable?result.value:null;
}
function historical(){
  const data=state.snapshot?.indicators,btc=byId('bitcoin');
  if(!data||!btc||!C.quoteState(state.snapshot,btc).usable||C.time(btc.last_updated)!==C.time(data.observed))return null;
  return data;
}
function measured(c){
  const data=historical();
  return data&&c&&C.quoteState(state.snapshot,c).usable&&c.last_updated&&
    Math.abs(C.time(c.last_updated)-C.time(data.observed))<=60000?data.metrics.get(c.id):null;
}
function eventsFor(c){return state.analysis?.byId.get(c.id);}
function toggleCoin(id){
  if(!C.ID.test(id))return;
  if(state.selected.has(id))state.selected.delete(id);
  else if(state.selected.size<50)state.selected.add(id);
  else {toast('Your watchlist is limited to 50 assets.');return;}
  save();render();renderChoosers();
  if(state.activeCoin===id)renderAsset();
}
function changeSetting(key,value){state.settings=C.settings({...state.settings,[key]:value});save();render();}
const wideBar=matchMedia('(min-width:1260px)'),mobileBar=matchMedia('(max-width:780px)');
function placeInsights(){
  const section=document.querySelector('.map-section'),brief=$('orbitBrief');
  const compact=section.classList.contains('compact-mode');
  if(compact&&section.lastElementChild!==brief)section.append(brief);
  if(!compact&&section.firstElementChild!==brief)section.prepend(brief);
  const strip=section.querySelector('.insight-strip');
  const header=document.querySelector('.app-header'),bar=$('toolbar'),heading=section.querySelector('.map-heading');
  if(compact&&wideBar.matches){
    if(bar.parentElement===header)$('homeLink').after(bar);
  }else if(bar.parentElement!==header)header.append(bar);
  if(compact){
    if(heading.parentElement!==strip)strip.prepend(heading);
  }else if(heading.parentElement!==section)strip.before(heading);
  const breadth=$('breadthSummary');
  if(compact&&mobileBar.matches){
    if(breadth.parentElement!==section)brief.before(breadth);
  }else if(breadth.parentElement!==strip)strip.querySelector('.analysis-nav').before(breadth);
}
wideBar.addEventListener('change',placeInsights);
mobileBar.addEventListener('change',placeInsights);
$('mobileFilters').addEventListener('click',()=>{
  const b=$('mobileFilters');
  const open=b.getAttribute('aria-expanded')!=='true';
  b.setAttribute('aria-expanded',String(open));
  if(open)$('filterSelect').focus();
});
function render(){
  state.analysis=C.analyze(state.snapshot,state.settings.tf,Date.now(),state.settings.reference);
  $('shell').classList.toggle('onboarding',state.onboarding);
  $('shell').classList.toggle('home',state.onboarding&&!state.picking);
  $('welcome').hidden=!state.onboarding||!state.picking;
  const landing=state.onboarding&&!state.picking;
  $('homeIntro').hidden=!landing||faqPage;
  $('homeFaq').hidden=!landing||!faqPage;
  if(landing)OrbitLanding.update(faqPage);else OrbitPulse.stop();
  $('signalsPanel').hidden=state.onboarding||!state.settings.signalsOpen;
  $('workspace').classList.toggle('with-signals',!$('signalsPanel').hidden);
  $('workspace').classList.toggle('with-welcome',state.onboarding&&state.picking);
  $('workspace').classList.toggle('with-home',state.onboarding&&!state.picking);
  $('buildWatchlist').firstChild.textContent=t(state.selected.size?'Open my watchlist':'Build my watchlist')+' ';
  $('watchCount').textContent=state.selected.size;
  document.querySelectorAll('[data-tf]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.tf===state.settings.tf)));
  document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.view===state.view)));
  $('mobileFilters').classList.toggle('configured',state.settings.filter!=='all'||state.settings.metric!=='perf');
  $('filterSelect').value=state.settings.filter;$('sizeSelect').value=state.settings.metric;
  $('patternGroup').label=t('Price × activity · 24H');
  $('rotationGroup').label=t('BTC rotations · 7D');
  for(const option of $('patternGroup').children)option.disabled=state.settings.tf!=='24h';
  $('filterNotice').hidden=state.onboarding||state.settings.tf==='24h';
  $('filterNotice').textContent=t('Price and activity are compared in 24H only.');
  const listMode=!state.onboarding&&state.settings.layout==='list';
  const bubbleMode=!state.onboarding&&state.settings.layout==='bubbles';
  if((entryView==='home'&&!state.onboarding)||(entryView==='bubbles'&&(!bubbleMode||state.view!=='market'))){
    const url=new URL(location.href);
    if(url.searchParams.get('view')===entryView){
      url.searchParams.delete('view');history.replaceState(null,'',url);
    }
  }
  const section=document.querySelector('.map-section');
  section.classList.toggle('list-mode',listMode);
  const compact=!state.onboarding&&!listMode,coins=compact?filteredCoins():[];
  section.classList.toggle('compact-mode',compact);
  section.classList.toggle('bubble-mode',bubbleMode&&coins.length>0);
  placeInsights();
  $('stage').hidden=landing||listMode||(bubbleMode&&coins.length>0);
  $('assetList').hidden=!listMode;$('listTools').hidden=!listMode;
  OrbitBubbles.render(coins);
  $('sizeSelect').closest('label').hidden=listMode;
  document.querySelectorAll('[data-layout]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.layout===state.settings.layout)));
  $('sortSelect').value=state.settings.sort;$('referenceSelect').value=state.settings.reference;
  $('signalsToggle').setAttribute('aria-expanded',String(state.settings.signalsOpen));
  $('signalsToggleLabel').textContent=t(compact?'Thresholds':'Signals');
  $('closeSignals').title=t('Hide signals');
  $('closeSignals').setAttribute('aria-label',$('closeSignals').title);
  $('mapTitle').textContent=t(state.onboarding?(state.selected.size?'Your selection':'Market preview'):state.view==='market'?'Crypto market':'Watchlist');
  const list=mapCoins(),returns=list.filter(c=>displayBase()==='USD'||c.id!=='bitcoin').map(displayReturn).filter(Number.isFinite);
  const missing=state.view==='fav'?state.selected.size-sourceCoins().length:0;
  $('mapSummary').textContent=t(list.length===1?'{n} asset':'{n} assets',{n:list.length})+(missing?t(missing===1?' · 1 unavailable':' · {n} unavailable',{n:missing}):'')+(returns.length?t(' · mean {value}',{value:pct(returns.reduce((a,b)=>a+b,0)/returns.length)})+' '+displayBase():'');
  $('periodCaption').textContent=t('{period} performance · {base}',{period:t(periods[state.settings.tf]),base:displayBase()});
  if(!faqPage){OrbitRadar.visit();OrbitRadar.brief();}
  renderBreadth();
  if($('insightDialog').open)renderInsight();
  renderSources();renderMarketContext();renderSignals();renderAssetList();drawMap();renderSelection();
}
function renderSelection(){
  $('welcomeCount').textContent=t('{n} of 50 selected',{n:state.selected.size});$('manageCount').textContent=t('{n} / 50 selected',{n:state.selected.size});
  $('finishWelcome').disabled=state.selected.size===0;
}
function providerError(status){
  const code=status?.http_status;
  if(code===429)return t('Provider rate limit reached (HTTP 429)');
  if(code===401)return t('Authentication refused (HTTP 401)');
  if(code===403)return t('Provider access refused (HTTP {code})',{code});
  return code?t('Provider error (HTTP {code})',{code}):null;
}
function renderSources(){
  const source=C.sourceState(state.snapshot,'coingecko_markets');
  $('marketAge').textContent=source.usable?t('Received {age}',{age:age(source.age)}):t('Market data: {state} · {age}',{state:t(source.kind),age:age(source.age)});
  $('marketAge').classList.toggle('warning',!source.usable);
  $('marketAge').title=t('Snapshot collected {date}',{date:date(source.stamp)});
  $('connectionStatus').textContent=t(state.error?'Connection interrupted · retrying':state.loading?'Connecting':'Same-origin data');
  const summary=$('marketSummary');summary.replaceChildren();
  const global=C.sourceState(state.snapshot,'coingecko_global').usable?state.snapshot?.global:null;
  if(global?.cap!=null)summary.append(el('span','',t('Crypto {value}',{value:big(global.cap)})));
  if(global?.btc!=null)summary.append(el('span','',t('BTC dominance {value}%',{value:decimal(global.btc,1)})));
  const box=$('sourceStatus');box.replaceChildren();
  for(const [key,name] of [['coingecko_markets','CoinGecko · Crypto'],['alternative_me','Alternative.me · BTC'],['coingecko_votes','CoinGecko · Votes'],['fred','FRED']]){
    const s=C.sourceState(state.snapshot,key),row=el('div','source-row'),heading=el('div','source-heading');
    heading.append(el('b','',name),el('span','source-state '+s.kind,s.kind==='current'?'Collection current':s.kind));
    row.append(heading,el('span','source-time',s.stamp?t('Collected {age}',{age:age(s.age)}):'Collection time unavailable'));
    row.title=t('Collected {date}',{date:date(s.stamp)});
    const status=state.snapshot?.status?.[key],error=providerError(status);
    if(key==='coingecko_markets'&&status?.policy==='demo-250-v1')row.append(el('span','source-observation','Collection every 5 min · up to 250 cryptos'));
    if(!s.usable&&status?.error==='CoinGeckoBudgetExceeded')row.append(el('span','source-observation','Monthly collection budget reached'));
    if(!s.usable&&error)row.append(el('span','source-observation',error));
    if(!s.usable&&status?.attempted_at)row.append(el('span','source-observation',t('Last attempt {date}',{date:date(status.attempted_at)})));
    const retry=status?.retry_at;
    if(!s.usable&&retry)row.append(el('span','source-observation',t('Provider pause · retry after {date}',{date:date(retry)})));
    if(key==='fred'){
      const m=state.snapshot?.macro;
      for(const [k,label] of [['us10y','10Y'],['usd','Broad USD']])if(m?.[k])row.append(el('span','source-observation',t(label)+' '+m[k].value+(k==='us10y'?'%':'')+' · '+t('observed')+' '+(m[k].date||t('unknown'))));
    }
    if(key==='coingecko_votes'){
      const n=Object.keys(C.VOTE_ASSETS).filter(id=>C.currentVote(state.snapshot,id)).length;
      row.append(el('span','source-observation',t('{n}/5 daily vote readings',{n})));
      if(status?.error==='VoteBudgetReserved')row.append(el('span','source-observation','Votes paused to preserve the price feed.'));
    }
    box.append(row);
  }
}
function renderMarketContext(){
  const box=$('marketContext'),m=state.analysis.market;box.replaceChildren();
  const screened=state.settings.reference==='screened';
  $('referenceNote').textContent=t('Partial exclusions reviewed {date}. Unlisted assets are not classified.',{date:C.REFERENCE_REVIEW});
  const sources=$('referenceSources');sources.replaceChildren();
  for(const [group,url] of Object.entries(C.REFERENCE_SOURCES)){
    const link=el('a','',group==='stablecoin'?'CoinGecko stablecoins':'CoinGecko tokenized assets');link.href=url;link.target='_blank';link.rel='noopener noreferrer';sources.append(link);
  }
  const excluded=$('referenceExcluded');excluded.replaceChildren();
  for(const c of coins().filter(c=>C.referenceGroup(c.id)))excluded.append(el('li','',c.name,false));
  const alternative=C.analyze(state.snapshot,state.settings.tf,Date.now(),screened?'all':'screened');
  const full=screened?alternative:state.analysis,filtered=screened?state.analysis:alternative;
  const count=a=>sourceCoins().reduce((n,c)=>n+(a.byId.get(c.id)?.events.length||0),0);
  $('referenceComparison').textContent=full.current&&filtered.current?t('Signals in this selection: all {all}; screened {screened}.',{all:count(full),screened:count(filtered)}):t('Current market data is required.');
  const heading=el('div','context-heading');heading.append(el('h3','','Crypto context'),el('span','',state.settings.tf.toUpperCase()));box.append(heading);
  if(!m.available){box.append(el('p','context-note',state.analysis.current?'Insufficient reference coverage':'Market data is not current'));return;}
  const metrics=el('div','context-metrics');metrics.append(metric('Market median',pct(m.median)),metric('Assets rising',decimal(100*m.up/m.n,1)+'%'));box.append(metrics);
  const bar=el('div','breadth-bar');bar.setAttribute('role','img');bar.setAttribute('aria-label',t('{up} rising, {flat} unchanged, {down} falling',{up:m.up,flat:m.flat,down:m.down}));
  for(const [kind,count] of [['rising',m.up],['flat',m.flat],['falling',m.down]]){const part=el('span',kind);part.style.width=(100*count/m.n)+'%';bar.append(part);}
  box.append(bar,el('p','context-note',t(screened?'{n} / {total} reference assets · exclusions: {excluded}':'{n} / {total} assets · stablecoins included',{n:m.n,total:m.total,excluded:m.excluded})));
  const quality=el('p','context-quality'+(m.dated<m.n?' limited':''),t('{dated} / {n} observation times supplied',{dated:m.dated,n:m.n}));
  quality.title=t('Collection time does not establish when a provider observed a price.');box.append(quality);
}
function renderSignals(){
  const list=sourceCoins(),analysis=state.analysis,items=[];
  for(const c of list)for(const event of eventsFor(c)?.events||[])items.push({c,event});
  items.sort((a,b)=>b.event.score-a.event.score||a.c.id.localeCompare(b.c.id));
  $('signalCount').textContent=items.length;$('panelCount').textContent=items.length;
  $('signalsPanel').querySelector('.eyebrow').textContent=t(state.view==='market'?'In the top 100':'In your watchlist');
  $('signalsTitle').firstChild.textContent=t(state.settings.layout==='list'?'Signals':'Thresholds')+' ';
  $('signalContext').textContent=t('{period} · {n} reference assets',{period:t(periods[state.settings.tf]),n:analysis.price.n})+' · USD';
  const container=$('signalList'),focused=container.contains(document.activeElement)?document.activeElement.dataset.signal:null;container.replaceChildren();
  if(!items.length){
    let title=state.settings.tf==='24h'?'No price or activity anomaly':'No price anomaly',body='No thresholds crossed in this selection.';
    if(!state.snapshot){title='Waiting for market data';body='Signals will appear after a valid snapshot arrives.';}
    else if(!analysis.current){title='Signals paused';body='Current market data is required.';}
    else if(!list.length){title='Your signals start here';body='Choose the assets you want to follow.';}
    else if(!list.some(c=>eventsFor(c)?.available)){title='Signals unavailable';body='The selected period needs valid returns and at least 20 reference assets.';}
    container.append(el('h3','empty-title',title),el('p','empty-description',body));
    if(analysis.current)rotationContext(container,list);
  }
  for(const {c,event} of items){
    const row=button('', 'signal-item '+event.kind,()=>openAsset(c.id));
    row.dataset.signal=c.id+'-'+event.kind;
    const top=el('span','signal-item-top');top.append(coinImage(c),el('b','',c.name,false),el('span',c[C.TF[state.settings.tf]]>=0?'up':'down',pct(c[C.TF[state.settings.tf]])));
    const reading=signalReading(c,event.kind),label=el('span','signal-label-row');
    label.append(el('strong','signal-label',event.label),el('b','signal-score',decimal(reading.value)));
    row.append(top,label,signalGauge(reading,true),el('span','signal-meta',event.kind==='divergence'?patternDetail(eventsFor(c)):t('{period} z-score · threshold {threshold}',{period:t(state.settings.tf.toUpperCase()),threshold:event.kind==='price'?'|z| > 2':'> 2'})));
    row.title='CoinGecko · '+t('Collected {date}',{date:date(C.sourceState(state.snapshot,'coingecko_markets').stamp)});
    container.append(row);
  }
  if(items.length&&list.some(c=>!eventsFor(c)?.available))container.append(el('p','empty-description','Some assets have insufficient or stale data.'));
  if(state.settings.tf!=='24h')container.append(el('p','empty-description','Price anomalies only. Activity comparisons are available in 24H.'));
  if(focused)container.querySelector(`[data-signal="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
}
function filteredCoins(){return mapCoins().filter(c=>{
  if(state.onboarding)return true;
  const p=displayReturn(c),r=eventsFor(c);
  if(Object.hasOwn(C.ROTATIONS,state.settings.filter))return (state.settings.reference==='all'||!C.referenceGroup(c.id))&&r?.rotation?.phase===state.settings.filter;
  if(Object.hasOwn(C.PATTERNS,state.settings.filter))return r?.events.some(e=>e.pattern===state.settings.filter);
  return state.settings.filter==='all'||state.settings.filter==='gainers'&&p!=null&&p>0||state.settings.filter==='losers'&&p!=null&&p<0||state.settings.filter==='divergence'&&r?.divergence!=null||state.settings.filter==='anomaly'&&r?.events.some(e=>e.kind!=='divergence');
});}
function renderAssetList(){
  if($('assetList').hidden)return;
  const rows=$('assetRows'),focused=rows.contains(document.activeElement)?document.activeElement.dataset.listAsset:null,scroll=$('assetList').scrollTop;
  const query=C.text($('assetSearch').value,80).toLocaleLowerCase(locale());
  const list=C.sortedCoins(filteredCoins().filter(c=>(c.name+' '+c.symbol).toLocaleLowerCase(locale()).includes(query)),state.settings.sort,state.analysis,state.settings.tf,c=>C.quoteState(state.snapshot,c).usable,locale(),displayBase());
  rows.replaceChildren();$('listEmpty').hidden=list.length>0;$('returnColumn').textContent=t(state.settings.tf.toUpperCase())+' · '+displayBase();
  for(const c of list){
    const row=el('tr'),identity=el('td','list-identity'),open=button('','asset-row-button',()=>openAsset(c.id));open.dataset.listAsset=c.id;
    const name=el('span','list-name');name.append(el('b','',c.symbol.toUpperCase(),false),el('span','',c.name,false));open.append(coinImage(c),name);identity.append(open);
    const live=C.quoteState(state.snapshot,c).usable,p=displayReturn(c),events=eventsFor(c),details=el('span','list-mobile-meta');
    if(events?.rotation)name.append(el('small','phase '+events.rotation.phase,C.ROTATIONS[events.rotation.phase]));
    details.textContent=t('Price {price} · Cap {cap} · Vol {volume}',{price:price(live?c.current_price:null),cap:big(live?c.market_cap:null),volume:big(live?c.total_volume:null)});identity.append(details);
    row.append(identity,el('td','list-price',price(live?c.current_price:null)),el('td',p==null?'muted':p>=0?'up':'down',pct(p)),el('td','list-cap',big(live?c.market_cap:null)),el('td','list-volume',big(live?c.total_volume:null)));
    const signal=el('td','list-signal'),number=events?.available?events.events.length:null;
    const badge=el('span',number?'signal-badge':'muted',number===null?(events?.reason==='Excluded from this statistical reference'?'Excluded':'Unavailable'):number?t(number===1?'{n} signal':'{n} signals',{n:number}):'None');
    badge.title=events?.available?events.events.map(e=>t(e.label)).join(' · '):t(events?.reason||'Signals unavailable');signal.append(badge);row.append(signal);rows.append(row);
  }
  if(focused)rows.querySelector(`[data-list-asset="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
  $('assetList').scrollTop=scroll;
}
function drawMap(){cancelAnimationFrame(canvasFrame);canvasFrame=requestAnimationFrame(paintMap);}
function paintMap(){
  if($('stage').hidden){
    if(rects.length){rects=[];$('tileButtons').replaceChildren();hideTooltip();}
    return;
  }
  const stage=$('stage'),selection=OrbitBubbles.mapSelection();
  const list=selection??filteredCoins().map(coin=>({coin}));
  stage.style.setProperty('--tile-count',list.length);
  const w=stage.clientWidth,h=stage.clientHeight,dpr=Math.min(devicePixelRatio||1,2);
  if(w<=0||h<=0)return;
  canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
  const max=Math.max(1,...list.map(({coin})=>Math.abs(displayReturn(coin)||0)));
  // Keep selection order stable. Only areas change with the chosen metric.
  rects=C.squarify(list.map(item=>{
    const c=item.coin;
    return {id:c.id,coin:c,item:selection?item:null,value:!C.quoteState(state.snapshot,c).usable?1:state.settings.metric==='perf'?.12+.88*Math.abs(displayReturn(c)||0)/max:Math.max(1,c[state.settings.metric]||1)};
  }),{x:0,y:0,w,h});
  const hits=$('tileButtons'),active=document.activeElement?.dataset?.tile,focused=rects.some(r=>r.id===active)?active:null;
  hideTooltip();hits.replaceChildren();$('mapMessage').hidden=!!list.length;
  if(!list.length){
    let title='A little more focus.',body='Your chosen assets will appear here.';
    if(!state.snapshot){title=state.error?'Market data unavailable':'Loading market data';body=state.error?'We will retry automatically. Your watchlist is kept.':'';}
    else if(selection){
      title=state.error||!state.analysis.current?'Signals unavailable':'No active signal in this selection.';
      body='';
    }
    else if(state.settings.filter!=='all'&&sourceCoins().length){title='No matching assets';body='Nothing in this selection matches the current filter.';}
    else if(state.selected.size){title='Selected assets unavailable';body='Your selection is kept until these assets return to the feed.';}
    $('mapMessageTitle').textContent=t(title);$('mapMessageBody').textContent=t(body);$('resetFilter').hidden=!selection&&state.settings.filter==='all';
  }
  for(const r of rects){
    const b=button('', 'tile-hit',()=>openAsset(r.id));b.dataset.tile=r.id;b.tabIndex=(focused?r.id===focused:r===rects[0])?0:-1;
    if(r.item)r.description=OrbitBubbles.describe(b,r.item);
    else{
      const p=displayReturn(r.coin),events=eventsFor(r.coin)?.events||[];
      b.setAttribute('aria-label',r.coin.name+', '+pct(p)+' '+displayBase()+', '+t(state.settings.tf.toUpperCase())+(events.length?', '+events.map(e=>t(e.label)).join(', '):''));
      b.dataset.current=String(p!=null);
    }
    paintTile(r,b);
    b.style.left=r.x+'px';b.style.top=r.y+'px';b.style.width=r.w+'px';b.style.height=r.h+'px';
    b.addEventListener('pointerenter',()=>showTooltip(r));b.addEventListener('pointerleave',hideTooltip);b.addEventListener('focus',()=>showTooltip(r));b.addEventListener('blur',hideTooltip);
    b.addEventListener('keydown',e=>{const delta={ArrowRight:1,ArrowDown:1,ArrowLeft:-1,ArrowUp:-1}[e.key];if(delta){e.preventDefault();const buttons=[...hits.children],index=buttons.indexOf(b),next=buttons[(index+delta+buttons.length)%buttons.length];b.tabIndex=-1;next.tabIndex=0;next.focus();}});
    hits.append(b);
  }
  if(focused)hits.querySelector(`[data-tile="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
}
function logo(c){
  if(!c.has_logo)return null;
  const entry=logos.get(c.id);
  if(entry)return entry.ok?entry.img:null;
  const img=new Image(),item={img,ok:false};logos.set(c.id,item);
  img.onload=()=>{item.ok=true;drawMap();};img.onerror=()=>{item.ok=false;};img.src='./logos/'+encodeURIComponent(c.id)+'.png';return null;
}
function tileSignal(b,item,w,h){
  if((!item.cue&&!item.benchmarkSocial)||w<34||h<52)return 0;
  const large=h>=88&&w>=104;
  const badge=el('span',large?'tile-signal':'tile-signal small');
  badge.setAttribute('aria-hidden','true');
  const glyph=item.benchmarkSocial?'◌':item.aligned?'◎':item.split?'⇄':({recovering:'↗',fading:'↘',confirmed:'✓',failed:'×',weakening:'↓',anomaly:'!',social:'◌'})[item.cue]||'≋';
  badge.append(el('b','',glyph,false));
  const add=(icon,style)=>{
    if(w>=(large?28:18)+(badge.childElementCount+1)*(large?21:16))badge.append(el('b',style,icon,false));
  };
  if(item.reversal==='failed'&&glyph!=='×')add('×','tile-failed');
  if(item.reversal==='confirmed'&&glyph!=='✓')add('✓','tile-confirmed');
  if(item.reversal==='weakening'&&glyph!=='↓')add('↓','tile-weakening');
  if(item.fresh)add('✦','tile-new');
  if(item.social&&item.cue!=='social')add('◌','tile-social');
  if(large){
    const text=item.benchmarkSocial?'Bluesky':OrbitBubbles.caption(item);
    ctx.font='700 13px system-ui';
    if(ctx.measureText(text).width+32+badge.childElementCount*21<=w)badge.firstChild.after(el('span','',text,false));
  }
  b.append(badge);
  return large?32:22;
}
function paintTile(r,b){
  const x=r.x+2,y=r.y+2,w=Math.max(0,r.w-4),h=Math.max(0,r.h-4);
  if(w<1||h<1)return;
  const c=r.coin,p=displayReturn(c),result=r.item?null:eventsFor(c),strength=Math.min(Math.abs(p||0)/12,1);
  ctx.save();ctx.beginPath();ctx.roundRect(x,y,w,h,Math.min(6,w/2,h/2));ctx.clip();
  ctx.fillStyle=!p?'#24282c':p>0?`hsl(154 40% ${23+strength*13}%)`:`hsl(354 39% ${25+strength*13}%)`;ctx.fillRect(x,y,w,h);
  if(result?.events.length){ctx.strokeStyle=result.divergence!=null?'#85d8ed':'#f7d877';ctx.lineWidth=4;ctx.strokeRect(x+1,y+1,w-2,h-2);}
  const badge=r.item?tileSignal(b,r.item,w,h):result?.events.length&&Math.min(w,h)>76?22:0;
  const room=h-badge,short=Math.min(w,room);
  // Keep the ticker when a dense map cannot fit the logo and both labels.
  const text=p==null?t('Unavailable'):OrbitBubbles.percent(p);
  const symbol=c.symbol.toUpperCase();
  if(room<40&&room>=18&&w>=100){
    ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillStyle='#fff';
    ctx.font='700 '+Math.min(15,room*.48)+'px system-ui';
    ctx.fillText(symbol+'  '+text,x+w/2,y+badge+room/2,w-12);
    ctx.restore();return;
  }
  const img=room>=68&&w>=50?logo(c):null;
  const symbolSize=Math.max(short<42?10:12,Math.min(26,Math.round(short*.085)));
  const symbolHeight=short>=12?symbolSize+5:0;
  const content=C.tileContent(w,Math.max(0,room-symbolHeight),!!img);
  let fs=img?Math.max(10,content.font):content.font;
  ctx.font=`650 ${fs}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;
  const measured=ctx.measureText(text).width;if(measured>w-content.pad*2)fs*=Math.max(0,w-content.pad*2)/measured;
  if(fs<8)fs=0;
  const block=content.logo+(img?content.gap:0)+fs+symbolHeight,top=y+badge+(room-block)/2;
  if(img&&content.logo>8){ctx.save();ctx.beginPath();ctx.arc(x+w/2,top+content.logo/2,content.logo/2,0,Math.PI*2);ctx.clip();ctx.drawImage(img,x+(w-content.logo)/2,top,content.logo,content.logo);ctx.restore();}
  ctx.textAlign='center';ctx.textBaseline='top';
  if(fs){ctx.font=`650 ${fs}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;ctx.fillStyle='#fff';ctx.fillText(text,x+w/2,top+content.logo+(img?content.gap:0));}
  if(symbolHeight){ctx.font='700 '+symbolSize+'px system-ui';ctx.fillStyle='#e5f2ec';ctx.fillText(symbol,x+w/2,top+block-symbolHeight+3,w-Math.min(12,w*.2));}
  if(badge&&!r.item){ctx.font='600 10px system-ui';ctx.textAlign='left';ctx.textBaseline='top';ctx.fillStyle=result.divergence!=null?'#b9edfa':'#fff0b3';ctx.fillText(t(result.divergence!=null?'Price × activity':'ANOMALY'),x+10,y+8,w-20);}
  ctx.restore();
}
function showTooltip(r){
  const node=$('tileTooltip'),result=eventsFor(r.coin),parts=[r.coin.name,pct(currentReturn(r.coin))+' USD'];
  if(result?.relativeBTC.dated)parts.push(pct(result.relativeBTC.value)+' BTC');
  if(result?.rotation)parts.push(t(C.ROTATIONS[result.rotation.phase]));
  node.textContent=r.description||parts.join(' · ');node.hidden=false;
  node.style.left=Math.max(8,Math.min(r.x+8,$('stage').clientWidth-node.offsetWidth-8))+'px';
  node.style.top=Math.max(8,Math.min(r.y+8,$('stage').clientHeight-node.offsetHeight-8))+'px';
}
function hideTooltip(){$('tileTooltip').hidden=true;}
function renderChoosers(){
  renderChoices('welcomeResults',$('welcomeSearch').value,12,false);renderChoices('manageResults',$('manageSearch').value,manageLimit,$('selectedOnly').checked);renderSelection();
}
function renderChoices(target,query,limit,onlySelected){
  const container=$(target),focused=container.contains(document.activeElement)?document.activeElement.dataset.coin:null;
  const q=C.text(query,80).toLowerCase();
  const base=onlySelected?[...state.selected].map(id=>byId(id)||{id,name:id,symbol:'unavailable',current_price:null,has_logo:false}):coins();
  const matching=base.filter(c=>(!q||c.name.toLowerCase().includes(q)||c.symbol.toLowerCase().includes(q)||c.id===q));
  container.replaceChildren();
  for(const c of matching.slice(0,limit)){
    const selected=state.selected.has(c.id),row=button('', 'coin-choice',()=>toggleCoin(c.id));row.dataset.coin=c.id;row.setAttribute('aria-pressed',String(selected));
    const identity=el('span','coin-identity');identity.append(el('b','',c.name,false),el('small','',c.symbol.toUpperCase(),false));
    const live=C.quoteState(state.snapshot,c).usable,value=currentReturn(c);
    const values=el('span','coin-values');values.append(el('span','',price(live?c.current_price:null)));
    values.append(el('small',value==null?'muted':value>=0?'up':'down',pct(value)));
    row.append(coinImage(c),identity,values,icon(selected?'check':'plus'));row.setAttribute('aria-label',t(selected?'Remove {name}':'Add {name}',{name:c.name}));container.append(row);
  }
  if(!matching.length)container.append(el('p','empty-description',state.loading?'Loading assets...':!state.snapshot?'Market data is unavailable.':onlySelected?'No selected assets match.':'No matching asset in the current feed.'));
  if(target==='manageResults')$('moreCoins').hidden=matching.length<=limit;
  if(focused)container.querySelector(`[data-coin="${CSS.escape(focused)}"]`)?.focus({preventScroll:true});
}
function openDialog(id){const d=$(id);d._opener=document.activeElement;if(!d.open)d.showModal();}
function openAsset(id){const c=byId(id);if(!c)return;hideTooltip();state.activeCoin=id;state.assetTab='signals';renderAsset();openDialog('assetDialog');$('assetDialog').scrollTop=0;}
function metric(label,value){const n=el('div','detail-metric');n.append(el('span','',label),el('b','',value));return n;}
function signalReading(c,kind){
  const result=eventsFor(c),event=result?.events.find(e=>e.kind===kind);
  const value=kind==='price'?result?.priceZ:kind==='activity'?result?.activityZ:
    Number.isFinite(result?.priceZ)&&Number.isFinite(result?.activityZ)?result.priceZ-result.activityZ:null;
  return {kind,value:Number.isFinite(value)?value:null,active:!!event,threshold:kind==='divergence'?null:2,
    label:{price:'Price anomaly',activity:'Turnover anomaly',divergence:'Price × activity'}[kind],
    status:event?.label||(!result?.available?result?.reason||'Signals unavailable':kind!=='price'&&state.settings.tf!=='24h'?'24H only':!Number.isFinite(value)?'Insufficient activity data':kind==='divergence'?'No matching pattern':'Within threshold')};
}
function patternDetail(result){return t('Price z {p} · Activity z {a}',{p:decimal(result.priceZ),a:decimal(result.activityZ)});}
function signalGauge(reading,compact=false){
  const {kind,value,threshold,active,label}=reading,extent=Math.max(4,Math.ceil(Math.abs(value||0)));
  const gauge=el('div','signal-gauge '+kind+(active?' is-active':'')+(value===null?' is-unavailable':'')+(compact?' compact':''));
  gauge.setAttribute('role','img');
  gauge.setAttribute('aria-label',value===null?t(label)+': '+t(reading.status):threshold===null?t('Signed z-score gap')+' '+decimal(value)+' · '+t(reading.status):t('{label}: {value} {unit}. Threshold {rule} {threshold}',{label:t(label),value:decimal(value),unit:t('z-score'),rule:t(kind==='activity'?'above':'absolute value above'),threshold:decimal(threshold,0)}));
  const track=el('span','gauge-track');track.setAttribute('aria-hidden','true');
  if(value!==null){
    const position=v=>(v+extent)/(2*extent)*100;
    if(threshold!==null){
      const band=el('span','gauge-band');band.style.left=(kind==='activity'?0:position(-threshold))+'%';band.style.right=(100-position(threshold))+'%';track.append(band);
      for(const boundary of kind==='activity'?[threshold]:[-threshold,threshold]){const tick=el('span','gauge-threshold');tick.style.left=position(boundary)+'%';track.append(tick);}
    }
    const zero=el('span','gauge-zero');track.append(zero);
    const fill=el('span','gauge-fill');fill.style.left=Math.min(50,position(value))+'%';fill.style.width=Math.abs(position(value)-50)+'%';track.append(fill);
    const marker=el('span','gauge-marker');marker.style.left=position(value)+'%';track.append(marker);
  }
  gauge.append(track);
  if(!compact){const scale=el('span','gauge-scale');scale.setAttribute('aria-hidden','true');scale.append(el('span','',value===null?'':String(-extent)),el('span','',value===null?'Unavailable':threshold===null?'Signed z-score gap':(kind==='activity'?'z > ':'|z| > ')+decimal(threshold,0)),el('span','',value===null?'':'+'+extent));gauge.append(scale);}
  return gauge;
}
function renderAssetSignals(c){
  const result=eventsFor(c),section=el('section','asset-signals'),summary=el('div','signal-summary');
  summary.append(el('h3','',result?.available?(result.events.length?t(result.events.length>1?'{n} signals detected':'{n} signal detected',{n:result.events.length}):'No thresholds crossed'):'Signals unavailable'),el('span','',state.settings.tf.toUpperCase()));
  const detail=OrbitBubbles.detail(c.id);
  if(detail){
    const reason=el('div','bubble-reason');
    reason.append(el('b','',detail.label,false),el('span','',detail.reasons.join(' · '),false));
    section.append(reason);
  }
  section.append(summary);
  const attention=socialSignal(c);
  if(attention)section.append(el('p','social-reading','Bluesky · '+socialLabel(attention),false));
  const comparisons=el('div','asset-comparisons'),relative=result?.relativeBTC;
  for(const [key,label,value] of [['btc','vs BTC',relative?.value],['median','vs market median',result?.medianGap]]){
    const item=metric(label,Number.isFinite(value)?key==='btc'?pct(value):(value>=0?'+':'')+decimal(value)+' '+t('pp'):'N/A');item.dataset.comparison=key;
    item.title=t(key==='btc'?(relative?.reason||'Relative return, not a percentage-point difference.'):'Difference from the market median, in percentage points.');
    const number=item.querySelector('b');if(Number.isFinite(value))number.classList.add(value>0?'up':value<0?'down':'muted');comparisons.append(item);
  }
  section.append(comparisons);
  const dated=result?.observation==='current',unknownBTC=Number.isFinite(relative?.value)&&!relative.dated;
  const qualityText=!state.analysis.current?'Market data is not current':dated?(unknownBTC?'Bitcoin observation time unknown':'Dated asset price'):result?.observation==='unknown'?'Collection only · observation time unknown':result?.reason||'Price observation time unavailable';
  const observationLabel=el('p','comparison-quality'+(!state.analysis.current||!dated||unknownBTC?' limited':''),qualityText);
  observationLabel.title=t('Collection time does not establish when a provider observed a price.');section.append(observationLabel);
  for(const kind of ['price','activity','divergence']){
    const reading=signalReading(c,kind),row=el('div','signal-reading '+kind+(reading.active?' is-active':''));row.dataset.reading=kind;
    const heading=el('div','reading-heading'),copy=el('div'),value=el('div','reading-value');
    copy.append(el('h4','',reading.label),el('p','',reading.status));
    value.append(el('b','',reading.value===null?'N/A':(reading.value>=0?'+':'')+decimal(reading.value)),el('span','',kind==='divergence'?'z gap':'z-score'));
    heading.append(copy,value);row.append(heading,signalGauge(reading));section.append(row);
  }
  section.append(assetHistory(c,result));
  const foot=el('div','signal-footnote');
  if(c.last_updated)foot.append(el('p','observation-quality',t('Price observed {date}',{date:date(c.last_updated)})));
  if(relative?.reason)foot.append(el('p','',t('vs BTC')+': '+t(relative.reason)));
  foot.append(el('p','',t('{price} price / {activity} activity peers · CoinGecko',{price:state.analysis.price.n,activity:state.analysis.activity.n})),el('p','',t('Collected {date}',{date:date(C.sourceState(state.snapshot,'coingecko_markets').stamp)})),el('p','', 'Snapshot comparisons, not independent confirmations or forecasts.'));
  const method=button('Methodology','text-button',()=>openDialog('methodDialog'));method.id='assetMethod';foot.append(method);section.append(foot);
  return section;
}
function selectAssetTab(tab,focus=false){
  state.assetTab=tab;
  for(const id of ['signals','market']){
    const selected=tab===id,b=$('assetTab-'+id);if(!b)continue;b.setAttribute('aria-selected',String(selected));b.tabIndex=selected?0:-1;
    $('assetPane-'+id).hidden=!selected;
  }
  $('assetDialog').scrollTop=0;
  if(focus)$('assetTab-'+tab)?.focus({preventScroll:true});
  const chart=$('assetPane-market').querySelector('.spark'),c=byId(state.activeCoin);
  if(tab==='market'&&chart&&c)requestAnimationFrame(()=>drawSpark(chart,c.spark));
}
function renderAsset(){
  const restoreFocus=$('assetContent').contains(document.activeElement)?document.activeElement.id:null;
  const scrollTop=$('assetDialog').scrollTop;
  const c=byId(state.activeCoin);if(!c){$('assetContent').replaceChildren(el('p','', 'This asset is no longer in the current snapshot.'));return;}
  const identity=$('assetIdentity');identity.replaceChildren(coinImage(c));const name=el('div');name.append(el('h2','',c.name,false),el('span','muted',c.symbol.toUpperCase(),false));name.querySelector('h2').id='assetTitle';identity.append(name);
  const body=$('assetContent');body.replaceChildren();
  const live=C.quoteState(state.snapshot,c).usable,value=currentReturn(c);
  const head=el('div','asset-price'),quote=el('div','asset-quote');quote.append(el('b','',price(live?c.current_price:null)),el('span',value==null?'muted':value>=0?'up':'down',pct(value)+' USD · '+t(state.settings.tf.toUpperCase())));
  const fav=button('','icon-button',()=>toggleCoin(c.id));fav.id='assetFavorite';fav.title=t(state.selected.has(c.id)?'Remove from watchlist':'Add to watchlist');fav.setAttribute('aria-label',fav.title);fav.setAttribute('aria-pressed',String(state.selected.has(c.id)));fav.append(icon('star'));head.append(quote,fav);body.append(head);
  const tabs=el('div','asset-tabs');tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',t('Asset details'));
  for(const [id,label] of [['signals','Signals'],['market','Market data']]){
    const tab=button(label,'',()=>selectAssetTab(id));tab.id='assetTab-'+id;tab.setAttribute('role','tab');tab.setAttribute('aria-controls','assetPane-'+id);
    tab.addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();selectAssetTab(e.key==='Home'?'signals':e.key==='End'?'market':state.assetTab==='signals'?'market':'signals',true);}});
    tabs.append(tab);
  }
  body.append(tabs);
  const signals=renderAssetSignals(c),market=el('section','asset-market');
  for(const [id,pane] of [['signals',signals],['market',market]]){pane.id='assetPane-'+id;pane.setAttribute('role','tabpanel');pane.setAttribute('aria-labelledby','assetTab-'+id);pane.tabIndex=0;body.append(pane);}
  market.append(el('p','detail-date',(c.last_updated?t('Price observed {date}',{date:date(c.last_updated)}):t('Price observation time unavailable'))+t(' · snapshot collected {date}',{date:date(C.sourceState(state.snapshot,'coingecko_markets').stamp)})));
  if(live&&c.spark.length>1){const chart=el('canvas','spark');chart.setAttribute('role','img');chart.setAttribute('aria-label',t('7-day price history'));market.append(chart,el('p','detail-date','7-day price history · CoinGecko'));}
  const performance=el('div','detail-grid');for(const tf of Object.keys(C.TF))performance.append(metric(tf.toUpperCase(),pct(currentReturn(c,tf))));market.append(performance);
  if(c.id==='bitcoin')renderBitcoinIndex(market);
  if(Object.hasOwn(C.VOTE_ASSETS,c.id))renderVotes(market,c.id);
  const metrics=el('div','detail-grid');metrics.append(metric('Market cap',big(live?c.market_cap:null)),metric('24H volume',big(live?c.total_volume:null)),metric('All-time high',price(live?c.ath:null)),metric('Circulating supply',!live||c.circulating_supply==null?'Unavailable':new Intl.NumberFormat(locale(),{notation:'compact'}).format(c.circulating_supply)));market.append(metrics);
  const link=el('a','external-link','View on CoinGecko');link.id='assetExternalLink';link.href='https://www.coingecko.com/en/coins/'+encodeURIComponent(c.id);link.target='_blank';link.rel='noopener noreferrer';link.append(icon('external-link'));market.append(link);
  selectAssetTab(state.assetTab);$('assetDialog').scrollTop=scrollTop;
  if(restoreFocus)$(restoreFocus)?.focus({preventScroll:true});
}
function drawSpark(cnv,points){const w=cnv.clientWidth,h=96,dpr=Math.min(devicePixelRatio||1,2);cnv.width=w*dpr;cnv.height=h*dpr;const x=cnv.getContext('2d');x.scale(dpr,dpr);const min=Math.min(...points),max=Math.max(...points),range=max-min||1;x.beginPath();points.forEach((p,i)=>{const a=i/(points.length-1)*(w-8)+4,b=h-8-(p-min)/range*(h-16);i?x.lineTo(a,b):x.moveTo(a,b);});x.strokeStyle=points.at(-1)>=points[0]?'#7cdeb1':'#ff9da6';x.lineWidth=2;x.stroke();}
async function refresh(){
  if(busy||document.hidden)return;
  busy=true;const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),12000);
  try{
    const response=await fetch('./data.json',{headers:{Accept:'application/json'},signal:controller.signal});
    if(!response.ok)throw new Error('Snapshot unavailable');
    const raw=await response.text();if(raw.length>6000000)throw new Error('Snapshot too large');
    const snapshot=C.normalizeSnapshot(JSON.parse(raw));
    if(state.snapshot&&C.time(snapshot.snapshot)<C.time(state.snapshot.snapshot))throw new Error('Older snapshot');
    const changed=state.snapshot?.snapshot!==snapshot.snapshot;
    state.snapshot=snapshot;state.error=false;
    if(changed)for(const [id,entry]of logos)if(!entry.ok)logos.delete(id);
  }catch{state.error=true;}finally{
    clearTimeout(timeout);busy=false;state.loading=false;render();renderChoosers();if($('assetDialog').open)renderAsset();
    clearTimeout(refreshTimer);refreshTimer=setTimeout(refresh,30000+Math.random()*15000);
  }
}
function prepareImport(){const file=$('importFile').files[0];if(!file)return;if(file.size>16384){toast('Watchlist files must be smaller than 16 KB.');return;}
  file.text().then(raw=>{pendingImport=C.importWatchlist(raw);$('importSummary').textContent=t('{n} assets in this file. Display preferences will also be restored.',{n:pendingImport.coins.length});updateImportPreview();openDialog('importDialog');}).catch(e=>toast(e.message)).finally(()=>$('importFile').value='');
}
function updateImportPreview(){
  if(!pendingImport)return;
  try{const ids=C.mergeWatchlist([...state.selected],pendingImport.coins,document.querySelector('[name="importMode"]:checked').value==='replace');const unknown=ids.filter(id=>!byId(id)).length;$('importWarning').textContent=t('{n} assets after import',{n:ids.length})+(unknown?t(' · {n} currently unavailable; identifiers will be kept.',{n:unknown}):'.');$('confirmImport').disabled=false;}catch(e){$('importWarning').textContent=t(e.message);$('confirmImport').disabled=true;}
}
document.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',()=>b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(d=>{d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();}});d.addEventListener('close',()=>{if(d.id==='assetDialog')state.activeCoin=null;const opener=d._opener;if(opener?.isConnected)opener.focus();else if(opener?.id)$(opener.id)?.focus();else if(opener?.dataset.bubble)$('bubbleView').querySelector(`[data-bubble="${CSS.escape(opener.dataset.bubble)}"]`)?.focus();else if(opener?.dataset.tile)$('tileButtons').querySelector(`[data-tile="${CSS.escape(opener.dataset.tile)}"]`)?.focus();else if(opener?.dataset.listAsset)$('assetRows').querySelector(`[data-list-asset="${CSS.escape(opener.dataset.listAsset)}"]`)?.focus();else if(opener?.dataset.signal)$('signalList').querySelector(`[data-signal="${CSS.escape(opener.dataset.signal)}"]`)?.focus();});});
$('manageBtn').addEventListener('click',()=>{manageLimit=80;renderChoosers();openDialog('manageDialog');$('manageSearch').focus();});
$('homeLink').addEventListener('click',e=>{if(faqPage)return;e.preventDefault();state.onboarding=true;state.picking=false;state.view='fav';render();});
$('buildWatchlist').addEventListener('click',()=>{if(state.selected.size){state.onboarding=false;render();$('manageBtn').focus();}else{state.picking=true;render();$('welcomeSearch').focus();}});
$(faqPage?'navFaq':'navHome').setAttribute('aria-current','page');
OrbitLanding.install();
$('settingsBtn').addEventListener('click',()=>openDialog('settingsDialog'));
$('methodBtn').addEventListener('click',()=>openDialog('methodDialog'));
wireInsights();
$('finishWelcome').addEventListener('click',()=>{
  if(!preferences&&!saved.length){state.settings.layout='bubbles';state.settings.signalsOpen=false;}
  state.onboarding=false;state.settings.filter='all';save();render();$('manageBtn').focus();
});
$('welcomeSearch').addEventListener('input',renderChoosers);$('manageSearch').addEventListener('input',()=>{manageLimit=80;renderChoosers();});$('selectedOnly').addEventListener('change',renderChoosers);
$('moreCoins').addEventListener('click',()=>{manageLimit+=80;renderChoosers();});
document.querySelectorAll('[data-tf]').forEach(b=>b.addEventListener('click',()=>changeSetting('tf',b.dataset.tf)));
document.querySelectorAll('[data-layout]').forEach(b=>b.addEventListener('click',()=>changeSetting('layout',b.dataset.layout)));
$('bubbleFocus').addEventListener('click',OrbitBubbles.toggle);
OrbitBubbles.install();
$('sortSelect').addEventListener('change',e=>changeSetting('sort',e.target.value));
$('referenceSelect').addEventListener('change',e=>changeSetting('reference',e.target.value));
$('assetSearch').addEventListener('input',renderAssetList);
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>{state.view=b.dataset.view;state.onboarding=state.view==='fav'&&!state.selected.size;render();}));
$('filterSelect').addEventListener('change',e=>changeSetting('filter',e.target.value));$('sizeSelect').addEventListener('change',e=>changeSetting('metric',e.target.value));
$('resetFilter').addEventListener('click',()=>{
  if(OrbitBubbles.mapSelection())document.querySelector('[data-bmode=market]').click();
  changeSetting('filter','all');
});
$('signalsToggle').addEventListener('click',()=>changeSetting('signalsOpen',!state.settings.signalsOpen));$('closeSignals').addEventListener('click',()=>{changeSetting('signalsOpen',false);$('signalsToggle').focus();});
for(const id of ['homeImport','introImport','importBtn'])$(id).addEventListener('click',()=>$('importFile').click());
$('importFile').addEventListener('change',prepareImport);document.querySelectorAll('[name="importMode"]').forEach(n=>n.addEventListener('change',updateImportPreview));
$('confirmImport').addEventListener('click',()=>{try{state.selected=new Set(C.mergeWatchlist([...state.selected],pendingImport.coins,document.querySelector('[name="importMode"]:checked').value==='replace'));state.settings=pendingImport.settings;state.onboarding=state.selected.size===0;save();$('importDialog').close();if($('settingsDialog').open)$('settingsDialog').close();pendingImport=null;render();renderChoosers();toast('Watchlist imported.');}catch(e){toast(e.message);}});
$('exportBtn').addEventListener('click',()=>{const data={version:1,coins:[...state.selected],settings:state.settings};const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=el('a');a.href=url;a.download='orbit2-watchlist.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
$('fullscreenBtn').addEventListener('click',async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else if(document.documentElement.requestFullscreen)await document.documentElement.requestFullscreen();else toast('Full screen is not supported by this browser.');}catch{toast('Full screen could not be opened.');}});
document.addEventListener('fullscreenchange',()=>{const active=!!document.fullscreenElement,b=$('fullscreenBtn');b.title=t(active?'Exit full screen':'Full screen');b.setAttribute('aria-label',b.title);b.replaceChildren(icon(active?'minimize':'maximize'));drawMap();});
document.addEventListener('orbit:language',()=>{render();renderChoosers();if($('assetDialog').open)renderAsset();if(pendingImport){$('importSummary').textContent=t('{n} assets in this file. Display preferences will also be restored.',{n:pendingImport.coins.length});updateImportPreview();}});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
window.addEventListener('storage',e=>{if(e.key===FAV_KEY){const v=readStorage(FAV_KEY,[]);if(Array.isArray(v))state.selected=new Set(v.filter(id=>typeof id==='string'&&C.ID.test(id)&&!C.isXstock({id})).slice(0,50));render();renderChoosers();}});
new ResizeObserver(drawMap).observe($('stage'));
setInterval(()=>{if(document.hidden)return;render();if($('assetDialog').open)renderAsset();},15000);
if(Array.isArray(saved)&&saved.some(id=>typeof id==='string'&&C.isXstock({id})))save();
render();renderChoosers();refresh();
