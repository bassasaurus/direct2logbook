// Reuse the real Django forms inside a same-origin modal. Parent inputs stay intact.
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('related-record-modal');
  if (!root || !window.bootstrap) return;
  const frame = root.querySelector('iframe'), title = root.querySelector('.modal-title');
  let sourceForm, resizeObserver;
  frame.addEventListener('load', () => {
    resizeObserver?.disconnect();
    const content=frame.contentDocument?.querySelector('.page-content-surface');
    if (!content) return;
    const resize=()=>{frame.style.height=`${Math.min(Math.max(content.getBoundingClientRect().bottom+24,180),window.innerHeight*.74)}px`;};
    resize();
    resizeObserver=new ResizeObserver(resize);resizeObserver.observe(content);
  });
  const modal = window.bootstrap.Modal.getOrCreateInstance(root);
  document.addEventListener('click', event => {
    const link = event.target.closest('a[href]');
    if (!link || !link.closest('form') || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button) return;
    const url = new URL(link.href, window.location.href);
    if (url.origin !== window.location.origin || ![root.dataset.aircraftUrl,root.dataset.tailnumberUrl].includes(url.pathname)) return;
    event.preventDefault();
    sourceForm = link.closest('form');
    const tail = url.pathname === root.dataset.tailnumberUrl;
    title.textContent = tail ? 'New Tailnumber' : 'New Aircraft';
    frame.title = title.textContent;
    url.searchParams.set('record_modal','1');
    const aircraft = sourceForm.elements.aircraft_type || sourceForm.elements.aircraft;
    if (tail && aircraft?.value) url.searchParams.set('aircraft',aircraft.value);
    frame.src = url.href;
    modal.show();
  });
  function select(control, id, label) {
    if (!control) return;
    let option = Array.from(control.options).find(item=>item.value===String(id));
    if (!option) {option=new Option(label,String(id));control.add(option);}
    control.value=String(id);
    if (window.jQuery) window.jQuery(control).trigger('change');
    control.dispatchEvent(new Event('change',{bubbles:true}));
  }
  window.addEventListener('message', event => {
    if (event.origin !== window.location.origin || event.source !== frame.contentWindow || event.data?.type !== 'd2l:record-created' || !sourceForm) return;
    const record=event.data.record;
    if (!record || !Number.isSafeInteger(record.id) || record.id<=0 || typeof record.label!=='string') return;
    const aircraft=sourceForm.elements.aircraft_type || sourceForm.elements.aircraft;
    if (record.kind==='aircraft') select(aircraft,record.id,record.label);
    else if (record.kind==='tailnumber') {
      if (aircraft && String(record.aircraft)!==aircraft.value) select(aircraft,record.aircraft,record.aircraft_label);
      select(sourceForm.elements.registration,record.id,record.label);
    } else return;
    sourceForm.dispatchEvent(new Event('input',{bubbles:true}));
    modal.hide();
  });
  root.addEventListener('hidden.bs.modal',()=>{resizeObserver?.disconnect();frame.removeAttribute('src');frame.style.height='';sourceForm=null;});
});
