/* Keep the real header aligned with the table and below the fixed navbar. */
(function () {
  'use strict';
  function headerShift(headerTop, tableBottom, headerHeight, pinnedTop) {
    return Math.max(0, Math.min(pinnedTop - headerTop, tableBottom - headerTop - headerHeight));
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {headerShift};
    return;
  }
  function initialize() {
    const table = document.getElementById('logbook');
    if (!table || !table.tHead) return;
    const scroller = table.closest('.table-responsive');
    const navbar = document.querySelector('.navbar.fixed-top');
    let queued = false;
    function update() {
      queued = false;
      const head = table.tHead.getBoundingClientRect();
      const bounds = table.getBoundingClientRect();
      const pinnedTop = Math.max(0, navbar ? navbar.getBoundingClientRect().bottom : 0,
        scroller ? scroller.getBoundingClientRect().top : 0);
      const shift = headerShift(head.top, bounds.bottom, head.height, pinnedTop);
      table.style.setProperty('--logbook-header-shift', `${shift}px`);
    }
    function schedule() {
      if (queued) return;
      queued = true;
      window.requestAnimationFrame(update);
    }
    window.addEventListener('scroll', schedule, {passive: true});
    window.addEventListener('resize', schedule);
    window.addEventListener('load', schedule);
    if (scroller) scroller.addEventListener('scroll', schedule, {passive: true});
    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(schedule);
      observer.observe(table);
      if (navbar) observer.observe(navbar);
      if (scroller) observer.observe(scroller);
    }
    update();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initialize);
  else initialize();
}());
