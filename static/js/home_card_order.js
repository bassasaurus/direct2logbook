/* Browser-local Home layout. Only handles drag; normal links and scrolling stay native. */
document.addEventListener('DOMContentLoaded', () => {
  for (const area of document.querySelectorAll('[data-overview-order]')) {
    const cards = () => [...area.children].filter(node => node.dataset.overviewCard);
    const key = `d2l.home-card-order.${area.dataset.overviewOrder}`;
    const status = document.querySelector('[data-overview-order-status]');
    let drag;
    const apply = order => order.forEach(card => area.appendChild(card));
    const save = () => {
      try { localStorage.setItem(key, JSON.stringify(cards().map(card => card.dataset.overviewCard))); } catch { /* Storage may be unavailable. */ }
    };
    try {
      const order = JSON.parse(localStorage.getItem(key));
      if (Array.isArray(order)) {
        const current = cards(), byName = new Map(current.map(card => [card.dataset.overviewCard, card]));
        const names = [...new Set(order.filter(name => typeof name === 'string' && byName.has(name)))];
        apply([...names.map(name => byName.get(name)), ...current.filter(card => !names.includes(card.dataset.overviewCard))]);
      }
    } catch { /* Ignore unavailable or malformed saved layouts. */ }
    const move = (card, index) => {
      const order = cards().filter(item => item !== card);
      order.splice(Math.max(0, Math.min(index, order.length)), 0, card);
      apply(order);
    };
    const announce = card => {
      if (status) status.textContent = `${card.querySelector('[data-overview-drag]').getAttribute('aria-label').replace(/^Move /, '')}: position ${cards().indexOf(card) + 1} of ${cards().length}.`;
    };
    function finish(cancelled = false) {
      if (!drag) return;
      const current = drag; drag = undefined;
      if (cancelled) apply(current.original);
      else if (current.moved) { save(); announce(current.card); }
      current.card.classList.remove('overview-dragging');
      if (current.handle.hasPointerCapture?.(current.id)) current.handle.releasePointerCapture(current.id);
      current.handle.focus({preventScroll:true});
    }
    for (const card of cards()) {
      const handle = card.querySelector('[data-overview-drag]');
      if (!handle) continue;
      handle.addEventListener('keydown', event => {
        if (event.key === 'Escape' && drag) { event.preventDefault(); finish(true); return; }
        if (drag || !['ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
        event.preventDefault();
        const index = cards().indexOf(card);
        move(card, event.key === 'Home' ? 0 : event.key === 'End' ? cards().length - 1 : index + (['ArrowUp','ArrowLeft'].includes(event.key) ? -1 : 1));
        save(); announce(card); handle.focus({preventScroll:true});
      });
      handle.addEventListener('pointerdown', event => {
        if (event.isPrimary === false || event.button !== 0 || drag) return;
        drag = {card, handle, id:event.pointerId, x:event.clientX, y:event.clientY,
          original:cards(), slots:cards().map(item => {
            const rect = item.getBoundingClientRect();
            return {x:rect.x + window.scrollX, y:rect.y + window.scrollY, width:rect.width, height:rect.height};
          }), moved:false};
        handle.setPointerCapture(event.pointerId);
      });
      handle.addEventListener('pointermove', event => {
        if (!drag || drag.id !== event.pointerId) return;
        if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 6) return;
        event.preventDefault(); drag.moved = true; card.classList.add('overview-dragging');
        const x = event.clientX + window.scrollX, y = event.clientY + window.scrollY;
        let best = 0, distance = Infinity;
        drag.slots.forEach((slot, index) => {
          const dx = Math.max(slot.x - x, 0, x - slot.x - slot.width);
          const dy = Math.max(slot.y - y, 0, y - slot.y - slot.height);
          const next = dx * dx + dy * dy;
          if (next < distance) { distance = next; best = index; }
        });
        if (cards().indexOf(card) !== best) { move(card, best); handle.setPointerCapture(event.pointerId); }
        if (event.clientY < 60) window.scrollBy(0, -20);
        else if (event.clientY > window.innerHeight - 60) window.scrollBy(0, 20);
      });
      handle.addEventListener('pointerup', event => { if (drag?.id === event.pointerId) finish(); });
      handle.addEventListener('pointercancel', event => { if (drag?.id === event.pointerId) finish(true); });
      handle.addEventListener('lostpointercapture', event => { if (drag?.id === event.pointerId) finish(true); });
    }
  }
});
