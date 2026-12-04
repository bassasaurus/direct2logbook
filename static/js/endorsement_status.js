/* Keep later rescission/expiry changes visible after the signing card is gone. */
document.addEventListener('DOMContentLoaded', () => {
  if (document.querySelector('[data-training-live]')?.dataset?.trainingLive) return;
  for (const region of document.querySelectorAll('[data-endorsement-status-url]')) {
  let timer, busy = false, stopped = false, controller;
  async function poll() {
    clearTimeout(timer);
    if (busy || stopped || document.hidden) return;
    busy = true;
    controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      if (navigator.onLine === false) return;
      const rows = [...region.querySelectorAll('[data-endorsement-id]')];
      if (!rows.length) return;
      const url = new URL(region.dataset.endorsementStatusUrl, window.location.origin);
      rows.forEach(row => url.searchParams.append('id', row.dataset.endorsementId));
      const response = await fetch(url, {credentials:'same-origin', cache:'no-store', signal:controller.signal});
      if (!response.ok) return;
      const result = await response.json();
      const states = new Map(result.endorsements.map(item => [String(item.id), item.state]));
      if (!rows.some(row => states.get(row.dataset.endorsementId) !== row.dataset.endorsementState)) return;
      const html = await fetch(window.location.href, {credentials:'same-origin', cache:'no-store', signal:controller.signal});
      if (!html.ok) return;
      const updated = new DOMParser().parseFromString(await html.text(), 'text/html').querySelector(region.id ? `#${region.id}` : '[data-signoff-records]');
      if (updated && !region.querySelector?.('[data-cfi-result][data-dirty="true"]')) {
        region.replaceChildren(...updated.childNodes);
        document.dispatchEvent?.(new Event('endorsement-records-updated'));
      }
    } catch { /* Retry silently; leave the existing list usable. */ }
    finally { clearTimeout(timeout); busy = false; if (!stopped && !document.hidden) timer = setTimeout(poll, 5000); }
  }
  document.addEventListener('visibilitychange', () => { clearTimeout(timer); if (!document.hidden) poll(); });
  window.addEventListener('online', poll);
  window.addEventListener('pageshow', event => { if (event.persisted) { stopped = false; poll(); } });
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); controller?.abort(); });
  poll();
  }
});
