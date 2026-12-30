const test = require('node:test');
const assert = require('node:assert/strict');
const {routeCoordinates, routeLegLabels, labelDirection} = require('../../../static/js/route_globe.js');

test('globe routes convert latitude/longitude and preserve endpoints', () => {
  const result = routeCoordinates([[30, -95], [40, -74]]);
  assert.deepEqual(result[0], [-95, 30]);
  assert.ok(Math.abs(result.at(-1)[0] + 74) < 1e-8);
  assert.ok(Math.abs(result.at(-1)[1] - 40) < 1e-8);
  assert.ok(result.length > 2);
});
test('transpacific legs follow a continuous short path across the date line', () => {
  const result = routeCoordinates([[35, 170], [35, -170]]);
  assert.ok(result.at(-1)[0] > 180);
  result.slice(1).forEach((point, index) => assert.ok(Math.abs(point[0] - result[index][0]) < 5));
  assert.ok(result.some(point => point[1] > 35.1));
});
test('empty, repeated, local, and antipodal points stay finite', () => {
  assert.deepEqual(routeCoordinates([]), []);
  assert.deepEqual(routeCoordinates([[30, -95]]), [[-95, 30]]);
  [[[0, 0], [0, 0]], [[0, 0], [0, 180]], [[90, 0], [90, 90]]].forEach(points => {
    routeCoordinates(points).forEach(point => assert.ok(point.every(Number.isFinite)));
  });
});

const fs = require('node:fs');
const vm = require('node:vm');
function harness({unsupported = false, belowContent = false, cardHeight = false, points = [], routes = {'7': [[30, -95], [40, -74]]}} = {}) {
  function element() {
    const node = {hidden: false, style: {}, dataset: {}, handlers: {}, attributes: {},
      children: [], selected: false, classList: {toggle(name, value) { if (name === 'map-route-active') this.owner.selected = value; }, add() {}, remove() {}},
      insertBefore(child, before) { this.children.splice(this.children.indexOf(before), 0, child); },
      querySelector() { return this.children.at(-1); },
      setAttribute(k, v) { this.attributes[k] = v; },
      hasAttribute(k) { return Object.hasOwn(this.attributes, k); },
      addEventListener(k, v) { this.handlers[k] = v; },
      appendChild(child) { child.parentElement = this; this.children.push(child); },
      getBoundingClientRect() { return {height: this.hidden ? 0 : 420, top: 250}; }};
    node.classList.owner = node; return node;
  }
  const stage = element(), flat = element(), globe = element(), status = element(), mileage = element();
  flat.parentElement = stage; mileage.parentElement = element(); globe.hidden = true;
  if (belowContent) flat.setAttribute('data-map-below-content', '');
  if (cardHeight) flat.setAttribute('data-map-card-height', '');
  const mapButton = element(), globeButton = element(), toolbar = element();
  mapButton.dataset.routeView = 'map'; globeButton.dataset.routeView = 'globe';
  toolbar.querySelectorAll = () => [mapButton, globeButton];
  const link = element(); link.dataset.routeGroup = '2026';
  const flightLinks = Object.keys(routes).map(id => { const item = element(); item.dataset.flightId = id; return item; });
  let dark = false, observer, map, constructed = 0, invalidated = 0;
  const payload = {routes: routes, groups: {'2026': ['7']}, airports: {type: 'FeatureCollection', features: points.map(coordinates => ({geometry: {coordinates}}))}};
  const nodes = {'route-map-view': toolbar, mapid: flat, 'route-globe': globe, 'route-globe-status': status,
    'flight-map-data': {textContent: JSON.stringify(payload)}, 'route-mileage': mileage,
    'distance-unit': {value: 'nm'}, 'distance-unit-form': element()};
  class MapStub {
    constructor(options) {
      if (unsupported) throw new Error('WebGL unavailable');
      map = this; constructed++; this.options = options; this.handlers = {}; this.sources = {}; this.layers = {background: {id: 'background', type: 'background', paint: {}}, water: {id: 'water', type: 'fill', paint: {}}}; this.paint = {};
    }
    on(type, layer, callback) { this.handlers[callback ? type + ':' + layer : type] = callback || layer; }
    project([lng, lat]) { return {x: lng * 4 + 400, y: 200 - lat * 4}; }
    addControl(control) { this.controls = control.onAdd(this); }
    jumpTo() {}
    fitBounds(bounds, options) { this.fitted = {bounds, options}; this.fitCount = (this.fitCount || 0) + 1; }
    resize() {}
    remove() {}
    setProjection(value) { this.projection = value; }
    addSource(key, value) { this.sources[key] = value; }
    addLayer(value) { this.layers[value.id] = value; }
    getLayer(key) { return this.layers[key]; }
    getStyle() { return {layers: Object.values(this.layers)}; }
    setPaintProperty(layer, property, value) { this.paint[property] = value; this.layers[layer].paint[property] = value; }
    setStyle(url) { this.styleURL = url; this.layers = {background: {id: 'background', type: 'background', paint: {}}, water: {id: 'water', type: 'fill', paint: {}}}; this.handlers['style.load'](); }
  }
  const markers = [];
  class MarkerStub {
    constructor(options) { this.options = options; this.element = options.element; }
    setLngLat(value) { this.position = value; return this; }
    addTo() { markers.push(this); return this; }
    setRotation(value) { this.rotation = value; return this; }
    remove() { this.removed = true; }
    getElement() { return this.element; }
  }
  const windowHandlers = {};
  const root = {innerHeight: 1000, scrollY: 0, document: {createElement: element, getElementById: id => nodes[id], querySelectorAll: () => [link, ...flightLinks],
    documentElement: {getAttribute: () => dark ? 'dark' : 'light'}},
    maplibregl: {Map: MapStub, Marker: MarkerStub, NavigationControl: class {
      onAdd() { const box = element(); box.children = [{title: 'Zoom in'}, {title: 'Zoom out'}]; return box; }
      onRemove() {}
    },
      LngLatBounds: class { constructor() { this.points = []; } extend(point) { this.points.push(point); } }},
    MutationObserver: class {constructor(callback) { observer = callback; } observe() {}},
    mymap: {invalidateSize() { invalidated++; }}, addEventListener(name, callback) { windowHandlers[name] = callback; }};
  vm.runInNewContext(fs.readFileSync(require.resolve('../../../static/js/route_globe.js'), 'utf8'), {window: root});
  return {flat, globe, status, mileage, link, flightLinks, markers,
    resize(height) { root.innerHeight = height; windowHandlers.resize(); },
    units(value) { nodes['distance-unit'].value = value; nodes['distance-unit-form'].handlers.distanceunitchange(); }, get map() { return map; },
    get constructed() { return constructed; }, get invalidated() { return invalidated; },
    click(mode) { const button = mode === 'map' ? mapButton : globeButton;
      toolbar.handlers.click({target: {closest: () => button}}); },
    dark() { dark = true; observer(); }};
}
const settle = () => new Promise(resolve => setImmediate(resolve));
test('flight detail globe follows its card height instead of setting a viewport height', async () => {
  const h = harness({cardHeight: true}); h.click('globe'); await settle();
  assert.equal(h.globe.style.height, undefined);
  h.resize(600);
  assert.equal(h.globe.style.height, undefined);
  h.click('map');
  assert.equal(h.flat.hidden, false);
});
test('resizing keeps detail globes tall while route archives still fit the remaining window', async () => {
  for (const [belowContent, height] of [[true, '420px'], [false, '326px']]) {
    const h = harness({belowContent}); h.click('globe'); await settle();
    h.resize(600);
    assert.equal(h.globe.style.height, height);
  }
});
test('globe uses only current payload, highlights groups, and restores the flat map', async () => {
  const h = harness();
  assert.equal(h.constructed, 0);
  h.click('globe'); h.click('globe'); await settle();
  assert.equal(h.constructed, 1);
  assert.equal(h.map.options.canvasContextAttributes.preserveDrawingBuffer, true);
  assert.equal(h.globe.style.height, '420px');
  h.map.handlers['style.load']();
  assert.equal(h.map.projection.type, 'globe');
  assert.deepEqual(Object.keys(h.map.sources.routes.data.features[0].properties), ['flight']);
  assert.equal(h.map.sources.routes.data.features[0].properties.flight, '7');
  h.link.handlers.mouseenter();
  assert.equal(h.map.paint['line-width'][2], 3);
  h.click('map'); assert.equal(h.flat.hidden, false); assert.equal(h.globe.hidden, true);
  assert.equal(h.invalidated, 1);
  h.click('globe'); assert.equal(h.constructed, 1); assert.equal(h.globe.style.height, '420px');
});
test('theme changes rebuild globe styling and restore routes without replacing the map', async () => {
  const h = harness(); h.click('globe'); await settle(); h.map.handlers['style.load']();
  h.dark();
  assert.equal(h.map.styleURL, 'https://tiles.openfreemap.org/styles/dark');
  assert.equal(h.constructed, 1);
  assert.equal(h.map.layers['airport-codes'].paint['text-color'], '#edf1f7');
  assert.equal(h.map.sources.routes.data.features.length, 1);
});
test('unsupported WebGL returns to a working flat map with clear feedback', async () => {
  const h = harness({unsupported: true}); h.click('globe'); await settle();
  assert.equal(h.flat.hidden, false); assert.equal(h.globe.hidden, true);
  assert.match(h.status.textContent, /still use the map/);
});

test('initial view fits outer airports tightly after globe projection and survives theme changes', async () => {
  const h = harness({points: [[170, 35], [-170, 45]]});
  h.click('globe'); await settle();
  assert.equal(h.map.fitted, undefined);
  h.map.handlers['style.load']();
  assert.equal(h.map.fitted.options.padding, 20);
  assert.equal(h.map.fitted.options.duration, 0);
  const longitudes = h.map.fitted.bounds.points.map(point => point[0]);
  assert.equal(Math.max(...longitudes) - Math.min(...longitudes), 20);
  h.dark();
  assert.equal(h.map.fitCount, 1);
});

test('globe land, water, routes, and airport colors match the flat-map palette in both themes', async () => {
  const h = harness(); h.click('globe'); await settle(); h.map.handlers['style.load']();
  assert.equal(h.map.layers.water.paint['fill-color'], '#aad3df');
  assert.equal(h.map.layers.background.paint['background-color'], '#f2efe9');
  assert.equal(h.map.layers['route-lines'].paint['line-color'], '#496b8a');
  assert.equal(h.map.layers['airport-codes'].paint['text-color'], '#344c65');
  h.dark();
  assert.equal(h.map.layers.water.paint['fill-color'], '#20353e');
  assert.equal(h.map.layers.background.paint['background-color'], '#1c1c18');
  assert.equal(h.map.layers['route-lines'].paint['line-color'], '#496b8a');
  assert.equal(h.map.layers['airport-points'].paint['circle-color'], '#edf1f7');
});

test('globe center control sits between the built-in zoom buttons', async () => {
  const h = harness(); h.click('globe'); await settle();
  assert.deepEqual(h.map.controls.children.map(button => button.title), ['Zoom in', 'Center Globe', 'Zoom out']);
  assert.match(h.map.controls.children[1].innerHTML, /width="18" height="18"/);
});

test('globe distance geometry merges return legs and follows the short dateline path', () => {
  const legs = routeLegLabels([[0,170],[0,-170],[0,170]]);
  assert.equal(legs.length, 1);
  assert.equal(legs[0].both, true);
  assert.ok(legs[0].distanceNM > 1200 && legs[0].distanceNM < 1202);
  assert.ok(Math.abs(legs[0].center[0] - 180) < 1e-8);
  assert.deepEqual(routeLegLabels([[0,0],[0,0]]), []);
});

test('globe pointers reverse when screen projection reverses while text stays upright', () => {
  assert.deepEqual(labelDirection({x:0,y:0},{x:10,y:0},false), {angle:0,direction:'right'});
  assert.deepEqual(labelDirection({x:10,y:0},{x:0,y:0},false), {angle:0,direction:'left'});
  assert.equal(labelDirection({x:0,y:0},{x:10,y:0},true).direction, 'both');
});

test('single globe routes show pointed distances and update orientation and units without recreating markers', async () => {
  const h = harness(); h.click('globe'); await settle(); h.map.handlers['style.load']();
  assert.equal(h.markers.length, 1);
  const marker = h.markers[0], label = marker.element.children[0];
  assert.equal(marker.options.opacityWhenCovered, 0);
  assert.match(label.className, /route-leg-distance--right/);
  assert.match(label.textContent, /NM$/);
  h.units('km'); assert.match(label.textContent, /km$/);
  h.map.project = ([lng,lat]) => ({x:-lng,y:lat});
  h.map.handlers.move(); assert.match(label.className, /route-leg-distance--left/);
  assert.equal(h.markers.length, 1);
  h.dark(); assert.equal(h.markers.length, 1);
});

test('globe overview creates distance markers only for the hovered route and clears them on leave', async () => {
  const h = harness({routes:{'7':[[0,0],[0,10],[0,0]],'8':[[10,0],[10,20]]}});
  h.click('globe'); await settle(); h.map.handlers['style.load']();
  assert.equal(h.markers.length, 0);
  h.map.handlers['mousemove:route-hit']({features:[{properties:{flight:'7'}}]});
  assert.equal(h.markers.length, 1);
  assert.match(h.markers[0].element.children[0].className, /route-leg-distance--both/);
  h.map.handlers['mousemove:route-hit']({features:[{properties:{flight:'7'}}]});
  assert.equal(h.markers.length, 1);
  h.map.handlers['mouseleave:route-hit']();
  assert.equal(h.markers[0].removed, true);
});


test('globe map hover selects matching records and groups, clearing on leave and view changes', async () => {
  const h = harness({routes:{'7':[[0,0],[0,10]],'8':[[0,0],[0,10]],'9':[[5,0],[5,10]]}});
  h.click('globe'); await settle(); h.map.handlers['style.load']();
  h.map.handlers['mousemove:route-hit']({features:[{properties:{flight:'7'}},{properties:{flight:'8'}}]});
  assert.deepEqual(h.flightLinks.map(item => item.selected), [true, true, false]);
  assert.equal(h.link.selected, true);
  h.map.handlers['mouseleave:route-hit']();
  assert.ok(h.flightLinks.every(item => !item.selected));
  h.map.handlers['mousemove:route-hit']({features:[{properties:{flight:'7'}}]});
  h.click('map');
  assert.ok(h.flightLinks.every(item => !item.selected));
  assert.equal(h.link.selected, false);
});
