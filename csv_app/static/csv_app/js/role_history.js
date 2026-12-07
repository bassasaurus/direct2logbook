/* Role periods are validated and applied by the server, never by the client. */
(function () {
  const section = document.querySelector('[data-role-history]');
  if (!section) return;
  const enabled = section.querySelector('[name="use_role_history"]');
  const fields = section.querySelector('[data-role-history-fields]');
  const stored = section.querySelector('[name="role_history"]');
  const periods = section.querySelector('[data-role-periods]');
  const template = document.getElementById('csv-role-period-template');
  function dateValue(input) {
    const picker = input._flatpickr;
    const selected = picker?.selectedDates[0];
    if (selected && input.value === picker.formatDate(selected, picker.config.dateFormat))
      return picker.formatDate(selected, 'Y-m-d');
    return input.value || 'Enter a To date';
  }
  function serialize() {
    const rows = Array.from(periods.children);
    const ranges = rows.map((row, index) => {
      const end = row.querySelector('[data-history-end]');
      const fileEnd = row.querySelector('[data-history-file-end]');
      const first = row.querySelector('[data-history-first]');
      const from = row.querySelector('[data-history-from]');
      first.hidden = index !== 0; from.hidden = index === 0;
      fileEnd.disabled = index !== rows.length - 1;
      if (fileEnd.disabled) fileEnd.checked = false;
      fileEnd.closest('label').hidden = fileEnd.disabled;
      end.disabled = fileEnd.checked;
      row.querySelector('[data-history-date-wrap]').hidden = fileEnd.checked;
      const start = index === 0 ? (row.querySelector('[data-history-beginning]').checked ? '' : 'Select Beginning of File')
        : dateValue(rows[index - 1].querySelector('[data-history-end]'));
      from.textContent = index ? rows[index - 1].querySelector('[data-history-end]').value || 'Select Previous To Date' : '';
      return {role: row.querySelector('[data-history-role]').value, start, end: fileEnd.checked ? '' : dateValue(end)};
    });
    stored.value = JSON.stringify(ranges);
    stored.dispatchEvent(new Event('input', {bubbles: true}));
  }
  function add(value = {}) {
    const row = template.content.firstElementChild.cloneNode(true);
    row.querySelector('[data-history-role]').value = value.role || '';
    const end = row.querySelector('[data-history-end]');
    row.querySelector('[data-history-beginning]').checked = value.start === '' || !periods.children.length;
    end.value = /^\d{4}-\d{2}-\d{2}$/.test(value.end || '') ? value.end : '';
    row.querySelector('[data-history-file-end]').checked = value.end === '';
    row.addEventListener('change', serialize);
    row.addEventListener('input', serialize);
    row.querySelector('[data-remove-role-period]').addEventListener('click', () => {end._flatpickr?.destroy(); row.remove(); serialize();});
    periods.appendChild(row);
    window.setupEndorsementCalendar?.(end);
  }
  let saved = [];
  try {saved = JSON.parse(stored.value || '[]');} catch (_) { /* Server will explain invalid saved data. */ }
  if (Array.isArray(saved) && saved.length) saved.sort((a, b) => (a.start || '').localeCompare(b.start || '')).forEach((value, index, values) => add({...value, end: value.end ?? values[index + 1]?.start ?? ''})); else add();
  fields.hidden = !enabled.checked;
  enabled.addEventListener('change', () => {fields.hidden = !enabled.checked; serialize();});
  section.querySelector('[data-add-role-period]').addEventListener('click', () => {
    if (periods.children.length < 50) {add({end: ''}); serialize();}
  });
  serialize();
})();
