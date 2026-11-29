const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/signoff_updates.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
function setup(responses = []) {
  const timers = new Map(), events = {}, calls = [];
  let nextTimer = 1;
  const status = {textContent: 'Awaiting Instructor Signature', classList: {add(value) {status.color = value;}}};
  const actions = {hidden: false}, link = {hidden: true};
  const card = {dataset: {signoffCard: '12'}, querySelector(selector) {
    return selector === '[data-signoff-status]' ? status : selector === '[data-signoff-pending-actions]' ? actions : link;
  }};
  const region = {dataset: {signoffUpdates: '/training/invitations/status/'}, querySelectorAll: () => [card]};
  const document = {hidden: false, querySelector: () => region, addEventListener(name, callback) {
    if (name === 'DOMContentLoaded') callback(); else events[name] = callback;
  }};
  const navigator = {onLine: true};
  vm.runInNewContext(code, {document, navigator, URL, AbortController,
    window: {location: {origin: 'https://example.test'}, addEventListener: (name, callback) => events[name] = callback},
    setTimeout(callback, delay) {const id = nextTimer++; timers.set(id, {callback, delay}); return id;},
    clearTimeout: id => timers.delete(id),
    fetch: async (url, options) => {
      calls.push({url: url.toString(), options});
      const value = responses.shift();
      if (value instanceof Error) throw value;
      return {ok: true, json: async () => ({invitations: [{id: 12, ...value}]})};
    }});
  const fire = delay => {for (const [id, timer] of timers) if (timer.delay === delay) {timers.delete(id); timer.callback(); return;}
    throw new Error('No timer for ' + delay);};
  return {status, actions, link, timers, events, calls, document, navigator, fire};
}
test('a pending invitation becomes Signed with its account-owned link without a reload', async () => {
  const state = setup([{state: 'pending'}, {state: 'signed', url: '/endorsements/42/'}]);
  await flush();
  assert.equal(state.calls[0].url, 'https://example.test/training/invitations/status/?id=12');
  assert.equal(state.calls[0].options.cache, 'no-store');
  state.fire(5000); await flush();
  assert.equal(state.status.textContent, 'Signed');
  assert.equal(state.link.href, '/endorsements/42/');
  assert.equal(state.link.hidden, false);
  assert.equal(state.actions.hidden, true);
  assert.equal(state.timers.size, 0);
});
test('background tabs pause updates and returning to the tab checks immediately', async () => {
  const state = setup([{state: 'pending'}, {state: 'expired'}]); await flush();
  state.document.hidden = true; state.events.visibilitychange();
  assert.equal(state.timers.size, 0);
  state.document.hidden = false; state.events.visibilitychange(); await flush();
  assert.equal(state.status.textContent, 'Invitation Expired');
  assert.equal(state.link.hidden, true);
  assert.equal(state.timers.size, 0);
});
test('network failure preserves the waiting card and backs off before retrying', async () => {
  const state = setup([new Error('offline'), {state: 'cancelled'}]); await flush();
  assert.equal(state.status.textContent, 'Awaiting Instructor Signature');
  assert.equal(state.actions.hidden, false);
  state.fire(10000); await flush();
  assert.equal(state.status.textContent, 'Invitation Cancelled');
  assert.equal(state.timers.size, 0);
});
