const test = require('node:test');
const assert = require('node:assert/strict');
const {setupDistanceUnits} = require('../../../static/js/leaflet/distance_units.js');

function formState(request) {
  const selector = {value: 'nm'};
  const status = {hidden: true, textContent: ''};
  const buttons = ['nm', 'mi', 'km'].map(value => ({value, disabled: false,
    setAttribute(name, value) { this[name] = value; }}));
  const changes = [], notifications = [];
  const form = {action: 'http://localhost/api/distance-preference/', handlers: {},
    setAttribute(name, value) { this[name] = value; },
    querySelector(name) { return name === '#distance-unit' ? selector
      : name === '[data-distance-unit-status]' ? status : {value: 'synthetic-csrf'}; },
    querySelectorAll() { return buttons; },
    addEventListener(name, callback) { this.handlers[name] = callback; },
    dispatchEvent(event) { notifications.push({event: event.type, unit: selector.value}); }};
  setupDistanceUnits(form, () => changes.push(selector.value), request);
  function submit(unit) {
    const event = {submitter: {value: unit}, prevented: false, preventDefault() { this.prevented = true; }};
    return {event, done: form.handlers.submit(event)};
  }
  return {selector, status, buttons, changes, notifications, form, submit};
}

test('units update immediately and persist with CSRF without navigation', async () => {
  let finish, options;
  const state = formState((_url, request) => { options = request; return new Promise(resolve => { finish = resolve; }); });
  const pending = state.submit('km');
  assert.equal(pending.event.prevented, true);
  assert.equal(state.selector.value, 'km');
  assert.deepEqual(state.changes, ['km']);
  assert.ok(state.buttons.every(button => button.disabled));
  assert.equal(options.method, 'PUT');
  assert.equal(options.credentials, 'same-origin');
  assert.equal(options.headers['X-CSRFToken'], 'synthetic-csrf');
  assert.equal(options.body, JSON.stringify({unit: 'km'}));
  finish({ok: true, json: async () => ({unit: 'km'})});
  await pending.done;
  assert.equal(state.selector.value, 'km');
  assert.ok(state.buttons.every(button => !button.disabled));
  assert.equal(state.buttons[2]['aria-pressed'], 'true');
  assert.equal(state.form['aria-busy'], 'false');
  assert.equal(state.status.hidden, true);
});

test('network and server failures restore units and allow retry', async () => {
  for (const response of [() => Promise.reject(new Error('offline')),
    async () => ({ok: false}), async () => ({ok: true, json: async () => ({unit: 'nm'})})]) {
    const state = formState(response);
    await state.submit('mi').done;
    assert.deepEqual(state.changes, ['mi', 'nm']);
    assert.deepEqual(state.notifications, [{event:'distanceunitchange',unit:'mi'}, {event:'distanceunitchange',unit:'nm'}]);
    assert.equal(state.selector.value, 'nm');
    assert.equal(state.status.hidden, false);
    assert.match(state.status.textContent, /Could not save units/);
    assert.ok(state.buttons.every(button => !button.disabled));
  }
});

test('same-unit clicks and submissions during a save do not send duplicate writes', async () => {
  let finish, calls = 0;
  const state = formState(() => { calls++; return new Promise(resolve => { finish = resolve; }); });
  await state.submit('nm').done;
  assert.equal(calls, 0);
  const pending = state.submit('km');
  await state.submit('mi').done;
  assert.equal(calls, 1);
  assert.equal(state.selector.value, 'km');
  finish({ok: true, json: async () => ({unit: 'km'})});
  await pending.done;
});
