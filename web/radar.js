'use strict';
// Pure decoders also run in the node tests. No network or provider configuration.
const OrbitRadar=(()=>{
  const core=typeof module==='object'&&module.exports?require('./core.js'):OrbitCore;
  const modes={broad:'Broad advance',bitcoin:'Bitcoin in front',split:'Divided market',stress:'Broad sell-off',mixed:'Mixed market'};
  const names={ai:'AI',defi:'DeFi',l1:'Layer 1',l2:'Layer 2',rwa:'Real-world assets',infra:'Infrastructure',memes:'Memecoins'};
  const sizes={ai:7,defi:10,l1:9,l2:6,rwa:4,infra:4,memes:8};
  const status={live:'Above threshold',failed:'False start',ended:'Rebound ended',interrupted:'Tracking interrupted'};
  const pages={radar:'Market',breadth:'Participation',sectors:'Sectors',fragility:'Fragility',reliability:'Reliability',
    changes:'Watchlist',briefing:'Briefing',replay:'Replay',report:'Daily report'};
  const key='orbit.visit.v1';
  const dateMs=core.time;
  const utc=s=>typeof s==='string'&&/(Z|\+00:00)$/.test(s)?dateMs(s):null;
  const count=(n,max=1000,min=0)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
  const move=x=>Number.isFinite(x)&&x>=-100;
  const hash=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s);
  const asset=id=>typeof id==='string'&&core.ID.test(id);
  const members=ids=>Array.isArray(ids)&&ids.length<=1000&&new Set(ids).size===ids.length&&ids.every(id=>id!=='bitcoin'&&asset(id));
  const kind=s=>typeof s==='string'&&([core.ROTATIONS,core.HISTORY,core.PATTERNS].some(map=>Object.hasOwn(map,s))||/^(high|low)-(1h|24h|7d|30d)$/.test(s));
  const summary=r=>['fr','en'].every(k=>typeof r?.[k]==='string'&&/^[\p{L}0-9 .,:·%’\-]{1,1000}$/u.test(r[k]));
  function validFrame(data,archive,at){
    const {market:m,sectors,wave:w}=data;
    if(m!==null&&(!count(m?.n,1000,20)||typeof m.mode!=='string'||!Object.hasOwn(modes,m.mode)||
       !['up','down','ahead'].every(k=>count(m[k],m.n))||m.up+m.down>m.n||!move(m.median)||!move(m.btc)||
       !Number.isFinite(m.spread)||m.spread<0))return false;
    if(!Array.isArray(sectors))return false;
    if(archive&&!sectors.length)return m===null&&w===null;
    if(sectors.length!==7||new Set(sectors.map(s=>s?.key)).size!==7)return false;
    const seen=new Set(),available=sectors.filter(s=>s?.rank!==null);
    for(const s of sectors){
      if(typeof s?.key!=='string'||!Object.hasOwn(names,s.key)||s.size!==sizes[s.key]||!members(s.ids)||
        s.ids.length>s.size||s.ids.some(id=>seen.has(id)))return false;
      s.ids.forEach(id=>seen.add(id));
      if(s.ids.length>=3&&s.ids.length*5>=3*s.size){
        if(!move(s.now)||!move(s.before)||!count(s.ahead,s.ids.length)||
           s.rank!==1+available.filter(x=>x?.now>s.now).length||s.prior!==1+available.filter(x=>x?.before>s.before).length)return false;
      }else if(!['rank','prior','now','before','ahead'].every(k=>s[k]===null))return false;
    }
    if(w===null)return true;
    if(!count(w?.size,1000,12)||!count(w.covered,w.size)||!count(w.above,w.covered))return false;
    if(archive)return count(w.crossed,w.size)&&count(w.failed,w.crossed);
    const start=utc(w.start);
    if(start===null||start>at||at-start>86400000||!Array.isArray(w.hits)||w.hits.length>w.size||
       !members(w.hits.map(h=>h?.id))||w.thin!==(w.above&&w.covered*5>=4*w.size?w.above*10<w.covered:null))return false;
    return w.hits.every(h=>{
      const begin=utc(h.start),end=utc(h.last);
      return typeof h.status==='string'&&Object.hasOwn(status,h.status)&&begin!==null&&end!==null&&
        start<begin&&begin<=end&&end<=at&&(h.change===null||begin<end&&move(h.change)&&h.change<=100000)&&
        (h.status!=='live'||at-end<=600000)&&(h.status!=='failed'||end>begin&&end-begin<=3600000)&&
        (h.status!=='ended'||end-begin>3600000);
    });
  }
  function normalize(data,at,seq,seals,since){
    if(data?.version!==1||!validFrame(data,false,at)||!summary(data.preview)||
       !Array.isArray(data.hours)||data.hours.length>24||!Array.isArray(data.reports)||data.reports.length>30)return null;
    function frame(f){
      const time=utc(f?.at);
      return time!==null&&time>=since&&time<at&&count(f.seq,seq-1,1)&&hash(f.hash)&&validFrame(f,true,at)
        &&f.active&&typeof f.active==='object'&&!Array.isArray(f.active)&&Object.entries(f.active).every(([k,ids])=>kind(k)&&members(ids));
    }
    const hour=Math.floor(at/3600000);
    let last=hour;
    for(const f of data.hours){
      if(!frame(f))return null;
      const h=Math.floor(utc(f.at)/3600000);
      if(h>=last||h<hour-24)return null;
      last=h;
    }
    if(!data.reports.every((r,i)=>summary(r)&&hash(r.hash)&&seals[i]?.hash===r.hash&&seals[i].day===r.day&&
       (r.close===null?seals[i].collections===0:frame(r.close)&&r.close.at.slice(0,10)===r.day)))return null;
    return data;
  }

  // Only the last local watchlist snapshot survives a new document. Keep the
  // reference fixed during refreshes, even if the user switches timeframe.
  function decodeVisit(raw,now){
    const obs=typeof module==='object'&&module.exports?require('./observatory.js'):OrbitObservatory;
    if(!raw||raw.v!==1||raw.context!=null&&!obs.contextValid(raw.context,raw.at)||!count(raw.at,now,1)||!Array.isArray(raw.rows)||raw.rows.length>50)return null;
    const seen=new Set();
    for(const row of raw.rows){
      if(!asset(row?.id)||seen.has(row.id)||!count(row.time,raw.at,raw.at-600000)||
         !Number.isFinite(row.price)||row.price<=0||row.phase!==null&&!(typeof row.phase==='string'&&Object.hasOwn(core.ROTATIONS,row.phase))||
         row.signals!==null&&(!Array.isArray(row.signals)||row.signals.length>3||!row.signals.every(kind)))return null;
      seen.add(row.id);
    }
    return raw;
  }
  function capture(snapshot,selected,now){
    const at=dateMs(snapshot?.status?.coingecko_markets?.fetched_at);
    if(at===null||at>now||!snapshot.status.coingecko_markets.ok||!core.sourceState(snapshot,'coingecko_markets',now).usable)return null;
    const analysis=core.analyze(snapshot,'24h',now,'all'),rows=[];
    const btc=snapshot.coins.find(c=>c.id==='bitcoin'),btcTime=dateMs(btc?.last_updated);
    for(const c of snapshot.coins){
      const time=dateMs(c.last_updated);
      if(!selected.has(c.id)||time===null||time>at||!core.quoteState(snapshot,c,now).usable||!(c.current_price>0))continue;
      const a=analysis.byId.get(c.id);
      const phase=btcTime!==null&&btcTime<=at&&Math.abs(time-btcTime)<=60000?a?.rotation?.phase??null:null;
      const signals=a?.available&&a.activityZ!==null?a.events.map(e=>e.pattern||(e.kind==='activity'?'volume':a.priceZ>0?'high-24h':'low-24h')):null;
      rows.push({id:c.id,time,price:c.current_price,phase,signals});
    }
    return rows.length?decodeVisit({v:1,at,rows},now):null;
  }
  function compare(old,row){
    if(!row||!old||row.id!==old.id||row.time<=old.time)return null;
    const change=100*(row.price/old.price-1);
    const phase=old.phase&&row.phase&&old.phase!==row.phase?[old.phase,row.phase]:null;
    const signals=old.signals&&row.signals;
    return {change:move(change)&&change<=100000?change:null,phase,
      added:signals?row.signals.filter(k=>!old.signals.includes(k)):null,
      removed:signals?old.signals.filter(k=>!row.signals.includes(k)):null};
  }
  let previous,current=null,stored=true,disabled=false,signature=null;
  if(typeof window!=='undefined')window.addEventListener('storage',event=>{
    if(event.key===OrbitObservatory.storage){
      brief();
      if(location.hash==='#briefing'&&$('insightDialog').open)renderInsight();
      return;
    }
    if(event.key!==key&&event.key!==null)return;
    const optOut=readStorage(key,null)?.disabled===true;
    if(optOut===disabled)return;
    disabled=optOut;previous=null;signature=null;current=null;brief();
    if($('insightDialog').open&&insight.view==='radar')renderInsight();
  });
  function visit(){
    if(previous===undefined){
      try{
        const raw=JSON.parse(localStorage.getItem(key));
        disabled=raw?.disabled===true;previous=decodeVisit(raw,Date.now());
      }catch{previous=null;stored=false;}
    }
    if(disabled||document.hidden)return;
    const selected=state.selected;
    const stamp=state.snapshot?.status?.coingecko_markets?.fetched_at;
    const sig=JSON.stringify([stamp,!!historical(),state.error,...selected]);
    if(sig===signature)return;
    signature=sig;
    current=selected.size&&!state.error&&historical()?capture(state.snapshot,selected,Date.now()):null;
    if(current)current.context=OrbitObservatory.context(historical().research);
    try{
      if(!selected.size){localStorage.removeItem(key);previous=null;}
      else if(current)localStorage.setItem(key,JSON.stringify(current));
      else{
        const saved=decodeVisit(readStorage(key,null),Date.now());
        if(saved&&saved.rows.some(r=>!selected.has(r.id))){
          saved.rows=saved.rows.filter(r=>selected.has(r.id));localStorage.setItem(key,JSON.stringify(saved));
        }
      }
      stored=true;
    }catch{stored=false;}
  }
  function brief(full=null){
    OrbitObservatory.brief(previous,current,compare,disabled,full);
  }
  function route(value){
    const found=/^#(radar|sectors|changes|breadth|briefing|fragility|reliability|replay(?:\/[1-9]\d{0,14})?|report(?:\/\d{4}-\d{2}-\d{2})?)$/.exec(value);
    return found?found[1].split('/'):null;
  }

  function navigate(url,focus){
    history.replaceState(null,'','#'+url);renderInsight();
    $('insightDialog').scrollTop=0;$(focus)?.focus({preventScroll:true});
  }
  function link(label,url){
    const l=el('a','text-button',label);l.href='#'+url;return l;
  }
  function header(title,value){
    const head=el('div','insight-heading');
    head.append(el('h3','',title),el('b','',value,false));return head;
  }
  function card(box){
    const section=el('section','result-row radar-row');box.append(section);return section;
  }
  function liveName(id){
    const c=byId(id);
    if(!c)return el('b','',id,false);
    const b=button('','text-button',()=>openAsset(id));b.textContent=c.name;b.id='radar-asset-'+id;
    return b;
  }
  function market(box,m){
    if(!m){box.append(insightNote('Market regime unavailable for this observation.'));return;}
    const summary=el('section','radar-summary');
    summary.append(header(modes[m.mode],'24H · USD'),insightNote(t('{up} of {n} assets gained in USD. {ahead} beat BTC.',m)));
    const meter=el('progress','radar-meter');meter.max=m.n;meter.value=m.up;
    meter.setAttribute('aria-label',t('Rising assets excluding BTC'));
    const line=el('div','metric-line');
    line.append(metric('Median',pct(m.median)),metric('Bitcoin',pct(m.btc)),metric('Interquartile range',decimal(m.spread,1)+' pts'));
    summary.append(meter,line);box.append(summary);
  }
  function wave(box,w,data){
    box.append(el('h3','','Reversals against BTC'));
    if(!w){
      box.append(insightNote('No active wave. Tracking starts when at least 60% of 20 or more assets trail BTC by over 0.5% on 24H.'));
      return;
    }
    const failed=w.hits.filter(h=>h.status==='failed').length;
    const line=el('div','metric-line');
    line.append(metric('Above +0.5%',w.covered?w.above+'/'+w.covered:t('Unavailable')),metric('First crossings',String(w.hits.length)),metric('False starts',String(failed)));
    box.append(insightNote(t('Weakness detected {date}. {covered} of {size} original assets still measurable.',{date:date(w.start),...w})),line);
    if(w.thin)box.append(el('p','radar-alert','Narrow rebound. Fewer than one in ten measured assets exceed +0.5%.'));
    else if(w.covered*5<w.size*4)box.append(insightNote('Too few quotes to assess participation.'));
    if(!w.covered&&!w.hits.length)return;
    if(!w.hits.length){box.append(insightNote('Waiting for a 24H return above +0.5% against BTC.'));return;}
    box.append(insightNote('The threshold uses rolling 24H returns. A fall back to +0.5% or below within one hour is a false start. Changes below run from the crossing to the last tracked quote.'));
    for(const h of w.hits){
      const section=card(box),head=el('div','insight-heading');
      head.append(liveName(h.id),el('b',h.status==='failed'?'radar-alert':'',status[h.status]));
      section.append(head);OrbitObservatory.hit(section,data?.quality[h.id]);
      section.append(insightNote(date(h.start)+' → '+date(h.last)),
        el('span','radar-since',t('Since crossing vs BTC')+' · '+pct(h.change)+' · '+t('{n} min',{n:Math.floor((utc(h.last)-utc(h.start))/60000)}),false));
    }
  }
  function sectors(box,items,data){
    if(!items.length){box.append(insightNote('Sector data unavailable for this observation.'));return;}
    box.append(insightNote('Median return against BTC. Ranks compare the last 24 hours with the preceding six days using the same assets. Baskets are partial and do not overlap.'));
    for(const s of items){
      const row=card(box);
      const change=s.prior-s.rank;
      const title=(s.rank===null?'':'#'+s.rank+'  ')+t(names[s.key]);
      row.append(header(title,t('{n}/{size} covered',{n:s.ids.length,size:s.size})));
      if(s.rank===null)row.append(insightNote('Requires at least three members and 60% coverage.'));
      else{
        const line=el('div','metric-line');
        line.append(metric('Last 24 hours',pct(s.now)),metric('First six days',pct(s.before)),
          metric('Rank change',(change>0?'↑ ':change<0?'↓ ':'')+Math.abs(change)));
        row.append(line,insightNote(t('{n} of {total} ahead of BTC over 24H',{n:s.ahead,total:s.ids.length})));
      }
      OrbitObservatory.sector(row,data?.sectors[s.key]);
      if(s.ids.length)row.append(el('small','radar-ids',s.ids.join(' · '),false));
    }
  }
  function visits(box){
    box.append(el('h3','','Since your last visit'),insightNote('One local record per browser contains your watchlist IDs, USD prices, dates, signals and market context. Comparisons use the full market on 24H.'));
    const control=button(disabled?'Enable comparison':'Clear and disable comparison','text-button',()=>{
      try{
        if(disabled)localStorage.removeItem(key);
        else{localStorage.setItem(key,JSON.stringify({disabled:true}));localStorage.removeItem(OrbitObservatory.storage);}
        disabled=!disabled;previous=null;signature=null;current=null;stored=true;visit();brief();
      }catch{stored=false;}
      renderInsight();
    });
    control.id='radar-privacy';box.append(control);
    if(!disabled)box.append(link('Local alerts','briefing'));
    if(!stored)box.append(insightNote('Browser storage is unavailable.'));
    if(disabled)return;
    if(!state.selected.size){box.append(insightNote('Add assets to compare them on your next visit.'));return;}
    if(!current){box.append(insightNote('Aligned comparisons unavailable'));return;}
    if(!previous||!stored){if(stored)box.append(insightNote('First observation saved. Come back after a new quote.'));return;}
    for(const id of state.selected){
      const row=card(box),head=el('div','insight-heading');
      const old=previous.rows.find(r=>r.id===id),now=current.rows.find(r=>r.id===id),diff=compare(old,now);
      head.append(liveName(id));row.append(head);
      if(!diff){
        row.append(insightNote(!now?'Current price unavailable':!old?'No earlier quote on this device.':'Waiting for a newer quote.'));continue;
      }
      head.append(el('b','',pct(diff.change)+' · USD',false));
      row.append(insightNote(clock(new Date(old.time).toISOString())+' → '+clock(new Date(now.time).toISOString())));
      if(diff.phase)row.append(el('span','radar-since',diff.phase.map(journalLabel).join(' → '),false));
      if(diff.added===null)row.append(insightNote('Signal comparison unavailable.'));
      else if(diff.added.length||diff.removed.length){
        for(const [label,list] of [['New',diff.added],['Ended',diff.removed]])if(list.length)
          row.append(insightNote(t(label)+' · '+list.map(journalLabel).join(', ')));
      }else row.append(insightNote('No change in price or activity signals.'));
    }
  }
  function choose(box,label,options,selected){
    const wrapper=el('label','research-label',label);
    const select=el('select','research-scope');select.id='radar-choice';
    for(const [value,title] of options){
      const option=el('option','',title,false);option.value=value;option.selected=value===selected;select.append(option);
    }
    select.addEventListener('change',()=>navigate(select.value,'radar-choice'));
    wrapper.append(select);box.append(wrapper);
  }
  const clock=iso=>iso.slice(0,10)+' · '+iso.slice(11,19)+' UTC';
  function replay(box,data,seq){
    const frames=[...new Map([...data.hours,...data.reports.map(r=>r.close)].filter(Boolean).map(f=>[String(f.seq),f])).values()];
    box.append(insightNote('Last recorded market observation in each of the past 24 closed UTC hours and up to 30 closed days. Hours without data are omitted.'));
    const f=seq?frames.find(x=>String(x.seq)===seq):frames[0];
    if(!f){
      box.append(insightNote(seq?'Observation outside the public replay.':'No closed period with data yet.'));
      if(frames.length)box.append(link('Latest replay','replay'));return;
    }
    choose(box,'Observation',frames.map(x=>['replay/'+x.seq,clock(x.at)]),'replay/'+f.seq);
    box.append(link('Link to this observation','replay/'+f.seq));
    market(box,f.market);
    if(f.wave)box.append(insightNote(t('{above}/{covered} above threshold · {failed} false starts in {crossed} crossings',f.wave)));
    box.append(el('h3','','Signals active at that time'),insightNote('CoinGecko IDs at the time of collection. An asset may appear in several groups.'));
    const groups=Object.entries(f.active).sort((a,b)=>b[1].length-a[1].length);
    if(!groups.length)box.append(insightNote('No active signal recorded.'));
    for(const [k,ids] of groups){
      const row=card(box);
      row.append(header(journalLabel(k),String(ids.length)),el('small','radar-ids',ids.join(' · '),false));
    }
    box.append(el('code','seal',f.hash,false),el('h3','','Sectors'));
    sectors(box,f.sectors);
  }
  function download(report){
    const lang=OrbitI18n.language;
    const md=['# Orbit · '+report.day+' UTC',report[lang],t('Source')+' · [CoinGecko](https://www.coingecko.com/) · [Orbit](https://orbit.l0g.fr/#report/'+report.day+')',
      '['+t('Methodology')+'](https://orbit.l0g.fr/docs/'+(lang==='fr'?'':'en/')+'#radar)','SHA-256 · '+report.hash].join('\n\n')+'\n';
    const a=el('a');a.href=URL.createObjectURL(new Blob([md],{type:'text/markdown;charset=utf-8'}));
    a.download='orbit-'+report.day+'-'+lang+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  function report(box,data,day){
    const reports=data.reports,r=day?reports.find(item=>item.day===day):null;
    if(day&&!r){box.append(insightNote('This day is unavailable in the public archive.'),link('Daily report','report'));return;}
    const options=[['report',t('Today · provisional')],...reports.map(item=>['report/'+item.day,item.day+' UTC'])];
    choose(box,'Daily report',options,r?'report/'+day:'report');
    box.append(el('p','radar-summary radar-copy',(r||data.preview)[OrbitI18n.language],false),
      insightNote('Source · CoinGecko. Orbit counts new episodes across all assets except BTC. Coverage can vary during the day.'));
    if(!r){
      box.append(insightNote('The first collection after midnight UTC closes the previous day. An incomplete day covers only the observations received.'));
      if(reports.length)box.append(link('Last closed day','report/'+reports[0].day));return;
    }
    const links=el('div','seal-links');
    links.append(link('Report link','report/'+r.day),link('Episode counts','research/'+r.day));
    if(r.close)links.append(link('Replay','replay/'+r.close.seq));
    links.append(button('Download Markdown','text-button',()=>download(r)));
    box.append(links,el('code','seal',r.hash,false));
    if(r.close)market(box,r.close.market);
  }
  function render(box){
    const [page,id]=route(location.hash)||['radar'];
    const nav=el('div','radar-tabs');nav.setAttribute('role','group');nav.setAttribute('aria-label','Orbit Radar');
    for(const [key,name] of Object.entries(pages)){
      const b=button(name,'',()=>navigate(key,'radar-'+key));
      b.id='radar-'+key;b.setAttribute('aria-pressed',String(page===key));nav.append(b);
    }
    box.append(nav);
    const research=historical()?.research,radar=research?.radar;
    if(page==='changes')visits(box);
    else if(!radar)box.append(insightNote('Radar data unavailable for this observation.'));
    else if(page==='briefing')brief(box);
    else if(['breadth','fragility','reliability'].includes(page)){
      if(research.observatory)OrbitObservatory[page](box,research.observatory);
      else box.append(insightNote('Radar data unavailable for this observation.'));
    }
    else if(page==='replay')replay(box,radar,id);
    else if(page==='report')report(box,radar,id);
    else{
      box.append(insightNote(t('Full market excluding BTC · {date}',{date:clock(research.observed)})));
      if(page==='sectors')sectors(box,radar.sectors,research.observatory);
      else{
        market(box,radar.market);
        const first=radar.sectors.filter(s=>s.rank===1);
        if(first.length&&radar.sectors.filter(s=>s.rank!==null).length>=2)
          box.append(link(t(first[0].now<=0?'Relative resilience':'Leading baskets')+' · '+first.map(s=>t(names[s.key])).join(', ')+'  →','sectors'));
        wave(box,radar.wave,research.observatory);
      }
    }
    const method=el('a','text-button radar-method','Radar methodology');
    const section=['breadth','fragility','reliability','briefing'].includes(page)?'observatory':'radar';
    method.href=(OrbitI18n.language==='fr'?'./docs/#':'./docs/en/#')+section;
    box.append(method);
  }
  return {render,normalize,route,visit,capture,compare,decodeVisit,brief,names,liveName};
})();
if(typeof module==='object'&&module.exports)module.exports=OrbitRadar;
