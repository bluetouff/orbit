'use strict';
const OrbitObservatory=(()=>{
  const core=typeof module==='object'&&module.exports?require('./core.js'):OrbitCore;
  const horizons=[1,24,168,720], labels=['1H','24H','7D','30D'];
  const modes={broad:'Broad advance',bitcoin:'Bitcoin in front',split:'Divided market',stress:'Broad sell-off',mixed:'Mixed market'};
  const tags={resilient:'Relative resilience',behind:'Trailing BTC',broad:'Broad lead',rotation:'Broad rotation',narrow:'Narrow lead'};
  const phases={forming:'Forming',rolling:'Rolling-window effect',confirmed:'Confirmed rebound',weakening:'Losing momentum',interrupted:'Tracking interrupted',exited:'Below threshold'};
  const newSignals={crossing:'First crossing',confirmed:phases.confirmed,rolling:phases.rolling,weakening:phases.weakening};
  const activity={quiet:'Low turnover',usual:'Typical turnover',busy:'High turnover'};
  const strength={ahead:'Ahead of BTC',behind:'Trailing BTC',flat:'Near parity'};
  const tones={calm:'Calm',moderate:'Moderate',elevated:'Elevated',stress:'Stress',crisis:'Crisis'};
  const options={period:1,filtered:false,hours:24,regime:'all'};
  const utc=s=>typeof s==='string'&&/(Z|\+00:00)$/.test(s)?core.time(s):null;
  const numeric=(n,min=-100,max=100000)=>Number.isFinite(n)&&n>=min&&n<=max;
  const count=(n,max=1000,min=0)=>Number.isInteger(n)&&numeric(n,min,max);
  const object=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
  const known=(map,k)=>typeof k==='string'&&Object.hasOwn(map,k);
  const enough=(n,m)=>n>=10&&n>=4*m;
  const sample=r=>count(r?.n,90)&&count(r.missed,90-r.n);
  const knownSignal=k=>typeof k==='string'&&k!=='neutral'&&([core.ROTATIONS,core.HISTORY,core.PATTERNS,newSignals].some(m=>known(m,k))||/^(high|low)-(1h|24h|7d|30d)$/.test(k));
  function validScore(row,since,at){
    if(!sample(row)||!horizons.includes(row.hours)||!knownSignal(row.kind)||
       !(known(modes,row.regime)||['unknown','all'].includes(row.regime)))return false;
    if(row.nextDue!==null){
      const due=utc(row.nextDue);
      if(due===null||due<at-600000||!numeric(due-row.hours*3600000,since,at))return false;
    }else if(!row.n&&!row.missed)return false;
    const s=row.stats;
    if(!enough(row.n,row.missed))return s===null;
    const directional=known(core.ROTATIONS,row.kind)||known(newSignals,row.kind);
    return object(s)&&['move','btc','peer'].every(k=>numeric(s[k]))&&numeric(s.edge,-100100,100100)
      &&count(s.beats,row.n)&&(directional?count(s.hits,row.n):s.hits===null)
      &&(s.trend===null||directional&&row.n>=20&&Array.isArray(s.trend)&&s.trend.length===2&&s.trend.every(v=>count(v,10)));
  }
  function validFlags(item,at){
    if(!object(item)||!Array.isArray(item.flags)||item.flags.length!==5)return false;
    const {concentration:c,decline:d,correlation:r,stalled:s,failures:f}=item;
    if(c!==null&&(!count(c?.total,1000,20)||c.n!==Math.ceil(c.total/10)||!numeric(c.share,0,100)))return false;
    if(d!==null&&(!count(d?.n,1000,20)||!numeric(d.change,-100,100)||!numeric(at-utc(d.at),3600000,4200000)))return false;
    if(r!==null&&(!count(r?.n,1000,20)||!numeric(r.after,-1,1)||!numeric(r.before,-1,1)||!numeric(at-utc(r.at),0,87000000)))return false;
    if(s!==null&&(!count(s?.n,1000,20)||!count(s.busy,s.n)))return false;
    if(f!==null&&(!count(f?.n,1000,1)||!count(f.lost,f.n)))return false;
    const expected=[c&&c.share>=60,d&&d.change<=-10,r&&r.after-r.before>=.15,s&&s.busy>=2,f&&f.n>=3?2*f.lost>=f.n:null];
    return expected.every((v,i)=>v===item.flags[i])&&item.alert===(expected.filter(x=>x===null).length<=1?expected.filter(Boolean).length>=3:null);
  }
  function normalize(data,radar,since,at){
    if(!radar||data?.version!==1||!numeric(utc(data.since),since,at)||!validFlags(data.fragility,at)
       ||!Array.isArray(data.points)||!count(data.points.length,25,1)||!object(data.quality)||!object(data.sectors)
       ||!object(data.memory)||Object.keys(data.memory).length>1000)return null;
    const hits=radar.wave?.hits||[],baskets=radar.sectors.filter(s=>s.rank!==null);
    if(Object.keys(data.quality).length!==hits.length||Object.keys(data.sectors).length!==baskets.length)return null;
    for(const h of hits){
      const q=data.quality[h.id];
      if(!known(phases,q?.phase)||!numeric(q.peak,Math.max(h.change||0,0))||![true,false,null].includes(q.base)
         ||(q.kept===null)!==(q.peak===0||h.change===null)||q.kept!==null&&!numeric(q.kept,0,100)
         ||(q.phase==='exited')!==['failed','ended'].includes(h.status)||(q.phase==='interrupted')!==(h.status==='interrupted'))return null;
    }
    for(const s of baskets){
      const row=data.sectors[s.key];
      if(!known(tags,row?.tag)||!numeric(row.without,-100,Number.MAX_VALUE)||row.top!==null&&!numeric(row.top,0,100))return null;
    }
    let previous=Math.floor(at/3600000)-25;
    for(const p of data.points){
      const when=utc(p?.at),hour=Math.floor(when/3600000);
      if(!numeric(when,since,at)||hour<=previous||!(p.mode===null||known(modes,p.mode)))return null;
      previous=hour;
      for(const field of ['all','filtered']){
        if(!Array.isArray(p[field])||p[field].length!==3||!p[field].every(pair=>pair===null||
           Array.isArray(pair)&&pair.length===2&&count(pair[1],1000,20)&&count(pair[0],pair[1])))return null;
      }
    }
    const last=data.points.at(-1),market=radar.market;
    if(market?last.all[1]?.[0]!==market.ahead||last.all[1]?.[1]!==market.n:last.all[1]!==null)return null;
    if(core.time(last.at)!==at||last.mode!==(radar.market?.mode??null))return null;
    for(const [id,m] of Object.entries(data.memory)){
      if(!core.ID.test(id)||typeof m?.group!=='string'||!Array.isArray(m.samples)||m.samples.length!==4)return null;
      const parts=m.group.split('/');
      if(parts.length!==4||parts[0]!==last.mode||!known(strength,parts[1])||!known(activity,parts[2])||!known(tones,parts[3]))return null;
      for(const row of m.samples){
        if(!Array.isArray(row)||!count(row[0],90)||!count(row[1],90-row[0])||row.length!==(enough(row[0],row[1])?6:2))return null;
        if(row.length===6&&(!numeric(row[2])||!numeric(row[3],row[2])||!numeric(row[4],row[3])||!numeric(row[5],-100,0)))return null;
      }
    }
    if(!Array.isArray(data.study)||data.study.length!==4||!data.study.every(row=>
      sample(row)&&['alert','other'].includes(row.tag)&&[24,168].includes(row.hours)&&
      (enough(row.n,row.missed)?count(row.down,row.n)&&numeric(row.median):row.down===null&&row.median===null))||
      new Set(data.study.map(x=>x.tag+x.hours)).size!==4)return null;
    if(!Array.isArray(data.reliability)||data.reliability.length>700||!data.reliability.every(r=>validScore(r,utc(data.since),at))||
       new Set(data.reliability.map(x=>x.kind+'/'+x.hours+'/'+x.regime)).size!==data.reliability.length)return null;
    return data;
  }

  function anchor(label,href){
    const a=el('a','obs-link',label);a.href=href;return a;
  }
  function heading(box,label,detail){
    const row=el('div','insight-heading');
    row.append(el('h3','',label),el('b','',detail,false));box.append(row);
  }
  function metrics(box,entries){
    const line=el('div','metric-line');
    for(const [key,value] of entries)line.append(metric(key,value));
    box.append(line);
  }
  function choose(box,title,entries,selected,id,change){
    const wrap=el('label','research-label',title),select=el('select','research-scope');
    select.id=id;
    for(const [v,label] of entries){
      const option=el('option','',label);option.value=v;option.selected=selected===v;select.append(option);
    }
    select.addEventListener('change',()=>{change(select.value);renderInsight();});
    wrap.append(select);box.append(wrap);
  }
  function buttons(box,items,selected,id,change){
    const row=el('div','segments insight-periods obs-options');
    row.setAttribute('role','group');row.setAttribute('aria-label',t('Observation period'));
    for(const [v,label] of items){
      const b=button(label,'',()=>{change(v);renderInsight();});b.id=id+v;
      b.setAttribute('aria-pressed',String(selected===v));row.append(b);
    }
    box.append(row);
  }
  function hit(row,q){
    if(!q)return;
    const label=el('strong','obs-status',phases[q.phase]);label.dataset.phase=q.phase;
    row.append(label);
    if(q.base)row.append(insightNote('The crossing required the 24H window to shift. With the previous base held fixed it would not have crossed.'));
    if(q.base===null)row.append(insightNote('No comparable quote just before the crossing.'));
    if(q.peak>0)row.append(insightNote(t('Best gain vs BTC {peak} · retained {kept}',{peak:pct(q.peak),kept:rateText(q.kept)})));
  }
  function sector(row,s){
    if(!s)return;
    row.append(el('strong','obs-status',tags[s.tag]),insightNote(t('Median without the strongest member {value}',{value:pct(s.without)})));
    if(s.top!==null)row.append(insightNote(t('The strongest member accounts for {share} of positive relative returns.',{share:rateText(s.top)})));
  }
  function memory(box,id){
    const data=historical()?.research?.observatory;
    if(!data)return;
    const section=el('section','result-row obs-memory');box.append(section);
    section.append(el('h3','','Similar market conditions'));
    const record=Object.hasOwn(data.memory,id)?data.memory[id]:null;
    if(!record){
      section.append(insightNote('No matched context. A current regime, turnover, BTC return and a nominal US risk reading are required.'));return;
    }
    const [mode,relative,band,tone]=record.group.split('/');
    const conditions=[modes[mode],id==='bitcoin'?null:strength[relative],activity[band]].filter(Boolean).map(v=>t(v));
    conditions.push(t('US risk')+' · '+t(tones[tone]));
    section.append(insightNote(conditions.join(' · ')));
    const pending=[];
    record.samples.forEach(([n,missing,low,mid,high,worst],i)=>{
      if(n+missing===0){pending.push('+'+t(labels[i]));return;}
      const row=el('div','obs-memory-row');section.append(row);
      heading(row,'+'+t(labels[i]),t('{n} measured · {missed} missing',{n,missed:missing}));
      if(mid!==undefined)metrics(row,[['Median USD',pct(mid)],['Middle 50%',pct(low)+' / '+pct(high)],['Worst drawdown',pct(worst)]]);
    });
    if(pending.length)section.append(insightNote(t('No matching window closed yet · {periods}',{periods:pending.join(' · ')})));
    section.append(insightNote('Actual earlier windows for this asset. At least 10 measured and 80% coverage per horizon. Drawdowns use observed quotes only.'));
  }

  function series(points,period,filtered){
    return points.map(p=>{
      const pair=p[filtered?'filtered':'all'][period];
      return {at:p.at,mode:p.mode,pair,y:pair?100*pair[0]/pair[1]:null,hour:Math.floor(core.time(p.at)/3600000)};
    });
  }
  function momentum(rows){
    const [a,b,c]=rows.slice(-4,-1);
    if(!a||!b||!c||[a,b,c].some(x=>x.y===null)||c.hour-b.hour!==1||b.hour-a.hour!==1||
       rows.at(-1).hour-c.hour!==1)return null;
    return {delta:c.y-b.y,acceleration:(c.y-b.y)-(b.y-a.y)};
  }
  function chart(values){
    const svg=(tag,attrs,text)=>{
      const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
      for(const [k,v] of Object.entries(attrs))node.setAttribute(k,String(v));
      if(text!==undefined)node.textContent=text;
      return node;
    };
    const plot=svg('svg',{viewBox:'0 0 480 196',role:'img','aria-label':t('Share ahead of BTC by UTC hour')});
    const last=values.at(-1).hour;
    for(const n of [0,50,100]){
      const y=154-1.36*n;
      plot.append(svg('line',{x1:55,x2:461,y1:y,y2:y,class:'obs-grid'}),svg('text',{x:47,y:y+5,'text-anchor':'end'},n+'%'));
    }
    for(const n of [24,18,12,6,0]){
      const x=456-n*16.5;
      plot.append(svg('text',{x,y:182,'text-anchor':n?'middle':'end'},n?'-'+n+'h':t('Now')));
    }
    let previous=null;
    for(const p of values){
      if(p.y===null){previous=null;continue;}
      const x=456-(last-p.hour)*16.5,y=154-1.36*p.y;
      if(previous&&p.hour===previous.hour+1)plot.append(svg('line',{x1:previous.x,y1:previous.y,x2:x,y2:y,class:'obs-line'}));
      const dot=svg('circle',{cx:x,cy:y,r:p.hour===last?5:3.5,class:p.hour===last?'obs-last':'obs-dot'});
      dot.append(svg('title',{},date(p.at)+' · '+p.pair.join('/')+' · '+rateText(p.y)));plot.append(dot);
      previous={x,y,hour:p.hour};
    }
    return plot;
  }
  const pts=v=>(v>0?'+':'')+decimal(v,1)+' pts';
  function breadth(box,data){
    buttons(box,labels.slice(0,3).map((s,i)=>[i,s]),options.period,'breadth-',v=>options.period=v);
    choose(box,'Reference',[[false,'Full market'],[true,'Screened']],options.filtered,'breadth-universe',v=>options.filtered=v==='true');
    const rows=series(data.points,options.period,options.filtered),current=rows.at(-1);
    const panel=el('section','radar-summary obs-chart');
    heading(panel,'Ahead of BTC',current.pair?current.pair.join('/')+' · '+rateText(current.y):t('Unavailable'));
    panel.append(chart(rows));
    const delta=momentum(rows);
    if(delta)metrics(panel,[['Last closed hour',pts(delta.delta)],['Acceleration',pts(delta.acceleration)]]);
    else panel.append(insightNote('Three consecutive closed hours are needed to measure acceleration.'));
    box.append(panel,insightNote('Last observation per UTC hour. Changes are in percentage points. Gaps stay empty. The current hour is provisional.'));
    if(options.filtered)box.append(insightNote('Excludes identified stablecoins and tokenized assets. The list is partial.'));
    const prior=rows.slice(0,-1).reverse().find(p=>p.mode&&current.mode&&p.mode!==current.mode&&p.pair);
    if(prior&&current.pair)box.append(insightNote(t('Last different regime · {mode} · {date} · {share} · change {gap}',
      {mode:t(modes[prior.mode]),date:date(prior.at),share:rateText(prior.y),gap:pts(current.y-prior.y)})));
    const list=el('div','obs-series');box.append(list);
    for(const p of [...rows].reverse()){
      const line=el('div','obs-reading');
      line.append(el('span','',date(p.at),false),el('span','',p.mode?modes[p.mode]:'Unavailable'),
        el('b','',p.pair?p.pair.join('/')+' · '+rateText(p.y):t('Unavailable'),false));list.append(line);
    }
  }
  function flagsText(f){
    return t('Active criteria · {n} · {valid}/5 measured',{n:f.flags.filter(Boolean).length,valid:f.flags.filter(x=>x!==null).length});
  }
  function fragility(box,data){
    const f=data.fragility,{concentration:c,decline:d,correlation:r,stalled:s,failures:w}=f;
    const panel=el('section','radar-summary');
    heading(panel,f.alert===null?'Incomplete coverage':f.alert?'Fragility detected':'Below alert threshold',flagsText(f));
    panel.append(insightNote('An alert needs three active conditions and at least four measured. Each condition is evaluated separately.'));
    box.append(panel);
    const readings=[
      ['Concentrated gains',c&&t('Top {n} of {total} · {share} of gains',{...c,share:rateText(c.share)}),'The top decile accounts for at least 60% of positive 24H USD returns.'],
      ['Falling participation',d&&pts(d.change)+' · '+d.n+' · '+date(d.at),'The share beating BTC over 24H fell by at least 10 points in about an hour, on identical assets.'],
      ['Rising correlations',r&&decimal(r.before)+' → '+decimal(r.after)+' · '+r.n+' · '+date(r.at),'Median correlation with BTC rises by at least 0.15 across two separate seven-day windows.'],
      ['Activity without movement',s&&s.busy+'/'+s.n,'At least two assets show unusual turnover with a price change within 0.5% over 24H.'],
      ['False starts',w&&w.lost+'/'+w.n,'At least half lost the threshold within an hour. Three completed observations minimum.']
    ];
    readings.forEach(([title,value,rule],i)=>{
      const row=el('section','result-row obs-flag'),flag=f.flags[i];
      row.dataset.active=String(flag);heading(row,title,t(flag===null?'Unavailable':flag?'Active':'Inactive'));
      if(value)row.append(el('b','',value,false));
      row.append(insightNote(rule));box.append(row);
    });
    box.append(el('h3','','After an alert'),insightNote('Share of windows with a negative median USD return. The initial assets stay fixed. Only measured groups with 10 windows and 80% coverage show results.'));
    const closed=data.study.filter(r=>r.n+r.missed>0);
    if(!closed.length)box.append(insightNote('Monitoring at +24H and +7D. No completed window yet.'));
    for(const row of closed){
      const section=el('section','result-row');
      heading(section,t(row.tag==='alert'?'With alert':'Without alert')+' · +'+t(row.hours===24?'24H':'7D'),t('{n} measured · {missed} missing',{n:row.n,missed:row.missed}));
      if(row.down!==null)metrics(section,[['Negative returns',row.down+'/'+row.n],['Median USD',pct(row.median)]]);
      box.append(section);
    }
  }
  function reliability(box,data){
    const panel=el('section','radar-summary');
    heading(panel,'Signal reliability','v1 · '+date(data.since));
    panel.append(insightNote('Prospective observations only. A directional signal must beat both BTC and its peers in the expected direction. Ties count as misses. Other signals are descriptive.'));
    box.append(panel);
    buttons(box,horizons.map((n,i)=>[n,'+'+t(labels[i])]),options.hours,'reliable-',v=>options.hours=v);
    choose(box,'Regime at detection',[['all','All regimes'],...Object.entries(modes),['unknown','Unknown']],options.regime,'reliable-regime',v=>options.regime=v);
    const matching=data.reliability.filter(r=>r.hours===options.hours&&r.regime===options.regime);
    const selected=matching.filter(r=>r.n+r.missed>0);
    const pending=matching.filter(r=>r.n+r.missed===0);
    const title=r=>known(newSignals,r.kind)?newSignals[r.kind]:journalLabel(r.kind);
    const value=r=>r.stats?.hits!=null?r.stats.hits/r.n:r.stats?2:3;
    selected.sort((a,b)=>value(a)-value(b)||b.n-a.n||a.kind.localeCompare(b.kind));
    const start=utc(data.since);
    const earlier=options.regime==='all'?historical().research.windows.filter(w=>w.hours===options.hours&&w.scope==='all'&&
      w.nextDue&&core.time(w.nextDue)-w.hours*3600000<start):[];
    const firstDue=list=>date(new Date(Math.min(...list.map(r=>core.time(r.nextDue)))).toISOString());
    if(earlier.length)box.append(insightNote(t('Research is still tracking {n} earlier windows. First due {date}. This method only counts new detections.',{n:earlier.length,date:firstDue(earlier)})),
      anchor('Earlier Research results','#research'));
    if(!matching.length&&!earlier.length)box.append(insightNote('No observations for this regime and horizon.'));
    if(selected.length)box.append(insightNote('Lowest measured hit rates first. At least 10 measured windows and 80% coverage. Changes compare consecutive blocks of 10 complete windows.'));
    const directional=selected.filter(r=>r.stats?.hits!=null);
    if(directional.length>=2){
      const first=directional[0];
      box.append(el('p','radar-alert',t('Lowest observed rate · {rate}',{rate:rateText(100*first.stats.hits/first.n)})));
    }
    for(const r of selected){
      const row=el('section','result-row obs-score'),s=r.stats;
      heading(row,title(r),t('{n} measured · {missed} missing',{n:r.n,missed:r.missed}));
      const direction=['lagging','fading','weakening'].includes(r.kind)?'Below both benchmarks':
        ['leading','recovering','crossing','confirmed','rolling'].includes(r.kind)?'Above both benchmarks':'Descriptive signal';
      row.append(insightNote(direction));
      if(s){
        if(s.hits!==null)row.append(el('strong','obs-score-value',t('Direction confirmed · {hits}/{n} · {rate}',{hits:s.hits,n:r.n,rate:rateText(100*s.hits/r.n)})));
        metrics(row,[['Median USD',pct(s.move)],['Bitcoin',pct(s.btc)],['Comparable assets',pct(s.peer)],['Beat BTC',s.beats+'/'+r.n],['Gap vs peers',pts(s.edge)]]);
        if(s.trend)row.append(insightNote(t('Previous 10 → latest 10 · {old}/10 → {recent}/10',{old:s.trend[0],recent:s.trend[1]})));
      }else row.append(insightNote(r.n<10?'First measurements pending':'Too many missing observations'));
      if(r.nextDue)row.append(insightNote(t('Next measurement from {date}',{date:date(r.nextDue)})));
      box.append(row);
    }
    if(pending.length){
      const waiting=el('section','result-row obs-pending');
      heading(waiting,'Tracking in progress',t('Signals · {n}',{n:pending.length}));
      waiting.append(insightNote(t('Next measurement from {date}',{date:firstDue(pending)})),
        insightNote('No completed window yet. Statistics require 10 measured windows and 80% coverage.'),
        insightNote(pending.map(r=>t(title(r))).join(' · ')));
      box.append(waiting);
    }
    box.append(el('h3','','Method history'),insightNote(t('Observatory v1 · {date} · Frozen entry regimes, peer comparisons and reversal quality.',{date:date(data.since)})),
      insightNote(t('Research v1 · {date} · Original signal cohorts.',{date:date(historical().research.since)})),
      anchor('Earlier Research results','#research'),insightNote('Retrospective charts are excluded from these results. No simulated outcomes are combined with observations.'));
  }

  const storage='orbit.alerts.v1';
  function settings(){
    const saved=readStorage(storage,null);
    return {limit:[2,5,10].includes(saved?.limit)?saved.limit:0,phase:saved?.phase===true,risk:saved?.risk===true};
  }
  function context(research){
    const m=research?.radar?.market;
    if(!m||!research.observatory)return null;
    const ranked=research.radar.sectors.filter(s=>s.rank!==null);
    const leaders=ranked.length>1?ranked.filter(s=>s.rank===1).map(s=>s.key):[];
    const w=research.radar.wave;
    const wave=w?{start:w.start,failed:w.hits.filter(h=>h.status==='failed').length,
      confirmed:Object.values(research.observatory.quality).filter(q=>q.phase==='confirmed').length}:null;
    return {mode:m.mode,ahead:m.ahead,n:m.n,alert:research.observatory.fragility.alert,leaders,wave};
  }
  function contextValid(c,at){
    if(c==null)return true;
    if(!object(c)||!known(modes,c.mode)||!count(c.n,1000,20)||!count(c.ahead,c.n)||![null,false,true].includes(c.alert))return false;
    if(Object.keys(c).length===4)return true;
    const keys=typeof module==='object'&&module.exports?require('./radar.js').names:OrbitRadar.names;
    return Object.keys(c).length===6&&Array.isArray(c.leaders)&&c.leaders.length<=7&&
      new Set(c.leaders).size===c.leaders.length&&c.leaders.every(k=>known(keys,k))&&
      (c.wave===null||object(c.wave)&&Object.keys(c.wave).length===3&&numeric(utc(c.wave.start),at-86400000,at)&&
       count(c.wave.confirmed)&&count(c.wave.failed,1000-c.wave.confirmed));
  }
  function preferences(box){
    const section=el('section','result-row obs-prefs'),values=settings();
    section.append(el('h3','','Local alerts'),insightNote('Visible in this browser when Orbit is open. USD moves and phase changes use your previous visit. No background notifications.'));
    const select=el('select','research-scope');select.id='alert-limit';
    for(const n of [0,2,5,10]){
      const option=el('option','',n?'±'+n+'%':'Off');option.value=n;option.selected=n===values.limit;select.append(option);
    }
    const label=el('label','research-label','Watchlist price move');label.append(select);section.append(label);
    const save=()=>{
      try{localStorage.setItem(storage,JSON.stringify(values));OrbitRadar.brief();renderInsight();}
      catch{toast('Browser storage is unavailable.');}
    };
    select.addEventListener('change',()=>{values.limit=Number(select.value);save();});
    for(const [key,text] of [['phase','Watchlist phase changes'],['risk','Market fragility']]){
      const label=el('label','research-label'),input=el('input');input.type='checkbox';input.id='alert-'+key;
      input.checked=values[key];input.addEventListener('change',()=>{values[key]=input.checked;save();});
      label.append(input,el('span','',text));section.append(label);
    }
    box.append(section);
  }
  function watchChanges(previous,current,compare,prefs){
    const changes=[];
    if(!previous||!current||previous.at>=current.at)return changes;
    for(const row of current?.rows||[]){
      const before=previous?.rows.find(r=>r.id===row.id),diff=compare(before,row);
      if(!diff)continue;
      const triggers=[];
      if(prefs.limit&&diff.change!==null&&Math.abs(diff.change)>=prefs.limit-1e-10)triggers.push('±'+prefs.limit+'% · '+pct(diff.change)+' USD');
      if(prefs.phase&&diff.phase)triggers.push(diff.phase.map(journalLabel).join(' → '));
      const signal=diff.added?.length||diff.removed?.length;
      if(diff.change||diff.phase||signal)changes.push({row,diff,alert:!!triggers.length,signal,triggers});
    }
    changes.sort((a,b)=>Number(b.alert)-Number(a.alert)||Number(!!b.diff.phase)-Number(!!a.diff.phase)||Math.abs(b.diff.change)-Math.abs(a.diff.change));
    return changes;
  }
  function notes(research,previous,current,changes,prefs,full){
    const result=[],m=context(research),data=research.observatory;
    const old=previous?.at<current?.at?previous.context:null;
    const add=(label,value,href,alert=false)=>result.push({label,value,href,alert});
    const first=changes[0];
    if(first){
      const name=byId(first.row.id)?.symbol.toUpperCase()||first.row.id;
      const value=first.alert?first.triggers[0]:first.diff.phase?first.diff.phase.map(journalLabel).join(' → '):first.signal&&!first.alert?
        (first.diff.added.length?t('New'):t('Ended'))+' · '+journalLabel(first.diff.added[0]||first.diff.removed[0]):pct(first.diff.change)+' USD';
      add(first.alert?t('Alerts · {n}',{n:changes.filter(x=>x.alert).length}):t('Since your last visit'),name+' · '+value,first.alert&&!full?'briefing':'changes',first.alert);
    }
    if(m){
      const mode=old&&old.mode!==m.mode?t(modes[old.mode])+' → '+t(modes[m.mode]):t(modes[m.mode]);
      const change=old?' · '+pts(100*(m.ahead/m.n-old.ahead/old.n)):'';
      add(mode,t('{n}/{total} beat BTC',{n:m.ahead,total:m.n})+change,'breadth');
    }
    const flags=data.fragility;
    if(flags.alert||old?.alert===true&&flags.alert===false)
      add(t(flags.alert?'Fragility detected':'Below alert threshold'),flagsText(flags),'fragility',prefs.risk&&flags.alert);
    const w=research.radar.wave;
    if(w&&w.hits.length){
      const before=old?.wave?.start===w.start?old.wave:null;
      const reading=(n,prior)=>before&&n!==prior?prior+' → '+n:n;
      const confirmed=reading(m?.wave?.confirmed??Object.values(data.quality).filter(q=>q.phase==='confirmed').length,before?.confirmed);
      const failed=reading(w.hits.filter(h=>h.status==='failed').length,before?.failed);
      add(t('Reversals against BTC'),t('Confirmed · {confirmed} · False starts · {failed}',{confirmed,failed}),'radar');
    }
    const leaders=research.radar.sectors.filter(s=>s.rank===1);
    if(leaders.length&&research.radar.sectors.filter(s=>s.rank!==null).length>1){
      const leader=leaders[0];
      const label=leaders.length===1?t(tags[data.sectors[leader.key].tag]):t('Joint leaders');
      const detail=leaders.length===1?' · '+leader.ahead+'/'+leader.ids.length:'';
      const names=keys=>keys.map(k=>t(OrbitRadar.names[k])).join(', ');
      const keys=leaders.map(x=>x.key);
      const from=old?.leaders?.length&&old.leaders.join()!==keys.join()?names(old.leaders)+' → ':'';
      add(label,from+names(keys)+' · '+pct(leader.now)+' vs BTC'+detail,'sectors');
    }
    if(!result.some(r=>r.href==='fragility'))add(t('Market fragility'),flagsText(flags),'fragility');
    if(!first&&current)add(t('Watchlist'),t('Since your last visit'),'changes');
    return result.slice(0,4);
  }
  function brief(previous,current,compare,disabled,full=null){
    const box=full||$('orbitBrief'),research=historical()?.research;
    if(!full){box.hidden=true;if(!research?.observatory||state.picking||state.error)return;box.hidden=false;}
    if(!research?.observatory||state.error){box.append(insightNote('Radar data unavailable for this observation.'));return;}
    const prefs=disabled?{}:settings(),changes=watchChanges(previous,current,compare,prefs);
    const entries=notes(research,previous,current,changes,prefs,full);
    const list=el('div','obs-headlines');
    for(const {label,value,href,alert} of entries){
      const a=anchor('','#'+href);a.dataset.alert=String(alert);
      a.append(el('span','',label,false),el('b','',value,false));list.append(a);
    }
    if(full){
      box.append(insightNote(date(research.observed)+' · '+t('Full market')+' · 24H'),list);
      if(previous&&current)box.append(insightNote(t('Previous observation · {date}',{date:date(new Date(previous.at).toISOString())})));
      const triggered=changes.filter(x=>x.alert);
      if(triggered.length){
        box.append(el('h3','',t('Alerts · {n}',{n:triggered.length})));
        for(const item of triggered){
          const line=el('div','result-row obs-trigger');
          line.append(OrbitRadar.liveName(item.row.id),el('span','obs-status',item.triggers.join(' · '),false));box.append(line);
        }
        box.append(anchor('Since your last visit','#changes'));
      }
      if(!disabled)preferences(box);
      else box.append(anchor('Enable comparison','#changes'));
      return;
    }
    const btn=anchor('Briefing','#briefing');btn.append(el('span','',research.observed.slice(11,16)+' UTC',false));
    const copy=el('span','sr-only');copy.setAttribute('role','status');
    const message=entries.filter(item=>item.alert).map(item=>item.label+' '+item.value).join(' · ');
    const old=box.querySelector('[role=status]');
    if(!old)box.append(copy);
    if((old||copy).textContent!==message)(old||copy).textContent=message;
    if(box.firstElementChild?.matches('a')){
      if(box.firstElementChild.textContent!==btn.textContent)box.firstElementChild.replaceWith(btn);
      if(!box.children[1].isEqualNode(list))box.children[1].replaceWith(list);
    }else box.prepend(btn,list);
  }
  return {normalize,hit,sector,memory,series,momentum,breadth,fragility,reliability,brief,context,contextValid,storage};
})();
if(typeof module==='object'&&module.exports)module.exports=OrbitObservatory;
