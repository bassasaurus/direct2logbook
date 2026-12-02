const test = require('node:test');
const assert = require('node:assert/strict');
const {headerShift} = require('../../../static/js/logbook_header.js');

test('header stays in its original row until it reaches the fixed navbar', () => {
  assert.equal(headerShift(300, 2000, 40, 90), 0);
  assert.equal(headerShift(90, 2000, 40, 90), 0);
});
test('header follows page scrolling below the navbar', () => {
  assert.equal(headerShift(-200, 1500, 40, 90), 290);
});
test('header leaves with the final table rows rather than covering the footer', () => {
  assert.equal(headerShift(-1800, 110, 40, 90), 1870);
  assert.equal(headerShift(80, 80, 40, 90), 0);
});
test('expanded navbar and an internally scrolled table use their current bounds', () => {
  assert.equal(headerShift(-200, 1500, 40, 300), 500);
  assert.equal(headerShift(50, 1500, 40, 200), 150);
});
