/* Keep refreshes and signing-status updates on the selected Training tab. */
document.addEventListener('DOMContentLoaded', () => {
  const tabs = document.querySelector('[aria-label="Training Sections"]');
  if (!tabs) return;
  tabs.addEventListener('shown.bs.tab', event => {
    const target = event.target.getAttribute('data-bs-target') || '';
    const name = target.replace(/^#training-/, '');
    if (!['catalog', 'endorsements', 'lessons', 'ground', 'simulators', 'certificates', 'cfi'].includes(name)) return;
    const url = new URL(window.location.href);
    url.searchParams.set('tab', name);
    window.history.replaceState(null, '', url);
  });
});

document.addEventListener('DOMContentLoaded', () => {
  document.querySelector('[aria-label="Instructor Record Types"]')?.addEventListener('shown.bs.tab', event => {
    const name = (event.target.getAttribute('data-bs-target') || '').replace(/^#given-/, '');
    if (!['endorsements','lessons','ground'].includes(name)) return;
    const url = new URL(window.location.href);
    url.searchParams.set('tab','cfi');url.searchParams.set('instructor_section',name);url.hash='';
    window.history.replaceState(null,'',url);
  });
});
