const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname,'../../../static/js/instructor_sign.js'),'utf8');
function signing(responses=[],browserOverrides={}) {
 const events={},calls=[],navigations=[],dispatched=[];
 const reviewNote={hidden:false};
 const button={disabled:false,textContent:'Sign & Save Endorsement'},feedback={hidden:true},zoneNote={textContent:''};
 const form={replaceChildren:(...nodes)=>{form.confirmation=nodes;},setAttribute(){},dataset:{signatureValid:'false'},elements:{consent:{checked:false},strokes:{value:''},signed_at:{value:''},signing_timezone:{value:''}},
 querySelector:selector=>selector==='[data-signing-error]'?feedback:selector==='[data-signing-timezone]'?zoneNote:button,
 addEventListener:(name,fn)=>events[name]=fn,dispatchEvent:event=>dispatched.push(event.type)};
 const document={createElement:()=>({focus(){}}),querySelector:selector=>selector==='[data-signing-review-note]'?reviewNote:form,addEventListener:(name,fn)=>fn()};
 const fetch=async(url,options)=>{calls.push(options);const response=responses.shift();if(response instanceof Error)throw response;return response;};
 vm.runInNewContext(code,{document,Date,Intl:{DateTimeFormat:()=>({resolvedOptions:()=>({timeZone:'America/Chicago'})})},fetch,FormData:class {},Event:class {constructor(type){this.type=type;}},window:{location:{href:'https://example.test/training/sign/private/',replace:url=>navigations.push(url)},...browserOverrides}});
 return {reviewNote,form,events,button,feedback,calls,navigations,dispatched,zoneNote};
}
const response=(data,ok=true)=>({ok,json:async()=>data});
const submit=()=>({preventDefault(){}});
const valid=state=>{state.form.elements.consent.checked=true;state.form.dataset.signatureValid='true';state.events.input();};
test('instructor signing requires consent and a drawing without an email code',()=>{
 const {form,events,button}=signing();assert.equal(button.disabled,true);
 form.elements.consent.checked=true;events.input();assert.equal(button.disabled,true);
 form.dataset.signatureValid='true';events['form-validation']();assert.equal(button.disabled,false);
 form.dataset.signatureValid='false';events['form-validation']();assert.equal(button.disabled,true);
});
test('async save suppresses double submission and confirms inline without reloading',async()=>{
 const state=signing([response({signed:true})]);valid(state);
 const pending=state.events.submit(submit());
 assert.equal(state.button.disabled,true);state.events.input();assert.equal(state.button.disabled,true);
 await state.events.submit(submit());await pending;
 assert.equal(state.calls.length,1);assert.equal(state.calls[0].method,'POST');
 assert.ok(Number.isFinite(Date.parse(state.form.elements.signed_at.value)));
 assert.deepEqual(state.dispatched,['form-saved']);assert.equal(state.navigations.length,0);assert.equal(state.form.confirmation[0].textContent,'Endorsement Signed');
});
test('a lost POST response checks the receipt before offering a retry',async()=>{
 const state=signing([new Error('Failed to fetch'),response({signed:true})]);valid(state);
 await state.events.submit(submit());assert.equal(state.calls[1].method,'GET');
 assert.equal(state.navigations.length,0);assert.equal(state.form.confirmation[0].textContent,'Endorsement Signed');assert.equal(state.feedback.hidden,true);
});
test('failed submission preserves the signature timestamp and enables retry',async()=>{
 const state=signing([response({error:'Check the signature.'},false),response({signed:false}),response({signed:true})]);valid(state);
 await state.events.submit(submit());const signedAt=state.form.elements.signed_at.value;
 assert.equal(state.button.disabled,false);assert.equal(state.feedback.textContent,'Check the signature.');
 assert.equal(state.feedback.hidden,false);assert.equal(state.navigations.length,0);
 await state.events.submit(submit());assert.equal(state.form.elements.signed_at.value,signedAt);
 assert.equal(state.navigations.length,0);assert.equal(state.form.confirmation[0].textContent,'Endorsement Signed');
});

test('signing captures and explains the local time zone before submission',()=>{
 const state=signing();
 assert.equal(state.form.elements.signing_timezone.value,'America/Chicago');
 assert.match(state.zoneNote.textContent,/midnight.*America\/Chicago/);
});

test('lesson signing confirms saving without promising emailed copies',async()=>{
 const state=signing([response({signed:true})]);
 state.form.dataset.recordKind='LES';valid(state);
 await state.events.submit(submit());
 assert.match(state.form.confirmation[1].textContent,/lesson record is saved/);
 assert.doesNotMatch(state.form.confirmation[1].textContent,/email/i);
});

test('instructor signing redirects to its list and hides the review notice after success',async()=>{
 const state=signing([response({signed:true,redirect_url:'/training/?tab=cfi'})]);valid(state);
 await state.events.submit(submit());
 assert.equal(state.reviewNote.hidden,true);
 assert.deepEqual(state.navigations,['/training/?tab=cfi']);
});
test('ground signing confirms a ground record without promising emailed copies',async()=>{
 const state=signing([response({signed:true})]);state.form.dataset.recordKind='GND';valid(state);
 await state.events.submit(submit());
 assert.equal(state.form.confirmation[0].textContent,'Ground Training Signed');
 assert.match(state.form.confirmation[1].textContent,/record is saved/);
 assert.doesNotMatch(state.form.confirmation[1].textContent,/emailed/);
});

test('touchscreen signing requests landscape when the browser supports it',()=>{
 const locks=[];
 const state=signing([],{matchMedia:()=>({matches:true}),screen:{orientation:{lock:value=>{locks.push(value);return Promise.resolve();}}}});
 assert.deepEqual(locks,['landscape']);
 assert.equal(state.button.disabled,true);
});
test('a browser orientation restriction leaves the signing form usable',async()=>{
 const state=signing([],{matchMedia:()=>({matches:true}),screen:{orientation:{lock:()=>Promise.reject(new Error('Unsupported'))}}});
 await Promise.resolve();
 valid(state);
 assert.equal(state.button.disabled,false);
});
