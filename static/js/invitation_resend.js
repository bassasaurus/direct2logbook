document.addEventListener('DOMContentLoaded',()=>{
  function setup(){
  document.querySelectorAll('form[data-invitation-resend]').forEach(form=>{
    if(form.dataset.resendBound)return;
    form.dataset.resendBound='true';
    let timer,animation;
    form.addEventListener('submit',async event=>{
      event.preventDefault();
      const button=form.querySelector('button');
      if(button.disabled)return;
      const feedback=form.closest('[data-signoff-card]').querySelector('[data-resend-feedback]');
      clearTimeout(timer);animation?.cancel();feedback.hidden=true;
      button.disabled=true;
      const controller=new AbortController();
      const timeout=setTimeout(()=>controller.abort(),10000);
      try {
        const response=await fetch(form.action,{method:'POST',credentials:'same-origin',
          headers:{Accept:'application/json'},body:new FormData(form),signal:controller.signal});
        const result=await response.json();
        feedback.textContent=result.message;feedback.className='small mb-0 text-end w-100 '+(response.ok?'text-success':'text-danger');
        feedback.hidden=false;
        if(response.ok) {
          const card = form.closest('[data-signoff-card]');
          document.dispatchEvent(new CustomEvent('signoff-invitation-resent', {detail: {id: Number(card.dataset.signoffCard)}}));
        }
        if(response.ok)timer=setTimeout(()=>{
          if(feedback.animate && !window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) {
            animation=feedback.animate([{opacity:1},{opacity:0}],{duration:200});
            animation.finished.then(()=>{feedback.hidden=true;},()=>{});
          } else feedback.hidden=true;
        },750);
      } catch {
        feedback.textContent='Could not resend. Try again.';feedback.className='small mb-0 text-end w-100 text-danger';feedback.hidden=false;
      } finally {clearTimeout(timeout);button.disabled=false;}
    });
  });
  }
  setup();
  document.addEventListener('endorsement-records-updated',setup);
});
