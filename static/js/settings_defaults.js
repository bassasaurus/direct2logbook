(function () {
  const aircraft = document.getElementById('id_aircraft');
  const group = document.getElementById('aircraft-default-selections');
  const metadata = JSON.parse(document.getElementById('settings-aircraft-defaults').textContent);
  const pic = document.getElementById('id_default_pic');
  const sic = document.getElementById('id_default_sic');
  const xc = document.getElementById('id_default_cross_country');
  aircraft.addEventListener('change', function () {
    const defaults = metadata[aircraft.value] || {};
    group.hidden = !aircraft.value;
    pic.checked = defaults.role === 'PIC';
    sic.checked = defaults.role === 'SIC';
    xc.checked = defaults.xc === true;
    aircraft.dispatchEvent(new CustomEvent('defaultschange', {bubbles: true}));
  });
  pic.addEventListener('change', function () { if (pic.checked) { sic.checked = false; sic.dispatchEvent(new Event('input', {bubbles: true})); } });
  sic.addEventListener('change', function () { if (sic.checked) { pic.checked = false; pic.dispatchEvent(new Event('input', {bubbles: true})); } });
})();
