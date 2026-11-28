const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const code = fs.readFileSync(path.join(__dirname,'../../../static/js/endorsement_capture.js'),'utf8');

function capture() {
  const defaults={kind:'BFR',completed_date:'',platform:'aircraft',category:'',flight_index:'',pilot_name:'Pat Pilot',pilot_grade:'Private Pilot',pilot_certificate:'1234567',aircraft_model:'C172',instructor_name:'Indy Instructor',instructor_certificate:'7654321',instructor_date_type:'RE',instructor_end_date:'Nov 30, 2027',expected_body:'',signed_at:''};
  const elements=Object.fromEntries(Object.entries(defaults).map(([name,value])=>[name,{value}]));
  elements.consent={checked:false};
  const events={}, preview={textContent:''},credentials={textContent:''},ipc={hidden:true};
  let clears=0;
  const form={elements,querySelector:selector=>selector==='[data-ipc-fields]'?ipc:{click:()=>clears++},addEventListener:(name,handler)=>events[name]=handler};
  const document={querySelector:()=>form,getElementById:id=>id==='endorsement-preview'?preview:credentials,addEventListener:(name,handler)=>handler()};
  vm.runInNewContext(code,{document,window:{},Date});
  return {elements,preview,ipc,clears:()=>clears,change(name,value){elements[name].value=value;events.input({target:{name}});}};
}

test('independent completion date drives the signed preview without a flight',()=>{
  const page=capture();
  assert.match(page.preview.textContent,/<Completion Date>/);
  page.change('completed_date','Nov 30, 2026');
  assert.match(page.preview.textContent,/flight review.*Nov 30, 2026/);
  page.change('flight_index','123');
  assert.doesNotMatch(page.preview.textContent,/123(?:\D|$).*index/);
  assert.equal(page.elements.expected_body.value,page.preview.textContent);
});

test('IPC captures its own platform and requires category and aircraft details',()=>{
  const page=capture();
  page.change('completed_date','2026-11-30');
  page.change('kind','IPC');
  page.change('platform','FTD');
  assert.equal(page.ipc.hidden,false);
  assert.equal(page.elements.category.required,true);
  assert.equal(page.elements.aircraft_model.required,true);
  assert.match(page.preview.textContent,/61\.57\(d\).*C172 flight training device on Nov 30, 2026/);
  page.elements.consent.checked=true;
  page.elements.signed_at.value='already signed';
  const before=page.clears();
  page.change('category','R');
  assert.equal(page.clears(),before+1);
  assert.equal(page.elements.consent.checked,false);
  assert.equal(page.elements.signed_at.value,'');
  page.change('kind','BFR');
  assert.equal(page.ipc.hidden,true);
  assert.equal(page.elements.category.required,false);
});
