(function () {
  const form = document.getElementById('csv-mapping-form');
  const mode = form?.querySelector('[data-mapping-target="aircraft"]');
  const panel = form?.querySelector('[data-registry-panel]');
  if (!mode) return;
  function update() {
    if (!panel) return;
    const active = mode.value === 'registry';
    panel.hidden = !active;
    for (const field of panel.querySelectorAll('input,select')) field.disabled = !active;
    for (const row of form.querySelectorAll('[data-registry-row]')) {
      const excluded = row.querySelector('[data-registry-exclude]');
      if (excluded?.checked && active) {
        for (const field of row.querySelectorAll('input,select')) {
          if (field !== excluded) field.disabled = true;
        }
      }
    }
  }
  mode.addEventListener('change', update);
  for (const row of form.querySelectorAll('[data-registry-row]')) {
    const confirmed = row.querySelector('input[type="checkbox"]');
    const reference = row.querySelector('select');
    const aircraftType = row.querySelector('input[type="text"]');
    const excluded = row.querySelector('[data-registry-exclude]');
    excluded?.addEventListener('change', () => {confirmed.checked = false; update();});
    reference.addEventListener('change', () => {
      aircraftType.value = reference.selectedOptions[0]?.dataset.aircraftType || '';
      aircraftType.dispatchEvent(new Event('input', {bubbles: true}));
    });
    for (const field of row.querySelectorAll('select,input[type="text"]')) {
      field.addEventListener('input', () => {confirmed.checked = false;});
      field.addEventListener('change', () => {confirmed.checked = false;});
    }
  }
  update();
})();
