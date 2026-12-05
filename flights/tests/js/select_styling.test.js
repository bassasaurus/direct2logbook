const test = require('node:test');
const assert = require('node:assert/strict');
const {styleSelect, initialize} = require('../../../static/js/select_styling.js');

function select(classes) {
  const tokens = new Set(classes.split(/\s+/).filter(Boolean));
  return {nodeType:1, value:'MEM', required:true, options:['IAH','MEM'],
    classList:{contains:token=>tokens.has(token), add:token=>tokens.add(token), remove:token=>tokens.delete(token)},
    matches:selector=>selector==='select', querySelectorAll:()=>[], tokens};
}

test('dropdown styling preserves value, choices, validation, and Select2 hooks', () => {
  const field=select('form-control form-control-sm select2-hidden-accessible is-invalid');
  const options=field.options;
  styleSelect(field);
  assert.ok(field.tokens.has('form-select'));
  assert.ok(field.tokens.has('form-select-sm'));
  assert.ok(field.tokens.has('select2-hidden-accessible'));
  assert.ok(field.tokens.has('is-invalid'));
  assert.ok(!field.tokens.has('form-control'));
  assert.ok(!field.tokens.has('form-control-sm'));
  assert.equal(field.value,'MEM');
  assert.equal(field.options,options);
  assert.equal(field.required,true);
});

test('initial, newly inserted, and restyled dropdowns receive Bootstrap styling', () => {
  const existing=select('');
  let callback;
  initialize({body:{nodeType:1,matches:()=>false,querySelectorAll:()=>[existing]}},
    class { constructor(fn) {callback=fn;} observe() {} });
  assert.ok(existing.tokens.has('form-select'));
  const inserted=select('form-control-lg');
  callback([{type:'childList',addedNodes:[inserted]}]);
  assert.ok(inserted.tokens.has('form-select-lg'));
  inserted.tokens.delete('form-select');
  callback([{type:'attributes',target:inserted}]);
  assert.ok(inserted.tokens.has('form-select'));
});
