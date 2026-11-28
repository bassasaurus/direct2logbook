(function(root) {
  'use strict';
  function titleCase(text,rules) {
    if(/^\s*(?:https?:\/\/|mailto:|\/)|\b[A-Z0-9]{2,4}(?:-[A-Z0-9]{2,4})+\b/.test(text))return String(text);
    const words=String(text).match(/\p{L}[\p{L}\p{N}_'’]*/gu) || [];
    const minor=new Set(rules.minorWords),acronyms=new Map(rules.acronyms.map(word=>[word.toLowerCase(),word]));
    let index=0;
    return String(text).replace(/\p{L}[\p{L}\p{N}_'’]*/gu,(word,offset)=>{
      const position=index++,lower=word.toLowerCase();
      if(/\d|[a-z].*[A-Z]/.test(word) || offset>0 && /\d/.test(String(text)[offset-1]))return word;
      if(acronyms.has(lower))return acronyms.get(lower);
      if(/^[A-Z]{3,4}$/.test(word) && !minor.has(lower) && !['home','save','view','next','back','edit','show','help','user','role','type','date','name','time','full','solo','dual','sign','send','file','info','test','more','data','tail','maps','form','team','read','copy','open','new'].includes(lower))return word;
      if(position>0 && position<words.length-1 && minor.has(lower))return lower;
      return word[0].toUpperCase()+word.slice(1).toLowerCase();
    });
  }
  if(typeof module!=='undefined' && module.exports){module.exports={titleCase};return;}
  const rulesURL=root.document.currentScript?.dataset.rules;
  root.document.addEventListener('DOMContentLoaded',async()=>{
    let rules;
    try {const response=await fetch(rulesURL);if(!response.ok)return;rules=await response.json();}catch{return;}
    const selector='h1,h2,h3,h4,h5,h6,label,legend,button,a,th,summary';
    const skip='[data-preserve-case],[data-instructor-sign] label,[contenteditable],script,style,textarea,table tbody,[draggable]';
    function format(element) {
      let parent;while((parent=element.parentElement?.closest(selector)))element=parent;
      if(element.closest(skip) || element.closest('a') && element.tagName!=='A')return;
      // Long consent paragraphs are prose, even when rendered in a label.
      if(element.tagName==='LABEL' && element.textContent.length>100)return;
      const nodes=[];
      const collect=node=>{
        for(const child of node.childNodes) {
          if(child.nodeType===3)nodes.push(child);
          else if(child.nodeType===1 && !child.matches('input,select,textarea,svg,script,style,ion-icon,.material-icons,.material-symbols-outlined,[aria-hidden="true"],[data-preserve-case]'))collect(child);
        }
      };
      collect(element);
      // Markers keep small words correctly cased across nested text/icons.
      const joined=nodes.map(node=>node.textContent).join('\u0000');
      const converted=titleCase(joined,rules).split('\u0000');
      nodes.forEach((node,index)=>{if(node.textContent!==converted[index])node.textContent=converted[index];});
    }
    function scan(node) {
      if(node.nodeType!==1)return;
      if(node.matches(selector))format(node);
      node.querySelectorAll(selector).forEach(format);
    }
    scan(root.document.body);
    new MutationObserver(records=>records.forEach(record=>{
      if(record.type==='characterData') {
        const element=record.target.parentElement?.closest(selector);if(element)format(element);
      } else {
        const element=record.target.closest?.(selector);if(element)format(element);
        record.addedNodes.forEach(scan);
      }
    })).observe(root.document.body,{subtree:true,childList:true,characterData:true});
  });
})(typeof window==='undefined'?globalThis:window);
