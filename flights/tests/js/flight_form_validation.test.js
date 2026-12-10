const test = require('node:test');
const assert = require('node:assert/strict');
const {flightEntryErrors, flightEntryWarnings} = require('../../../static/js/flight_form_validation.js');
const {simulatorEntryErrors} = require('../../../static/js/simulator_validation.js');
const valid = {date: 'Nov 23, 2026', aircraft_type: '737', registration: 'N737', route: 'IAH-ORD', duration: '2.5', pilot_in_command: true};

test('night cannot exceed duration and editing duration rechecks the limit', () => {
  for (const night of ['', '0', '0.3', '2.5']) assert.equal(flightEntryErrors({...valid, night}, simulatorEntryErrors).night, undefined);
  assert.equal(flightEntryErrors({...valid, night: '2.6'}, simulatorEntryErrors).night, 'Night cannot exceed Duration.');
  assert.equal(flightEntryErrors({...valid, night: '1.2', duration: '1.1'}, simulatorEntryErrors).night, 'Night cannot exceed Duration.');
  assert.equal(flightEntryErrors({...valid, night: '1.2', duration: '1.2'}, simulatorEntryErrors).night, undefined);
  assert.equal(flightEntryErrors({...valid, night: '1.2', duration: ''}, simulatorEntryErrors).night, undefined);
});

test('required fields are identified immediately, and valid ordinary entries clear them', () => {
  assert.deepEqual(flightEntryErrors({}, simulatorEntryErrors), {date: 'Required', aircraft_type: 'Required', duration: 'Required', registration: 'Required', route: 'Required', flight_role: 'Required'});
  assert.deepEqual(flightEntryErrors(valid, simulatorEntryErrors), {});
});

test('sim entries replace tail and route requirements with staged device feedback', () => {
  let values = {...valid, simulator: true, registration: '', route: ''};
  assert.deepEqual(flightEntryErrors(values, simulatorEntryErrors), {device_type: 'Select device type.'});
  values = {...values, device_type: 'ATD', device_id: 'A42', instrument_credit_eligible: true};
  assert.deepEqual(flightEntryErrors(values, simulatorEntryErrors), {atd_type: 'Select BATD or AATD.'});
  values.atd_type = 'AATD';
  assert.deepEqual(flightEntryErrors(values, simulatorEntryErrors), {dual: 'Dual Received required.'});
  values.dual = true;
  assert.deepEqual(flightEntryErrors(values, simulatorEntryErrors), {simulated_instrument: 'Instrument time required.'});
  values.simulated_instrument = '1.5';
  assert.deepEqual(flightEntryErrors(values, simulatorEntryErrors), {});
});

test('solo landings and positive duration receive inline feedback', () => {
  assert.equal(flightEntryErrors({...valid, duration: '0'}, simulatorEntryErrors).duration, 'Duration Must Be Greater Than Zero.');
  assert.ok(flightEntryErrors({...valid, solo: true}, simulatorEntryErrors).landings_day);
  assert.deepEqual(flightEntryErrors({...valid, solo: true, landings_night: 1}, simulatorEntryErrors), {});
});


test('positive full-stop count requires Night landings and Night duration', () => {
  const selected = {...valid,night_full_stop_count:1};
  assert.equal(flightEntryErrors(selected, simulatorEntryErrors).night_full_stop_count,'Full stops cannot exceed Night landings.');
  assert.equal(flightEntryErrors({...selected,landings_night:1}, simulatorEntryErrors).night,'Night time required for Full Stops.');
  assert.deepEqual(flightEntryErrors({...selected,landings_night:1,night:'.1'}, simulatorEntryErrors),{});
});


test('commas and tabs anywhere in Remarks block submission until corrected', () => {
  for (const remarks of [',note','note,','one,two'])
    assert.equal(flightEntryErrors({...valid,remarks},simulatorEntryErrors).remarks,'Remove commas to prevent export corruption.');
  for (const remarks of ['\tnote','note\t','one\ttwo'])
    assert.equal(flightEntryErrors({...valid,remarks},simulatorEntryErrors).remarks,'Remove tabs to prevent export corruption.');
  assert.equal(flightEntryErrors({...valid,remarks:'one, two\tthree'},simulatorEntryErrors).remarks,'Remove commas to prevent export corruption. Remove tabs to prevent export corruption.');
  assert.deepEqual(flightEntryErrors({...valid,remarks:'Corrected notes'},simulatorEntryErrors),{});
});

test('night full-stop count stays separate from all night landings', () => {
  const mixed = {...valid, night:'.5',landings_night:'3',night_full_stop_count:'1'};
  assert.deepEqual(flightEntryErrors(mixed, simulatorEntryErrors), {});
  assert.equal(flightEntryErrors({...mixed,night_full_stop_count:'4'}, simulatorEntryErrors).night_full_stop_count,'Full stops cannot exceed Night landings.');
  assert.equal(flightEntryErrors({...mixed,night_full_stop_count:'1.5'}, simulatorEntryErrors).night_full_stop_count,'Use a whole number of zero or more.');
  assert.equal(flightEntryErrors({...mixed,night:'0'}, simulatorEntryErrors).night,'Night time required for Full Stops.');
});


test('new operating-rule controls require a single valid choice for actual flights', () => {
  for (const operating_rule of ['', '92', '91/135']) assert.equal(flightEntryErrors({...valid, operating_rule}, simulatorEntryErrors).operating_rule, 'Required');
  for (const operating_rule of ['91','121','125','135','137']) assert.equal(flightEntryErrors({...valid, operating_rule}, simulatorEntryErrors).operating_rule, undefined);
  assert.equal(flightEntryErrors({...valid,operating_rule:'',legacy_operating_rule:true},simulatorEntryErrors).operating_rule,undefined);
  assert.equal(flightEntryErrors({...valid,simulator:true,operating_rule:''},simulatorEntryErrors).operating_rule,undefined);
});


test('Duration accepts sixty hours and rejects larger values inline', () => {
  for (const duration of ['30.1', '59.9', '60.0'])
    assert.equal(flightEntryErrors({...valid, duration}, simulatorEntryErrors).duration, undefined);
  for (const duration of ['60.1', '99.9'])
    assert.equal(flightEntryErrors({...valid, duration}, simulatorEntryErrors).duration, 'Duration Cannot Exceed 60.0 Hours.');
});


test('review notice above thirty hours does not invalidate an otherwise valid form', () => {
  for (const duration of ['30.1', '60.0']) {
    assert.equal(flightEntryWarnings({...valid, duration}).duration, 'Duration Exceeds 30 Hours. Please Verify.');
    assert.equal(flightEntryErrors({...valid, duration}, simulatorEntryErrors).duration, undefined);
  }
  for (const duration of ['', '30.0', '60.1']) assert.deepEqual(flightEntryWarnings({...valid, duration}), {});
});


test('actual and simulated instrument each follow Duration without blocking blank fields', () => {
  for (const field of ['instrument','simulated_instrument']) {
    for (const value of ['',null,'0','0.5','2.5'])
      assert.equal(flightEntryErrors({...valid,[field]:value},simulatorEntryErrors)[field],undefined);
    assert.equal(flightEntryErrors({...valid,[field]:'2.6'},simulatorEntryErrors)[field],'Cannot exceed duration.');
    assert.equal(flightEntryErrors({...valid,duration:'1.0',[field]:'1.2'},simulatorEntryErrors)[field],'Cannot exceed duration.');
  }
});


test('combined aircraft instrument time uses exact tenths and leaves devices separate', () => {
  assert.equal(flightEntryErrors({...valid,duration:'0.3',instrument:'0.1',simulated_instrument:'0.2'},simulatorEntryErrors).instrument,undefined);
  const over={...valid,instrument:'1.3',simulated_instrument:'1.3'};
  assert.equal(flightEntryErrors(over,simulatorEntryErrors).instrument,'Combined instrument time cannot exceed Duration.');
  assert.equal(flightEntryErrors({...over,simulator:true,device_type:'FFS',device_id:'TEST'},simulatorEntryErrors).instrument,undefined);
});

test('landing counts accept zero and values above twenty but reject invalid whole counts', () => {
  for (const field of ['landings_day','landings_night']) {
    for (const count of ['',null,'0','21','100'])
      assert.equal(flightEntryErrors({...valid,[field]:count},simulatorEntryErrors)[field],undefined);
    for (const count of ['-1','1.5','bad','2147483648'])
      assert.ok(flightEntryErrors({...valid,[field]:count},simulatorEntryErrors)[field]);
  }
  const mixed={...valid,landings_night:'4',night_full_stop_count:'3',night:'.5'};
  assert.deepEqual(flightEntryErrors(mixed,simulatorEntryErrors),{});
});

test('approach feedback validates matching type and count and ignores deleted or unused rows', () => {
  const prefix='approach_set-0-';
  const check=values => flightEntryErrors({...valid,instrument:'0.1',[prefix+'runway']:'18R',...values},simulatorEntryErrors);
  assert.equal(check({[prefix+'approach_type']:'ILS',[prefix+'number']:'1',[prefix+'runway']:''})[prefix+'runway'],'Required');
  assert.deepEqual(check({[prefix+'approach_type']:'',[prefix+'number']:''}),{});
  assert.equal(check({[prefix+'approach_type']:'ILS',[prefix+'number']:''})[prefix+'number'],'Enter approach count.');
  for (const number of ['0','-1','1.5','bad','2147483648'])
    assert.equal(check({[prefix+'approach_type']:'ILS',[prefix+'number']:number})[prefix+'number'],'Use a positive whole number.');
  assert.equal(check({[prefix+'approach_type']:'',[prefix+'number']:'1'})[prefix+'approach_type'],'Choose approach type.');
  assert.deepEqual(check({[prefix+'approach_type']:'ILS',[prefix+'number']:'2'}),{});
  assert.deepEqual(check({[prefix+'approach_type']:'ILS',[prefix+'number']:'',[prefix+'DELETE']:true}),{});
  assert.deepEqual(check({[prefix+'approach_type']:'',[prefix+'number']:'3',[prefix+'historical_untyped']:true}),{});
});


test('CFI alone satisfies the role requirement without selecting PIC', () => {
  assert.deepEqual(flightEntryErrors({...valid, pilot_in_command:false, instructor:true}, simulatorEntryErrors), {});
});


test('historical operating-rule exemption allows blanks only, never unsupported values', () => {
  assert.deepEqual(flightEntryErrors({...valid,operating_rule:'',legacy_operating_rule:true},simulatorEntryErrors),{});
  for (const operating_rule of ['92','91/135'])
    assert.equal(flightEntryErrors({...valid,operating_rule,legacy_operating_rule:true},simulatorEntryErrors).operating_rule,'Required');
  assert.equal(flightEntryErrors({...valid,operating_rule:'',legacy_operating_rule:false},simulatorEntryErrors).operating_rule,'Required');
});

test('flight dates cannot exceed the browser local calendar date', () => {
  const today = new Date(2026, 11, 1, 23, 59);
  for (const date of ['Dec 1, 2026', '2026-12-01', '12/1/2026'])
    assert.equal(flightEntryErrors({...valid,date},simulatorEntryErrors,today).date,undefined);
  for (const date of ['Dec 2, 2026', '2026-12-02', '12/2/2026'])
    assert.equal(flightEntryErrors({...valid,date},simulatorEntryErrors,today).date,'Flight date cannot be in the future.');
});

test('approaches require some actual or simulated instrument time', () => {
  const values={...valid,'approach_set-0-approach_type':'ILS','approach_set-0-number':'1','approach_set-0-runway':'18R'};
  assert.ok(flightEntryErrors(values,simulatorEntryErrors).instrument);
  assert.ok(flightEntryErrors(values,simulatorEntryErrors).simulated_instrument);
  for (const field of ['instrument','simulated_instrument'])
    assert.deepEqual(flightEntryErrors({...values,[field]:'0.1'},simulatorEntryErrors),{});
  assert.deepEqual(flightEntryErrors({...values,'approach_set-0-DELETE':true},simulatorEntryErrors),{});
});

test('any filled approach field triggers instrument requirement', () => {
  for (const field of ['approach_type','airport','runway','number']) {
    const values={...valid,'approach_set-0-number':'',[`approach_set-0-${field}`]:'1'};
    assert.ok(flightEntryErrors(values,simulatorEntryErrors).instrument,field);
    assert.ok(flightEntryErrors(values,simulatorEntryErrors).simulated_instrument,field);
  }
});


test('visual-only approaches do not require instrument time; mixed rows still do', () => {
  const values={...valid,'approach_set-0-approach_type':'VISUAL','approach_set-0-number':'1','approach_set-0-runway':'18R'};
  assert.deepEqual(flightEntryErrors(values,simulatorEntryErrors),{});
  const mixed={...values,'approach_set-1-approach_type':'ILS','approach_set-1-number':'1','approach_set-1-runway':'18R'};
  assert.ok(flightEntryErrors(mixed,simulatorEntryErrors).instrument);
});
