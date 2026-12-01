const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'../../../static/js/invitation_resend.js'),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function setup(ok=true,offline=false){
  const timers=new Map();let submit,seq=0;
  const feedback={hidden:true,animate(){return {finished:Promise.resolve(),cancel(){}};}};
  const button={disabled:false};
  const form={action:'/training/invitations/1/resend/',querySelector:()=>button,closest:()=>({dataset:{signoffCard:"1"},querySelector:()=>feedback}),addEventListener(name,fn){submit=fn;}};
  vm.runInNewContext(code,{CustomEvent:class {constructor(type,options){this.type=type;this.detail=options.detail;}},document:{dispatchEvent(){},addEventListener(name,fn){fn();},querySelectorAll:()=>[form]},window:{},FormData:class{},AbortController,
    setTimeout(fn,delay){timers.set(++seq,{fn,delay});return seq;},clearTimeout(id){timers.delete(id);},
    fetch:async()=>{if(offline)throw Error('offline');return {ok,json:async()=>({message:ok?'Invitation resent. Use the newest email link.':'Wait one minute.'})};}});
  return {feedback,button,timers,submit:()=>submit({preventDefault(){}})};
}
test('success is shown by the resend button for 750 ms then fades',async()=>{
  const s=setup();await s.submit();await flush();
  assert.equal(s.feedback.hidden,false);assert.match(s.feedback.className,/text-success/);
  const timer=[...s.timers.values()].find(x=>x.delay===750);assert.ok(timer);timer.fn();await flush();
  assert.equal(s.feedback.hidden,true);assert.equal(s.button.disabled,false);
});
test('validation and network errors stay visible locally',async()=>{
  for(const offline of [false,true]){const s=setup(false,offline);await s.submit();
    assert.equal(s.feedback.hidden,false);assert.match(s.feedback.className,/text-danger/);
    assert.equal(s.timers.size,0);assert.equal(s.button.disabled,false);}
});
