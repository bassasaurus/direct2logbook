(function () {
  'use strict';
  function setupDistanceUnits(form, onChange, request) {
    if (!form) return;
    var selector = form.querySelector('#distance-unit');
    var status = form.querySelector('[data-distance-unit-status]');
    var buttons = Array.from(form.querySelectorAll('button[name="unit"]'));
    var send = request || window.fetch.bind(window);
    var busy = false;
    function select(unit) {
      selector.value = unit;
      buttons.forEach(function (button) { button.setAttribute('aria-pressed', String(button.value === unit)); });
      onChange();
      form.dispatchEvent(new Event('distanceunitchange'));
    }
    form.addEventListener('submit', async function (event) {
      var unit = event.submitter && event.submitter.value;
      if (!['nm', 'mi', 'km'].includes(unit)) return;
      event.preventDefault();
      if (busy || unit === selector.value) return;
      var previous = selector.value;
      busy = true;
      form.setAttribute('aria-busy', 'true');
      buttons.forEach(function (button) { button.disabled = true; });
      status.hidden = true;
      select(unit);
      try {
        var response = await send(form.action, {
          method: 'PUT', credentials: 'same-origin',
          headers: {'Content-Type': 'application/json', 'Accept': 'application/json',
            'X-CSRFToken': form.querySelector('[name="csrfmiddlewaretoken"]').value},
          body: JSON.stringify({unit: unit})
        });
        if (!response.ok || (await response.json()).unit !== unit) throw new Error('Units not saved');
      } catch (error) {
        select(previous);
        status.textContent = 'Could not save units. Try again.';
        status.hidden = false;
      } finally {
        busy = false;
        form.setAttribute('aria-busy', 'false');
        buttons.forEach(function (button) { button.disabled = false; });
      }
    });
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {setupDistanceUnits: setupDistanceUnits};
  else window.setupDistanceUnits = setupDistanceUnits;
}());
