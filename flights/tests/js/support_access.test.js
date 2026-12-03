const test = require('node:test');
const assert = require('node:assert/strict');
const {validateReason} = require('../../../static/js/support_access.js');

test('a corrected support reason clears stale server errors and invalid markers', () => {
  const classes = new Set(['form-control', 'is-invalid']);
  const attrs = {'aria-invalid': 'true'};
  const field = {value:'short', classList:{toggle(name, active) {active ? classes.add(name) : classes.delete(name);}},
    setCustomValidity(message) {this.message = message;}, setAttribute(name, value) {attrs[name] = value;}};
  const errors = {textContent:'Old server validation error', hidden:false};
  assert.equal(validateReason(field, errors), false);
  field.value = 'Just trying this feature out.';
  assert.equal(validateReason(field, errors), true);
  assert.equal(field.message, '');
  assert.equal(attrs['aria-invalid'], 'false');
  assert.equal(classes.has('is-invalid'), false);
  assert.equal(errors.hidden, true);
  assert.equal(errors.textContent, '');
  field.value = '         ';
  assert.equal(validateReason(field, errors), false);
  field.value = 'x'.repeat(301);
  assert.equal(validateReason(field, errors), false);
});
