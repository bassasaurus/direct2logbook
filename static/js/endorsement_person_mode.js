/* Person-side prefills only. Django still validates identity and signing access. */
document.addEventListener('DOMContentLoaded', () => {
  const config = document.getElementById('endorsement-person-prefills');
  const form = document.querySelector('form[data-catalog-preview]');
  if (!config || !form) return;
  const checkbox = form.elements.issuing_instructor;
  if (checkbox.type !== 'checkbox') return;
  const prefills = JSON.parse(config.textContent);
  const names = Object.keys(prefills.student);
  const snapshots = {};
  let currentMode = checkbox.checked ? 'instructor' : 'student';
  function snapshot() {
    return Object.fromEntries(names.map(name => [name, form.elements[name]?.value || '']));
  }
  function showMode() {
    const method = form.querySelector('[data-instructor-signing-method]');
    if (method) method.hidden = !checkbox.checked;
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
    currentMode = checkbox.checked ? 'instructor' : 'student';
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
    if (checkbox.checked && !snapshots.instructor) {
      const role = form.elements.issuer_role;
      if (role && Array.from(role.options || []).some(option => option.value === prefills.instructor.issuer_role)) role.value = prefills.instructor.issuer_role;
      else if (role && role.value !== prefills.instructor.issuer_role) form.elements.instructor_certificate.value = '';
    }
    if (!checkbox.checked) {
      const mobile = form.querySelector('[name="signing_method"][value="mobile"]');
      if (mobile) mobile.checked = true;
    }
    form.querySelectorAll('[data-endorsement-kind]').forEach(link => {
      const url = new URL(link.href);
      if (checkbox.checked) url.searchParams.set('issuing_instructor', '1');
      else url.searchParams.delete('issuing_instructor');
      link.href = url.href;
    });
    const url = new URL(window.location.href);
    if (checkbox.checked) url.searchParams.set('issuing_instructor', '1');
    else url.searchParams.delete('issuing_instructor');
    window.history.replaceState(null, '', url);
    showMode();
    form.dispatchEvent(new Event('input', {bubbles: true}));
  });
  showMode();
});
