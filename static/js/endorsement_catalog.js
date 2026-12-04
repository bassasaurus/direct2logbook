/* Server-rendered wording/expiry; the browser only renders fields and feedback. */
document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('form[data-catalog-preview]');
  if (!form) return;
  const catalog = JSON.parse(document.getElementById('endorsement-catalog').textContent).catalog;
  const specific = document.getElementById('endorsement-specific-fields');
  const testField=document.getElementById('endorsement-test-field');
  const authorizationField=document.getElementById('endorsement-authorization-fields');
  const qualificationField=document.getElementById('endorsement-instructor-qualification');
  const button = form.querySelector('button[type="submit"]');
  let timer, controller, generation = 0;
  const entry = () => catalog.find(row => row.kind === form.elements.kind.value);
  const mark = (control, required, visible=true) => {
    control.required = required && visible;
    control.closest('.col-12')?.toggleAttribute('hidden', !visible);
  };
  function fields(preserve=false) {
    const row = entry();
    if (!row) return;
    document.getElementById('endorsement-title').textContent=row.label;
    document.title=`D-> | ${row.label}`;
    const breadcrumb=document.getElementById('breadcrumb-current-title');
    if(breadcrumb)breadcrumb.textContent=row.label;
    document.getElementById('endorsement-designator').textContent=row.faa_designator;
    document.querySelectorAll('[data-endorsement-kind]').forEach(link=>{
      if(link.dataset.endorsementKind===row.kind)link.setAttribute('aria-current','true');else link.removeAttribute('aria-current');
    });
    // Keep catalog navigation in the correct person column, including when
    // switching endorsement kinds without navigating away from the form.
    if (row.kind === 'A14') form.querySelector('.endorsement-pilot-column').append(specific);
    else if (['LES','GND'].includes(row.kind)) authorizationField.before(specific);
    else document.getElementById('endorsement-instructor-specific-fields').append(specific);
    const current = preserve ? Object.fromEntries(new FormData(form)) : {};
    specific.querySelectorAll('input').forEach(input=>input._flatpickr?.destroy());
    specific.replaceChildren();testField.replaceChildren();testField.hidden=true;qualificationField.replaceChildren();
    authorizationField.replaceChildren();authorizationField.hidden=true;
    for (const spec of row.fields) {
      if(spec.hidden) {
        const input=document.createElement('input');input.type='hidden';input.name=spec.name;
        input.value=current[spec.name] || spec.initial || '';specific.append(input);continue;
      }
      const container = document.createElement('div'); container.className = 'col-12';
      const label = document.createElement('label'); label.htmlFor = `id_${spec.name}`; label.textContent = spec.label; label.className='form-label';
      const input = document.createElement(spec.type === 'choice' ? 'select' : spec.type === 'textarea' ? 'textarea' : 'input');
      input.name=spec.name; input.id=label.htmlFor; input.required=spec.required;
      if(['LES','GND'].includes(row.kind) && spec.type==='textarea')input.rows=5;
      input.className=spec.type==='choice' ? 'form-select' : 'form-control';
      input.setAttribute('aria-label',spec.label);
      if (spec.type==='choice') for(const [value,text] of (spec.name==='issuer_role'?spec.choices:[['',spec.label],...spec.choices])) { const option=document.createElement('option');option.value=value;option.textContent=text;input.append(option); }
      else { input.type=['integer','decimal'].includes(spec.type)?'number':'text';input.placeholder=spec.type==='date'?'Select Date':spec.label; }
      if(spec.type==='decimal'){input.step='0.1';input.inputMode='decimal';input.placeholder='##.#';}
      if(spec.name==='authorization_days') {input.classList.add('endorsement-duration');input.inputMode='numeric';}
      if(spec.min_value!=null)input.min=spec.min_value;
      if(spec.max_value!=null)input.max=spec.max_value;
      if(spec.max_length)input.maxLength=spec.max_length;
      input.value=current[spec.name] || spec.initial || (spec.name==='issuer_role' ? spec.choices[0][0] : '');
      container.append(label);
      if(spec.type==='date') {
        input.classList.add('pe-5');
        const wrapper=document.createElement('div');wrapper.className='position-relative';
        const icon=document.createElement('span');
        icon.className='ion-calendar position-absolute top-50 end-0 translate-middle-y me-3';
        icon.style.pointerEvents='none';icon.setAttribute('aria-hidden','true');
        wrapper.append(input,icon);container.append(wrapper);
      } else container.append(input);
      if(spec.type==='date') {
        if(spec.on_or_before_endorsement)input.dataset.dateNotFuture='true';
        window.setupEndorsementCalendar?.(input);
      }
      if(spec.name==='issuer_role' || spec.placement==='issuer') {container.className='col-12';qualificationField.append(container);} else if(spec.placement==='test') {label.className='visually-hidden';container.className='';testField.hidden=false;testField.append(container);} else if(spec.placement==='authorization') {authorizationField.hidden=false;authorizationField.append(container);} else specific.append(container);
    }
    form.querySelector('[data-ipc-fields]').hidden=row.kind!=='IPC';
    form.elements.category.required=row.kind==='IPC';
    form.elements.pilot_certificate.required=row.needs_pilot_certificate;
    const certificateLabel=row.pilot_certificate_label;
    form.elements.pilot_certificate.placeholder=certificateLabel;
    form.elements.pilot_certificate.setAttribute('aria-label',certificateLabel);
    const certificateText=form.querySelector(`label[for="${form.elements.pilot_certificate.id}"]`);
    if(certificateText)certificateText.textContent=certificateLabel;
    form.querySelector('[data-pilot-grade]').hidden=!row.shows_pilot_grade;
    mark(form.elements.aircraft_model,row.needs_aircraft,row.needs_aircraft);
    for(const [name,label] of [['aircraft_model',row.aircraft_label],['completed_date',row.date_label],
      ['instructor_name',row.signer_name_label],['instructor_certificate',row.signer_certificate_label],['instructor_email',row.signer_email_label]]) {
      const control=form.elements[name];control.placeholder=name==='completed_date'?'Select Date':label;control.setAttribute('aria-label',label);
      const text=form.querySelector(`label[for="${control.id}"]`);if(text)text.textContent=label;
    }
    document.getElementById('endorsement-instructor-heading').textContent=row.signer_section_label;
    if(row.endorsement_date_default && !preserve){
      const control=form.elements.completed_date;
      if(control._flatpickr)control._flatpickr.setDate(row.endorsement_date_default,true);else control.value=row.endorsement_date_default;
    }
    signingMethod();
    // A linked aircraft is a snapshot of the originating flight, not a selector.
    form.elements.aircraft_model.readOnly=!!form.dataset.originFlight;
    mark(form.elements.platform,['BFR','IPC'].includes(row.kind),['BFR','IPC'].includes(row.kind));
    signerDate();
    document.getElementById('endorsement-guidance').textContent=`${row.reference} · ${row.issuer_label}. ${row.guidance}`;
    preview();
  }
  function signerDate() {
    const needs = entry()?.needs_instructor_date || form.elements.issuer_role?.value==='flight_instructor';
    const issuing = form.elements.issuing_instructor?.value === 'True';
    const pending = form.elements.instructor_details_pending?.value === 'True' || form.elements.instructor_details_pending?.value === '1';
    const summary = form.querySelector('[data-instructor-date-summary]');
    if (summary) summary.hidden = !issuing;
    const controls = form.querySelector('[data-instructor-date-controls]');
    if (controls) {
      controls.hidden = pending || issuing || !(needs || entry()?.show_optional_signer_date);
      controls.toggleAttribute('data-instructor-date-from-settings', issuing);
    }
    for(const name of ['instructor_date_type','instructor_end_date']) {
      const control=form.elements[name];
      if (issuing || pending) {control.required=false;continue;}
      if(name==='instructor_end_date') {
        window.setupEndorsementMonth?.(control);
        window.setEndorsementMonthRequired?.(control,!!needs);
      } else control.required=!!needs;
    }
  }
  function signingMethod() {
    const here = form.elements.issuing_instructor?.value === 'True' && form.querySelector('[name="signing_method"]:checked')?.value === 'here';
    button.textContent = here ? 'Continue to Signature' : 'Email Instructor to Sign';
    const note = form.querySelector('[data-signing-method-note]');
    if (note) note.textContent = here ? 'Review and Sign on This Device Using Your Instructor Account.' : 'The instructor receives a private link to review and sign on their own device. No account is required. The invitation expires in 24 hours.';
  }
  async function preview() {
    signingMethod();
    const row=entry();
    form.elements.instructor_certificate.required=!(row?.signer_certificate_optional_for || []).includes(form.elements.issuer_role?.value);
    for(const spec of row?.fields || []) {
      if(spec.derived_from)form.elements[spec.name].value=spec.derived_from.values[form.elements[spec.derived_from.field]?.value] || '';
      if(!spec.visible_when)continue;
      const control=form.elements[spec.name];
      const active=spec.visible_when.values.includes(form.elements[spec.visible_when.field]?.value);
      mark(control,!!spec.required_when_visible,active);
      if(!active)control.value='';
      else if(control.dataset.conditionActive==='false' && !control.value)control.value=spec.initial || '';
      control.dataset.conditionActive=String(active);
    }
    signerDate();
    if (['True','1'].includes(form.elements.instructor_details_pending?.value)) {
      for (const name of ['instructor_name','instructor_certificate','issuer_role']) {
        if (form.elements[name]) form.elements[name].required=false;
      }
    }
    clearTimeout(timer); controller?.abort(); const ticket=++generation;
    button.disabled=true;
    timer=setTimeout(async()=> {
      const data=Object.fromEntries(new FormData(form));
      data.origin_flight_id=form.dataset.originFlight || null;
      controller=new AbortController();
      try {
        const response=await fetch(form.dataset.catalogPreview,{method:'POST',credentials:'same-origin',signal:controller.signal,
          headers:{'Content-Type':'application/json','X-CSRFToken':data.csrfmiddlewaretoken},body:JSON.stringify(data)});
        if(!response.ok)throw new Error('Preview unavailable');
        const result=await response.json();if(ticket!==generation)return;
        const authorization=document.getElementById('endorsement-authorization');
        authorization.textContent=result.authorization_preview?.text || '';authorization.hidden=!result.authorization_preview;
        document.getElementById('endorsement-preview').textContent=result.preview_body || result.body || '';
        document.getElementById('endorsement-credentials').textContent=result.preview_credentials || '';
        form.elements.expected_body.value=result.body || '';
        for(const control of form.elements) {
          if(!control.name)continue;
          const errors=result.errors[control.name];control.setCustomValidity?.(errors?.map(error=>error.message).join(' ') || '');
          if(control.type!=='hidden')control.classList.toggle('is-invalid',!!errors);
        }
        const feedback=document.getElementById('endorsement-errors');
        feedback.textContent=Object.values(result.errors).flat().map(error=>error.message==='Required'?'Complete Required Fields':error.message).filter((value,index,all)=>all.indexOf(value)===index).join(' ');
        button.disabled=!result.valid;
      } catch(error) {if(error.name!=='AbortError' && ticket===generation)document.getElementById('endorsement-errors').textContent='Connect to update the preview. Your entries are still here.';}
    },300);
  }
  document.querySelectorAll('[data-endorsement-kind]').forEach(link=>link.addEventListener('click',event=>{
    if(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)return;
    event.preventDefault();form.elements.kind.value=link.dataset.endorsementKind;fields(false);window.history.replaceState(null,'',link.href);document.getElementById('endorsement-title').focus();
  }));
  form.elements.kind.addEventListener('change',()=>fields(false));
  form.addEventListener('input',preview);form.addEventListener('change',preview);
  if(window.jQuery)window.jQuery(form).on('changeDate.endorsement',preview);
  form.addEventListener('submit',event=>{if(button.disabled)event.preventDefault();});
  fields(true);
});
