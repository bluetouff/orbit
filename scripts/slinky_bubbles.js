// Only loaded by the opt-in loopback preview. The report stays in this tab.
'use strict';
(()=>{
  const names={bitcoin:'BTC',ethereum:'ETH',solana:'SOL',chainlink:'LINK',bittensor:'TAO',
    'dex:ethereum':'ETH','dex:chainlink':'LINK'};
  const tr=(fr,en)=>OrbitI18n.language==='fr'?fr:en;
  const node=(tag,text='')=>{const el=document.createElement(tag);el.textContent=text;return el;};
  const open=node('button'),dialog=node('dialog'),heading=node('div'),title=node('h2'),close=node('button','×');
  const picker=node('input'),note=node('p'),output=node('div'),clear=node('button');
  open.id='privateStudy';dialog.id='privateReport';title.id='privateHeading';
  heading.className='dialog-heading';dialog.setAttribute('aria-labelledby',title.id);
  open.setAttribute('aria-haspopup','dialog');picker.type='file';picker.accept='.json';
  output.setAttribute('aria-live','polite');heading.append(title,close);dialog.append(heading,note,picker,output,clear);
  $('bubbleMotion').before(open);document.body.append(dialog);
  let report=null,invalid=false,generation=0;

  const time=at=>new Date(at*1000).toISOString().slice(0,16).replace('T',' ')+' UTC';
  const int=x=>Number.isSafeInteger(x)&&x>=0;
  const validMetric=m=>int(m.n)&&(m.n?Number.isFinite(m.median):m.median===null);
  const labels={
    verified:['Vérifié','Verified'],unverified:['Non vérifié','Unverified'],blocked:['Écart exclu','Excluded'],
    missing:['Sans relevé','No sample'],unaligned:['Transactions décalées','Trades too far apart'],reused:['Transaction déjà comptée','Reused trade'],
    operational:['Marché ouvert','Market open'],fragmented:['Fragmentation sous restriction','Fragmentation under restrictions'],
    price_only:['Prix comparables sous surveillance','Comparable prices under review'],
    expired:['Transactions expirées','Expired trades'],interrupted:['Nouvelle suspension','Halted again'],
    limit_only:['Ordres limites uniquement','Limit orders only'],cancel_only:['Annulations uniquement','Cancellations only'],
    post_only:['Ordres passifs uniquement','Post only'],auction_mode:['Enchères','Auction mode'],
    unavailable:['Flux de transactions indisponible','Trade feed unavailable'],invalid:['Réponse invalide','Invalid response'],
    empty:['Aucune transaction dans la fenêtre','No trade in window'],no_price:['Prix absent des transactions','Price absent from trades'],
    later_only:['Prix observé seulement après le relevé','Price observed only later'],
    outside_window:['Prix hors fenêtre de 60 s','Price outside 60s window'],not_checked:['Transactions non vérifiées','Trades not checked'],
    matched:['Transaction retrouvée','Matched trade'],latest:['Dernière transaction','Last trade'],
    monitoring:['Reprise sous surveillance','Reopening monitored'],incident:['Incident en cours','Open incident'],unknown:['Contrôle indisponible','Check unavailable'],
    stale:['Cours ancien, sans transaction récente','Stale quote, no recent trade'],unmatched:['Prix non retrouvé','Unmatched price'],
    restricted:['Marché restreint','Restricted market'],halted:['Suspension de cotation signalée','Reported trading halt'],
    transfers:['Transferts perturbés','Transfers disrupted'],deposit:['Dépôts suspendus','Deposits suspended'],
    withdrawal:['Retraits suspendus','Withdrawals suspended'],pending:['En attente','Pending'],censored:['Hors fenêtre','Outside window']
  };
  const msg=k=>tr(...labels[k]);
  const venues=['Coinbase','Bitstamp'];
  const codes=['verified','unverified','blocked','missing','unaligned','reused','expired','fragmented','price_only'];
  const flags=['monitoring','incident','unknown','stale','unmatched','restricted','halted','transfers','deposit','withdrawal'];
  const validRef=x=>typeof x==='string'&&/^[a-z0-9]{12}$/.test(x);
  const markets=['operational','restricted','halted','unknown'];
  const modes=['limit_only','post_only','cancel_only','auction_mode'];
  const evidence=['not_checked','latest','matched','invalid','unavailable','empty','no_price','later_only','outside_window'];
  const restrictions=['restricted','transfers','deposit','withdrawal'];
  const measures=['trading','convergence','transfers'];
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
    if(!validFragmentation(s,r))return false;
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
          ['1','24'].every(h=>['censored','pending','missing'].includes(i[h].status)||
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
      if(!markets.includes(v.market)||(v.mode!==null&&!modes.includes(v.mode))||!evidence.includes(v.evidence))return false;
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
      s.history[0]?.verdict==='verified'&&s.history[0].bps===row.bps);
  }
  function validate(r){
    if(r?.version!==4||!int(r.start)||!int(r.at)||r.at>Math.floor(Date.now()/1000)||r.end!==r.start+604800||
        r.start>r.at||r.at>r.end||r.finished!==(r.at===r.end)||!int(r.slots)||!int(r.expected)||
        r.slots>r.expected||r.expected>2016||!Array.isArray(r.series)||r.series.length!==7||
        new Set(r.series.map(s=>s.key)).size!==7)return false;
    return r.series.every(s=>{
      if(typeof s.key!=='string'||!Object.hasOwn(names,s.key)||!int(s.count)||s.count>r.slots||
          !Array.isArray(s.history)||s.history.length!==Math.min(24,s.count)||
          !int(s.checked)||s.checked>s.count||!int(s.verified_count)||s.verified_count>s.checked||!Array.isArray(s.verified)||
          s.verified.length!==Math.min(24,s.verified_count)||!validateQuality(s,r)||!validStudy(s,r))return false;
      const pair=s.key.startsWith('dex:')?['Binance',s.key==='dex:ethereum'?'Uniswap V4':'Uniswap V3']:venues;
      let before=r.at+1;
      for(const row of s.history){
        if(!int(row.at)||row.at>=before||row.at<r.start||!codes.includes(row.verdict)||
          !Number.isFinite(row.bps)||row.bps<0||row.bps>10000||!pair.includes(row.low)||!pair.includes(row.high)||row.low===row.high)return false;
        before=row.at;
      }
      before=r.at+1;
      for(const row of s.verified){
        if(!int(row.at)||row.at>=before||row.at<r.start||!int(row.first)||!int(row.last)||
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
      for(const h of ['1','24'])for(const kind of ['all','qualified']){
        const m=s.results[h][kind];
        if(![m.episodes,m.pending,m.censored,m.missing_gap,m.missing_price].every(int)||
            ![m.usd,m.vs_btc,m.change_bps].every(validMetric))return false;
      }
      return true;
    });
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
        if(!orange&&!red&&!violet&&!split)continue;
        const text=orange?'CEX/CEX '+decimal(row.bps)+tr(' pb',' bp'):[...issues].map(msg).join(' · ');
        active.set(s.key,{red,violet,orange,split,text:split?msg('fragmented')+' · '+decimal(fragment.bps)+tr(' pb',' bp')+' · '+text:text});
      }
    }
    const label=tr('Écarts privés','Private spreads')+(active.size?' · '+active.size:'');
    if(open.textContent!==label)open.textContent=label;
    for(const button of document.querySelectorAll('#bubbleFields .orbit-bubble,#bubbleBenchmark')){
      const signal=active.get(button.dataset.bubble||'bitcoin');
      button.toggleAttribute('data-private-gap',Boolean(signal?.orange));
      button.toggleAttribute('data-private-transfer',Boolean(signal?.violet));
      const split=button.querySelector('.private-split');
      if(signal?.split&&!split){
        const mark=node('i','≠');mark.className='private-split';mark.setAttribute('aria-hidden','true');button.append(mark);
      }else if(!signal?.split)split?.remove();
      const dot=button.querySelector('.private-halt');
      if(signal?.red&&!dot){
        const mark=node('i');mark.className='private-halt';mark.setAttribute('aria-hidden','true');button.append(mark);
      }else if(!signal?.red)dot?.remove();
      if(signal){
        button.setAttribute('aria-description',label+' · '+signal.text);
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
    const titles={trading:tr('Reprise des échanges','Trading resumption'),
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

  function detail(section,s){
    const q=s.quality;
    const coverage=s.checked?s.verified_count+'/'+s.checked+tr(' contrôles réussis',' checks passed'):tr('Aucun relevé contrôlé','No samples checked');
    const badge=node('strong',msg(q.verdict)+' · '+coverage);
    badge.className='private-verdict';badge.dataset.checked=q.verdict;section.append(badge);
    if(s.count>s.checked)section.append(node('p',(s.count-s.checked)+tr(' relevés bruts hors contrôle',' unchecked raw samples')));
    if(q.at)section.append(node('p',tr('Contrôle du ','Checked ')+time(q.at)));
    for(const name of q.at?venues:[]){
      const v=q.venues[name],line=node('p'),age=v.last===null?null:q.at-v.last;
      const last=age===null?tr('dernière transaction inconnue','last trade unknown'):
        tr('dernière transaction ','last trade ')+time(v.last)+' ('+age+' s)';
      line.append(node('b',name),' · '+msg(v.market)+(v.mode?' · '+msg(v.mode):''),
        node('br'),v.evidence==='not_checked'?msg(v.evidence):last);
      if(v.flags.length)line.append(node('br'),[...new Set(v.flags)].map(msg).join(' · '));
      section.append(line);
    }
    breakdown(section,s);
    if(!s.incidents.length)return;
    const history=node('details');
    history.append(node('summary',tr('Incidents observés','Observed incidents')+' · '+s.incidents.length),
      node('p',tr('Variation du marché après le premier constat, sans lien de causalité établi.',
        'Market return after first detection, with no causal attribution.')));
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
      for(const h of ['1','24']){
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
    title.textContent=tr('Écarts entre places','Venue spreads');
    close.setAttribute('aria-label',tr('Fermer','Close'));
    picker.setAttribute('aria-label',tr('Charger le bilan privé','Open private report'));
    clear.textContent=tr('Effacer de cet onglet','Clear from tab');clear.hidden=!report;
    showAsset();
    note.textContent=tr('Contrôles à la date du fichier local. Orange pour une divergence confirmée, ≠ pour un écart d’au moins 10 pb sous restriction, violet pointillé pour des transferts perturbés et point rouge pour une cotation restreinte ou ancienne. Marqueurs sur les bulles 24 h en direct pendant 5 min au maximum.',
      'Checks as of the local report. Orange for confirmed divergence, ≠ for a gap of at least 10 bp under restrictions, dashed violet for disrupted transfers and a red dot for restricted or stale trading. Markers on live 24h bubbles for up to 5 min.');
    output.replaceChildren();
    if(invalid)output.append(node('p',tr('Rapport invalide.','Invalid report.')));
    if(!report)return;
    const bp=tr(' pb',' bp'),mval=(x,unit)=>x.n?decimal(x.median)+unit+' (n='+x.n+')':'∅';
    output.append(node('p',(report.finished?tr('Terminé','Finished'):tr('Relevé','Snapshot'))+' · '+time(report.at)+
      ' · '+report.slots+'/'+report.expected+' '+tr('cycles','cycles')));
    for(const s of report.series){
      const section=node('section'),r=s.verified[0],dex=s.key.startsWith('dex:');
      const h=node('h3',names[s.key]+(dex?'/USDC · CEX/DEX':'/USD · CEX/CEX')+' · '+s.count);
      section.append(h);output.append(section);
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
      for(const hours of ['1','24'])for(const kind of ['all','qualified']){
        const result=s.results[hours][kind];
        details.append(node('h4','+'+hours+' h · '+(kind==='qualified'?tr('Qualifiés','Qualified'):tr('Tous','All'))+' · '+result.episodes),
          node('p',tr('En attente ','Pending ')+result.pending+tr(' · hors fenêtre ',' · outside window ')+result.censored+
          tr(' · médianes',' · medians')+' · Δ '+mval(result.change_bps,bp)+' · USD '+mval(result.usd,'%')+' · vs BTC '+mval(result.vs_btc,'%')));
      }
      details.append(node('h4',tr('Derniers écarts','Recent gaps')));
      for(const v of s.verified)details.append(node('p',time(v.at)+' · '+decimal(v.bps)+bp+' · '+v.low+' → '+v.high));
      section.append(details);
    }
  }
  open.onclick=()=>{show();dialog.showModal();};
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
