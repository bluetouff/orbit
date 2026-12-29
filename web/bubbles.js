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

  // Compute a common radius scale and initial positions once per layout change.
  // The initial low-discrepancy sequence is deterministic and independent of price rank.
  function pack(fields){
    if(!fields.length||fields.some(f=>!(f.w>0&&f.h>0)||!f.weights.length))return [];
    let scale=Infinity;
    for(const {w,h,weights} of fields){
      const area=weights.reduce((sum,v)=>sum+v,0);
      scale=Math.min(scale,Math.sqrt(.69*w*h/(Math.PI*area)),
        Math.min(w,h,430)/(2*Math.sqrt(Math.max(...weights))));
    }
    const result=[];
    let fit=1;
    for(const {w,h,weights,seeds} of fields){
      const nodes=weights.map((v,i)=>({
        x:w*(seeds?.[i]?.x??((.5+i*.754877666)%1)),y:h*(seeds?.[i]?.y??((.5+i*.569840291)%1)),r:Math.sqrt(v)*scale
      }));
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
      // A crowded group may still have touching pairs. Shrink both groups equally.
      for(let i=0;i<nodes.length;i++){
        const a=nodes[i];
        for(let j=0;j<i;j++){
          const b=nodes[j];
          fit=Math.min(fit,Math.hypot(a.x-b.x,a.y-b.y)/(a.r+b.r));
        }
      }
      result.push(nodes);
    }
    for(const nodes of result)for(const p of nodes)p.r*=fit;
    return result;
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
  const signals={confirmed:'Confirmed rebound',failed:'False start',pattern:'Price × activity',anomaly:'Anomaly'};
  const turns={recovering:'↗',fading:'↘'};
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
    const ready=state.analysis?.current&&!state.error&&fields.every(f=>f.nodes)&&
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
    }else if(!motionFrame)motionFrame=requestAnimationFrame(tick);
  }
  function install(){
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
  function position(){
    if(!fields.length)return;
    const sizes=fields.map(f=>({w:f.box.clientWidth,h:f.box.clientHeight,weights:f.weights,seeds:f.seeds}));
    if(sizes.every(({w,h},i)=>w===fields[i].w&&h===fields[i].h))return;
    const positions=pack(sizes);
    positions.forEach((group,i)=>{
      const f=fields[i];
      f.w=sizes[i].w;f.h=sizes[i].h;
      f.nodes=group.map((p,j)=>{
        const b=f.buttons[j],d=Math.max(1,2*p.r-Math.min(6,p.r*.18));
        b.dataset.size=d>=98?'large':d>=53?'normal':'small';
        b.style.width=b.style.height=d+'px';
        const angle=(j+1)*2.39996,cruise=11+(j*7%9);
        const seed=f.seeds[j];
        const node={button:b,current:b.dataset.current==='true',x:p.x,y:p.y,half:d/2,r:Math.min(p.r,d/2+1.5),cruise,
          vx:seed?.vx??Math.cos(angle)*cruise,vy:seed?.vy??Math.sin(angle)*cruise};
        paint(node);
        return node;
      });
    });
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
  function makeButton(item,small=false){
    const {coin,usd,btc,value,side,events,ring,reversal,turn}=item;
    const b=button('',small?'bubble-chip':'orbit-bubble',()=>{hide();openAsset(coin.id);});
    b.dataset.bubble=coin.id;
    b.dataset.side=side;
    b.dataset.current=String(value!==null);
    const label=[coin.name+' ('+coin.symbol.toUpperCase()+')',t(state.settings.tf.toUpperCase()),percent(usd)+' USD',btc===null?t(titles.unknown):percent(btc)+' BTC'];
    if(state.settings.metric!=='perf')label.push(t(state.settings.metric==='market_cap'?'Market cap':'Volume')+' '+big(item.metric));
    if(item.social){
      label.push('Bluesky',socialLabel(item.social));
      b.dataset.social=item.social.kind;
    }
    if(reversal)label.push(t(signals[reversal]));
    if(turn)label.push(t(C.ROTATIONS[turn.phase]),rotationText(turn));
    label.push(...events.map(e=>t(e.label)));
    b.setAttribute('aria-label',label.join(' · '));
    if(small){
      b.title=label.join(' · ');
      b.textContent=coin.symbol.toUpperCase()+' '+percent(value);
      return b;
    }
    if(item.social)b.append(el('span','bubble-dots'));
    b.tabIndex=-1;
    b.dataset.tone=value===null?'missing':value>0?'up':value<0?'down':'flat';
    if(ring)b.dataset.signalRing=isolated==='anomaly'?'anomaly':ring;
    if(reversal){
      b.dataset.reversal=reversal;
      b.append(el('span','bubble-badge',reversal==='confirmed'?'✓':'×',false));
    }
    if(turn){
      b.dataset.turn=turn.phase;
      b.append(el('span','bubble-arrow',turns[turn.phase],false));
    }
    if(item.featured||reversal||ring)b.append(el('span','bubble-orbit'));
    const symbol=coin.symbol.toUpperCase(),amount=value===null?'−':percent(value);
    const name=el('b','bubble-name',symbol,false);
    const change=el('span','bubble-return',amount,false);
    if(coin.has_logo)b.append(coinImage(coin));
    b.style.setProperty('--ticker-fit',fitText(symbol,750,31,86));
    b.style.setProperty('--return-fit',fitText(amount,600,18,76));
    b.append(name,change);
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
    section.style.flexGrow=weights.reduce((s,n)=>s+n,0);
    box.append(...buttons);section.append(heading,box);$('bubbleFields').append(section);
    const seeds=items.map(x=>previous.get(x.coin.id));
    fields.push({box,buttons,weights,seeds});
  }
  function render(coins){
    const root=$('bubbleView');
    root.hidden=!coins.length;
    if(!coins.length){
      if(fields.length){fields=[];$('bubbleFields').replaceChildren();$('bubbleOthers').replaceChildren();hide();}
      if(signature){hovered=null;motion();}
      signature=scope='';isolated='';return;
    }
    const {tf,metric,base,filter,reference}=state.settings;
    const key=[state.view,tf,metric,base,filter,reference].join('/');
    if(scope!==key)isolated='';
    const bitcoin=byId('bitcoin'),benchmark=bitcoin?currentReturn(bitcoin):null;
    const hour=tf==='24h'?attentionHour():null,btcSocial=socialSignal(bitcoin,hour);
    const flags=reversals(state.error?null:historical()?.research,tf);
    const entries=coins.map(coin=>{
      const a=eventsFor(coin),usd=currentReturn(coin);
      const relative=compare(usd,a?.relativeBTC);
      const value=base==='USD'?usd:relative.btc;
      const magnitude=metric==='perf'?Math.abs(value??0):C.quoteState(state.snapshot,coin).usable?coin[metric]:null;
      const events=coin.id!=='bitcoin'&&Number.isFinite(usd)&&a?a.events:[];
      const ring=events.length?(a.divergence!=null?'pattern':'anomaly'):null;
      const reversal=relative.btc!==null&&(reference==='all'||!C.referenceGroup(coin.id))?flags.get(coin.id):null;
      const rotation=a?.rotation;
      const turn=!state.error&&relative.btc!==null&&(tf==='24h'||tf==='7d')&&rotation?.rank&&
        Object.hasOwn(turns,rotation.phase)?rotation:null;
      const social=coin.id!=='bitcoin'&&Number.isFinite(usd)?socialSignal(coin,hour):null;
      return {coin,usd,...relative,value,metric:magnitude,events,ring,reversal,turn,social};
    });
    const choices={opposite:entries.filter(e=>e.opposite),social:entries.filter(e=>e.social)};
    for(const kind of Object.keys(signals)){
      choices[kind]=entries.filter(x=>x.reversal===kind||x.ring===kind||
        kind==='anomaly'&&x.events.some(e=>e.kind!=='divergence'));
    }
    for(const phase of Object.keys(turns))choices[phase]=entries.filter(x=>x.turn?.phase===phase);
    if(!choices[isolated]?.length)isolated='';
    const next=JSON.stringify([key,state.error,state.analysis?.current,OrbitI18n.language,isolated,benchmark,bitcoin?.has_logo,btcSocial,
      entries.map(x=>[x.coin.id,x.coin.symbol,x.coin.name,x.coin.has_logo,x.usd,x.btc,x.metric,x.social,x.reversal,x.ring,x.turn?.phase,x.turn?.first,x.turn?.day,x.events.map(e=>e.label)])]);
    if(signature===next){motion();return;}
    // Keep an asset near its previous position across successive market snapshots.
    const previous=new Map();
    if(scope===key&&lastFilter===isolated)for(const f of fields)for(const n of f.nodes||[]){
      previous.set(n.button.dataset.bubble,{x:n.x/f.w,y:n.y/f.h,vx:n.vx,vy:n.vy});
    }
    cancelAnimationFrame(motionFrame);motionFrame=lastTick=0;hovered=null;
    scope=key;lastFilter=isolated;signature=next;
    const active=document.activeElement?.dataset.bubble,selected=document.activeElement?.dataset.isolate;
    const ref=$('bubbleBenchmark');
    ref.hidden=!bitcoin;
    if(bitcoin){
      ref.replaceChildren(coinImage(bitcoin),el('b','','BTC',false),el('span','',percent(benchmark)+' USD',false));
      const hint=btcSocial?'Bluesky · '+socialLabel(btcSocial):'';
      ref.title=hint;
      ref.classList.toggle('has-attention',!!btcSocial);
      if(btcSocial)ref.append(el('span','',C.SOCIAL[btcSocial.kind]));
      ref.setAttribute('aria-label',t('Bitcoin benchmark')+' · '+percent(benchmark)+' USD'+(hint?' · '+hint:''));

    }
    const focus=$('bubbleFocus');
    const n=choices.opposite.length;
    focus.hidden=!n;
    if(n){
      const label=t(benchmark>0?'Up in USD, behind BTC':'Down in USD, ahead of BTC');
      focus.replaceChildren(el('b','',String(n),false),el('span','',label,false),
        el('span','bubble-short',benchmark>0?'USD ↑ < BTC':'USD ↓ > BTC',false),
        el('span','bubble-action',isolated==='opposite'?'×':'⌖',false));
      action(focus,'opposite',n+' '+label);
    }
    const legend=$('bubbleKey');legend.replaceChildren();
    for(const [kind,title] of Object.entries({...signals,social:'Bluesky'})){
      if(!choices[kind].length)continue;
      const b=button('','bubble-'+kind,toggle);
      b.dataset.isolate=kind;
      b.textContent=t(title)+' · '+choices[kind].length;
      if(kind==='social'&&choices.social.length===1){
        const item=choices.social[0];
        b.textContent='Bluesky · '+item.coin.symbol.toUpperCase()+' · '+t(C.SOCIAL[item.social.kind]);
      }
      action(b,kind,b.textContent);
      legend.append(b);
      if(kind===selected)b.focus({preventScroll:true});
    }
    rotationBar(choices,selected);
    const filtered=choices[isolated]||entries,other=$('bubbleOthers'),areas=$('bubbleFields');
    const ranked=filtered.filter(x=>x.side==='ahead'||x.side==='behind');
    const others=filtered.filter(x=>x.coin.id!=='bitcoin');
    const shown=ranked.length?ranked:others.length?others:filtered;
    root.style.setProperty('--bubble-count',shown.length);
    const scale=weights(shown.map(x=>x.metric),metric);
    shown.forEach((item,i)=>item.weight=scale[i]);
    fields=[];areas.replaceChildren();other.replaceChildren();hide();
    for(const side of ranked.length?['behind','ahead']:['level','unknown']){
      const items=shown.filter(x=>x.side===side);
      if(items.length)group(titles[side],items,previous);
    }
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
  return {render,toggle,install,weights,compare,reversals,pack,advance};
})();
if(typeof module==='object'&&module.exports)module.exports=OrbitBubbles;
