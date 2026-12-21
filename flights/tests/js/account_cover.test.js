const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../../../static/js/account_cover.js'), 'utf8');

function render(storage, page = 'account_login', method = 'GET') {
  const image = {dataset: {coverBase: '/static/img/account-covers/', coverPage: page, coverMethod: method}};
  vm.runInNewContext(source, {
    document: {querySelector: () => image},
    window: {sessionStorage: storage},
    Math: {random: () => 0, floor: Math.floor},
  });
  return image;
}

test('opening login and signup rotates through the seven retained photos without immediate repeats', () => {
  let value = null;
  const storage = {getItem: () => value, setItem: (_, next) => {value = next;}};
  const images = Array.from({length: 8}, (_, index) => render(storage, index % 2 ? 'account_signup' : 'account_login').src);
  assert.equal(new Set(images.slice(0, 7)).size, 7);
  assert.equal(images[7], images[0]);
  assert.ok(images.every(src => !src.endsWith('cover-31.webp')));
});

test('validation errors and reset pages retain the current cover', () => {
  let value = '3';
  const storage = {getItem: () => value, setItem: (_, next) => {value = next;}};
  assert.match(render(storage, 'account_signup', 'POST').src, /cover-35.webp$/);
  assert.match(render(storage, 'account_reset_password').src, /cover-35.webp$/);
});

test('blocked or malformed browser storage still gives a valid personal photograph', () => {
  const blocked = {getItem: () => {throw new Error('Blocked');}};
  assert.match(render(blocked).src, /cover-32.webp$/);
  for (const value of ['NaN', '-1', '7', '99']) {
    assert.match(render({getItem: () => value, setItem: () => {}}).src, /cover-32.webp$/);
  }
});
