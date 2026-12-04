const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../../static/js/training_live.js'),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function setup(){
  const timers=new Map(),events={},calls=[];let timerId=0;
  const state={section:'received_ground',revision:'a'.repeat(64),account:11,incoming:[],dirty:false,htmlOk:true,scroll:140};
  const regions=['received_ground','issued_ground'].map(section=>({dataset:{trainingLiveSection:section},nodes:[],
    closest:()=>state.section===section?null:{},contains:()=>false,
    querySelector:()=>state.dirty?{}:null,replaceChildren(...nodes){this.nodes=nodes;}}));
  const root={dataset:{trainingLive:'/api/mobile/training-updates/',trainingAccount:'11'},querySelectorAll:()=>regions,
    addEventListener:(event,fn)=>{events[event]=fn;}};
  const document={hidden:false,activeElement:null,querySelector:()=>root,dispatchEvent:()=>{},
    addEventListener:(event,fn)=>{if(event==='DOMContentLoaded')fn();else events[event]=fn;}};
  const navigator={onLine:true};
  const context={document,navigator,URL,AbortController,Event:class{},
    window:{location:{origin:'https://example.test',href:'https://example.test/training/?tab=ground'},scrollY:140,
      scrollTo:({top})=>{state.scroll=top;},addEventListener:(event,fn)=>{events[event]=fn;}},
    DOMParser:class{parseFromString(){return {querySelector:selector=>selector==='[data-training-live]'?{dataset:{trainingAccount:String(state.account)}}:{childNodes:[...state.incoming]}};}},
    setTimeout:(fn,delay)=>{timers.set(++timerId,{fn,delay});return timerId;},clearTimeout:id=>timers.delete(id),
    fetch:async(url,options)=>{
      calls.push({url:String(url),options});
      if(options.headers.Accept==='text/html'){
        if(state.deferHtml)await state.deferHtml;
        return {ok:state.htmlOk,text:async()=>'<updated training list>'};
      }
      const section=new URL(url).searchParams.get('section');
      return {ok:true,json:async()=>({schema_version:1,account_id:state.account,section,revision:state.revision})};
    },
  };
  vm.runInNewContext(source,context);
  return {state,regions,document,navigator,timers,events,calls,context,
    fire:delay=>{const entry=[...timers].find(([,timer])=>timer.delay===delay);assert.ok(entry,'Expected timer '+delay);timers.delete(entry[0]);entry[1].fn();},
    htmlCalls:()=>calls.filter(call=>call.options.headers.Accept==='text/html').length};
}
test('empty Training lists discover requests and signatures without replacing tabs or scrolling',async()=>{
  const s=setup();await flush();assert.equal(s.htmlCalls(),1);
  s.state.incoming=['new pending request'];s.state.revision='b'.repeat(64);s.fire(5000);await flush();
  assert.deepEqual(s.regions[0].nodes,['new pending request']);assert.equal(s.state.scroll,140);
  s.state.incoming=['signed record'];s.state.revision='c'.repeat(64);s.fire(5000);await flush();
  assert.deepEqual(s.regions[0].nodes,['signed record']);assert.deepEqual(s.regions[1].nodes,[]);
  const html=s.htmlCalls();s.fire(5000);await flush();assert.equal(s.htmlCalls(),html);
});
test('unsaved test-result edits defer replacement and retry the same revision once safe',async()=>{
  const s=setup();await flush();s.state.dirty=true;s.state.incoming=['new request'];s.state.revision='b'.repeat(64);
  s.fire(5000);await flush();assert.equal(s.htmlCalls(),1);assert.deepEqual(s.regions[0].nodes,[]);
  s.state.dirty=false;s.fire(5000);await flush();assert.deepEqual(s.regions[0].nodes,['new request']);
});
test('hidden and offline windows pause, then immediately catch up',async()=>{
  const s=setup();await flush();const count=s.calls.length;
  s.document.hidden=true;s.events.visibilitychange();assert.equal(s.timers.size,0);
  s.document.hidden=false;s.state.revision='b'.repeat(64);s.state.incoming=['arrived while hidden'];s.events.visibilitychange();await flush();
  assert.ok(s.calls.length>count);assert.deepEqual(s.regions[0].nodes,['arrived while hidden']);
  s.navigator.onLine=false;s.events.offline();assert.equal(s.timers.size,0);
  s.navigator.onLine=true;s.events.online();await flush();assert.ok(s.timers.size);
});
test('failed list refreshes retain the current list and retry without a new revision',async()=>{
  const s=setup();await flush();s.state.revision='b'.repeat(64);s.state.incoming=['new request'];s.state.htmlOk=false;
  s.fire(5000);await flush();assert.deepEqual(s.regions[0].nodes,[]);
  s.state.htmlOk=true;s.fire(10000);await flush();assert.deepEqual(s.regions[0].nodes,['new request']);
});
test('a response from a previous tab cannot overwrite the newly selected list',async()=>{
  const s=setup();await flush();let release;s.state.deferHtml=new Promise(resolve=>{release=resolve;});
  s.state.revision='b'.repeat(64);s.fire(5000);await flush();
  s.state.section='issued_ground';s.events['shown.bs.tab']();release();s.state.deferHtml=null;await flush();
  assert.deepEqual(s.regions[0].nodes,[]);s.state.incoming=['instructor request'];s.fire(0);await flush();
  assert.deepEqual(s.regions[1].nodes,['instructor request']);
});
test('account changes stop updates rather than mixing private records on the page',async()=>{
  const s=setup();await flush();s.state.account=22;s.state.revision='b'.repeat(64);s.state.incoming=['other account'];
  s.fire(5000);await flush();assert.deepEqual(s.regions[0].nodes,[]);assert.equal(s.timers.size,0);
});
test('legacy signing/status pollers do not duplicate Training live checks',async()=>{
  const s=setup();await flush();const before=s.calls.length;
  for(const name of ['signoff_updates.js','endorsement_status.js'])vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../../../static/js',name),'utf8'),s.context);
  await flush();assert.equal(s.calls.length,before);
});
