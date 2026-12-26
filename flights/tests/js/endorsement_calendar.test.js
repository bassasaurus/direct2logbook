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
  ready();return {input,window,get options(){return options;},events};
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


test('modal date pickers can stay inside the dialog without changing default calendar behavior',()=>{
  const result=setup('marker_date',{dateNotFuture:'true'});
  assert.equal(result.options.static,undefined);
  result.window.setupEndorsementCalendar(result.input,{static:true});
  assert.equal(result.options.static,true);
  assert.equal(result.options.dateFormat,'M j, Y');
  assert.equal(result.options.maxDate,'today');
  result.options.onChange();result.options.onClose();
  assert.deepEqual(result.events,['input','change']);
});

function yearPicker(options,currentYear=2026,minDate,maxDate) {
  function node() {
    return {children:[],dataset:{},style:{setProperty(name,value){this[name]=value;}},
      classList:{add(){}},setAttribute(name,value){this[name]=value;},
      addEventListener(name,callback){this[name]=callback;},
      appendChild(child){child.parentNode=this;this.children.push(child);},
      replaceChildren(){this.children=[];}};
  }
  const header=node(),wrapper=node();header.appendChild(wrapper);
  const picker={currentYear,config:{minDate,maxDate},calendarContainer:node(),currentYearElement:{parentNode:wrapper},
    changeYear(year){this.currentYear=year;options.onYearChange(null,null,this);}};
  // The callbacks execute in the isolated script context, whose document owns creation.
  return {picker,header,wrapper,node};
}

test('year selector jumps directly to a historical year and follows calendar navigation',()=>{
  const result=setup('marker_date',{dateNotFuture:'true'});
  const p=yearPicker(result.options,2026,undefined,new Date(2026,11,24));
  // Provide a tiny DOM only for the calendar header, retaining the real callbacks.
  const events=[],input={name:'completed_date',dataset:{},dispatchEvent:event=>events.push(event.type)};
  let config;
  const context={window:{flatpickr:(_input,options)=>{config=options;}},document:{createElement:()=>p.node(),addEventListener(){},getElementById(){}},Event:class {constructor(type){this.type=type;}}};
  vm.runInNewContext(code,context);context.window.setupEndorsementCalendar(input);
  p.picker.changeYear=function(year){this.currentYear=year;config.onYearChange(null,null,this);};
  config.onReady(null,null,p.picker);
  const select=p.picker.d2lYearSelector;
  assert.equal(select['aria-label'],'Year');
  assert.equal(select.children[0].value,'1900');
  assert.equal(select.children.at(-1).value,'2026');
  assert.equal(select.value,'2026');assert.equal(p.wrapper.style.display,'none');
  select.value='1987';select.change();assert.equal(p.picker.currentYear,1987);
  assert.deepEqual(events,[]); // Changing the view must not select a new date.
  p.picker.currentYear=1988;config.onMonthChange(null,null,p.picker);
  assert.equal(select.value,'1988');assert.equal(p.header.children.length,2);
  p.picker.config.minDate=new Date(1980,0,1);p.picker.config.maxDate=new Date(2025,11,31);
  config.onOpen(null,null,p.picker);
  assert.equal(select.children[0].value,'1980');assert.equal(select.children.at(-1).value,'2025');
});
