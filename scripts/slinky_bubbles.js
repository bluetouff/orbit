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
  function validate(r){
    if(r?.version!==1||!int(r.start)||!int(r.at)||r.at>Math.floor(Date.now()/1000)||r.end!==r.start+604800||
        r.start>r.at||r.at>r.end||r.finished!==(r.at===r.end)||!int(r.slots)||!int(r.expected)||
        r.slots>r.expected||r.expected>2016||!Array.isArray(r.series)||r.series.length!==7||
        new Set(r.series.map(s=>s.key)).size!==7)return false;
    return r.series.every(s=>{
      if(typeof s.key!=='string'||!Object.hasOwn(names,s.key)||!int(s.count)||s.count>r.slots||
          !Array.isArray(s.history)||s.history.length!==Math.min(24,s.count))return false;
      const venues=s.key.startsWith('dex:')?['Binance',s.key==='dex:ethereum'?'Uniswap V4':'Uniswap V3']:['Coinbase','Bitstamp'];
      let before=r.at+1;
      for(const row of s.history){
        if(!int(row.at)||row.at>=before||row.at<r.start||!int(row.first)||!int(row.last)||
           row.first>row.last||row.last-row.first>60||row.last>row.at||row.at-row.first>370||
           !venues.includes(row.low)||!venues.includes(row.high)||row.low===row.high||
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
        const row=s.history[0],dex=s.key.startsWith('dex:');
        if(!row?.unusual||now-row.first>300||now-row.at>300)continue;
        const id=s.key.split(':').at(-1);
        const label=(dex?'CEX/DEX':'CEX/CEX')+' '+decimal(row.bps)+tr(' pb',' bp')+(row.qualified?' · '+tr('qualifié','qualified'):'');
        active.set(id,[...(active.get(id)||[]),label]);
      }
    }
    const label=tr('Écarts privés','Private spreads')+(active.size?' · '+active.size:'');
    if(open.textContent!==label)open.textContent=label;
    for(const button of document.querySelectorAll('#bubbleFields .orbit-bubble,#bubbleBenchmark')){
      const matches=active.get(button.dataset.bubble||'bitcoin');
      if(matches){
        button.dataset.privateGap='';button.setAttribute('aria-description',label+' · '+matches.join(' / '));
      }else if(button.hasAttribute('data-private-gap')){
        delete button.dataset.privateGap;button.removeAttribute('aria-description');
      }
    }
  }

  function show(){
    title.textContent=tr('Écarts entre places','Venue spreads');
    close.setAttribute('aria-label',tr('Fermer','Close'));
    picker.setAttribute('aria-label',tr('Charger le bilan privé','Open private report'));
    clear.textContent=tr('Effacer de cet onglet','Clear from tab');clear.hidden=!report;
    note.textContent=tr('Fichier local uniquement. Anneau orange sur la vue 24 h en direct pendant 5 min au maximum. Écart ≥ 10 pb sur deux relevés de même sens et supérieur à au moins 95 % des observations précédentes. Qualification avec activité élevée et écart au BTC.',
      'Local file only. Orange ring on live 24h bubbles for up to 5 min. Gap ≥ 10 bp twice in the same direction, above at least 95% of prior observations. Qualification also requires high activity and a move relative to BTC.');
    output.replaceChildren();
    if(invalid)output.append(node('p',tr('Rapport invalide.','Invalid report.')));
    if(!report)return;
    const bp=tr(' pb',' bp'),mval=(x,unit)=>x.n?decimal(x.median)+unit+' (n='+x.n+')':'∅';
    output.append(node('p',(report.finished?tr('Terminé','Finished'):tr('Relevé','Snapshot'))+' · '+time(report.at)+
      ' · '+report.slots+'/'+report.expected+' '+tr('cycles','cycles')));
    for(const s of report.series){
      const section=node('section'),r=s.history[0],dex=s.key.startsWith('dex:');
      const h=node('h3',names[s.key]+(dex?'/USDC · CEX/DEX':'/USD · CEX/CEX')+' · '+s.count);
      section.append(h);output.append(section);
      if(!r){section.append(node('p',tr('Aucune comparaison','No comparison')));continue;}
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
      for(const v of s.history)details.append(node('p',time(v.at)+' · '+decimal(v.bps)+bp+' · '+v.low+' → '+v.high));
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
      if(!file||file.size>150000)throw Error();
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
