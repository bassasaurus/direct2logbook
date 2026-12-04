/* Account-owned signing receipts. No signature data or private signing URLs. */
document.addEventListener('DOMContentLoaded', () => {
  if (document.querySelector('[data-training-live]')?.dataset?.trainingLive) return;
  for (const region of document.querySelectorAll('[data-signoff-updates]')) {
  const pending = new Map([...region.querySelectorAll('[data-signoff-card]')]
    .map(card => [Number(card.dataset.signoffCard), card]));
  let timer, controller, busy = false, delay = 5000, stopped = false;
  async function refreshRecords() {
    const selector = region.dataset.signoffRecordsTarget || '[data-signoff-records]';
    const current = document.querySelector(selector);
    if (!current || current.querySelector?.('[data-cfi-result][data-dirty="true"]')) return false;
    try {
      const response = await fetch(window.location.href, {credentials: 'same-origin', cache: 'no-store',
        headers: {Accept: 'text/html'}, signal: controller.signal});
      if (!response.ok) return false;
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const updated = page.querySelector(selector);
      if (!updated) return false;
      current.replaceChildren(...updated.childNodes);
      for (const selector of ['.detail-record-actions', '[data-flight-index]', '[data-flight-lesson-action]']) {
        const current = document.querySelector(selector), updated = page.querySelector(selector);
        if (current?.replaceChildren && updated) current.replaceChildren(...updated.childNodes);
      }
      document.dispatchEvent?.(new Event('endorsement-records-updated'));
      return true;
    } catch { return false; }
  }
  function removeSignedCard(card) {
    if (!card.animate || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) {
      setTimeout(()=>card.remove(),500); return;
    }
    const animation=card.animate([{opacity:1},{opacity:0}], {delay:500, duration:200, fill:'forwards'});
    animation.finished.then(()=>card.remove(),()=>card.remove());
  }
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
      const signed = [];
      let statusChanged = false;
      for (const receipt of result.invitations) {
        const card = pending.get(receipt.id);
        if (!card || receipt.state === 'pending') continue;
        const status = card.querySelector('[data-signoff-status]');
        status.textContent = {signed: 'Signed', cancelled: 'Invitation Cancelled',
          expired: 'Invitation Expired', unavailable: 'Invitation Needs Review'}[receipt.state] || 'Invitation Needs Review';
        card.querySelector('[data-signoff-pending-actions]').hidden = receipt.state !== 'expired';
        if (receipt.state === 'signed' && receipt.url) {
          const link = card.querySelector('[data-signoff-open]');
          link.href = receipt.url; link.hidden = false; status.classList.add('text-success');
          signed.push([receipt.id, card]);
          continue;
        }
        pending.delete(receipt.id);
        statusChanged = true;
      }
      if ((signed.length || statusChanged) && await refreshRecords()) {
        for (const [id, card] of signed) { removeSignedCard(card); pending.delete(id); }
      }
      delay = 5000;
    } catch { delay = Math.min(delay * 2, 30000); }
    finally {
      clearTimeout(timeout); busy = false;
      if (!stopped && !document.hidden && pending.size) timer = setTimeout(poll, delay);
    }
  }
  document.addEventListener('signoff-invitation-resent', event => {
    const card = region.querySelectorAll('[data-signoff-card]');
    for (const item of card) {
      if (Number(item.dataset.signoffCard) === event.detail.id) {
        pending.set(event.detail.id, item);
        item.querySelector('[data-signoff-status]').textContent = 'Awaiting Instructor Signature';
        item.querySelector('[data-signoff-pending-actions]').hidden = false;
        poll();
      }
    }
  });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer);
    if (!document.hidden) poll();
  });
  window.addEventListener('online', poll);
  window.addEventListener('pageshow', event => {if (event.persisted) {stopped = false; poll();}});
  window.addEventListener('pagehide', () => {stopped = true; clearTimeout(timer); controller?.abort();});
  poll();
  }
});
