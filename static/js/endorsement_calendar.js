// Date presentation only. Django validates completion and authorization dates.
window.setupEndorsementCalendar = input => {
  if (!input || !window.flatpickr || input._flatpickr) return;
  window.flatpickr(input, {
    dateFormat: 'M j, Y', ariaDateFormat: 'F j, Y', allowInput: true,
    parseDate: (value, format) => {
      if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {const [year,month,day]=value.split('-').map(Number);return new Date(year,month-1,day);}
      return window.flatpickr.parseDate(value,format);
    },
    maxDate: input.name === 'completed_date' || input.dataset?.dateNotFuture === 'true' ? 'today' : undefined,
    onReady: (_, __, picker) => picker.calendarContainer?.classList.add('endorsement-calendar'),
    onChange: () => input.dispatchEvent(new Event('input', {bubbles:true})),
    onClose: () => input.dispatchEvent(new Event('change', {bubbles:true})),
  });
};
document.addEventListener('DOMContentLoaded', () => {
  const input = document.getElementById('id_completed_date');
  if (input) window.setupEndorsementCalendar(input);
});
