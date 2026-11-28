(function(root) {
  'use strict';
  function hasMore(list) {
    return list.scrollHeight - list.clientHeight - list.scrollTop > 3;
  }
  function setup(shell) {
    const list=shell.querySelector('.endorsement-catalog-nav');
    const button=shell.querySelector('.endorsement-catalog-more');
    if(!list || !button)return;
    const update=()=>{button.hidden=!hasMore(list);};
    list.addEventListener('scroll',update,{passive:true});
    list.addEventListener('toggle',update,true);
    root.addEventListener('resize',update);
    if(root.ResizeObserver)new root.ResizeObserver(update).observe(list);
    button.addEventListener('click',()=>list.scrollBy({top:Math.max(100,list.clientHeight*.7),behavior:'smooth'}));
    root.document.fonts?.ready.then(update);
    update();
  }
  if(typeof module!=='undefined' && module.exports){module.exports={hasMore,setup};return;}
  root.document.addEventListener('DOMContentLoaded',()=>root.document.querySelectorAll('.endorsement-catalog-shell').forEach(setup));
})(typeof window==='undefined'?globalThis:window);
