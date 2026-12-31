// Only loaded by the opt-in loopback preview. The report stays in this tab.
'use strict';
(()=>{
  const names={bitcoin:'BTC',ethereum:'ETH',solana:'SOL',chainlink:'LINK',bittensor:'TAO',
    'dex:ethereum':'ETH','dex:chainlink':'LINK'};
  const tr=(fr,en)=>OrbitI18n.language==='fr'?fr:en;
  const node=(tag,text='')=>{const el=document.createElement(tag);el.textContent=text;return el;};
  const open=node('button'),dialog=node('dialog'),heading=node('div'),title=node('h2'),close=node('button','×');
  const picker=node('input'),note=node('p'),output=node('div'),clear=node('button');
  const importFile=node('button'),tools=node('div'),guide=node('button');
  open.id='privateStudy';dialog.id='privateReport';title.id='privateHeading';
  heading.className='dialog-heading';dialog.setAttribute('aria-labelledby',title.id);
  open.setAttribute('aria-haspopup','dialog');picker.type='file';picker.accept='.json';
  tools.className='private-tools';picker.hidden=true;note.id='privateHelp';
  guide.setAttribute('aria-controls',note.id);
  guide.onclick=()=>{note.hidden=!note.hidden;guide.setAttribute('aria-expanded',String(!note.hidden));};
  importFile.onclick=()=>picker.click();
  tools.append(importFile,clear,guide,picker);
  heading.append(title,close);dialog.append(heading,tools,note,output);
  $('bubbleMotion').before(open);document.body.append(dialog);
  let report=null,invalid=false,generation=0,featured=null;

  const time=at=>new Date(at*1000).toISOString().slice(0,16).replace('T',' ')+' UTC';
  const int=x=>Number.isSafeInteger(x)&&x>=0;
  const validMetric=m=>int(m.n)&&(m.n?Number.isFinite(m.median):m.median===null);
  const labels={
    verified:['Vérifié','Verified'],unverified:['Non vérifié','Unverified'],blocked:['Écart exclu','Excluded'],
    missing:['Paire absente sur ce cycle','No pair this cycle'],unaligned:['Transactions décalées','Trades too far apart'],reused:['Transaction déjà comptée','Reused trade'],
    operational:['Marché ouvert','Market open'],fragmented:['Fragmentation sous restriction','Fragmentation under restrictions'],
    price_only:['Prix comparables sous surveillance','Comparable prices under review'],
    expired:['Transactions expirées','Expired trades'],interrupted:['Nouvelle suspension','Halted again'],
    limit_only:['Ordres limites uniquement','Limit orders only'],cancel_only:['Annulations uniquement','Cancellations only'],
    post_only:['Ordres passifs uniquement','Post only'],auction_mode:['Enchères','Auction mode'],
    unavailable:['Flux de transactions indisponible','Trade feed unavailable'],invalid:['Réponse invalide','Invalid response'],
    empty:['Aucune transaction dans la fenêtre','No trade in window'],no_price:['Prix absent des transactions','Price absent from trades'],
    later_only:['Prix observé seulement après le relevé','Price observed only later'],
    outside_window:['Prix hors fenêtre de 60 s','Price outside 60s window'],
    not_checked:['Contrôle non lancé, aucune paire Slinky comparable','Trade check skipped, no comparable Slinky pair'],
    matched:['Prix retrouvé','Matched price'],latest:['Transactions consultées','Trades checked'],
    monitoring:['Reprise sous surveillance','Reopening monitored'],incident:['Incident en cours','Open incident'],unknown:['Contrôle indisponible','Check unavailable'],
    stale:['Cours ancien, sans transaction récente','Stale quote, no recent trade'],unmatched:['Prix non retrouvé','Unmatched price'],
    restricted:['Marché restreint','Restricted market'],halted:['Suspension de cotation signalée','Reported trading halt'],
    transfers:['Transferts perturbés','Transfers disrupted'],deposit:['Dépôts suspendus','Deposits suspended'],
    withdrawal:['Retraits suspendus','Withdrawals suspended'],pending:['En attente','Pending'],censored:['Hors fenêtre','Outside window']
  };
  const msg=k=>tr(...labels[k]);
  const stages={
    trading:['Reprise à confirmer','Trading unconfirmed','!'],
    transfers:['Transferts en attente','Transfers pending','!'],
    watch:['Sous surveillance','Under review','…'],
    unknown:['Contrôle incomplet','Check incomplete','?'],
    missing:['Prix à vérifier','Prices unverified','?'],
    wide:['Écart ≥ 10 pb','Gap ≥ 10 bp','↔'],
    waiting:['Retour à confirmer','Awaiting checks','…'],
    first:['Retour 1/2','Recovery 1/2','½'],
    confirmed:['Retour confirmé','Recovery confirmed','✓']
  };
  const stageLabel=k=>tr(...stages[k]);
  const venues=['Coinbase','Bitstamp'];
  const codes=['verified','unverified','blocked','missing','unaligned','reused','expired','fragmented','price_only'];
  const flags=['monitoring','incident','unknown','stale','unmatched','restricted','halted','transfers','deposit','withdrawal'];
  const validRef=x=>typeof x==='string'&&/^[a-z0-9]{12}$/.test(x);
  const markets=['operational','restricted','halted','unknown'];
  const modes=['limit_only','post_only','cancel_only','auction_mode'];
  const evidence=['not_checked','latest','matched','invalid','unavailable','empty','no_price','later_only','outside_window'];
  const restrictions=['restricted','transfers','deposit','withdrawal'];
  const measures=['trading','convergence','transfers'];
  const hours=['1','6','24'];
  const events={
    halt:['Cotation suspendue','Trading halted','trading'],resume:['Reprise confirmée','Trading resumed','trading'],
    lock:['Transferts perturbés','Transfers disrupted','transfers'],restore:['Transferts rétablis','Transfers restored','transfers'],
    split:['Début de fragmentation','Fragmentation began','prices'],converged:['Prix rapprochés','Prices converged','prices']
  };
  const eventTitle=k=>tr(events[k][0],events[k][1]);
  function validTimeline(s,r){
    const {timeline,impact}=s.fragmentation,stamp=x=>int(x)&&x>=r.start&&x<=r.at;
    if(!Array.isArray(timeline)||timeline.length>16||!impact||typeof impact!=='object'||Array.isArray(impact))return false;
    let total=0;
    for(const [kind,group] of Object.entries(impact)){
      if(!Object.hasOwn(events,kind))return false;
      let count;
      for(const h of hours){
        const x=group[h];
        if(![x.n,x.ranked,x.unusual,x.pending,x.missing,x.censored].every(int)||x.unusual>x.ranked||
           x.ranked>x.n||!validMetric(x)||(r.finished&&x.pending))return false;
        const n=x.n+x.pending+x.missing+x.censored;
        if(!n||n>r.slots||(count!==undefined&&count!==n))return false;
        count=n;
      }
      total+=count;
    }
    if(timeline.length!==Math.min(total,16)||s.key.startsWith('dex:')&&total)return false;
    const seen=new Set();
    const valid=timeline.every((e,i)=>{
      const key=e.at+'/'+e.kind;
      if(!stamp(e.at)||(i&&e.at>timeline[i-1].at)||typeof e.kind!=='string'||!Object.hasOwn(impact,e.kind)||
          seen.has(key)||![...venues,'pair'].includes(e.venue)||
          (events[e.kind][2]==='prices'&&e.venue!=='pair')||
          (e.base!==null&&(!stamp(e.base)||e.base<e.at||e.base>e.at+600)))return false;
      seen.add(key);
      if(e.high!==undefined||e.bps!==undefined){
        if(e.kind!=='split'||!venues.includes(e.high)||!Number.isFinite(e.bps)||e.bps<10||e.bps>10000)return false;
      }
      return hours.every(h=>{
        const m=e[h],summary=impact[e.kind][h],due=(e.base??e.at)+Number(h)*3600;
        if(m.status!=='measured')return ['pending','censored','missing'].includes(m.status)&&summary[m.status]>0;
        return summary.n>0&&e.base!==null&&stamp(m.at)&&m.at>=due&&m.at<=due+600&&Number.isFinite(m.usd)&&
          (s.key==='bitcoin'?m.vs_btc===null:Number.isFinite(m.vs_btc))&&int(m.n)&&m.n<=r.slots&&
          (m.n<24?m.p90===null:Number.isFinite(m.p90)&&m.p90>=0&&summary.ranked>0);
      });
    });
    if(!valid)return false;
    // Older events may have rolled off the timeline, but visible counts must still fit.
    return Object.entries(impact).every(([kind,group])=>hours.every(h=>{
      const xs=timeline.filter(e=>e.kind===kind).map(e=>e[h]),x=group[h];
      const measured=xs.filter(m=>m.status==='measured'),ranked=measured.filter(m=>m.p90!==null);
      const unusual=ranked.filter(m=>Math.abs(m.usd)>m.p90).length;
      return unusual<=x.unusual&&ranked.length-unusual<=x.ranked-x.unusual&&
        measured.length-ranked.length<=x.n-x.ranked&&
        ['pending','missing','censored'].every(k=>xs.filter(m=>m.status===k).length<=x[k]);
    }));
  }
  function validFragmentation(s,r){
    const {count,summary:m,clocks}=s.fragmentation;
    if(!int(count)||count>s.checked-s.verified_count||(!count&&m!==null))return false;
    if(m!==null){
      const {high,low,high_counts:n}=m;
      if(!venues.includes(high)||!venues.includes(low)||high===low||!int(m.at)||m.at<r.start||m.at>r.at||
         ![n[high],n[low]].every(int)||!n[high]||n[high]+n[low]!==count||
         ![m.bps,m.median,m.maximum].every(x=>Number.isFinite(x)&&x>=10&&x<=10000&&x<=m.maximum))return false;
      const last=s.history.find(x=>x.verdict==='fragmented');
      if(last&&['at','high','low','bps'].some(k=>last[k]!==m[k]))return false;
    }
    return measures.every(key=>{
      const rows=clocks[key],pair=key==='convergence';
      return Array.isArray(rows)&&rows.length<=12&&(!pair||rows.length<=count)&&rows.every(x=>{
        if((pair?x.venue!=='pair':!venues.includes(x.venue))||!int(x.start)||!x.start||x.start>r.at||
           !(x.basis==='observed'?x.start>=r.start:x.basis==='announced'&&!pair&&x.status==='measured'))return false;
        if(x.status==='measured')return int(x.end)&&x.start<x.end&&x.end<=r.at&&x.seconds===x.end-x.start;
        return x.end===null&&x.seconds===null&&(x.status===(r.finished?'censored':'pending')||pair&&x.status==='interrupted');
      });
    });
  }
  function validStudy(s,r){
    const stamp=x=>int(x)&&x>=r.start&&x<=r.at,venue=x=>venues.includes(x.venue);
    if(!Array.isArray(s.transitions)||s.transitions.length>24||!s.transitions.every(t=>
      venue(t)&&stamp(t.at)&&markets.includes(t.market)&&(t.mode===null||modes.includes(t.mode))&&
      Array.isArray(t.limits)&&t.limits.length<=3&&t.limits.every(k=>restrictions.includes(k))))return false;
    if(!Array.isArray(s.rejections)||s.rejections.length>80||!s.rejections.every(x=>
      (venue(x)||x.venue==='pair')&&stamp(x.at)&&int(x.count)&&x.count>0&&x.count<=s.checked&&
      [...flags,...codes,...evidence,...modes].includes(x.reason)))return false;
    if(!Array.isArray(s.reopenings)||s.reopenings.length>12||!s.reopenings.every(x=>
      venue(x)&&stamp(x.detected)&&int(x.trade)&&x.trade<=x.detected&&x.detected-x.trade<=300&&
      (x.announced===null||int(x.announced)&&x.announced<x.trade)&&
      (x.status==='normalized'?stamp(x.normalized)&&x.normalized>x.detected&&x.seconds===x.normalized-x.detected&&x.interrupted===null:
        x.seconds===null&&x.normalized===null&&(x.status==='interrupted'?stamp(x.interrupted)&&x.interrupted>x.detected:
          x.interrupted===null&&x.status===(r.finished?'censored':'pending')))))return false;
    const q=s.quality,f=s.fragmentation.current;
    if(!validFragmentation(s,r)||!validTimeline(s,r))return false;
    if(q.verdict!=='fragmented')return f===null;
    const a=q.venues.Coinbase.matched,b=q.venues.Bitstamp.matched;
    const causes=venues.flatMap(v=>q.venues[v].flags);
    return s.fragmentation.count>0&&int(a)&&int(b)&&causes.some(x=>restrictions.includes(x))&&causes.every(x=>x==='monitoring'||restrictions.includes(x))&&
      f.first===Math.min(a,b)&&f.last===Math.max(a,b)&&f.last-f.first<=60&&q.at-f.first<=300&&
      f.bps>=10&&f.bps===s.history[0]?.bps&&s.history[0].verdict==='fragmented';
  }
  function validateQuality(s,r){
    const q=s.quality,stamp=x=>int(x)&&x>0&&x<=r.at,optional=x=>x===null||stamp(x);
    if(!codes.includes(q.verdict)||!optional(q.at)||!Array.isArray(s.incidents)||s.incidents.length>20||
        !s.incidents.every(i=>venues.includes(i.venue)&&flags.includes(i.kind)&&(i.ref===''||validRef(i.ref))&&
          optional(i.announced)&&stamp(i.seen)&&stamp(i.last_seen)&&i.last_seen>=i.seen&&optional(i.cleared)&&
          hours.every(h=>['censored','pending','missing'].includes(i[h].status)||
            (i[h].status==='measured'&&stamp(i[h].at)&&Number.isFinite(i[h].usd)&&
              (i[h].vs_btc===null||Number.isFinite(i[h].vs_btc))))))return false;
    if(q.verdict==='unverified')return q.at===null&&Object.keys(q.venues).length===0;
    if(!stamp(q.at)||q.at<r.start||s.key.startsWith('dex:')||Object.keys(q.venues).length!==2)return false;
    for(const name of venues){
      const v=q.venues[name];
      if(!optional(v.last)||!optional(v.matched)||!Array.isArray(v.flags)||v.flags.length>flags.length||
         !v.flags.every(x=>flags.includes(x))||!Array.isArray(v.notices)||v.notices.length>50||
         !v.notices.every(i=>validRef(i.ref)&&stamp(i.start)&&Array.isArray(i.flags)&&i.flags.length&&
           i.flags.every(f=>v.flags.includes(f))))return false;
      if(!markets.includes(v.market)||(v.mode!==null&&!modes.includes(v.mode))||!evidence.includes(v.evidence)||
         (v.last!==null&&v.last>q.at)||(v.evidence==='not_checked'&&
           (v.last!==null||v.matched!==null||q.verdict!=='missing')))return false;
      if(q.verdict==='verified'&&(v.flags.length||v.market!=='operational'||v.mode))return false;
      if(['verified','fragmented','price_only'].includes(q.verdict)&&(!v.matched||v.evidence!=='matched'||
         (v.mode!==null&&v.mode!=='limit_only')||
         !['operational','restricted'].includes(v.market)||v.last<v.matched||v.last>q.at||q.at-v.matched>300))return false;
    }
    const a=q.venues.Coinbase.matched,b=q.venues.Bitstamp.matched,row=s.verified[0];
    if(q.verdict==='price_only'){
      const causes=venues.flatMap(v=>q.venues[v].flags);
      return s.history[0]?.verdict==='price_only'&&Math.abs(a-b)<=60&&causes.length>0&&
        causes.every(x=>x==='monitoring'||(restrictions.includes(x)&&s.history[0].bps<10));
    }
    return q.verdict!=='verified'||(row?.at===q.at&&row.first===Math.min(a,b)&&row.last===Math.max(a,b)&&
      s.history[0]?.verdict==='verified'&&s.history[0].bps===row.bps&&s.history[0].slot===row.slot);
  }
  function validate(r){
    if(![5,6].includes(r?.version)||!int(r.start)||!int(r.at)||r.at>Math.floor(Date.now()/1000)||r.end!==r.start+604800||
        r.start>r.at||r.at>r.end||r.finished!==(r.at===r.end)||!int(r.slots)||!int(r.expected)||
        r.slots>r.expected||r.expected>2016||!Array.isArray(r.series)||r.series.length!==7||
        new Set(r.series.map(s=>s.key)).size!==7)return false;
    return r.series.every(s=>{
      if(typeof s.key!=='string'||!Object.hasOwn(names,s.key)||!int(s.count)||s.count>r.slots||
          !Array.isArray(s.history)||s.history.length!==Math.min(24,s.count)||
          !int(s.checked)||s.checked>s.count||!int(s.verified_count)||s.verified_count>s.checked||!Array.isArray(s.verified)||
          s.verified.length!==Math.min(24,s.verified_count)||!validateQuality(s,r)||!validStudy(s,r)||!OrbitTao.valid(s,r))return false;
      const pair=s.key.startsWith('dex:')?['Binance',s.key==='dex:ethereum'?'Uniswap V4':'Uniswap V3']:venues;
      let before=r.at+1;
      for(const row of s.history){
        if(!int(row.slot)||row.slot>=r.expected||!int(row.at)||row.at>=before||row.at<r.start||!codes.includes(row.verdict)||
          !Number.isFinite(row.bps)||row.bps<0||row.bps>10000||!pair.includes(row.low)||!pair.includes(row.high)||row.low===row.high)return false;
        before=row.at;
      }
      before=r.at+1;
      for(const row of s.verified){
        if(!int(row.slot)||row.slot>=r.expected||!int(row.at)||row.at>=before||row.at<r.start||!int(row.first)||!int(row.last)||
           row.first>row.last||row.last-row.first>60||row.last>row.at||row.at-row.first>370||
           !pair.includes(row.low)||!pair.includes(row.high)||row.low===row.high||
           !Number.isFinite(row.bps)||row.bps<0||row.bps>10000||!int(row.baseline)||!int(row.streak)||
           !(row.percentile===null||Number.isFinite(row.percentile)&&row.percentile>=0&&row.percentile<=100)||
           ![row.relative,row.z].every(x=>x===null||Number.isFinite(x))||
           ![0,1].includes(row.unusual)||![0,1].includes(row.qualified)||
           Boolean(row.unusual)!==(row.baseline>=12&&row.percentile>=95&&row.bps>=10&&row.streak>=2)||
           Boolean(row.qualified)!==Boolean(row.unusual&&row.z>=1&&Math.abs(row.relative)>=.5))return false;
        before=row.at;
      }
      for(const h of hours)for(const kind of ['all','qualified']){
        const m=s.results[h][kind];
        if(![m.episodes,m.pending,m.censored,m.missing_gap,m.missing_price].every(int)||
            ![m.usd,m.vs_btc,m.change_bps].every(validMetric))return false;
      }
      return true;
    });
  }

  // Same snapshot rule as slinky_report.py. A wallet recovery alone cannot clear prices.
  function recovery(s){
    const {clocks}=s.fragmentation,q=s.quality;
    const observed=measures.flatMap(k=>clocks[k]).filter(x=>x.basis==='observed');
    if(!observed.length&&!s.reopenings.length)return null;
    const issues=Object.values(q.venues).flatMap(v=>v.flags);
    const pending=x=>x.status==='pending'||x.status==='censored';
    if(clocks.trading.some(pending)||issues.some(k=>k==='halted'||k==='restricted'))return 'trading';
    if(clocks.transfers.some(pending)||issues.some(k=>['transfers','deposit','withdrawal'].includes(k)))return 'transfers';
    if(!q.at||issues.includes('unknown')||issues.includes('incident'))return 'unknown';
    if(issues.includes('monitoring'))return 'watch';
    const direct=OrbitTao.stage(s.tao);
    if(direct&&issues.every(x=>x==='unmatched'))return direct;
    if(q.verdict!=='verified')return 'missing';
    const since=Math.max(...observed.map(x=>x.venue==='pair'?x.start:x.end),...s.reopenings.map(x=>x.detected));
    const [current,prev]=s.verified;
    if(current.first<since)return 'waiting';
    if(current.bps>=10)return 'wide';
    if(clocks.convergence.some(pending)||s.reopenings.some(pending)||!prev)return 'first';
    return prev.first>=since&&prev.at-prev.first<=300&&prev.bps<10&&prev.last<current.first&&current.slot===prev.slot+1&&
      current.at-prev.at<=390&&s.history[1]?.verdict==='verified'&&s.history[1].slot===prev.slot&&
      s.history[1].bps===prev.bps?'confirmed':'first';
  }

  function paint(){
    const now=Date.now()/1000,active=new Map();
    if(report&&!report.finished&&report.at<=now&&now<report.end&&state.settings.tf==='24h'&&
       state.settings.layout==='bubbles'&&state.analysis?.current&&!state.error&&$('bubbleView').dataset.mode!=='replay'){
      for(const s of report.series){
        const q=s.quality,row=s.verified[0];
        if(!q.at||now-q.at>300)continue;
        const issues=new Set(venues.flatMap(name=>q.venues[name].flags));
        const red=['stale','restricted','halted'].some(k=>issues.has(k));
        const violet=['transfers','deposit','withdrawal'].some(k=>issues.has(k));
        const orange=q.verdict==='verified'&&row?.unusual&&now-row.first<=300;
        const fragment=s.fragmentation.current;
        const split=fragment&&now-fragment.first<=300;
        const direct=OrbitTao.stage(s.tao);
        const fresh=direct?now-s.tao.recent[0].first<=300:q.verdict!=='verified'||now-row.first<=300;
        const stage=!split&&!orange&&!red&&!violet&&fresh?recovery(s):null;
        if(!orange&&!red&&!violet&&!split&&!stage)continue;
        const text=stage?stageLabel(stage)+(direct?' · direct':''):orange?'CEX/CEX '+decimal(row.bps)+tr(' pb',' bp'):[...issues].map(msg).join(' · ');
        const premium=split?s.history[0].high+' +'+decimal(fragment.bps/100,3)+'%':'';
        active.set(s.key,{red,violet,orange,split,premium,stage,bps:split?fragment.bps:0,
          text:split?msg('fragmented')+' · '+premium+' · '+text:text});
      }
    }
    const top=[...active].sort((a,b)=>b[1].bps-a[1].bps||Number(b[1].violet)-Number(a[1].violet)||
      Number(Boolean(a[1].stage))-Number(Boolean(b[1].stage)))[0];
    featured=top?.[0];
    const label='≠ Fragmentation'+(top?.[1].split?' · '+names[featured]+' · '+top[1].premium:
      top?.[1].stage?' · '+names[featured]+' · '+stageLabel(top[1].stage):
      active.size?' · '+active.size:report?tr(' · bilan',' · report'):tr(' · privé',' · private'));
    open.toggleAttribute('data-split',Boolean(top?.[1].split));
    if(open.textContent!==label)open.textContent=label;
    for(const button of document.querySelectorAll('#bubbleFields .orbit-bubble,#bubbleBenchmark')){
      const signal=active.get(button.dataset.bubble||'bitcoin');
      button.toggleAttribute('data-private-gap',Boolean(signal?.orange));
      button.toggleAttribute('data-private-transfer',Boolean(signal?.violet));
      const split=button.querySelector('.private-split');
      if(signal?.split){
        const mark=split||node('i','≠');
        if(!split){
          mark.className='private-split';mark.setAttribute('aria-hidden','true');
          mark.append(node('span'));button.append(mark);
        }
        if(mark.lastChild.textContent!==signal.premium)mark.lastChild.textContent=signal.premium;
      }else split?.remove();
      const badge=button.querySelector('.private-recovery');
      if(signal?.stage){
        const k=signal.stage,mark=badge||node('i');
        if(!badge){
          mark.className='private-recovery';mark.setAttribute('aria-hidden','true');
          mark.append(node('b'),node('span'));button.append(mark);
        }
        if(mark.dataset.stage!==k){
          mark.dataset.stage=k;mark.firstChild.textContent=stages[k][2];
        }
        if(mark.lastChild.textContent!==signal.text)mark.lastChild.textContent=signal.text;
      }else badge?.remove();
      const dot=button.querySelector('.private-halt');
      if(signal?.red&&!dot){
        const mark=node('i');mark.className='private-halt';mark.setAttribute('aria-hidden','true');button.append(mark);
      }else if(!signal?.red)dot?.remove();
      if(signal){
        button.setAttribute('aria-description','Orbit Fragmentation · '+signal.text);
      }else if(button.hasAttribute('data-private-mark'))button.removeAttribute('aria-description');
      button.toggleAttribute('data-private-mark',Boolean(signal));
    }
  }

  const elapsed=seconds=>Math.floor(seconds/3600)+' h '+Math.floor(seconds/60)%60+' min '+seconds%60+' s';
  function fragmentation(section,s){
    const f=s.fragmentation,m=f.summary;
    if(!f.count&&!s.reopenings.length&&!measures.some(k=>f.clocks[k].length))return;
    const card=node('div'),format=new Intl.NumberFormat(locale(),{minimumFractionDigits:4,maximumFractionDigits:7});
    const pct=x=>format.format(x/100)+'%';
    card.className='private-fragmentation';
    card.append(node('h4','Orbit Fragmentation'));
    if(f.current){
      const signal=node('strong',tr('≠ Fragmentation sous restriction','≠ Fragmentation under restrictions')+
        ' · '+decimal(f.current.bps)+tr(' pb',' bp'));
      signal.className='private-fragment';card.append(signal);
    }
    if(m){
      card.append(node('p',tr('Dernière prime relevée','Last observed premium')+' · '+time(m.at)),
        node('b',m.high+' +'+pct(m.bps)+tr(' sur ',' over ')+m.low),
        node('p','Max '+pct(m.maximum)+tr(' · Médiane ',' · Median ')+pct(m.median)),
        node('p',m.high+tr(' au-dessus ',' higher ')+m.high_counts[m.high]+'/'+f.count));
    }
    if(f.count)card.append(node('p',f.count+tr(' écarts ≥ 10 pb sous restriction, hors statistiques ordinaires.',
      ' gaps ≥ 10 bp under restrictions, excluded from ordinary statistics.')));
    const titles={trading:tr('Reprise des échanges · durée d’arrêt','Trading resumption · downtime'),
      convergence:tr('Convergence des prix','Price convergence'),transfers:tr('Retour des transferts','Transfer recovery')};
    for(const key of measures){
      const rows=f.clocks[key],group=node('div'),seen=new Set(),past=node('details');
      group.append(node('b',titles[key]));
      if(!rows.length)group.append(node('p',tr('Durée non mesurée','Duration unavailable')));
      past.append(node('summary',tr('Épisodes précédents','Earlier episodes')));
      for(const row of rows){
        const p=node('p'),source=row.basis==='announced'?tr('Annonce','Announcement'):tr('Observation','Observation');
        const value=row.seconds===null?msg(row.status):elapsed(row.seconds);
        p.append(node('b',(key==='convergence'?'':row.venue+' · ')+value),node('br'),
          source+' · '+time(row.start)+(row.end?' → '+time(row.end):''));
        (seen.has(row.venue)?past:group).append(p);
        seen.add(row.venue);
      }
      if(rows.length>seen.size)group.append(past);
      card.append(group);
    }
    card.append(node('p',tr('Convergence depuis le premier écart sous restriction jusqu’à deux cycles consécutifs sous 0,10 %. Les transferts peuvent rester suspendus.',
      'Convergence runs from the first restricted gap to two consecutive readings below 0.10%. Transfers may still be suspended.')));
    section.append(card);
  }

  const signed=x=>(x>0?'+':'')+decimal(x,Math.abs(x)>0&&Math.abs(x)<0.01?5:2)+'%';
  function instant(x){
    const iso=new Date(x*1000).toISOString(),month=iso.slice(5,7),day=iso.slice(8,10);
    return tr(day+'/'+month,month+'/'+day)+' '+iso.slice(11,19)+' UTC';
  }
  function panel(className,tag='div'){
    const el=node(tag);el.className=className;return el;
  }
  function optionsBar(label){
    const el=panel('private-options');
    el.setAttribute('role','group');el.setAttribute('aria-label',label);return el;
  }
  function option(bar,label,action){
    const b=node('button',label);b.type='button';
    b.onclick=()=>{
      for(const x of bar.children)x.setAttribute('aria-pressed',String(x===b));
      action();
    };
    bar.append(b);return b;
  }
  function eventPanel(el,event){
    const where=event.venue==='pair'?'Coinbase + Bitstamp':event.venue;
    el.replaceChildren(node('h4',eventTitle(event.kind)),node('small',where+' · '+instant(event.at)));
    if(event.high)el.append(node('b',event.high+' +'+decimal(event.bps/100,4)+'%'));
    if(event.base)el.append(node('small',tr('Cours de départ · ','Starting quote · ')+instant(event.base)));
    for(const h of hours){
      const x=event[h],line=panel('private-return');
      line.append(node('b','+'+h+' h'));
      if(x.status==='measured'){
        const data=node('div'),pct=node('b',signed(x.usd)+' USD');
        pct.dataset.direction=x.usd>0?'up':x.usd<0?'down':'flat';
        data.append(pct);
        if(x.vs_btc!==null)data.append(node('span',signed(x.vs_btc)+' vs BTC'));
        data.append(node('small',instant(x.at)));
        if(x.p90===null)data.append(node('small',tr('Historique court · ','Short history · ')+x.n+'/24'));
        else{
          const high=Math.abs(x.usd)>x.p90;
          const rank=node('small',(high?tr('Inhabituel','Unusual'):tr('Dans la plage','Within range'))+
            ' · P90 '+decimal(x.p90,Math.abs(x.p90)<.01?5:2)+'% · n='+x.n);
          if(high)rank.className='private-outlier';
          data.append(rank);
        }
        line.append(data);
      }else line.append(node('span',x.status==='missing'?tr('Mesure indisponible','Unavailable'):msg(x.status)));
      el.append(line);
    }
  }
  function timeline(section,s){
    const {timeline:rows,impact}=s.fragmentation;
    if(!rows.length)return;
    const wrap=panel('private-timeline'),grid=panel('private-explorer'),detail=panel('private-event');
    const list=optionsBar(tr('Événements','Events')),filters=optionsBar(tr('Filtrer la chronologie','Filter timeline'));
    list.classList.add('private-rail');
    detail.setAttribute('aria-live','polite');
    grid.append(list,detail);
    const heading=tr('Chronologie','Timeline');
    wrap.append(node('h4',heading),filters,grid);
    const categories={all:tr('Tout','All'),prices:tr('Prix','Prices'),trading:tr('Cotation','Trading'),transfers:tr('Transferts','Transfers')};
    for(const [key,label] of Object.entries(categories)){
      const selected=rows.filter(e=>key==='all'||events[e.kind][2]===key);
      if(!selected.length)continue;
      option(filters,label,()=>{
        list.replaceChildren();
        for(const e of selected){
          const b=option(list,'',()=>eventPanel(detail,e));
          b.dataset.type=events[e.kind][2];
          b.append(node('small',instant(e.at)),node('b',eventTitle(e.kind)));
          if(e.venue!=='pair')b.append(node('small',e.venue));
        }
        list.firstChild.click();list.scrollTop=0;
      });
    }
    filters.firstChild.click();
    const counts=node('details'),title=tr('Bilan sur toute l’étude','Whole study results');
    counts.append(node('summary',title));
    for(const [kind,group] of Object.entries(impact)){
      counts.append(node('h4',eventTitle(kind)));
      for(const h of hours){
        const x=group[h],row=panel('private-return'),value=node('div');
        row.append(node('b','+'+h+' h'),value);
        const ratio=x.ranked?x.unusual+'/'+x.ranked+tr(' inhabituels',' unusual'):tr('Comparaison indisponible','No comparison yet');
        value.append(node('b',ratio));
        if(x.n)value.append(node('span',tr('Médiane ','Median ')+signed(x.median)+' USD · n='+x.n));
        const notes=[['pending',msg('pending')],['missing',tr('Sans mesure','Unavailable')],['censored',msg('censored')]]
          .filter(([k])=>x[k]).map(([k,label])=>label+' '+x[k]);
        if(notes.length)value.append(node('small',notes.join(' · ')));
        counts.append(row);
      }
    }
    wrap.append(counts,node('p',tr(
      '16 derniers événements au maximum. Rendements CoinGecko depuis le premier cours comparable après le constat. Inhabituel si la variation absolue en USD dépasse le 90ᵉ percentile des périodes antérieures de même durée (24 minimum). Les périodes peuvent se chevaucher. Aucun lien de causalité établi.',
      'Up to 16 recent events. CoinGecko returns from the first comparable quote after detection. Unusual means the absolute USD move exceeded the 90th percentile of earlier windows of the same length (at least 24). Windows may overlap. No causal link established.')));
    section.append(wrap);
  }
  function breakdown(section,s){
    fragmentation(section,s);
    const latest=s.reopenings[0];
    const duration=x=>x.seconds===null?msg(x.status):tr('Seuil atteint après ','Threshold reached after ')+elapsed(x.seconds);
    if(latest)section.append(node('p',tr('Reprise confirmée sur ','Trading resumed on ')+latest.venue+
      ' · '+time(latest.detected)));
    if(s.transitions.length||s.reopenings.length){
      const log=node('details');
      log.append(node('summary',tr('États et reprises','States and reopenings')),
        node('p',tr('Délai depuis la reprise constatée jusqu’à deux cycles comparables consécutifs sous 10 pb.',
          'Time from observed reopening to two consecutive comparable readings below 10 bp.')));
      for(const x of s.reopenings){
        const p=node('p',x.venue+' · '+time(x.detected)+' · '+duration(x));
        if(x.announced)p.append(node('br'),tr('Annonce de reprise ','Reopening announced ')+time(x.announced));
        p.append(node('br'),tr('Transaction de confirmation ','Confirming trade ')+time(x.trade));log.append(p);
      }
      for(const t of s.transitions)log.append(node('p',[time(t.at),t.venue,msg(t.market),
        ...(t.mode?[msg(t.mode)]:[]),...t.limits.map(msg)].join(' · ')));
      section.append(log);
    }
    if(s.rejections.length){
      const summary=node('details');
      summary.append(node('summary',tr('Relevés exclus','Excluded observations')+' · '+(s.checked-s.verified_count)),
        node('p',tr('Dernière occurrence par motif. Plusieurs motifs peuvent concerner un même relevé.',
          'Last occurrence by reason. A sample can have multiple reasons.')));
      for(const x of s.rejections)summary.append(node('p',[
        x.venue==='pair'?tr('Paire','Pair'):x.venue,msg(x.reason),'×'+x.count,time(x.at)].join(' · ')));
      section.append(summary);
    }
  }

  function recoveryPanel(section,s){
    const stage=recovery(s);
    if(!stage)return;
    const card=panel('private-checks'),tag=panel('private-stage','b');
    card.dataset.stage=stage;
    tag.textContent=stages[stage][2]+' '+stageLabel(stage);
    card.append(tag,node('small',OrbitTao.stage(s.tao)?tr('Avec contrôle direct','Includes direct check'):
      tr('Suivi de l’incident','Incident follow-up')));
    const clocks=s.fragmentation.clocks;
    const progress=panel('private-progress');
    for(const key of ['trading','transfers']){
      const observed=clocks[key].filter(x=>x.basis==='observed');
      const open=observed.find(x=>x.end===null);
      const title=key==='trading'?tr('Cotation','Trading'):tr('Transferts','Transfers');
      const restricted=key==='trading'&&Object.values(s.quality.venues).some(v=>v.market==='restricted');
      const value=open?open.venue+' · '+msg(open.status):restricted?msg('restricted'):
        observed.length?tr('Reprise observée','Resumed'):
        key==='trading'&&s.reopenings.length?tr('Reprise confirmée','Resumed'):tr('Aucun arrêt observé','No observed outage');
      const step=node('div');
      step.append(node('small',title),node('b',value));progress.append(step);
    }
    const price=node('div'),count=stage==='confirmed'?'2/2':stage==='first'?'1/2':stage==='wide'?'0/2':'—';
    price.append(node('small',tr('Prix après reprise','Post-recovery prices')),node('b',count));
    progress.append(price);card.append(progress);
    const pair=s.history.find(x=>['verified','fragmented','price_only'].includes(x.verdict));
    card.append(node('small',pair?tr('Dernière comparaison Slinky','Last Slinky comparison')+' · '+instant(pair.at)+
      ' · '+pair.bps.toLocaleString(locale(),{maximumFractionDigits:5})+tr(' pb',' bp')+' · '+msg(pair.verdict):
      tr('Aucune comparaison Slinky confirmée dans les relevés récents','No confirmed Slinky comparison in recent samples')));
    card.append(node('small',tr('Après la levée des restrictions observées, deux cycles vérifiés de suite sous 0,10 % sont nécessaires.',
      'After observed restrictions clear, two consecutive verified readings below 0.10% are required.')));
    section.append(card);
  }

  function detail(section,s){
    const q=s.quality;
    const coverage=s.checked?tr('Historique vérifié ','Verified history ')+s.verified_count+'/'+s.checked:tr('Aucun relevé contrôlé','No samples checked');
    const badge=node('strong',(s.tao?'Slinky · ':'')+msg(q.verdict)+' · '+coverage);
    badge.className='private-verdict';badge.dataset.checked=q.verdict;section.append(badge);
    if(s.count>s.checked)section.append(node('p',(s.count-s.checked)+tr(' relevés bruts hors contrôle',' unchecked raw samples')));
    if(q.at)section.append(node('p',tr('Contrôle du ','Checked ')+instant(q.at)));
    recoveryPanel(section,s);
    OrbitTao.render(section,s,report,{node,tr,instant,elapsed});
    const checks=panel('private-venues');
    for(const name of q.at?venues:[]){
      const v=q.venues[name],line=node('p');
      line.append(node('b',name),' · '+msg(v.market)+(v.mode?' · '+msg(v.mode):''),
        node('br'),(s.tao?'Slinky · ':'')+msg(v.evidence));
      if(v.last!==null)line.append(node('br'),tr('Dernière transaction ','Last trade ')+instant(v.last)+' ('+(q.at-v.last)+' s)');
      if(v.flags.length)line.append(node('br'),[...new Set(v.flags)].map(msg).join(' · '));
      checks.append(line);
    }
    if(checks.childElementCount)section.append(checks);
    const m=s.fragmentation.summary;
    if(m){
      const lead=panel('private-lead');
      lead.append(node('b',m.high+' +'+decimal(m.bps/100,4)+'%'+tr(' sur ',' over ')+m.low),
        node('small',tr('Dernière prime sous restriction','Last premium under restrictions')+' · '+instant(m.at)));
      section.append(lead);
    }
    timeline(section,s);
    breakdown(section,s);
    if(!s.incidents.length)return;
    const history=node('details');
    history.append(node('summary',tr('Incidents observés','Observed incidents')+' · '+s.incidents.length),
      node('p',tr('Variation depuis le cours du cycle de détection. La chronologie utilise le cours postérieur au constat.',
        'Returns use the detection cycle quote. The timeline uses the subsequent quote.')));
    for(const issue of s.incidents){
      const p=node('p');
      p.append(node('b',issue.venue+' · '+msg(issue.kind)));
      if(issue.ref){
        const a=node('a',tr('Avis officiel','Official notice'));
        a.href=(issue.venue==='Coinbase'?'https://status.coinbase.com':'https://status.bitstamp.net')+'/incidents/'+issue.ref;
        a.target='_blank';a.rel='noopener noreferrer';p.append(' · ',a);
      }
      if(issue.announced)p.append(node('br'),tr('Annonce ','Announced ')+time(issue.announced));
      p.append(node('br'),tr('Vu ','Seen ')+time(issue.seen)+' → '+time(issue.last_seen));
      if(issue.cleared)p.append(node('br'),tr('Alerte absente le ','Alert absent at ')+time(issue.cleared));
      for(const h of hours){
        const m=issue[h];
        const text=m.status==='measured'?decimal(m.usd)+'% USD'+(m.vs_btc===null?'':' · '+decimal(m.vs_btc)+'% vs BTC'):
          m.status==='missing'?tr('Sans mesure','Unavailable'):msg(m.status);
        p.append(node('br'),'+'+h+' h · '+text);
      }
      history.append(p);
    }
    section.append(history);
  }

  const asset=node('section');asset.id='privateAsset';asset.hidden=true;
  $('assetContent').before(asset);
  function showAsset(){
    const s=report?.series.find(s=>s.key===state.activeCoin);
    asset.replaceChildren();asset.hidden=!s;
    if(s){asset.append(node('h3',tr('Contrôle privé des places · USD','Private venue checks · USD')));detail(asset,s);}
  }
  new MutationObserver(showAsset).observe($('assetIdentity'),{childList:true});
  function show(){
    title.textContent='Orbit Fragmentation';
    close.setAttribute('aria-label',tr('Fermer','Close'));
    picker.setAttribute('aria-label',tr('Charger le bilan privé','Open private report'));
    clear.textContent=tr('Effacer','Clear');clear.hidden=!report;
    importFile.textContent=report?tr('Remplacer','Replace'):tr('Charger le rapport privé','Load private report');
    guide.textContent=tr('Légende','Legend');
    note.hidden=Boolean(report);guide.setAttribute('aria-expanded',String(!note.hidden));
    showAsset();
    note.textContent=tr('Le rapport JSON v5 ou v6 reste dans cet onglet. Orange pour une divergence confirmée, ≠ pour un écart d’au moins 10 pb sous restriction, violet pointillé pour des transferts perturbés et point rouge pour une cotation restreinte ou ancienne. Marqueurs sur les bulles 24 h en direct pendant 5 min au maximum.',
      'The v5 or v6 JSON report stays in this tab. Orange for confirmed divergence, ≠ for a gap of at least 10 bp under restrictions, dashed violet for disrupted transfers and a red dot for restricted or stale trading. Markers on live 24h bubbles for up to 5 min.');
    note.textContent+=tr(' Après incident, ? indique un contrôle incomplet, ½ un premier écart vérifié sous 10 pb et ✓ deux cycles consécutifs sous ce seuil après reprise.',
      ' After an incident, ? means incomplete checks, ½ one verified reading below 10 bp, and ✓ two consecutive readings below that threshold after recovery.');
    output.replaceChildren();
    if(invalid){
      const error=node('p',tr('Rapport invalide.','Invalid report.'));
      error.setAttribute('role','alert');output.append(error);
    }
    if(!report)return;
    const bp=tr(' pb',' bp'),mval=(x,unit)=>x.n?decimal(x.median)+unit+' (n='+x.n+')':'∅';
    output.append(node('p',(report.finished?tr('Terminé','Finished'):tr('Relevé','Snapshot'))+' · '+instant(report.at)+
      ' · '+report.slots+'/'+report.expected+' '+tr('cycles','cycles')));
    if(report.finished||Date.now()/1000-report.at>300)output.append(node('p',
      tr('Rapport historique. Les marqueurs en direct ont expiré.','Historical report. Live markers have expired.')));
    const tabs=optionsBar(tr('Actifs du pilote','Pilot assets')),content=node('div');
    tabs.classList.add('private-assets');
    output.append(tabs,content);
    const initial=featured||report.series.slice().sort((a,b)=>
      (b.fragmentation.timeline[0]?.at||0)-(a.fragmentation.timeline[0]?.at||0))[0].key;
    for(const s of report.series){
      const section=node('section'),r=s.verified[0],dex=s.key.startsWith('dex:');
      const tab=option(tabs,names[s.key]+(dex?'/USDC':''),()=>content.replaceChildren(section));
      tab.dataset.key=s.key;
      if(s.fragmentation.timeline.length)tab.dataset.events='true';
      const h=node('h3',names[s.key]+(dex?'/USDC · CEX/DEX':'/USD · CEX/CEX')+' · '+s.count);
      section.append(h);
      if(!dex)detail(section,s);
      else section.append(node('p',tr('Échanges observés uniquement. Disponibilité des transferts non vérifiée.',
        'Observed swaps only. Transfer availability unverified.')));
      const raw=node('details');raw.append(node('summary',tr('Relevés bruts','Raw observations')+' · '+s.count));
      for(const v of s.history)raw.append(node('p',time(v.at)+' · '+decimal(v.bps)+bp+' · '+v.low+' → '+v.high+' · '+msg(v.verdict)));
      if(s.count)section.append(raw);
      if(!r)continue;
      section.append(node('h4',tr('Dernier écart vérifié','Last verified spread')));
      const status=r.qualified?tr('Qualifié','Qualified'):r.unusual?tr('Inhabituel','Unusual'):
        r.baseline<12?tr('Historique en cours','Building history'):tr('Habituel','Typical');
      section.append(node('strong',decimal(r.bps)+bp+' · '+status),node('p',r.low+' → '+r.high+' · '+time(r.at)));
      const meta=[r.percentile!==null?'P'+decimal(r.percentile,1):r.baseline+'/12',
        r.z!==null?'z '+decimal(r.z):null,r.relative!==null?decimal(r.relative)+'% vs BTC':null];
      section.append(node('p',meta.filter(Boolean).join(' · ')));
      const details=node('details');
      details.append(node('summary',tr('Historique et résultats','History and outcomes')));
      for(const horizon of hours)for(const kind of ['all','qualified']){
        const result=s.results[horizon][kind];
        details.append(node('h4','+'+horizon+' h · '+(kind==='qualified'?tr('Qualifiés','Qualified'):tr('Tous','All'))+' · '+result.episodes),
          node('p',tr('En attente ','Pending ')+result.pending+tr(' · hors fenêtre ',' · outside window ')+result.censored+
          tr(' · médianes',' · medians')+' · Δ '+mval(result.change_bps,bp)+' · USD '+mval(result.usd,'%')+' · vs BTC '+mval(result.vs_btc,'%')));
      }
      details.append(node('h4',tr('Derniers écarts','Recent gaps')));
      for(const v of s.verified)details.append(node('p',time(v.at)+' · '+decimal(v.bps)+bp+' · '+v.low+' → '+v.high));
      section.append(details);
    }
    [...tabs.children].find(tab=>tab.dataset.key===initial).click();
  }
  open.onclick=()=>{show();dialog.showModal();dialog.scrollTop=0;};
  close.onclick=()=>dialog.close();
  clear.onclick=()=>{generation++;picker.value='';report=null;invalid=false;paint();show();};
  picker.onchange=async()=>{
    const file=picker.files[0],current=++generation;
    report=null;invalid=false;paint();show();
    try{
      if(!file||file.size>300000)throw Error();
      const data=JSON.parse(await file.text());
      if(current!==generation)return;
      if(!validate(data))throw Error();
      report=data;
    }catch{if(current!==generation)return;invalid=true;}
    picker.value='';paint();show();
  };
  const observer=new MutationObserver(paint);
  observer.observe($('bubbleFields'),{childList:true,subtree:true});
  observer.observe($('bubbleView'),{attributes:true,attributeFilter:['data-mode','hidden']});
  observer.observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  setInterval(paint,5000);paint();
})();
