(function () {
  document.querySelectorAll('[data-operating-rule-choices]').forEach(function (group) {
    group.addEventListener('change', function (event) {
      if (event.target.type !== 'checkbox' || !event.target.checked) return;
      group.querySelectorAll('input[type="checkbox"]').forEach(function (other) {
        if (other !== event.target) other.checked = false;
      });
      group.dispatchEvent(new Event('input', {bubbles:true}));
    });
    var sim = document.getElementById('id_simulator');
    if (sim && group.id === 'flight-operating-rule') {
      function update() { group.hidden = sim.checked; }
      sim.addEventListener('change', update);
      update();
    }
  });
})();
