'use strict';
// Deferred alongside app.js. All watchlist operations stay in the current document.
const insight={view:'rotation',risk:30,journal:1,pair:null,research:24,scope:'all'};
const insightLabels={divergences:'Divergences · 24H',spreads:'Orbit Spreads',radar:'Orbit Radar',rotation:'BTC rotations · 7D',risk:'Watchlist risk',journal:'Signal results',sentiment:'Market sentiment',research:'Orbit Research'};

function showAnalysis(view){
  insight.view=view;
  if(view==='radar')history.replaceState(null,'','#radar');
  renderInsight();openDialog('insightDialog');$('insightDialog').scrollTop=0;
}
function wireInsights(){
  $('analysisOpen').addEventListener('click',()=>openDialog('analysisMenu'));
  document.querySelectorAll('[data-base]').forEach(b=>b.addEventListener('click',()=>changeSetting('base',b.dataset.base)));
  document.querySelectorAll('[data-insight]').forEach(b=>b.addEventListener('click',()=>{
    $('analysisMenu').close();
    $('analysisOpen').focus();
    showAnalysis(b.dataset.insight);
  }));
  function researchLink(){
    if(OrbitRadar.route(location.hash))insight.view='radar';
    else if(/^#research(?:\/\d{4}-\d{2}-\d{2})?$/.test(location.hash))insight.view='research';
    else return;
    renderInsight();
    if(!$('insightDialog').open)openDialog('insightDialog');
    $('insightDialog').scrollTop=0;
  }
  window.addEventListener('hashchange',researchLink);
  $('insightDialog').addEventListener('close',()=>{
    if(location.hash.startsWith('#research')||OrbitRadar.route(location.hash))history.replaceState(null,'',location.pathname+location.search);
  });
  researchLink();
  $('insightMethod').addEventListener('click',()=>openDialog('methodDialog'));
}
function renderBreadth(){
  const base=displayBase(),box=$('breadthSummary');
  document.querySelectorAll('[data-base]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.base===base)));
  box.replaceChildren();
  if(state.onboarding)return;
  const selected=C.breadth(sourceCoins(),state.analysis,base),market=C.breadth(coins(),state.analysis,base);
  if(!market.n||!state.analysis.market.available){
    box.append(el('span','','Aligned comparisons unavailable'));return;
  }
  const fraction=s=>s.n?s.up+'/'+s.n:'–';
  const measure=el('span','breadth-value');
  measure.append(el('b','',fraction(selected)),document.createTextNode(' '+t(base==='BTC'?'ahead of BTC':'rising in USD')));
  const reference=el('span','breadth-reference');
  reference.append(document.createTextNode(t(state.settings.reference==='screened'?'Screened':'Market')+' '),el('b','',fraction(market)));
  box.append(measure,reference,el('span','breadth-note','Excl. BTC'));
  box.title=t('Aligned assets before filters. Coverage {n}/{total} in the selection and {market}/{all} in the reference.',
    {n:selected.n,total:selected.total,market:market.n,all:market.total});
}
function scoreText(n){return Number.isFinite(n)?decimal(n):'N/A';}
function rateText(n){return Number.isFinite(n)?decimal(n,1)+'%':'N/A';}
function currentRisk(c){
  const grid=el('div','metric-line');
  if(!C.quoteState(state.snapshot,c).usable)return grid;
  const moves=C.dailyRange(state.snapshot,c);
  if(moves){
    grid.append(metric('From 24H high',pct(moves.fromHigh)),metric('24H range',rateText(moves.range)));
  }else{
    const r=eventsFor(c)?.rotation;
    if(r)grid.append(metric('24H vs BTC',pct(r.day)));
    if(currentReturn(c,'7d')!==null)grid.append(metric('7D · USD',pct(currentReturn(c,'7d'))));
  }
  const turnover=c.market_cap>0?100*(c.total_volume/c.market_cap):null;
  if(Number.isFinite(turnover))grid.append(metric('Volume / cap',rateText(turnover)));
  return grid;
}
function insightNote(text){return el('p','insight-note',text);}
function historySchedule(data){
  const days=Math.floor((C.time(data.observed)-C.time(data.since))/86400000);
  const next=new Date(C.time(data.since)+(days+1)*86400000).toISOString();
  return insightNote(t('Next daily sample from {date}. Volatility needs 7 daily returns, correlations 30 and the activity percentile 90 daily observations.',{date:date(next)}));
}
function assetHistory(c,result){
  const section=el('section','history-block'),r=result?.rotation,m=measured(c);
  if(c.id!=='bitcoin'){
    section.append(el('h3','','BTC rotations · 7D'));
    if(r){
      const line=el('div','metric-line');
      line.append(metric('First six days',pct(r.first)),metric('Last 24 hours',pct(r.day)),metric('7D',pct(r.week)));
      section.append(el('b','phase '+r.phase,C.ROTATIONS[r.phase]),line);
      const result24=OrbitPulse.score(historical()?.research?.observatory?.reliability,r.phase);
      if(result24)section.append(insightNote(t('Market history · {hits}/{n} matching directions at +24h · {missed} missing',
        {hits:result24.stats.hits,n:result24.n,missed:result24.missed})));
      precedent(section,r);
    }else section.append(insightNote('Aligned comparisons unavailable'));
  }
  OrbitObservatory.memory(section,c.id);
  section.append(el('h3','','Activity and risk'));
  const grid=currentRisk(c);
  if(m?.rank90!=null)grid.append(metric('90D percentile',scoreText(m.rank90)));
  if(m?.days>=7)grid.append(metric('7D volatility',rateText(m.vol7)));
  if(m?.days>=30)grid.append(metric('30D volatility',rateText(m.vol30)),
    metric('30D drawdown',pct(m.drawdown30)),metric('30D BTC beta',scoreText(m.beta30)));
  section.append(grid);
  if(!m){section.append(insightNote('Daily history unavailable'));return section;}
  if(!m.days){section.append(historySchedule(historical()));return section;}
  if(m.expansion)section.append(el('b','phase recovering','Volatility breakout'));
  if(m.rank90>=95)section.append(el('b','phase leading','Top 5% turnover'));
  section.append(insightNote(t('Daily returns {n}/90 · Turnover {a}/90 · {date}',{n:m.days,a:m.activityDays,date:date(historical().sample)})));
  return section;
}
function rotationLink(c,r){
  const b=button('','episode-link',()=>openAsset(c.id));
  b.append(el('b','',c.symbol.toUpperCase(),false),el('span','phase '+r.phase,C.ROTATIONS[r.phase]),
    el('span','',pct(r.first)+' → '+pct(r.day)));
  return b;
}
function rotationContext(container,list){
  const value=c=>eventsFor(c)?.rotation;
  const picks=list.filter(c=>eventsFor(c)?.available&&value(c)&&value(c).phase!=='neutral')
    .sort((a,b)=>Math.abs(value(b).day)-Math.abs(value(a).day)).slice(0,3);
  if(!picks.length)return;
  const section=el('section','signal-rotations');
  section.append(el('h3','','BTC rotations · 7D'),insightNote('First six days → last 24 hours, ranked by absolute 24H move against BTC.'));
  for(const c of picks){
    const b=rotationLink(c,value(c));
    b.dataset.signal=c.id+'-rotation';
    section.append(b);
  }
  container.append(section);
}
function renderRotations(box){
  const included=c=>state.settings.reference==='all'||!C.referenceGroup(c.id);
  const list=sourceCoins().filter(included),market=coins().filter(included);
  const rotation=c=>eventsFor(c)?.rotation;
  box.append(insightNote('First six days, then the last 24 hours against Bitcoin. Within ±0.5% in either period counts as near parity.'));
  const items=list.filter(rotation),universe=market.filter(rotation);
  if(!universe.length){box.append(insightNote('Aligned comparisons unavailable'));return;}
  const grid=el('div','phase-grid');
  const heading=el('div','phase-row phase-heading');
  heading.append(el('span','','Six days → 24H'),el('span','',state.view==='market'?'Top 100':'Watchlist'),
    el('span','',state.settings.reference==='screened'?'Screened':'Market'));
  grid.append(heading);
  const directions={leading:'↑  ↑',recovering:'↓  ↑',fading:'↑  ↓',lagging:'↓  ↓',neutral:'≈'};
  for(const [key,label] of Object.entries(C.ROTATIONS)){
    const matches=c=>rotation(c).phase===key,selected=items.filter(matches);
    const row=button('','phase-row',()=>{
      $('insightDialog').close();$('assetSearch').value='';changeSetting('filter',key);$('filterSelect').focus();
    });
    row.disabled=!selected.length;row.id='rotation-'+key;
    const title=el('span','phase '+key);title.append(el('b','',directions[key]),document.createTextNode(t(label)));
    row.append(title,el('strong','',selected.length),el('span','',universe.filter(matches).length));
    grid.append(row);
  }
  box.append(grid,insightNote(t('Aligned excluding BTC · selection {n} · reference {m}',{n:items.length,m:universe.length})));
  leaders(box,universe);
  const changes=items.filter(c=>['fading','recovering'].includes(rotation(c).phase))
    .sort((a,b)=>Math.abs(rotation(b).day)-Math.abs(rotation(a).day));
  if(changes.length){
    box.append(el('h3','','Changes in direction'));
    for(const c of changes){
      const b=rotationLink(c,rotation(c));
      b.id='change-'+c.id;
      box.append(b);
    }
  }
}
function horizonButtons(box,choices){
  const group=el('div','segments insight-periods');
  group.setAttribute('role','group');group.setAttribute('aria-label',t('Performance period'));
  for(const [n,label] of choices){
    const choice=button(label,'',()=>{insight[insight.view]=n;renderInsight();});
    choice.id='horizon-'+n;
    choice.setAttribute('aria-pressed',String(insight[insight.view]===n));group.append(choice);
  }
  box.append(group);
}
function renderRisk(box){
  const n=insight.risk,assets=[...state.selected].map(byId).filter(Boolean);
  if(!state.selected.size){box.append(insightNote('Choose the assets you want to follow.'));return;}
  const returns=assets.map(c=>currentReturn(c,'24h')).filter(Number.isFinite);
  if(returns.length){
    box.append(el('h3','',t('{down} of {total} down in USD over 24H',{down:returns.filter(v=>v<0).length,total:returns.length})));
    if(returns.length<state.selected.size)box.append(insightNote(t('24H returns available for {n} of {total} favorites.',{n:returns.length,total:state.selected.size})));
  }else box.append(insightNote('24H returns unavailable'));
  if(!assets.length)return;
  const data=historical();
  const ready=assets.some(c=>measured(c)?.days>=30);
  const eligible=assets.filter(c=>measured(c)?.days>=n);
  if(!data?.sample)box.append(insightNote('Daily history unavailable'));
  else if(!ready)box.append(historySchedule(data));
  else{
    horizonButtons(box,[[30,'30D'],[90,'90D']]);
    box.append(insightNote(t('Daily USD returns · {n}/{total} ready · {date}',{n:eligible.length,total:state.selected.size,date:date(data.sample)})));
    if(eligible.length)box.append(insightNote('Resilience counts wins against BTC on days when BTC fell. At least five down days are required.'));
    else box.append(insightNote('90 consecutive daily returns are needed for this comparison.'));
  }
  const pairs=assets.filter(c=>measured(c)&&data.index.has(c.id));
  if(pairs.length>=2){
    const panel=el('section','pair-panel');
    let best=null;
    for(const a of pairs)for(const b of pairs){
      const rho=C.pairCorrelation(data,a.id,b.id);
      if(rho!==null&&(!best||rho>best.rho))best={a,b,rho};
    }
    if(best){
      panel.append(el('h3','','Highest correlation · 30D'),el('strong','pair-best',
        best.a.symbol.toUpperCase()+' / '+best.b.symbol.toUpperCase()+'   '+scoreText(best.rho),false));
      const label=el('label','select-label','Compare with'),select=el('select');
      select.id='riskPair';
      for(const c of pairs){const option=el('option','',c.name,false);option.value=c.id;select.append(option);}
      if(!pairs.some(c=>c.id===insight.pair))insight.pair=best.a.id;
      select.value=insight.pair;select.addEventListener('change',()=>{insight.pair=select.value;renderInsight();});
      label.append(select);panel.append(label);box.append(panel);
    }
  }
  if(ready&&!$('riskPair'))box.append(insightNote('Pair correlations need two assets with 30 complete daily returns and nonzero volatility.'));
  for(const c of assets){
    const row=el('section','risk-row'),title=el('div','insight-heading'),m=measured(c);
    const link=button('','text-button',()=>openAsset(c.id));link.textContent=c.name;link.id='risk-'+c.id;
    const move=currentReturn(c,'24h'),grid=currentRisk(c);
    title.append(link,el('strong',move==null?'muted':move>=0?'up':'down',pct(move)+' · '+t('24H')+' USD'));
    row.append(title,grid);
    if(m){
      if(m.rank90!=null)grid.append(metric('90D percentile',scoreText(m.rank90)));
      if(m.days>=7)grid.append(metric('7D volatility',rateText(m.vol7)));
      if(m.days>=30)grid.append(metric('30D volatility',rateText(m.vol30)));
      if(m.days>=n){
        const negative=m['downDays'+n];
        grid.append(metric('BTC correlation',scoreText(m['corr'+n])),metric('BTC beta',scoreText(m['beta'+n])),
          metric('Max drawdown',pct(m['drawdown'+n])),
          metric('Resilience',rateText(m['resist'+n])),metric('BTC down days',negative??'N/A'));
      }
      if($('riskPair')&&insight.pair!==c.id)grid.append(metric(t('Correlation · {symbol} · 30D',
        {symbol:byId(insight.pair).symbol.toUpperCase()}),scoreText(C.pairCorrelation(data,insight.pair,c.id))));
      if(m.days>0&&m.days<n)row.append(insightNote(t('{days}/{n} daily returns collected',{days:m.days,n})));
      if(m.expansion)row.append(el('b','phase recovering','Volatility breakout'));
      if(m.rank90>=95)row.append(el('b','phase leading','Top 5% turnover'));
    }else if(data?.sample&&C.quoteState(state.snapshot,c).usable)row.append(insightNote('Daily history unavailable'));
    box.append(row);
  }
}
function journalLabel(kind){
  for(const labels of [C.HISTORY,C.PATTERNS,C.ROTATIONS])if(Object.hasOwn(labels,kind))return t(labels[kind]);
  const [side,period]=kind.split('-');
  return t(side==='high'?'Above the mean':'Below the mean')+' · '+t(period.toUpperCase());
}
function pendingAssets(row,record,data){
  const group=el('div','pending-assets');
  for(const item of record.examples){
    const c=byId(item.id);
    if(!c||!C.quoteState(state.snapshot,c).usable||!c.last_updated||
      Math.abs(C.time(c.last_updated)-C.time(data.observed))>60000)continue;
    const b=button('','pending-asset',()=>openAsset(c.id));
    b.id='pending-'+record.kind+'-'+c.id;
    b.title=c.name;
    const change=item.change;
    const value=change!==null?pct(change):C.time(data.observed)-C.time(item.since)<=120000?t('New signal'):t('Unavailable');
    b.append(el('b','',c.symbol.toUpperCase(),false),
      el('strong',change===null?'muted':change>=0?'up':'down',value),
      el('small','',date(item.since)));
    group.append(b);
  }
  if(group.childElementCount)row.append(group);
}
function renderJournal(box){
  horizonButtons(box,[[1,'+24H'],[7,'+7D']]);
  const data=historical();
  if(!data){box.append(insightNote('Signal tracking unavailable'));return;}
  const rows=data.journal.filter(r=>r.horizon===insight.journal).sort((a,b)=>b.n-a.n||b.pending-a.pending);
  if(!rows.length){box.append(insightNote('No episodes recorded yet.'));return;}
  const total=key=>rows.reduce((sum,r)=>sum+r[key],0);
  const counts=[];
  if(total('n'))counts.push(t('Measured · {n}',{n:total('n')}));
  if(total('pending'))counts.push(t('Tracking · {n}',{n:total('pending')}));
  if(total('missed'))counts.push(t('Missed · {n}',{n:total('missed')}));
  const summary=el('div','tracking-summary');
  summary.append(el('strong','',counts.join('   ·   ')));
  const deadlines=rows.map(r=>C.time(r.nextDue)).filter(Number.isFinite);
  if(deadlines.length){
    const when=new Date(Math.min(...deadlines)).toISOString();
    summary.append(el('span','',t('Next measurement from {date}',{date:date(when)})));
  }else if(total('pending')&&C.time(data.observed)<C.time(data.since)+insight.journal*86400000){
    const earliest=new Date(C.time(data.since)+insight.journal*86400000).toISOString();
    summary.append(el('span','',t('First results no earlier than {date}',{date:date(earliest)})));
  }
  box.append(summary,insightNote(t('Full reference excluding BTC · Entries over 30 days · Tracking since {date}',{date:date(data.since)})));
  if(total('n'))box.append(insightNote('USD returns after each new episode. The market column is the median of matched peer medians. Samples can overlap.'));
  if(rows.some(r=>r.examples.length))box.append(insightNote(t('Recent examples show the provisional USD change from the signal time to {date}. These changes are excluded from results.',{date:date(data.observed)})));
  for(const r of rows){
    const row=el('section','result-row'),heading=el('div','insight-heading');
    const labels=[];
    if(r.n)labels.push(t('Measured · {n}',{n:r.n}));
    if(r.pending)labels.push(t('{n} pending',{n:r.pending}));
    if(r.missed)labels.push(t('Missed · {n}',{n:r.missed}));
    heading.append(el('h3','',journalLabel(r.kind)),el('b','',labels.join(' · ')));
    row.append(heading);
    if(r.n){
      const grid=el('div','metric-line');
      grid.append(metric('Median return',pct(r.median)),metric('Market',pct(r.market)),metric('Beat BTC',rateText(100*r.wins/r.n)),
        metric('Negative returns',rateText(100*r.losses/r.n)),metric('Worst return',pct(r.worst)));
      row.append(grid);
    }
    if(r.examples.length)pendingAssets(row,r,data);
    box.append(row);
  }
}
function contextHeading(box,title,provider,url){
  const heading=el('div','insight-heading sentiment-heading'),link=el('a','',provider,false);
  link.href=url;link.target='_blank';link.rel='noopener noreferrer';
  heading.append(el('h3','',title),link);box.append(heading);
}
function renderBitcoinIndex(box){
  const wrap=el('section','sentiment-index');
  box.append(wrap);
  contextHeading(wrap,'Bitcoin · Fear & Greed','Alternative.me','https://alternative.me/crypto/fear-and-greed-index/');
  const source=C.sourceState(state.snapshot,'alternative_me');
  if(!source.usable){
    wrap.append(insightNote(providerError(state.snapshot?.status?.alternative_me)||t('Daily index unavailable')));
    return;
  }
  const index=state.snapshot.fear,grid=el('div','metric-line');
  const points=n=>n===null?t('Unavailable'):(n>0?'+':'')+n+' pts';
  grid.append(metric(index.label,index.value+'/100'),metric('7D change',points(index.week)),metric('30D change',points(index.month)));
  wrap.append(grid,insightNote(t('Observed {date} · Daily composite including volatility and trading activity.',{date:date(index.observed_at)})));
}
function renderVotes(box,only){
  const wrap=el('section','sentiment-votes');
  box.append(wrap);
  contextHeading(wrap,'Community votes','Data provided by CoinGecko','https://www.coingecko.com/en/api');
  wrap.append(insightNote('One reading per day. Voter counts and individual vote times are unavailable.'));
  const status=state.snapshot?.status?.coingecko_votes;
  if(status?.error==='VoteBudgetReserved')wrap.append(insightNote('Votes paused to preserve the price feed.'));
  for(const [id,symbol] of Object.entries(C.VOTE_ASSETS)){
    if(only&&only!==id)continue;
    const row=el('div','vote-row'),vote=C.currentVote(state.snapshot,id);
    const heading=el('div','insight-heading');
    heading.append(el('strong','',symbol,false),el('span','',vote?t('Collected {date}',{date:date(vote.fetched_at)}):providerError(status)||t('Unavailable')));
    row.append(heading);
    if(vote){
      const bar=el('div','vote-bar'),up=el('span');
      bar.setAttribute('aria-hidden','true');
      up.style.width=vote.up+'%';bar.append(up);
      const values=el('div','vote-values');
      values.append(el('span','up',t('Positive {value}%',{value:decimal(vote.up)})),el('span','down',t('Negative {value}%',{value:decimal(vote.down)})));
      row.append(bar,values);
    }
    wrap.append(row);
  }
  if(!only)wrap.append(insightNote('These readings do not affect market signals.'));
}
function rankText(r){
  return t('24H rank in this phase · {rank}/{total}',{rank:r.rank,total:r.total});
}
function precedent(section,r){
  if(!r?.rank)return;
  section.append(insightNote(rankText(r)));
  if(state.settings.reference!=='all'||r.total<10||r.phase==='neutral')return;
  const band=r.rank<=r.total/3?'top':r.rank>2*r.total/3?'bottom':'middle';
  const w=historical()?.research?.windows.find(x=>x.kind===r.phase&&x.scope===band&&x.hours===24);
  if(!w)return;
  section.append(insightNote(t('Past entries in this third · {n} windows at +24H',{n:w.n})));
  if(Number.isFinite(w.median))section.append(researchMetrics(w));
  else section.append(insightNote(w.grade==='limited'?'Too many missing observations':'At least 10 measured windows required.'));
}
function leaders(box,universe){
  const r=c=>eventsFor(c)?.rotation;
  const weak=universe.filter(c=>r(c)?.phase==='lagging'&&r(c).rank).sort((a,b)=>r(a).rank-r(b).rank);
  if(!weak.length)return;
  box.append(el('h3','','Relative resilience'),insightNote('These assets lost the least ground against BTC over 24H among persistent laggards.'));
  for(const c of weak.slice(0,5)){
    const row=button('','episode-link resilience',()=>openAsset(c.id)),v=r(c);
    row.id='resilience-'+c.id;
    row.append(el('b','',c.symbol.toUpperCase(),false),el('span','muted',v.rank+'/'+v.total),el('strong','',pct(v.day)));
    box.append(row);
  }
}
function researchMetrics(w){
  const grid=el('div','metric-line');
  grid.append(metric('Median return',pct(w.median)),metric('BTC',pct(w.btc)),metric('Comparable assets',pct(w.control)),
    metric('Beat BTC',rateText(100*w.wins/w.n)),metric('Worst drawdown',pct(w.worst)),metric('Gap vs peers',decimal(w.edge)+' '+t('pts')));
  if(w.falseSignals!=null)grid.append(metric('Direction missed',w.falseSignals+'/'+w.n),metric('Last 10',w.recentFalse+'/10'));
  return grid;
}
const researchNames={us:'United States',eu:'Europe',yen:'Yen',energie:'Energy',debt:'Debt'};
const riskLevels={calm:'Calm',moderate:'Moderate',elevated:'Elevated',stress:'Stress',crisis:'Crisis'};
function attentionHour(){
  const h=historical()?.research?.social?.hour;
  const age=Date.now()-C.time(h?.end);
  return !state.error&&h&&age>=0&&age<3600000?h:null;
}
function socialSignal(coin,h=attentionHour()){
  return h&&coin&&C.quoteState(state.snapshot,coin).usable&&C.time(coin.last_updated)>=C.time(h.end)?h.signals.get(coin.id):null;
}
function socialLabel(s){
  return [t(C.SOCIAL[s.kind]),t('{n} authors · median {base}',{n:s.authors,base:decimal(s.baseline,s.baseline%1?1:0)}),
    '×'+decimal(s.authors/s.baseline,1),t('Hour ending {date}',{date:date(s.end)})].join(' · ');
}
function renderAttention(box){
  const h=attentionHour();
  box.append(el('h3','','Bluesky attention'));
  if(!h){box.append(insightNote('Hourly data unavailable'));return;}
  box.append(insightNote(t('Hour ending {date}',{date:date(h.end)})),
    insightNote(t('{n}/24 reference hours · BTC, ETH, SOL, LINK, TAO, XRP, DOGE, ADA, AAVE, UNI',{n:h.progress})));
  if(!h.covered)box.append(insightNote('Insufficient coverage in the last hour'));
  else if(h.progress===24){
    const matches=coins().filter(c=>socialSignal(c,h));
    if(!matches.length)box.append(insightNote('No qualifying attention signal this hour.'));
    for(const c of matches){
      const b=button('','social-reading',()=>openAsset(c.id));
      b.append(el('b','',c.name,false),el('span','',socialLabel(socialSignal(c,h)),false));
      box.append(b);
    }
  }
  box.append(insightNote('Distinct authors compared with the median of 24 covered hours. A rise can include criticism.'));
}
function socialResearch(box,social){
  if(!social||insight.research===720||insight.scope!=='all')return;
  const rows=social.windows.filter(x=>x.hours===insight.research);
  box.append(el('h3','','Bluesky attention'),insightNote('New episodes over 90 days. Periods may overlap. Medians need 10 measurements and 80% coverage.'));
  if(!rows.length)box.append(insightNote('No episodes recorded yet.'));
  for(const w of rows){
    const row=el('section','result-row social-result'),head=el('div','insight-heading');
    head.append(el('h3','',C.SOCIAL[w.kind]),el('b','',t('{n} measured · {missed} missing',{n:w.n,missed:w.missed})));
    row.append(head,insightNote(t('{n} pending measurements',{n:w.pending})));
    if(Number.isFinite(w.median))row.append(el('b','',t('Median USD return')+' '+pct(w.median),false));
    if(Number.isFinite(w.btc))row.append(insightNote(t('Median vs BTC · {n} observations',{n:w.peers})+' '+pct(w.btc)));
    box.append(row);
  }
}
function renderResearch(box){
  const data=historical()?.research;
  if(!data){box.append(insightNote('Research history unavailable'));return;}
  const intro=el('div','tracking-summary');
  intro.append(el('b','','Orbit Black Box'),el('span','',t('Observation {seq} · {date}',{seq:data.sequence,date:date(data.observed)})));
  box.append(intro);
  const seal=location.hash.match(/^#research\/(\d{4}-\d{2}-\d{2})$/)?.[1];
  if(seal){
    const archived=data.seals.find(x=>x.day===seal);
    box.append(el('h3','',seal+' UTC',false),archived?el('code','seal',archived.hash,false):insightNote('This day is unavailable in the public archive.'));
    if(archived){
      if(data.radar?.reports.some(r=>r.day===seal)){
        const link=el('a','text-button','Daily report');link.href='#report/'+seal;box.append(link);
      }
      box.append(insightNote(t('{n} market observations · {gaps} recorded failures',{n:archived.collections,gaps:archived.gaps})));
      for(const [kind,count] of archived.events.sort((a,b)=>b[1]-a[1])){
        const row=el('div','insight-heading');
        row.append(el('span','',journalLabel(kind)),el('b','',String(count)));box.append(row);
      }
    }
    box.append(insightNote('The figures below describe the latest observation.'));
  }
  leaders(box,coins().filter(c=>state.settings.reference==='all'||!C.referenceGroup(c.id)));
  const pool=data.recovery;
  if(pool){
    box.append(el('h3','','First recoveries against BTC'),insightNote(t('{n} assets behind BTC at {date}',{n:pool.total,date:date(pool.start)})));
    if(pool.first.length){
      const ids=pool.first.map(k=>byId(k)?.symbol.toUpperCase()||k);
      box.append(el('b','phase recovering',ids.slice(0,8).join(' · ')+(ids.length>8?' +'+(ids.length-8):''),false),
        insightNote(t('Above +0.5% at {date}',{date:date(pool.recovered)})));
    }else box.append(insightNote('Waiting for a 24H return above +0.5% against BTC.'));
  }
  contextHeading(box,'Macro backdrop','l0g.fr','https://l0g.fr/api/v1/risk.json');
  const macro=el('div','research-macro');
  for(const [key,name] of Object.entries(researchNames)){
    const r=data.macro.find(x=>x.key===key),card=el('div','research-reading');
    card.append(el('span','',name),el('b','',r?r.value+'/100':t('Unavailable'),false));
    if(r)card.append(el('small','',r.nominal?riskLevels[r.tone]:'Fallback · excluded'));
    if(r)card.title=t('Observed {date} · Published {published}',{date:date(r.observed),published:date(r.published)});
    macro.append(card);
  }
  box.append(macro,insightNote('Each index has its own scale. Select a context to compare entries made at the same risk level.'));
  box.append(el('h3','','Historical precedents'));
  horizonButtons(box,[[1,'+1H'],[24,'+24H'],[168,'+7D'],[720,'+30D']]);
  const scope=el('select','research-scope'),label=el('label','research-label','Compare with');
  scope.id='researchScope';
  const choices=[['all','All entries'],['top','Rotations · top third'],['middle','Rotations · middle third'],['bottom','Rotations · bottom third']];
  for(const r of data.macro)if(r.nominal)choices.push([r.key+'/'+r.tone,t(researchNames[r.key])+' · '+t(riskLevels[r.tone])]);
  if(!choices.some(([key])=>key===insight.scope))insight.scope='all';
  for(const [key,text] of choices)scope.add(new Option(t(text),key));
  scope.value=insight.scope;
  scope.addEventListener('change',()=>{insight.scope=scope.value;renderInsight();});
  label.append(scope);box.append(label);
  const windows=data.windows.filter(w=>w.hours===insight.research&&w.scope===insight.scope).sort((a,b)=>b.n-a.n||a.kind.localeCompare(b.kind));
  box.append(insightNote(t('Non-overlapping windows per signal since {date}. At least 10 measured and 80% coverage required.',{date:date(data.since)})));
  if(!windows.length)box.append(insightNote('No episodes recorded yet.'));
  const pending=windows.filter(w=>!w.n&&!w.missed&&w.nextDue).sort((a,b)=>C.time(a.nextDue)-C.time(b.nextDue));
  if(pending.length){
    const waiting=el('section','result-row');
    waiting.append(el('h3','','First measurements pending'),
      insightNote(t('Next measurement from {date}',{date:date(pending[0].nextDue)})),
      insightNote(pending.map(w=>journalLabel(w.kind)).join(' · ')));
    box.append(waiting);
  }
  for(const w of windows.filter(w=>!pending.includes(w))){
    const row=el('section','result-row'),heading=el('div','insight-heading');
    heading.append(el('h3','',journalLabel(w.kind)),el('b','',t('{n} measured · {missed} missing',{n:w.n,missed:w.missed})));
    row.append(heading);
    if(w.grade==='weakened')row.append(el('b','phase fading','Weakened against BTC and peers'));
    if(w.grade==='limited')row.append(insightNote('Too many missing observations'));
    if(Number.isFinite(w.median))row.append(researchMetrics(w));
    else if(w.nextDue)row.append(insightNote(t('Next measurement from {date}',{date:date(w.nextDue)})));
    box.append(row);
  }
  socialResearch(box,data.social);
  const archive=el('section','result-row');
  archive.append(el('h3','','Daily fingerprints · SHA-256'),insightNote('The last observation of each UTC day is sealed on the next collection.'));
  const links=el('div','seal-links');
  for(const s of data.seals){
    const link=el('a','',s.day,false);link.href='#research/'+s.day;links.append(link);
  }
  const api=el('a','','Research data · JSON');api.href='./data.json';api.target='_blank';api.rel='noopener noreferrer';
  const method=el('a','','Methodology');method.href=OrbitI18n.language==='fr'?'./docs/#research':'./docs/en/#research';
  method.target='_blank';method.rel='noopener noreferrer';
  archive.append(el('code','seal',data.hash,false),links);
  const refs=el('div','seal-links');refs.append(api,method);archive.append(refs);box.append(archive);
}
function renderDivergences(box){
  const btc=byId('bitcoin');
  const model=!state.error&&btc&&OrbitPulse.market(coins(),C.analyze(state.snapshot,'24h'),currentReturn(btc,'24h'));
  if(!model){box.append(insightNote('Aligned comparisons unavailable'));return;}
  box.append(insightNote('Full market · 24h USD. Opposing signals and unusually high turnover with little price movement.'));
  const rows=OrbitPulse.gaps(model,historical()?.research,socialSignal);
  if(!rows.length)box.append(insightNote('No active signal in this selection.'));
  for(const item of rows){
    const {coin,turn,events,social,reversal}=item;
    const line=button('','episode-link',()=>openAsset(coin.id));
    const reasons=[turn&&t(C.ROTATIONS[turn.phase]),...events.map(e=>t(e.label)),
      reversal&&t({weakening:'Losing momentum',confirmed:'Confirmed rebound',failed:'Past false start'}[reversal]),
      social&&t(C.SOCIAL[social.kind])].filter(Boolean);
    line.append(el('b','',coin.symbol.toUpperCase(),false),el('span','',reasons.join(' · '),false),
      el('strong','',OrbitBubbles.percent(item.usd),false));
    box.append(line);
  }
}
function renderSpreads(box){
  const feeds=state.error?null:state.snapshot?.spreads;
  box.append(insightNote('Largest comparable gap, prioritising CEX vs DEX. Same asset and quote, observations up to 60 seconds apart. No fees, liquidity or slippage included.'));
  const dated=stamp=>date(new Date(stamp*1000).toISOString());
  const gap=v=>decimal(v,2)+' '+t('bps');
  const label=v=>v+' ('+(C.DEX.has(v)?'DEX':'CEX')+')';
  for(const feed of ['connect','daily']){
    const daily=feed==='daily',source=feeds?.[feed];
    box.append(el('h3','',daily?'CoinGecko · daily observations':'Slinky / Skip Connect · provider updates'));
    if(!source||!Object.keys(source).length){
      box.append(insightNote(daily?'No daily observations yet.':'No recent provider feed.'));
      continue;
    }
    for(const [id,symbol] of Object.entries(C.VOTE_ASSETS)){
      const sample=source[id],info=C.spreadStats(sample,feed),row=el('section','result-row');
      box.append(row);
      if(!info){
        row.append(el('b','',symbol+' · '+t('No comparable observation'),false));
        continue;
      }
      const {current:s,streak,percentile,n}=info;
      row.append(el('strong','spread-value',symbol+'/'+s.quote+' · '+gap(s.bps),false),
        el('p','',label(s.low)+' → '+label(s.high),false),
        insightNote(t('Low to high · {date} · {seconds}s apart',{date:dated(s.to),seconds:s.to-s.from})));
      if(streak)row.append(insightNote(t('Same direction at or above 10 bps · {n} consecutive samples',{n:streak})));
      row.append(insightNote(percentile===null?t('Same pair of venues · {n}/10 prior observations',{n}):
        t('Percentile {value} · {n} prior observations for this pair of venues',{value:decimal(percentile,0),n})));
      if(sample.samples.length>1){
        const history=el('details','spread-history');
        history.id='spread-'+feed+'-'+id;
        history.append(el('summary','','Observation history'));
        for(const point of sample.samples.slice().reverse())history.append(el('p','',
          dated(point.to)+' · '+point.quote+' · '+point.low+' → '+point.high+' · '+gap(point.bps),false));
        row.append(history);
      }
    }
  }
  box.append(insightNote('A basis point is 0.01%. Provider timestamps cannot establish which exchange moved first.'));
}
function renderInsight(){
  const box=$('insightContent'),dialog=$('insightDialog'),scroll=dialog.scrollTop;
  const focus=box.contains(document.activeElement)?document.activeElement.id:null;
  const expanded=Array.from(box.querySelectorAll('details.spread-history[open]'),el=>el.id);
  $('insightTitle').textContent=t(insightLabels[insight.view]);box.replaceChildren();
  if(insight.view==='radar')OrbitRadar.render(box);
  else if(insight.view==='rotation')renderRotations(box);
  else if(insight.view==='spreads'){renderSpreads(box);for(const id of expanded)if($(id))$(id).open=true;}
  else if(insight.view==='divergences')renderDivergences(box);
  else if(insight.view==='research')renderResearch(box);
  else if(insight.view==='risk')renderRisk(box);
  else if(insight.view==='sentiment'){renderAttention(box);renderBitcoinIndex(box);renderVotes(box);}
  else renderJournal(box);
  dialog.scrollTop=scroll;if(focus)$(focus)?.focus({preventScroll:true});
}
