/* Keep refreshes and signing-status updates on the selected Training tab. */
document.addEventListener('DOMContentLoaded', () => {
  const tabs = document.querySelector('[aria-label="Training Sections"]');
  if (!tabs) return;
  tabs.addEventListener('shown.bs.tab', event => {
    const target = event.target.getAttribute('data-bs-target') || '';
    const name = target.replace(/^#training-/, '');
    if (!['endorsements', 'lessons', 'ground', 'certificates', 'cfi'].includes(name)) return;
    const url = new URL(window.location.href);
    url.searchParams.set('tab', name);
    window.history.replaceState(null, '', url);
  });
});
