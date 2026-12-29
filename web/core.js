(function(root, factory) {
  const core = factory();
  if (typeof module === 'object' && module.exports) module.exports = core;
  else root.OrbitCore = core;
})(globalThis, function() {
  'use strict';
  const TF = { '1h':'price_change_percentage_1h_in_currency', '24h':'price_change_percentage_24h_in_currency',
    '7d':'price_change_percentage_7d_in_currency', '30d':'price_change_percentage_30d_in_currency' };
  const ID = /^[a-z0-9][a-z0-9._-]{0,79}$/i;
  const MAX_FAV = 50, MIN_PEERS = 20;
  const DEFAULTS = Object.freeze({tf:'24h',metric:'perf',filter:'all',signalsOpen:true,bubbleMotion:true,layout:'map',sort:'rank',reference:'all',base:'USD'});
  const ROTATIONS = Object.freeze({leading:'Persistent strength',recovering:'Recovery',fading:'Losing ground',lagging:'Persistent weakness',neutral:'Near parity'});
  const PATTERNS = Object.freeze({heavyRise:'High-activity rally',thinRise:'Low-activity rally',busyFlat:'High activity, flat price',heavyFall:'High-activity decline'});
  const HISTORY = Object.freeze({volume:'Turnover anomaly',expansion:'Volatility breakout',intense:'Top 5% turnover'});
  // Partial, ID-based exclusions. Sources and review date are visible in the UI.
  // Do not infer a category from a symbol, price or absence from these lists.
  const REFERENCE_REVIEW = '2026-10-03';
  const REFERENCE_SOURCES = Object.freeze({
    stablecoin:'https://www.coingecko.com/en/categories/stablecoins',
    tokenized:'https://www.coingecko.com/en/categories/tokenized-products'
  });
  const STABLECOINS = new Set(['tether','usd-coin','usds','ethena-usde','dai','usd1-wlfi','global-dollar','paypal-usd','ripple-usd','falcon-finance','united-stables','usdd','bfusd','usdgo','gho','open-usd','usual-usd','ylds','true-usd','usdtb','euro-coin','first-digital-usd','apxusd','re-protocol-reusd','crvusd','agora-dollar','frax','usx','societe-generale-forge-eurcv']);
  const TOKENIZED = new Set(['figure-heloc','tether-gold','hashnote-usyc','ondo-us-dollar-yield','blackrock-usd-institutional-digital-liquidity-fund','pax-gold','spiko-amundi-overnight-swap-fund-eur','blockchain-capital','superstate-short-duration-us-government-securities-fund-ustb','eutbl']);
  const referenceGroup = id => STABLECOINS.has(id)?'stablecoin':TOKENIZED.has(id)?'tokenized':null;
  const text = (v, max = 96) => String(v == null ? '' : v).replace(/[\u0000-\u001f\u007f]/g, '').trim().slice(0,max);
  function num(v, lo = -Infinity, hi = Infinity) {
    if (!['number','string'].includes(typeof v) || (typeof v === 'string' && !v.trim())) return null;
    const n = Number(v);
    return Number.isFinite(n) && n >= lo && n <= hi ? n : null;
  }
  function time(v) { const n = typeof v === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(v) ? Date.parse(v) : NaN; return Number.isFinite(n) ? n : null; }
  const isXstock = c => c?.asset_type==='xstock'||/(?:^kraken-|xstocks?$)/i.test(c?.id||'')||/\bxstocks?\b/i.test(c?.name||'');
  const assetSource = () => 'coingecko_markets';
  const VOTE_ASSETS=Object.freeze({bitcoin:'BTC',ethereum:'ETH',solana:'SOL',chainlink:'LINK',bittensor:'TAO'});
  const DEX=new Set(['Raydium','Uniswap V3','Uniswap Base','Osmosis']);
  const venues=new Set([...DEX,'Binance','Coinbase','Bitstamp','Kraken','OKX','KuCoin','Gate','Bybit']);
  function normalizeSpreads(data,at){
    if(!data||!Number.isFinite(at)||!data.daily||!data.connect||Object.keys(data).length!==2)return null;
    const result={daily:{},connect:{}};
    for(const feed of ['daily','connect']){
      if(typeof data[feed]!=='object'||Array.isArray(data[feed]))return null;
      for(const [cid,record] of Object.entries(data[feed])){
        if(!Object.hasOwn(VOTE_ASSETS,cid)||!record||Object.keys(record).length!==2)return null;
        const {checked,samples}=record;
        if(!Number.isSafeInteger(checked)||checked<=0||checked>at/1000||!Array.isArray(samples)||samples.length>31)return null;
        let prior=0,end=0;
        for(const s of samples){
          if(!s||Object.keys(s).length!==7||s.from<=end||![s.at,s.from,s.to].every(Number.isSafeInteger)||s.at<=prior||s.at>checked||
             s.from<s.at-300||s.to>s.at||s.from>s.to||s.to-s.from>60||
             prior&&(feed==='daily'?Math.floor(s.at/86400)===Math.floor(prior/86400):s.at-prior<300)||
             !venues.has(s.low)||!venues.has(s.high)||s.low===s.high||!['USD','USDT','USDC'].includes(s.quote)||
             !Number.isFinite(s.bps)||s.bps<0||s.bps>10000)return null;
          if(feed==='daily'&&[s.low,s.high].includes('Uniswap Base'))return null;
          prior=s.at;end=s.to;
        }
        result[feed][cid]={checked,samples};
      }
    }
    return result;
  }
  function spreadStats(record,feed,now=Date.now()){
    const current=record?.samples.at(-1),daily=feed==='daily',at=now/1000;
    if(!current||current.at!==record.checked||!Number.isFinite(at)||at<current.at||
       (daily?Math.floor(at/86400)!==Math.floor(current.at/86400):at-current.from>600))return null;
    const same=s=>s.quote===current.quote&&[current.low,current.high].includes(s.low)&&[current.low,current.high].includes(s.high);
    const previous=record.samples.slice(0,-1).filter(same);
    const percentile=previous.length>=10?100*previous.filter(s=>s.bps<=current.bps).length/previous.length:null;
    let streak=0,later=current;
    for(const row of record.samples.slice().reverse()){
      if(!same(row)||row.low!==current.low||row.bps<10||later.at-row.at>(daily?90000:420))break;
      streak++;later=row;
    }
    return {current,streak,percentile,n:previous.length};
  }
  function currentVote(snapshot,id,now=Date.now()){
    const row=snapshot?.votes?.get(id);
    if(!row||snapshot.status.coingecko_votes?.ok!==true)return null;
    const age=now-time(row.fetched_at);
    return age>=-60000&&age<=90000000?row:null;
  }
  function normalizeSnapshot(d) {
    if (!d || !Array.isArray(d.coins)) throw new Error('Invalid snapshot');
    const ids = new Set(), coins = [];
    for (const c of d.coins.slice(0,1250)) {
      if (!c || typeof c !== 'object') continue;
      const id=text(c.id,80), symbol=text(c.symbol,20), name=text(c.name);
      if (!ID.test(id) || !/^[a-z0-9][a-z0-9._-]{0,19}$/i.test(symbol) || !name || ids.has(id)) continue;
      if(c.asset_type!=null&&c.asset_type!=='crypto') continue;
      if(isXstock(c)||c.price_source==='kraken') continue;
      const o={id,symbol,name,has_logo:c.has_logo!==false,asset_type:'crypto'};
      for (const k of ['current_price','market_cap','total_volume','ath','circulating_supply']) o[k]=num(c[k],0);
      if (o.current_price===null||['market_cap','total_volume'].some(k=>o[k]===null)) continue;
      const low=num(c.low_24h,0),high=num(c.high_24h,0);
      if(low>0&&low<=o.current_price&&o.current_price<=high){
        o.low_24h=low;o.high_24h=high;
      }
      o.price_source='coingecko';
      o.market_cap_rank=num(c.market_cap_rank,1,1000000);
      for (const k of Object.values(TF)) o[k]=num(c[k],-100,100000);
      o.last_updated=time(c.last_updated)!==null?text(c.last_updated,40):null;
      o.observationInvalid=c.last_updated!=null&&o.last_updated===null;
      o.spark=Array.isArray(c.spark)?c.spark.slice(0,240).map(v=>num(v,0)).filter(v=>v!==null):[];
      ids.add(id);coins.push(o);
    }
    if (!coins.length) throw new Error('No valid market data');
    const status={};
    for (const key of ['coingecko_markets','coingecko_global','alternative_me','coingecko_votes','fred']) {
      const s=d.status?.[key];
      if (!s || typeof s!=='object') continue;
      status[key]={ok:s.ok===true,enabled:s.enabled!==false,reused:s.reused===true,
        fetched_at:time(s.fetched_at)!==null?s.fetched_at:null,
        attempted_at:time(s.attempted_at)!==null?s.attempted_at:null,
        last_success_at:time(s.last_success_at)!==null?s.last_success_at:null,
        retry_at:time(s.retry_at)!==null?s.retry_at:null,
        policy:s.policy==='demo-250-v1'?s.policy:null,
        ttl:num(s.ttl,1,86400),http_status:Number.isInteger(s.http_status)&&s.http_status>=400&&s.http_status<=599?s.http_status:null,error:text(s.error,60)};
    }
    const macro={};
    for (const key of ['usd','us10y']) {
      const m=d.macro?.[key],value=num(m?.value,-100000,100000);
      if (value!==null) macro[key]={value,change:num(m.change),date:/^\d{4}-\d{2}-\d{2}$/.test(m.date)?m.date:null};
    }
    const votes=new Map();
    for(const id of Object.keys(VOTE_ASSETS)){
      const row=d.votes?.[id];
      if(row?.ok===true&&time(row.fetched_at)!==null&&[row.up,row.down].every(v=>Number.isFinite(v)&&v>=0&&v<=100)
        &&Math.abs(row.up+row.down-100)<=.010001)votes.set(id,{up:row.up,down:row.down,fetched_at:row.fetched_at});
    }
    const index=d.fear_greed,delta=v=>Number.isInteger(v)&&index.value-v>=0&&index.value-v<=100?v:null;
    const fear=Number.isInteger(index?.value)&&index.value>=0&&index.value<=100&&time(index.observed_at)!==null
      &&['Extreme Fear','Fear','Neutral','Greed','Extreme Greed'].includes(index.label)?
      {value:index.value,label:index.label,observed_at:index.observed_at,week:delta(index.change_7d),month:delta(index.change_30d)}:null;
    const g=d.global;
    return {coins,status,macro,fear,votes,spreads:normalizeSpreads(d.spreads,time(d.snapshot)),indicators:normalizeIndicators(d.indicators,status.coingecko_markets),snapshot:time(d.snapshot)!==null?d.snapshot:null,
      global:{cap:num(g?.total_market_cap?.usd,0),change:num(g?.market_cap_change_percentage_24h_usd,-100,100),
        btc:num(g?.market_cap_percentage?.btc,0,100)}};
  }
  const SOCIAL={awakening:'Social awakening',divergence:'Social divergence',recovery:'Recovery with attention',
    overheat:'Overheating',cooling:'Social slowdown',concentrated:'Concentrated attention'};
  function normalizeSocial(data,at){
    const assets=['bitcoin','ethereum','solana','chainlink','bittensor','ripple','dogecoin','cardano','aave','uniswap'];
    const validKind=k=>typeof k==='string'&&Object.hasOwn(SOCIAL,k);
    const count=x=>Number.isInteger(x)&&x>=0&&x<=21610;
    if(data?.version!==1||!Array.isArray(data.windows)||data.windows.length>18)return null;
    const h=data.hour,signals=new Map(),windows=[],seen=new Set();
    if(h!==null){
      if(time(h?.end)!==Math.floor(at/3600000)*3600000||typeof h.covered!=='boolean'||!count(h.progress)||h.progress>24
        ||!h.signals||typeof h.signals!=='object'||Array.isArray(h.signals))return null;
      for(const [id,s] of Object.entries(h.signals)){
        if(!h.covered||h.progress!==24||!assets.includes(id)||!validKind(s?.kind)||id==='bitcoin'&&s.kind==='recovery'
          ||!Number.isInteger(s.authors)||s.authors<5||s.authors>20000||!Number.isFinite(s.baseline)
          ||s.baseline<5||s.baseline>20000||!Number.isInteger(2*s.baseline)
          ||(s.kind==='cooling'?s.authors>s.baseline:s.kind!=='concentrated'&&s.authors<2*s.baseline))return null;
        signals.set(id,{kind:s.kind,authors:s.authors,baseline:s.baseline,end:h.end});
      }
    }
    for(const w of data.windows){
      if(!validKind(w?.kind)||![1,24,168].includes(w.hours)||seen.has(w.kind+w.hours)
        ||![w.n,w.missed,w.pending].every(count)||!count(w.n+w.missed+w.pending)||!(w.n+w.missed+w.pending))return null;
      seen.add(w.kind+w.hours);
      const row={kind:w.kind,hours:w.hours,n:w.n,missed:w.missed,pending:w.pending};
      if(w.n>=10&&w.n>=4*w.missed&&Number.isFinite(w.median)&&w.median>=-100){
        row.median=w.median;
        if(Number.isFinite(w.btc)&&w.btc>=-100&&count(w.peers)&&w.peers>=10&&w.peers<=w.n){
          row.btc=w.btc;row.peers=w.peers;
        }
      }
      windows.push(row);
    }
    return {hour:h&&{end:h.end,covered:h.covered,progress:h.progress,signals},windows};
  }
  function normalizeResearch(data,fetched){
    const hash=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
    const at=time(data?.observed),since=time(data?.since);
    if(data?.version!==1||at===null||since===null||since>at||at>fetched||fetched-at>600000
       ||!hash(data.hash)||!Number.isSafeInteger(data.sequence)||data.sequence<2
       ||!Array.isArray(data.windows)||data.windows.length>700||!Array.isArray(data.seals))return null;
    const windows=[],seals=[],macro=[],scopes=new Set(['all','top','middle','bottom']),seen=new Set();
    const m=data.macro,generated=time(m?.generated),received=time(m?.received);
    if(generated!==null&&received!==null&&generated<=received&&received<=at&&at-generated<=1800000){
      for(const key of ['us','eu','yen','energie','debt']){
        const r=m.indices?.[key];
        if(!r||!Number.isFinite(r.value)||r.value<0||r.value>100||typeof r.nominal!=='boolean'
          ||!['calm','moderate','elevated','stress','crisis'].includes(r.tone)
          ||!['published','observed','retrieved'].every(k=>time(r[k])!==null&&time(r[k])<=generated)
          ||time(r.published)>time(r.retrieved))continue;
        macro.push({key,value:r.value,tone:r.tone,observed:r.observed,published:r.published,nominal:r.nominal});
        if(r.nominal)scopes.add(key+'/'+r.tone);
      }
    }
    for(const r of data.windows){
      if(!r||typeof r.kind!=='string'||!scopes.has(r.scope)||![1,24,168,720].includes(r.hours))continue;
      const {kind,hours,scope,n,missed,grade,nextDue}=r,tag=[kind,hours,scope].join(':');
      const directional=Object.hasOwn(ROTATIONS,kind)&&kind!=='neutral';
      if(!directional&&!Object.hasOwn(HISTORY,kind)&&!Object.hasOwn(PATTERNS,kind)&&!/^(high|low)-(1h|24h|7d|30d)$/.test(kind))continue;
      if(seen.has(tag)||![n,missed].every(x=>Number.isInteger(x)&&x>=0)||n+missed>90)continue;
      const deadline=time(nextDue);
      if(nextDue!==null&&(deadline===null||deadline<at-600000||deadline-hours*3600000>at||deadline-hours*3600000<since))continue;
      const row={kind,hours,scope,n,missed,grade,nextDue};
      if(n<10||n<4*missed){
        if(grade!==(n<10?'building':'limited'))continue;
      }else{
        if(!['descriptive','weakened'].includes(grade)||!Number.isInteger(r.wins)||r.wins<0||r.wins>n
           ||!['median','btc','control'].every(k=>Number.isFinite(r[k])&&r[k]>=-100&&r[k]<=100000)
           ||!Number.isFinite(r.worst)||r.worst>0||r.worst< -100||!Number.isFinite(r.edge)||Math.abs(r.edge)>100100)continue;
        if(directional){
          if(!Number.isInteger(r.falseSignals)||!Number.isInteger(r.recentFalse)||r.falseSignals<0||r.falseSignals>n||
             r.recentFalse<0||r.recentFalse>Math.min(10,r.falseSignals))continue;
          row.falseSignals=r.falseSignals;row.recentFalse=r.recentFalse;
        }
        if(grade==='weakened'&&(!directional||n<20||r.falseSignals<12||r.recentFalse<6))continue;
        Object.assign(row,{wins:r.wins,median:r.median,btc:r.btc,control:r.control,edge:r.edge,worst:r.worst});
      }
      seen.add(tag);windows.push(row);
    }
    for(const s of data.seals.slice(0,90)){
      if(!hash(s?.hash)||!Number.isSafeInteger(s.seq)||s.seq<=0||s.seq>=data.sequence||typeof s.day!=='string'
        ||!/^\d{4}-\d{2}-\d{2}$/.test(s.day)||s.day>=data.observed.slice(0,10))continue;
      const events=Object.entries(s.events||{}).filter(([kind,n])=>Number.isSafeInteger(n)&&n>0&&(
        Object.hasOwn(HISTORY,kind)||Object.hasOwn(PATTERNS,kind)||Object.hasOwn(ROTATIONS,kind)||/^(high|low)-(1h|24h|7d|30d)$/.test(kind)));
      if([s.collections,s.gaps].every(n=>Number.isSafeInteger(n)&&n>=0))
        seals.push({day:s.day,hash:s.hash,collections:s.collections,gaps:s.gaps,events});
    }
    const p=data.recovery,start=time(p?.start),recovered=time(p?.recovered);
    const recovery=start!==null&&start>=since&&start<=at&&at-start<=86400000&&Number.isInteger(p.total)&&p.total>=12&&p.total<=1000
      &&Array.isArray(p.first)&&p.first.length<=p.total&&p.first.every(k=>typeof k==='string'&&ID.test(k)&&k!=='bitcoin')
      &&(p.first.length?recovered>start&&recovered<=at:p.recovered===null)
      ?{first:p.first,start:p.start,total:p.total,recovered:p.recovered}:null;
    const radar=typeof OrbitRadar==='undefined'?null:OrbitRadar.normalize(data.radar,at,data.sequence,seals,since);
    const observatory=typeof OrbitObservatory==='undefined'?null:OrbitObservatory.normalize(data.observatory,radar,since,at);
    return {observed:data.observed,since:data.since,sequence:data.sequence,hash:data.hash,windows,seals,macro,recovery,radar,observatory,social:normalizeSocial(data.social,at)};
  }
  function normalizeIndicators(data,source){
    if(data?.version!==1||!source?.ok||data.asOf!==source.fetched_at)return null;
    const since=time(data.since),observed=time(data.observed),sample=time(data.sample),at=time(data.asOf);
    if([since,observed,at].includes(null)||since>observed||at-observed < -60000||at-observed>600000)return null;
    if(data.sample!==null&&(sample===null||sample<since||sample>observed||observed-sample>87000000))return null;
    const metrics=new Map(),index=new Map(),pairs=[],journal=[];
    const read=(value,lo,hi)=>typeof value==='number'?num(value,lo,hi):null;
    const count=(value,max=90)=>Number.isInteger(value)&&value>=0&&value<=max;
    if(!data.metrics||typeof data.metrics!=='object'||Array.isArray(data.metrics)||Object.keys(data.metrics).length>1000)return null;
    for(const [id,m] of Object.entries(data.metrics)){
      if(sample===null||!ID.test(id)||!count(m?.days)||!count(m.activityDays))continue;
      const row={days:m.days,activityDays:m.activityDays,rank90:m.activityDays===90?read(m.rank90,0,100):null,
        expansion:m.days>=31&&typeof m.expansion==='boolean'?m.expansion:null};
      for(const n of [7,30])if(m.days>=n)row['vol'+n]=read(m['vol'+n],0,100000);
      for(const n of [30,90]){
        if(m.days<n)continue;
        row['corr'+n]=read(m['corr'+n],-1,1);
        row['beta'+n]=read(m['beta'+n]);
        row['drawdown'+n]=read(m['drawdown'+n],-100,0);
        if(count(m['downDays'+n],n)){
          row['downDays'+n]=m['downDays'+n];
          if(m['downDays'+n]>=5)row['resist'+n]=read(m['resist'+n],0,100);
        }
      }
      metrics.set(id,row);
    }
    const ids=data.pairIds;
    if(Array.isArray(ids)&&ids.length<=250&&new Set(ids).size===ids.length&&ids.every(id=>metrics.get(id)?.days>=30)
       &&Array.isArray(data.pairs)&&data.pairs.length===ids.length*(ids.length-1)/2){
      ids.forEach((id,i)=>index.set(id,i));
      for(const v of data.pairs)pairs.push(read(v,-1,1));
    }
    const seen=new Set();
    if(Array.isArray(data.journal))for(const r of data.journal.slice(0,38)){
      if(typeof r?.kind!=='string'||![1,7].includes(r.horizon)||seen.has(r.kind+r.horizon))continue;
      if(!Object.hasOwn(HISTORY,r.kind)&&!Object.hasOwn(PATTERNS,r.kind)&&!(Object.hasOwn(ROTATIONS,r.kind)&&r.kind!=='neutral')
        &&!/^(high|low)-(1h|24h|7d|30d)$/.test(r.kind))continue;
      if(!['n','pending','missed','wins','losses'].every(k=>count(r[k],Number.MAX_SAFE_INTEGER))||Math.max(r.wins,r.losses)>r.n)continue;
      const {kind,horizon,n,pending,missed,wins,losses}=r;
      const median=read(r.median,-100,100000),market=read(r.market,-100,100000),worst=read(r.worst,-100,100000);
      if(n&&([median,market,worst].includes(null)||worst>median))continue;
      seen.add(kind+horizon);
      const deadline=time(r.nextDue),period=horizon*86400000;
      const nextDue=pending&&deadline>observed&&deadline-observed<=period&&deadline-since>=period?r.nextDue:null;
      const examples=[];
      if(nextDue&&Array.isArray(r.examples))for(const item of r.examples.slice(0,Math.min(pending,3))){
        const start=time(item?.since),id=item?.id;
        if(typeof id!=='string'||!ID.test(id)||id==='bitcoin'||examples.some(e=>e.id===id)
          ||start===null||start<since||start>observed||deadline-start>period)continue;
        const change=observed-start>120000?read(item.change,-100,100000):null;
        examples.push({id,since:item.since,change});
      }
      journal.push({kind,horizon,n,pending,missed,wins,losses,nextDue,examples,
        median:n?median:null,market:n?market:null,worst:n?worst:null});
    }
    return {metrics,index,pairs,journal,research:normalizeResearch(data.research,at),sample:data.sample,observed:data.observed,since:data.since};
  }
  function pairCorrelation(data,a,b){
    const left=data?.index.get(a),right=data?.index.get(b);
    if(left==null||right==null||left===right)return null;
    const i=Math.max(left,right);
    return data.pairs[i*(i-1)/2+Math.min(left,right)]??null;
  }
  function sourceState(snapshot,key,now=Date.now()) {
    const s=snapshot?.status?.[key];
    const stamp=s?.last_success_at || (s?.ok===false?null:s?.fetched_at) || (key==='coingecko_markets'&&!s?snapshot?.snapshot:null);
    const ms=time(stamp), age=ms===null?null:now-ms;
    // Explicit supported profile only. Arbitrary provider TTLs grant no extension.
    const demo=s?.policy==='demo-250-v1';
    const ttl={coingecko_markets:demo?420:180,coingecko_global:demo?3720:600,alternative_me:90000,coingecko_votes:90000,fred:7200}[key];
    let kind='current';
    if (s?.enabled===false) kind='disabled';
    else if (s?.ok===false) kind='unavailable';
    else if (age===null) kind='unknown';
    else if (age < -60000 || age > ttl*1000) kind='stale';
    if(kind==='current'&&key==='alternative_me'){
      const ms=time(snapshot.fear?.observed_at);
      if(ms===null||ms>now+60000||Math.floor(ms/86400000)!==Math.floor(now/86400000))kind='stale';
    }
    if(kind==='current'&&key==='coingecko_votes'&&!Object.keys(VOTE_ASSETS).some(id=>currentVote(snapshot,id,now)))kind='stale';
    return {kind,age,stamp,usable:kind==='current',reused:!!s?.reused};
  }
  function stats(values) {
    const n=values.length;
    const mean=n?values.reduce((a,b)=>a+b,0)/n:null;
    const sd=n?Math.sqrt(values.reduce((a,b)=>a+(b-mean)**2,0)/n):null;
    return {n,mean,sd};
  }
  function observation(c,now,maximum=180000) {
    if(c.observationInvalid) return 'invalid';
    if(!c.last_updated) return 'unknown';
    const stamp=time(c.last_updated);
    if(stamp===null) return 'invalid';
    return now-stamp>=-60000&&now-stamp<=maximum?'current':'stale';
  }
  function quoteState(snapshot,c,now=Date.now()) {
    const demo=snapshot?.status?.coingecko_markets?.policy==='demo-250-v1';
    const source=sourceState(snapshot,assetSource(c),now),observed=observation(c,now,demo?600000:180000);
    const stamp=time(c.last_updated),age=stamp===null?null:now-stamp;
    return {source,observed,kind:observed,age,usable:source.usable&&(observed==='current'||!demo&&observed==='unknown')};
  }
  function dailyRange(snapshot,c,now=Date.now()){
    const {low_24h:low,high_24h:high,current_price:price}=c;
    if(!quoteState(snapshot,c,now).usable||![low,high,price].every(Number.isFinite)
        ||low<=0||price<low||price>high)return null;
    const range=100*((high-low)/low);
    return Number.isFinite(range)?{range,fromHigh:100*((price-high)/high)}:null;
  }
  function relativeBitcoin(c,btc,key,current,now,maximum=180000,requireDate=false) {
    const result={value:null,reason:null,dated:false};
    if(!current) result.reason='Market data is not current';
    else if(!btc) result.reason='Bitcoin is absent from the snapshot';
    else if([c,btc].some(coin=>!(requireDate?['current']:['current','unknown']).includes(observation(coin,now,maximum)))) result.reason='Asset or Bitcoin observation is invalid or stale';
    else if(!Number.isFinite(c[key])||!Number.isFinite(btc[key])||btc[key]<=-100) result.reason='Comparable returns unavailable';
    else {
      result.dated=[c,btc].every(coin=>observation(coin,now,maximum)==='current');
      if(result.dated&&Math.abs(time(c.last_updated)-time(btc.last_updated))>60000) result.reason='Observation times differ by more than one minute';
      else {
        // Relative wealth ratio, not the percentage-point difference of returns.
        const value=100*((100+c[key])/(100+btc[key])-1);
        if(Number.isFinite(value)) result.value=value;
        else result.reason='Comparable returns unavailable';
      }
    }
    return result;
  }
  function rotation(c,btc,current,now,maximum){
    if(c.id==='bitcoin')return null;
    const day=relativeBitcoin(c,btc,TF['24h'],current,now,maximum,true).value;
    const week=relativeBitcoin(c,btc,TF['7d'],current,now,maximum,true).value;
    if(day==null||week==null||day<=-100||week<=-100)return null;
    const first=100*((100+week)/(100+day)-1);
    const phase=Math.min(Math.abs(first),Math.abs(day))<=.5+1e-10?'neutral':
      day>0?(first>0?'leading':'recovering'):(first>0?'fading':'lagging');
    return {first,day,week,phase};
  }
  function activityPattern(move,priceZ,activityZ){
    if(![move,priceZ,activityZ].every(Number.isFinite))return null;
    if(move>.5&&priceZ>=1.5){
      if(activityZ>=1)return 'heavyRise';
      if(activityZ<=-.5)return 'thinRise';
    }
    if(move<-.5&&priceZ<=-1.5&&activityZ>=1)return 'heavyFall';
    if(Math.abs(move)<=.5&&activityZ>2)return 'busyFlat';
    return null;
  }
  function breadth(coins,analysis,base){
    const peers=coins.filter(c=>c.id!=='bitcoin'&&(analysis.reference!=='screened'||!referenceGroup(c.id)));
    let up=0,n=0;
    for(const c of peers){
      const r=analysis.byId.get(c.id);
      if(!analysis.current||!r?.relativeBTC.dated||!Number.isFinite(r.relativeBTC.value))continue;
      n++;
      if((base==='BTC'?r.relativeBTC.value:c[TF[analysis.tf]])>0)up++;
    }
    return {n,up,total:peers.length};
  }
  function analyze(snapshot,tf='24h',now=Date.now(),reference='all') {
    reference=reference==='screened'?'screened':'all';
    if(!Object.hasOwn(TF,tf)) tf='24h';
    const coins=snapshot?.coins || [],key=TF[tf]||TF['24h'];
    const current=sourceState(snapshot,'coingecko_markets',now).usable;
    const demo=snapshot?.status?.coingecko_markets?.policy==='demo-250-v1',maximum=demo?600000:180000;
    const observed=c=>(demo?['current']:['current','unknown']).includes(observation(c,now,maximum));
    const crypto=coins.filter(c=>!isXstock(c));
    const eligible=crypto.filter(c=>reference==='all'||!referenceGroup(c.id));
    const peers=eligible.filter(c=>observed(c)&&Number.isFinite(c[key]));
    const price=stats(peers.map(c=>c[key]));
    const sorted=peers.map(c=>c[key]).sort((a,b)=>a-b),middle=Math.floor(sorted.length/2);
    const market={available:current&&peers.length>=MIN_PEERS,n:peers.length,total:eligible.length,excluded:crypto.length-eligible.length,
      dated:peers.filter(c=>observation(c,now,maximum)==='current').length,median:null,up:null,down:null,flat:null};
    if(market.available) {
      market.median=sorted.length%2?sorted[middle]:(sorted[middle-1]+sorted[middle])/2;
      market.up=sorted.filter(v=>v>0).length;market.down=sorted.filter(v=>v<0).length;market.flat=sorted.length-market.up-market.down;
    }
    const btc=coins.find(c=>c.id==='bitcoin');
    const turnover=c=>{const value=c.market_cap>0&&Number.isFinite(c.total_volume)?Math.log10(1+c.total_volume/c.market_cap*1000):NaN;return Number.isFinite(value)?value:null;};
    const activityPeers=peers.filter(c=>turnover(c)!==null);
    const activity=stats(activityPeers.map(turnover));
    const byId=new Map();
    for(const c of coins) {
      const result={events:[],priceZ:null,activityZ:null,divergence:null,score:0,available:false,reason:null,
        observation:observation(c,now,maximum),relativeBTC:isXstock(c)?{value:null,reason:'xStocks are outside the crypto reference',dated:false}:relativeBitcoin(c,btc,key,current,now,maximum,demo),medianGap:null};
      byId.set(c.id,result);
      if(isXstock(c)) {result.reason='xStocks are outside the crypto reference';continue;}
      result.rotation=rotation(c,btc,current,now,maximum);
      if(reference==='screened'&&referenceGroup(c.id)) {result.reason='Excluded from this statistical reference';continue;}
      if(!current) {result.reason='Market data is not current';continue;}
      if(!observed(c)) {result.reason=result.observation==='invalid'?'Asset observation time is invalid':'Asset price is stale';continue;}
      if(!Number.isFinite(c[key])) {result.reason='Return unavailable for this period';continue;}
      if(price.n<MIN_PEERS) {result.reason='Insufficient reference coverage';continue;}
      result.available=true;
      result.medianGap=c[key]-market.median;
      result.priceZ=price.sd>0?(c[key]-price.mean)/price.sd:0;
      if(Math.abs(result.priceZ)>2) result.events.push({kind:'price',label:result.priceZ>0?'Above the mean':'Below the mean',score:Math.abs(result.priceZ)});
      // Turnover is a 24h observation. Never compare it with a 1h/7d/30d return.
      const a=turnover(c);
      if(tf==='24h'&&a!==null&&activity.n>=MIN_PEERS&&activity.sd>0&&price.sd>0) {
        result.activityZ=(a-activity.mean)/activity.sd;
        if(result.activityZ>2) result.events.push({kind:'activity',label:'Unusual turnover',score:result.activityZ});
        const pattern=activityPattern(c[key],result.priceZ,result.activityZ);
        if(pattern) {
          result.divergence=result.priceZ-result.activityZ;
          result.events.push({kind:'divergence',pattern,label:PATTERNS[pattern],score:Math.max(Math.abs(result.priceZ),Math.abs(result.activityZ))});
        }
      }
      result.score=Math.max(0,...result.events.map(e=>e.score));
    }
    // The rank always uses the aligned 24h return, independently of display settings.
    for(const phase of Object.keys(ROTATIONS)){
      const members=eligible.map(c=>byId.get(c.id).rotation).filter(r=>r?.phase===phase).sort((a,b)=>b.day-a.day);
      members.forEach((r,i)=>{
        r.rank=i&&members[i-1].day===r.day?members[i-1].rank:i+1;
        r.total=members.length;
      });
    }
    return {byId,price,activity,market,tf,reference,referenceCount:eligible.length,current,minPeers:MIN_PEERS};
  }
  function settings(value) {
    const s={...DEFAULTS};
    if(!value||typeof value!=='object') return s;
    if(Object.hasOwn(TF,value.tf)) s.tf=value.tf;
    if(value.base==='BTC')s.base='BTC';
    if(['perf','market_cap','total_volume'].includes(value.metric)) s.metric=value.metric;
    if(typeof value.filter==='string'&&(['all','divergence','anomaly','gainers','losers'].includes(value.filter)||Object.hasOwn(ROTATIONS,value.filter)||Object.hasOwn(PATTERNS,value.filter)))s.filter=value.filter;
    if(typeof value.bubbleMotion==='boolean')s.bubbleMotion=value.bubbleMotion;
    if(typeof value.signalsOpen==='boolean') s.signalsOpen=value.signalsOpen;
    if(['map','bubbles','list'].includes(value.layout)) s.layout=value.layout;
    if(['rank','name','performance','market_cap','total_volume','signals'].includes(value.sort)) s.sort=value.sort;
    if(['all','screened'].includes(value.reference)) s.reference=value.reference;
    if(s.tf!=='24h'&&(s.filter==='divergence'||Object.hasOwn(PATTERNS,s.filter))) s.filter='all';
    return s;
  }
  function sortedCoins(coins,sort,analysis,tf,usable,language='en',base='USD') {
    const value=c=>{
      if(!usable(c))return null;
      const row=analysis?.byId.get(c.id);
      if(sort==='performance')return base==='BTC'?(row?.relativeBTC.dated?row.relativeBTC.value:null):c[TF[tf]];
      if(sort==='signals')return row?.available?row.score:null;
      return c[sort];
    };
    return [...coins].sort((a,b)=>{
      if(sort==='name')return a.name.localeCompare(b.name,language)||a.id.localeCompare(b.id);
      if(sort==='rank')return (a.market_cap_rank??Infinity)-(b.market_cap_rank??Infinity)||a.id.localeCompare(b.id);
      const av=value(a),bv=value(b),af=Number.isFinite(av),bf=Number.isFinite(bv);
      return af!==bf?(af?-1:1):af&&av!==bv?bv-av:a.id.localeCompare(b.id);
    });
  }
  function importWatchlist(raw) {
    if(typeof raw!=='string'||raw.length>16384) throw new Error('File exceeds 16 KB');
    let d; try {d=JSON.parse(raw);}catch {throw new Error('Invalid JSON file');}
    if(!d||d.version!==1||!Array.isArray(d.coins)||d.coins.length>MAX_FAV) throw new Error('Expected an Orbit2 watchlist with up to 50 assets');
    if(d.coins.some(id=>typeof id!=='string'||!ID.test(id))) throw new Error('Invalid asset identifier');
    const coins=[...new Set(d.coins)].filter(id=>!isXstock({id}));
    return {coins,settings:settings(d.settings)};
  }
  function mergeWatchlist(current,incoming,replace=false) {
    const result=[...new Set(replace?incoming:[...current,...incoming])].filter(id=>!isXstock({id}));
    if(result.length>MAX_FAV) throw new Error('This selection exceeds 50 assets');
    return result;
  }
  function squarify(items,rect) {
    items=items.filter(i=>Number.isFinite(i.value)&&i.value>0);
    const scale=Math.max(0,...items.map(i=>i.value));
    items=items.map(i=>({...i,value:Math.max(i.value/scale,1e-9)}));
    const total=items.reduce((s,i)=>s+i.value,0),out=[];
    if(total<=0||rect.w<=0||rect.h<=0) return out;
    let rem=items.map(i=>({...i,area:i.value*rect.w*rect.h/total}));
    let {x,y,w,h}=rect;
    const worst=(row,side)=>{const s=row.reduce((a,r)=>a+r.area,0);return Math.max(side*side*Math.max(...row.map(r=>r.area))/(s*s),s*s/(side*side*Math.min(...row.map(r=>r.area))));};
    while(rem.length) {
      const side=Math.min(w,h),row=[];
      while(rem.length) {const test=row.concat(rem[0]);if(!row.length||worst(test,side)<=worst(row,side))row.push(rem.shift());else break;}
      const s=row.reduce((a,r)=>a+r.area,0);
      if(w<=h) {const rh=s/w;let ox=x;for(const it of row){const iw=it.area/rh;out.push({...it,x:ox,y,w:iw,h:rh});ox+=iw;}y+=rh;h=Math.max(0,h-rh);}
      else {const rw=s/h;let oy=y;for(const it of row){const ih=it.area/rw;out.push({...it,x,y:oy,w:rw,h:ih});oy+=ih;}x+=rw;w=Math.max(0,w-rw);}
    }
    return out;
  }
  function tileContent(w,h,hasLogo=true) {
    const pad=Math.min(20,Math.max(4,Math.min(w,h)*.055));
    const iw=Math.max(0,w-pad*2),ih=Math.max(0,h-pad*2);
    const font=Math.max(0,Math.min(iw/6.5,ih*.2));
    const gap=Math.min(iw,ih)*.045;
    const logo=hasLogo?Math.max(0,Math.min(iw*.53,ih-font-gap,ih*.58)):0;
    return {pad,font:hasLogo?font:Math.min(iw/6.5,ih*.45),logo,gap};
  }
  return {TF,ID,DEX,normalizeSpreads,spreadStats,SOCIAL,normalizeSocial,VOTE_ASSETS,currentVote,MAX_FAV,MIN_PEERS,DEFAULTS,ROTATIONS,PATTERNS,HISTORY,breadth,activityPattern,pairCorrelation,dailyRange,REFERENCE_REVIEW,REFERENCE_SOURCES,referenceGroup,sortedCoins,text,num,time,isXstock,assetSource,quoteState,normalizeSnapshot,sourceState,stats,analyze,settings,importWatchlist,mergeWatchlist,squarify,tileContent};
});
