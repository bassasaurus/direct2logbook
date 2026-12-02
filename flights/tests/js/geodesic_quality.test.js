const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const routeScript = fs.readFileSync(path.join(__dirname, '../../../static/js/leaflet/flight_route_highlight.js'), 'utf8');
const start = routeScript.indexOf('  function geodesicSteps(');
const stepSource = routeScript.slice(start, routeScript.indexOf('\n  routeIds.forEach', start)).trim();

// Exercise the actual vendored Vincenty generator, without a browser renderer.
function plugin() {
  function Polyline() {}
  Polyline.prototype.initialize = function (points) { this.points = points; };
  Polyline.prototype.setLatLngs = Polyline.prototype.initialize;
  Polyline.extend = spec => {
    function Layer(points, options) { spec.initialize.call(this, points, options); }
    Layer.prototype = {...spec};
    return Layer;
  };
  const L = {Polyline, GeoJSON: {geometryToLayer() {}}, extend: Object.assign,
    latLng: (first, second) => Array.isArray(first) ? {lat: first[0], lng: first[1]}
      : typeof first === 'object' ? first : {lat: first, lng: second}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../../static/js/leaflet/leaflet-geodesic.js'), 'utf8'), {L, console});
  return L;
}
function project({lat, lng}, zoom) {
  const sin = Math.sin(Math.max(-85.05112878, Math.min(85.05112878, lat)) * Math.PI / 180);
  const scale = 256 * 2 ** zoom;
  return [(lng + 180) / 360 * scale, (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * scale];
}
function deviation(point, segments, zoom) {
  const p = project(point, zoom);
  let closest = Infinity;
  for (const part of segments) {
    for (let i = 1; i < part.length; i++) {
      const a = project(part[i - 1], zoom), b = project(part[i], zoom);
      const dx = b[0] - a[0], dy = b[1] - a[1];
      const t = Math.max(0, Math.min(1, ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy || 1)));
      closest = Math.min(closest, Math.hypot(p[0]-a[0]-t*dx, p[1]-a[1]-t*dy));
    }
  }
  return closest;
}

test('adaptive geodesics retain endpoints and stay within one pixel of the 200-step paths', () => {
  const L = plugin();
  // Domestic, transatlantic, high latitude, and antimeridian routes.
  const routes = [[[29.98,-95.34],[33.94,-118.4]], [[40.64,-73.78],[51.47,-0.45]],
    [[61.17,-149.99],[60.32,24.96]], [[35.77,140.39],[37.62,-122.38]],
    [[40,-40],[50,5]], [[50,-40],[50,5]], [[-40,100],[-50,145]], [[0,10],[40,20]]];
  for (const points of routes) {
    const baseline = L.geodesic([points], {steps:200});
    const distance = baseline._vincenty_inverse(L.latLng(points[0]), L.latLng(points[1])).distance;
    for (const zoom of [4, 6, 10, 14]) {
      const chooseSteps = vm.runInNewContext('(' + stepSource + ')', {
        L: {latLng: () => ({distanceTo: () => distance})}, mymap: {getZoom: () => zoom},
      });
      const steps = chooseSteps(...points);
      const actual = L.geodesic([points], {steps});
      const first = actual.points[0][0], last = actual.points.at(-1).at(-1);
      assert.ok(Math.abs(first.lat-points[0][0]) < 1e-5 && Math.abs(first.lng-points[0][1]) < 1e-5);
      assert.ok(Math.abs(last.lat-points[1][0]) < 1e-5 && Math.abs(last.lng-points[1][1]) < 1e-5);
      const error = Math.max(...baseline.points.flat().map(point => deviation(point, actual.points, zoom)));
      assert.ok(error <= 1, `${JSON.stringify(points)} at zoom ${zoom}: ${error.toFixed(2)}px, ${steps} steps`);
    }
  }
});
