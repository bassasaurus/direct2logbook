const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/signoff_updates.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
function setup(responses = [], recordRefresh = false, recordFailures = 0, target = '[data-signoff-records]', detail = false) {
  const timers = new Map(), events = {}, calls = [];
  let nextTimer = 1;
  const status = {textContent: 'Awaiting Instructor Signature', classList: {add(value) {status.color = value;}}};
  const actions = {hidden: false}, link = {hidden: true};
  const card = {dataset: {signoffCard: '12'}, remove(){this.removed=true;}, animate(frames,options){this.animation=options;return {finished:Promise.resolve()};}, querySelector(selector) {
    return selector === '[data-signoff-status]' ? status : selector === '[data-signoff-pending-actions]' ? actions : link;
  }};
  const region = {dataset: {signoffUpdates: '/training/invitations/status/', signoffRecordsTarget:target}, querySelectorAll: () => [card]};
  const records = {replaceChildren(...nodes) {this.nodes=nodes;}};
  const detailParts = Object.fromEntries(['.detail-record-actions', '[data-flight-index]', '[data-flight-lesson-action]'].map(selector => [selector, {replaceChildren(...nodes) {this.nodes = nodes;}}]));
  const document = {hidden: false, querySelectorAll: () => [region], querySelector: selector => selector===target ? (recordRefresh ? records : null) : (detail && detailParts[selector] || region), addEventListener(name, callback) {
    if (name === 'DOMContentLoaded') callback(); else events[name] = callback;
  }};
  const navigator = {onLine: true};
  vm.runInNewContext(code, {document, navigator, URL, AbortController,
    DOMParser: class {parseFromString() {return {querySelector:()=>({childNodes:['signed row']})};}},
    window: {location: {origin: 'https://example.test', href:detail ? 'https://example.test/flights/logbook/detail/99/' : 'https://example.test/training/'}, addEventListener: (name, callback) => events[name] = callback},
    setTimeout(callback, delay) {const id = nextTimer++; timers.set(id, {callback, delay}); return id;},
    clearTimeout: id => timers.delete(id),
    fetch: async (url, options) => {
      calls.push({url: url.toString(), options});
      if(options.headers.Accept==='text/html')return {ok:recordFailures--<=0,text:async()=>'<table>signed row</table>'};
      const value = responses.shift();
      if (value instanceof Error) throw value;
      return {ok: true, json: async () => ({invitations: [{id: 12, ...value}]})};
    }});
  const fire = delay => {for (const [id, timer] of timers) if (timer.delay === delay) {timers.delete(id); timer.callback(); return;}
    throw new Error('No timer for ' + delay);};
  return {status, actions, link, timers, events, calls, document, navigator, fire, records, card, detailParts};
}
test('a pending invitation becomes Signed with its account-owned link without a reload', async () => {
  const state = setup([{state: 'pending'}, {state: 'signed', url: '/endorsements/42/'}],true);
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

test('signing refreshes saved records then fades away the waiting card without navigating', async () => {
  const state=setup([{state:'signed',url:'/endorsements/42/'}],true);await flush();
  assert.equal(state.status.textContent,'Signed');
  assert.equal(state.calls[1].url,'https://example.test/training/');
  assert.equal(state.calls[1].options.headers.Accept,'text/html');
  assert.deepEqual(state.records.nodes,['signed row']);
  assert.equal(state.card.animation.delay,500);
  assert.equal(state.card.animation.duration,200);
  assert.equal(state.card.removed,true);
  assert.equal(state.actions.hidden,true);
});

test('a failed list update keeps the signed link available and retries before removing the card', async () => {
  const state=setup([{state:'signed',url:'/endorsements/42/'},{state:'signed',url:'/endorsements/42/'}],true,1);
  await flush();assert.equal(state.card.removed,undefined);assert.equal(state.link.hidden,false);
  state.fire(5000);await flush();assert.equal(state.card.removed,true);assert.equal(state.timers.size,0);
});

test('CFI signing refreshes its own record region rather than the pilot list', async () => {
  const state=setup([{state:'signed',url:'/endorsements/42/'}],true,0,'#cfi-records');
  await flush();
  assert.equal(state.status.textContent,'Signed');
  assert.deepEqual(state.records.nodes,['signed row']);
  assert.equal(state.card.removed,true);
});

test('flight detail updates the lesson list, action lock, index lock and lock note without reloading', async () => {
  const state = setup([{state:'signed',url:'/endorsements/42/'}],true,0,'#flight-lesson-records',true);
  await flush();
  assert.equal(state.calls[1].url,'https://example.test/flights/logbook/detail/99/');
  assert.deepEqual(state.records.nodes,['signed row']);
  for (const part of Object.values(state.detailParts)) assert.deepEqual(part.nodes,['signed row']);
  assert.equal(state.card.removed,true);
  assert.equal(state.timers.size,0);
});
