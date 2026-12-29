'use strict';
// Pulse compares a single, dated 24-hour universe, regardless of saved app filters.
const OrbitPulse=(()=>{
  const core=typeof module==='object'&&module.exports?require('./core.js'):OrbitCore;
  const bubbles=typeof module==='object'&&module.exports?require('./bubbles.js'):OrbitBubbles;
  const hour=3600000;
  function market(coins,analysis,btc){
    if(!Number.isFinite(btc)||btc<=-100)return null;
    const groups={down:[],middle:[],up:[],flat:[]};
    let n=0,ahead=0;
    for(const coin of coins){
      const event=analysis.byId.get(coin.id),relative=event?.relativeBTC,usd=coin[core.TF['24h']];
      if(coin.id==='bitcoin'||!relative?.dated||!Number.isFinite(relative.value)||!Number.isFinite(usd))continue;
      const key=usd===0||usd===btc?'flat':usd<Math.min(btc,0)?'down':usd>Math.max(btc,0)?'up':'middle';
      groups[key].push({coin,usd,relative:relative.value,turn:event.rotation,events:event.events});
      n++;
      if(relative.value>0)ahead++;
    }
    if(n<core.MIN_PEERS)return null;
    const largest=Object.keys(groups).sort((a,b)=>groups[b].length-groups[a].length)[0];
    const main=groups.middle.length>=n/10?'middle':largest;
    return {groups,btc,n,ahead,main};
  }
  function series(slots,row,btc,at){
    const points=slots.map(({record})=>{
      const match=record?.entries.find(x=>x.coin.id===row.coin.id);
      if(!match)return null;
      const time=core.time(record.frame.at);
      if(time>=at||at-time>25*hour)return null;
      return {time,usd:match.usd,btc:record.benchmark,relative:match.btc};
    });
    points.push({time:at,usd:row.usd,btc,relative:row.relative});
    return points;
  }
  function score(rows,kind){
    return rows?.find(r=>r.hours===24&&r.regime==='all'&&r.kind===kind&&r.n>=10&&r.n>=4*r.missed&&Number.isInteger(r.stats?.hits)&&r.stats.hits>=0&&r.stats.hits<=r.n);
  }
  let model,selected,slots=[],points=[],timer,scores,chosen,latest;
  const fmt=v=>bubbles.percent(v);
  function groupLabel(key,btc){
    return {down:btc<0?'Fall more than BTC':'Fall in USD',middle:btc<0?'Fall less than BTC':'Rise less than BTC',
      up:btc>0?'Rise more than BTC':'Rise in USD',flat:'Flat in USD or tied with BTC'}[key];
  }
  function stop(){
    clearInterval(timer);timer=null;
    $('pulsePlay').textContent='▶ '+t('Replay');
  }
  function plot(){
    const chart=$('pulseChart'),w=Math.floor(chart.getBoundingClientRect().width);
    if(w<160||!points.length||$('homeIntro').hidden)return;
    const h=w<490?164:198;
    chart.replaceChildren();chart.setAttribute('viewBox','0 0 '+w+' '+h);
    function svg(tag,attrs,text){
      const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
      for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
      if(text!=null)node.textContent=text;
      chart.append(node);
    }
    const values=points.filter(Boolean).flatMap(p=>[p.usd,p.btc]);
    const lo=Math.min(0,...values),hi=Math.max(0,...values);
    const power=10**Math.floor(Math.log10(Math.max(.01,(hi-lo)/5)));
    const step=power*[1,2,2.5,5,10].find(f=>f*power>=(hi-lo)/5);
    const min=Math.floor(lo/step),max=Math.max(min+1,Math.ceil(hi/step));
    const x=p=>50+(w-62)*(p.time-(latest-25*hour))/(25*hour);
    const y=v=>15+(max-v/step)*(h-43)/(max-min);
    for(let i=min;i<=max;i++){
      const label=decimal(i*step,step<.05?3:2).replace(/([.,]\d*?)0+$/,'$1').replace(/[.,]$/,'');
      svg('line',{x1:50,x2:w-12,y1:y(i*step),y2:y(i*step),stroke:i?'var(--line)':'#69858a'});
      svg('text',{x:45,y:y(i*step)+4,'text-anchor':'end'},label+'%');
    }
    for(const back of [24,16,8,0]){
      const time=latest-back*hour;
      svg('text',{x:x({time}),y:h-4,'text-anchor':back?'middle':'end'},new Date(time).toISOString().slice(11,16));
    }
    const at=points[+$('pulseSeek').value];
    if(at)svg('line',{x1:x(at),x2:x(at),y1:9,y2:h-24,stroke:'#739295','stroke-dasharray':'3 4'});
    for(const key of ['btc','usd']){
      const color=key==='usd'?'var(--accent)':'#ffbf62';
      let path='',prior;
      for(const p of points){
        if(p)path+=(prior&&p.time-prior.time<=hour+600000?'L':'M')+x(p)+' '+y(p[key]);
        prior=p;
      }
      svg('path',{d:path,stroke:color,fill:'none','stroke-width':2,'stroke-linejoin':'round'});
      for(const p of points)if(p)svg('circle',{cx:x(p),cy:y(p[key]),r:p===at?4.8:1.9,fill:color});
    }
  }
  function show(i){
    const seek=$('pulseSeek'),p=points[i],live=i===points.length-1;
    seek.value=i;
    $('pulseNow').disabled=live;
    $('pulseAsset').disabled=!live;
    const stamp=p?(live?t('Latest'):t('Archive'))+' · '+date(new Date(p.time).toISOString()):t('Missing observation');
    $('pulseDate').textContent=stamp;seek.setAttribute('aria-valuetext',stamp);
    for(const [name,value] of [['Usd',p?.usd],['Btc',p?.btc],['Rel',p?.relative]]){
      const node=$('pulse'+name);
      node.textContent=Number.isFinite(value)?fmt(value):'—';
      node.dataset.tone=value<0?'down':value>0?'up':'flat';
    }
    const turn=chosen.turn;
    $('pulseReading').textContent=live&&turn?t('Against BTC · previous six days {first} · latest 24h {day}',{first:fmt(turn.first),day:fmt(turn.day)}):
      p?t(p.relative>0?'Ahead of BTC':p.relative<0?'Behind BTC':'Level with BTC'):t('No observation for this hour.');
    plot();
  }
  function choose(row){
    stop();chosen=row;
    const {coin}=row,symbol=coin.symbol.toUpperCase();
    const name=$('pulseAsset');name.replaceChildren();
    if(coin.has_logo)name.append(coinImage(coin));
    name.append(el('span','',coin.name+' ↗',false));
    $('pulseUsdLabel').textContent=symbol+' / USD';
    $('pulseRelLabel').textContent=symbol+' / BTC';
    $('pulseTicker').textContent=symbol;
    for(const b of $('pulseExamples').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.coin===coin.id));
    const select=$('pulseExamples').querySelector('select');
    if(select)select.value=coin.id;
    points=series(slots,row,model.btc,latest);
    const playback=points.some((p,i)=>p&&i<points.length-1);
    $('pulseControls').hidden=$('pulseChart').hidden=document.querySelector('.pulse-legend').hidden=!playback;
    $('pulseEmpty').hidden=playback;
    $('pulseSeek').max=points.length-1;
    show(points.length-1);
    const kind=row.turn?.phase;
    const hit=score(scores,kind);
    $('pulseScore').textContent=(kind?t(core.ROTATIONS[kind])+' · ':'')+(hit?t('{hits}/{n} confirmed at +24h',{hits:hit.stats.hits,n:hit.n}):t('Insufficient history'));
  }
  function selectGroup(key,keep){
    selected=key;
    const members=model.groups[key];
    const options=$('pulseExamples');options.replaceChildren();
    for(const b of $('pulseGroups').children)b.setAttribute('aria-pressed',String(b.dataset.group===key));
    const tracked=new Set(slots.flatMap(s=>s.record?.entries.map(x=>x.coin.id)||[]));
    const priority=c=>(core.referenceGroup(c.coin.id)?4:0)+(tracked.has(c.coin.id)?0:2)+
      (['recovering','fading'].includes(c.turn?.phase)?0:1);
    const examples=members.slice().sort((a,b)=>priority(a)-priority(b)).slice(0,3);
    for(const row of examples){
      const b=button('','',()=>choose(row));b.textContent=row.coin.symbol.toUpperCase();b.dataset.coin=row.coin.id;options.append(b);
    }
    if(members.length>3){
      const select=el('select');
      select.setAttribute('aria-label',t('All assets in this group'));
      for(const {coin} of members){
        const option=el('option','',coin.symbol.toUpperCase()+' · '+coin.name,false);
        option.value=coin.id;select.append(option);
      }
      select.addEventListener('change',()=>choose(members.find(x=>x.coin.id===select.value)));
      const label=el('label','pulse-more','+'+(members.length-3)+' ▾',false);label.append(select);options.append(label);
    }
    choose(members.find(x=>x.coin.id===keep)||examples[0]);
  }
  function gaps(model,research,attention){
    const hits=bubbles.reversals(research,'24h'),rows=[];
    for(const entry of Object.values(model.groups).flat()){
      const {coin,turn,events}=entry;
      const item={turn,reversal:hits.get(coin.id),events,social:attention(coin)};
      const divergence=bubbles.classify(item).split;
      if(divergence||events.some(e=>e.pattern==='busyFlat'))rows.push({...entry,...item,divergence});
    }
    return rows;
  }
  function headline(main,btc,n){
    const keys={down:btc<0?'{n} assets fall more than bitcoin.':'{n} assets fall in USD.',
      up:btc>0?'{n} assets rise more than bitcoin.':'{n} assets rise in USD.',
      middle:btc<0?'{n} assets fall less than bitcoin.':'{n} assets rise less than bitcoin.',
      flat:'{n} assets are flat or level with bitcoin.'};
    return t(keys[main],{n});
  }
  function update(ready,btc){
    const research=ready?historical()?.research:null,radar=research?.radar;
    const analysis=state.settings.tf==='24h'&&state.settings.reference==='all'?state.analysis:core.analyze(state.snapshot,'24h');
    const next=ready?market(coins(),analysis,btc):null;
    const stamp=core.sourceState(state.snapshot,'coingecko_markets').stamp;
    $('pulseBoard').hidden=!next;
    $('atlasStatus').hidden=!!next;
    $('atlasStatus').textContent=t(state.loading?'Loading market data':state.error?'Market data unavailable':ready?'Aligned comparisons unavailable':'Market data is not current');
    $('atlasTime').textContent=ready&&stamp?t('Snapshot collected {date}',{date:date(stamp)}):'';
    $('atlasBtc').textContent=next?fmt(btc):t('Unavailable');
    $('atlasAhead').textContent=next?next.ahead+' / '+next.n:t('Unavailable');
    $('homeTitle').textContent=t('Market overview');
    slots=research?bubbles.timeline(research):[];
    scores=research?.observatory?.reliability;
    $('atlasReplay').disabled=!slots.some(s=>s.record);
    const leaders=radar?.sectors.filter(s=>s.rank===1)||[],leader=leaders[0];
    $('atlasLeader').textContent=leaders.length>1?t('Joint leaders')+' · '+leaders.map(s=>t(OrbitRadar.names[s.key])).join(', '):leader?t('{sector} · {value} vs BTC · {ahead}/{n} ahead',{
      sector:t(OrbitRadar.names[leader.key]),value:fmt(leader.now),ahead:leader.ahead,n:leader.ids.length}):t('Unavailable');
    const top=next?coins().slice(0,100).filter(c=>c.id!=='bitcoin'&&analysis.byId.get(c.id)?.relativeBTC?.value!=null):[];
    const events=top.map(c=>analysis.byId.get(c.id));
    const count=phase=>events.filter(e=>e.rotation?.phase===phase).length;
    $('atlasRecovery').textContent=events.some(e=>e.rotation)?t('Top 100 · {up} recovering · {down} losing ground',{up:count('recovering'),down:count('fading')}):t('Unavailable');
    const attention=attentionHour();
    const rows=next?gaps(next,research,coin=>socialSignal(coin,attention)):[];
    const split=rows.filter(x=>x.divergence).length;
    $('pulsePattern').textContent=next?t('{n} divergences · {flat} busy, flat prices',{n:split,flat:rows.length-split}):t('Unavailable');
    $('pulseDivergence').disabled=!next;
    if(!next){
      stop();model=chosen=null;points=[];selected=null;
      $('pulseScore').textContent=t('Unavailable');$('pulseChart').replaceChildren();return;
    }
    const previous=model,keep=chosen?.coin.id;
    const same=latest===core.time(stamp)&&previous?.n===next.n;
    const seek=+$('pulseSeek').value,wasPlaying=!!timer;
    model=next;
    latest=core.time(stamp||state.snapshot.snapshot);
    const {groups,n,main}=model;
    $('homeTitle').textContent=headline(main,btc,groups[main].length);
    $('pulseCoverage').textContent=t('Excluding BTC, including stablecoins. {n} flat or tied.',{n:groups.flat.length});
    const container=$('pulseGroups'),bar=$('pulseBar');
    const focus=document.activeElement?.dataset.group;
    container.replaceChildren();bar.replaceChildren();
    for(const key of ['down','middle','up','flat']){
      const size=groups[key].length;
      if(!size)continue;
      const b=button('','',()=>selectGroup(key));
      b.dataset.group=key;b.append(el('b','',String(size),false),el('span','',groupLabel(key,btc)));
      container.append(b);
      const segment=el('i');segment.dataset.group=key;segment.style.flex=String(size);bar.append(segment);
      if(focus===key)b.focus({preventScroll:true});
    }
    const key=previous&&Math.sign(previous.btc)===Math.sign(btc)&&groups[selected]?.length?selected:main;
    const focused=document.activeElement?.dataset.coin,selectFocused=document.activeElement===$('pulseExamples').querySelector('select');
    selectGroup(key,keep);
    if(selectFocused)$('pulseExamples').querySelector('select')?.focus({preventScroll:true});
    if(focused)Array.from($('pulseExamples').children).find(b=>b.dataset.coin===focused)?.focus({preventScroll:true});
    if(same&&keep===chosen.coin.id&&seek>=0&&seek<points.length-1&&!$('pulseControls').hidden){
      show(seek);
      if(wasPlaying)play();
    }
  }
  function play(){
    if(+$('pulseSeek').value===points.length-1)show(0);
    $('pulsePlay').textContent=t('Pause');
    timer=setInterval(()=>{
      const next=+$('pulseSeek').value+1;
      if(next>=points.length||document.hidden||$('homeIntro').hidden||document.querySelector('dialog[open]')){stop();return;}
      show(next);if(next===points.length-1)stop();
    },900);
  }
  function install(){
    $('pulseAsset').addEventListener('click',()=>openAsset(chosen.coin.id));
    document.querySelector('[data-orbit=bitcoin]').addEventListener('click',()=>openAsset('bitcoin'));
    $('pulseSeek').addEventListener('input',e=>{stop();show(+e.target.value);});
    $('pulseNow').addEventListener('click',()=>{stop();show(points.length-1);});
    $('pulsePlay').addEventListener('click',()=>timer?stop():play());
    new ResizeObserver(()=>{if(!$('pulseChart').hidden)plot();}).observe($('pulseChart').parentElement);
  }
  return {market,series,score,gaps,install,update,stop};
})();
if(typeof module==='object'&&module.exports)module.exports=OrbitPulse;
