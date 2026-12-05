/* Airport choices come only from the entered route. No automatic selection. */
(function(root) {
  const airports = route => [...new Set(String(route || '').toUpperCase().match(/[A-Z0-9]+/g) || [])];
  if (typeof module !== 'undefined') module.exports = {airports};
  if (typeof document === 'undefined') return;
  document.addEventListener('DOMContentLoaded', () => {
    const route=document.querySelector('input[name="route"]'), rows=document.querySelector('#approach_form tbody');
    if(!route || !rows) return;
    rows.addEventListener('input', event => {
      const field = event.target;
      if (field.matches('input[name$="-runway"]')) field.value = field.value.toUpperCase();
    });
    const update=()=>rows.querySelectorAll('select.approach-airport').forEach(select=>{
      const codes=airports(route.value), key=JSON.stringify(codes);
      if(select.dataset.routeOptions===key)return;
      const previous=select.value;
      select.replaceChildren(new Option('Airport', ''),...codes.map(code=>new Option(code,code)));
      select.value=codes.includes(previous)?previous:'';
      select.dataset.routeOptions=key;
      if(previous!==select.value)select.dispatchEvent(new Event('change',{bubbles:true}));
    });
    route.addEventListener('input',update);route.addEventListener('change',update);
    new MutationObserver(update).observe(rows,{childList:true});update();
  });
})(typeof window === 'undefined' ? globalThis : window);
