/* Check the same Django form used by Continue, without saving the batch. */
(function () {
  const form = document.getElementById('csv-mapping-form');
  const button = form?.querySelector('[data-mapping-continue]');
  if (!button) return;
  const feedback = new Map();
  let validationFailed = false;
  const requestFeedback = document.createElement('div');
  requestFeedback.className = 'text-danger small mt-2';
  requestFeedback.hidden = true;
  requestFeedback.setAttribute('role', 'alert');
  button.insertAdjacentElement('afterend', requestFeedback);
  function fieldFeedback(field) {
    if (!feedback.has(field)) {
      const message = document.createElement('div');
      message.id = field.id + '-mapping-feedback';
      message.className = 'text-danger small mt-1';
      message.hidden = true;
      message.setAttribute('aria-live', 'polite');
      (field.closest('.form-check') || field).insertAdjacentElement('afterend', message);
      const described = (field.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
      if (!described.includes(message.id)) described.push(message.id);
      field.setAttribute('aria-describedby', described.join(' '));
      feedback.set(field, message);
    }
    return feedback.get(field);
  }
  let generation = 0, timer, controller;
  function schedule(event) {
    // A previous server error no longer describes an edited value. Clear it
    // immediately, even if the next request cannot reach the server.
    const edited = event?.target;
    if (edited?.setCustomValidity && edited !== button) {
      edited.setCustomValidity('');
      edited.removeAttribute('aria-invalid');
      const message = feedback.get(edited);
      if (message) message.hidden = true;
      (edited.closest('.form-check') || edited.parentElement)?.querySelectorAll('[data-server-field-feedback]')
        .forEach(node => {node.hidden = true;});
    }
    requestFeedback.hidden = true;
    const current = ++generation;
    clearTimeout(timer);
    controller?.abort();
    button.disabled = true;
    validationFailed = false;
    button.textContent = 'Checking…';
    button.setAttribute('aria-busy', 'true');
    timer = setTimeout(async function () {
      controller = new AbortController();
      try {
        const body = new FormData(form);
        body.set('validate_only', '1');
        const response = await fetch(form.action, {method: 'POST', body, credentials: 'same-origin',
          signal: controller.signal, headers: {'Accept': 'application/json'}});
        if (response.status === 410) throw new Error('This preview has expired. Choose the file again.');
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json'))
          throw new Error('Could not check the form. Retry Check.');
        const result = await response.json();
        if (current !== generation) return;
        button.formNoValidate = false;
        button.disabled = result.valid !== true;
        button.textContent = 'Continue';
        button.removeAttribute('aria-busy');
        form.querySelectorAll('[data-server-field-feedback]').forEach(node => {node.hidden = true;});
        const registryError = form.querySelector('[data-registry-error]');
        if (registryError) registryError.textContent = [...new Set((result.errors.map_1 || []).map(error => error.message))].join(' ');
        for (const [name, required] of Object.entries(result.mapping_requirements || {})) {
          const select = form.elements.namedItem(name);
          if (select) {
            select.required = required;
            const label = select.closest('[data-mapping-row]')?.querySelector('[data-required-label]');
            if (label) label.hidden = !required;
          }
        }
        for (const field of form.elements) {
          if (!field.setCustomValidity || !field.name || field.type === 'hidden') continue;
          const errors = result.errors[field.name] || [];
          const text = [...new Set(errors.map(error => error.message))].join(' ');
          field.setCustomValidity(text);
          const message = fieldFeedback(field);
          message.textContent = text;
          message.hidden = !text;
          if (text) {
            const details = field.closest('details');
            if (details) details.open = true;
          }
          if (errors.length) field.setAttribute('aria-invalid', 'true');
          else field.removeAttribute('aria-invalid');
        }
        const historyError = form.querySelector('[data-role-history-error]');
        if (historyError) historyError.textContent = (result.errors.role_history || []).map(error => error.message).join(' ');
        const historyPreview = form.querySelector('[data-role-history-preview]');
        if (historyPreview) {
          const periods = result.role_history_preview || [];
          historyPreview.hidden = !periods.length;
          const body = historyPreview.querySelector('tbody'); body.replaceChildren();
          for (const period of periods) {
            const row = document.createElement('tr');
            for (const value of [`${period.start} – ${period.end}`, period.role.toUpperCase(), period.flights, period.assigned, period.preserved, period.flagged]) {
              const cell = document.createElement('td'); cell.textContent = String(value); row.appendChild(cell);
            }
            body.appendChild(row);
          }
        }
        const year = form.querySelector('[data-year-confirmation]');
        if (year) year.hidden = !result.year_required;
        const checks = result.block_checks || [];
        const comparison = form.querySelector('[data-live-block-checks]');
        const rows = form.querySelector('[data-block-check-rows]');
        if (comparison && rows) {
          comparison.hidden = !checks.length;
          rows.replaceChildren();
          for (const check of checks.slice(0, 20)) {
            const row = document.createElement('tr');
            for (const value of [check.line, check.out, check.arrival, check.selected ?? '—', check.calculated ?? '—',
              check.error || (check.difference ? 'Duration differs' : check.from_blocks ? 'Calculated' : 'Matches')]) {
              const cell = document.createElement('td'); cell.textContent = String(value); row.appendChild(cell);
            }
            rows.appendChild(row);
          }
          const count = form.querySelector('[data-block-check-count]');
          if (count) {count.hidden = !checks.length; count.textContent = `Showing ${Math.min(20, checks.length)} of ${checks.length} block-time checks.`;}
        }
      } catch (error) {
        if (current !== generation || error.name === 'AbortError') return;
        validationFailed = true;
        button.disabled = false;
        button.textContent = 'Retry Check';
        // Native constraint validation must not block a validation retry.
        button.formNoValidate = true;
        requestFeedback.textContent = error.message;
        requestFeedback.hidden = false;
        button.removeAttribute('aria-busy');
      }
    }, 200);
  }
  form.addEventListener('input', schedule);
  form.addEventListener('change', schedule);
  form.addEventListener('submit', function (event) {
    if (event.submitter?.name === 'lookup_aircraft') return;
    if (validationFailed) { event.preventDefault(); schedule(); }
    else if (button.disabled) event.preventDefault();
  });
  window.addEventListener('pageshow', schedule);
  schedule();
})();
