const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../static/csv_app/js/mapping_validation.js'), 'utf8');

function page() {
  const messages = [];
  const attrs = new Map();
  const field = {
    name: 'registry_0_type', id: 'id_registry_0_type', type: 'text',
    setCustomValidity(value) {this.error = value;},
    closest() {return null;},
    insertAdjacentElement(_, node) {messages.push(node);},
    getAttribute(name) {return attrs.get(name);},
    setAttribute(name, value) {attrs.set(name, value);},
    removeAttribute(name) {attrs.delete(name);},
  };
  const button = {disabled: false, setAttribute() {}, removeAttribute() {}, insertAdjacentElement(_, node) {this.requestFeedback = node;}};
  const form = new EventTarget();
  form.action = '/test/aircraft/';
  form.elements = [field];
  form.elements.namedItem = name => name === field.name ? field : null;
  form.querySelector = selector => selector === '[data-mapping-continue]' ? button : null;
  form.querySelectorAll = () => [];
  let response = {valid: false, errors: {registry_0_type: [{message: 'Enter Aircraft Type.'}]}};
  let pending;
  const context = {
    document: {getElementById: () => form, createElement: () => ({setAttribute() {}})},
    window: {addEventListener() {}}, AbortController,
    FormData: class {set() {}},
    setTimeout: fn => {pending = fn;}, clearTimeout() {},
    fetch: async () => {if (response instanceof Error) throw response; return {
      ok: response.status !== 410, status: response.status || 200, headers: {get: () => 'application/json'}, json: async () => response,
    };},
  };
  vm.runInNewContext(code, context);
  return {form, field, button, messages, response(value) {response = value;}, async check() {await pending();}};
}

test('aircraft corrections show beside their field and clear after correction', async () => {
  const p = page();
  await p.check();
  assert.equal(p.button.disabled, true);
  assert.equal(p.field.error, 'Enter Aircraft Type.');
  assert.equal(p.messages[0].textContent, 'Enter Aircraft Type.');
  assert.equal(p.messages[0].hidden, false);
  p.response({valid: true, errors: {}});
  p.form.dispatchEvent(new Event('input'));
  await p.check();
  assert.equal(p.button.disabled, false);
  assert.equal(p.field.error, '');
  assert.equal(p.messages[0].hidden, true);
  assert.equal(p.messages.length, 1);
});

test('failed validation requests offer Retry Check and cannot advance the import', async () => {
  const p = page();
  p.response(new Error('Offline'));
  await p.check();
  assert.equal(p.button.textContent, 'Retry Check');
  const submit = new Event('submit', {cancelable: true});
  p.form.dispatchEvent(submit);
  assert.equal(submit.defaultPrevented, true);
  assert.equal(p.button.disabled, true);
  p.response({valid: true, errors: {}});
  await p.check();
  assert.equal(p.button.disabled, false);
  assert.equal(p.button.textContent, 'Continue');
});


test('editing clears stale field errors even when the next check fails', async () => {
  const p = page();
  await p.check();
  assert.equal(p.field.error, 'Enter Aircraft Type.');
  p.field.value = 'LJ45';
  p.response(new Error('Offline'));
  const input = new Event('input');
  Object.defineProperty(input, 'target', {value: p.field});
  p.form.dispatchEvent(input);
  assert.equal(p.field.error, '');
  assert.equal(p.messages[0].hidden, true);
  await p.check();
  assert.equal(p.messages[0].hidden, true);
  assert.equal(p.button.formNoValidate, true);
  assert.equal(p.button.requestFeedback.hidden, false);
});

test('an expired preview explains why validation cannot complete', async () => {
  const p = page();
  p.response({status: 410});
  await p.check();
  assert.equal(p.button.requestFeedback.textContent, 'This preview has expired. Choose the file again.');
  assert.equal(p.button.requestFeedback.hidden, false);
  assert.equal(p.button.formNoValidate, true);
});
