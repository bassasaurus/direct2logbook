/* Optional Routes globe. The existing owner-scoped map payload remains authoritative. */
(function (root) {
  'use strict';
  function routeCoordinates(points) {
    var result = [];
    points.forEach(function (point, index) {
      var end = [point[1], point[0]];
      if (!index) { result.push(end); return; }
      var start = points[index - 1];
      function vector(p) {
        var lat = p[0] * Math.PI / 180, lon = p[1] * Math.PI / 180;
        return [Math.cos(lat) * Math.cos(lon), Math.cos(lat) * Math.sin(lon), Math.sin(lat)];
      }
      var a = vector(start), b = vector(point);
      var angle = Math.acos(Math.max(-1, Math.min(1, a.reduce(function (sum, v, i) { return sum + v * b[i]; }, 0))));
      var steps = Math.max(1, Math.ceil(angle * 180 / Math.PI / 2));
      for (var step = 1; step <= steps; step++) {
        var t = step / steps, coordinate;
        if (Math.abs(Math.sin(angle)) < 1e-8) {
          coordinate = [start[1] + (point[1] - start[1]) * t, start[0] + (point[0] - start[0]) * t];
        } else {
          var left = Math.sin((1 - t) * angle) / Math.sin(angle), right = Math.sin(t * angle) / Math.sin(angle);
          var v = a.map(function (value, i) { return value * left + b[i] * right; });
          coordinate = [Math.atan2(v[1], v[0]) * 180 / Math.PI, Math.atan2(v[2], Math.hypot(v[0], v[1])) * 180 / Math.PI];
        }
        // Keep consecutive longitudes continuous across the international date line.
        var previous = result[result.length - 1][0];
        while (coordinate[0] - previous > 180) coordinate[0] -= 360;
        while (coordinate[0] - previous < -180) coordinate[0] += 360;
        result.push(coordinate);
      }
    });
    return result;
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {routeCoordinates: routeCoordinates};
  if (!root.document) return;
  var document = root.document, toolbar = document.getElementById('route-map-view');
  if (!toolbar) return;
  var flat = document.getElementById('mapid'), globeElement = document.getElementById('route-globe');
  var stage = flat.parentElement, status = document.getElementById('route-globe-status');
  var data = JSON.parse(document.getElementById('flight-map-data').textContent);
  var globe, loading, initialViewSet = false, mode = 'map';
  var hovered = null, focused = null;
  function isDark() { return document.documentElement.getAttribute('data-bs-theme') === 'dark'; }
  function styleURL() { return 'https://tiles.openfreemap.org/styles/' + (isDark() ? 'dark' : 'positron'); }
  function matchMapPalette() {
    var dark = isDark();
    var colors = dark ? {
      land: '#1c1c18', water: '#20353e', park: '#263329', wood: '#28382b',
      residential: '#242521', ice: '#303439', label: '#969da3', halo: '#181e25'
    } : {
      land: '#f2efe9', water: '#aad3df', park: '#cdebb0', wood: '#add19e',
      residential: '#e0dfdf', ice: '#eef5f7', label: '#555b60', halo: '#f2efe9'
    };
    globe.getStyle().layers.forEach(function (layer) {
      if (layer.type === 'background') globe.setPaintProperty(layer.id, 'background-color', colors.land);
      if (layer.type === 'fill') {
        var color = layer.id === 'water' ? colors.water
          : /park/.test(layer.id) ? colors.park : /wood/.test(layer.id) ? colors.wood
          : /ice|glacier/.test(layer.id) ? colors.ice
          : /residential|building/.test(layer.id) ? colors.residential
          : layer.id === 'road_area_pier' ? colors.land : null;
        if (color) globe.setPaintProperty(layer.id, 'fill-color', color);
      }
      if (layer.type === 'symbol' && layer.paint && layer.paint['text-color']) {
        globe.setPaintProperty(layer.id, 'text-color', colors.label);
        globe.setPaintProperty(layer.id, 'text-halo-color', colors.halo);
      }
    });
  }
  function highlight() {
    if (!globe || !globe.getLayer('route-lines')) return;
    var link = hovered || focused;
    var ids = link ? (link.dataset.routeGroup ? (data.groups || {})[link.dataset.routeGroup] || [] : [link.dataset.flightId]) : [];
    var match = ['in', ['get', 'flight'], ['literal', ids]];
    globe.setPaintProperty('route-lines', 'line-color', ids.length ? ['case', match, '#007bff', '#496b8a'] : '#496b8a');
    globe.setPaintProperty('route-lines', 'line-width', ids.length ? ['case', match, 3, 1] : 1.5);
    globe.setPaintProperty('route-lines', 'line-opacity', ids.length ? ['case', match, 1, 0.2] : 0.85);
  }
  function home() {
    var points = data.airports.features.map(function (f) { return f.geometry.coordinates; });
    // Center the filtered airports, then fit their outer edges with minimal clearance.
    var x = 0, y = 0, z = 0;
    points.forEach(function (p) {
      var lat = p[1] * Math.PI / 180, lon = p[0] * Math.PI / 180;
      x += Math.cos(lat) * Math.cos(lon); y += Math.cos(lat) * Math.sin(lon); z += Math.sin(lat);
    });
    var center = points.length ? [Math.atan2(y, x) * 180 / Math.PI, Math.atan2(z, Math.hypot(x, y)) * 180 / Math.PI] : [-98, 35];
    if (points.length < 2) {
      globe.jumpTo({center: center, zoom: points.length ? 8 : 1.35, bearing: 0, pitch: 0});
      return;
    }
    var bounds = new root.maplibregl.LngLatBounds();
    points.forEach(function (point) {
      var longitude = point[0];
      while (longitude - center[0] > 180) longitude -= 360;
      while (longitude - center[0] < -180) longitude += 360;
      bounds.extend([longitude, point[1]]);
    });
    globe.fitBounds(bounds, {padding: 20, maxZoom: 8, bearing: 0, pitch: 0, duration: 0});
  }
  function loadLibrary() {
    if (root.maplibregl) return Promise.resolve();
    if (!loading) loading = new Promise(function (resolve, reject) {
      var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = toolbar.dataset.globeStyle; document.head.appendChild(css);
      var script = document.createElement('script'); script.src = toolbar.dataset.globeScript;
      script.onload = resolve; script.onerror = function () { reject(new Error('Unable to load the globe')); };
      document.head.appendChild(script);
    }).catch(function (error) { loading = null; throw error; });
    return loading;
  }
  function createGlobe() {
    globe = new root.maplibregl.Map({container: globeElement, center: [-98, 35], zoom: 1.35,
      maxZoom: 16, canvasContextAttributes: {preserveDrawingBuffer: true}, attributionControl: true, style: styleURL()});
    var navigation = new root.maplibregl.NavigationControl({showCompass: false});
    globe.addControl({onAdd: function (map) {
      var box = navigation.onAdd(map);
      var button = document.createElement('button'); button.type = 'button'; button.className = 'route-globe-center';
      button.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 1v5m0 12v5M1 12h5m12 0h5"/></svg>';
      button.setAttribute('aria-label', 'Center Globe'); button.title = 'Center Globe'; button.addEventListener('click', home);
      box.insertBefore(button, box.querySelector('.maplibregl-ctrl-zoom-out'));
      return box;
    }, onRemove: function () { navigation.onRemove(); }}, 'top-left');
    globe.on('style.load', function () {
      globe.setProjection({type: 'globe'});
      matchMapPalette();
      var features = Object.keys(data.routes).filter(function (id) { return data.routes[id].length > 1; }).map(function (id) {
        return {type: 'Feature', properties: {flight: id}, geometry: {type: 'LineString', coordinates: routeCoordinates(data.routes[id])}};
      });
      globe.addSource('routes', {type: 'geojson', data: {type: 'FeatureCollection', features: features}});
      globe.addLayer({id: 'route-lines', type: 'line', source: 'routes', paint: {'line-color': '#496b8a', 'line-width': 1.5, 'line-opacity': 0.85}});
      globe.addSource('airports', {type: 'geojson', data: data.airports});
      globe.addLayer({id: 'airport-points', type: 'circle', source: 'airports', paint: {'circle-radius': 4, 'circle-color': isDark() ? '#edf1f7' : '#fff', 'circle-stroke-color': isDark() ? '#a8c7ff' : '#344c65', 'circle-stroke-width': 1}});
      globe.addLayer({id: 'airport-codes', type: 'symbol', source: 'airports', layout: {
        'text-field': ['coalesce', ['get', 'iata'], ['get', 'icao']], 'text-font': ['Noto Sans Regular'],
        'text-size': 12, 'text-offset': [0, 1.1], 'text-anchor': 'top'
      }, paint: {'text-color': isDark() ? '#edf1f7' : '#344c65', 'text-halo-color': isDark() ? '#0f131a' : '#fff', 'text-halo-width': 2}});
      if (!initialViewSet) { home(); initialViewSet = true; }
      highlight(); status.hidden = true;
    });
    globe.on('click', 'airport-points', function (event) {
      var feature = event.features[0], p = feature.properties, content = document.createElement('div');
      var title = document.createElement('strong'); title.textContent = (p.iata || p.icao || '') + ' — ' + (p.name || '');
      content.appendChild(title);
      new root.maplibregl.Popup({maxWidth: '260px'}).setLngLat(feature.geometry.coordinates).setDOMContent(content).addTo(globe);
    });
    globe.on('error', function () { if (globe && !globe.getStyle()) failure(); });
    globe.on('webglcontextlost', function () { failure(); });
  }
  function selectMode(next) {
    mode = next;
    toolbar.querySelectorAll('button').forEach(function (button) {
      var active = button.dataset.routeView === next;
      button.setAttribute('aria-pressed', String(active));
      button.classList.toggle('btn-secondary', active); button.classList.toggle('btn-outline-secondary', !active);
    });
    var actions = document.getElementById('route-map-actions');
    if (next === 'globe') {
      if (!flat.hidden) globeElement.style.height = flat.getBoundingClientRect().height + 'px';
      flat.hidden = true; globeElement.hidden = false; stage.classList.add('globe-visible');
      if (actions) stage.appendChild(actions);
      if (globe) globe.resize();
    } else {
      globeElement.hidden = true; flat.hidden = false; stage.classList.remove('globe-visible');
      if (actions) flat.appendChild(actions);
      if (root.mymap) root.mymap.invalidateSize();
    }
  }
  root.snapshotRouteGlobe = function () {
    if (mode !== 'globe') return null;
    if (!globe || !globe.loaded()) throw new Error('Globe is still loading');
    var canvas = globe.getCanvas(), box = globeElement.getBoundingClientRect();
    var attribution = globeElement.querySelector('.maplibregl-ctrl-attrib-inner');
    return {width: box.width, height: box.height,
      scale: Math.max(1, Math.min(2, 1600 / Math.max(box.width, box.height))),
      image: canvas.toDataURL('image/png'), dark: isDark(),
      attribution: attribution ? attribution.textContent : 'OpenFreeMap © OpenMapTiles © OpenStreetMap contributors'};
  };
  function failure() {
    selectMode('map'); status.textContent = 'Globe is unavailable in this browser. You can still use the map.'; status.hidden = false;
    if (globe) { globe.remove(); globe = null; initialViewSet = false; }
  }
  toolbar.addEventListener('click', function (event) {
    var button = event.target.closest('[data-route-view]'); if (!button) return;
    if (button.dataset.routeView === 'map') { selectMode('map'); status.hidden = true; return; }
    if (globe) { selectMode('globe'); return; }
    status.textContent = 'Loading globe'; status.hidden = false; mode = 'globe';
    loadLibrary().then(function () {
      if (mode !== 'globe') return;
      if (globe) { selectMode('globe'); return; }
      selectMode('globe'); createGlobe();
    }).catch(failure);
  });
  document.querySelectorAll('[data-flight-id], [data-route-group]').forEach(function (link) {
    link.addEventListener('mouseenter', function () { hovered = link; highlight(); });
    link.addEventListener('mouseleave', function () { hovered = null; highlight(); });
    link.addEventListener('focus', function () { focused = link; highlight(); });
    link.addEventListener('blur', function () { focused = null; highlight(); });
  });
  new root.MutationObserver(function () {
    if (globe) globe.setStyle(styleURL(), {diff: false});
  }).observe(document.documentElement, {attributes: true, attributeFilter: ['data-bs-theme']});
  root.addEventListener('resize', function () {
    if (mode !== 'globe' || !globe) return;
    // Reuse the flat map's viewport-aware sizing without making it visible.
    var top = globeElement.getBoundingClientRect().top + root.scrollY;
    globeElement.style.height = Math.max(180, Math.min(1000, root.innerHeight * 0.7, root.innerHeight - top - 24)) + 'px';
    globe.resize();
  });
}(typeof window !== 'undefined' ? window : globalThis));
