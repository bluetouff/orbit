'use strict';
// A single scale across both sides of the Bitcoin benchmark.
const OrbitBubbles=(()=>{
  function compare(usd,relative){
    const btc=Number.isFinite(usd)&&relative?.dated&&Number.isFinite(relative.value)?relative.value:null;
    const side=btc===null?'unknown':btc>0?'ahead':btc<0?'behind':'level';
    const opposite=btc!==null&&((usd>0&&btc<0)||(usd<0&&btc>0));
    return {side,btc,opposite};
  }
  function weights(values,metric){
    const max=Math.max(0,...values.filter(Number.isFinite));
    // Keep small assets visible. Capitalization and volume span orders of magnitude.
    return values.map(v=>{
      const ratio=max>0&&Number.isFinite(v)&&v>0?v/max:0;
      return .10+.90*(metric==='perf'?ratio:Math.sqrt(ratio));
    });
  }

  // The radius scale is limited by both the available area and the widest
  // circle. A group of one needs its full diameter even if its weight is low.
  function capacity(height,weights){
    const area=.69*height/(Math.PI*weights.reduce((sum,v)=>sum+v,0));
    const diameter=2*Math.sqrt(Math.max(...weights));
    return width=>Math.min(Math.sqrt(width*area),width/diameter);
  }

  function laneShare(width,height,left,right){
    const a=capacity(height,left),b=capacity(height,right);
    // Balance the two increasing limits to subpixel precision. The height
    // limit is independent of the divider and is applied when packing.
    let low=0,high=width;
    while(high-low>.25){
      const mid=(low+high)/2;
      if(a(mid)<b(width-mid))low=mid;
      else high=mid;
    }
    return (low+high)/(2*width);
  }

  function pack(fields){
    if(!fields.length||fields.some(f=>!(f.w>0&&f.h>0)||!f.weights.length))return [];
    let scale=Infinity;
    for(const {w,h,weights} of fields){
      scale=Math.min(scale,capacity(h,weights)(w),h/(2*Math.sqrt(Math.max(...weights))));
    }
    const result=[];
    let fit=1;
    for(const field of fields){
      let layout=arrange(field,scale);
      // A few large circles can jam against a wall. Try alternative starting
      // positions only on a fresh layout, never during a live refresh.
      if(field.weights.length<=24&&!field.seeds?.some(Boolean)){
        for(const order of ['reverse','offset']){
          if(layout.fit>=.94)break;
          const other=arrange(field,scale,order);
          if(other.fit>layout.fit)layout=other;
        }
      }
      fit=Math.min(fit,layout.fit);
      result.push(layout.nodes);
    }
    // Preserve the same area ratios across both sides of BTC.
    for(const nodes of result)for(const p of nodes)p.r*=fit;
    return result;
  }

  function arrange({w,h,weights,seeds},scale,order){
    const nodes=weights.map((v,i)=>{
      let index=i;
      if(order==='reverse')index=weights.length-1-i;
      if(order==='offset')index+=Math.floor(weights.length/2);
      return {x:w*(seeds?.[i]?.x??((.5+index*.754877666)%1)),
        y:h*(seeds?.[i]?.y??((.5+index*.569840291)%1)),r:Math.sqrt(v)*scale};
    });
    for(let pass=0;pass<72;pass++){
      let error=0;
      for(let i=0;i<nodes.length;i++){
        const a=nodes[i];
        for(let j=0;j<i;j++){
          const b=nodes[j],gap=a.r+b.r;
          let dx=a.x-b.x,dy=a.y-b.y;
          if(dx*dx+dy*dy>=gap*gap)continue;
          if(!dx&&!dy)dx=.0001;
          const distance=Math.sqrt(dx*dx+dy*dy),shift=(gap-distance)/distance;
          const share=b.r/gap;
          a.x+=dx*shift*share;a.y+=dy*shift*share;
          b.x-=dx*shift*(1-share);b.y-=dy*shift*(1-share);
          error=Math.max(error,gap-distance);
        }
      }
      for(const a of nodes){
        const x=Math.max(a.r,Math.min(w-a.r,a.x)),y=Math.max(a.r,Math.min(h-a.r,a.y));
        error=Math.max(error,Math.abs(a.x-x),Math.abs(a.y-y));a.x=x;a.y=y;
      }
      if(error<.05)break;
    }
    let fit=1;
    for(let i=0;i<nodes.length;i++){
      const a=nodes[i];
      for(let j=0;j<i;j++){
        const b=nodes[j];
        fit=Math.min(fit,Math.hypot(a.x-b.x,a.y-b.y)/(a.r+b.r));
      }
    }
    return {nodes,fit};
  }

  // Radii and lanes encode the data. Velocity is only visual, in CSS pixels per second.
  function advance(nodes,w,h,seconds){
    const dt=Math.min(.05,seconds);
    for(const n of nodes){
      if(n.fixed)continue;
      const speed=Math.hypot(n.vx,n.vy);
      const k=speed?Math.min(24/speed,1+(n.cruise/speed-1)*dt*.6):1;
      n.vx*=k;n.vy*=k;
      n.x+=n.vx*dt;n.y+=n.vy*dt;
    }
    // Exchange normal velocity on contact. Hovered or focused targets stay put.
    for(let pass=0;pass<5;pass++){
      let error=0;
      for(let i=0;i<nodes.length;i++){
        const a=nodes[i];
        for(let j=0;j<i;j++){
          const b=nodes[j],gap=a.r+b.r,dx=b.x-a.x,dy=b.y-a.y;
          const d2=dx*dx+dy*dy;
          if(d2>=gap*gap||a.fixed&&b.fixed)continue;
          const d=Math.sqrt(d2),nx=d?dx/d:1,ny=d?dy/d:0;
          const overlap=gap-d;
          const u=a.fixed?0:b.fixed?1:b.r/gap,v=1-u;
          a.x-=nx*overlap*u;a.y-=ny*overlap*u;
          b.x+=nx*overlap*v;b.y+=ny*overlap*v;
          const approach=(a.fixed?0:a.vx*nx+a.vy*ny)-(b.fixed?0:b.vx*nx+b.vy*ny);
          if(approach>0){
            const impulse=1.94*approach;
            a.vx-=nx*impulse*u;a.vy-=ny*impulse*u;
            b.vx+=nx*impulse*v;b.vy+=ny*impulse*v;
          }
          error=Math.max(error,overlap);
        }
      }
      for(const n of nodes){
        if(n.fixed)continue;
        if(n.x<n.r){n.x=n.r;n.vx=Math.abs(n.vx);}
        if(n.y<n.r){n.y=n.r;n.vy=Math.abs(n.vy);}
        if(n.x>w-n.r){n.x=w-n.r;n.vx=-Math.abs(n.vx);}
        if(n.y>h-n.r){n.y=h-n.r;n.vy=-Math.abs(n.vy);}
      }
      if(pass&&error<.04)break;
    }
  }

  const titles={ahead:'Ahead of BTC',behind:'Behind BTC',level:'Level with BTC',unknown:'No BTC comparison'};
  const signals={confirmed:'Confirmed rebound',failed:'Past false start',weakening:'Weakening',pattern:'Price × activity',anomaly:'Anomaly'};
  const turns={recovering:'↗',fading:'↘'};
  const HOUR=3600000;
  const core=typeof module==='object'&&module.exports?require('./core.js'):OrbitCore;
  let liveItems=new Map(),mapItems=null;
  function detail(id){
    const x=liveItems.get(id);
    if(!x?.cue)return null;
    const label=t(classes[x.aligned?'aligned':x.split?'split':'single']);
    const reasons=[x.turn&&t(core.ROTATIONS[x.turn.phase]),x.reversal&&t(signals[x.reversal]),
      ...x.events.map(e=>t(e.label)),x.social&&t(core.SOCIAL[x.social.kind])].filter(Boolean);
    if(x.fresh)reasons.push(t('Compared with {date}',{date:date(x.compared)}));
    return {label,reasons};
  }
  const classes={fresh:'New',aligned:'Convergence',split:'Divergence',fragile:'Fragile',single:'Isolated'};
  const cues={recovering:'Recovery',fading:'Losing ground',confirmed:'Confirmed',failed:'Past false start',
    weakening:'Weakening',pattern:'Price × activity',anomaly:'Anomaly',volume:'Turnover',social:'Bluesky',
    heavyRise:'Active rally',thinRise:'Thin rally',heavyFall:'Active fall',busyFlat:'Flat price'};
  const socialIDs=new Set(['bitcoin','ethereum','solana','chainlink','bittensor','ripple','dogecoin','cardano','aave','uniswap']);
  const socialKinds=['concentrated','cooling','awakening','recovery','overheat','divergence'];
  function classify(item){
    const phase=item.turn?.phase,hit=item.reversal,attention=item.social?.kind;
    const pattern=item.events.find(e=>e.pattern)?.pattern;
    const activity=item.events.some(e=>e.kind==='activity');
    // Count each family once. Neither an earlier failed crossing nor social
    // attention by itself supplies a direction for today's move.
    const positive=[phase==='recovering',hit==='confirmed',pattern==='heavyRise'].filter(Boolean).length;
    const negative=[phase==='fading',hit==='weakening',pattern==='heavyFall'].filter(Boolean).length;
    const thin=pattern==='thinRise'||attention==='cooling';
    const split=!!(positive&&negative||positive&&thin||pattern==='thinRise'||attention==='divergence');
    const aligned=!split&&(positive>1||negative>1);
    const fragile=!!(negative||thin||attention==='concentrated'||hit==='failed');
    const cue=(hit!=='failed'&&hit)||phase||pattern||(activity?'volume':item.ring)||attention&&'social'||hit;
    const price=item.events.find(e=>e.kind==='price');
    const signals=[phase,hit,pattern,activity&&'volume',attention,price?.label].filter(Boolean);
    return {cue,signals,aligned,split,fragile,single:!!cue&&!split&&!aligned};
  }
  function mark(items,prior,compared){
    const previous=new Map(prior?.map(x=>[x.coin.id,classify(x)])||[]);
    for(const x of items){
      Object.assign(x,classify(x));
      const old=previous.get(x.coin.id);
      x.fresh=!!old&&x.signals.some(k=>!old.signals.includes(k));
      x.compared=x.fresh?compared:null;
    }
    return items;
  }
  function archive(frame){
    const rows=frame?.bubbles,benchmark=frame?.market?.btc,at=core.time(frame?.at);
    if(!Array.isArray(rows)||!rows.length||rows.length>100||!Number.isFinite(benchmark)||benchmark<=-100||
       !Number.isFinite(at)||!frame.active||typeof frame.active!=='object')return null;
    const btc=rows.find(r=>Array.isArray(r)&&r[0]==='bitcoin');
    if(!btc||btc[2]!==benchmark)return null;
    const reference=core.time(btc[3]),seen=new Set(),entries=[];
    const idPattern=/^[a-z0-9][a-z0-9._-]{0,79}$/i;
    for(const row of rows){
      if(!Array.isArray(row)||row.length!==6)return null;
      const [id,symbol,usd,stamp,reversal,social]=row,when=core.time(stamp);
      if(typeof id!=='string'||!idPattern.test(id)||seen.has(id)||!Number.isFinite(usd)||usd< -100
         ||symbol!==null&&(typeof symbol!=='string'||symbol.length>20||!idPattern.test(symbol))
         ||typeof stamp!=='string'||!/(Z|\+00:00)$/.test(stamp)||!Number.isFinite(when)||when>at||at-when>600000
         ||Math.abs(when-reference)>60000||![null,'confirmed','failed','weakening'].includes(reversal)
         ||social!==null&&(!socialIDs.has(id)||!socialKinds.includes(social)))return null;
      seen.add(id);
      if(id==='bitcoin'){if(reversal||social==='recovery')return null;continue;}
      const active=key=>Array.isArray(frame.active[key])&&frame.active[key].includes(id);
      const phase=['recovering','fading'].find(active);
      const pattern=['heavyRise','heavyFall','thinRise','busyFlat'].find(active);
      const events=[];
      if(active('high-24h')||active('low-24h'))events.push({kind:'price',label:active('high-24h')?'Above the mean':'Below the mean'});
      if(active('volume'))events.push({kind:'activity',label:'Unusual turnover'});
      if(pattern)events.push({kind:'divergence',pattern,label:cues[pattern]});
      const relative=100*((100+usd)/(100+benchmark)-1);
      if(!Number.isFinite(relative))return null;
      entries.push({coin:{id,name:id,symbol:symbol||id,has_logo:false},archived:stamp,
        usd,value:usd,metric:Math.abs(usd),...compare(usd,{dated:true,value:relative}),events,
        ring:pattern?'pattern':events.length?'anomaly':null,turn:phase?{phase}:null,
        reversal,social:social?{kind:social}:null});
    }
    return entries.length?{entries,benchmark,frame}:null;
  }
  function timeline(research){
    const latest=Math.floor(Date.parse(research?.observed)/HOUR);
    const slots=Array.from({length:24},(_,i)=>({start:(latest-24+i)*HOUR,record:null}));
    if(Number.isFinite(latest))for(const frame of research?.radar?.hours||[]){
      const index=Math.floor(Date.parse(frame.at)/HOUR)-latest+24;
      if(slots[index])slots[index].record=archive(frame);
    }
    return slots;
  }
  let mode='market',slots=[],index=0,playing=0,previousStamp=null;
  function stopReplay(){
    clearInterval(playing);playing=0;
    $('replayRun').textContent=t('Play');
  }
  function seek(n){
    index=Math.max(0,Math.min(23,n));
    render(filteredCoins());
  }
  function switchMode(next){
    stopReplay();
    if(next==='replay'){
      slots=timeline(historical()?.research);
      index=slots.findIndex(s=>s.record);
      if(index<0)return;
    }
    isolated='';mode=next;
    render(filteredCoins());
  }
  function installReplay(){
    document.querySelectorAll('[data-bmode]').forEach(b=>b.addEventListener('click',()=>switchMode(b.dataset.bmode)));
    $('replayExit').addEventListener('click',()=>switchMode('market'));
    $('replaySeek').addEventListener('input',e=>{stopReplay();seek(Number(e.target.value));});
    $('replayRun').addEventListener('click',()=>{
      if(playing){stopReplay();return;}
      if(index===23)seek(0);
      $('replayRun').textContent=t('Pause');
      playing=setInterval(()=>{
        seek(index+1);
        if(index===23)stopReplay();
      },1800);
    });
    document.addEventListener('visibilitychange',()=>{if(document.hidden)stopReplay();});
    document.addEventListener('toggle',e=>{if(e.target.matches?.('dialog[open]'))stopReplay();},true);
  }
  function replayControls(research,map){
    const replay=mode==='replay';
    $('replayRun').textContent=t(playing?'Pause':'Play');
    $('bubbleView').dataset.mode=mode;
    $('bubbleReplay').hidden=!replay;
    document.querySelectorAll('[data-bmode]').forEach(b=>{
      b.setAttribute('aria-pressed',String(b.dataset.bmode===mode));
      if(b.dataset.bmode==='replay'){
        b.hidden=map;
        if(map)return;
        b.disabled=!replay&&!research?.radar?.hours.some(h=>archive(h));
        b.title=t(b.disabled?'Hourly replay unavailable':'Replay the last 24 closed hours');
      }
    });
    if(!replay)return;
    const slot=slots[index],frame=slot.record?.frame;
    const stamp=frame?date(frame.at):date(new Date(slot.start).toISOString())+' · '+t('No observation');
    $('replayDate').textContent=stamp;
    $('replaySeek').value=index;
    $('replaySeek').setAttribute('aria-valuetext',stamp);
    const leader=frame?.sectors.find(s=>s.rank===1);
    const parts=[t('Archive · top 100 · 24H USD'),stamp];
    if(leader)parts.push(t('Leading basket')+' · '+t(OrbitRadar.names[leader.key])+' '+percent(leader.now)+' BTC');
    if(frame)parts.push(t('{n}/24 hours available',{n:slots.filter(s=>s.record).length}));
    $('bubbleReadout').textContent=parts.join('   ·   ');
  }
  function rotationText(r){
    return t('Against BTC · first six days {first} → last 24h {day}',{first:percent(r.first),day:percent(r.day)});
  }
  function rotationBar(choices,selected){
    const bar=$('bubbleRotations');
    bar.hidden=!choices.recovering.length&&!choices.fading.length;
    bar.replaceChildren();
    if(bar.hidden)return;
    bar.setAttribute('aria-label',t('BTC rotations')+' · '+t('6 days → 24h'));
    for(const [key,arrow] of Object.entries(turns)){
      const matches=choices[key];
      if(!matches.length)continue;
      const best=matches.reduce((a,b)=>Math.abs(a.turn.day)>=Math.abs(b.turn.day)?a:b);
      best.featured=true;
      const buttonLabel=t(C.ROTATIONS[key]),symbol=best.coin.symbol.toUpperCase();
      const control=button('','bubble-rotation',toggle);
      control.dataset.isolate=key;
      control.append(el('span','bubble-arrow',arrow,false),el('b','',buttonLabel,false),el('span','bubble-total',String(matches.length),false),
        el('strong','',symbol,false),el('span','bubble-pair',percent(best.turn.first)+' → '+percent(best.turn.day),false));
      const detail=t('Largest 24h move in this group against BTC')+' · '+symbol+' · '+rotationText(best.turn);
      action(control,key,buttonLabel+' · '+matches.length+' · '+detail);
      control.title=detail+' · '+control.title;
      if(isolated===key)control.firstChild.textContent='×';
      bar.append(control);
      if(selected===key)control.focus({preventScroll:true});
    }
  }
  function reversals(research,tf){
    const flags=new Map();
    if(tf!=='24h')return flags;
    for(const hit of research?.radar?.wave?.hits||[]){
      if(hit.status==='failed')flags.set(hit.id,'failed');
      else if(hit.status==='live'&&research.observatory?.quality?.[hit.id]?.phase==='confirmed')flags.set(hit.id,'confirmed');
      else if(hit.status==='live'&&research.observatory?.quality?.[hit.id]?.phase==='weakening')flags.set(hit.id,'weakening');
    }
    return flags;
  }
  let isolated='',scope='',lastFilter='',signature='',fields=[],frame=0;
  function toggle(event){
    const key=event.currentTarget.dataset.isolate||'opposite';
    isolated=isolated===key?'':key;
    render(filteredCoins());
  }
  function action(b,key,label){
    const on=isolated===key;
    b.setAttribute('aria-pressed',String(on));
    b.title=t(on?'Show the full selection':'Show only these assets');
    b.setAttribute('aria-label',label+' · '+b.title);
  }
  let motionFrame=0,lastTick=0,visible=false,hovered=null,reduce,explicitPlay=false;
  function paint(n){
    n.button.style.translate=(n.x-n.half).toFixed(2)+'px '+(n.y-n.half).toFixed(2)+'px';
  }
  function tick(now){
    motionFrame=requestAnimationFrame(tick);
    if(!lastTick)lastTick=now;
    if(now-lastTick<1000/30-1)return;
    const active=document.activeElement;
    for(const f of fields){
      for(const n of f.nodes)n.fixed=!n.current||n.button===hovered||n.button===active;
      advance(f.nodes,f.w,f.h,(now-lastTick)/1000);
      for(const n of f.nodes)if(!n.fixed)paint(n);
    }
    lastTick=now;
  }
  function motion(){
    const enabled=state.settings.bubbleMotion&&(!reduce.matches||explicitPlay);
    const ready=mode!=='replay'&&state.analysis?.current&&!state.error&&fields.every(f=>f.nodes)&&
      fields.some(f=>f.nodes.some(n=>n.current));
    const running=Boolean(enabled&&ready&&visible&&!document.hidden&&!document.querySelector('dialog[open]'));
    const control=$('bubbleMotion');
    control.hidden=!ready;
    control.dataset.enabled=String(enabled);
    const label=t(enabled?'Pause':'Animate');
    if(control.textContent!==label)control.textContent=label;
    control.title=t(enabled?'Pause bubble motion':'Animate bubbles');
    control.setAttribute('aria-label',control.title);
    $('bubbleView').dataset.moving=String(running);
    if(!running){
      cancelAnimationFrame(motionFrame);motionFrame=lastTick=0;
      if(!enabled||document.hidden||document.querySelector('dialog[open]')){
        for(const a of $('bubbleFields').getAnimations({subtree:true}))if(!a.animationName)a.cancel();
      }
    }else if(!motionFrame)motionFrame=requestAnimationFrame(tick);
  }
  function install(){
    installReplay();
    $('bubbleBenchmark').addEventListener('click',()=>{
      if(mode!=='replay'){openAsset('bitcoin');return;}
      const record=slots[index]?.record;
      if(!record)return;
      stopReplay();
      const quote=record.frame.bubbles.find(row=>row[0]==='bitcoin');
      $('bubbleReadout').textContent=[t('Archive'),'BTC',date(quote[3]),'24H',percent(record.benchmark)+' USD'].join(' · ');
    });
    reduce=matchMedia('(prefers-reduced-motion: reduce)');
    reduce.addEventListener('change',()=>{explicitPlay=false;motion();});
    $('bubbleMotion').addEventListener('click',()=>{
      const play=$('bubbleMotion').dataset.enabled!=='true';
      state.settings.bubbleMotion=play;explicitPlay=play;save();motion();
    });
    document.addEventListener('visibilitychange',motion);
    const dialogs=new MutationObserver(motion);
    for(const dialog of document.querySelectorAll('dialog'))dialogs.observe(dialog,{attributes:true,attributeFilter:['open']});
    new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;motion();}).observe($('bubbleFields'));
    new ResizeObserver(resize).observe($('bubbleFields'));
  }
  function resize(){
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(position);
  }
  function transition(b,seed){
    if(!seed?.advanced||!state.settings.bubbleMotion||reduce.matches||document.hidden||state.error||
       document.querySelector('dialog[open]'))return;
    if(seed.side!==b.dataset.side&&[seed.side,b.dataset.side].every(x=>x==='ahead'||x==='behind')){
      const rect=b.getBoundingClientRect();
      const dx=seed.cx-rect.x-rect.width/2,dy=seed.cy-rect.y-rect.height/2;
      const field=$('bubbleFields'),bounds=field.getBoundingClientRect();
      // One short-lived segment per crossing. Keep the labels and BTC target usable.
      if(field.querySelectorAll('.cross-trail').length<8&&Math.hypot(dx,dy)>4){
        const trail=el('i','cross-trail');
        trail.setAttribute('aria-hidden','true');
        trail.dataset.side=b.dataset.side;
        trail.style.left=seed.cx-bounds.left+'px';trail.style.top=seed.cy-bounds.top+'px';
        trail.style.width=Math.hypot(dx,dy)+'px';
        trail.style.rotate=Math.atan2(-dy,-dx)+'rad';
        field.append(trail);
        const fade=trail.animate([{scale:'0 1',opacity:.8},{scale:'1 1',opacity:.6,offset:.55},
          {scale:'1 1',opacity:0}],{duration:1350,easing:'ease-out'});
        fade.oncancel=fade.onfinish=()=>trail.remove();
      }
      b.animate([{transform:'translate('+dx+'px,'+dy+'px)'},{transform:'translate(0,0)'}],
        {duration:750,easing:'cubic-bezier(.22,.7,.25,1)'});
    }
    if(seed.signals!==b.dataset.signals){
      const old=seed.signals.split(' ');
      const added=b.dataset.signals&&b.dataset.signals.split(' ').some(k=>!old.includes(k));
      b.animate(added?[{scale:'.92'},{scale:'1.06'},{scale:'1'}]:
        [{filter:'brightness(1.45)'},{filter:'brightness(1)'}],{duration:850,easing:'ease-out'});
    }
  }
  function position(){
    if(!fields.length)return;
    // Divide the usable space on either side of BTC, excluding the benchmark
    // and headings. Both groups still use the same radius scale.
    if(fields.length===2){
      const [a,b]=fields;
      const stacked=getComputedStyle($('bubbleFields')).flexDirection==='column';
      const length=stacked?a.box.clientHeight+b.box.clientHeight:a.box.clientWidth+b.box.clientWidth;
      const cross=stacked?Math.min(a.box.clientWidth,b.box.clientWidth):Math.min(a.box.clientHeight,b.box.clientHeight);
      if(!length||!cross)return;
      const share=laneShare(length,cross,a.weights,b.weights);
      a.box.parentElement.style.setProperty('--lane-weight',share);
      b.box.parentElement.style.setProperty('--lane-weight',1-share);
    }
    const sizes=fields.map(f=>({w:f.box.clientWidth,h:f.box.clientHeight,weights:f.weights,seeds:f.seeds}));
    if(sizes.every(({w,h},i)=>w===fields[i].w&&h===fields[i].h))return;
    const positions=pack(sizes);
    positions.forEach((group,i)=>{
      const f=fields[i];
      f.w=sizes[i].w;f.h=sizes[i].h;
      f.nodes=group.map((p,j)=>{
        const b=f.buttons[j],d=Math.max(1,2*p.r-Math.min(6,p.r*.18));
        b.dataset.size=d>=98?'large':d>=53?'normal':'small';
        b.classList.toggle('has-caption',!!b.dataset.cue&&d>=146);
        b.style.width=b.style.height=d+'px';
        const angle=(j+1)*2.39996,cruise=11+(j*7%9);
        const seed=f.seeds[j];
        const node={button:b,current:b.dataset.current==='true',x:p.x,y:p.y,half:d/2,r:Math.min(p.r,d/2+1.5),cruise,
          vx:seed?.vx??Math.cos(angle)*cruise,vy:seed?.vy??Math.sin(angle)*cruise};
        paint(node);
        return node;
      });
    });
    for(const f of fields){
      f.nodes.forEach((node,i)=>transition(node.button,f.seeds[i]));
      f.seeds=[];
    }
    motion();
    const active=document.activeElement;
    if(active?.classList.contains('orbit-bubble'))tooltip(active);
  }
  function tooltip(b){
    const area=$('bubbleView').getBoundingClientRect(),box=b.getBoundingClientRect(),tip=$('bubbleTip');
    tip.textContent=b.getAttribute('aria-label');tip.hidden=false;
    const x=box.left-area.left+(box.width-tip.offsetWidth)/2;
    const above=box.top-area.top-tip.offsetHeight-6;
    tip.style.left=Math.max(3,Math.min(x,area.width-tip.offsetWidth-3))+'px';
    tip.style.top=Math.max(0,above>=0?above:Math.min(area.height-tip.offsetHeight,box.bottom-area.top+6))+'px';
  }
  function hide(){ $('bubbleTip').hidden=true; }
  function navigate(event){
    const direction={ArrowRight:[1,0],ArrowLeft:[-1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
    if(!direction)return;
    event.preventDefault();
    const here=event.currentTarget,rect=here.getBoundingClientRect();
    let next=null,best=Infinity;
    for(const f of fields)for(const b of f.buttons){
      if(b===here)continue;
      const r=b.getBoundingClientRect(),dx=r.left-rect.left+(r.width-rect.width)/2,dy=r.top-rect.top+(r.height-rect.height)/2;
      const forward=dx*direction[0]+dy*direction[1],across=dx*direction[1]-dy*direction[0];
      if(forward<=0)continue;
      const cost=forward+2*across*across/forward;
      if(cost<best){best=cost;next=b;}
    }
    if(next){here.tabIndex=-1;next.tabIndex=0;next.focus();}
  }
  // A non-zero move must not read as zero in the opposite-direction filter.
  function percent(value){
    if(!value||Math.abs(value)>=.005)return pct(value);
    return new Intl.NumberFormat(locale(),{maximumSignificantDigits:1,signDisplay:'always',
      notation:Math.abs(value)<.0001?'scientific':'standard'}).format(value)+'%';
  }
  // Fit actual glyph widths, including wide symbols, before the animation starts.
  let ruler,family;
  function fitText(text,weight,max,space){
    if(!ruler)ruler=document.createElement('canvas').getContext('2d');
    family??=getComputedStyle(document.documentElement).getPropertyValue('--font-d');
    ruler.font=weight+' 100px '+family;
    return Math.min(max,100*space/ruler.measureText(text).width)+'cqi';
  }
  function caption(item){
    return t(item.aligned?'Convergence':item.split?'Divergence':cues[item.cue]);
  }
  // Tiles and bubbles share the same signal metadata and accessible description.
  function describe(b,item){
    const {coin,usd,btc,value,side,events,ring,reversal,turn,archived}=item;
    const label=[archived&&coin.name===coin.symbol?coin.name:coin.name+' ('+coin.symbol.toUpperCase()+')',t(archived?'24H':state.settings.tf.toUpperCase()),
      percent(usd)+' USD',btc===null?t(titles.unknown):percent(btc)+' BTC'];
    b.dataset.side=side;
    b.dataset.current=String(value!==null);
    b.dataset.signals=item.signals.join(' ');
    if(archived)label.unshift(t('Archive'),date(archived));
    else if(state.settings.metric!=='perf')label.push(t(state.settings.metric==='market_cap'?'Market cap':'Volume')+' '+big(item.metric));
    const social=item.social||item.benchmarkSocial;
    if(social){
      label.push('Bluesky',archived?t(C.SOCIAL[social.kind]):socialLabel(social));
      b.dataset.social=social.kind;
    }
    if(reversal)label.push(t(reversal==='failed'?'Past false start':signals[reversal]));
    if(turn){
      label.push(t(C.ROTATIONS[turn.phase]));
      if(!archived)label.push(rotationText(turn));
    }
    label.push(...events.map(e=>t(e.label)));
    if(item.cue){
      b.dataset.cue=item.cue;
      b.dataset.match=item.aligned?'aligned':item.split?'split':'single';
      label.push(t(classes[b.dataset.match]));
    }
    if(item.fresh){b.dataset.fresh='true';label.push(t('New'),t('Compared with {date}',{date:date(item.compared)}));}
    const description=label.join(' · ');
    b.setAttribute('aria-label',description);
    if(ring)b.dataset.signalRing=isolated==='anomaly'?'anomaly':ring;
    if(reversal)b.dataset.reversal=reversal;
    if(turn)b.dataset.turn=turn.phase;
    return description;
  }
  function makeButton(item,small=false){
    const {coin,value,reversal,turn,archived}=item;
    const b=button('',small?'bubble-chip':'orbit-bubble',()=>{
      hide();
      if(archived){
        stopReplay();
        $('bubbleReadout').textContent=label;
      }else openAsset(coin.id);
    });
    b.dataset.bubble=coin.id;
    const label=describe(b,item);
    if(small){
      b.title=label;
      b.textContent=coin.symbol.toUpperCase()+' '+percent(value);
      return b;
    }
    b.tabIndex=-1;
    b.dataset.tone=value===null?'missing':value>0?'up':value<0?'down':'flat';
    if(reversal){
      b.append(el('span','bubble-badge',reversal==='confirmed'?'✓':reversal==='failed'?'×':'↓',false));
    }
    if(turn){
      b.append(el('span','bubble-arrow',turns[turn.phase],false));
    }
    if(item.cue){
      const orbit=el('span','bubble-halo');
      orbit.setAttribute('aria-hidden','true');
      b.append(orbit);
      if(!turn&&!reversal&&!item.social){
        b.append(el('span','bubble-glyph',item.cue==='anomaly'?'!':'≋',false));
      }
    }
    if(item.social){
      b.append(el('span','bubble-dots'),el('span','bubble-orbit'));
    }
    const symbol=coin.symbol.toUpperCase(),amount=value===null?'−':percent(value);
    const name=el('b','bubble-name',symbol,false);
    const change=el('span','bubble-return',amount,false);
    if(coin.has_logo)b.append(coinImage(coin));
    b.style.setProperty('--ticker-fit',fitText(symbol,750,31,86));
    b.style.setProperty('--return-fit',fitText(amount,600,18,76));
    b.append(name,change);
    if(item.cue){
      const text=caption(item).toLocaleUpperCase(locale());
      const tag=el('span','bubble-caption',text,false);
      tag.style.setProperty('--caption-fit',fitText(text,700,10,64));
      b.append(tag);
    }
    b.addEventListener('keydown',navigate);
    b.addEventListener('pointerenter',e=>{if(e.pointerType!=='touch'){hovered=b;tooltip(b);}});
    b.addEventListener('pointerleave',()=>{if(hovered===b)hovered=null;hide();});
    b.addEventListener('focus',()=>tooltip(b));b.addEventListener('blur',hide);
    return b;
  }
  function group(title,items,previous){
    const section=el('section','bubble-lane'),heading=el('h3','bubble-title',title);
    section.dataset.side=items[0].side;
    heading.append(el('span','',String(items.length),false));
    const box=el('div','bubble-space'),buttons=items.map(x=>makeButton(x));
    const weights=items.map(x=>x.weight);
    box.append(...buttons);section.append(heading,box);$('bubbleFields').append(section);
    const seeds=items.map(x=>previous.get(x.coin.id));
    fields.push({box,buttons,weights,seeds});
  }
  function resetLanes(){
    fields=[];
    const areas=$('bubbleFields');
    areas.querySelectorAll('.bubble-lane,.bubble-empty,.cross-trail').forEach(node=>node.remove());
    areas.classList.remove('single','solo');
    $('bubbleOthers').replaceChildren();hide();
  }
  function render(coins){
    const root=$('bubbleView');
    root.hidden=!coins.length;
    mapItems=null;
    if(!coins.length){
      liveItems.clear();stopReplay();mode='market';root.dataset.mode=mode;slots=[];previousStamp=null;
      resetLanes();
      signature=scope='';isolated='';hovered=null;motion();return;
    }
    const research=state.error?null:historical()?.research;
    const {tf,metric,base,filter,reference}=state.settings;
    const map=state.settings.layout==='map';
    if(map&&mode==='replay'){stopReplay();mode='market';slots=[];}
    const replay=mode==='replay';
    replayControls(research,map);
    $('bubbleFields').hidden=map;
    root.querySelector('.bubble-modes').setAttribute('aria-label',t(map?'Map':'Bubble view'));
    const record=replay?slots[index]?.record:null;
    const key=replay?'replay':[mode,state.view,tf,metric,base,filter,reference].join('/');
    if(scope!==key)isolated='';
    const bitcoin=byId('bitcoin'),benchmark=replay?record?.benchmark:bitcoin?currentReturn(bitcoin):null;
    const hour=!replay&&tf==='24h'?attentionHour():null,btcSocial=socialSignal(bitcoin,hour);
    const flags=reversals(research,tf);
    const entries=replay?(record?.entries||[]):coins.map(coin=>{
      const a=eventsFor(coin),usd=currentReturn(coin);
      const relative=compare(usd,a?.relativeBTC);
      const value=base==='USD'?usd:relative.btc;
      const magnitude=metric==='perf'?Math.abs(value??0):C.quoteState(state.snapshot,coin).usable?coin[metric]:null;
      const events=!state.error&&coin.id!=='bitcoin'&&Number.isFinite(usd)&&a?a.events:[];
      const ring=events.length?(a.divergence!=null?'pattern':'anomaly'):null;
      const reversal=relative.btc!==null&&(reference==='all'||!C.referenceGroup(coin.id))?flags.get(coin.id):null;
      const rotation=a?.rotation;
      const turn=!state.error&&relative.btc!==null&&(tf==='24h'||tf==='7d')&&rotation?.rank&&
        Object.hasOwn(turns,rotation.phase)?rotation:null;
      const social=coin.id!=='bitcoin'&&Number.isFinite(usd)?socialSignal(coin,hour):null;
      // BTC has its own marker and stays outside the comparative signal counts.
      const benchmarkSocial=coin.id==='bitcoin'?btcSocial:null;
      return {coin,usd,...relative,value,metric:magnitude,events,ring,reversal,turn,social,benchmarkSocial};
    });
    const stamp=C.time(replay?record?.frame.at:state.snapshot?.status?.coingecko_markets?.fetched_at);
    const prior=replay?slots[index-1]?.record:tf==='24h'&&reference==='all'?
      archive(research?.radar?.hours[0]):null;
    const delta=prior?stamp-C.time(prior.frame.at):null;
    const adjacent=prior&&Math.floor(stamp/HOUR)===Math.floor(C.time(prior.frame.at)/HOUR)+1;
    mark(entries,adjacent&&delta>0&&delta<=HOUR+600000?prior.entries:null,prior?.frame.at);
    liveItems=new Map(replay?[]:entries.map(x=>[x.coin.id,x]));
    const pool=mode==='signals'?entries.filter(x=>x.cue):entries;
    const choices={opposite:pool.filter(e=>e.opposite),social:pool.filter(e=>e.social)};
    for(const kind of Object.keys(classes))choices[kind]=pool.filter(x=>x[kind]);
    for(const kind of Object.keys(signals)){
      choices[kind]=pool.filter(x=>x.reversal===kind||x.ring===kind||
        kind==='anomaly'&&x.events.some(e=>e.kind!=='divergence'));
    }
    for(const phase of Object.keys(turns))choices[phase]=pool.filter(x=>x.turn?.phase===phase);
    if(!choices[isolated]?.length)isolated='';
    const filtered=choices[isolated]||pool;
    if(map)mapItems=filtered;
    const next=JSON.stringify([key,map,stamp,replay?index:null,state.error,OrbitI18n.language,isolated,benchmark,bitcoin?.has_logo,btcSocial,
      entries.map(x=>[x.coin.id,x.coin.symbol,x.coin.name,x.coin.has_logo,x.usd,x.btc,x.metric,x.social,x.signals,x.fresh,x.turn?.first,x.turn?.day,x.events.map(e=>e.label)])]);
    if(signature===next){motion();return;}
    const previous=new Map();
    const advanced=previousStamp!==null&&stamp>previousStamp&&stamp-previousStamp<=(replay?HOUR+600000:600000);
    if(!map&&scope===key&&lastFilter===isolated)for(const f of fields)for(const n of f.nodes||[]){
      const b=n.button,rect=b.getBoundingClientRect();
      previous.set(b.dataset.bubble,{x:n.x/f.w,y:n.y/f.h,vx:n.vx,vy:n.vy,
        cx:rect.x+rect.width/2,cy:rect.y+rect.height/2,side:b.dataset.side,
        signals:b.dataset.signals,advanced});
    }
    previousStamp=stamp;
    cancelAnimationFrame(motionFrame);motionFrame=lastTick=0;hovered=null;
    scope=key;lastFilter=isolated;signature=next;
    const active=document.activeElement?.dataset.bubble,selected=document.activeElement?.dataset.isolate;
    const ref=$('bubbleBenchmark');
    ref.parentElement.hidden=map||replay&&!record;
    ref.disabled=replay?!record:!bitcoin;
    if(!ref.parentElement.hidden){
      const label=Number.isFinite(benchmark)?percent(benchmark)+' USD':t('Unavailable');
      const period=replay?'24H':tf.toUpperCase();
      const symbol=!replay&&bitcoin?.has_logo?coinImage(bitcoin):el('span','btc-token','₿',false);
      ref.replaceChildren(symbol,el('small','','Reference'),el('b','','BTC',false),
        el('strong','',label,false),el('small','',period,false));
      const hint=btcSocial?'Bluesky · '+socialLabel(btcSocial):'';
      ref.title=replay?date(record.frame.at):hint||t('Bitcoin benchmark');
      ref.classList.toggle('has-attention',!!btcSocial);
      if(btcSocial)ref.append(el('span','btc-social',C.SOCIAL[btcSocial.kind]));
      ref.setAttribute('aria-label',[t('Bitcoin benchmark'),period,label,replay?ref.title:hint].filter(Boolean).join(' · '));
    }
    const focus=$('bubbleFocus');
    const n=choices.opposite.length;
    focus.hidden=!n||replay;
    if(!focus.hidden){
      const label=t(benchmark>0?'Up in USD, behind BTC':'Down in USD, ahead of BTC');
      focus.replaceChildren(el('b','',String(n),false),el('span','',label,false),
        el('span','bubble-short',benchmark>0?'USD ↑ < BTC':'USD ↓ > BTC',false),
        el('span','bubble-action',isolated==='opposite'?'×':'⌖',false));
      action(focus,'opposite',n+' '+label);
    }
    const legend=$('bubbleKey');legend.replaceChildren();
    const filters=replay?{}:{...classes,...signals,social:'Bluesky'};
    for(const [kind,title] of Object.entries(filters)){
      if(!choices[kind].length||kind==='single'&&mode!=='signals')continue;
      const b=button('','bubble-'+kind,toggle);
      b.dataset.isolate=kind;
      b.textContent=t(title)+' · '+choices[kind].length;
      if(kind==='social'&&choices.social.length===1){
        const item=choices.social[0];
        b.textContent='Bluesky · '+item.coin.symbol.toUpperCase()+' · '+t(C.SOCIAL[item.social.kind]);
      }
      action(b,kind,b.textContent);
      if(kind==='fresh')b.title+=' · '+t('Compared with {date}',{date:date(prior.frame.at)});
      legend.append(b);
      if(kind===selected)b.focus({preventScroll:true});
    }
    rotationBar(replay?{recovering:[],fading:[]}:choices,selected);
    const other=$('bubbleOthers'),areas=$('bubbleFields');
    resetLanes();
    if(map){
      other.hidden=true;$('bubbleReadout').hidden=true;
      motion();drawMap();return;
    }
    const ranked=filtered.filter(x=>x.side==='ahead'||x.side==='behind');
    const others=filtered.filter(x=>x.coin.id!=='bitcoin');
    const shown=ranked.length?ranked:others;
    root.style.setProperty('--bubble-count',shown.length);
    const scale=weights(shown.map(x=>x.metric),replay?'perf':metric);
    shown.forEach((item,i)=>item.weight=mode==='signals'?(item.aligned||item.split?1:.5)*(.75+.25*scale[i]):scale[i]);
    const readout=$('bubbleReadout');
    readout.hidden=!replay&&mode!=='signals';
    if(mode==='signals')readout.textContent=t('Signals only · larger bubbles show convergences and divergences.');
    if(!shown.length){
      areas.classList.add('solo');
      if(!filtered.length)areas.append(el('p','bubble-empty',replay?'No observation for this hour.':'No active signal in this selection.'));
      other.hidden=true;motion();return;
    }
    for(const side of ranked.length?['behind','ahead']:['level','unknown']){
      const items=shown.filter(x=>x.side===side);
      if(items.length)group(titles[side],items,previous);
    }
    areas.classList.toggle('single',fields.length===1);
    if(ranked.length)for(const side of ['level','unknown']){
      const items=others.filter(x=>x.side===side);
      if(items.length)other.append(el('span','',titles[side]),...items.map(x=>makeButton(x,true)));
    }
    other.hidden=!other.childElementCount;
    const buttons=fields.flatMap(f=>f.buttons);
    const target=buttons.find(b=>b.dataset.bubble===active)||buttons[0];
    target.tabIndex=0;
    if(active)([...other.querySelectorAll('button')].find(b=>b.dataset.bubble===active)||target).focus({preventScroll:true});
    resize();
  }
  return {render,toggle,install,detail,mapSelection:()=>mapItems,describe,caption,percent,weights,laneShare,compare,reversals,pack,advance,classify,mark,archive,timeline};
})();
if(typeof module==='object'&&module.exports)module.exports=OrbitBubbles;
