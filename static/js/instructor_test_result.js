/* Result metadata only; signed endorsements stay immutable on the server. */
document.addEventListener('DOMContentLoaded', () => {
  function setup() {
    for (const form of document.querySelectorAll('form[data-cfi-result]')) {
      if (form.dataset.resultBound) continue;
      form.dataset.resultBound = 'true';
      const fields = form.querySelector('[data-result-fields]');
      const date = form.elements.test_date;
      const options = [...form.querySelectorAll('input[name="outcome"]')];
      const save = form.querySelector('button[type="submit"]');
      const lock = form.closest('tr').querySelector('[data-result-lock]');
      const feedback = form.querySelector('[data-result-feedback]');
      const value = () => options.find(option => option.checked)?.value;
      const canLock = () => ['passed', 'failed'].includes(value()) && Boolean(date.value);
      let saved = form.dataset.hasResult === 'true', locked = saved && canLock(), busy = false, timer;
      const render = () => {
        fields.disabled = locked || busy;
        date.required = value() !== 'pending';
        save.hidden = locked;
        save.disabled = locked || busy || !value() || !form.checkValidity();
        lock.disabled = busy || !saved || !canLock() || form.dataset.dirty === 'true';
        lock.setAttribute('aria-pressed', String(locked));
        const label = locked ? 'Unlock Test Result' : 'Lock Test Result';
        lock.setAttribute('aria-label', label); lock.title = label;
        lock.querySelector('i').className = locked ? 'site-lock-icon' : 'site-lock-icon is-unlocked';
        date._flatpickr?.set('clickOpens', !locked && !busy);
      };
      window.setupEndorsementCalendar?.(date);
      lock.addEventListener('click', () => { if (!lock.disabled) {locked = !locked; render();} });
      form.addEventListener('change', event => {
        if (locked || busy) return;
        if (options.includes(event.target)) {
          if (event.target.checked) options.forEach(option => {if (option !== event.target) option.checked = false;});
          else if (!value()) event.target.checked = true;
        }
        form.dataset.dirty = 'true'; render();
      });
      form.addEventListener('input', () => {
        if (!locked && !busy) {form.dataset.dirty = 'true'; render();}
      });
      form.addEventListener('submit', async event => {
        event.preventDefault();
        if (locked || busy || !form.checkValidity() || !value()) return;
        const body = new FormData(form); // Read controls before disabling them.
        clearTimeout(timer); busy = true; render(); feedback.textContent = 'Saving…';
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 15000);
        try {
          const response = await fetch(form.action, {method:'POST', credentials:'same-origin',
            headers:{Accept:'application/json'}, body, signal:controller.signal});
          const result = await response.json();
          if (!response.ok) {
            feedback.textContent = Object.values(result.errors || {}).flat().map(error => error.message).join(' ') || 'Could not save. Try again.';
            return;
          }
          saved = true; locked = canLock(); delete form.dataset.dirty;
          const retention = form.closest('tr')?.querySelector('[data-retain-until]');
          if (retention && result.retain_until) retention.textContent = result.retain_until;
          if (result.test_result_summary) {
            const summary = document.querySelector('[data-cfi-result-summary]');
            if (summary) {
              const stats = result.test_result_summary;
              summary.querySelector('[data-pass-percentage]').textContent = stats.total ? `${stats.passed_percent}%` : '—';
              summary.querySelector('[data-result-total]').textContent = `${stats.total} Completed Test${stats.total === 1 ? '' : 's'}`;
            }
          }
          if (result.gold_seal_progress) {
            const target = document.querySelector('[data-gold-seal-summary]');
            const stats = result.gold_seal_progress;
            if (target) target.textContent = `${stats.total}/10 Practical Tests · First-Attempt Pass ${stats.total ? stats.passed_percent + '%' : '—'} · ${stats.performance_met ? 'Performance Target Met' : 'Target: 80%'}`;
          }
          feedback.textContent = 'Saved.';
          form.dispatchEvent(new Event('form-saved'));
          timer = setTimeout(() => {feedback.textContent = '';}, 3000);
        } catch {feedback.textContent = 'Not saved. Check your connection and try again.';}
        finally {clearTimeout(timeout); busy = false; render();}
      });
      render();
    }
  }
  setup();
  document.addEventListener('endorsement-records-updated', setup);
  const outcome = document.getElementById('id_outcome');
  const date = document.getElementById('id_test_date');
  if (outcome && date) {
    window.setupEndorsementCalendar?.(date);
    const update = () => { date.required = !outcome.querySelector('input[value="pending"]:checked'); };
    outcome.addEventListener('change', event => {
      if (event.target.checked) outcome.querySelectorAll('input').forEach(input => {if (input !== event.target) input.checked = false;});
      update();
    });
    update();
  }
});
