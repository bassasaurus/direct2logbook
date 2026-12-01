/* Browser-local Home layout. Only handles drag; normal links and scrolling stay native. */
document.addEventListener('DOMContentLoaded', () => {
  for (const area of document.querySelectorAll('[data-overview-order]')) {
    const cards = () => [...area.children].filter(node => node.dataset.overviewCard);
    const key = `d2l.home-card-order.${area.dataset.overviewOrder}`;
    const status = document.querySelector('[data-overview-order-status]');
    let drag, suppressClickUntil = 0;
    area.addEventListener('click', event => {
      if (Date.now() < suppressClickUntil) { event.preventDefault(); event.stopImmediatePropagation(); }
    }, true);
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
      if (current.moved) {
        current.section.style.cssText = current.sectionStyle;
        current.card.style.cssText = current.cardStyle;
        suppressClickUntil = Date.now() + 250;
        current.handle.focus({preventScroll:true});
      }
      if (current.capture.hasPointerCapture?.(current.id)) current.capture.releasePointerCapture(current.id);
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
      card.addEventListener('pointerdown', event => {
        if (event.isPrimary === false || event.button !== 0 || drag) return;
        const fromHandle = event.target.closest('[data-overview-drag]');
        const heading = event.target.closest('.overview-heading-row, .overview-summary-heading');
        if (!fromHandle && event.target.closest('a, input, select, textarea, summary, nav, table, [role="tab"]')) return;
        if (!fromHandle && event.target.closest('button') && !event.target.closest('.overview-toggle')) return;
        if (!fromHandle && event.pointerType === 'touch' && !heading) return;
        const section = card.firstElementChild, rect = section.getBoundingClientRect();
        const capture = event.target.closest('button') || card;
        drag = {card, handle, section, capture, sectionStyle:section.style.cssText, cardStyle:card.style.cssText, rect,
          id:event.pointerId, x:event.clientX, y:event.clientY,
          original:cards(), slots:cards().map(item => {
            const rect = item.getBoundingClientRect();
            return {x:rect.x + window.scrollX, y:rect.y + window.scrollY, width:rect.width, height:rect.height};
          }), moved:false};
        capture.setPointerCapture(event.pointerId);
      });
      card.addEventListener('pointermove', event => {
        if (!drag || drag.id !== event.pointerId) return;
        if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 6) return;
        event.preventDefault();
        if (!drag.moved) {
          drag.moved = true; card.classList.add('overview-dragging');
          card.style.minHeight = `${drag.rect.height}px`;
          Object.assign(drag.section.style, {position:'fixed', left:'0', top:'0', margin:'0',
            width:`${drag.rect.width}px`, maxHeight:`${window.innerHeight * .65}px`, overflow:'hidden',
            zIndex:'2000', pointerEvents:'none'});
        }
        drag.section.style.transform = `translate(${event.clientX - drag.x + drag.rect.x}px, ${event.clientY - drag.y + drag.rect.y}px)`;
        const x = event.clientX + window.scrollX, y = event.clientY + window.scrollY;
        let best = 0, distance = Infinity;
        drag.slots.forEach((slot, index) => {
          const dx = Math.max(slot.x - x, 0, x - slot.x - slot.width);
          const dy = Math.max(slot.y - y, 0, y - slot.y - slot.height);
          const next = dx * dx + dy * dy;
          if (next < distance) { distance = next; best = index; }
        });
        if (cards().indexOf(card) !== best) { move(card, best); drag.capture.setPointerCapture(event.pointerId); }
        if (event.clientY < 60) window.scrollBy(0, -20);
        else if (event.clientY > window.innerHeight - 60) window.scrollBy(0, 20);
      });
      card.addEventListener('pointerup', event => { if (drag?.id === event.pointerId) finish(); });
      card.addEventListener('pointercancel', event => { if (drag?.id === event.pointerId) finish(true); });
      card.addEventListener('lostpointercapture', event => { if (drag?.id === event.pointerId) finish(true); });
    }
  }
});
