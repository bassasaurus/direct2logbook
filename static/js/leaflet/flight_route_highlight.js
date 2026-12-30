(function () {
  'use strict';
  var dataNode = document.getElementById('flight-map-data');
  if (!dataNode) return;
  var data = JSON.parse(dataNode.textContent);
  var layers = Object.create(null);
  var geometries = Object.create(null);
  var routeLabels = Object.create(null);
  var labelLegs = Object.create(null);
  var activeLabels = null;
  var mapHover = [];
  var routeIds = Object.keys(data.routes);
  var singleRoute = routeIds.length === 1;
  // Eight extra pixels on each side improve hover without widening the painted path.
  var routeRenderer = L.canvas({tolerance: 8});
  var links = document.querySelectorAll('[data-flight-id], [data-route-group]');
  var hovered = null;
  var focused = null;
  function distanceUnit() {
    var selector = document.getElementById('distance-unit');
    var units = {nm: [1, 'NM'], mi: [1852 / 1609.344, 'mi'], km: [1.852, 'km']};
    return units[selector && selector.value] || units.nm;
  }
  function updateMileage(ids) {
    if (!data.mileage) return;
    var value = document.getElementById('route-mileage-value');
    var excluded = document.getElementById('route-mileage-excluded');
    if (!value || !excluded) return;
    var total = data.mileage.total_nm;
    var missing = data.mileage.unavailable;
    if (ids && ids.length) {
      var known = 0;
      total = 0;
      missing = 0;
      ids.forEach(function (id) {
        var distance = data.mileage.distances[id];
        if (typeof distance === 'number' && Number.isFinite(distance)) {
          total += distance;
          known += 1;
        } else {
          missing += 1;
        }
      });
      if (!known) total = null;
    }
    var conversion = distanceUnit();
    value.textContent = total === null ? 'Unavailable' : (total * conversion[0]).toLocaleString('en-US', {
      minimumFractionDigits: 1, maximumFractionDigits: 1
    }) + ' ' + conversion[1];
    excluded.hidden = !missing;
    excluded.textContent = missing + ' flight' + (missing === 1 ? '' : 's') + ' excluded: unresolved route';
  }
  var bounds = L.latLngBounds([]);
  var airports = L.geoJSON(data.airports, {pointToLayer: createAirportMarker}).addTo(mymap);
  if (airports.getBounds().isValid()) bounds.extend(airports.getBounds());

  // Circle bounds depend on Leaflet's projection. Establish a view before
  // adding paths, including months containing only a local A-to-A flight.
  routeIds.forEach(function (id) {
    data.routes[id].forEach(function (point) { bounds.extend(point); });
  });
  if (bounds.isValid()) {
    mymap.fitBounds(bounds, {paddingTopLeft: [48, 64], paddingBottomRight: [64, 24], maxZoom: 11});
  } else {
    mymap.setView([20, 0], 2.1);
  }

  function legLabel(line, start, end, bothDirections) {
    // Geodesics can split at the antimeridian. Use the longer visible piece.
    var path = line.getLatLngs().reduce(function (longest, part) {
      return part.length > longest.length ? part : longest;
    }, []);
    var middle = Math.floor(path.length / 2);
    var before = mymap.project(path[middle - 1]);
    var after = mymap.project(path[middle]);
    var angle = Math.atan2(after.y - before.y, after.x - before.x) * 180 / Math.PI;
    // Keep the text upright regardless of the flight direction.
    var uprightAngle = (angle + 270) % 180 - 90;
    var direction = bothDirections ? 'both' : Math.cos((angle - uprightAngle) * Math.PI / 180) < 0 ? 'left' : 'right';
    angle = uprightAngle;
    var center = mymap.unproject(before.add(after).divideBy(2));
    var conversion = distanceUnit();
    var distance = (L.latLng(start).distanceTo(end) / 1852 * conversion[0])
      .toLocaleString('en-US', {maximumFractionDigits: 1});
    var icon = L.divIcon({
      className: '',
      iconSize: [0, 0],
      html: '<span class="route-leg-distance route-leg-distance--' + direction + ' position-absolute text-nowrap fw-semibold" ' +
        'style="transform: translate(-50%, -50%) rotate(' + angle + 'deg)">' +
        distance + ' ' + conversion[1] + '</span>'
    });
    return L.marker(center, {icon: icon, interactive: false, keyboard: false});
  }

  function showLabels(id) {
    if (id && labelLegs[id] && !routeLabels[id]) {
      var segments = Object.create(null);
      labelLegs[id].forEach(function (leg) {
        var startKey = JSON.stringify(leg.start), endKey = JSON.stringify(leg.end);
        var key = [startKey, endKey].sort().join('|');
        if (!segments[key]) segments[key] = {leg: leg, startKey: startKey, both: false};
        else if (segments[key].startKey !== startKey) segments[key].both = true;
      });
      routeLabels[id] = L.layerGroup(Object.keys(segments).map(function (key) {
        var segment = segments[key], leg = segment.leg;
        return legLabel(leg.line, leg.start, leg.end, segment.both);
      }));
    }
    var labels = routeLabels[id] || null;
    if (labels === activeLabels) return;
    if (activeLabels) mymap.removeLayer(activeLabels);
    if (labels) labels.addTo(mymap);
    activeLabels = labels;
  }

  function geodesicSteps(start, end) {
    // Mercator exaggerates polar curvature; retain the original detail for
    // high-latitude or very wide arcs rather than simplifying those paths.
    var longitudeSpan = Math.abs((end[1] - start[1] + 540) % 360 - 180);
    if (Math.max(Math.abs(start[0]), Math.abs(end[0])) >= 55 || longitudeSpan >= 120) return 200;
    var distance = L.latLng(start).distanceTo(end);
    if (distance >= 5000000 || Math.abs(end[1] - start[1]) > 180) return 200;
    var zoom = typeof mymap.getZoom === 'function' ? mymap.getZoom() : 4;
    var segment = 150000 / Math.pow(2, Math.max(0, zoom - 4) / 2);
    return Math.max(8, Math.min(200, Math.ceil(distance / segment)));
  }

  routeIds.forEach(function (id) {
    var points = data.routes[id];
    if (!points.length) return;
    var key = JSON.stringify(points), geometry = geometries[key];
    if (!geometry) {
      var options = {color: '#496b8a', weight: 1.5, opacity: .85, interactive: false, renderer: routeRenderer};
      geometry = {ids: [], legs: []};
      if (points.length >= 2) {
        options.interactive = true;
        var legs = [];
        for (var i = 1; i < points.length; i += 1) {
          var start = points[i - 1], end = points[i];
          var line = L.geodesic([[start, end]], Object.assign({}, options, {steps: geodesicSteps(start, end)}));
          legs.push(line);
          geometry.legs.push({line: line, start: start, end: end});
        }
        geometry.layer = L.featureGroup(legs);
      } else {
        options.interactive = true;
        options.radius = localFlightRadiusMeters;
        geometry.layer = L.circle(points[0], options);
      }
      geometry.layer.on('mouseover', function () { mapHover = geometry.ids; updateHighlight(); });
      geometry.layer.on('mouseout', function () { mapHover = []; updateHighlight(); });
      geometry.layer.addTo(mymap);
      geometries[key] = geometry;
      bounds.extend(geometry.layer.getBounds());
    }
    geometry.ids.push(id);
    labelLegs[id] = geometry.legs;
    layers[id] = geometry.layer;
  });
  if (singleRoute) showLabels(routeIds[0]);
  mymap.routeMapHomeBounds = bounds;
  if (bounds.isValid()) {
    mymap.fitBounds(bounds, {paddingTopLeft: [48, 64], paddingBottomRight: [64, 24], maxZoom: 18});
  } else {
    mymap.setView([20, 0], 2.1);
  }

  function updateHighlight() {
    var active = hovered || focused;
    var selectedIds = active && active.indexOf('group:') === 0
      ? (data.groups || {})[active.slice(6)] || [] : (Object.prototype.hasOwnProperty.call(data.routes, active) ? [active] : mapHover);
    updateMileage(selectedIds.length ? selectedIds : null);
    if (!selectedIds.some(function (id) { return !!layers[id]; })) active = null;
    var highlighting = !!active || mapHover.length > 0;
    var selectedSet = new Set(selectedIds);
    Object.keys(geometries).forEach(function (key) {
      var geometry = geometries[key];
      var selected = geometry.ids.some(function (id) { return selectedSet.has(id); });
      geometry.layer.setStyle({
        color: selected ? '#007bff' : '#496b8a',
        weight: selected ? 4 : 1.5,
        opacity: highlighting && !selected ? .2 : (selected ? 1 : .85)
      });
    });
    selectedIds.forEach(function (id) { if (layers[id]) layers[id].bringToFront(); });
    if (!singleRoute) showLabels(active ? (selectedIds.length === 1 ? selectedIds[0] : null) : mapHover[mapHover.length - 1]);
    airports.bringToFront();
    Array.prototype.forEach.call(links, function (link) {
      var selected = highlighting && (link.dataset.routeGroup
        ? ((data.groups || {})[link.dataset.routeGroup] || []).some(function (id) { return selectedSet.has(id); })
        : selectedIds.includes(link.dataset.flightId));
      link.classList.toggle('map-route-active', selected);
    });
  }

  Array.prototype.forEach.call(links, function (link) {
    var id = link.dataset.routeGroup ? 'group:' + link.dataset.routeGroup : link.dataset.flightId;
    link.addEventListener('mouseenter', function () { hovered = id; updateHighlight(); });
    link.addEventListener('mouseleave', function () { hovered = null; updateHighlight(); });
    link.addEventListener('focus', function () { focused = id; updateHighlight(); });
    link.addEventListener('blur', function () { focused = null; updateHighlight(); });
  });
  if (typeof setupDistanceUnits === 'function') {
    setupDistanceUnits(document.getElementById('distance-unit-form'), function () {
      if (activeLabels) mymap.removeLayer(activeLabels);
      activeLabels = null;
      routeLabels = Object.create(null);
      if (singleRoute) showLabels(routeIds[0]);
      updateHighlight();
    });
  }
  if (typeof mymap.on === 'function') mymap.on('zoomend', function () {
    var changed = false;
    Object.keys(geometries).forEach(function (key) {
      geometries[key].legs.forEach(function (leg) {
        var steps = geodesicSteps(leg.start, leg.end);
        if (steps !== leg.line.options.steps) {
          leg.line.options.steps = steps;
          leg.line.setLatLngs([[leg.start, leg.end]]);
          changed = true;
        }
      });
    });
    if (changed) {
      if (activeLabels) mymap.removeLayer(activeLabels);
      activeLabels = null;
      routeLabels = Object.create(null);
      if (singleRoute) showLabels(routeIds[0]);
      else updateHighlight();
    }
  });
  updateMileage(null);
}());
