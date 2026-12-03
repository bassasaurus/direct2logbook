(function (root) {
  'use strict';
  function validateReason(field, errors) {
    const length = Array.from(field.value.trim()).length;
    const message = length < 10 ? 'Enter at Least 10 Characters.'
      : length > 300 ? 'Use No More Than 300 Characters.' : '';
    field.setCustomValidity(message);
    field.classList.toggle('is-invalid', Boolean(message));
    field.setAttribute('aria-invalid', message ? 'true' : 'false');
    errors.textContent = message;
    errors.hidden = !message;
    return !message;
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {validateReason};
    return;
  }
  root.document.querySelectorAll('[data-support-start]').forEach(form => {
    const field = form.elements.namedItem('reason');
    const errors = form.querySelector('[data-reason-errors]');
    const update = () => {
      validateReason(field, errors);
      form.dispatchEvent(new Event('form-validation'));
    };
    field.addEventListener('input', update);
    field.addEventListener('change', update);
    update();
  });
}(typeof window === 'undefined' ? globalThis : window));
