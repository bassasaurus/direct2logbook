const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname, '../../../static/js/endorsement_status.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));
function setup(state, hidden=false) {
  const calls=[], events={}, timers=[];
  const row={dataset:{endorsementId:'10',endorsementState:'signed'}};
  const updated={childNodes:['new red row']};
  const region={dataset:{endorsementStatusUrl:'/training/endorsements/status/'}, querySelectorAll:()=>[row],replaceChildren:(...nodes)=>region.replaced=nodes};
  const document={hidden, querySelector:()=>region, querySelectorAll:()=>[region], addEventListener:(name,fn)=>{events[name]=fn;if(name==='DOMContentLoaded')fn();}};
  vm.runInNewContext(code,{document,navigator:{onLine:true},window:{location:{href:'https://example.test/training/',origin:'https://example.test'},addEventListener:(name,fn)=>events[name]=fn},URL,AbortController,
    setTimeout:(fn,delay)=>{timers.push({fn,delay});return timers.length;},clearTimeout(){},
    DOMParser:class{parseFromString(){return {querySelector:()=>updated};}},
    fetch:async url=>{calls.push(String(url));return {ok:true,json:async()=>({endorsements:[{id:10,state}]}),text:async()=>'<table>updated</table>'};}});
  return {calls,events,timers,region,document};
}
test('rescission refreshes the records without pending invitation cards or a page reload',async()=>{
  const s=setup('rescinded');await tick();
  assert.equal(s.calls.length,2);assert.match(s.calls[0],/id=10/);
  assert.deepEqual(s.region.replaced,['new red row']);
  assert.ok(s.timers.some(t=>t.delay===5000));
});
test('unchanged records avoid downloading the full page',async()=>{
  const s=setup('signed');await tick();assert.equal(s.calls.length,1);assert.equal(s.region.replaced,undefined);
});
test('hidden pages pause checks and check immediately on return',async()=>{
  const s=setup('rescinded',true);await tick();assert.equal(s.calls.length,0);
  s.document.hidden=false;s.events.visibilitychange();await tick();assert.equal(s.calls.length,2);
});
