const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../static/csv_app/js/row_role_shortcuts.js'), 'utf8');
function field(value) {
  const listeners = {};
  return {value, addEventListener(name, action) {listeners[name] = action;},
    dispatchEvent(event) {listeners[event.type]?.();}, fire(name) {listeners[name]?.();}};
}
function setup() {
  const hours = field('.5'), duration = field('2.0'), shortcut = field('');
  shortcut.checked = false;
  shortcut.dataset = {fullDuration: 'role', durationField: 'duration'};
  vm.runInNewContext(source, {document: {querySelectorAll: () => [shortcut],
    getElementById: id => ({role: hours, duration})[id]}, Event: class {constructor(type) {this.type = type;}}});
  return {hours, duration, shortcut};
}
test('full-duration checkbox explicitly fills and clears a role', () => {
  const {hours, shortcut} = setup();
  assert.equal(hours.value, '.5');
  shortcut.checked = true; shortcut.fire('change');
  assert.equal(hours.value, '2.0');
  shortcut.checked = false; shortcut.fire('change');
  assert.equal(hours.value, '0');
});
test('selected shortcuts follow Duration; typing partial hours clears the shortcut', () => {
  const {hours, duration, shortcut} = setup();
  shortcut.checked = true; shortcut.fire('change');
  duration.value = '3.0'; duration.fire('input');
  assert.equal(hours.value, '3.0');
  hours.value = '.8'; hours.fire('input');
  assert.equal(shortcut.checked, false);
  duration.value = '4.0'; duration.fire('input');
  assert.equal(hours.value, '.8');
});
function roles() {
  const elements = {duration: field('2.0')};
  const shortcuts = [];
  for (const row of ['2', '3']) {
    for (const index of ['5', '6', '7', '14', '15', '16']) {
      const id = `${row}_${index}`, shortcut = field('');
      shortcut.checked = false;
      shortcut.dataset = {fullDuration: id, durationField: 'duration', roleRow: row, roleIndex: index};
      elements[id] = field('0'); elements['check_'+id] = shortcut;
      shortcuts.push(shortcut);
    }
  }
  vm.runInNewContext(source, {document: {querySelectorAll: () => shortcuts, getElementById: id => elements[id]},
    Event: class {constructor(type) {this.type = type;}}});
  return elements;
}
test('PIC and SIC exclude each other within their own row', () => {
  const e = roles();
  e.check_2_6.checked=true; e.check_2_6.fire('change');
  e.check_3_6.checked=true; e.check_3_6.fire('change');
  e.check_2_5.checked=true; e.check_2_5.fire('change');
  assert.equal(e.check_2_6.checked,false); assert.equal(e['2_6'].value,'0');
  assert.equal(e.check_3_6.checked,true);
  e.check_2_6.checked=true; e.check_2_6.fire('change');
  assert.equal(e.check_2_5.checked,false); assert.equal(e['2_5'].value,'0');
});
test('Solo selects PIC and clears SIC; SIC or clearing PIC also clears Solo', () => {
  const e=roles();
  e.check_2_6.checked=true; e.check_2_6.fire('change');
  e.check_2_16.checked=true; e.check_2_16.fire('change');
  assert.equal(e.check_2_5.checked,true); assert.equal(e['2_5'].value,'2.0');
  assert.equal(e.check_2_6.checked,false); assert.equal(e['2_6'].value,'0');
  e.check_2_6.checked=true; e.check_2_6.fire('change');
  assert.equal(e.check_2_16.checked,false); assert.equal(e['2_16'].value,'0');
  e.check_2_16.checked=true; e.check_2_16.fire('change');
  e.check_2_5.checked=false; e.check_2_5.fire('change');
  assert.equal(e.check_2_16.checked,false);
});

test('Dual, CFI and Solo clear their flight-form peers without changing other rows or XC', () => {
  for (const [selected, cleared] of [['15',['6','14','16']], ['14',['15','16']], ['16',['6','14','15']]]) {
    const e = roles();
    e.check_2_7.checked=true; e.check_2_7.fire('change');
    for (const peer of cleared) {e['check_2_'+peer].checked=true; e['2_'+peer].value='2.0';}
    e.check_3_14.checked=true; e.check_3_14.fire('change');
    e['check_2_'+selected].checked=true; e['check_2_'+selected].fire('change');
    for (const peer of cleared) {
      assert.equal(e['check_2_'+peer].checked,false, `${selected} clears ${peer}`);
      assert.equal(e['2_'+peer].value,'0');
    }
    assert.equal(e.check_2_7.checked,true);
    assert.equal(e.check_3_14.checked,true);
    assert.equal(e['2_'+selected].value,'2.0');
    if (selected==='16') assert.equal(e.check_2_5.checked,true);
  }
});
test('Dual and CFI keep PIC available; CFI also permits SIC as the flight form does', () => {
  for (const role of ['14','15']) {
    const e=roles();
    e.check_2_5.checked=true; e.check_2_5.fire('change');
    e['check_2_'+role].checked=true; e['check_2_'+role].fire('change');
    assert.equal(e.check_2_5.checked,true);
    assert.equal(e['2_5'].value,'2.0');
  }
  const e=roles();e.check_2_6.checked=true;e.check_2_6.fire('change');
  e.check_2_14.checked=true;e.check_2_14.fire('change');
  assert.equal(e.check_2_6.checked,true);
});

test('selecting SIC after Dual preserves Dual just as the flight form does', () => {
  const e=roles();
  e.check_2_15.checked=true;e.check_2_15.fire('change');
  e.check_2_6.checked=true;e.check_2_6.fire('change');
  assert.equal(e.check_2_15.checked,true);
  assert.equal(e.check_2_6.checked,true);
});
