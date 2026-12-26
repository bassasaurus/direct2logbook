// Local-flight display radius: 10 statute miles, expressed in Leaflet meters.
var localFlightRadiusMeters = 10 * 1609.344;

// Size dedicated route maps before Leaflet's first fit, avoiding a post-load
// collapse or a scroll-to-center jump. Detail-page maps keep their normal height.
var routeMapElement = document.getElementById('mapid');
function sizeRouteMap() {
  if (!routeMapElement || !routeMapElement.hasAttribute('data-map-fit-window')) return;
  var documentTop = routeMapElement.getBoundingClientRect().top + window.scrollY;
  var preferred = Math.min(1000, window.innerHeight * .7);
  // A long tailnumber list must not squeeze an intentionally scrollable map.
  var available = routeMapElement.hasAttribute('data-map-below-content')
    ? preferred : window.innerHeight - documentTop - 24;
  routeMapElement.style.height = Math.max(180, Math.min(preferred, available)) + 'px';
}
sizeRouteMap();
window.addEventListener('resize', sizeRouteMap);

// map init
var mymap = L.map('mapid', {
  preferCanvas: true,
  minZoom: 2.1,
  maxZoom: 18,
  zoom: 15,
  zoomSnap: 0.25,
  zoomDelta: 0.25,
  useCache: true,
  crossOrigin: true,
  loadingControl: true,
});

// Each map renderer supplies the complete displayed route bounds.
mymap.routeMapHomeBounds = null;
if (mymap.zoomControl) {
  var zoomContainer = mymap.zoomControl.getContainer();
  var centerButton = L.DomUtil.create('a', 'route-map-center');
  centerButton.href = '#';
  centerButton.title = 'Center Map';
  centerButton.setAttribute('role', 'button');
  centerButton.setAttribute('aria-label', 'Center Map');
  centerButton.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 1v5m0 12v5M1 12h5m12 0h5"/></svg>';
  zoomContainer.insertBefore(centerButton, zoomContainer.querySelector('.leaflet-control-zoom-out'));
  L.DomEvent.on(centerButton, 'click', function (event) {
    L.DomEvent.stop(event);
    if (mymap.routeMapHomeBounds && mymap.routeMapHomeBounds.isValid()) {
      mymap.fitBounds(mymap.routeMapHomeBounds, {paddingTopLeft: [48, 64], paddingBottomRight: [64, 24], maxZoom: 18});
    } else {
      mymap.setView([20, 0], 2.1);
    }
  });
  L.DomEvent.on(centerButton, 'keydown', function (event) {
    if (event.key === ' ') { L.DomEvent.stop(event); centerButton.click(); }
  });
}

L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    crossOrigin: true,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
}).addTo(mymap);

// Keep year navigation visible below the fixed navbar without scrolling the page.
(function () {
  function prepareYearNavigation() {
    var navbar = document.querySelector('.navbar.fixed-top');
    var years = document.querySelector('[data-route-years]');
    function navbarBottom() {
      return navbar ? Math.max(0, navbar.getBoundingClientRect().bottom) : 0;
    }
    function positionYears() {
      if (years) years.style.setProperty('--route-years-top', navbarBottom() + 'px');
    }
    positionYears();
    // Account for wrapped years and for the mobile navbar opening or closing.
    window.addEventListener('resize', positionYears);
    if (years && typeof ResizeObserver !== 'undefined') {
      var observer = new ResizeObserver(positionYears);
      if (navbar) observer.observe(navbar);
    }
    // Date navigation must not reposition the document after it is painted.
    // Route bounds are fitted independently inside the fixed-height map.
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', prepareYearNavigation, {once: true});
  else prepareYearNavigation();
}());

// reload on back button
if(!!window.performance && window.performance.navigation.type == 2){
window.location.reload();
}
