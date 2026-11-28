document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('form[data-endorsement]');
  if (!form) return;
  const text = name => String(form.elements[name]?.value || '').trim();
  const detail = (name, label) => text(name) || `<${label}>`;
  const completed = new Date(form.dataset.completed + 'T12:00:00');
  const date = completed.toLocaleDateString('en-US', {month:'short',day:'numeric',year:'numeric'});
  const preview = document.getElementById('endorsement-preview');
  function invalidate() {
    form.querySelector('.signature-pad-clear-button')?.click();
    form.elements.consent.checked = false;
    form.elements.signed_at.value = '';
  }
  function update() {
    const base = `I certify that ${detail('pilot_name', 'Pilot Name')}, ${detail('pilot_grade', 'Pilot Certificate')}, ${detail('pilot_certificate', 'Pilot Certificate Number')}, has satisfactorily completed `;
    const platform = {aircraft:'aircraft',FFS:'full flight simulator',FTD:'flight training device'}[form.dataset.platform];
    const body = base + (text('kind') === 'BFR' ? `a flight review of 14 CFR § 61.56(a) on ${date}.`
      : `the instrument proficiency check of 14 CFR § 61.57(d) in a ${detail('aircraft_model', 'Aircraft Type')} ${platform} on ${date}.`);
    preview.textContent = body;
    form.elements.expected_body.value = body;
    document.getElementById('endorsement-credentials').textContent = `${detail('instructor_name', 'Instructor Name')} · CFI ${detail('instructor_certificate', 'Instructor Certificate Number')} · ${text('instructor_date_type')} ${detail('instructor_end_date', 'Instructor Date')}`;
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
    if (event.isTrigger && event.target.name === 'instructor_end_date') { invalidate(); update(); }
  });
  form.addEventListener('submit', () => { if (!form.elements.signed_at.value) form.elements.signed_at.value = new Date().toISOString(); });
  update();
});
