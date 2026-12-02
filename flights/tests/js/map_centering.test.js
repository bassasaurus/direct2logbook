const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../../static/js/leaflet/leaflet_config.js'), 'utf8');

function center({yearsHeight = 40, navbarBottom = 80, mapTop = 400} = {}) {
  const handlers = {}, offsets = [], scrolls = [], observers = [];
  const navbar = {getBoundingClientRect: () => ({bottom: navbarBottom})};
  const years = yearsHeight === null ? null : {style: {setProperty: (_name, value) => offsets.push(value)},
    getBoundingClientRect: () => ({height: yearsHeight})};
  vm.runInNewContext(source, {
    window: {innerHeight: 1000, scrollY: 200, performance: {navigation: {type: 0}},
      addEventListener: (name, callback) => { handlers[name] = callback; },
      requestAnimationFrame: callback => callback(), scrollTo: options => scrolls.push(options.top)},
    document: {readyState: 'loading', addEventListener: (name, callback) => { handlers[name] = callback; },
      querySelector: selector => selector === '.navbar.fixed-top' ? navbar : years},
    ResizeObserver: function (callback) { observers.push(callback); this.observe = () => {}; },
    L: {map: () => ({getContainer: () => ({getBoundingClientRect: () => ({top: mapTop, height: 700})})}),
      tileLayer: () => ({addTo() {}})},
  });
  assert.equal(scrolls.length, 0);
  handlers.DOMContentLoaded();
  assert.equal(handlers.load, undefined, 'tile/image load must not trigger a second centering jump');
  return {offsets, scrolls, resize: value => {navbarBottom = value; handlers.resize();},
    navbarChanged: value => {navbarBottom = value; observers[0]();}};
}

test('map centers below both the fixed navbar and visible years row', () => {
  const page = center();
  assert.equal(page.offsets[0], '80px');
  assert.deepEqual(page.scrolls, [390]);
});
test('wrapped years reserve their measured height and mobile navbar resizing keeps the row clear', () => {
  const page = center({yearsHeight: 100});
  assert.deepEqual(page.scrolls, [360]);
  page.resize(120);
  page.navbarChanged(220);
  assert.deepEqual(page.offsets, ['80px', '120px', '220px']);
  assert.equal(page.scrolls.length, 1, 'opening the menu must not jump the page');
});
test('maps without years keep normal centering and never scroll above the page', () => {
  assert.deepEqual(center({yearsHeight: null}).scrolls, [410]);
  assert.deepEqual(center({yearsHeight: null, mapTop: -1000}).scrolls, [0]);
});
