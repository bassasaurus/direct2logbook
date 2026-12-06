// Presentation only: Django resolves the selected month to its final day.
window.setupEndorsementMonth = input => {
  if (input.monthPicker) return;
  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const today = new Date();
  const saved = /^(\d{4})-(\d{2})/.exec(input.value);
  let selected = saved ? `${saved[1]}-${saved[2]}` : '';
  const container = document.createElement('div');
  container.className = 'endorsement-month-picker';
  const trigger = document.createElement('button');
  trigger.type = 'button'; trigger.className = 'form-control text-start';
  trigger.setAttribute('aria-label', input.getAttribute('aria-label') || 'Certificate Expiration');
  trigger.setAttribute('aria-expanded', 'false');
  const popup = document.createElement('div');
  popup.className = 'endorsement-month-popup'; popup.hidden = true;
  const heading = document.createElement('div'); heading.className = 'endorsement-month-year';
  const year = document.createElement('input');
  year.type = 'number'; year.min = '1'; year.max = '9999'; year.className = 'form-control text-center';
  year.setAttribute('aria-label', 'Year'); year.value = saved ? saved[1] : today.getFullYear();
  const grid = document.createElement('div'); grid.className = 'endorsement-month-grid';
  const close = () => { popup.hidden = true; trigger.setAttribute('aria-expanded', 'false'); };
  const render = () => {
    trigger.textContent = selected ? `${months[Number(selected.slice(5))-1]} ${selected.slice(0,4)}` : 'Select Month / Year';
    grid.querySelectorAll('button').forEach((button, index) => {
      const value = `${String(year.value).padStart(4,'0')}-${String(index+1).padStart(2,'0')}`;
      button.setAttribute('aria-pressed', String(value === selected));
      button.classList.toggle('is-current-month', Number(year.value) === today.getFullYear() && index === today.getMonth());
    });
  };
  const changeYear = step => {
    year.value = Math.max(1, Math.min(9999, Number(year.value) + step)); render();
  };
  const arrow = (label, text, step) => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-outline-secondary';
    button.textContent = text; button.setAttribute('aria-label', label);
    button.addEventListener('click', () => changeYear(step)); return button;
  };
  heading.append(arrow('Previous Year', '‹', -1), year, arrow('Next Year', '›', 1));
  months.forEach((month, index) => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-outline-secondary'; button.textContent = month;
    button.addEventListener('click', () => {
      if (!year.checkValidity()) { year.reportValidity(); return; }
      selected = `${String(year.value).padStart(4,'0')}-${String(index+1).padStart(2,'0')}`;
      input.value = selected; render(); close(); trigger.focus();
      input.dispatchEvent(new Event('input', {bubbles:true}));
      input.dispatchEvent(new Event('change', {bubbles:true}));
    });
    grid.append(button);
  });
  popup.append(heading, grid); container.append(trigger, popup);
  trigger.addEventListener('click', () => {
    popup.hidden = !popup.hidden; trigger.setAttribute('aria-expanded', String(!popup.hidden));
    if (!popup.hidden) {
      year.value = selected ? Number(selected.slice(0,4)) : today.getFullYear(); render();
      const index = selected ? Number(selected.slice(5))-1 : today.getMonth();
      grid.querySelectorAll('button')[index].focus();
    }
  });
  year.addEventListener('input', render);
  container.addEventListener('keydown', event => { if (event.key === 'Escape') { close(); trigger.focus(); } });
  document.addEventListener('click', event => { if (!container.contains(event.target)) close(); });
  const required = input.required; input.type = 'hidden'; input.required = false;
  input.after(container); input.monthPicker = {trigger, year, grid, setValue(value) {
    const match = /^(\d{4})-(\d{2})/.exec(value || '');
    selected = match ? `${match[1]}-${match[2]}` : '';
    input.value = selected; year.value = match ? match[1] : today.getFullYear(); render();
  }};
  window.setEndorsementMonthRequired(input, required); render();
};
window.setEndorsementMonthRequired = (input, required) => {
  if (!input.monthPicker) { input.required = required; return; }
  input.required = false; input.monthPicker.trigger.setAttribute('aria-required', String(required));
};
document.addEventListener('DOMContentLoaded', () => {
  const input = document.getElementById('id_instructor_end_date');
  if (input && !input.closest('[data-instructor-date-from-settings]')) window.setupEndorsementMonth(input);
});
