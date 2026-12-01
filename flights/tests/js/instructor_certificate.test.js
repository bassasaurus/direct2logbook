const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/js/instructor_certificate.js', 'utf8');
function setup(value, role='flight_instructor', settings=false) {
  const form = new EventTarget();
  const input = new EventTarget();
  const attrs = {}, classes = new Set(), nodes = {};
  Object.assign(input, {id:'certificate',name:settings?'instructor_certificate_number':'instructor_certificate',value,form,required:true});
  input.classList={toggle(name,on) {if(on)classes.add(name);else classes.delete(name);}};
  input.setAttribute=(name,value)=>{attrs[name]=value;};input.getAttribute=name=>attrs[name];
  input.after=node=>{nodes[node.id]=node;};
  input.setCustomValidity=error=>{input.error=error;};
  form.elements = {[settings?'instructor_kind':'issuer_role']:{value:role},cfi_features_enabled:{checked:true}};
  const details = {}, dates = {};
  form.querySelector = selector => selector === '[data-instructor-feature-fields]' ? details : dates;
  const document = new EventTarget();document.querySelectorAll=()=>[input];
  document.getElementById=id=>nodes[id];document.createElement=()=>({setAttribute(){}});
  vm.runInNewContext(source,{document,Event});
  document.dispatchEvent(new Event('DOMContentLoaded'));
  return {form,input,attrs,classes,nodes,details,dates};
}
test('missing CFI stays invalid and is never appended automatically', () => {
  const {input,attrs,classes,nodes}=setup('1234567');
  assert.equal(input.error,'Append CFI to Certificate Number');
  input.dispatchEvent(new Event('blur'));
  assert.equal(input.value,'1234567');assert.equal(classes.has('is-invalid'),true);
  assert.equal(attrs['aria-invalid'],'true');
  assert.equal(nodes['certificate-certificate-error'].textContent,'Append CFI to Certificate Number');
  input.value='1234567CFI';input.dispatchEvent(new Event('input'));
  assert.equal(input.error,'');assert.equal(classes.has('is-invalid'),false);
  assert.equal(attrs['aria-invalid'],'false');
});
test('ground numbers need digits without a CFI suffix and are not rewritten', () => {
  for(const settings of [false,true]) {
    const {input}=setup('1234567CFI','ground_instructor',settings);
    input.dispatchEvent(new Event('blur'));assert.equal(input.value,'1234567CFI');assert.ok(input.error);
    input.value='1234567';input.dispatchEvent(new Event('input'));assert.equal(input.error,'');
  }
});
test('malformed and overlength numbers fail; exceptional signer IDs remain allowed', () => {
  for(const value of ['1234567890CFI','123ABC','123CFICFI'])assert.ok(setup(value).input.error);
  assert.equal(setup('123456789CFI').input.error,'');
  assert.equal(setup('DPE-12345','designated_examiner').input.error,'');
});
test('changing instructor type revalidates immediately', () => {
  const {form,input}=setup('1234567','ground_instructor',true);
  let refreshed=false;form.addEventListener('form-validation',()=>{refreshed=true;});
  form.elements.instructor_kind.value='flight_instructor';form.dispatchEvent(new Event('change'));
  assert.equal(input.error,'Append CFI to Certificate Number');assert.equal(refreshed,true);
});
test('enabled instructor features require a number and maintain the red outline while blank', () => {
  const {form,input,classes}=setup('','flight_instructor',true);
  assert.equal(input.required,true);assert.equal(classes.has('is-invalid'),true);
  form.elements.cfi_features_enabled.checked=false;form.dispatchEvent(new Event('change'));
  assert.equal(input.required,false);assert.equal(classes.has('is-invalid'),false);
});

test('disabled instructor features hide details, clear errors and restore validation when enabled', () => {
  const {form,input,details}=setup('1234567','flight_instructor',true);
  form.elements.cfi_features_enabled.checked=false;form.dispatchEvent(new Event('change'));
  assert.equal(details.hidden,true);assert.equal(details.disabled,true);assert.equal(input.error,'');
  form.elements.cfi_features_enabled.checked=true;form.dispatchEvent(new Event('change'));
  assert.equal(details.hidden,false);assert.equal(details.disabled,false);
  assert.equal(input.error,'Append CFI to Certificate Number');
});
