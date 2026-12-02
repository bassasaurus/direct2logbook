const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/certificate_progress.js'), 'utf8');

function setup({action = 'complete', fail = false, mismatch = false, checkbox = null, complete} = {}) {
  let submit, change, replacement, request, resolveRequest;
  const key = 'private:solo-long-cross-country';
  const error = {hidden: true};
  const checkmark = {hidden: !complete};
  const button = {value: action, disabled: false};
  const nextButton = {focus(options) { this.options = options; }};
  const updated = {style: {}, getBoundingClientRect: () => ({top: 300}), querySelector: () => nextButton};
  const row = {dataset: {progressRequirement: key},
    getBoundingClientRect: () => ({top: 300, height: 175}), replaceWith(value) { replacement = value; }};
  const form = {dataset: {}, action: {value: action}, getAttribute: () => '/training/certificates/completion/',
    closest: () => row, setAttribute() {}, removeAttribute() {},
    querySelector(selector) { return selector === '[data-progress-error]' ? error : selector === '[data-progress-test]' ? checkbox : button; }};
  form.requestSubmit = () => { form.pending = submit({target: {closest: () => form}, preventDefault() {}}); };
  const fields = new Map();
  const scrolls = [];
  const table = {querySelector: () => updated};
  vm.runInNewContext(code, {
    document: {querySelector: () => checkmark, addEventListener(name, fn) { if (name === 'submit') submit = fn; else if (name === 'change') change = fn; }, createElement(tag) { assert.equal(tag, 'table'); return table; }},
    window: {scrollBy(options) { scrolls.push(options); }},
    FormData: class {set(key, value) { fields.set(key, value); }},
    fetch(url, options) {
      request = {url, options};
      return new Promise(resolve => { resolveRequest = () => resolve({ok: !fail,
        json: async () => ({certificate: 'private', complete, requirement: mismatch ? 'wrong' : key, html: '<tr data-progress-requirement="private:solo-long-cross-country"></tr>'})}); });
    },
  });
  return {checkmark, change: () => change({target: {...checkbox, matches: () => true, closest: () => form}}), button, error, form, table, nextButton, updated, fields, scrolls,
    submit: () => submit({target: {closest: () => form}, preventDefault() {}}),
    resolve: () => resolveRequest(), request: () => request, replacement: () => replacement};
}

for (const action of ['complete', 'clear']) {
  test(`${action} saves once and updates only the row without navigation`, async () => {
    const s = setup({action});
    const pending = s.submit();
    assert.equal(s.button.disabled, true);
    const first = s.request();
    await s.submit();
    assert.equal(s.request(), first);
    assert.equal(first.url, '/training/certificates/completion/');
    assert.equal(first.options.headers.Accept, 'application/json');
    assert.equal(first.options.redirect, 'error');
    assert.equal(s.fields.get('action'), action);
    s.resolve(); await pending;
    assert.match(s.table.innerHTML, /^<tbody><tr/);
    assert.equal(s.replacement(), s.updated);
    assert.equal(s.updated.style.height, '175px');
    assert.equal(s.nextButton.options.preventScroll, true);
    assert.equal(s.scrolls[0].top, 0);
    assert.equal(s.error.hidden, true);
  });
}

test('failed and mismatched responses leave the original row and allow an idempotent retry', async () => {
  for (const options of [{fail: true}, {mismatch: true}]) {
    const s = setup(options);
    const pending = s.submit(); s.resolve(); await pending;
    assert.equal(s.replacement(), undefined);
    assert.equal(s.error.hidden, false);
    assert.equal(s.button.disabled, false);
    assert.equal(s.form.dataset.saving, undefined);
    assert.equal(s.scrolls.length, 0);
    const retry = s.submit(); s.resolve(); await retry;
    assert.equal(s.button.disabled, false);
  }
});

test('test checkboxes submit complete/clear immediately and roll back on failure', async () => {
  for (const checked of [true, false]) {
    const checkbox = {checked, defaultChecked: !checked, disabled: false};
    const s = setup({checkbox, fail: true});
    s.change();
    assert.equal(s.fields.get('action'), checked ? 'complete' : 'clear');
    assert.equal(checkbox.disabled, true);
    s.resolve(); await s.form.pending;
    assert.equal(checkbox.disabled, false);
    assert.equal(checkbox.checked, !checked);
    assert.equal(s.error.hidden, false);
  }
});

test('section checkmark appears and disappears from the server completion result', async () => {
  for (const complete of [true, false]) {
    const s = setup({complete});
    s.checkmark.hidden = complete;
    const pending = s.submit(); s.resolve(); await pending;
    assert.equal(s.checkmark.hidden, !complete);
  }
});
