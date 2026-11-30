document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('[data-instructor-sign]');
  if (!form) return;
  const button = form.querySelector('button[type="submit"]');
  const feedback = form.querySelector('[data-signing-error]');
  let saving = false;
  const zoneField = form.elements.signing_timezone;
  const zoneNote = form.querySelector('[data-signing-timezone]');
  if (zoneField) {
    let zone = 'UTC';
    try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'; } catch {}
    zoneField.value = zone;
    if (zoneNote) zoneNote.textContent = `Expiration uses midnight at the end of the due date in ${zone}. Check your device time zone before signing.`;
  }
  function valid() {
    let strokes;
    try { strokes = JSON.parse(form.elements.strokes.value); } catch { strokes = []; }
    return form.elements.consent.checked && (form.dataset.signatureValid === 'true' || Array.isArray(strokes) && strokes.some(s => s.length > 1));
  }
  const update = () => { button.disabled = saving || !valid(); };
  const finished = () => {
    form.dispatchEvent(new Event('form-saved'));
    const heading = document.createElement('h4');
    heading.textContent = 'Endorsement Signed'; heading.tabIndex = -1;
    const message = document.createElement('p');
    message.textContent = form.dataset.recordKind === 'LES' ? 'The signed lesson record is saved. You can close this page.' : 'The signed endorsement is saved. PDF copies will be emailed to you and the pilot. You can close this page.';
    form.replaceChildren(heading, message);
    form.setAttribute('role', 'status');
    heading.focus();
  };
  const request = options => fetch(window.location.href, {credentials:'same-origin', cache:'no-store', ...options,
    headers:{Accept:'application/json'}}).then(async response => {
      let result;
      try { result = await response.json(); }
      catch { throw new Error('Unable to confirm saving. Your signature is still here. Try again.'); }
      if (!response.ok) throw new Error(result.error || 'Unable to save. Your signature is still here.');
      return result;
    });
  form.addEventListener('form-validation', update);
  form.addEventListener('input', update);
  form.addEventListener('change', update);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (saving || !valid()) return;
    // Preserve the same request fingerprint when a response is interrupted.
    if (!form.elements.signed_at.value) form.elements.signed_at.value = new Date().toISOString();
    saving = true; update(); feedback.hidden = true;
    button.textContent = 'Saving Endorsement…';
    try {
      const result = await request({method:'POST', body:new FormData(form)});
      if (result.signed) { finished(); return; }
      throw new Error(result.error || 'Unable to confirm saving. Your signature is still here. Try again.');
    } catch (error) {
      // A dropped response can follow a successful commit. Check the receipt
      // before asking the instructor to retry the unchanged signature.
      try { if ((await request({method:'GET'})).signed) { finished(); return; } } catch {}
      feedback.textContent = error.message === 'Failed to fetch' ? 'Unable to confirm saving. Your signature is still here. Try again.' : error.message;
      feedback.hidden = false;
    }
    saving = false; button.textContent = 'Sign & Save Endorsement'; update();
  });
  update();
});
