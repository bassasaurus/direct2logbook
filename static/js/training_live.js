/* Discover requests even on empty lists; Django owns membership and record status. */
document.addEventListener('DOMContentLoaded', () => {
  const root=document.querySelector('[data-training-live]');
  if(!root)return;
  const revisions=new Map();
  let timer,controller,busy=false,stopped=false,rerun=false,delay=5000;
  const active=()=>{
    for(const region of root.querySelectorAll('[data-training-live-section]')){
      if(region.closest('.tab-pane:not(.active)'))continue;
      return region;
    }
    return null;
  };
  const usable=()=>!stopped && !document.hidden && navigator.onLine!==false;
  async function poll(){
    clearTimeout(timer);
    if(busy || !usable())return;
    const region=active();if(!region)return;
    const section=region.dataset.trainingLiveSection;
    busy=true;controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),10000);
    try{
      const url=new URL(root.dataset.trainingLive,window.location.origin);url.searchParams.set('section',section);
      const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{Accept:'application/json'}});
      if(!response.ok)throw new Error('Training changes unavailable');
      const update=await response.json();
      if(!usable() || active()!==region)return;
      if(String(update.account_id)!==root.dataset.trainingAccount){stopped=true;return;}
      if(update.schema_version!==1 || update.section!==section || !/^[a-f0-9]{64}$/.test(update.revision || ''))throw new Error('Invalid training changes');
      if(revisions.get(section)!==update.revision){
        const editing=()=>region.querySelector('[data-cfi-result][data-dirty="true"]') ||
          (region.contains(document.activeElement) && document.activeElement?.matches('input,select,textarea'));
        if(editing())return;
        const html=await fetch(window.location.href,{credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{Accept:'text/html'}});
        if(!html.ok)throw new Error('Training list unavailable');
        const page=new DOMParser().parseFromString(await html.text(),'text/html');
        const account=page.querySelector('[data-training-live]');
        const updated=page.querySelector(`[data-training-live-section="${section}"]`);
        if(account?.dataset.trainingAccount!==root.dataset.trainingAccount){stopped=true;return;}
        if(!updated || !usable() || active()!==region || editing())return;
        const y=window.scrollY;
        if(!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches){
          const animations=[];
          for(const card of region.querySelectorAll?.('[data-signoff-card]') || []){
            const id=card.dataset.signoffCard;
            if(/^\d+$/.test(id) && !updated.querySelector(`[data-signoff-card="${id}"]`) && card.animate){
              animations.push(card.animate([{opacity:1},{opacity:0}],{delay:500,duration:200,fill:'none'}));
            }
          }
          await Promise.allSettled(animations.map(animation=>animation.finished));
          if(!usable() || active()!==region || editing())return;
        }
        region.replaceChildren(...updated.childNodes);
        window.scrollTo({top:y,behavior:'instant'});
        document.dispatchEvent(new Event('endorsement-records-updated'));
        revisions.set(section,update.revision);
      }
      delay=5000;
    }catch(error){if(error.name!=='AbortError')delay=Math.min(60000,delay*2);}
    finally{
      clearTimeout(timeout);busy=false;
      if(usable() && active()){timer=setTimeout(poll,rerun?0:delay);rerun=false;}
    }
  }
  function wake(){
    clearTimeout(timer);
    if(busy){rerun=true;controller?.abort();}else poll();
  }
  root.addEventListener('shown.bs.tab',wake);
  document.addEventListener('signoff-invitation-resent',wake);
  document.addEventListener('visibilitychange',()=>{clearTimeout(timer);if(!document.hidden)wake();else controller?.abort();});
  window.addEventListener('online',wake);
  window.addEventListener('offline',()=>{clearTimeout(timer);controller?.abort();});
  window.addEventListener('pageshow',event=>{if(event.persisted){stopped=false;wake();}});
  window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(timer);controller?.abort();});
  poll();
});
