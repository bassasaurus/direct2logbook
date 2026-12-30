(() => {
  const gallery = document.querySelector('[data-tour-gallery]');
  if (!gallery) return;
  const image = gallery.querySelector('[data-tour-image]');
  const fullSize = gallery.querySelector('[data-tour-full-size]');
  const motionButton = gallery.querySelector('[data-tour-motion]');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let animationEnabled = !reducedMotion.matches;
  const caption = gallery.querySelector('[data-tour-caption]');
  const viewButtons = [...gallery.querySelectorAll('[data-tour-view]')];
  const themeButtons = [...gallery.querySelectorAll('[data-tour-theme]')];
  const mobileThemeButtons = [...document.querySelectorAll('[data-tour-mobile-theme]')];
  const titles = {logbook: 'Logbook', totals: 'All Totals', 'aircraft-totals': 'Aircraft Totals', statistics: 'Stats', iacra: 'IACRA', routes: 'Route Map', 'routes-globe': 'Route Globe', 'aircraft-detail': 'Aircraft Detail', 'tailnumber-detail': 'Tailnumber Detail', 'flight-detail': 'Flight Detail', endorsements: 'Private Pilot - Practical Test'};
  const requestedView = new URLSearchParams(window.location.search).get('view') || gallery.dataset.tourDefaultView;
  let view = Object.prototype.hasOwnProperty.call(titles, requestedView) ? requestedView : 'logbook';
  let theme = document.documentElement.dataset.bsTheme === 'light' ? 'day' : 'night';
  let mobileTheme = theme;
  function setSelected(buttons, value, key) {
    buttons.forEach(button => {
      const selected = button.dataset[key] === value;
      button.setAttribute('aria-pressed', String(selected));
      button.classList.toggle('btn-primary', selected);
      button.classList.toggle('btn-outline-secondary', !selected);
    });
  }
  function render() {
    const appearance = theme === 'day' ? 'Light' : 'Dark';
    const supportsAnimation = view === 'tailnumber-detail' || view === 'endorsements';
    const animated = supportsAnimation && animationEnabled;
    const src = `${image.dataset.tourBase}${view}-${theme}.${animated ? 'gif' : 'webp'}${view === 'routes-globe' ? '?v=20261221-2026' : ''}`;
    motionButton.hidden = !supportsAnimation;
    motionButton.textContent = animationEnabled ? 'Pause Animation' : 'Play Animation';
    motionButton.setAttribute('aria-pressed', String(animated));
    image.src = src;
    image.alt = view === 'endorsements'
      ? `Private Pilot Practical Test endorsement form being filled in ${appearance} mode with fictional test details.`
      : `Direct2Logbook web ${titles[view]} in ${appearance} mode; registration numbers blurred.`;
    fullSize.href = src;
    fullSize.setAttribute('aria-label', `Open ${titles[view]} Screenshot at Full Size`);
    caption.textContent = `${titles[view]} · ${appearance}`;
    setSelected(viewButtons, view, 'tourView');
    setSelected(themeButtons, theme, 'tourTheme');
  }
  function renderMobile() {
    const appearance = mobileTheme === 'day' ? 'Light' : 'Dark';
    setSelected(mobileThemeButtons, mobileTheme, 'tourMobileTheme');
    document.querySelectorAll('[data-endorsement-step]').forEach(link => {
      const src = `${image.dataset.tourBase}endorsement-${link.dataset.endorsementStep}-${mobileTheme}.png`;
      link.href = src;
      link.querySelector('img').src = src;
    });
    document.querySelectorAll('[data-tour-native]').forEach(native => {
      const platform = native.dataset.tourNative;
      const src = `${image.dataset.tourBase}${platform}-flight-detail-${mobileTheme}.webp`;
      native.src = src;
      native.alt = `${platform === 'ios' ? 'iOS' : 'Android'} flight details in ${appearance} mode; registration blurred.`;
      document.querySelector(`[data-tour-native-link="${platform}"]`).href = src;
    });
  }
  motionButton.addEventListener('click', () => {animationEnabled = !animationEnabled; render();});
  reducedMotion.addEventListener('change', event => {animationEnabled = !event.matches; render();});
  viewButtons.forEach(button => button.addEventListener('click', () => {view = button.dataset.tourView; render();}));
  themeButtons.forEach(button => button.addEventListener('click', () => {theme = button.dataset.tourTheme; render();}));
  mobileThemeButtons.forEach(button => button.addEventListener('click', () => {mobileTheme = button.dataset.tourMobileTheme; renderMobile();}));
  const viewer = document.getElementById('tour-image-viewer');
  if (viewer && window.bootstrap) {
    const expanded = viewer.querySelector('[data-tour-expanded-image]');
    const heading = viewer.querySelector('#tour-image-title');
    let sourceLink = null;
    document.querySelectorAll('[data-tour-full-size], [data-tour-native-link], [data-endorsement-step]').forEach(link => {
      link.addEventListener('click', event => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        sourceLink = link;
        expanded.src = link.href;
        expanded.alt = link.querySelector('img').alt;
        const step = link.dataset.endorsementStep && link.closest('figure').querySelector('figcaption');
        heading.textContent = step ? step.textContent : link.hasAttribute('data-tour-full-size') ? caption.textContent :
          `${link.dataset.tourNativeLink === 'ios' ? 'iOS' : 'Android'} · ${mobileTheme === 'day' ? 'Light' : 'Dark'}`;
        bootstrap.Modal.getOrCreateInstance(viewer).show(link);
      });
    });
    viewer.querySelector('[data-bs-dismiss="modal"]').addEventListener('click', () => {
      bootstrap.Modal.getOrCreateInstance(viewer).hide();
    });
    viewer.addEventListener('hidden.bs.modal', () => {
      expanded.removeAttribute('src');
      sourceLink?.focus({preventScroll: true});
    });
  }
  render();
  renderMobile();
})();
