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

// Keep the taller map centered below the fixed navbar after page navigation.
window.addEventListener('load', function () {
  window.requestAnimationFrame(function () {
    var container = mymap.getContainer(), bounds = container.getBoundingClientRect();
    var navbar = document.querySelector('.navbar.fixed-top');
    var top = navbar ? navbar.getBoundingClientRect().bottom : 0;
    var inset = top + Math.max(0, (window.innerHeight - top - bounds.height) / 2);
    window.scrollTo({top: Math.max(0, window.scrollY + bounds.top - inset), behavior: 'auto'});
  });
}, {once: true});

// reload on back button
if(!!window.performance && window.performance.navigation.type == 2){
window.location.reload();
}
