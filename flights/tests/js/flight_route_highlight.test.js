const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const script = fs.readFileSync(path.join(__dirname, '../../../static/js/leaflet/flight_route_highlight.js'), 'utf8');

function render(routes, groups, mileage, unit = 'nm') {
  const mileageValue = {textContent: ''};
  const mileageExcluded = {textContent: '', hidden: true};
  let ready = false;
  let unitChanged;
  let viewChanges = 0;
  let zoom = 4;
  let forcedZoom;
  let labelsCreated = 0;
  const mapHandlers = {};
  const fitted = [];
  const paths = [];
  const visibleLabels = new Set();
  const links = Object.keys(routes).map(function (id) {
    return {
      dataset: {flightId: id}, handlers: {}, selected: false,
      classList: {toggle: function () {}},
      addEventListener: function (name, handler) { this.handlers[name] = handler; }
    };
  });
  Object.keys(groups || {}).forEach(function (year) {
    links.push({dataset: {routeGroup: year}, handlers: {}, classList: {},
      addEventListener: function (name, handler) { this.handlers[name] = handler; }});
  });
  links.forEach(function (link) {
    link.classList.toggle = function (name, value) { link.selected = value; };
  });
  function bounds() {
    return {
      valid: false,
      extend: function (point) { this.valid = this.valid || !!point.valid || Array.isArray(point); return this; },
      isValid: function () { return this.valid; }
    };
  }
  const airportBounds = bounds();
  const airports = {addTo: function () { return this; }, getBounds: () => airportBounds, bringToFront: function () {}};
  function layer(kind, points, options) {
    const item = {
      kind: kind, points: points, options: options, handlers: {},
      addTo: function () { paths.push(this); return this; },
      getBounds: function () {
        if (kind === 'circle' && !ready) throw new Error('Circle projection used before map initialization');
        return {valid: true};
      },
      on: function (name, handler) { this.handlers[name] = handler; return this; },
      getLatLngs: () => points,
      setLatLngs: function (value) { this.points = value; this.refinements = (this.refinements || 0) + 1; },
      setStyle: function (style) { Object.assign(this.options, style); },
      bringToFront: function () {}
    };
    return item;
  }
  function point(x, y) {
    return {x, y, add: other => point(x + other.x, y + other.y),
      divideBy: divisor => point(x / divisor, y / divisor)};
  }
  const map = {
    getZoom: () => zoom,
    on: (name, handler) => { mapHandlers[name] = handler; },
    project: ([lat, lng]) => point(lng, -lat),
    unproject: ({x, y}) => [-y, x],
    removeLayer: group => visibleLabels.delete(group),
    fitBounds: function (_bounds, options) { fitted.push(options); ready = true; viewChanges++; },
    setView: function () { ready = true; viewChanges++; },
    setZoom: function (value) { forcedZoom = zoom = value; viewChanges++; }
  };
  vm.runInNewContext(script, {
    document: {
      getElementById: id => id === 'route-mileage-value' ? mileageValue : id === 'route-mileage-excluded' ? mileageExcluded
        : id === 'distance-unit' ? {value: unit} : ({textContent: JSON.stringify({routes: routes, groups: groups, airports: {features: []}, mileage})}),
      querySelectorAll: () => links
    },
    setupDistanceUnits: (_form, onChange) => { unitChanged = onChange; },
    localFlightRadiusMeters: 10 * 1609.344,
    mymap: map, createAirportMarker: function () {},
    L: {
      canvas: options => ({options}),
      latLngBounds: bounds, geoJSON: () => airports,
      circle: (points, options) => layer('circle', points, options),
      geodesic: (points, options) => layer('geodesic', points, {...options}),
      featureGroup: legs => layer('route', legs, legs[0].options),
      layerGroup: markers => ({markers, addTo: function () { visibleLabels.add(this); }}),
      latLng: ([lat, lng]) => ({
        distanceTo: ([endLat, endLng]) => Math.hypot(endLat - lat, endLng - lng) * 1852
      }),
      divIcon: options => options,
      marker: (center, options) => { labelsCreated++; return {center, options}; }
    }
  });
  return {paths, links, ready, visibleLabels, mileageValue, mileageExcluded, fitted,
    get zoom() { return forcedZoom; },
    get labelsCreated() { return labelsCreated; },
    zoomTo(value) { zoom = value; mapHandlers.zoomend(); },
    changeUnits(value) { unit = value; unitChanged(); }, get viewChanges() { return viewChanges; }};
}

test('overview auto-fit keeps airport-label clearance without forcing a zoom; individual flights retain close views', () => {
  const overview = render({'10': [[10, 20]], '11': [[30, 40]]}, {});
  assert.equal(overview.fitted.at(-1).maxZoom, 18);
  assert.equal(overview.zoom, undefined);
  assert.equal(overview.fitted.at(-1).paddingTopLeft[1], 64);
  assert.equal(overview.fitted.at(-1).paddingBottomRight[0], 64);
  const detail = render({'10': [[10, 20]]});
  assert.equal(detail.fitted.at(-1).maxZoom, 18);
});

test('mileage overlay follows flight/group hover and focus, restores totals, and formats thousands', function () {
  const result = render({'10': [[10, 20]], '11': [[30, 40]], '12': []}, {'2025': ['10', '11'], '2024': ['12']}, {
    total_nm: 12345.6, unavailable: 1, distances: {'10': 12000, '11': 345.6, '12': null}
  });
  assert.equal(result.mileageValue.textContent, '12,345.6 NM');
  result.links[0].handlers.mouseenter();
  assert.equal(result.mileageValue.textContent, '12,000.0 NM');
  assert.equal(result.mileageExcluded.hidden, true);
  result.links[0].handlers.mouseleave();
  assert.equal(result.mileageValue.textContent, '12,345.6 NM');
  const group = result.links.find(link => link.dataset.routeGroup === '2025');
  group.handlers.focus();
  assert.equal(result.mileageValue.textContent, '12,345.6 NM');
  assert.equal(result.mileageExcluded.hidden, true);
  group.handlers.blur();
  assert.equal(result.mileageExcluded.hidden, false);
  result.links[2].handlers.mouseenter();
  assert.equal(result.mileageValue.textContent, 'Unavailable');
  result.links[2].handlers.mouseleave();
  assert.equal(result.mileageValue.textContent, '12,345.6 NM');
});

test('selected distance unit applies to page totals and rollover totals', function () {
  const result = render({'10': [[0, 0]], '11': [[1, 1]]}, {}, {
    total_nm: 1000, unavailable: 0, distances: {'10': 500, '11': 500}
  }, 'km');
  assert.equal(result.mileageValue.textContent, '1,852.0 km');
  result.links[0].handlers.mouseenter();
  assert.equal(result.mileageValue.textContent, '926.0 km');
  result.links[0].handlers.mouseleave();
  assert.equal(result.mileageValue.textContent, '1,852.0 km');
});

test('local single-airport flight initializes map before measuring circle bounds', function () {
  const result = render({'13553': [[30.06, -95.55]]});
  assert.equal(result.ready, true);
  assert.equal(result.paths[0].kind, 'circle');
  result.links[0].handlers.mouseenter();
  assert.equal(result.paths[0].options.weight, 4);
  result.links[0].handlers.mouseleave();
  assert.equal(result.paths[0].options.weight, 1.5);
});

test('hover and keyboard focus highlight only the matching flight', function () {
  const result = render({'10': [[10, 20], [30, 40]], '11': [[30, 40], [50, 60]]});
  assert.equal(result.paths.length, 2);
  result.links[0].handlers.mouseenter();
  assert.equal(result.paths[0].options.color, '#007bff');
  assert.equal(result.paths[1].options.opacity, .2);
  assert.equal(result.links[0].selected, true);
  result.links[0].handlers.mouseleave();
  assert.equal(result.paths[1].options.opacity, .85);
  result.links[1].handlers.focus();
  assert.equal(result.paths[1].options.weight, 4);
  result.links[1].handlers.blur();
  assert.equal(result.paths[1].options.weight, 1.5);
});

test('missing route coordinates still initialize a usable map', function () {
  const result = render({'10': []});
  assert.equal(result.ready, true);
  assert.equal(result.paths.length, 0);
  result.links[0].handlers.mouseenter();
  assert.equal(result.links[0].selected, false);
});

test('year hover highlights all matching routes and restores them on leave', function () {
  const result = render({'10': [[10, 20], [30, 40]], '11': [[20, 30]], '12': [[40, 50]]}, {'2025': ['10', '11']});
  const year = result.links[3];
  year.handlers.mouseenter();
  assert.equal(result.paths[0].options.weight, 4);
  assert.equal(result.paths[1].options.weight, 4);
  assert.equal(result.paths[2].options.opacity, .2);
  assert.equal(year.selected, true);
  assert.deepEqual(result.links.slice(0, 3).map(link => link.selected), [true, true, false]);
  year.handlers.mouseleave();
  assert.ok(result.links.every(link => !link.selected));
  assert.equal(result.paths[0].options.weight, 1.5);
  assert.equal(result.paths[2].options.opacity, .85);
  year.handlers.focus();
  assert.equal(result.paths[1].options.weight, 4);
  year.handlers.blur();
  assert.equal(result.paths[1].options.weight, 1.5);
});

test('highlighted multi-leg flights show one aligned label per leg', function () {
  const result = render({'10': [[0, 0], [0, 20], [30, 20]], '11': [[0, 0], [10, 10]]});
  assert.equal(result.visibleLabels.size, 0);
  result.links[0].handlers.focus();
  const [group] = result.visibleLabels;
  assert.deepEqual(Array.from(group.markers, marker => marker.center), [[0, 10], [15, 20]]);
  assert.match(group.markers[0].options.icon.html, /rotate\(0deg\).*20 NM/);
  assert.match(group.markers[1].options.icon.html, /rotate\(-90deg\).*30 NM/);
  result.links[0].handlers.blur();
  assert.equal(result.visibleLabels.size, 0);
});


test('changing units updates totals and leg labels without resetting map position', function () {
  const result = render({'10': [[0, 0], [0, 100]]}, {}, {
    total_nm: 100, unavailable: 0, distances: {'10': 100}
  });
  const initialViewChanges = result.viewChanges;
  const paths = [...result.paths];
  result.changeUnits('km');
  assert.equal(result.mileageValue.textContent, '185.2 km');
  assert.match([...result.visibleLabels][0].markers[0].options.icon.html, /185.2 km/);
  assert.equal(result.viewChanges, initialViewChanges);
  assert.deepEqual(result.paths, paths);
  result.changeUnits('nm');
  assert.equal(result.mileageValue.textContent, '100.0 NM');
  assert.match([...result.visibleLabels][0].markers[0].options.icon.html, /100 NM/);
  assert.equal(result.viewChanges, initialViewChanges);
});


test('1000 repeated routes share geometry while every flight keeps its own selection and mileage', () => {
  const routes = {}, distances = {};
  for (let id = 1; id <= 1000; id++) { routes[id] = [[0, 0], [0, 100]]; distances[id] = id; }
  const result = render(routes, {}, {total_nm: 500500, unavailable: 0, distances});
  assert.equal(result.paths.length, 1);
  assert.equal(result.labelsCreated, 0, 'overview must not build hidden distance markers');
  result.links[0].handlers.focus();
  assert.equal(result.paths[0].options.weight, 4, 'shared geometry remains selected despite other owners');
  assert.equal(result.mileageValue.textContent, '1.0 NM');
  assert.equal(result.labelsCreated, 1);
  result.links[0].handlers.blur();
  result.links[999].handlers.focus();
  assert.equal(result.mileageValue.textContent, '1,000.0 NM');
  assert.equal(result.links[999].selected, true);
  assert.equal(result.links[0].selected, false);
  assert.equal(result.paths[0].options.weight, 4);
});

test('zooming refines unique geodesics and rebuilds visible distance labels only when necessary', () => {
  const result = render({'1': [[0, 0], [0, 100]]});
  const leg = result.paths[0].points[0];
  assert.equal(leg.options.steps, 8);
  assert.equal(result.labelsCreated, 1);
  result.zoomTo(14);
  assert.ok(leg.options.steps > 8 && leg.options.steps <= 200);
  assert.equal(leg.refinements, 1);
  assert.equal(result.labelsCreated, 2);
  result.zoomTo(14);
  assert.equal(leg.refinements, 1);
  assert.equal(result.labelsCreated, 2);
});

test('route hover targets are wider while visible line thickness stays unchanged', () => {
  const result = render({'10': [[10, 20], [30, 40]], '11': [[30, 40], [50, 60]]});
  const routes = result.paths.filter(path => path.kind === 'route');
  assert.equal(routes[0].options.renderer.options.tolerance, 8);
  assert.equal(routes[0].options.renderer, routes[1].options.renderer);
  assert.equal(routes[0].options.weight, 1.5);
});

function firstLabel(result) { return [...result.visibleLabels][0].markers[0].options.icon.html; }

test('pointed distance labels face the destination while keeping text upright', () => {
  for (const [points, side, rotation] of [
    [[[0, 0], [0, 10]], 'right', 0],
    [[[0, 10], [0, 0]], 'left', 0],
    [[[0, 0], [10, 0]], 'right', -90],
    [[[10, 0], [0, 0]], 'left', -90],
    [[[0, 0], [10, -10]], 'left', 45],
    [[[10, -10], [0, 0]], 'right', 45],
  ]) {
    const html = firstLabel(render({'1': points}));
    assert.match(html, new RegExp('route-leg-distance--' + side));
    assert.ok(html.includes(`rotate(${rotation}deg)`));
  }
});

test('an out-and-back uses one distance label with points at both ends', () => {
  const result = render({'1': [[0, 0], [0, 10], [0, 0]]});
  assert.equal(result.labelsCreated, 1);
  assert.match(firstLabel(result), /route-leg-distance--both/);
  assert.match(firstLabel(result), /10 NM/);
  result.changeUnits('km');
  assert.match(firstLabel(result), /route-leg-distance--both/);
  assert.match(firstLabel(result), /18.5 km/);
});

test('opposite-direction flights keep their own directional labels when selected', () => {
  const result = render({'1': [[0, 0], [0, 10]], '2': [[0, 10], [0, 0]]});
  result.links[0].handlers.focus();
  assert.match(firstLabel(result), /route-leg-distance--right/);
  result.links[1].handlers.focus();
  assert.match(firstLabel(result), /route-leg-distance--left/);
});


test('map hover highlights every matching flight and its date group, then clears on leave', () => {
  const result = render({'10': [[0, 0], [0, 10]], '11': [[0, 0], [0, 10]], '12': [[1, 0], [1, 10]]}, {'2026-12-01': ['10', '11']});
  result.paths[0].handlers.mouseover();
  assert.deepEqual(result.links.map(link => link.selected), [true, true, false, true]);
  assert.equal(result.paths[1].options.opacity, 0.2);
  result.paths[0].handlers.mouseout();
  assert.ok(result.links.every(link => !link.selected));
  assert.equal(result.paths[1].options.opacity, 0.85);
});

test('local routes and single-flight maps also highlight the matching record', () => {
  for (const points of [[[0, 0]], [[0, 0], [0, 10]]]) {
    const result = render({'10': points});
    assert.equal(result.paths[0].options.interactive, true);
    result.paths[0].handlers.mouseover();
    assert.equal(result.links[0].selected, true);
    result.paths[0].handlers.mouseout();
    assert.equal(result.links[0].selected, false);
  }
});
