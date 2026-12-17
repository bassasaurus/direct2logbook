(function (root) {
  'use strict';
  var website = 'https://www.direct2logbook.com';

  function watermark(canvas, scale, icon) {
    var context = canvas.getContext('2d');
    var text = 'www.direct2logbook.com';
    context.save();
    // html2canvas leaves its scale on the context; draw in output pixels.
    context.setTransform(1, 0, 0, 1, 0, 0);
    var fontSize = 18 * scale;
    context.font = '500 ' + fontSize + 'px sans-serif';
    var iconSpace = icon ? 68 * scale : 0;
    var available = canvas.width - 44 * scale - iconSpace, measured = context.measureText(text).width;
    if (available > 0 && measured > available) {
      context.font = '500 ' + (fontSize * available / measured) + 'px sans-serif';
    }
    var padding = 10 * scale, x = 12 * scale, y = canvas.height - 40 * scale;
    context.fillStyle = '#202936';
    context.globalAlpha = 0.5;
    context.shadowColor = 'rgba(255,255,255,0.9)';
    context.shadowBlur = 1.5 * scale;
    context.textAlign = 'left';
    context.textBaseline = 'alphabetic';
    if (icon) context.drawImage(icon, x + padding, y - 36 * scale, 60 * scale, 60 * scale);
    context.fillText(text, x + padding + iconSpace, y);
    context.restore();
    return canvas;
  }

  function payload(file) { return {files: [file], title: 'Direct2Logbook Map', text: website}; }

  function ignored(element) {
    return element.classList && (
      element.classList.contains('leaflet-control') && !element.classList.contains('leaflet-control-attribution')
      || element.classList.contains('leaflet-popup-pane')
    );
  }

  var renderer, brandIconPromise, imageUrl, file, generation = 0, renderSequence = 0, selectedDestination;
  if (typeof module !== 'undefined' && module.exports) module.exports = {
    watermark: watermark, payload: payload, ignored: ignored, snapshotView: snapshotView, captureMap: captureMap,
  };
  if (!root.document) return;
  var document = root.document, source = document.currentScript.getAttribute('data-map-renderer');
  var brandIconSource = document.currentScript.getAttribute('data-map-brand-icon');
  function snapshotView(map, environment) {
    environment = environment || root;
    var size = map.getSize(), center = map.getCenter();
    if (!(size.x > 0 && size.y > 0)) throw new Error('Map is not visible');
    return {width: size.x, height: size.y, center: {lat: center.lat, lng: center.lng}, zoom: map.getZoom(),
      scale: Math.max(1, Math.min(2, 1600 / Math.max(size.x, size.y))),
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
      exported.setView(view.center, view.zoom, {animate: false});
      var ready = [];
      map.eachLayer(function (layer) {
        var options = Object.assign({}, layer.options, {interactive: false});
        delete options.renderer;
        if (layer instanceof L.TileLayer) {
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
      return await capture(host, {useCORS: true, allowTaint: false, logging: false, scale: view.scale,
        width: view.width, height: view.height, windowWidth: view.windowWidth, windowHeight: view.windowHeight,
        backgroundColor: '#fff', imageTimeout: 15000, ignoreElements: ignored,
        onclone: function (copy) {
          var clonedMap = copy.getElementById(host.id);
          clonedMap.style.left = '0';
          // The image renderer can retain the source page's dark backgrounds
          // while resolving text against the light export. Pin both colors.
          clonedMap.querySelectorAll('.route-leg-distance').forEach(function (label) {
            label.style.setProperty('background-color', '#fff', 'important');
            label.style.setProperty('color', '#212529', 'important');
          });
        }});
    } finally { exported.remove(); host.remove(); }
  }

  function loadBrandIcon() {
    if (!brandIconSource) return Promise.resolve(null);
    if (!brandIconPromise) brandIconPromise = new Promise(function (resolve) {
      var image = new root.Image();
      image.crossOrigin = 'anonymous';
      image.onload = function () { resolve(image); };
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
    var panel = document.createElement('div');
    panel.className = 'modal fade'; panel.tabIndex = -1;
    panel.setAttribute('aria-labelledby', 'map-share-title');
    panel.innerHTML = '<div class="modal-dialog map-share-dialog modal-dialog-centered"><div class="modal-content">'
      + '<div class="modal-header"><h5 class="modal-title" id="map-share-title">Share Map</h5><button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>'
      + '<div class="modal-body"><p data-map-share-status role="status" aria-live="polite"></p><img class="map-share-preview" alt="Map image with a Direct2Logbook watermark" hidden>'
      + '<p class="small text-muted mt-2 mb-0" data-map-share-help hidden></p></div>'
      + '<div class="modal-footer map-share-actions"><button type="button" class="btn btn-primary" data-map-share-send hidden>Share Image</button>'
      + '<button type="button" class="btn btn-outline-primary" data-map-share-copy hidden>Copy Image</button>'
      + '<a class="btn btn-outline-primary" data-map-share-download download="Direct2Logbook-Map.png" hidden>Download Image</a>'
      + '</div></div></div>';
    document.body.appendChild(panel);
    var modal = new root.bootstrap.Modal(panel), preview = panel.querySelector('img');
    var status = panel.querySelector('[data-map-share-status]'), help = panel.querySelector('[data-map-share-help]');
    var share = panel.querySelector('[data-map-share-send]'), download = panel.querySelector('[data-map-share-download]'), copy = panel.querySelector('[data-map-share-copy]');

    copy.addEventListener('click', async function () {
      if (!file) return;
      copy.disabled = true;
      try {
        await root.navigator.clipboard.write([new root.ClipboardItem({'image/png': file})]);
        status.textContent = 'Image Copied. Paste It into Your ' + selectedDestination + ' Post.';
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
      generation += 1; file = null; preview.removeAttribute('src'); download.removeAttribute('href');
      if (imageUrl) { root.URL.revokeObjectURL(imageUrl); imageUrl = null; }
    });

    async function prepare(destination) {
      var current = ++generation;
      selectedDestination = destination;
      file = null; preview.hidden = true; share.hidden = true; download.hidden = true; copy.hidden = true; help.hidden = true;
      var view = snapshotView(map);
      status.textContent = 'Preparing Map Image…'; modal.show();
      try {
        var assets = await Promise.all([loadRenderer(), loadBrandIcon()]);
        var canvas = await captureMap(map, assets[0], {view: view});
        watermark(canvas, canvas.width / view.width, assets[1]);
        var blob = await new Promise(function (resolve) { canvas.toBlob(resolve, 'image/png'); });
        if (!blob) throw new Error('image');
        if (current !== generation) return;
        if (imageUrl) root.URL.revokeObjectURL(imageUrl);
        file = new root.File([blob], 'Direct2Logbook-Map.png', {type: 'image/png'});
        imageUrl = root.URL.createObjectURL(blob); preview.src = imageUrl; preview.hidden = false;
        download.href = imageUrl; download.hidden = false;
        share.hidden = !(root.navigator.share && root.navigator.canShare && root.navigator.canShare({files: [file]}));
        copy.hidden = destination === 'Instagram' || !(root.ClipboardItem && root.navigator.clipboard && root.navigator.clipboard.write);
        help.textContent = destination === 'Instagram'
          ? 'Share to Instagram if Available in Your Share Menu, or Download and Upload the Image.'
          : 'Share to an Available App, or Copy/Download the Image for Your ' + destination + ' Post.';
        help.hidden = false; status.textContent = 'Map Image Ready.';
      } catch (_) {
        if (current === generation) status.textContent = 'Could Not Prepare the Map. Wait for It to Finish Loading, Then Try Again.';
      }
    }

    var control = root.L.control({position: 'topright'});
    control.onAdd = function () {
      var bar = root.L.DomUtil.create('div', 'leaflet-bar map-share-control');
      ['Facebook', 'Instagram', 'X'].forEach(function (destination) {
        var button = document.createElement('button'); button.type = 'button';
        button.title = 'Share Map Image to ' + destination; button.setAttribute('aria-label', button.title);
        var icon = document.createElement('span'); icon.className = 'map-share-icon map-share-icon--' + destination.toLowerCase(); icon.setAttribute('aria-hidden', 'true');
        button.appendChild(icon); button.addEventListener('click', function () { prepare(destination); }); bar.appendChild(button);
      });
      root.L.DomEvent.disableClickPropagation(bar); root.L.DomEvent.disableScrollPropagation(bar);
      return bar;
    };
    control.addTo(map);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup);
  else setup();
}(typeof window === 'undefined' ? {} : window));
