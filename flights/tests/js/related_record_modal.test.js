const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../../../static/js/related_record_modal.js'),'utf8');
function setup() {
  let click,message,hidden,load,resize,shown=0,closed=0,height=300;
  const frame={contentWindow:{},style:{},removeAttribute(){},addEventListener(name,fn){load=fn;},contentDocument:{querySelector:()=>({getBoundingClientRect:()=>({bottom:height})})}},title={};
  const root={dataset:{aircraftUrl:'/flights/aircraft/create/',tailnumberUrl:'/flights/tailnumbers/create/'},
    querySelector:s=>s==='iframe'?frame:title,addEventListener:(name,fn)=>{hidden=fn;}};
  const select=value=>({value,options:[{value}],add(option){this.options.push(option);},dispatchEvent(){}});
  const form={elements:{aircraft_type:select('7'),registration:select('8'),route:{value:'IAH-LAX'},duration:{value:'2.5'}},dispatchEvent(){}};
  vm.runInNewContext(code,{URL,ResizeObserver:class {constructor(fn){resize=fn;}observe(){}disconnect(){}},Option:class {constructor(text,value){this.text=text;this.value=value;}},Event:class {},
    document:{getElementById:()=>root,addEventListener:(name,fn)=>{if(name==='DOMContentLoaded')fn();else click=fn;}},
    window:{innerHeight:900,location:{href:'http://localhost/flights/logbook/create/',origin:'http://localhost'},
      bootstrap:{Modal:{getOrCreateInstance:()=>({show(){shown++;},hide(){closed++;}})}},addEventListener:(name,fn)=>{message=fn;}},
  });
  return {frame,form,click(url,inForm=true){let prevented=false;click({target:{closest:()=>({href:'http://localhost'+url,closest:()=>inForm?form:null})},preventDefault(){prevented=true;}});return prevented;},
    deliver(record,origin='http://localhost',source=frame.contentWindow){message({origin,source,data:{type:'d2l:record-created',record}});},
    get shown(){return shown;},get closed(){return closed;},hidden:()=>hidden(),load:()=>load(),resize(value){height=value;resize();}};
}
test('only create links within forms open modals, keeping parent fields',()=>{
 const s=setup();assert.equal(s.click('/flights/aircraft/create/',false),false);assert.equal(s.shown,0);
 assert.equal(s.click('/flights/aircraft/create/'),true);assert.equal(s.shown,1);assert.match(s.frame.src,/record_modal=1/);
 assert.equal(s.form.elements.route.value,'IAH-LAX');assert.equal(s.form.elements.duration.value,'2.5');
});
test('new tailnumber inherits selected aircraft and trusted completion selects the new record',()=>{
 const s=setup();s.click('/flights/tailnumbers/create/');assert.match(s.frame.src,/aircraft=7/);
 s.deliver({kind:'tailnumber',id:9,label:'NNEW',aircraft:7,aircraft_label:'C172'});
 assert.equal(s.form.elements.registration.value,'9');assert.equal(s.closed,1);
 assert.equal(s.form.elements.duration.value,'2.5');
});
test('foreign windows and origins cannot replace parent selections',()=>{
 const s=setup();s.click('/flights/aircraft/create/');const record={kind:'aircraft',id:99,label:'BAD'};
 s.deliver(record,'https://other.example');s.deliver(record,'http://localhost',{});
 assert.equal(s.closed,0);assert.equal(s.form.elements.aircraft_type.value,'7');
 s.deliver({kind:'aircraft',id:10,label:'SAFE'});assert.equal(s.form.elements.aircraft_type.value,'10');assert.equal(s.closed,1);
});

test('modal height follows its content without exceeding the viewport',()=>{
 const s=setup();s.click('/flights/tailnumbers/create/');s.load();
 assert.equal(s.frame.style.height,'324px');s.resize(1000);assert.equal(s.frame.style.height,'666px');
 s.hidden();assert.equal(s.frame.style.height,'');
});
