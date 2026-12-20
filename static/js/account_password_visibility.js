(function () {
  'use strict';
  document.querySelectorAll('[data-password-toggle]').forEach(function (button) {
    var input = document.getElementById(button.getAttribute('aria-controls'));
    if (!input || input.type !== 'password') return;
    function hide() {
      input.type = 'password';
      button.setAttribute('aria-pressed', 'false');
      button.setAttribute('aria-label', button.dataset.showLabel);
    }
    button.addEventListener('click', function () {
      var visible = input.type === 'password';
      var start = input.selectionStart, end = input.selectionEnd;
      input.type = visible ? 'text' : 'password';
      button.setAttribute('aria-pressed', String(visible));
      button.setAttribute('aria-label', visible ? button.dataset.hideLabel : button.dataset.showLabel);
      if (start !== null && end !== null) input.setSelectionRange(start, end);
    });
    if (input.form) input.form.addEventListener('submit', hide);
    window.addEventListener('pagehide', hide);
  });
}());
