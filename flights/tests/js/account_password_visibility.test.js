const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
function form() {
  const pageEvents = {}, formEvents = {}, handlers = {};
  const input = {type: 'password', value: 'SyntheticTestValue', selectionStart: 2, selectionEnd: 5,
    form: {addEventListener(name, handler) {formEvents[name] = handler;}},
    setSelectionRange(start, end) {this.selectionStart = start; this.selectionEnd = end;}};
  const button = {dataset: {showLabel: 'Show Password', hideLabel: 'Hide Password'}, attributes: {},
    getAttribute: () => 'id_password', setAttribute(name, value) {this.attributes[name] = value;},
    addEventListener(name, handler) {handlers[name] = handler;}};
  vm.runInNewContext(fs.readFileSync(require.resolve('../../../static/js/account_password_visibility.js'), 'utf8'), {
    document: {querySelectorAll: () => [button], getElementById: () => input},
    window: {addEventListener(name, handler) {pageEvents[name] = handler;}}
  });
  return {input, button, click: handlers.click, submit: formEvents.submit, leave: pageEvents.pagehide};
}
test('eye toggles visibility and its accessible state without altering the password or selection', () => {
  const h = form(); h.click();
  assert.equal(h.input.type, 'text'); assert.equal(h.button.attributes['aria-pressed'], 'true');
  assert.equal(h.button.attributes['aria-label'], 'Hide Password');
  assert.equal(h.input.value, 'SyntheticTestValue'); assert.equal(h.input.selectionStart, 2); assert.equal(h.input.selectionEnd, 5);
  h.click(); assert.equal(h.input.type, 'password'); assert.equal(h.button.attributes['aria-label'], 'Show Password');
});
test('submitting or leaving a page masks any revealed password', () => {
  const h = form(); h.click(); h.submit(); assert.equal(h.input.type, 'password');
  h.click(); h.leave(); assert.equal(h.input.type, 'password'); assert.equal(h.button.attributes['aria-pressed'], 'false');
});
