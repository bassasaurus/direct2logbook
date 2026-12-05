/* Keep native dropdowns Bootstrap-styled, including controls added later. */
(function (root) {
  'use strict';
  function styleSelect(select) {
    const classes = select.classList;
    for (const size of ['sm', 'lg']) {
      if (classes.contains('form-control-' + size)) {
        classes.remove('form-control-' + size);
        classes.add('form-select-' + size);
      }
    }
    if (classes.contains('form-control')) classes.remove('form-control');
    if (!classes.contains('form-select')) classes.add('form-select');
  }
  function styleWithin(node) {
    if (node.nodeType !== 1) return;
    if (node.matches('select')) styleSelect(node);
    node.querySelectorAll('select').forEach(styleSelect);
  }
  function initialize(document, Observer) {
    styleWithin(document.body);
    new Observer(records => records.forEach(record => {
      if (record.type === 'attributes') {
        if (record.target.matches('select')) styleSelect(record.target);
      } else record.addedNodes.forEach(styleWithin);
    })).observe(document.body, {subtree: true, childList: true, attributes: true, attributeFilter: ['class']});
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {styleSelect, initialize};
    return;
  }
  initialize(root.document, root.MutationObserver);
}(typeof window === 'undefined' ? globalThis : window));
