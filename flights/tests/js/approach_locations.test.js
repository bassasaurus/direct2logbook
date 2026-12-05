const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

test('airport choices follow Route on create, edit, and added approach rows', () => {
  const handlers = {};
  const route = {value: 'IAH-MEM-IAH', addEventListener: (name, fn) => { handlers[name] = fn; }};
  const makeSelect = value => ({value, dataset: {}, replaceChildren(...options) { this.options = options; }, dispatchEvent() {}});
  const selects = [makeSelect('MEM')];
  const rowHandlers = {};
  let addedRow;
  const document = {
    addEventListener(name, fn) { fn(); },
    querySelector(selector) {
      if (selector === 'input[name="route"]') return route;
      if (selector === '#approach_form tbody') return {querySelectorAll: () => selects, addEventListener: (name, fn) => { rowHandlers[name] = fn; }};
      return null;
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../../static/js/approach_locations.js'), 'utf8'), {
    document,
    Option: function(text, value) { this.text = text; this.value = value; },
    MutationObserver: function(fn) { addedRow = fn; this.observe = () => {}; },
    Event: function() {},
  });
  assert.deepEqual(Array.from(selects[0].options, option => option.value), ['', 'IAH', 'MEM']);
  assert.equal(selects[0].value, 'MEM');
  route.value = 'AXH AXH';
  handlers.input();
  assert.deepEqual(Array.from(selects[0].options, option => option.value), ['', 'AXH']);
  assert.equal(selects[0].value, '');
  selects.push(makeSelect(''));
  addedRow();
  assert.deepEqual(Array.from(selects[1].options, option => option.value), ['', 'AXH']);
  assert.equal(selects[1].value, '');
  const runway = {value: '09l', matches: selector => selector === 'input[name$="-runway"]'};
  rowHandlers.input({target: runway});
  assert.equal(runway.value, '09L');
});
