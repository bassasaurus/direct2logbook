// Date presentation only. Django validates completion and authorization dates.
(function () {
  function updateYearSelector(picker) {
    const wrapper = picker.currentYearElement?.parentNode;
    if (!picker.calendarContainer || !wrapper?.parentNode) return;
    const header = wrapper.parentNode;
    let select = picker.d2lYearSelector;
    if (!select || select.parentNode !== header) {
      select = document.createElement('select');
      select.className = 'form-select form-select-sm endorsement-calendar-year';
      select.setAttribute('aria-label', 'Year');
      select.addEventListener('change', () => picker.changeYear(Number(select.value)));
      header.appendChild(select);
      picker.d2lYearSelector = select;
    }
    wrapper.style.setProperty('display', 'none', 'important');
    const minimum = picker.config.minDate?.getFullYear() ?? Math.min(1900, picker.currentYear);
    const maximum = picker.config.maxDate?.getFullYear() ?? Math.max(new Date().getFullYear() + 30, picker.currentYear);
    const range = minimum + ':' + maximum;
    if (select.dataset.yearRange !== range) {
      select.replaceChildren();
      for (let year = minimum; year <= maximum; year++) {
        const option = document.createElement('option');
        option.value = String(year); option.textContent = String(year);
        select.appendChild(option);
      }
      select.dataset.yearRange = range;
    }
    select.value = String(picker.currentYear);
  }
window.setupEndorsementCalendar = (input, options = {}) => {
  if (!input || !window.flatpickr || input._flatpickr) return;
  window.flatpickr(input, {
    dateFormat: 'M j, Y', ariaDateFormat: 'F j, Y', allowInput: true,
    parseDate: (value, format) => {
      if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {const [year,month,day]=value.split('-').map(Number);return new Date(year,month-1,day);}
      return window.flatpickr.parseDate(value,format);
    },
    maxDate: input.name === 'completed_date' || input.dataset?.dateNotFuture === 'true' ? 'today' : undefined,
    onReady: (_, __, picker) => {
      picker.calendarContainer?.classList.add('endorsement-calendar');
      updateYearSelector(picker);
    },
    onOpen: (_, __, picker) => updateYearSelector(picker),
    onMonthChange: (_, __, picker) => updateYearSelector(picker),
    onYearChange: (_, __, picker) => updateYearSelector(picker),
    onChange: () => input.dispatchEvent(new Event('input', {bubbles:true})),
    onClose: () => input.dispatchEvent(new Event('change', {bubbles:true})),
    ...options,
  });
};
document.addEventListener('DOMContentLoaded', () => {
  const input = document.getElementById('id_completed_date');
  if (input) window.setupEndorsementCalendar(input);
});

}());
