const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('create and edit forms clear an existing tailnumber only when Aircraft Type changes', () => {
  for (const initial of ['C172','']) {
    const aircraft={value:initial}, registration={value:initial ? 'N12345' : ''};
    let change, notifications=0;
    const window={document:{getElementById:id => id==='id_aircraft_type' ? aircraft : registration},
      jQuery:element => ({on:(_events,callback) => {change=callback;},
        val:value => {element.value=value;return {trigger:()=>notifications++};}})};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../../../static/js/flight_relations.js'),'utf8'),{window});
    assert.equal(registration.value,initial ? 'N12345' : '');
    change();
    assert.equal(notifications,0);
    aircraft.value='B737';change();
    assert.equal(registration.value,null);
    registration.value='N737NEW';change();
    assert.equal(registration.value,'N737NEW');
    aircraft.value='';change();
    assert.equal(registration.value,null);
    assert.equal(notifications,2);
  }
});
