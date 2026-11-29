/* Account-owned signing receipts. No signature data or private signing URLs. */
document.addEventListener('DOMContentLoaded', () => {
  const region = document.querySelector('[data-signoff-updates]');
  if (!region) return;
  const pending = new Map([...region.querySelectorAll('[data-signoff-card]')]
    .map(card => [Number(card.dataset.signoffCard), card]));
  let timer, controller, busy = false, delay = 5000, stopped = false;
  async function poll() {
    clearTimeout(timer);
    if (busy || stopped || document.hidden || !pending.size) return;
    if (navigator.onLine === false) { timer = setTimeout(poll, 10000); return; }
    busy = true;
    controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const url = new URL(region.dataset.signoffUpdates, window.location.origin);
      for (const id of pending.keys()) url.searchParams.append('id', id);
      const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store',
        headers: {Accept: 'application/json'}, signal: controller.signal});
      if (!response.ok) throw new Error('Status unavailable');
      const result = await response.json();
      for (const receipt of result.invitations) {
        const card = pending.get(receipt.id);
        if (!card || receipt.state === 'pending') continue;
        const status = card.querySelector('[data-signoff-status]');
        status.textContent = {signed: 'Signed', cancelled: 'Invitation Cancelled',
          expired: 'Invitation Expired', unavailable: 'Invitation Needs Review'}[receipt.state] || 'Invitation Needs Review';
        card.querySelector('[data-signoff-pending-actions]').hidden = true;
        if (receipt.state === 'signed' && receipt.url) {
          const link = card.querySelector('[data-signoff-open]');
          link.href = receipt.url; link.hidden = false; status.classList.add('text-success');
        }
        pending.delete(receipt.id);
      }
      delay = 5000;
    } catch { delay = Math.min(delay * 2, 30000); }
    finally {
      clearTimeout(timeout); busy = false;
      if (!stopped && !document.hidden && pending.size) timer = setTimeout(poll, delay);
    }
  }
  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer);
    if (!document.hidden) poll();
  });
  window.addEventListener('online', poll);
  window.addEventListener('pageshow', event => {if (event.persisted) {stopped = false; poll();}});
  window.addEventListener('pagehide', () => {stopped = true; clearTimeout(timer); controller?.abort();});
  poll();
});
