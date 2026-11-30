const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../../../static/js/endorsement_calendar.js'),'utf8');
function setup(name='completed_date',dataset={}) {
  let options,ready;const events=[];
  const input={name,dataset,dispatchEvent:event=>events.push(event.type)};
  const flatpickr=(_input,config)=>{options=config;};
  flatpickr.parseDate=()=>new Date(2026,10,28);
  const window={flatpickr};
  vm.runInNewContext(code,{window,document:{addEventListener:(_,callback)=>{ready=callback;},getElementById:()=>input},Event:class {constructor(type){this.type=type;}}});
  ready();return {input,window,options,events};
}
test('completion picker uses readable dates, allows typing and disallows future completion',()=>{
  const {options}=setup();assert.equal(options.dateFormat,'M j, Y');assert.equal(options.allowInput,true);assert.equal(options.maxDate,'today');
  const date=options.parseDate('2026-11-28','M j, Y');
  assert.equal(date.getFullYear(),2026);assert.equal(date.getMonth(),10);assert.equal(date.getDate(),28);
});
test('selection and closing notify shared form validation; mobile native picker is supported',()=>{
  const {options,events}=setup();options.onChange();options.onClose();assert.deepEqual(events,['input','change']);
  assert.doesNotThrow(()=>options.onReady(null,null,{}));
});
test('planned-flight dates can be future dates, and existing pickers are not initialized twice',()=>{
  const result=setup('detail_4');assert.equal(result.options.maxDate,undefined);
  result.input._flatpickr={};assert.equal(result.window.setupEndorsementCalendar(result.input),undefined);
});

test('qualifying training date pickers reject future dates without limiting planned flights',()=>{
  assert.equal(setup('detail_4',{dateNotFuture:'true'}).options.maxDate,'today');
  assert.equal(setup('detail_4').options.maxDate,undefined);
});
