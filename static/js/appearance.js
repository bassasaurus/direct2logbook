/* Apply before styles load so saved appearance does not flash on navigation. */
(function () {
  'use strict';
  var root = document.documentElement;
  var key = 'd2lb.web.appearance';
  var forced = root.getAttribute('data-appearance');
  var preference = null;
  var system = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function valid(value) { return value === 'dark' || value === 'light'; }
  function nextPreference() { return !preference ? 'light' : preference === 'light' ? 'dark' : 'system'; }
  try { var saved = window.localStorage.getItem(key); if (valid(saved)) preference = saved; } catch (_) { /* Storage may be blocked. */ }
  function apply() {
    var mode = valid(forced) ? forced : preference || (system && system.matches ? 'dark' : 'light');
    root.setAttribute('data-bs-theme', mode);
    root.setAttribute('data-appearance-mode', valid(forced) ? forced : preference || 'system');
    document.querySelectorAll('[data-appearance-choice]').forEach(function (input) {
      input.checked = input.value === (preference || 'system');
    });
    document.querySelectorAll('[data-appearance-toggle]').forEach(function (button) {
      var selected = preference || 'system';
      var label = 'Theme: ' + selected.charAt(0).toUpperCase() + selected.slice(1)
        + '. Switch to ' + nextPreference().charAt(0).toUpperCase() + nextPreference().slice(1) + '.';
      button.setAttribute('aria-label', label);
      button.setAttribute('title', label);
    });
  }
  apply();
  document.addEventListener('DOMContentLoaded', function () {
    apply();
    document.querySelectorAll('[data-appearance-choice]').forEach(function (input) {
      input.addEventListener('change', function () {
        if (!input.checked) return;
        preference = valid(input.value) ? input.value : null;
        var feedback = document.querySelector('[data-appearance-feedback]');
        try {
          if (preference) window.localStorage.setItem(key, preference);
          else window.localStorage.removeItem(key);
          if (feedback) feedback.textContent = '';
        } catch (_) {
          if (feedback) feedback.textContent = 'Applied for This Page. Browser Storage Is Unavailable.';
        }
        apply();
      });
    });
    document.querySelectorAll('[data-appearance-toggle]').forEach(function (button) {
      button.addEventListener('click', function () {
        var next = nextPreference();
        preference = valid(next) ? next : null;
        try {
          if (preference) window.localStorage.setItem(key, preference);
          else window.localStorage.removeItem(key);
        } catch (_) { /* Toggle still works for this page. */ }
        apply();
      });
    });
  });
  if (system && system.addEventListener) system.addEventListener('change', function () { if (!preference) apply(); });
  window.addEventListener('storage', function (event) {
    if (event.key !== key && event.key !== null) return;
    preference = valid(event.newValue) ? event.newValue : null;
    apply();
  });
}());
