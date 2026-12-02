const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function form(values) {
  const handlers = {};
  const elements = Object.fromEntries(['pic','sic','solo','dual','cfi'].map(id => [id,{checked:Boolean(values[id])}]));
  const buttons = {
    '[data-flight-validation] button[name="after_save"][value="detail"]': {hidden:false},
    '[data-flight-validation] button[name="after_save"][value="lesson"]': {},
    '[data-flight-validation] button[data-dual-save]': {},
  };
  function $(target) {
    const ids = typeof target === 'string' ? target.split(',').map(value => value.trim().slice(1)) : [Object.keys(elements).find(id => elements[id] === target)];
    const selected = buttons[target] ? [buttons[target]] : ids.map(id => elements[id]);
    const bind = fn => { ids.forEach(id => (handlers[id] ??= []).push(fn)); return api; };
    const api = {
      change: bind,
      on: (_event,fn) => bind(fn),
      prop: (name,value) => { selected.forEach(element => { element[name] = value; }); return api; },
      text: value => { selected.forEach(element => { element.text = value; }); return api; },
      is: () => selected[0].checked,
    };
    return api;
  }
  const script = fs.readFileSync(path.join(__dirname,'../../templates/flights/flight_form_checkbox_logic.html'),'utf8')
    .split('function updateDeviceFields()')[0].replace('<script type="text/javascript">','');
  vm.runInNewContext(script, {$});
  return { values: () => Object.fromEntries(Object.entries(elements).map(([id,el]) => [id,el.checked])),
    buttons: () => ({save:buttons[Object.keys(buttons)[0]],lesson:buttons[Object.keys(buttons)[1]],update:buttons[Object.keys(buttons)[2]]}),
    toggle: id => { elements[id].checked = !elements[id].checked; handlers[id].forEach(fn => fn.call(elements[id])); } };
}

const clears = {pic:['sic'],sic:['pic','solo'],solo:['sic','dual','cfi'],dual:['solo','sic','cfi'],cfi:['dual','solo']};
for (const role of Object.keys(clears)) for (const checked of [false,true]) {
  test(`${checked ? 'deselecting' : 'selecting'} ${role} matches mobile checkbox rules`, () => {
    const before = Object.fromEntries(Object.keys(clears).map(id => [id,true]));
    before[role] = checked;
    const page = form(before);page.toggle(role);
    const expected = {...before,[role]:!checked};
    for (const other of clears[role]) expected[other] = false;
    if (role === 'solo' && !checked) expected.pic = true;
    assert.deepEqual(page.values(),expected);
  });
}
test('Solo selects PIC; Dual Received and CFI preserve PIC; CFI can stand alone', () => {
  const page = form({});
  page.toggle('cfi');assert.deepEqual(page.values(),{pic:false,sic:false,solo:false,dual:false,cfi:true});
  page.toggle('solo');assert.equal(page.values().pic,true);assert.equal(page.values().cfi,false);
  page.toggle('dual');assert.equal(page.values().pic,true);assert.equal(page.values().solo,false);
  page.toggle('cfi');assert.equal(page.values().pic,true);assert.equal(page.values().dual,false);
});

test('Dual requires the lesson save action and other roles restore the regular action', () => {
  const page = form({});
  assert.equal(page.buttons().save.hidden,false);
  assert.equal(page.buttons().update.text,'Save Changes');
  page.toggle('dual');
  assert.equal(page.buttons().save.hidden,true);
  assert.equal(page.buttons().lesson.text,'Save & Enter Lesson Details');
  assert.equal(page.buttons().update.text,'Save & Enter Lesson Details');
  page.toggle('solo');
  assert.equal(page.values().dual,false);
  assert.equal(page.buttons().save.hidden,false);
  assert.equal(page.buttons().update.text,'Save Changes');
});
