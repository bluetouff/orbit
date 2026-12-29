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

  // Settle circles only when geometry or weights change, never in an animation loop.
  // The initial low-discrepancy sequence is deterministic and independent of price rank.
  function pack(fields){
    if(!fields.length||fields.some(f=>!(f.w>0&&f.h>0)||!f.weights.length))return [];
    let scale=Infinity;
    for(const {w,h,weights} of fields){
      const area=weights.reduce((sum,v)=>sum+v,0);
      scale=Math.min(scale,Math.sqrt(.69*w*h/(Math.PI*area)),
        Math.min(w,h,248)/(2*Math.sqrt(Math.max(...weights))));
    }
    const result=[];
    let fit=1;
    for(const {w,h,weights} of fields){
      const nodes=weights.map((v,i)=>({
        x:w*((.5+i*.754877666)%1),y:h*((.5+i*.569840291)%1),r:Math.sqrt(v)*scale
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

  const titles={ahead:'Ahead of BTC',behind:'Behind BTC',level:'Level with BTC',unknown:'No BTC comparison'};
  const signals={confirmed:'Confirmed rebound',failed:'False start',pattern:'Price × activity',anomaly:'Anomaly'};
  function reversals(research,tf){
    const flags=new Map();
    if(tf!=='24h')return flags;
    for(const hit of research?.radar?.wave?.hits||[]){
      if(hit.status==='failed')flags.set(hit.id,'failed');
      else if(hit.status==='live'&&research.observatory?.quality?.[hit.id]?.phase==='confirmed')flags.set(hit.id,'confirmed');
    }
    return flags;
  }
  let isolated='',scope='',signature='',fields=[],frame=0;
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
  function resize(){
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(position);
  }
  function position(){
    if(!fields.length)return;
    const positions=pack(fields.map(f=>({w:f.box.clientWidth,h:f.box.clientHeight,weights:f.weights})));
    positions.forEach((group,i)=>group.forEach((p,j)=>{
      const b=fields[i].buttons[j],d=Math.max(1,2*p.r-Math.min(6,p.r*.18));
      const size=d>=66?'large':d>=40?'normal':'small';
      b.dataset.size=size;
      b.style.width=b.style.height=d+'px';
      b.style.left=p.x-d/2+'px';b.style.top=p.y-d/2+'px';
    }));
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
  function makeButton(item,small=false){
    const {coin,usd,btc,value,side,events,ring,reversal}=item;
    const b=button('',small?'bubble-chip':'orbit-bubble',()=>{hide();openAsset(coin.id);});
    b.dataset.bubble=coin.id;
    b.dataset.side=side;
    b.dataset.current=String(value!==null);
    const label=[coin.name+' ('+coin.symbol.toUpperCase()+')',t(state.settings.tf.toUpperCase()),percent(usd)+' USD',btc===null?t(titles.unknown):percent(btc)+' BTC'];
    if(state.settings.metric!=='perf')label.push(t(state.settings.metric==='market_cap'?'Market cap':'Volume')+' '+big(item.metric));
    if(reversal)label.push(t(signals[reversal]));
    label.push(...events.map(e=>t(e.label)));
    b.setAttribute('aria-label',label.join(' · '));
    if(small){
      b.title=label.join(' · ');
      b.textContent=coin.symbol.toUpperCase()+' '+percent(value);
      return b;
    }
    b.tabIndex=-1;
    b.dataset.tone=value===null?'missing':value>0?'up':value<0?'down':'flat';
    if(ring)b.dataset.signalRing=isolated==='anomaly'?'anomaly':ring;
    if(reversal){
      b.dataset.reversal=reversal;
      b.append(el('span','bubble-badge',reversal==='confirmed'?'✓':'×',false));
    }
    const symbol=coin.symbol.toUpperCase(),amount=value===null?'−':percent(value);
    const name=el('b','bubble-name',symbol,false);
    const change=el('span','bubble-return',amount,false);
    if(coin.has_logo)b.append(coinImage(coin));
    b.style.setProperty('--ticker-fit',Math.min(23,128/symbol.length)+'cqi');
    b.style.setProperty('--return-fit',Math.min(17,128/amount.length)+'cqi');
    b.append(name,change);
    b.addEventListener('keydown',navigate);
    b.addEventListener('pointerenter',e=>{if(e.pointerType!=='touch')tooltip(b);});
    b.addEventListener('pointerleave',hide);
    b.addEventListener('focus',()=>tooltip(b));b.addEventListener('blur',hide);
    return b;
  }
  function group(title,items){
    const section=el('section','bubble-lane'),heading=el('h3','bubble-title',title);
    section.dataset.side=items[0].side;
    heading.append(el('span','',String(items.length),false));
    const box=el('div','bubble-space'),buttons=items.map(x=>makeButton(x));
    const weights=items.map(x=>x.weight);
    section.style.flexGrow=weights.reduce((s,n)=>s+n,0);
    box.append(...buttons);section.append(heading,box);$('bubbleFields').append(section);
    fields.push({box,buttons,weights});
  }
  function render(coins){
    const root=$('bubbleView');
    root.hidden=!coins.length;
    if(!coins.length){
      if(fields.length){fields=[];$('bubbleFields').replaceChildren();$('bubbleOthers').replaceChildren();hide();}
      signature=scope='';isolated='';return;
    }
    const {tf,metric,base,filter,reference}=state.settings;
    const key=[state.view,tf,metric,base,filter,reference].join('/');
    if(scope!==key)isolated='';
    scope=key;
    const bitcoin=byId('bitcoin'),benchmark=bitcoin?currentReturn(bitcoin):null;
    const flags=reversals(state.error?null:historical()?.research,tf);
    const entries=coins.map(coin=>{
      const a=eventsFor(coin),usd=currentReturn(coin);
      const relative=compare(usd,a?.relativeBTC);
      const value=base==='USD'?usd:relative.btc;
      const magnitude=metric==='perf'?Math.abs(value??0):C.quoteState(state.snapshot,coin).usable?coin[metric]:null;
      const events=coin.id!=='bitcoin'&&Number.isFinite(usd)&&a?a.events:[];
      const ring=events.length?(a.divergence!=null?'pattern':'anomaly'):null;
      const reversal=relative.btc!==null&&(reference==='all'||!C.referenceGroup(coin.id))?flags.get(coin.id):null;
      return {coin,usd,...relative,value,metric:magnitude,events,ring,reversal};
    });
    const choices={opposite:entries.filter(e=>e.opposite)};
    for(const kind of Object.keys(signals)){
      choices[kind]=entries.filter(x=>x.reversal===kind||x.ring===kind||
        kind==='anomaly'&&x.events.some(e=>e.kind!=='divergence'));
    }
    if(!choices[isolated]?.length)isolated='';
    const next=JSON.stringify([key,OrbitI18n.language,isolated,benchmark,bitcoin?.has_logo,
      entries.map(x=>[x.coin.id,x.coin.symbol,x.coin.name,x.coin.has_logo,x.usd,x.btc,x.metric,x.reversal,x.ring,x.events.map(e=>e.label)])]);
    if(signature===next)return;
    signature=next;
    const active=document.activeElement?.dataset.bubble,selected=document.activeElement?.dataset.isolate;
    const ref=$('bubbleBenchmark');
    ref.hidden=!bitcoin;
    if(bitcoin){
      ref.replaceChildren(coinImage(bitcoin),el('b','','BTC',false),el('span','',percent(benchmark)+' USD',false));
      ref.setAttribute('aria-label',t('Bitcoin benchmark')+' · '+percent(benchmark)+' USD');
    }
    const focus=$('bubbleFocus');
    const n=choices.opposite.length;
    focus.hidden=!n;
    if(n){
      const label=t(benchmark>0?'Up in USD, behind BTC':'Down in USD, ahead of BTC');
      focus.replaceChildren(el('b','',String(n),false),el('span','',label,false),
        el('span','bubble-action',isolated==='opposite'?'×':'⌖',false));
      action(focus,'opposite',n+' '+label);
    }
    const legend=$('bubbleKey');legend.replaceChildren();
    for(const [kind,title] of Object.entries(signals)){
      if(!choices[kind].length)continue;
      const b=button('','bubble-'+kind,toggle);
      b.dataset.isolate=kind;
      b.textContent=t(title)+' · '+choices[kind].length;
      action(b,kind,b.textContent);
      legend.append(b);
      if(kind===selected)b.focus({preventScroll:true});
    }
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
      if(items.length)group(titles[side],items);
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
  return {render,toggle,resize,weights,compare,reversals,pack};
})();
if(typeof module==='object'&&module.exports)module.exports=OrbitBubbles;
