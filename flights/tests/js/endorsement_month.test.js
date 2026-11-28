const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../../../static/js/endorsement_month.js'),'utf8');
function setup(value='') {
  const events=[];
  const element=()=>({children:[],listeners:{},attrs:{},classList:{toggle(){}},append(...items){this.children.push(...items);},querySelectorAll(){return this.children;},setAttribute(name,value){this.attrs[name]=value;},addEventListener(name,fn){this.listeners[name]=fn;},focus(){this.focused=true;},checkValidity(){return Number(this.value)>=1 && Number(this.value)<=9999;},reportValidity(){this.reported=true;}});
  const input={value,required:true,getAttribute:()=> 'Certificate Expiration',after(row){this.row=row;},dispatchEvent(event){events.push(event.type);}};
  const window={};
  class Clock extends Date { constructor(){super(2026,10,28);} }
  vm.runInNewContext(code,{window,Date:Clock,document:{createElement:element,addEventListener(){}},Event:class {constructor(type){this.type=type;}}});
  window.setupEndorsementMonth(input);
  return {input,window,events,...input.monthPicker};
}
test('an empty picker opens on the current month and year without filling an expiration automatically',()=>{
  const {input,trigger,year,grid}=setup();trigger.listeners.click();
  assert.equal(Number(year.value),2026);assert.equal(grid.children[10].focused,true);
  assert.equal(input.value,'');assert.equal(trigger.textContent,'Select Month / Year');
  year.value='2028';grid.children[1].listeners.click();
  assert.equal(input.value,'2028-02');assert.equal(trigger.textContent,'Feb 2028');
});
test('saved dates reopen at their selected month and year and submit canonical month values',()=>{
  const {input,trigger,year,grid,events}=setup('2028-02');trigger.listeners.click();
  assert.equal(Number(year.value),2028);assert.equal(grid.children[1].focused,true);
  assert.equal(trigger.textContent,'Feb 2028');
  year.value='2029';grid.children[3].listeners.click();
  assert.equal(input.value,'2029-04');assert.deepEqual(events,['input','change']);
  assert.equal(input.type,'hidden');assert.equal(input.required,false);
});
test('invalid years cannot select a month; optional fields and repeated setup remain safe',()=>{
  const {input,window,year,grid,trigger}=setup();year.value='0';grid.children[0].listeners.click();
  assert.equal(input.value,'');assert.equal(year.reported,true);
  window.setEndorsementMonthRequired(input,false);assert.equal(trigger.attrs['aria-required'],'false');
  const row=input.row;window.setupEndorsementMonth(input);assert.equal(input.row,row);
});
