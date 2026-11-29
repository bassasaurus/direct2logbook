(function () {
  const shortcuts = [...document.querySelectorAll('[data-full-duration]')];
  function setRole(origin, index, checked) {
    const peer = shortcuts.find(item => item.dataset.roleRow === origin.dataset.roleRow && item.dataset.roleIndex === String(index));
    if (!peer) return;
    peer.checked = checked;
    const hours = document.getElementById(peer.dataset.fullDuration);
    const duration = document.getElementById(peer.dataset.durationField);
    if (hours && duration) {
      hours.value = checked ? duration.value : '0';
      hours.dispatchEvent(new Event('input', {bubbles: true}));
    }
  }
  for (const shortcut of shortcuts) {
    const hours = document.getElementById(shortcut.dataset.fullDuration);
    const duration = document.getElementById(shortcut.dataset.durationField);
    if (!hours || !duration) continue;
    shortcut.addEventListener('change', () => {
      const role = shortcut.dataset.roleIndex;
      if (role === '5') {
        if (shortcut.checked) setRole(shortcut, 6, false);
        else setRole(shortcut, 16, false);
      } else if (role === '6' && shortcut.checked) {
        setRole(shortcut, 5, false);
        setRole(shortcut, 16, false);
      } else if (role === '16' && shortcut.checked) {
        setRole(shortcut, 5, true);
        setRole(shortcut, 6, false);
        setRole(shortcut, 15, false);
        setRole(shortcut, 14, false);
      } else if (role === '15' && shortcut.checked) {
        setRole(shortcut, 6, false);
        setRole(shortcut, 16, false);
        setRole(shortcut, 14, false);
      } else if (role === '14' && shortcut.checked) {
        setRole(shortcut, 15, false);
        setRole(shortcut, 16, false);
      }
      hours.value = shortcut.checked ? duration.value : '0';
      hours.dispatchEvent(new Event('input', {bubbles: true}));
    });
    duration.addEventListener('input', () => {
      if (shortcut.checked) {
        hours.value = duration.value;
        hours.dispatchEvent(new Event('input', {bubbles: true}));
      }
    });
    hours.addEventListener('input', () => {
      // Typing a partial amount must not silently turn into the full duration.
      if (hours.value !== duration.value) shortcut.checked = false;
    });
  }
})();
