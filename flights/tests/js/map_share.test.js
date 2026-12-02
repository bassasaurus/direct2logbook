const test = require('node:test');
const assert = require('node:assert/strict');
const {watermark, payload, ignored} = require('../../../static/js/leaflet/map_share.js');

test('watermark is drawn in output pixels at bottom left, without quotation marks', () => {
  const calls = [];
  const context = {
    save() { calls.push(['save']); }, restore() { calls.push(['restore']); },
    setTransform(...args) { calls.push(['transform', ...args]); },
    measureText() { return {width: 300}; },
    fillRect(...args) { calls.push(['rectangle', ...args]); },
    fillText(...args) { calls.push(['text', ...args]); },
  };
  const canvas = {width: 2000, height: 1000, getContext: () => context};
  assert.equal(watermark(canvas, 2), canvas);
  assert.deepEqual(calls[1], ['transform', 1, 0, 0, 1, 0, 0]);
  assert.deepEqual(calls.find(row => row[0] === 'text'), ['text', 'www.direct2logbook.com', 44, 920]);
  assert.equal(context.textAlign, 'left');
  assert.equal(context.font, '600 56px sans-serif');
  assert.equal(calls.some(row => row[0] === 'rectangle'), false);
  assert.equal(calls.at(-1)[0], 'restore');
});

test('sharing contains only the image and public website, never a private logbook URL', () => {
  const file = {name: 'Direct2Logbook-Map.png'};
  assert.deepEqual(payload(file), {
    files: [file], title: 'Direct2Logbook Map', text: 'https://www.direct2logbook.com',
  });
  assert.equal(Object.hasOwn(payload(file), 'url'), false);
});

test('capture omits share/zoom controls and popups while retaining attribution and airport labels', () => {
  const element = (...classes) => ({classList: {contains: value => classes.includes(value)}});
  assert.equal(ignored(element('leaflet-control', 'map-share-control')), true);
  assert.equal(ignored(element('leaflet-control', 'leaflet-control-zoom')), true);
  assert.equal(ignored(element('leaflet-popup-pane')), true);
  assert.equal(ignored(element('leaflet-control', 'leaflet-control-attribution')), false);
  assert.equal(ignored(element('airport-marker-content')), false);
});
