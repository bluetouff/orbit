'use strict';
// The landing page always uses 24h USD, independently of saved app filters.
const OrbitLanding=(()=>{
  const normalize=text=>text.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase().trim();

  const screens={
    bubbles:['Bubbles','Assets grouped by performance on either side of bitcoin.'],
    map:['Map','Green and red tiles with Orbit signal badges.'],
    replay:['Replay','Hourly replay controls and archived bubbles.'],
    rotation:['BTC rotations · 7D','Recoveries and slowdowns in the watchlist and the market.'],
    asset:['Asset signals','A divergence on Injective’s signal panel.'],
    radar:['Orbit Radar','Sector rankings against bitcoin.'],
    journal:['Signal results','Measured and pending results after 24 hours.'],
    sentiment:['Market sentiment','Bluesky coverage, Bitcoin sentiment and CoinGecko votes.'],
    settings:['Watchlist settings','Watchlist export and import controls.']
  };
  function preview(control){
    const key=control.dataset.shot,lang=OrbitI18n.language;
    if(control.dataset.langShot===lang||!Object.hasOwn(screens,key))return;
    const [label,description]=screens[key];
    const image=el('img','shot-image');
    image.alt=t(description);image.loading='lazy';image.decoding='async';
    image.src=new URL('screens/'+key+'-'+lang+'.webp',ASSET_BASE).href;
    const enlarge=el('span','enlarge');
    enlarge.append(icon('maximize'),el('span','','Enlarge'));
    control.setAttribute('aria-label',t('Enlarge · {view}',{view:t(label)}));
    control.dataset.langShot=lang;
    control.replaceChildren(image,enlarge);
  }
  function installPreviews(){
    const zoom=$('shotZoom'),magnify=$('shotMagnify'),image=zoom.querySelector('img'),frame=zoom.parentElement;
    function setZoom(enlarge,x=.5,y=.5){
      for(const control of [zoom,magnify])control.setAttribute('aria-pressed',String(enlarge));
      frame.scrollLeft=enlarge?frame.scrollWidth*x-frame.clientWidth/2:0;
      frame.scrollTop=enlarge?frame.scrollHeight*y-frame.clientHeight/2:0;
    }
    function toggleZoom(event){
      const enlarge=zoom.getAttribute('aria-pressed')!=='true';
      if(enlarge&&event.currentTarget===zoom&&event.detail){
        const rect=image.getBoundingClientRect();
        setZoom(true,(event.clientX-rect.left)/rect.width,(event.clientY-rect.top)/rect.height);
      }else setZoom(enlarge);
    }
    zoom.addEventListener('click',toggleZoom);
    magnify.addEventListener('click',toggleZoom);
    for(const control of document.querySelectorAll('[data-shot]')){
      const answer=control.closest('details');
      if(answer)answer.addEventListener('toggle',()=>{if(answer.open)preview(control);});
      control.addEventListener('click',()=>{
        const thumb=control.querySelector('.shot-image');
        if(!thumb)return;
        $('shotTitle').textContent=t(screens[control.dataset.shot][0]);
        image.src=thumb.src;image.alt=thumb.alt;
        setZoom(false);
        openDialog('shotDialog');
      });
    }
  }
  function filterFaq(topic,reset=false){
    const search=$('faqSearch');
    if(reset)search.value='';
    const query=normalize(search.value);
    let count=0;
    topic??=$('faqTopics').querySelector('[aria-pressed=true]').dataset.topic;
    for(const b of $('faqTopics').children)b.setAttribute('aria-pressed',String(b.dataset.topic===topic));
    for(const item of $('faqAnswers').querySelectorAll('details')){
      const text=item.querySelector('summary').textContent+' '+item.querySelector('p').textContent;
      item.hidden=(topic!=='0'&&item.dataset.section!==topic)||!normalize(text).includes(query);
      item.open=!item.hidden&&count===0;
      if(!item.hidden)count++;
    }
    $('faqEmpty').hidden=count>0;
  }
  function install(){
    installPreviews();
    for(const control of document.querySelectorAll('[data-explore]')){
      control.addEventListener('click',()=>explore(false,control.dataset.explore));
    }
    $('faqSearch').addEventListener('input',()=>filterFaq());
    for(const b of $('faqTopics').children)b.addEventListener('click',()=>filterFaq(b.dataset.topic,true));
    $('faqEmpty').querySelector('button').addEventListener('click',()=>{
      filterFaq('0',true);$('faqSearch').focus();
    });
    document.addEventListener('orbit:language',()=>filterFaq('0',true));
    $('faqBtc').addEventListener('click',()=>openAsset('bitcoin'));
    $('atlasRotation').addEventListener('click',()=>{state.settings={...state.settings,reference:'all'};explore(false);showAnalysis('rotation');});
    $('atlasReplay').addEventListener('click',()=>explore(true));
    $('exploreMarket').addEventListener('click',()=>explore(false));
    $('openSpreads').addEventListener('click',()=>showAnalysis('spreads'));
    $('pulseDivergence').addEventListener('click',()=>showAnalysis('divergences'));
    OrbitPulse.install();
  }
  function explore(replay,layout='bubbles'){
    state.onboarding=false;state.picking=false;state.view='market';
    state.settings={...state.settings,layout,tf:'24h',filter:'all',base:'USD',metric:'perf',signalsOpen:false};
    render();$('shell').scrollTop=0;window.scrollTo(0,0);
    const mode=document.querySelector('[data-bmode=replay]');
    if(replay&&!mode.disabled){mode.click();$('replaySeek').focus();}
    else document.querySelector('[data-view=market]').focus();
  }
  function update(faq){
    const shown=faq?'#faqAnswers details[open] [data-shot]':'#homeIntro [data-shot]';
    document.querySelectorAll(shown).forEach(preview);
    const ready=!state.error&&C.sourceState(state.snapshot,'coingecko_markets').usable;
    const bitcoin=byId('bitcoin'),btc=ready&&bitcoin?currentReturn(bitcoin,'24h'):null;
    if(faq){
      document.title=t('Understanding Orbit')+' · FAQ';
      $('faqBtc').hidden=!Number.isFinite(btc);
      $('faqBtc').textContent='BTC  '+pct(btc)+' USD · 24H ↗';
      return;
    }
    OrbitPulse.update(ready,btc);
  }
  return {install,update};
})();
