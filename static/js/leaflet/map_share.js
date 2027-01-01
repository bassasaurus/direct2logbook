(function (root) {
  'use strict';
  var website = 'https://www.direct2logbook.com';

  function watermark(canvas, _scale, icon, dark) {
    var context = canvas.getContext('2d');
    var text = 'www.direct2logbook.com';
    context.save();
    // html2canvas leaves its scale on the context; draw in output pixels.
    context.setTransform(1, 0, 0, 1, 0, 0);
    // Size the whole brand block relative to the exported image, not capture DPI.
    var brandScale = canvas.width / 1000;
    var fontSize = 22 * brandScale;
    context.font = '500 ' + fontSize + 'px sans-serif';
    var iconSpace = icon ? 76 * brandScale : 0;
    var available = canvas.width - 16 * brandScale - iconSpace, measured = context.measureText(text).width;
    if (available > 0 && measured > available) {
      context.font = '500 ' + (fontSize * available / measured) + 'px sans-serif';
    }
    var x = 8 * brandScale, y = canvas.height - 8 * brandScale;
    context.fillStyle = dark ? '#edf1f7' : '#202936';
    context.globalAlpha = 0.5;
    context.shadowColor = dark ? 'rgba(0,0,0,0.9)' : 'rgba(255,255,255,0.9)';
    context.shadowBlur = 1.5 * brandScale;
    context.textAlign = 'left';
    context.textBaseline = 'bottom';
    if (icon) {
      var iconWidth = 64 * brandScale, iconHeight = iconWidth * ((icon.height || 1) / (icon.width || 1));
      context.drawImage(icon, x, y - iconHeight, iconWidth, iconHeight);
    }
    context.fillText(text, x + iconSpace, y);
    context.restore();
    return canvas;
  }

  function dateHeading(canvas, text, scale, dark, alignment, maxWidth) {
    if (!text) return;
    var context = canvas.getContext('2d'); context.save(); context.setTransform(1, 0, 0, 1, 0, 0);
    context.font = '600 ' + 20 * scale + 'px sans-serif';
    var width = context.measureText(text).width, available = maxWidth || canvas.width - 16 * scale;
    if (width > available && available > 0) context.font = '600 ' + 20 * scale * available / width + 'px sans-serif';
    context.fillStyle = dark ? '#edf1f7' : '#202936';
    context.shadowColor = dark ? '#101923' : '#fff'; context.shadowBlur = 3 * scale;
    context.textAlign = alignment || 'left'; context.textBaseline = 'top';
    context.fillText(text, alignment === 'right' ? canvas.width - 8 * scale : 8 * scale, 8 * scale); context.restore();
  }

  // html2canvas does not support CSS drop-shadow. Paint the full pointed
  // silhouette on the output canvas so the outline includes its arrow tips.
  function drawDistanceLabels(canvas, labels, scale, dark) {
    if (!labels.length) return canvas;
    var context = canvas.getContext('2d');
    labels.forEach(function (label) {
      context.save(); context.setTransform(scale, 0, 0, scale, 0, 0);
      context.translate(label.x, label.y); context.rotate(label.angle * Math.PI / 180);
      context.font = label.font || '600 12px Arial, sans-serif';
      var height = label.height || 18, width = label.width || context.measureText(label.text).width + 8.4;
      var x = width / 2, y = height / 2, tip = height * .8660254;
      var left = label.direction === 'left' || label.direction === 'both';
      var right = label.direction === 'right' || label.direction === 'both';
      context.beginPath(); context.moveTo(-x, -y); context.lineTo(x, -y);
      if (right) context.lineTo(x + tip, 0);
      context.lineTo(x, y); context.lineTo(-x, y);
      if (left) context.lineTo(-x - tip, 0);
      context.closePath(); context.fillStyle = dark ? '#191f29' : '#fff';
      context.strokeStyle = dark ? '#fff' : '#000'; context.lineWidth = .75;
      context.lineJoin = 'round'; context.fill(); context.stroke();
      context.fillStyle = dark ? '#edf1f7' : '#212529';
      context.textAlign = 'center'; context.textBaseline = 'middle';
      context.fillText(label.text, 0, 0); context.restore();
    });
    return canvas;
  }

  function mapDistanceLabels(host, environment) {
    if (!host.querySelectorAll) return [];
    var bounds = host.getBoundingClientRect();
    return Array.from(host.querySelectorAll('.route-leg-distance')).map(function (label) {
      var rect = label.getBoundingClientRect(), style = environment.getComputedStyle(label);
      var matrix = style.transform.match(/^matrix\(([^)]+)\)/);
      var values = matrix ? matrix[1].split(',').map(Number) : [1, 0];
      return {text: label.textContent, x: rect.left + rect.width / 2 - bounds.left,
        y: rect.top + rect.height / 2 - bounds.top, width: label.offsetWidth, height: label.offsetHeight,
        angle: Math.atan2(values[1], values[0]) * 180 / Math.PI, font: style.font,
        direction: label.classList.contains('route-leg-distance--both') ? 'both'
          : label.classList.contains('route-leg-distance--left') ? 'left' : 'right'};
    });
  }

  function payload(file) { return {files: [file], title: 'Direct2Logbook Map', text: website}; }

  function ignored(element) {
    return element.classList && (
      element.classList.contains('leaflet-control') && !element.classList.contains('leaflet-control-attribution')
      || element.classList.contains('leaflet-popup-pane')
    );
  }

  var renderer, brandIconPromise, imageUrl, file, generation = 0, renderSequence = 0;
  if (typeof module !== 'undefined' && module.exports) module.exports = {
    exportScale: exportScale, drawDistanceLabels: drawDistanceLabels, watermark: watermark, dateHeading: dateHeading, payload: payload, ignored: ignored, snapshotView: snapshotView, captureMap: captureMap, captureGlobe: captureGlobe,
  };
  if (!root.document) return;
  var document = root.document, source = document.currentScript.getAttribute('data-map-renderer');
  var brandIconSource = document.currentScript.getAttribute('data-map-brand-icon');
  // Bound both the long edge and the area including the optional report.
  function exportScale(width, height) {
    return Math.min(4, 3200 / Math.max(width, height), Math.sqrt(11000000 / (width * (height + .51 * width))));
  }

  function snapshotView(map, environment) {
    environment = environment || root;
    var size = map.getSize(), center = map.getCenter();
    if (!(size.x > 0 && size.y > 0)) throw new Error('Map is not visible');
    return {width: size.x, height: size.y, center: {lat: center.lat, lng: center.lng}, zoom: map.getZoom(),
      scale: exportScale(size.x, size.y),
      windowWidth: environment.innerWidth || size.x, windowHeight: environment.innerHeight || size.y};
  }

  async function captureMap(map, capture, options) {
    options = options || {};
    var environment = options.environment || root;
    var view = options.view || snapshotView(map, environment);
    var document = environment.document;
    // Render separately so changing export dimensions never moves the live map.
    var L = environment.L, host = document.createElement('div');
    host.id = 'map-share-render-' + (++renderSequence); host.className = 'map-export-map';
    host.style.width = view.width + 'px'; host.style.height = view.height + 'px';
    host.setAttribute('data-bs-theme', 'light'); host.setAttribute('aria-hidden', 'true');
    document.body.appendChild(host);
    var exported = L.map(host, {preferCanvas: true, zoomControl: false, zoomSnap: 0,
      minZoom: map.getMinZoom(), maxZoom: map.getMaxZoom(), attributionControl: true,
      dragging: false, scrollWheelZoom: false, fadeAnimation: false, zoomAnimation: false});
    try {
      // Keep tile provider credits without the Leaflet prefix on shared images.
      exported.attributionControl.setPrefix(false);
      exported.setView(view.center, view.zoom, {animate: false});
      var ready = [];
      map.eachLayer(function (layer) {
        var options = Object.assign({}, layer.options, {interactive: false});
        delete options.renderer;
        if (layer instanceof L.TileLayer) {
          // Use the next native tile level at half CSS size without changing bounds.
          if (view.scale >= 1.8 && Math.round(view.zoom) < map.getMaxZoom()
              && (options.tileSize || 256) === 256 && !options.zoomOffset) {
            options.tileSize = 128;
            options.zoomOffset = 1;
          }
          var tile = L.tileLayer(layer._url, Object.assign(options, {crossOrigin: true}));
          ready.push(new Promise(function (resolve, reject) {
            var failed = false, timer = setTimeout(function () { reject(new Error('tiles')); }, 15000);
            tile.on('tileerror', function () { failed = true; });
            tile.on('load', function () { clearTimeout(timer); failed ? reject(new Error('tiles')) : resolve(); });
          }));
          tile.addTo(exported);
        } else if (layer instanceof L.Circle) {
          L.circle(layer.getLatLng(), Object.assign(options, {radius: layer.getRadius()})).addTo(exported);
        } else if (layer instanceof L.Polyline) {
          L.polyline(layer.getLatLngs(), options).addTo(exported);
        } else if (layer instanceof L.Marker) {
          L.marker(layer.getLatLng(), options).addTo(exported);
        }
      });
      // Preserve the live center and zoom; export dimensions must not trigger
      // a separate airport fit or add zoom to the user's chosen view.
      if (!ready.length) throw new Error('tiles');
      await Promise.all(ready);
      // Let Leaflet's canvas renderer paint the copied routes before capture.
      await new Promise(function (resolve) { environment.requestAnimationFrame(function () { environment.requestAnimationFrame(resolve); }); });
      var labels = mapDistanceLabels(host, environment);
      var canvas = await capture(host, {useCORS: true, allowTaint: false, logging: false, scale: view.scale,
        width: view.width, height: view.height, windowWidth: view.windowWidth, windowHeight: view.windowHeight,
        backgroundColor: '#fff', imageTimeout: 15000, ignoreElements: ignored,
        onclone: function (copy) {
          var clonedMap = copy.getElementById(host.id);
          clonedMap.style.left = '0';
          // The image renderer can retain the source page's dark backgrounds
          // while resolving text against the light export. Pin both colors.
          clonedMap.querySelectorAll('.route-leg-distance').forEach(function (label) {
            label.style.visibility = 'hidden';
            label.style.setProperty('--route-label-fill', '#fff', 'important');
            label.style.setProperty('background-color', '#fff', 'important');
            label.style.setProperty('color', '#212529', 'important');
          });
        }});
      return drawDistanceLabels(canvas, labels, view.scale, false);
    } finally { exported.remove(); host.remove(); }
  }

  async function captureGlobe(view, capture, options) {
    var environment = options && options.environment || root, document = environment.document;
    var host = document.createElement('div');
    host.id = 'globe-share-render-' + (++renderSequence); host.className = 'map-export-map';
    host.style.width = view.width + 'px'; host.style.height = view.height + 'px';
    host.style.background = view.dark ? '#101923' : '#e9eef4';
    host.setAttribute('data-bs-theme', view.dark ? 'dark' : 'light'); host.setAttribute('aria-hidden', 'true');
    var image = document.createElement('img');
    image.style.width = '100%'; image.style.height = '100%'; image.style.display = 'block';
    var attribution = document.createElement('div');
    attribution.textContent = view.attribution; attribution.className = 'globe-export-attribution';
    attribution.style.color = view.dark ? '#edf1f7' : '#212529';
    attribution.style.background = 'transparent'; attribution.style.opacity = '0.7';
    attribution.style.textShadow = view.dark ? '0 1px 2px #101923' : '0 1px 2px #fff';
    host.appendChild(image); host.appendChild(attribution);
    (view.labels || []).forEach(function (item) {
      var label = document.createElement('span');
      var direction = ['left', 'right', 'both'].includes(item.direction) ? item.direction : 'right';
      label.className = 'route-leg-distance route-leg-distance--' + direction;
      label.textContent = item.text;
      Object.assign(label.style, {position: 'absolute', left: item.x + 'px', top: item.y + 'px',
        transform: 'translate(-50%, -50%) rotate(' + item.angle + 'deg)', font: '600 12px/1.5 Arial, sans-serif',
        color: view.dark ? '#edf1f7' : '#212529'});
      label.style.setProperty('--route-label-fill', view.dark ? '#191f29' : '#fff');
      host.appendChild(label);
    });
    document.body.appendChild(host);
    try {
      var ready = new Promise(function (resolve, reject) { image.onload = resolve; image.onerror = reject; });
      image.src = view.image; await ready;
      var canvas = await capture(host, {useCORS: true, logging: false, scale: view.scale, width: view.width, height: view.height,
        backgroundColor: view.dark ? '#101923' : '#e9eef4',
        onclone: function (copy) {
          var cloned = copy.getElementById(host.id); cloned.style.left = '0';
          cloned.querySelectorAll('.route-leg-distance').forEach(function (label) { label.style.visibility = 'hidden'; });
        }});
      return drawDistanceLabels(canvas, view.labels || [], view.scale, view.dark);
    } finally { host.remove(); }
  }

  function trimBrandIcon(image) {
    var canvas = document.createElement('canvas'); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
    var context = canvas.getContext('2d'); context.drawImage(image, 0, 0);
    var pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
    var left = canvas.width, right = -1, top = canvas.height, bottom = -1;
    for (var y = 0; y < canvas.height; y++) for (var x = 0; x < canvas.width; x++) {
      if (pixels[(y * canvas.width + x) * 4 + 3] > 10) {
        left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
      }
    }
    if (right < left) return image;
    var cropped = document.createElement('canvas'); cropped.width = right - left + 1; cropped.height = bottom - top + 1;
    cropped.getContext('2d').drawImage(canvas, left, top, cropped.width, cropped.height, 0, 0, cropped.width, cropped.height);
    return cropped;
  }

  function loadBrandIcon() {
    if (!brandIconSource) return Promise.resolve(null);
    if (!brandIconPromise) brandIconPromise = new Promise(function (resolve) {
      var image = new root.Image();
      image.crossOrigin = 'anonymous';
      image.onload = function () {
        try { resolve(trimBrandIcon(image)); } catch (_) { resolve(image); }
      };
      // A temporary image failure should not prevent sharing the map itself.
      image.onerror = function () { brandIconPromise = null; resolve(null); };
      image.src = brandIconSource;
    });
    return brandIconPromise;
  }

  function loadRenderer() {
    if (root.html2canvas) return Promise.resolve(root.html2canvas);
    if (!renderer) renderer = new Promise(function (resolve, reject) {
      var script = document.createElement('script');
      script.src = source;
      script.onload = function () { resolve(root.html2canvas); };
      script.onerror = function () { renderer = null; script.remove(); reject(new Error('renderer')); };
      document.head.appendChild(script);
    });
    return renderer;
  }

  function setup() {
    var map = root.mymap;
    if (!map || !root.bootstrap) return;
    var node = document.getElementById('flight-map-data');
    var data = node && JSON.parse(node.textContent);
    var panel = document.createElement('div');
    panel.className = 'modal fade'; panel.tabIndex = -1;
    panel.setAttribute('aria-labelledby', 'map-share-title');
    panel.innerHTML = '<div class="modal-dialog map-share-dialog modal-dialog-centered"><div class="modal-content">'
      + '<div class="modal-header"><h5 class="modal-title" id="map-share-title">Share Map</h5><button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>'
      + '<div class="modal-body"><p data-map-share-status role="status" aria-live="polite"></p><img class="map-share-preview" alt="Map image with a Direct2Logbook watermark" hidden>'
      + '<p class="small text-muted mt-2 mb-0" data-map-share-help hidden></p></div>'
      + '<label class="px-3 pb-2" hidden><input type="checkbox" data-report checked> Include flight stats</label>'
      + '<div class="modal-footer map-share-actions"><button type="button" class="btn btn-primary" data-map-share-send hidden>Share Image</button>'
      + '<button type="button" class="btn btn-outline-primary" data-map-share-copy hidden>Copy Image</button>'
      + '<a class="btn btn-outline-primary" data-map-share-download download="Direct2Logbook-Map.png" hidden>Download Image</a>'
      + '</div></div></div>';
    document.body.appendChild(panel);
    var modal = new root.bootstrap.Modal(panel), preview = panel.querySelector('img');
    var status = panel.querySelector('[data-map-share-status]'), help = panel.querySelector('[data-map-share-help]');
    var share = panel.querySelector('[data-map-share-send]'), download = panel.querySelector('[data-map-share-download]'), copy = panel.querySelector('[data-map-share-copy]');

    var toggle = panel.querySelector('[data-report]');
    var canReport = Boolean(data && data.export_stats && root.routeMapReport);
    var snapshot;
    toggle.addEventListener('change', function () { prepare(true); });

    copy.addEventListener('click', async function () {
      if (!file) return;
      copy.disabled = true;
      try {
        await root.navigator.clipboard.write([new root.ClipboardItem({'image/png': file})]);
        status.textContent = 'Image Copied. Paste It into Your Post.';
      } catch (_) { status.textContent = 'Could Not Copy the Image. Download It Instead.'; }
      finally { copy.disabled = false; }
    });

    share.addEventListener('click', async function () {
      if (!file) return;
      share.disabled = true;
      try { await root.navigator.share(payload(file)); status.textContent = 'Image Sent to the Share Menu.'; }
      catch (error) { if (error.name !== 'AbortError') status.textContent = 'Sharing Is Unavailable. Download the Image Instead.'; }
      finally { share.disabled = false; }
    });
    panel.addEventListener('hidden.bs.modal', function () {
      generation += 1; snapshot = null; file = null; preview.removeAttribute('src'); download.removeAttribute('href');
      if (imageUrl) { root.URL.revokeObjectURL(imageUrl); imageUrl = null; }
    });

    async function prepare(reuse) {
      var current = ++generation;
      file = null; preview.hidden = true; share.hidden = true; download.hidden = true; copy.hidden = true; help.hidden = true;
      toggle.parentElement.hidden = true;
      status.textContent = 'Preparing Map Image…';
      try {
        if (reuse !== true || !snapshot) {
          snapshot = null;
          var globeView = root.snapshotRouteGlobe ? await root.snapshotRouteGlobe(exportScale) : null;
          var view = globeView || snapshotView(map);
          var range = document.querySelector('[data-map-share-range]');
          var dateRange = range ? range.getAttribute('data-map-share-range').replace(/\s+/g, ' ').trim() : '';
          var distance = document.getElementById('route-mileage-value');
          var units = document.getElementById('distance-unit');
          var selectedDistance = distance ? distance.textContent.trim() : '';
          var unit = units ? units.value : 'nm';
          modal.show();
          var assets = await Promise.all([loadRenderer(), loadBrandIcon()]);
          var base = globeView ? await captureGlobe(globeView, assets[0]) : await captureMap(map, assets[0], {view: view});
          if (current !== generation) return;
          var dark = Boolean(globeView && globeView.dark);
          snapshot = {base: base, dark: dark, unit: unit, range: dateRange, distance: selectedDistance,
            icon: assets[1], scale: base.width / view.width};
        }
        var canvas;
        if (canReport && toggle.checked) {
          canvas = root.routeMapReport(snapshot.base, data.export_stats, data.mileage, snapshot.unit,
            snapshot.dark, snapshot.range, snapshot.icon);
        } else {
          // Keep the source clean when switching between plain and illustrated exports.
          canvas = document.createElement('canvas');
          canvas.width = snapshot.base.width;
          canvas.height = snapshot.base.height;
          canvas.getContext('2d').drawImage(snapshot.base, 0, 0);
          watermark(canvas, snapshot.scale, snapshot.icon, snapshot.dark);
          var half = (canvas.width - 24 * snapshot.scale) / 2;
          dateHeading(canvas, snapshot.range, snapshot.scale, snapshot.dark, 'left', snapshot.distance ? half : null);
          dateHeading(canvas, snapshot.distance, snapshot.scale, snapshot.dark, 'right', snapshot.range ? half : null);
        }
        var blob = await new Promise(function (resolve) { canvas.toBlob(resolve, 'image/png'); });
        if (!blob) throw new Error('image');
        if (current !== generation) return;
        if (imageUrl) root.URL.revokeObjectURL(imageUrl);
        file = new root.File([blob], 'Direct2Logbook-Map.png', {type: 'image/png'});
        imageUrl = root.URL.createObjectURL(blob); preview.src = imageUrl; preview.hidden = false;
        download.href = imageUrl; download.hidden = false;
        share.hidden = !(root.navigator.share && root.navigator.canShare && root.navigator.canShare({files: [file]}));
        copy.hidden = !(root.ClipboardItem && root.navigator.clipboard && root.navigator.clipboard.write);
        help.textContent = 'Share to an Available App, or Copy or Download the Image.';
        toggle.parentElement.hidden = !canReport;
        help.hidden = false; status.textContent = 'Map Image Ready · ' + canvas.width + ' × ' + canvas.height + ' px';
      } catch (_) {
        if (current === generation) { modal.show(); status.textContent = 'Could Not Prepare the Map. Wait for It to Finish Loading, Then Try Again.'; }
      }
    }

    var actions = document.createElement('div'); actions.id = 'route-map-actions'; actions.className = 'map-actions leaflet-control';
    var mileage = document.getElementById('route-mileage');
    if (mileage && !mileage.classList.contains('route-mileage-inline')) actions.appendChild(mileage);
    var bar = root.L.DomUtil.create('div', 'leaflet-bar map-share-control');
    var button = document.createElement('button'); button.type = 'button';
    button.title = 'Share Map Image'; button.setAttribute('aria-label', button.title);
    var icon = document.createElement('span'); icon.className = 'map-share-icon map-share-icon--share'; icon.setAttribute('aria-hidden', 'true');
    button.appendChild(icon); button.addEventListener('click', prepare); bar.appendChild(button); actions.appendChild(bar);
    root.L.DomEvent.disableClickPropagation(actions); root.L.DomEvent.disableScrollPropagation(actions);
    map.getContainer().appendChild(actions);

  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup);
  else setup();
}(typeof window === 'undefined' ? {} : window));
