/* Person-side prefills only. Django still validates identity and signing access. */
document.addEventListener('DOMContentLoaded', () => {
  const config = document.getElementById('endorsement-person-prefills');
  const form = document.querySelector('form[data-catalog-preview]');
  const controls = document.querySelector('[data-creation-role-controls]');
  const choices = controls ? Array.from(controls.querySelectorAll('[data-creation-mode]')) : [];
  let save = Promise.resolve();
  function remember(mode) {
    if (!controls) return;
    const token = controls.querySelector('[name="csrfmiddlewaretoken"]').value;
    save = save.catch(() => {}).then(() => fetch(controls.dataset.saveUrl, {
      method: 'POST', credentials: 'same-origin',
      headers: {'X-CSRFToken': token}, body: new URLSearchParams({mode}),
    })).catch(() => {});
  }
  function chooseAppearance(mode) {
    for (const choice of choices) {
      const active = choice.dataset.creationMode === mode;
      choice.classList.toggle('btn-primary', active);
      choice.classList.toggle('btn-outline-primary', !active);
      if (active) choice.setAttribute('aria-current', 'true');
      else choice.removeAttribute('aria-current');
    }
  }
  if (!form) {
    for (const choice of choices) choice.addEventListener('click', event => {
      event.preventDefault();
      const mode = choice.dataset.creationMode;
      chooseAppearance(mode); remember(mode);
      document.querySelectorAll('[data-endorsement-kind]').forEach(link => {
        const url = new URL(link.href);
        url.searchParams.set('issuing_instructor', mode === 'issue' ? '1' : '0');
        link.href = url.href;
      });
      const url = new URL(window.location.href);url.searchParams.set('mode', mode);
      window.history.replaceState(null, '', url);
    });
    return;
  }
  if (!config) return;
  const checkbox = form.elements.issuing_instructor;
  if (checkbox.type !== 'checkbox' && !choices.length) return;
  const issuing = () => checkbox.type === 'checkbox' ? checkbox.checked : ['True', '1'].includes(checkbox.value);
  const prefills = JSON.parse(config.textContent);
  const names = Object.keys(prefills.student);
  const snapshots = {};
  let currentMode = issuing() ? 'instructor' : 'student';
  function snapshot() {
    return Object.fromEntries(names.map(name => [name, form.elements[name]?.value || '']));
  }
  for (const choice of choices) choice.addEventListener('click', event => {
    event.preventDefault();
    const mode = choice.dataset.creationMode;
    if ((mode === 'issue') === issuing()) return;
    checkbox.value = mode === 'issue' ? 'True' : 'False';
    checkbox.dispatchEvent(new Event('change', {bubbles: true}));
    remember(mode);
  });
  function showMode() {
    chooseAppearance(issuing() ? 'issue' : 'request');
    const pending = form.elements.instructor_details_pending;
    if (pending) pending.value = issuing() ? 'False' : 'True';
    for (const node of form.querySelectorAll('[data-instructor-credentials]')) node.hidden = !issuing();
    const note = form.querySelector('[data-instructor-pending-note]');
    if (note) note.hidden = issuing();
    const method = form.querySelector('[data-instructor-signing-method]');
    if (method) method.hidden = !issuing();
    const dateType = document.getElementById('instructor-date-type-display');
    const date = document.getElementById('instructor-end-date-display');
    if (dateType) dateType.value = form.elements.instructor_date_type.value === 'Exp.' ? 'Certificate Expiration' : 'Recent Experience';
    const value = form.elements.instructor_end_date.value;
    const match = /^(\d{4})-(\d{2})/.exec(value);
    if (date) date.value = match ? `${['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][Number(match[2])-1]} ${match[1]}` : 'Not Set';
    const missing = form.querySelector('[data-instructor-date-missing]');
    if (missing) missing.hidden = !!value;
  }
  checkbox.addEventListener('change', () => {
    snapshots[currentMode] = snapshot();
    currentMode = issuing() ? 'instructor' : 'student';
    const values = snapshots[currentMode] || prefills[currentMode];
    for (const name of names) {
      const control = form.elements[name];
      if (!control) continue;
      if (name === 'issuer_role') {
        const allowed = control.options ? Array.from(control.options).some(option => option.value === values[name]) : control.value === values[name];
        if (!allowed) continue;
      }
      if (control.monthPicker) control.monthPicker.setValue(values[name] || '');
      else control.value = values[name] || '';
    }
    if (issuing() && !snapshots.instructor) {
      const role = form.elements.issuer_role;
      if (role && Array.from(role.options || []).some(option => option.value === prefills.instructor.issuer_role)) role.value = prefills.instructor.issuer_role;
      else if (role && role.value !== prefills.instructor.issuer_role) form.elements.instructor_certificate.value = '';
    }
    if (!issuing()) {
      const mobile = form.querySelector('[name="signing_method"][value="mobile"]');
      if (mobile) mobile.checked = true;
    }
    document.querySelectorAll('[data-endorsement-kind]').forEach(link => {
      const url = new URL(link.href);
      if (issuing()) url.searchParams.set('issuing_instructor', '1');
      else url.searchParams.set('issuing_instructor', '0');
      link.href = url.href;
    });
    const url = new URL(window.location.href);
    if (issuing()) url.searchParams.set('issuing_instructor', '1');
    else url.searchParams.set('issuing_instructor', '0');
    window.history.replaceState(null, '', url);
    showMode();
    form.dispatchEvent(new Event('input', {bubbles: true}));
  });
  showMode();
});
