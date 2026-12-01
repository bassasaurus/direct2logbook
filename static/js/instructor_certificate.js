/* Validate entered credentials without adding or removing a certificate suffix. */
document.addEventListener('DOMContentLoaded', () => {
  for (const input of document.querySelectorAll('[name="pilot_certificate"], [name="pilot_certificate_number"], [name="instructor_certificate"], [name="instructor_certificate_number"]')) {
    input.setAttribute('autocapitalize', 'characters');
    input.setAttribute('spellcheck', 'false');
    const uppercase = () => {
      const value = input.value.toUpperCase();
      if (value === input.value) return;
      const start = input.selectionStart, end = input.selectionEnd;
      input.value = value;
      if (typeof start === 'number' && typeof end === 'number') input.setSelectionRange?.(start, end);
    };
    input.addEventListener('input', uppercase);
    uppercase();
  }
  for (const input of document.querySelectorAll('[name="instructor_certificate_number"], form[data-endorsement] [name="instructor_certificate"]')) {
    const form = input.form;
    const settings = input.name === 'instructor_certificate_number';
    const role = () => settings ? form.elements.instructor_kind?.value || 'flight_instructor' : form.elements.issuer_role?.value || 'flight_instructor';
    const validate = () => {
      const value = input.value.trim().toUpperCase();
      if (settings) {
        const enabled = Boolean(form.elements.cfi_features_enabled?.checked);
        const details = form.querySelector?.('[data-instructor-feature-fields]');
        if (details) { details.hidden = !enabled; details.disabled = !enabled; }
        input.required = enabled;
        const dates = form.querySelector?.('[data-instructor-date-settings]');
        if (dates) dates.hidden = role() === 'ground_instructor';
      }
      let error = '';
      if (settings && !form.elements.cfi_features_enabled?.checked) { /* Hidden presets cannot block disabling instructor features. */ }
      else if (value && role() === 'flight_instructor') {
        if (/^[0-9]{1,9}$/.test(value)) error = 'Append CFI to Certificate Number';
        else if (!/^[0-9]{1,9}\s*CFI$/.test(value)) error = 'Enter 1–9 digits followed by CFI.';
      } else if (value && role() === 'ground_instructor' && !/^[0-9]{1,9}$/.test(value)) {
        error = 'Enter 1–9 digits without CFI.';
      }
      input.setCustomValidity(error);
      const invalid = Boolean(error || input.required && !value);
      input.classList.toggle('is-invalid', invalid);
      input.setAttribute('aria-invalid', String(invalid));
      const message = document.getElementById(input.id + '-certificate-error') || (() => {
        const node = document.createElement('div');
        node.id = input.id + '-certificate-error';node.className = 'small text-danger mt-1';
        node.setAttribute('aria-live','polite');input.after(node);
        const described = input.getAttribute('aria-describedby') || '';
        input.setAttribute('aria-describedby', (described + ' ' + node.id).trim());
        return node;
      })();
      message.textContent = error;
    };
    input.addEventListener('input', validate);
    input.addEventListener('blur', validate);
    form.addEventListener('change', () => {validate();form.dispatchEvent(new Event('form-validation'));});
    validate();
  }
});
