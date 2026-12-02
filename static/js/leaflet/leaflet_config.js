// Local-flight display radius: 10 statute miles, expressed in Leaflet meters.
var localFlightRadiusMeters = 10 * 1609.344;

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

L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    crossOrigin: true,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
}).addTo(mymap);

// Keep year navigation visible while centering the map below the fixed navbar.
(function () {
  function positionMap() {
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
    // Position as soon as the DOM is complete; waiting for map tiles/images
    // makes the already-visible page jump after navigation.
    var container = mymap.getContainer(), bounds = container.getBoundingClientRect();
    var top = navbarBottom() + (years ? years.getBoundingClientRect().height : 0);
    var inset = top + Math.max(0, (window.innerHeight - top - bounds.height) / 2);
    window.scrollTo({top: Math.max(0, window.scrollY + bounds.top - inset), behavior: 'auto'});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', positionMap, {once: true});
  else positionMap();
}());

// reload on back button
if(!!window.performance && window.performance.navigation.type == 2){
window.location.reload();
}
