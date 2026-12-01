const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/home_card_order.js'), 'utf8');
function setup(saved, unavailable = false) {
  const stored = new Map(saved ? [['d2l.home-card-order.17', saved]] : []), status = {}, handles = new Map();
  const area = {addEventListener(){}, dataset:{overviewOrder:'17'}, children:[], appendChild(card) {
    this.children = this.children.filter(item => item !== card); this.children.push(card);
  }};
  ['recent','regulatory','milestones','summaries'].forEach((name,index) => {
    const listeners = {}, handle = {listeners, addEventListener:(event,fn)=>listeners[event]=fn,
      closest:selector=>selector.includes('[data-overview-drag]')||selector==='button'?handle:null, getAttribute:()=>`Move ${name}`, setPointerCapture(){}, hasPointerCapture:()=>false, focus(){}};
    const card = {style:{cssText:''}, firstElementChild:{style:{cssText:''},getBoundingClientRect:()=>({x:0,y:index*40,width:350,height:40})}, addEventListener:(event,fn)=>listeners[event]=fn,dataset:{overviewCard:name}, querySelector:()=>handle, classList:{add(){},remove(){}},
      getBoundingClientRect:()=>({x:0,y:index*40,width:350,height:40})};
    handles.set(name,handle);area.children.push(card);
  });
  vm.runInNewContext(code, {document:{addEventListener:(event,fn)=>fn(),querySelectorAll:()=>[area],querySelector:()=>status},
    window:{scrollX:0,scrollY:0,innerHeight:800,scrollBy(){}},
    localStorage:{getItem:key=>{if(unavailable)throw Error('Unavailable');return stored.get(key)??null;},setItem:(key,value)=>{if(unavailable)throw Error('Unavailable');stored.set(key,value);}}});
  const fire = (name,event,values) => handles.get(name).listeners[event]({preventDefault(){},target:handles.get(name),...values});
  return {order:()=>area.children.map(card=>card.dataset.overviewCard),stored,status,fire};
}
test('keyboard moves the full summary card and restores the account-specific order', () => {
  const s=setup();s.fire('summaries','keydown',{key:'Home'});
  assert.deepEqual(s.order(),['summaries','recent','regulatory','milestones']);
  assert.match(s.status.textContent,/position 1 of 4/);
  const saved=s.stored.get('d2l.home-card-order.17');
  assert.deepEqual(setup(saved).order(),s.order());
});
test('touch pointer movement reorders cards and saves only on release', () => {
  const s=setup();s.fire('recent','pointerdown',{pointerId:7,button:0,clientX:20,clientY:10});
  s.fire('recent','pointermove',{pointerId:7,clientX:20,clientY:130});
  assert.deepEqual(s.order(),['regulatory','milestones','summaries','recent']);assert.equal(s.stored.size,0);
  s.fire('recent','pointerup',{pointerId:7});assert.equal(s.stored.size,1);
});
test('cancelled gestures restore the original layout without overwriting saved preferences', () => {
  for(const cancellation of ['pointercancel','lostpointercapture','Escape']){
    const s=setup();s.fire('recent','pointerdown',{pointerId:7,button:0,clientX:20,clientY:10});
    s.fire('recent','pointermove',{pointerId:7,clientX:20,clientY:130});
    s.fire('recent',cancellation==='Escape'?'keydown':cancellation,{pointerId:7,key:'Escape'});
    assert.deepEqual(s.order(),['recent','regulatory','milestones','summaries']);assert.equal(s.stored.size,0);
  }
});
test('malformed or old stored orders cannot remove or duplicate cards', () => {
  assert.deepEqual(setup('broken JSON').order(),['recent','regulatory','milestones','summaries']);
  assert.deepEqual(setup('["summaries","unknown","summaries"]' ).order(),['summaries','recent','regulatory','milestones']);
});
test('reordering still works if browser storage is blocked; clicks and tiny movements do not reorder', () => {
  const s=setup(null,true);s.fire('recent','pointerdown',{pointerId:1,button:0,clientX:20,clientY:10});
  s.fire('recent','pointermove',{pointerId:1,clientX:21,clientY:12});s.fire('recent','pointerup',{pointerId:1});
  assert.deepEqual(s.order(),['recent','regulatory','milestones','summaries']);
  s.fire('recent','keydown',{key:'End'});assert.equal(s.order()[3],'recent');
});
