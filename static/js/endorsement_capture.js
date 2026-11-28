document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('form[data-endorsement]');
  if (!form || form.dataset?.catalogPreview) return;
  const text = name => String(form.elements[name]?.value || '').trim();
  const detail = (name, label) => text(name) || `<${label}>`;
  const preview = document.getElementById('endorsement-preview');
  function invalidate() {
    form.querySelector('.signature-pad-clear-button')?.click();
    if (form.elements.consent) form.elements.consent.checked = false;
    form.elements.signed_at.value = '';
  }
  function update() {
    const ipc = text('kind') === 'IPC';
    form.querySelector('[data-ipc-fields]').hidden = !ipc;
    form.elements.category.required = ipc;
    form.elements.aircraft_model.required = ipc;
    const rawDate = text('completed_date');
    const completed = new Date(/^\d{4}-\d{2}-\d{2}$/.test(rawDate) ? rawDate + 'T12:00:00' : rawDate);
    const date = Number.isFinite(completed.getTime()) ? completed.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric'}) : '<Completion Date>';
    const base = `I certify that ${detail('pilot_name', 'Pilot Name')}, ${text('pilot_grade') ? text('pilot_grade') + ', ' : ''}${detail('pilot_certificate', 'Pilot Certificate Number')}, has satisfactorily completed `;
    const platform = {aircraft:'aircraft',FFS:'full flight simulator',FTD:'flight training device'}[text('platform')];
    const body = base + (text('kind') === 'BFR' ? `a flight review of 14 CFR § 61.56(a) on ${date}.`
      : `the instrument proficiency check of 14 CFR § 61.57(d) in a ${detail('aircraft_model', 'Aircraft Type')} ${platform} on ${date}.`);
    preview.textContent = body;
    form.elements.expected_body.value = body;
    const instructorMonth = text('instructor_end_date');
    const [iy, im] = instructorMonth.split('-').map(Number);
    const instructorDisplay = /^\d{4}-\d{2}$/.test(instructorMonth) && im >= 1 && im <= 12
      ? new Date(iy, im - 1, 1).toLocaleDateString('en-US', {month:'short', year:'numeric'})
      : detail('instructor_end_date', 'Instructor Month/Year');
    document.getElementById('endorsement-credentials').textContent = `${detail('instructor_name', 'Instructor Name')} · CFI ${detail('instructor_certificate', 'Instructor Certificate Number')} · ${text('instructor_date_type')} ${instructorDisplay}`;
  }
  form.addEventListener('input', event => {
    if (['consent','signature','strokes','stroke_aspect_ratio','signed_at','expected_body'].includes(event.target.name)) return;
    invalidate();
    update();
  });
  form.addEventListener('change', event => {
    if (!['consent','signature','strokes','stroke_aspect_ratio','signed_at','expected_body'].includes(event.target.name)) { invalidate(); update(); }
  });
  if (window.jQuery) window.jQuery(form).on('change.endorsement changeDate.endorsement', event => {
    if (event.isTrigger && ['instructor_end_date', 'completed_date'].includes(event.target.name)) { invalidate(); update(); }
  });
  form.addEventListener('submit', () => { if (!form.elements.signed_at.value) form.elements.signed_at.value = new Date().toISOString(); });
  update();
});
