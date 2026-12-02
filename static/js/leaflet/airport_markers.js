// Prefer the nearest position that clears both the map border and its controls.
function airportPopupOffset(box, mapBox, controls) {
  var padding = 8;
  var minX = mapBox.left + padding - box.left;
  var maxX = mapBox.right - padding - box.right;
  var minY = mapBox.top + padding - box.top;
  var maxY = mapBox.bottom - padding - box.bottom;
  function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }
  var xs = [clamp(0, minX, maxX), minX, maxX];
  var ys = [clamp(0, minY, maxY), minY, maxY];
  controls.forEach(function (control) {
    xs.push(clamp(control.left - padding - box.right, minX, maxX), clamp(control.right + padding - box.left, minX, maxX));
    ys.push(clamp(control.top - padding - box.bottom, minY, maxY), clamp(control.bottom + padding - box.top, minY, maxY));
  });
  var best;
  xs.forEach(function (dx) { ys.forEach(function (dy) {
    var overlap = controls.reduce(function (area, control) {
      return area + Math.max(0, Math.min(box.right + dx, control.right + padding) - Math.max(box.left + dx, control.left - padding)) *
        Math.max(0, Math.min(box.bottom + dy, control.bottom + padding) - Math.max(box.top + dy, control.top - padding));
    }, 0);
    var distance = Math.abs(dx) + Math.abs(dy);
    if (!best || overlap < best.overlap || (overlap === best.overlap && distance < best.distance)) best = {dx: dx, dy: dy, overlap: overlap, distance: distance};
  }); });
  return best;
}

// Fit the popup itself rather than panning the map underneath a hovered marker.
var AirportDetailsPopup = L.Popup.extend({
  getEvents: function () {
    var events = L.Popup.prototype.getEvents.call(this);
    events.moveend = this.update;
    events.resize = this.update;
    return events;
  },
  _updateLayout: function () {
    var size = this._map.getSize();
    this.options.maxWidth = Math.max(1, Math.min(240, size.x - 48));
    this.options.minWidth = Math.min(160, this.options.maxWidth);
    this.options.maxHeight = Math.max(1, size.y - 64);
    L.Popup.prototype._updateLayout.call(this);
  },
  _updatePosition: function () {
    L.Popup.prototype._updatePosition.call(this);
    var element = this.getElement();
    var tip = element.querySelector('.leaflet-popup-tip-container');
    if (tip) tip.hidden = false;
    var box = element.getBoundingClientRect();
    var mapElement = this._map.getContainer();
    var mapBox = mapElement.getBoundingClientRect();
    var controls = Array.from(mapElement.querySelectorAll('.leaflet-control')).map(function (control) {
      return control.getBoundingClientRect();
    }).filter(function (control) { return control.width > 0 && control.height > 0; });
    // Keep the popup off its source marker, or opening it steals hover and
    // causes a repeating mouseout/close/mouseover/open cycle.
    var source = this._source && this._source.getElement && this._source.getElement();
    if (source) {
      controls.push(source.getBoundingClientRect());
      var label = source.querySelector('.airport-marker-label');
      if (label) controls.push(label.getBoundingClientRect());
    }
    var offset = airportPopupOffset(box, mapBox, controls);
    element.style.left = (parseFloat(element.style.left) || 0) + offset.dx + 'px';
    element.style.bottom = (parseFloat(element.style.bottom) || 0) - offset.dy + 'px';
    // A displaced tip would point at the wrong location.
    if (tip) tip.hidden = Boolean(offset.dx || offset.dy);
  },
});

function airportVisitDate(value) {
  var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || '');
  if (!match) return '—';
  // A flight has a calendar date, not a UTC timestamp. Local construction keeps
  // US time zones from displaying the preceding day.
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])).toLocaleDateString('en-US',
    {month: 'short', day: 'numeric', year: 'numeric'});
}

// Shared airport styling for Leaflet maps. Render airport data as text, not HTML.
function createAirportMarker(feature, latlng) {
  var airport = feature.properties || {};
  var code = airport.iata || airport.icao || 'Airport';
  var iconContent = document.createElement('span');
  iconContent.className = 'airport-marker-content';
  var dot = document.createElement('span');
  dot.className = 'airport-marker-dot';
  var label = document.createElement('span');
  label.className = 'airport-marker-label';
  label.textContent = code;
  iconContent.appendChild(dot);
  iconContent.appendChild(label);

  var marker = L.marker(latlng, {
    icon: L.divIcon({
      className: 'airport-marker',
      html: iconContent.outerHTML,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
      popupAnchor: [0, -32],
    }),
    keyboard: true,
    riseOnHover: true,
    title: code + ' — ' + (airport.name || 'Airport'),
  });

  var details = document.createElement('div');
  details.className = 'airport-details';
  function addLine(className, value) {
    if (value === null || value === undefined || value === '') return;
    var line = document.createElement('div');
    line.className = className;
    line.textContent = value;
    details.appendChild(line);
  }
  addLine('airport-details-name', airport.name || code);
  addLine('airport-details-codes', [airport.iata, airport.icao].filter(Boolean).join(' · '));
  addLine('airport-details-location', [airport.city, airport.state, airport.country].filter(Boolean).join(', '));
  if (airport.elevation !== null && airport.elevation !== undefined && airport.elevation !== '') {
    addLine('airport-details-elevation', 'Elevation ' + airport.elevation + ' ft');
  }
  if (Number.isInteger(airport.total_visits)) {
    var history = document.createElement('div');
    history.className = 'airport-details-visits';
    [['First Visit', airportVisitDate(airport.first_visit)], ['Last Visit', airportVisitDate(airport.last_visit)],
      ['Total Visits', airport.total_visits.toLocaleString('en-US')]].forEach(function (item) {
      var line = document.createElement('div');
      line.textContent = item[0] + ': ' + item[1];
      history.appendChild(line);
    });
    details.appendChild(history);
  }
  marker.bindPopup(new AirportDetailsPopup({
    className: 'airport-details-popup',
    closeButton: false,
    autoPan: false,
    minWidth: 160,
    maxWidth: 240,
  }).setContent(details));
  // Leaflet's normal click handler retains tap support on touch devices.
  if (window.matchMedia('(any-hover: hover)').matches) {
    marker.on('mouseover', function () { marker.openPopup(); });
    marker.on('mouseout', function () { marker.closePopup(); });
  }
  marker.on('add', function () {
    var element = marker.getElement();
    element.setAttribute('aria-label', code + ' — ' + (airport.name || 'Airport'));
    L.DomEvent.on(element, 'focus', function () { marker.openPopup(); });
    L.DomEvent.on(element, 'blur', function () { marker.closePopup(); });
  });
  return marker;
}
