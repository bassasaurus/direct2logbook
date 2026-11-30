const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/unsaved_changes.js'), 'utf8');

test('saving an inline form resets its baseline but later unlocked edits still warn before leaving', () => {
  const events={}, active=new Set();
  const form={value:'pending', addEventListener(name, callback) {events[name]=callback;}};
  const window={addEventListener(name) {active.add(name);}, removeEventListener(name) {active.delete(name);}};
  vm.runInNewContext(code, {window,document:{querySelectorAll:()=>[form]},File:class {},
    FormData:class {constructor(form) {this.form=form;} forEach(callback) {callback(this.form.value,'outcome');}},
    setTimeout:callback=>callback(),queueMicrotask:callback=>callback()});
  form.value='passed';events.change();assert.ok(active.has('beforeunload'));
  events['form-saved']();assert.ok(!active.has('beforeunload'));
  form.value='failed';events.change();assert.ok(active.has('beforeunload'));
});
