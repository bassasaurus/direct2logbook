const created = document.getElementById('created-record');
if (created && window.parent !== window) {
  window.parent.postMessage({type:'d2l:record-created', record:JSON.parse(created.textContent)}, window.location.origin);
}
