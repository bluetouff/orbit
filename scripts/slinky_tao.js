// Only loaded by the private loopback preview. Never request data from the browser.
'use strict';
const OrbitTao=(()=>{
  const reasons={
    slinky:['Slinky vérifié','Verified Slinky'],
    reuse:['Transactions déjà reçues','Previously fetched trades'],
    rescue:['Secours direct','Direct check'],
    done:['Secours arrêté après confirmation','Checks stopped after confirmation'],
    inactive:['Hors suivi de reprise','No active recovery check'],
    unchecked:['Diagnostic indisponible','No diagnostic'],
    blocked:['Contrôles incompatibles','Venue checks failed'],
    waiting:['Temporisation','Waiting for next check'],
    budget:['Quota insuffisant','Request limit reached'],
    paused:['Pause fournisseur ou fin de collecte','Provider pause or study ending'],
    unaligned:['Aucune paire admissible','No eligible pair'],
    Bitstamp_empty:['Aucune nouvelle transaction Bitstamp exploitable','No eligible new Bitstamp trade'],
    Coinbase_empty:['Aucune nouvelle transaction Coinbase exploitable','No eligible new Coinbase trade'],
    Bitstamp_error:['Flux Bitstamp indisponible ou invalide','Bitstamp feed unavailable or invalid'],
    Coinbase_error:['Flux Coinbase indisponible ou invalide','Coinbase feed unavailable or invalid']
  };
  const names=['Coinbase','Bitstamp'];
  function valid(s,r){
    const w=s.tao;
    if(r.version!==6||s.key!=='bittensor')return w===undefined;
    const count=(x,max)=>Number.isSafeInteger(x)&&x>=0&&x<=max;
    const stamp=x=>count(x,r.at)&&x>=r.start;
    const same=(a,b)=>a&&['slot','at','first','last','low','high','bps'].every(k=>a[k]===b[k]);
    if(!w||typeof w.reason!=='string'||!Object.hasOwn(reasons,w.reason)||
       !count(w.calls,8)||!count(w.tracked,r.slots)||!count(w.added,w.tracked)||
       w.added+s.verified_count>r.slots||(r.slots?!count(w.slot,r.expected-1):w.slot!==null)||
       (w.anchor!==null&&!stamp(w.anchor))||
       (w.confirmed!==null&&(!stamp(w.confirmed)||!w.anchor||w.confirmed<=w.anchor)))return false;
    if(w.anchor!==null){
      const {trading,transfers,convergence}=s.fragmentation.clocks;
      const markers=[...trading,...transfers].filter(x=>x.basis==='observed').map(x=>x.end)
        .concat(convergence.map(x=>x.start),s.reopenings.map(x=>x.detected));
      if(!markers.length||markers.some(t=>t===null||t>w.anchor))return false;
    }
    for(const name of names){
      const x=w.seen[name];
      if(!count(x.count,w.tracked)||(x.at!==null&&(!count(x.at,r.at)||!x.count||x.at<r.start-300)))return false;
    }
    const rows=(list,n)=>Array.isArray(list)&&list.length===n&&list.every((x,i)=>
      count(x.slot,w.slot)&&stamp(x.at)&&x.at>=r.start+x.slot*300&&count(x.first,x.last)&&count(x.last,x.at)&&
      x.at-x.first<=300&&x.last-x.first<=60&&names.includes(x.low)&&names.includes(x.high)&&x.low!==x.high&&
      Number.isFinite(x.bps)&&x.bps>=0&&x.bps<=10000&&(!i||x.slot<list[i-1].slot&&x.at<list[i-1].at));
    if(!rows(w.history,Math.min(w.added,12))||!rows(w.recent,Math.min(w.added+s.verified_count,2))||
       !w.history.every(x=>['reuse','rescue'].includes(x.source)))return false;
    const merged=[...s.verified.map(x=>({...x,source:'slinky'})),...w.history].sort((a,b)=>b.slot-a.slot);
    if(!w.recent.every((x,i)=>x.source===merged[i].source&&same(x,merged[i])))return false;
    const cur=w.recent[0];
    if(['rescue','reuse'].includes(w.reason)&&(!cur||cur.slot!==w.slot||cur.source!==w.reason))return false;
    if(cur&&cur.slot===w.slot&&cur.source!=='slinky'){
      const q=s.quality;
      if(!w.anchor||cur.first<w.anchor||cur.source!==w.reason||!q.at||cur.at<q.at||q.venues.Bitstamp.funding!=='enabled'||
         (cur.source==='rescue'?q.verdict!=='missing':!['blocked','unaligned','expired','reused'].includes(q.verdict))||
         !names.every(name=>{
           const v=q.venues[name];
           return v.market==='operational'&&!v.mode&&v.funding!=='restricted'&&v.flags.every(f=>f==='unmatched');
         }))return false;
    }
    return true;
  }

  function stage(w){
    if(!w?.anchor||w.recent[0]?.slot!==w.slot||w.recent.every(x=>x.source==='slinky'))return null;
    const [cur,prev]=w.recent;
    if(cur.first<w.anchor)return 'waiting';
    if(cur.bps>=10)return 'wide';
    return w.confirmed&&prev&&prev.first>=w.anchor&&prev.bps<10&&prev.last<cur.first&&
      cur.slot===prev.slot+1&&cur.at-prev.at<=390?'confirmed':'first';
  }

  function render(section,s,report,{node,tr,instant,elapsed}){
    const w=s.tao;
    if(!w)return;
    const card=node('div'),latest=w.recent[0];
    card.className='private-tao';
    const rate=n=>report.slots?n+'/'+report.slots+' · '+(100*n/report.slots).toLocaleString(
      OrbitI18n.language,{maximumFractionDigits:1})+' %':tr('Sans cycle','No cycles');
    const fmt=x=>x.bps.toLocaleString(OrbitI18n.language,{maximumFractionDigits:5})+tr(' pb',' bp');
    card.append(node('b',tr('Couverture TAO/USD','TAO/USD coverage')));
    const grid=node('div');
    for(const [title,count] of [[tr('Bruts Slinky','Raw Slinky'),s.count],
        [tr('Vérifiés Slinky','Verified Slinky'),s.verified_count],
        [tr('Avec contrôles directs','Including direct checks'),s.verified_count+w.added]]){
      const cell=node('div');cell.append(node('small',title),node('b',rate(count)));grid.append(cell);
    }
    card.append(grid);
    if(latest)card.append(node('p',tr('Dernière paire hors restriction','Last unrestricted pair')+' · '+
      tr(...reasons[latest.source])+' · '+fmt(latest)+' · '+instant(latest.at)+' · '+
      tr('Âge au bilan ','Age at snapshot ')+elapsed(report.at-latest.at)));
    card.append(node('p',tr(...reasons[w.reason])+' · '+w.calls+tr('/8 requêtes sur 60 min','/8 requests in 60 min')));
    if(w.confirmed)card.append(node('b',tr('Retour confirmé le ','Recovery confirmed at ')+instant(w.confirmed)));
    if(w.added)card.append(node('p',tr('Les délais de convergence Slinky excluent les contrôles directs.',
      'Slinky convergence times exclude direct checks.')));
    const details=node('details');
    details.append(node('summary',tr('Sources et contrôles directs','Sources and direct checks')+' · +'+w.added));
    for(const name of names){
      const x=w.seen[name];
      details.append(node('p','Slinky · '+name+' · '+x.count+'/'+w.tracked+tr(' cycles suivis',' tracked cycles')+' · '+
        (x.at?instant(x.at):w.reason==='unchecked'?tr(...reasons.unchecked):tr('Absent du cycle','Missing this cycle'))));
    }
    details.append(node('p',tr('Les contrôles directs restent hors des statistiques Slinky.',
      'Direct checks are excluded from Slinky statistics.')));
    for(const x of w.history)details.append(node('p',instant(x.at)+' · '+tr(...reasons[x.source])+' · '+
      fmt(x)+' · '+x.low+' → '+x.high+' · Δ '+(x.last-x.first)+' s'));
    card.append(details);section.append(card);
  }
  return {valid,stage,render};
})();
