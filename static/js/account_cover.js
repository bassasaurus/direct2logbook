(() => {
  'use strict';
  const image = document.querySelector('[data-account-cover]');
  if (!image) return;
  const descriptions = [
    'Snowy mountains from the flight deck',
    'Flight-deck instruments at night', 'Sunset above a blanket of clouds',
    'Sunlight across cloud tops', 'Twilight horizon above city lights',
    'Coastline and clouds at sunset',
    'Snow-covered mountain ridges beneath a winter sky',
    'Snowy peaks beyond a yellow aircraft nose',
    'Rows of scattered clouds over farmland and the coast',
    'A towering cloud spreading into an anvil beneath a deep blue sky',
  ];
  const key = 'd2lb.account.cover';
  let index = Math.floor(Math.random() * descriptions.length);
  try {
    const previous = Number.parseInt(window.sessionStorage.getItem(key), 10);
    const valid = Number.isInteger(previous) && previous >= 0 && previous < descriptions.length;
    const entry = ['account_login', 'account_signup'].includes(image.dataset.coverPage);
    if (valid) index = entry && image.dataset.coverMethod === 'GET'
      ? (previous + 1) % descriptions.length : previous;
    window.sessionStorage.setItem(key, String(index));
  } catch (_) { /* Photos still work when browser storage is unavailable. */ }
  image.src = `${image.dataset.coverBase}cover-${32 + index}.webp`;
  image.alt = descriptions[index];
})();
