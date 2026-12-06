const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function screen(storage = new Map(), key = 'remarks-user-1', kind = 'remarks') {
  const listeners = {};
  const markers = [{hidden:true}, {hidden:true}];
  const previews = new Set();
  const element = () => ({ children: [], appendChild(child) { this.children.push(child); }, remove() { previews.delete(this); } });
  const rows = ['Lesson notes', '', 'Second flight notes'].map((remarks, index) => {
    const toggle = { attrs: {}, setAttribute(key, value) { this.attrs[key] = value; }, getAttribute() { return `remarks-${index}`; } };
    const row = {
      cells: Array(17), toggle,
      querySelector(selector) { return selector === '[data-remarks-toggle]' ? toggle : { textContent: remarks, childNodes: [{ cloneNode: () => ({ textContent: remarks }) }] }; },
      after(preview) { previews.add(preview); },
    };
    toggle.closest = () => row;
    return row;
  });
  const button = { attrs: {}, getAttribute() { return key; }, addEventListener(type, callback) { listeners[type] = callback; }, setAttribute(key, value) { this.attrs[key] = value; } };
  const rowListeners = [];
  const table = { addEventListener(event) { rowListeners.push(event); }, querySelectorAll(selector) { return selector === '[data-flight-detail]' ? rows : rows.map(row => row.toggle); } };
  vm.runInNewContext(fs.readFileSync('static/js/logbook_rows.js', 'utf8'), {
    window: { sessionStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) } },
    document: { querySelectorAll: () => markers, getElementById: id => id === 'logbook' ? table : id === 'logbook-show-' + kind ? button : null, createElement: element },
  });
  return { listeners, previews, rows, button, rowListeners, markers };
}

test('Show Remarks expands only populated rows and hides them without changing flight columns', () => {
  const { listeners, previews, button, rowListeners, markers } = screen();
  assert.ok(markers.every(marker => marker.hidden));
  assert.deepEqual(rowListeners, ['click']);
  listeners.click();
  assert.equal(button.textContent, 'Hide Remarks');
  assert.ok(markers.every(marker => !marker.hidden));
  assert.equal(button.attrs['aria-pressed'], 'true');
  assert.equal(previews.size, 2);
  for (const preview of previews) assert.equal(preview.children[0].colSpan, 17);
  listeners.click();
  assert.equal(button.textContent, 'Show Remarks');
  assert.ok(markers.every(marker => marker.hidden));
  assert.equal(button.attrs['aria-pressed'], 'false');
  assert.equal(previews.size, 0);
  listeners.click();
  assert.equal(previews.size, 2);
});

test('remarks selection survives pagination, including Hide, and stays account-specific', () => {
  const storage = new Map();
  const first = screen(storage);
  first.listeners.click();
  const next = screen(storage);
  assert.equal(next.button.textContent, 'Hide Remarks');
  assert.equal(next.previews.size, 2);
  assert.equal(screen(storage, 'remarks-user-2').previews.size, 0);
  next.listeners.click();
  assert.equal(screen(storage).previews.size, 0);
});

test('Show Lessons expands signed signoffs with the same indented content class and remembers selection', () => {
  const storage = new Map();
  const lesson = screen(storage, 'lessons-user-1', 'lessons');
  lesson.listeners.click();
  assert.equal(lesson.button.textContent, 'Hide Lessons');
  assert.equal(lesson.previews.size, 2);
  for (const row of lesson.previews) assert.equal(row.children[0].children[0].className, 'logbook-remarks-content');
  assert.equal(screen(storage, 'lessons-user-1', 'lessons').previews.size, 2);
  assert.equal(screen(storage).previews.size, 0);
});
