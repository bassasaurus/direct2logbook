const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/endorsement_person_mode.js'), 'utf8');
function setup(enabled=true, buttons=false) {
  let onChange;
  const checkbox = {type:buttons ? 'hidden' : 'checkbox', value:'False', checked:false, addEventListener(name, fn) {onChange=fn;}, dispatchEvent() {onChange();}};
  const choices = ['request','issue'].map(mode => ({dataset:{creationMode:mode}, classList:{toggle() {}}, setAttribute() {}, removeAttribute() {}, addEventListener(name,fn) {this.click=()=>fn({preventDefault() {}});}}));
  const controls = {dataset:{saveUrl:'/training/endorsements/creation-role/'},querySelectorAll:()=>choices,querySelector:()=>({value:'csrf-test'})};
  const student = {pilot_name:'Account Pilot', pilot_email:'pilot@example.test', pilot_certificate:'12345', pilot_grade:'',
    instructor_name:'', instructor_email:'', instructor_certificate:'', instructor_date_type:'RE', instructor_end_date:'', issuer_role:'flight_instructor'};
  const instructor = {instructor_name:'Account Pilot', instructor_email:'pilot@example.test', instructor_certificate:'1234567CFI',
    instructor_date_type:'Exp.', instructor_end_date:'2028-02-29', issuer_role:'flight_instructor', pilot_name:'', pilot_email:'', pilot_certificate:'', pilot_grade:''};
  const elements = Object.fromEntries(Object.entries(student).map(([key,value])=>[key, {value}]));
  elements.issuer_role.options = [{value:'flight_instructor'}, {value:'ground_instructor'}];
  elements.instructor_end_date.monthPicker = {setValue(value) {elements.instructor_end_date.value=value.slice(0,7);}};
  elements.issuing_instructor = checkbox;
  elements.instructor_details_pending = {value:'True'};
  const method = {hidden:true}, missing = {hidden:false}, dateType = {}, date = {}, mobile = {checked:false};
  const link = {href:'http://localhost/training/endorsements/add/?kind=A14'};
  let inputs = 0, currentUrl;
  const form = {elements, querySelector(selector) {
    return {'[data-instructor-signing-method]':method, '[data-instructor-date-missing]':missing,
      '[name="signing_method"][value="mobile"]':mobile}[selector];
  }, querySelectorAll:()=>[link], dispatchEvent() {inputs++;}};
  vm.runInNewContext(code, {URL, URLSearchParams, fetch:async()=>({ok:true}), Event:class {},
    document: {addEventListener(name,fn) {fn();}, getElementById(id) {
      return {'endorsement-person-prefills':enabled ? {textContent:JSON.stringify({student,instructor})} : null,
        'instructor-date-type-display':dateType, 'instructor-end-date-display':date}[id];
    }, querySelector:selector=>selector==='[data-creation-role-controls]' ? (buttons ? controls : null) : form, querySelectorAll:()=>[link]},
    window: {location:{href:'http://localhost/training/endorsements/add/?kind=A14'}, history:{replaceState(_state,_title,url) {currentUrl=url.href;}}},
  });
  return {elements, method, date, dateType, mobile, missing, link,
    get inputs() {return inputs;}, get url() {return currentUrl;},
    choose(mode) {choices.find(item=>item.dataset.creationMode===mode).click();}, toggle(checked) {checkbox.checked=checked;onChange();}, get bound() {return !!onChange;}};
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
  assert.match(s.link.href,/issuing_instructor=0/);assert.match(s.url,/issuing_instructor=0/);
});

test('role buttons update the hidden field and preserve each side without navigation',()=> {
  const s=setup(true,true);
  s.elements.instructor_email.value='external@example.test';
  s.choose('issue');
  assert.equal(s.elements.issuing_instructor.value,'True');
  assert.equal(s.elements.instructor_details_pending.value,'False');
  assert.equal(s.elements.instructor_name.value,'Account Pilot');
  assert.equal(s.elements.pilot_name.value,'');
  assert.equal(s.method.hidden,false);
  s.elements.pilot_name.value='Student entered by instructor';
  s.choose('request');
  assert.equal(s.elements.issuing_instructor.value,'False');
  assert.equal(s.elements.instructor_details_pending.value,'True');
  assert.equal(s.elements.pilot_name.value,'Account Pilot');
  assert.equal(s.elements.instructor_email.value,'external@example.test');
  assert.equal(s.method.hidden,true);
  s.choose('issue');
  assert.equal(s.elements.pilot_name.value,'Student entered by instructor');
});
