document.addEventListener('change', (event) => {
  if (!event.target.matches('[data-progress-test]')) return;
  const form = event.target.closest('[data-progress-completion]');
  form.querySelector('button[type="submit"]').value = event.target.checked ? 'complete' : 'clear';
  form.requestSubmit();
});
/* Keep completion changes in place; Django remains responsible for progress. */
document.addEventListener('submit', async (event) => {
  const form = event.target.closest('[data-progress-completion]');
  if (!form) return;
  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  if (form.dataset.saving === 'true') return;
  const checkbox = form.querySelector('[data-progress-test]');
  const row = form.closest('[data-progress-requirement]');
  const error = form.querySelector('[data-progress-error]');
  const body = new FormData(form);
  body.set('action', button.value);
  button.disabled = true;
  if (checkbox) checkbox.disabled = true;
  form.dataset.saving = 'true';
  error.hidden = true;
  form.setAttribute('aria-busy', 'true');
  try {
    const response = await fetch(form.getAttribute('action'), {
      method: 'POST', body, credentials: 'same-origin', redirect: 'error',
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) throw new Error('Save failed');
    const result = await response.json();
    if (result.requirement !== row.dataset.progressRequirement) throw new Error('Mismatched requirement');
    // Parse table markup in its proper context; a standalone <tr> is discarded
    // by HTML document parsing, which previously left a saved change undisplayed.
    const table = document.createElement('table');
    table.innerHTML = `<tbody>${result.html}</tbody>`;
    const updated = table.querySelector('[data-progress-requirement]');
    if (!updated) throw new Error('Updated requirement unavailable');
    const top = row.getBoundingClientRect().top;
    // Retain the row's space when clearing the completion-date line, including
    // near the bottom of the page where the browser otherwise clamps scrolling.
    updated.style.height = `${row.getBoundingClientRect().height}px`;
    row.replaceWith(updated);
    const certificate = row.dataset.progressRequirement.split(':', 1)[0];
    if (result.certificate === certificate && typeof result.complete === 'boolean') {
      const checkmark = document.querySelector(`[data-certificate-complete="${certificate}"]`);
      if (checkmark) checkmark.hidden = !result.complete;
    }
    const nextButton = updated.querySelector('[data-progress-test]') || updated.querySelector('button[type="submit"]');
    if (nextButton) nextButton.focus({ preventScroll: true });
    window.scrollBy({ top: updated.getBoundingClientRect().top - top, behavior: 'instant' });
  } catch (_error) {
    error.textContent = 'Unable to confirm the update. Please try again.';
    error.hidden = false;
    button.disabled = false;
    if (checkbox) { checkbox.disabled = false; checkbox.checked = checkbox.defaultChecked; }
    delete form.dataset.saving;
    form.removeAttribute('aria-busy');
  }
});
