const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/instructor_test_result.js'), 'utf8');

function setup({saved=true, outcome=saved?'passed':'pending', testDate=saved?'Nov 29, 2026':'', response={ok:true, result:{saved:true, retain_until:'Nov 30, 2029'}}}={}) {
  const options = ['pending','passed','failed','discontinued'].map(value=>({value,checked:value===outcome}));
  const fields={disabled:saved}, save={}, feedback={textContent:''}, icon={}, retention={};
  const lock={attrs:{}, addEventListener(name, callback) {this[name]=callback;},
    setAttribute(name,value) {this.attrs[name]=value;}, querySelector() {return icon;}};
  const events={}, calls=[], dispatched=[];
  const date={value:testDate, required:false, _flatpickr:{set() {}}};
  const form={dataset:{hasResult:String(saved)}, elements:{test_date:date}, action:'/training/cfi/1/result/',
    querySelector(selector) {return selector==='[data-result-fields]'?fields:selector==='button[type="submit"]'?save:feedback;},
    querySelectorAll() {return options;},
    closest() {return {querySelector(selector) {return selector==='[data-result-lock]'?lock:retention;}};},
    addEventListener(name, callback) {events[name]=callback;},
    dispatchEvent(event) {dispatched.push(event.type);},
    checkValidity() {return !date.required || Boolean(date.value);}};
  vm.runInNewContext(code,{AbortController, Event:class {constructor(type) {this.type=type;}},
    FormData:class {constructor() {assert.equal(fields.disabled,false);this.values={outcome:options.find(o=>o.checked)?.value,test_date:date.value};}},
    document:{querySelectorAll:()=>[form],getElementById:()=>null,
      addEventListener(name,callback) {if(name==='DOMContentLoaded')callback();}},
    window:{}, setTimeout:()=>1, clearTimeout(){},
    fetch:async(url,request)=>{calls.push(request.body.values);return {...response,json:async()=>response.result};}});
  const select=value=>{const option=options.find(o=>o.value===value);option.checked=true;events.change({target:option});};
  return {form,fields,save,feedback,icon,lock,date,options,calls,dispatched,retention,select,
    submit:()=>events.submit({preventDefault(){}})};
}

test('saved results start locked; explicit unlock and save relock without dropping disabled-field values',async()=>{
  const state=setup();
  assert.equal(state.fields.disabled,true);assert.equal(state.save.disabled,true);assert.equal(state.save.hidden,true);
  assert.equal(state.icon.className,'site-lock-icon');
  state.lock.click();
  assert.equal(state.fields.disabled,false);assert.equal(state.icon.className,'site-lock-icon is-unlocked');assert.equal(state.save.hidden,false);
  state.date.value='';state.select('passed');assert.equal(state.save.disabled,true);
  state.date.value='Nov 29, 2026';state.form.dataset.dirty='true';
  await state.submit();
  assert.deepEqual(state.calls,[{outcome:'passed',test_date:'Nov 29, 2026'}]);
  assert.equal(state.options.filter(o=>o.checked).length,1);
  assert.equal(state.fields.disabled,true);assert.equal(state.icon.className,'site-lock-icon');assert.equal(state.save.hidden,true);
  assert.equal(state.lock.disabled,false);assert.equal(state.form.dataset.dirty,undefined);
  assert.equal(state.retention.textContent,'Nov 30, 2029');
  assert.equal(state.feedback.textContent,'Saved.');
  assert.deepEqual(state.dispatched,['form-saved']);
});

test('a rejected result stays unlocked with unsaved values and field feedback',async()=>{
  const state=setup({saved:false,response:{ok:false,result:{errors:{test_date:[{message:'Select the test date.'}]}}}});
  state.select('failed');state.date.value='Nov 29, 2026';
  await state.submit();
  assert.equal(state.fields.disabled,false);assert.equal(state.lock.disabled,true);
  assert.equal(state.form.dataset.dirty,'true');
  assert.equal(state.options.find(o=>o.checked).value,'failed');
  assert.equal(state.feedback.textContent,'Select the test date.');
  assert.deepEqual(state.dispatched,[]);
});

test('only saved Passed or Failed results with a date can lock editing', async()=>{
  for(const outcome of ['pending','discontinued']) {
    const state=setup({saved:true,outcome,testDate:'Nov 29, 2026'});
    assert.equal(state.fields.disabled,false);
    assert.equal(state.lock.disabled,true);
    state.lock.click();assert.equal(state.fields.disabled,false);
    await state.submit();assert.equal(state.fields.disabled,false);
  }
  for(const outcome of ['passed','failed']) {
    const missingDate=setup({saved:true,outcome,testDate:''});
    assert.equal(missingDate.fields.disabled,false);assert.equal(missingDate.lock.disabled,true);
    const complete=setup({saved:true,outcome,testDate:'Nov 29, 2026'});
    assert.equal(complete.fields.disabled,true);assert.equal(complete.lock.disabled,false);
  }
});
