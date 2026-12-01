(function (root) {
  'use strict';
  const aircraft = root.document.getElementById('id_aircraft_type');
  const registration = root.document.getElementById('id_registration');
  if (!aircraft || !registration) return;
  let previous = aircraft.value;
  root.jQuery(aircraft).on('change.flightRelations select2:select.flightRelations', function () {
    if (aircraft.value === previous) return;
    previous = aircraft.value;
    root.jQuery(registration).val(null).trigger('change');
  });
}(window));
