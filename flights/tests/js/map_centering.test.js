const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../../static/js/leaflet/leaflet_config.js'), 'utf8');

function center({yearsHeight = 40, navbarBottom = 80, mapTop = 400, fitWindow = true, belowContent = false, viewportHeight = 1000, scrollY = 200} = {}) {
  const handlers = {}, offsets = [], scrolls = [], observers = [];
  const mapElement = {style: {}, hasAttribute: name => name === 'data-map-below-content' ? belowContent : fitWindow, getBoundingClientRect: () => ({top: mapTop, height: 700})};
  const navbar = {getBoundingClientRect: () => ({bottom: navbarBottom})};
  const years = yearsHeight === null ? null : {style: {setProperty: (_name, value) => offsets.push(value)},
    getBoundingClientRect: () => ({height: yearsHeight})};
  vm.runInNewContext(source, {
    window: {innerHeight: viewportHeight, scrollY, performance: {navigation: {type: 0}},
      addEventListener: (name, callback) => {
        const previous = handlers[name]; handlers[name] = () => { if (previous) previous(); callback(); };
      },
      requestAnimationFrame: callback => callback(), scrollTo: options => scrolls.push(options.top)},
    document: {getElementById: () => mapElement, readyState: 'loading', addEventListener: (name, callback) => { handlers[name] = callback; },
      querySelector: selector => selector === '.navbar.fixed-top' ? navbar : years},
    ResizeObserver: function (callback) { observers.push(callback); this.observe = () => {}; },
    L: {map: () => ({getContainer: () => ({getBoundingClientRect: () => ({top: mapTop, height: 700})})}),
      tileLayer: () => ({addTo() {}})},
  });
  assert.equal(scrolls.length, 0);
  handlers.DOMContentLoaded();
  assert.equal(handlers.load, undefined, 'tile/image load must not trigger a second centering jump');
  return {offsets, scrolls, mapElement, resize: value => {navbarBottom = value; handlers.resize();},
    navbarChanged: value => {navbarBottom = value; observers[0]();}};
}

test('year navigation stays below the navbar without scrolling the document', () => {
  const page = center();
  assert.equal(page.offsets[0], '80px');
  assert.deepEqual(page.scrolls, []);
});
test('wrapped years reserve their measured height and mobile navbar resizing keeps the row clear', () => {
  const page = center({yearsHeight: 100});
  assert.deepEqual(page.scrolls, []);
  page.resize(120);
  page.navbarChanged(220);
  assert.deepEqual(page.offsets, ['80px', '120px', '220px']);
  assert.equal(page.scrolls.length, 0, 'opening the menu must not jump the page');
});
test('maps without years also preserve the document position', () => {
  assert.deepEqual(center({yearsHeight: null}).scrolls, []);
  assert.deepEqual(center({yearsHeight: null, mapTop: -1000}).scrolls, []);
});


test('route map height fits beneath navigation before the first Leaflet fit', () => {
  const page = center();
  assert.equal(page.mapElement.style.height, '376px');
  assert.equal(center({mapTop: 100}).mapElement.style.height, '676px');
});


test('detail maps without the viewport-fit marker retain their stylesheet height', () => {
  assert.equal(center({fitWindow: false}).mapElement.style.height, undefined);
});

test('aircraft maps below a long tailnumber list keep the Routes preferred height', () => {
  const page = center({belowContent: true, mapTop: 1500, scrollY: 0});
  assert.equal(page.mapElement.style.height, '700px');
  assert.equal(center({belowContent: true, viewportHeight: 600, mapTop: 1500}).mapElement.style.height, '420px');
  assert.deepEqual(page.scrolls, []);
});


test('common laptop viewport heights retain the full map below navigation', () => {
  for (const viewportHeight of [720, 768, 900, 1080]) {
    const page = center({viewportHeight, scrollY: 0, mapTop: 430});
    assert.ok(430 + parseFloat(page.mapElement.style.height) <= viewportHeight - 24);
  }
});
test('very short windows retain a usable minimum map height instead of squashing controls', () => {
  assert.equal(center({viewportHeight: 600, scrollY: 0, mapTop: 460}).mapElement.style.height, '180px');
});
