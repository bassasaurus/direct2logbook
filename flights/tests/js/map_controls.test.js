const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '../../../static/js/leaflet/', name), 'utf8');

test('distance controls stay in the shared toolbar, with overlay fallback for standalone maps', () => {
  const template = fs.readFileSync(path.join(__dirname, '../../../templates/blocks/map_mileage.html'), 'utf8');
  const script = template.match(/<script>([\s\S]*?)<\/script>/)[1];
  for (const inline of [true, false]) {
    const classes = new Set(['route-mileage-overlay']);
    const label = {hidden: true, classList: {add: value => classes.add(value), remove: value => classes.delete(value)}};
    const toolbar = {appendChild(value) {this.child = value;}};
    let overlayLabel;
    vm.runInNewContext(script, {
      document: {getElementById: id => id === 'route-map-distance' ? inline ? toolbar : null : label},
      mymap: {},
      L: {control: () => ({addTo() {overlayLabel = this.onAdd();}}),
        DomEvent: {disableClickPropagation() {}, disableScrollPropagation() {}}},
    });
    assert.equal(label.hidden, false);
    assert.equal(inline ? toolbar.child : overlayLabel, label);
    assert.equal(classes.has('route-mileage-inline'), inline);
    assert.equal(classes.has('route-mileage-overlay'), !inline);
  }
});

function popup(size, box) {
  let methods;
  const tip = {};
  const element = {style: {left: '-100px', bottom: '40px'}, getBoundingClientRect: () => box,
    querySelector: () => tip};
  const Popup = function () {};
  Popup.extend = value => { methods = value; return function () {}; };
  Popup.prototype._updateLayout = function () {};
  Popup.prototype._updatePosition = function () { element.style.left = '-100px'; element.style.bottom = '40px'; };
  vm.runInNewContext(read('airport_markers.js'), {L: {Popup}});
  const instance = {options: {}, getElement: () => element,
    _map: {getSize: () => size, getContainer: () => ({querySelectorAll: () => [], getBoundingClientRect: () => ({left: 100, top: 100, right: 100 + size.x, bottom: 100 + size.y})})}};
  methods._updateLayout.call(instance);
  methods._updatePosition.call(instance);
  return {instance, element, tip};
}

test('airport popup shifts inside each map edge without moving the map', () => {
  const topLeft = popup({x: 300, y: 250}, {left: 20, top: 50, right: 220, bottom: 180});
  assert.equal(topLeft.element.style.left, '-12px');
  assert.equal(topLeft.element.style.bottom, '-18px');
  assert.equal(topLeft.tip.hidden, true);
  const bottomRight = popup({x: 300, y: 250}, {left: 250, top: 270, right: 450, bottom: 400});
  assert.equal(bottomRight.element.style.left, '-158px');
  assert.equal(bottomRight.element.style.bottom, '98px');
  const inside = popup({x: 300, y: 250}, {left: 120, top: 120, right: 320, bottom: 250});
  assert.equal(inside.element.style.left, '-100px');
  assert.equal(inside.tip.hidden, false);
});

test('airport popup wraps and scrolls to fit small maps', () => {
  const result = popup({x: 180, y: 180}, {left: 110, top: 110, right: 270, bottom: 260});
  assert.equal(result.instance.options.maxWidth, 132);
  assert.equal(result.instance.options.minWidth, 132);
  assert.equal(result.instance.options.maxHeight, 116);
});

test('center button sits before zoom-out and restores complete route bounds', () => {
  const handlers = {};
  const button = {setAttribute(name, value) { this[name] = value; }};
  const minus = {};
  let placement, fitted, fallback;
  const map = {zoomControl: {getContainer: () => ({querySelector: () => minus,
    insertBefore: (node, before) => { placement = [node, before]; }})},
    fitBounds: (bounds, options) => { fitted = {bounds, options}; }, setView: (center, zoom) => { fallback = {center, zoom}; }};
  vm.runInNewContext(read('leaflet_config.js'), {
    document: {getElementById: () => null, querySelector: () => null, readyState: 'complete'},
    window: {addEventListener() {}, performance: {navigation: {type: 0}}, location: {}},
    L: {map: () => map, tileLayer: () => ({addTo() {}}), DomUtil: {create: () => button},
      DomEvent: {on: (_element, event, callback) => { handlers[event] = callback; }, stop() {}}}
  });
  assert.equal(placement[0], button);
  assert.equal(placement[1], minus);
  assert.equal(button['aria-label'], 'Center Map');
  handlers.click({});
  assert.equal(fallback.zoom, 2.1);
  const bounds = {isValid: () => true};
  map.routeMapHomeBounds = bounds;
  handlers.click({});
  assert.equal(fitted.bounds, bounds);
  assert.equal(fitted.options.maxZoom, 18);
});


test('hover information avoids sharing, distance, and zoom controls', () => {
  const Popup = function () {};
  Popup.extend = () => function () {};
  const context = {L: {Popup}};
  vm.runInNewContext(read('airport_markers.js'), context);
  const box = {left: 320, top: 115, right: 560, bottom: 245};
  const mapBox = {left: 0, top: 0, right: 600, bottom: 400};
  const controls = [
    {left: 300, top: 10, right: 590, bottom: 65},
    {left: 540, top: 80, right: 590, bottom: 220},
    {left: 10, top: 10, right: 45, bottom: 110},
  ];
  const offset = context.airportPopupOffset(box, mapBox, controls);
  assert.equal(offset.overlap, 0);
  assert.ok(box.left + offset.dx >= 8);
  assert.ok(box.right + offset.dx <= 592);
  assert.ok(box.top + offset.dy >= 8);
  assert.ok(box.bottom + offset.dy <= 392);
  assert.ok(offset.dx !== 0 || offset.dy !== 0);
});


test('an edge popup does not cover the source marker and trigger a hover loop', () => {
  const Popup = function () {};
  Popup.extend = () => function () {};
  const context = {L: {Popup}};
  vm.runInNewContext(read('airport_markers.js'), context);
  const box = {left: 390, top: 60, right: 630, bottom: 160};
  const marker = {left: 526, top: 146, right: 554, bottom: 174};
  const controls = [marker, {left: 550, top: 60, right: 590, bottom: 210},
    {left: 400, top: 10, right: 590, bottom: 50}];
  const offset = context.airportPopupOffset(box, {left: 0, top: 0, right: 600, bottom: 300}, controls);
  assert.equal(offset.overlap, 0);
  const touchesMarker = box.left + offset.dx < marker.right && box.right + offset.dx > marker.left &&
    box.top + offset.dy < marker.bottom && box.bottom + offset.dy > marker.top;
  assert.equal(touchesMarker, false);
});

test('airport visit dates retain their calendar day without UTC conversion', () => {
  const Popup = function () {};
  Popup.extend = () => function () {};
  class LocalDate extends Date {
    constructor(...args) { assert.equal(args.length,3); super(...args); }
  }
  const context = {L:{Popup}, Date:LocalDate};
  vm.runInNewContext(read('airport_markers.js'), context);
  assert.equal(context.airportVisitDate('2026-12-02'), 'Dec 2, 2026');
  assert.equal(context.airportVisitDate(null), '—');
  assert.equal(context.airportVisitDate('invalid'), '—');
});

test('airport popup displays first visit, last visit, and total as safe text', () => {
  let details;
  function element() {return {children:[], appendChild(child) {this.children.push(child);}, outerHTML:'<span></span>'};}
  const Popup = function () {};
  Popup.extend = () => class {setContent(value) {details=value; return this;}};
  const marker = {bindPopup() {}, on() {}};
  const context = {document:{createElement:element}, window:{matchMedia:()=>({matches:false})},
    L:{Popup, marker:()=>marker, divIcon:()=>({})}};
  vm.runInNewContext(read('airport_markers.js'), context);
  context.createAirportMarker({properties:{name:'Airport <test>',first_visit:'2020-01-01',last_visit:'2026-12-02',total_visits:1234}}, [0,0]);
  const history=details.children.find(node=>node.className==='airport-details-visits');
  assert.deepEqual(history.children.map(node=>node.textContent), ['First Visit: Jan 1, 2020','Last Visit: Dec 2, 2026','Total Visits: 1,234']);
  assert.equal(details.children[0].textContent,'Airport <test>');
});
