const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/endorsement_person_mode.js'), 'utf8');
function setup(enabled=true) {
  let onChange;
  const checkbox = {type:'checkbox', checked:false, addEventListener(name, fn) {onChange=fn;}};
  const student = {pilot_name:'Account Pilot', pilot_email:'pilot@example.test', pilot_certificate:'12345', pilot_grade:'',
    instructor_name:'', instructor_email:'', instructor_certificate:'', instructor_date_type:'RE', instructor_end_date:'', issuer_role:'flight_instructor'};
  const instructor = {instructor_name:'Account Pilot', instructor_email:'pilot@example.test', instructor_certificate:'1234567CFI',
    instructor_date_type:'Exp.', instructor_end_date:'2028-02-29', issuer_role:'flight_instructor', pilot_name:'', pilot_email:'', pilot_certificate:'', pilot_grade:''};
  const elements = Object.fromEntries(Object.entries(student).map(([key,value])=>[key, {value}]));
  elements.issuer_role.options = [{value:'flight_instructor'}, {value:'ground_instructor'}];
  elements.instructor_end_date.monthPicker = {setValue(value) {elements.instructor_end_date.value=value.slice(0,7);}};
  elements.issuing_instructor = checkbox;
  const method = {hidden:true}, missing = {hidden:false}, dateType = {}, date = {}, mobile = {checked:false};
  const link = {href:'http://localhost/training/endorsements/add/?kind=A14'};
  let inputs = 0, currentUrl;
  const form = {elements, querySelector(selector) {
    return {'[data-instructor-signing-method]':method, '[data-instructor-date-missing]':missing,
      '[name="signing_method"][value="mobile"]':mobile}[selector];
  }, querySelectorAll:()=>[link], dispatchEvent() {inputs++;}};
  vm.runInNewContext(code, {URL, Event:class {},
    document: {addEventListener(name,fn) {fn();}, getElementById(id) {
      return {'endorsement-person-prefills':enabled ? {textContent:JSON.stringify({student,instructor})} : null,
        'instructor-date-type-display':dateType, 'instructor-end-date-display':date}[id];
    }, querySelector:()=>form},
    window: {location:{href:'http://localhost/training/endorsements/add/?kind=A14'}, history:{replaceState(_state,_title,url) {currentUrl=url.href;}}},
  });
  return {elements, method, date, dateType, mobile, missing, link,
    get inputs() {return inputs;}, get url() {return currentUrl;},
    toggle(checked) {checkbox.checked=checked;onChange();}, get bound() {return !!onChange;}};
}
test('mode checkbox is inactive without instructor features',()=> {
  assert.equal(setup(false).bound,false);
});
test('checking prefills instructor and blanks student, without reloading',()=> {
  const s=setup();s.toggle(true);
  assert.equal(s.elements.pilot_name.value,'');assert.equal(s.elements.pilot_email.value,'');
  assert.equal(s.elements.pilot_certificate.value,'');
  assert.equal(s.elements.instructor_name.value,'Account Pilot');
  assert.equal(s.elements.instructor_email.value,'pilot@example.test');
  assert.equal(s.elements.instructor_certificate.value,'1234567CFI');
  assert.equal(s.date.value,'Feb 2028');assert.equal(s.dateType.value,'Certificate Expiration');
  assert.equal(s.method.hidden,false);assert.equal(s.missing.hidden,true);
  assert.match(s.link.href,/issuing_instructor=1/);assert.match(s.url,/issuing_instructor=1/);
  assert.equal(s.inputs,1);
});
test('returning to student restores their entries and hides self-signing',()=> {
  const s=setup();s.elements.instructor_name.value='Other Instructor';
  s.toggle(true);s.toggle(false);
  assert.equal(s.elements.pilot_name.value,'Account Pilot');
  assert.equal(s.elements.instructor_name.value,'Other Instructor');
  assert.equal(s.elements.instructor_email.value,'');
  assert.equal(s.method.hidden,true);assert.equal(s.mobile.checked,true);
  assert.doesNotMatch(s.link.href,/issuing_instructor/);assert.doesNotMatch(s.url,/issuing_instructor/);
});
